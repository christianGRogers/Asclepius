"""Janus 1-L in the Inference Engine (D69, #464): the ``fg_threshold`` decoder and its run recipe.

The module must produce, from the same per-fold probabilities, exactly the labels 1-L was scored
with on #302 (look C): ``nnUNetv2_ensemble`` (mean softmax of folds 0 and 1, L-A32), then
``experiments/Crucible/j1l_r1/threshold_export.py``'s ``threshold`` at t_C = 0.35. Every array
here is synthetic; no case data is read.
"""

import importlib.util
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
_MODULE = REPO / "slicer" / "InferenceEngine"
if str(_MODULE) not in sys.path:
    sys.path.insert(0, str(_MODULE))

from InferenceEngineLib import decoders, runner  # noqa: E402
from InferenceEngineLib import manifest as mf  # noqa: E402
from InferenceEngineLib import predict_worker as pw  # noqa: E402

TE_PATH = REPO / "experiments" / "Crucible" / "j1l_r1" / "threshold_export.py"
T_C = 0.35  # rule_t.json (sha256 ade15de8...4853), #302
GRID = tuple(round(0.600 - 0.025 * i, 3) for i in range(15))  # Rule T's grid (L-A33)


def _load_threshold_export():
    """The export of record, imported from its file. It imports nibabel at module level for its
    file IO; ``threshold`` itself is numpy only, so a stand-in is used when nibabel is absent."""
    spec = importlib.util.spec_from_file_location("threshold_export_of_record", TE_PATH)
    mod = importlib.util.module_from_spec(spec)
    stub = None
    if importlib.util.find_spec("nibabel") is None:
        stub = sys.modules.setdefault("nibabel", types.ModuleType("nibabel"))
    try:
        spec.loader.exec_module(mod)
    finally:
        if stub is not None and sys.modules.get("nibabel") is stub:
            del sys.modules["nibabel"]
    return mod


TE = _load_threshold_export()


def average_probabilities_of_record(arrays):
    """nnU-Net 2.8.1's ``nnunetv2.ensembling.ensemble.average_probabilities``, verbatim but for
    ``np.load(f)['probabilities']`` taking the arrays directly. The real function is checked in
    tests/test_inference_janus1l_nnunet.py, where nnU-Net is installed."""
    avg = None
    for a in arrays:
        if avg is None:
            avg = np.array(a)
            if avg.dtype != np.float32:
                avg = avg.astype(np.float32)
        else:
            avg += a
    avg /= len(arrays)
    return avg


def _softmax(logits):
    e = np.exp(logits - logits.max(0, keepdims=True))
    return (e / e.sum(0, keepdims=True)).astype(np.float32)


def fold_probabilities(seed, shape=(5, 9, 10, 11), scale=2.0):
    rng = np.random.default_rng(seed)
    return _softmax(rng.normal(size=shape).astype(np.float32) * scale)


def near_threshold(seed, t=T_C, shape=(5, 12, 13, 14)):
    """Probabilities whose foreground mass sits within float16's step of t, where float16 storage
    or a different fold average would change the label."""
    rng = np.random.default_rng(seed)
    fg = (t + rng.uniform(-3e-4, 3e-4, size=shape[1:])).astype(np.float32)
    split = rng.dirichlet(np.ones(shape[0] - 1), size=shape[1:]).astype(np.float32)
    probs = np.empty(shape, dtype=np.float32)
    probs[0] = 1 - fg
    probs[1:] = np.moveaxis(split, -1, 0) * fg
    return probs


