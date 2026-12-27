"""The script the inference child process runs (nnU-Net v2 prediction).

It is started by ``runner.Runner`` as ``<python> predict_worker.py <args>``,
never imported into Slicer for prediction, so torch and nnU-Net are only ever
loaded in this child process. It also works as an importable module: the
image IO helpers (``readImage``, ``writeLabel``, ``readProbabilities``) are
used in-process by ``runner.decodeOutputs``. Nothing heavy is imported at
module level.

Protocol (one line each on stdout, flushed):

    PROGRESS <float 0..1>
    MESSAGE <text>
    ERROR <text>          (then a non-zero exit)
    RESULT <json>         {"labels": path, "probabilities": path|null,
                           "axes": "zyx"|"xyz", "device": ..., "seconds": ...}

Anything else on stdout/stderr (nnU-Net's own prints, warnings) is kept by the
runner as log text.

Outputs in ``--output-dir``: ``labels.nii.gz`` (``labels.npy`` for a ``.npy``
input) holding nnU-Net's raw label map in the input's geometry, and, with
``--probabilities``, ``probabilities.npz`` with arrays ``probabilities``
(classes x spatial, float16, or float32 with ``--float32-probabilities``) and
``axes``. Decoding is NOT done here; see ``runner.decodeOutputs``.

Folds: by default nnU-Net's predictor runs every fold and averages their
logits. ``--fold-ensemble softmax_mean`` (D69, Janus 1-L) runs each fold on its
own and averages the folds' softmax outputs exactly as ``nnUNetv2_ensemble``
does (``softmaxMean``); the label map is then the argmax of that mean.

Custom trainers (#494): nnU-Net's predictor looks up the checkpoint's ``trainer_name`` class
in the installed nnunetv2, only for its ``build_network_architecture``. The module's venv has
stock nnunetv2, and a bundle carries no code (D66), so a model trained with a custom trainer
(``nnUNetTrainer_janus1l``, ``nnUNetTrainerICX4``) is not found there. With
``--network-trainer nnUNetTrainer`` (the manifest's ``network_trainer``, which
``model-release package`` writes only after checking that both classes build the same
network), the stock class builds it instead; without it the run stops with
``TrainerNotAvailable``, in words a user can act on, not nnU-Net's traceback.

``--stub`` needs neither torch nor nnU-Net: it reads the input (SimpleITK,
else nibabel, else a raw ``.npy``), writes a deterministic label map
(intensity quantile thresholds into ``--stub-classes`` labels) with the
input's geometry, and one-hot probabilities if asked. It exists so the
in-Slicer self-test and pytest cover the real subprocess path.
"""

import argparse
import json
import os
import sys
import time

LABEL_BASENAME = "labels"
PROBABILITIES_NAME = "probabilities.npz"


# ---------------------------------------------------------------- protocol

def emit(kind, payload):
    sys.stdout.write("%s %s\n" % (kind, payload))
    sys.stdout.flush()


def progress(value):
    emit("PROGRESS", "%.4f" % max(0.0, min(1.0, float(value))))


def message(text):
    emit("MESSAGE", str(text).replace("\n", " "))


# ---------------------------------------------------------------- image IO

def _backend(path):
    """Pick an IO backend for ``path``: "npy", "sitk" or "nibabel"."""
    if str(path).lower().endswith(".npy"):
        return "npy"
    try:
        import SimpleITK  # noqa: F401

        return "sitk"
    except ImportError:
        pass
    try:
        import nibabel  # noqa: F401

        return "nibabel"
    except ImportError:
        pass
    raise RuntimeError(
        "Cannot read %s: neither SimpleITK nor nibabel is installed" % os.path.basename(path))


def readImage(path):
    """Return (array, geometry, axes). axes is "zyx" (SimpleITK, npy) or "xyz" (nibabel).

    ``geometry`` is opaque; pass it back to ``writeLabel``.
    """
    import numpy as np

    kind = _backend(path)
    if kind == "npy":
        return np.load(path, allow_pickle=False), ("npy", None), "zyx"
    if kind == "sitk":
        import SimpleITK as sitk

        img = sitk.ReadImage(str(path))
        ref = sitk.Image(img.GetSize(), sitk.sitkUInt8)
        ref.CopyInformation(img)
        return sitk.GetArrayFromImage(img), ("sitk", ref), "zyx"
    import nibabel as nib

    img = nib.load(str(path))
    return np.asanyarray(img.dataobj), ("nibabel", (img.affine, img.header)), "xyz"