def manifest(decode="fg_threshold", params=None, version="0.2.0"):
    return mf.parseManifest({
        "name": "janus1l", "version": "0.1.0", "title": "Janus 1-L", "description": "d",
        "released_at": "2026-12-25T00:00:00Z", "framework": "nnunetv2",
        "nnunet_version": "2.8.1", "dataset": "Dataset718_Janus1L",
        "trainer": "nnUNetTrainer_janus1l", "plans": "nnUNetResEncUNetPlans_60G_iso05",
        "configuration": "3d_fullres", "folds": [0, 1], "checkpoint": "checkpoint_final.pth",
        "labels": {"1": "LM", "2": "LAD", "3": "LCx", "4": "RCA"},
        "colors": {"1": [242, 64, 51], "2": [51, 179, 77], "3": [64, 115, 230],
                   "4": [242, 191, 38]},
        "inputs": {"modality": "CT", "spacing_note": "x"}, "decode": decode,
        **({"decode_params": params} if params is not None else {}),
        "min_module_version": version, "min_vram_gb": 8, "license": "x",
        "model_card": "MODEL_CARD.md",
        "files": {p: "0" * 64 for p in [
            "MODEL_CARD.md"] + ["nnunet_results/Dataset718_Janus1L/nnUNetTrainer_janus1l__"
                                "nnUNetResEncUNetPlans_60G_iso05__3d_fullres/" + f for f in (
                                    "plans.json", "dataset.json", "dataset_fingerprint.json",
                                    "fold_0/checkpoint_final.pth",
                                    "fold_1/checkpoint_final.pth")]},
    })


# ------------------------------------------------------------------ the decoder = the export


def test_fg_threshold_is_registered_with_its_run_recipe():
    dec = decoders.get("fg_threshold")
    assert "fg_threshold" in decoders.names()
    assert dec.needsProbabilities and not dec.passthrough
    assert dec.foldEnsemble == "softmax_mean" and dec.mirroring is False
    assert dec.float32Probabilities is True
    argmax = decoders.get("argmax")  # unchanged for Janus 0
    assert argmax.foldEnsemble == "nnunet" and argmax.mirroring is True
    assert argmax.float32Probabilities is False


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("t", sorted({T_C, 0.5, *GRID}))
def test_decode_equals_the_export_of_record(seed, t):
    """Bit for bit threshold_export.threshold: at t_C, at 0.5 (its argmax branch), on the grid."""
    prob = fold_probabilities(seed)
    got = decoders.get("fg_threshold").decode(None, prob, {"decode_params": {"t": t}})
    want = TE.threshold(prob, t)
    assert got.dtype == want.dtype == np.uint8
    np.testing.assert_array_equal(got, want)


@pytest.mark.parametrize("seed", range(4))
def test_decode_equals_the_export_at_the_threshold_edge(seed):
    prob = near_threshold(seed)
    got = decoders.get("fg_threshold").decode(None, prob, manifest(params={"t": T_C}))
    want = TE.threshold(prob, T_C)
    assert 0 < (want > 0).sum() < want.size  # the fixture straddles t
    np.testing.assert_array_equal(got, want)


def test_the_comparison_is_float32_as_in_the_export():
    """A voxel whose vessel mass is exactly float32(0.35) (0.34999999...) is vessel: the export
    compared float32 sums with t in float32 (numpy's scalar rule), not in float64."""
    prob = np.zeros((5, 1, 1, 2), dtype=np.float32)
    prob[0] = 1 - np.float32(T_C)
    prob[2, ..., 0] = np.float32(T_C)
    prob[3, ..., 1] = np.nextafter(np.float32(T_C), np.float32(0))
    got = decoders.get("fg_threshold").decode(None, prob, {"decode_params": {"t": T_C}})
    np.testing.assert_array_equal(got, TE.threshold(prob, T_C))
    assert got.ravel().tolist() == [2, 0]


def test_t_one_half_is_argmax_and_lower_t_only_adds_foreground():
    dec = decoders.get("fg_threshold")
    prob = fold_probabilities(11)
    np.testing.assert_array_equal(dec.decode(None, prob, {"decode_params": {"t": 0.5}}),
                                  prob.argmax(0))
    low = dec.decode(None, prob, {"decode_params": {"t": 0.3}}) > 0
    high = dec.decode(None, prob, {"decode_params": {"t": 0.4}}) > 0
    assert (high <= low).all() and low.sum() > high.sum()


# ------------------------------------------------------------------ the whole 1-L pipeline


@pytest.mark.parametrize("seed", range(3))
def test_softmax_mean_is_nnunet_ensemble_bit_for_bit(seed, tmp_path):
    f0, f1 = fold_probabilities(100 + seed), fold_probabilities(200 + seed)
    # nnU-Net round-trips each fold through its npz; np.savez_compressed is lossless.
    files = []
    for i, p in enumerate((f0, f1)):
        np.savez_compressed(tmp_path / f"f{i}.npz", probabilities=p)
        files.append(np.load(tmp_path / f"f{i}.npz")["probabilities"])
    want = average_probabilities_of_record(files)
    got = pw.softmaxMean(iter([f0.copy(), f1.copy()]))  # a generator, as the worker passes it
    assert got.dtype == np.float32
    assert got.tobytes() == want.tobytes()
    # Not nnU-Net's multi-fold predictor: that averages logits, which is a different model.
    logit_mean = _softmax((np.log(f0) + np.log(f1)) / 2)
    assert not np.array_equal(logit_mean, want)


@pytest.mark.parametrize("seed", range(3))
def test_module_labels_equal_the_1l_export_end_to_end(seed, tmp_path):
    """Per-fold probabilities -> the worker's mean and its probabilities.npz -> the module's
    decodeOutputs, against nnUNetv2_ensemble -> threshold_export at t_C."""
    f0, f1 = near_threshold(300 + seed), fold_probabilities(400 + seed, shape=(5, 12, 13, 14))
    f1 = (0.98 * f0 + 0.02 * f1).astype(np.float32)  # a second network close to the first
    want = TE.threshold(average_probabilities_of_record([f0, f1]), T_C)

    probs = pw.softmaxMean([f0.copy(), f1.copy()])
    labels = tmp_path / "labels.npy"
    np.save(labels, probs.argmax(0).astype(np.uint8))
    probPath = pw.writeProbabilities(probs, "zyx", str(tmp_path / pw.PROBABILITIES_NAME),
                                     "float32")
    out = runner.decodeOutputs({"labels": str(labels), "probabilities": probPath},
                               manifest(params={"t": T_C}))
    got = np.load(out)
    assert 0 < (want > 0).sum() < want.size
    np.testing.assert_array_equal(got, want)


def test_float16_probabilities_would_not_match(tmp_path):
    """Why the decoder asks for float32: the worker's default float16 file moves voxels that sit
    near t across it."""
    prob = near_threshold(7)
    want = TE.threshold(prob, T_C)
    p16 = pw.writeProbabilities(prob, "zyx", str(tmp_path / "p16.npz"))
    p32 = pw.writeProbabilities(prob, "zyx", str(tmp_path / "p32.npz"), "float32")
    dec = decoders.get("fg_threshold")
    m = manifest(params={"t": T_C})
    assert not np.array_equal(dec.decode(None, pw.readProbabilities(p16), m), want)
    np.testing.assert_array_equal(dec.decode(None, pw.readProbabilities(p32), m), want)


# ------------------------------------------------------------------ the run request and worker


def _cached(decode, params=None):
    return SimpleNamespace(manifest=manifest(decode, params, "0.2.0" if params else "0.1.0"),
                           modelFolder="/cache/m")


def test_request_carries_the_decoders_recipe():
    req = runner.requestFor("/in.nii.gz", "/out", _cached("fg_threshold", {"t": T_C}), "cuda",
                            pythonExe="py")
    assert req.needsProbabilities and req.disableMirroring
    assert req.foldEnsemble == "softmax_mean" and req.float32Probabilities
    assert req.folds == [0, 1]
    cmd = runner.Runner().buildCommand(req)
    assert cmd[cmd.index("--folds") + 1] == "0,1"
    assert cmd[cmd.index("--fold-ensemble") + 1] == "softmax_mean"
    assert "--no-mirroring" in cmd and "--float32-probabilities" in cmd and "--probabilities" in cmd
    # Janus 0 (argmax) runs as before.
    req0 = runner.requestFor("/in.nii.gz", "/out", _cached("argmax"), "cuda", pythonExe="py")
    assert not req0.disableMirroring and req0.foldEnsemble == "nnunet"
    cmd0 = runner.Runner().buildCommand(req0)
    assert not {"--fold-ensemble", "--no-mirroring", "--float32-probabilities"} & set(cmd0)


def test_request_refuses_bad_decode_params():
    with pytest.raises(runner.RunError, match="decode_params.t"):
        runner.requestFor("/in", "/out", _cached("fg_threshold", {"t": 1.5}), "cpu")
    cached = _cached("fg_threshold", {"t": T_C})
    cached.manifest.decode_params = {}
    with pytest.raises(runner.RunError, match="decode_params"):
        runner.requestFor("/in", "/out", cached, "cpu")