def labelPathFor(outputDir, inputPath):
    ext = ".npy" if str(inputPath).lower().endswith(".npy") else ".nii.gz"
    return os.path.join(outputDir, LABEL_BASENAME + ext)


def writeLabel(array, geometry, path):
    """Write an integer label array with the geometry from ``readImage``."""
    import numpy as np

    arr = np.asarray(array)
    dtype = np.uint8 if arr.size == 0 or int(arr.max()) < 256 else np.uint16
    arr = arr.astype(dtype, copy=False)
    kind, geo = geometry
    if kind == "npy" or str(path).lower().endswith(".npy"):
        np.save(path, arr)
        return path
    if kind == "sitk":
        import SimpleITK as sitk

        img = sitk.GetImageFromArray(arr)
        img.CopyInformation(geo)
        sitk.WriteImage(img, str(path), True)
        return path
    import nibabel as nib

    affine, header = geo
    hdr = header.copy()
    hdr.set_data_dtype(dtype)
    nib.save(nib.Nifti1Image(arr, affine, hdr), str(path))
    return path


def writeProbabilities(probs, axes, path, dtype="float16"):
    import numpy as np

    np.savez_compressed(path, probabilities=np.asarray(probs).astype(np.dtype(dtype)),
                        axes=np.array(axes))
    return path


def softmaxMean(perFold):
    """The mean of the folds' probabilities, as nnU-Net 2.8.1's
    ``ensembling.ensemble.average_probabilities`` computes it: the first as float32,
    each next one added in place, then divided in place by the count. Same order and
    dtype, so the same bits.

    ``perFold`` may be a generator, so only one fold's probabilities are held beside
    the running sum. The first array is summed into in place (as nnU-Net does with the
    array it loaded), so pass arrays nothing else still needs.
    """
    import numpy as np

    avg = None
    count = 0
    for probs in perFold:
        count += 1
        if avg is None:
            avg = np.asarray(probs)
            if avg.dtype != np.float32:
                avg = avg.astype(np.float32)
        else:
            avg += probs
    if avg is None:
        raise ValueError("no fold probabilities to average")
    avg /= count
    return avg


def readProbabilities(path, wantAxes=None):
    """Return the (classes x spatial) probability array, reordered to ``wantAxes``."""
    import numpy as np

    with np.load(path, allow_pickle=False) as z:
        probs = z["probabilities"]
        axes = str(z["axes"]) if "axes" in z.files else "zyx"
    if wantAxes and wantAxes != axes and probs.ndim >= 2:
        spatial = list(range(1, probs.ndim))[::-1]
        probs = probs.transpose([0] + spatial)
    return probs


# ---------------------------------------------------------------- stub

def stubLabels(array, numClasses):
    """Deterministic label map: quantile thresholds of the intensities into 0..numClasses."""
    import numpy as np

    arr = np.asarray(array, dtype=np.float64)
    k = max(1, int(numClasses))
    if arr.size == 0:
        return np.zeros(arr.shape, dtype=np.uint8)
    qs = [(i + 1.0) / (k + 1.0) for i in range(k)]
    edges = np.quantile(arr, qs)
    return np.digitize(arr, edges).astype(np.uint16)


def runStub(args):
    import numpy as np

    message("Stub runner: no model is run")
    progress(0.05)
    arr, geo, axes = readImage(args.input)
    if arr.ndim == 4 and arr.shape[-1] == 1:
        arr = arr[..., 0]
    steps = 10
    for i in range(steps):
        if args.stub_delay > 0:
            time.sleep(args.stub_delay / steps)
        progress(0.1 + 0.8 * (i + 1) / steps)
    labels = stubLabels(arr, args.stub_classes)
    labelPath = writeLabel(labels, geo, labelPathFor(args.output_dir, args.input))
    probPath = None
    if args.probabilities:
        k = max(1, int(args.stub_classes))
        probs = np.stack([(labels == c) for c in range(k + 1)]).astype(np.float16)
        probPath = writeProbabilities(probs, axes, os.path.join(args.output_dir,
                                                                PROBABILITIES_NAME),
                                      _probDtype(args))
    return labelPath, probPath, axes


def _probDtype(args):
    return "float32" if getattr(args, "float32_probabilities", False) else "float16"


# ---------------------------------------------------------------- nnU-Net

class _ProgressTqdm:
    """Stand-in for tqdm inside nnU-Net's sliding window loop: reports PROGRESS.

    Every new bar is one sliding-window pass (one per fold); progress is mapped
    into [lo, hi] over ``passes`` expected passes.
    """

    passes = 1
    started = 0
    lo = 0.25
    hi = 0.9

    def __init__(self, iterable=None, total=None, disable=False, **kwargs):
        cls = type(self)
        self.index = cls.started
        cls.started += 1
        self.iterable = iterable
        if total is None and iterable is not None:
            try:
                total = len(iterable)
            except TypeError:
                total = None
        self.total = total or 0
        self.n = 0
        self._last = -1.0

    def _report(self):
        cls = type(self)
        frac = (self.n / float(self.total)) if self.total else 0.0
        done = min(1.0, (self.index + min(1.0, frac)) / float(max(1, cls.passes)))
        value = cls.lo + (cls.hi - cls.lo) * done
        if value - self._last >= 0.005:
            self._last = value
            progress(value)

    def __iter__(self):
        for item in self.iterable if self.iterable is not None else ():
            yield item
            self.n += 1
            self._report()

    def update(self, n=1):
        self.n += n
        self._report()

    def set_description(self, *a, **k):
        pass

    def set_postfix(self, *a, **k):
        pass

    def close(self):
        pass

    def refresh(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _parseFolds(text):
    text = (text or "all").strip()
    if text == "all":
        return ("all",)
    return tuple(int(f) for f in text.split(",") if f.strip() != "")


#: numpy dtype type codes whose dtype classes a checkpoint's numpy scalars rebuild.
_DTYPE_CODES = "?bBhHiIlLqQefdgFDG"


def weightsOnlyGlobals():
    """What ``torch.load(weights_only=True)`` must also allow for an nnU-Net checkpoint:
    the numpy scalar and dtype reconstructors and ``_codecs.encode`` (the same globals as
    the shared pickle scan's allowlist, ``inference_bundle.pickle_scan``), and the numpy
    dtype classes, which reach the pickle through BUILD rather than a global."""
    import codecs

    import numpy as np

    found = [np.dtype, codecs.encode]
    for path in ("numpy._core.multiarray", "numpy.core.multiarray"):
        try:
            module = __import__(path, fromlist=["scalar"])
        except ImportError:
            continue
        found.append(module.scalar)
        break
    for code in _DTYPE_CODES:
        try:
            cls = type(np.dtype(code))
        except TypeError:
            continue
        if cls is not np.dtype and cls not in found:
            found.append(cls)
    return found


def _unpicklerReason(exc):
    """The useful line of torch's long weights-only error."""
    lines = [line.strip() for line in str(exc).splitlines() if line.strip()]
    for line in lines:
        if "WeightsUnpickler error" in line or "GLOBAL" in line or "Unsupported" in line:
            return line.split("WeightsUnpickler error:", 1)[-1].strip()[:300]
    return (lines[0] if lines else type(exc).__name__)[:300]


class UnsafeCheckpoint(RuntimeError):
    """A checkpoint that holds more than weights: never loaded."""


def restrictTorchLoad(torch):
    """Make every ``torch.load`` in this process ``weights_only=True`` (#444 PM decision 2).

    nnU-Net 2.x loads ``checkpoint_final.pth`` with ``weights_only=False``, which can run
    code from the pickle. With this, nnU-Net's own load of each fold is the restricted
    one, so the bytes that are checked are the bytes that are used, and anything outside
    torch's weights-only set plus ``weightsOnlyGlobals()`` refuses the model."""
    serialization = getattr(torch, "serialization", None)
    if serialization is None or not hasattr(serialization, "add_safe_globals"):
        raise UnsafeCheckpoint(
            "This PyTorch is too old to load a model safely (2.4 or newer is needed). "
            "Install PyTorch again under Device.")
    serialization.add_safe_globals(weightsOnlyGlobals())
    original = getattr(torch.load, "_inferenceOriginal", torch.load)

    def load(f, *args, **kwargs):
        kwargs["weights_only"] = True
        try:
            return original(f, *args, **kwargs)
        except Exception as exc:
            if type(exc).__name__ == "UnpicklingError" or "eights only load failed" in str(exc):
                raise UnsafeCheckpoint(
                    "The model's checkpoint holds more than weights, so it was not "
                    "loaded ({}).".format(_unpicklerReason(exc))) from None
            raise

    load._inferenceOriginal = original
    torch.load = load
    return load


class TrainerNotAvailable(RuntimeError):
    """The checkpoint's trainer is not in this nnunetv2 and the model declares no stock one."""


def installTrainerFallback(pfr, networkTrainer=""):
    """Wrap ``recursive_find_trainer_class_by_name`` in nnU-Net's predictor module (#494).

    A trainer nnunetv2 has is returned as before. One it lacks is replaced by
    ``networkTrainer`` (the manifest's ``network_trainer``) when given, else refused with
    ``TrainerNotAvailable``. The predictor uses the class only to build the network; the
    mirroring axes come from the checkpoint. A predictor module without that function (another
    nnU-Net version) is left as it is."""
    current = getattr(pfr, "recursive_find_trainer_class_by_name", None)
    if current is None:
        return None
    original = getattr(current, "_inferenceOriginal", current)

    def find(name):
        try:
            return original(name)
        except RuntimeError:
            if not networkTrainer or name == networkTrainer:
                raise TrainerNotAvailable(
                    "This model was trained with an nnU-Net trainer ({}) that this Inference "
                    "Engine cannot load. The model needs a newer Inference Engine: update the "
                    "module, or pick another model.".format(name)) from None
        message("Building the network with nnU-Net's %s (%s is not installed; the model "
                "declares the same network)" % (networkTrainer, name))
        return original(networkTrainer)

    find._inferenceOriginal = original
    pfr.recursive_find_trainer_class_by_name = find
    return find


def runNnunet(args):
    message("Loading PyTorch")
    progress(0.02)
    import torch

    restrictTorchLoad(torch)

    if args.device == "cuda":
        if not torch.cuda.is_available():
            raise RuntimeError("PyTorch cannot use the NVIDIA GPU in this process")
        dev = torch.device("cuda", 0)
    else:
        dev = torch.device("cpu")
        try:
            torch.set_num_threads(max(1, os.cpu_count() or 1))
        except Exception:  # noqa: BLE001
            pass

    message("Loading nnU-Net")
    from nnunetv2.imageio.simpleitk_reader_writer import SimpleITKIO
    from nnunetv2.inference import predict_from_raw_data as pfr

    folds = _parseFolds(args.folds)
    _ProgressTqdm.passes = max(1, len(folds))
    if hasattr(pfr, "tqdm"):
        pfr.tqdm = _ProgressTqdm
    installTrainerFallback(pfr, args.network_trainer)

    def newPredictor(useFolds):
        predictor = pfr.nnUNetPredictor(
            tile_step_size=args.step_size,
            use_gaussian=True,
            use_mirroring=not args.no_mirroring,
            perform_everything_on_device=(dev.type == "cuda"),
            device=dev,
            verbose=False,
            verbose_preprocessing=False,
            allow_tqdm=True,
        )
        predictor.initialize_from_trained_model_folder(
            args.model_folder, use_folds=useFolds, checkpoint_name=args.checkpoint)
        return predictor

    message("Reading the volume")
    progress(0.08)
    io = SimpleITKIO()
    img, props = io.read_images([args.input])
    where = "GPU" if dev.type == "cuda" else "CPU"

    if args.fold_ensemble == "softmax_mean":
        # D69: each fold alone (as nnUNetv2_predict -f N), then the mean of their
        # softmax outputs (as nnUNetv2_ensemble), not nnU-Net's logit mean.
        predictors = []

        def foldProbabilities():
            for i, fold in enumerate(folds):
                message("Loading fold %s of the model" % fold)
                predictor = newPredictor((fold,))
                predictors[:] = [predictor]
                message("Segmenting on the %s (fold %d of %d)" % (where, i + 1, len(folds)))
                yield predictor.predict_single_npy_array(img, props, None, None, True)[1]

        probs = softmaxMean(foldProbabilities())
        seg = predictors[0].label_manager.convert_probabilities_to_segmentation(probs)
        if not args.probabilities:
            probs = None
    else:
        message("Loading the model")
        predictor = newPredictor(folds)
        message("Segmenting on the %s" % where)
        progress(0.2)
        ret = predictor.predict_single_npy_array(img, props, None, None,
                                                 bool(args.probabilities))
        if args.probabilities:
            seg, probs = ret
        else:
            seg, probs = ret, None

    message("Writing the result")
    progress(0.93)
    labelPath = labelPathFor(args.output_dir, args.input)
    io.write_seg(seg, labelPath, props)
    probPath = None
    if probs is not None:
        probPath = writeProbabilities(probs, "zyx",
                                      os.path.join(args.output_dir, PROBABILITIES_NAME),
                                      _probDtype(args))
    return labelPath, probPath, "zyx"


# ---------------------------------------------------------------- main

def buildParser():
    p = argparse.ArgumentParser(description="Inference Engine nnU-Net v2 worker")
    p.add_argument("--input", required=True)
    p.add_argument("--output-dir", required=True)
    p.add_argument("--model-folder", default="")
    p.add_argument("--folds", default="all", help="comma separated fold numbers or 'all'")
    p.add_argument("--checkpoint", default="checkpoint_final.pth")
    p.add_argument("--device", choices=("cuda", "cpu"), default="cpu")
    p.add_argument("--probabilities", action="store_true")
    p.add_argument("--no-mirroring", action="store_true")
    p.add_argument("--step-size", type=float, default=0.5)
    p.add_argument("--fold-ensemble", choices=("nnunet", "softmax_mean"), default="nnunet",
                   help="nnunet: nnU-Net's logit mean over folds; softmax_mean: one run per "
                        "fold, softmax averaged as nnUNetv2_ensemble does (D69)")
    p.add_argument("--float32-probabilities", action="store_true",
                   help="write probabilities as float32 instead of float16")
    p.add_argument("--network-trainer", default="",
                   help="stock nnU-Net trainer whose network to build when the checkpoint's "
                        "trainer is not installed (the manifest's network_trainer, #494)")
    p.add_argument("--stub", action="store_true")
    p.add_argument("--stub-classes", type=int, default=1)
    p.add_argument("--stub-delay", type=float, default=0.0)
    return p


def main(argv=None):
    args = buildParser().parse_args(argv)
    started = time.time()
    try:
        if not os.path.isfile(args.input):
            raise RuntimeError("Input volume not found: %s" % args.input)
        os.makedirs(args.output_dir, exist_ok=True)
        if args.stub:
            labelPath, probPath, axes = runStub(args)
        else:
            if not os.path.isdir(args.model_folder):
                raise RuntimeError("Model folder not found: %s" % args.model_folder)
            labelPath, probPath, axes = runNnunet(args)
    except Exception as e:  # noqa: BLE001
        import traceback

        traceback.print_exc(file=sys.stderr)
        sys.stderr.flush()
        emit("ERROR", ("%s: %s" % (type(e).__name__, e)).replace("\n", " "))
        return 1
    progress(1.0)
    emit("RESULT", json.dumps({
        "labels": os.path.abspath(labelPath),
        "probabilities": os.path.abspath(probPath) if probPath else None,
        "axes": axes,
        "device": "stub" if args.stub else args.device,
        "seconds": round(time.time() - started, 2),
    }))
    return 0


if __name__ == "__main__":
    # Run as a script, this file's folder is sys.path[0]; drop it so the module's
    # other files (client.py, runner.py, ...) cannot shadow what torch/nnU-Net import.
    if sys.path and os.path.abspath(sys.path[0] or ".") == os.path.dirname(
            os.path.abspath(__file__)):
        sys.path.pop(0)
    sys.exit(main())