def test_worker_parses_the_new_flags():
    a = pw.buildParser().parse_args(["--input", "i", "--output-dir", "o"])
    assert a.fold_ensemble == "nnunet" and not a.float32_probabilities
    a = pw.buildParser().parse_args(["--input", "i", "--output-dir", "o", "--fold-ensemble",
                                     "softmax_mean", "--float32-probabilities"])
    assert a.fold_ensemble == "softmax_mean" and a.float32_probabilities


@pytest.fixture
def fake_nnunet(monkeypatch):
    """torch and nnU-Net stand-ins for ``runNnunet``: each predictor's fold gives fixed
    probabilities, and every predictor's settings are recorded."""
    made = []

    torch = types.ModuleType("torch")
    torch.serialization = SimpleNamespace(add_safe_globals=lambda g: None)
    torch.load = lambda *a, **k: None
    torch.cuda = SimpleNamespace(is_available=lambda: False)
    torch.device = lambda kind, *a: SimpleNamespace(type=kind)
    torch.set_num_threads = lambda n: None

    class LabelManager:
        @staticmethod
        def convert_probabilities_to_segmentation(p):
            return p.argmax(0).astype(np.uint8)

    class Predictor:
        def __init__(self, **kw):
            self.kw = kw
            self.label_manager = LabelManager()
            made.append(self)

        def initialize_from_trained_model_folder(self, folder, use_folds, checkpoint_name):
            self.folds = tuple(use_folds)

        def predict_single_npy_array(self, img, props, prev, out, probs):
            assert len(self.folds) == 1, "softmax_mean must run one fold at a time"
            p = fold_probabilities(500 + self.folds[0], shape=(5, 4, 5, 6))
            seg = p.argmax(0).astype(np.uint8)
            return (seg, p) if probs else seg

    class IO:
        def read_images(self, paths):
            return np.zeros((1, 4, 5, 6), np.float32), {"spacing": [1, 1, 1]}

        def write_seg(self, seg, path, props):
            np.save(path + ".npy", seg)

    pfr = types.ModuleType("nnunetv2.inference.predict_from_raw_data")
    pfr.nnUNetPredictor = Predictor
    sitk = types.ModuleType("nnunetv2.imageio.simpleitk_reader_writer")
    sitk.SimpleITKIO = IO
    for name, mod in {"torch": torch, "nnunetv2": types.ModuleType("nnunetv2"),
                      "nnunetv2.inference": types.ModuleType("nnunetv2.inference"),
                      "nnunetv2.imageio": types.ModuleType("nnunetv2.imageio"),
                      "nnunetv2.inference.predict_from_raw_data": pfr,
                      "nnunetv2.imageio.simpleitk_reader_writer": sitk}.items():
        monkeypatch.setitem(sys.modules, name, mod)
    sys.modules["nnunetv2.inference"].predict_from_raw_data = pfr
    sys.modules["nnunetv2.imageio"].simpleitk_reader_writer = sitk
    return made


def test_worker_runs_each_fold_alone_without_mirroring(fake_nnunet, tmp_path, capsys):
    args = pw.buildParser().parse_args([
        "--input", str(tmp_path / "ct.nii.gz"), "--output-dir", str(tmp_path),
        "--model-folder", str(tmp_path), "--folds", "0,1", "--probabilities",
        "--no-mirroring", "--fold-ensemble", "softmax_mean", "--float32-probabilities"])
    _labels, probPath, axes = pw.runNnunet(args)
    assert [p.folds for p in fake_nnunet] == [(0,), (1,)]
    assert all(p.kw["use_mirroring"] is False for p in fake_nnunet)
    with np.load(probPath) as z:
        got = z["probabilities"]
    want = average_probabilities_of_record(
        [fold_probabilities(500 + f, shape=(5, 4, 5, 6)) for f in (0, 1)])
    assert axes == "zyx" and got.dtype == np.float32 and got.tobytes() == want.tobytes()


def test_worker_default_is_nnunets_own_multi_fold_run(fake_nnunet, tmp_path, monkeypatch):
    def predict(self, img, props, prev, out, probs):
        p = fold_probabilities(9, shape=(5, 4, 5, 6))
        return (p.argmax(0), p) if probs else p.argmax(0)

    monkeypatch.setattr(sys.modules["nnunetv2.inference.predict_from_raw_data"].nnUNetPredictor,
                        "predict_single_npy_array", predict)
    args = pw.buildParser().parse_args([
        "--input", str(tmp_path / "ct.nii.gz"), "--output-dir", str(tmp_path),
        "--model-folder", str(tmp_path), "--folds", "0,1", "--probabilities"])
    _labels, probPath, _axes = pw.runNnunet(args)
    assert [p.folds for p in fake_nnunet] == [(0, 1)]
    assert fake_nnunet[0].kw["use_mirroring"] is True
    with np.load(probPath) as z:
        assert z["probabilities"].dtype == np.float16


# ------------------------------------------------------------------ manifest and parameters


def test_manifest_keeps_decode_params_and_old_manifests_have_none():
    assert manifest(params={"t": T_C}).decode_params == {"t": T_C}
    assert manifest("argmax", version="0.1.0").decode_params == {}
    with pytest.raises(mf.ManifestError, match="decode_params"):
        manifest(params=[0.35])


@pytest.mark.parametrize("params, ok", [
    ({"t": 0.35}, True), ({"t": 0.5}, True), ({"t": 1}, False), ({"t": 0}, False),
    ({"t": float("nan")}, False), ({"t": True}, False), ({"t": "0.35"}, False), ({}, False),
    (None, False), ({"t": 0.35, "x": 1}, False),
])
def test_fg_threshold_params(params, ok):
    assert (decoders.paramProblems("fg_threshold", params) == []) is ok


def test_argmax_takes_no_params():
    assert decoders.paramProblems("argmax", None) == []
    assert decoders.paramProblems("argmax", {}) == []
    assert decoders.paramProblems("argmax", {"t": 0.35})


def test_check_usable_new_old_and_bad_params():
    m = manifest(params={"t": T_C})
    mf.checkUsable(m, "0.2.0", decoders.names(), decoders.paramProblems)
    # A 0.1.0 module has no fg_threshold: "needs a newer Inference Engine".
    with pytest.raises(mf.ManifestError, match="needs a newer Inference Engine"):
        mf.checkUsable(m, "0.1.0", ["argmax"])
    with pytest.raises(mf.ManifestError, match="needs Inference Engine 0.2.0"):
        mf.checkUsable(m, "0.1.0", decoders.names())
    bad = manifest(params={"t": 2})
    with pytest.raises(mf.ManifestError, match="decoder settings"):
        mf.checkUsable(bad, "0.2.0", decoders.names(), decoders.paramProblems)


def test_the_module_checks_params_before_every_use():
    src = (_MODULE / "InferenceEngine.py").read_text(encoding="utf-8")
    assert src.count("mf.checkUsable(") == 1  # only in InferenceLogic.checkUsable
    assert "decoders.paramProblems" in src
    assert src.count("self.checkUsable(") >= 3


def test_the_module_rule_is_the_servers_rule():
    """The module's parameter check and the shared validator (inference_bundle) agree."""
    from inference_bundle import decode_param_problems

    for decode in ("argmax", "fg_threshold"):
        for params in (None, {}, {"t": 0.35}, {"t": 0.5}, {"t": 1.0}, {"t": -1}, {"t": "x"},
                       {"t": float("inf")}, {"t": 0.35, "y": 2}, [1]):
            assert bool(decode_param_problems(decode, params)) == bool(
                decoders.paramProblems(decode, params)), (decode, params)


def test_rule_t_pins_t_c():
    """t in models/janus1l.toml is t_C as #302 posted it (rule_t.json chose 0.35)."""
    try:
        import tomllib
    except ImportError:  # pragma: no cover
        import tomli as tomllib
    conf = tomllib.loads((REPO / "models" / "janus1l.toml").read_text(encoding="utf-8"))
    assert conf["decode"] == "fg_threshold" and conf["decode_params"] == {"t": T_C}
    assert conf["model"]["folds"] == [0, 1]
    assert "ade15de8516d61885b4e63c9bf9d7dc8f0c0eb7143636e452f1ad3d83d324853" in (
        REPO / "models" / "janus1l.toml").read_text(encoding="utf-8")
