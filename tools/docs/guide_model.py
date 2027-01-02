"""The Inference Engine guide's demo model: a real nnU-Net v2 model overfit on the one
guide case, so that a real run on that scan gives a result that lines up with its arteries.

    python tools/docs/guide_model.py OUTDIR/heart.nii.gz OUTDIR/heart-classes.nii.gz CACHE

Inputs are what ``tools/docs/guide_seed.py`` writes: ImageCAS 0011 (``c0010``) cropped to
the coronary tree, and its ImageCAS-X annotation in SegQueue's four classes. The model is
trained on **this one scan only**, by nnU-Net's own stock ``nnUNetTrainer`` on CPU, and is
validated on the same scan: it is not a medical model and says so in its card. The guide
shows it run on the scan it was trained on, and says that too.

* Both volumes are resampled to 0.8 mm (linear for the CT, nearest for the label), so the
  plans, the training and a CPU run stay small; nnU-Net resamples the module's input to
  that spacing by itself.
* nnU-Net's own plans, with a 64^3 patch and a five-stage network of 16 to 256 features
  (``PATCH``, ``FEATURES``) in place of the planned ones.
* The ledger is ``splits_final.json``: train ``c0010``, validate ``c0010``.
  ``model-release package`` runs the release guard over it, and ``c0010`` passes.
* The trainer's epochs and iterations come from ``--epochs`` and ``--iterations``. Every
  training patch is drawn around annotated vessel (``oversample_foreground_percent`` 1.0):
  the arteries are under 0.1% of the crop, and with nnU-Net's default of one patch in
  three the net learns to predict background only in a CPU-sized run.
* No data augmentation (``without_augmentation``): the model's only job is to reproduce
  this one scan, and nnU-Net's rotations, scaling and elastic deformations kept a 5000
  iteration CPU run from learning the left main at all. The trainer is still nnU-Net's
  stock ``nnUNetTrainer`` (its transforms are swapped on the instance, for training only),
  so the checkpoint loads in any nnU-Net 2.8.1 install, as the Inference Engine needs.
  Trained without flips, it must not be run mirrored either: the checkpoint says so
  (``inference_allowed_mirroring_axes`` None), or the mirrored test-time passes average
  the arteries away.
* After training, the model is run on its own scan and the build fails unless every class
  reaches ``MIN_DICE`` (``check``): the guide's result picture must show arteries.

Built once into ``CACHE`` and reused (``READY``); ``tools/docs/guide_server.py
--model-cache CACHE`` releases it. Needs torch (CPU), nnunetv2 2.8.1, SimpleITK.
"""

import argparse
import json
import os
import shutil
from pathlib import Path

DATASET_ID = 991
DATASET = f"Dataset{DATASET_ID}_GuideDemo"
TRAINER = "nnUNetTrainer"
PLANS = "nnUNetPlans"
CONFIGURATION = "3d_fullres"
CASE = "c0010"
LABELS = {"background": 0, "LM": 1, "LAD": 2, "LCx": 3, "RCA": 4}
SPACING_MM = 0.8
#: A smaller network and patch than nnU-Net plans for this volume, so CPU training and
#: the guide's CPU run take minutes per hundred iterations, not hours.
PATCH = [64, 64, 64]
FEATURES = [16, 32, 64, 128, 256]
READY = "READY"
#: The Dice each class must reach on the training scan itself before the model is used.
MIN_DICE = 0.5


def paths(cache_dir):
    root = Path(cache_dir)
    results = root / "nnunet_results"
    return {
        "root": root,
        "raw": root / "nnunet_raw",
        "preprocessed": root / "nnunet_preprocessed",
        "results": results,
        "trainer_dir": results / DATASET / f"{TRAINER}__{PLANS}__{CONFIGURATION}",
        "splits": root / "nnunet_preprocessed" / DATASET / "splits_final.json",
        "ready": root / READY,
    }


def resample(image, spacing, nearest):
    import SimpleITK as sitk

    size = [int(round(n * s / spacing)) for n, s in zip(image.GetSize(), image.GetSpacing())]
    return sitk.Resample(image, size, sitk.Transform(), sitk.sitkNearestNeighbor if nearest
                         else sitk.sitkLinear, image.GetOrigin(), (spacing,) * 3,
                         image.GetDirection(), 0 if nearest else -1024, image.GetPixelID())


def small_plans(path):
    """Shrink the 3d_fullres network and patch in nnU-Net's plans file, in place."""
    plans = json.loads(path.read_text())
    cfg = plans["configurations"][CONFIGURATION]
    arch = cfg["architecture"]["arch_kwargs"]
    n = len(FEATURES)
    cfg["patch_size"] = list(PATCH)
    cfg["batch_size"] = 2
    arch.update(n_stages=n, features_per_stage=list(FEATURES),
                kernel_sizes=[[3, 3, 3]] * n, strides=[[1, 1, 1]] + [[2, 2, 2]] * (n - 1),
                n_conv_per_stage=[2] * n, n_conv_per_stage_decoder=[2] * (n - 1))
    path.write_text(json.dumps(plans, indent=1))


def without_augmentation(trainer):
    """Train ``trainer`` on plain patches: its validation transforms, at the patch size."""
    configure = trainer.configure_rotation_dummyDA_mirroring_and_inital_patch_size

    def plain_patches():
        rotation, dummy_2d, _, _ = configure()
        trainer.inference_allowed_mirroring_axes = None
        return rotation, dummy_2d, tuple(trainer.configuration_manager.patch_size), None

    def plain_transforms(patch_size, rotation, deep_supervision_scales, mirror_axes, dummy_2d,
                         use_mask_for_norm=None, is_cascaded=False, foreground_labels=None,
                         regions=None, ignore_label=None):
        return trainer.get_validation_transforms(
            deep_supervision_scales, is_cascaded=is_cascaded,
            foreground_labels=foreground_labels, regions=regions, ignore_label=ignore_label)

    trainer.configure_rotation_dummyDA_mirroring_and_inital_patch_size = plain_patches
    trainer.get_training_transforms = plain_transforms
    return trainer


def build(ct, label, cache_dir, epochs=100, iterations=50, log=print):
    p = paths(cache_dir)
    if p["ready"].is_file() and (p["trainer_dir"] / "fold_0" / "checkpoint_final.pth").is_file():
        return p
    for key in ("raw", "preprocessed", "results"):
        shutil.rmtree(p[key], ignore_errors=True)
    os.environ.update(nnUNet_raw=str(p["raw"]), nnUNet_preprocessed=str(p["preprocessed"]),
                      nnUNet_results=str(p["results"]), nnUNet_n_proc_DA="1")
    os.environ.setdefault("nnUNet_compile", "false")
    os.environ.setdefault("nnUNet_def_n_proc", "1")

    import SimpleITK as sitk
    import torch

    torch.manual_seed(0)
    raw = p["raw"] / DATASET
    (raw / "imagesTr").mkdir(parents=True)
    (raw / "labelsTr").mkdir(parents=True)
    sitk.WriteImage(resample(sitk.ReadImage(str(ct)), SPACING_MM, False),
                    str(raw / "imagesTr" / f"{CASE}_0000.nii.gz"), True)
    sitk.WriteImage(resample(sitk.ReadImage(str(label)), SPACING_MM, True),
                    str(raw / "labelsTr" / f"{CASE}.nii.gz"), True)
    (raw / "dataset.json").write_text(json.dumps({
        "channel_names": {"0": "CT"}, "labels": LABELS, "numTraining": 1,
        "file_ending": ".nii.gz", "name": DATASET,
    }, indent=1))

    from nnunetv2.experiment_planning.plan_and_preprocess_api import (
        extract_fingerprints,
        plan_experiments,
        preprocess,
    )

    log("guide model: fingerprint, plans, preprocessing")
    extract_fingerprints([DATASET_ID], check_dataset_integrity=True, clean=True, verbose=False)
    plan_experiments([DATASET_ID])
    small_plans(p["preprocessed"] / DATASET / f"{PLANS}.json")
    preprocess([DATASET_ID], configurations=(CONFIGURATION,), num_processes=(1,), verbose=False)
    p["splits"].write_text(json.dumps([{"train": [CASE], "val": [CASE]}]))

    from batchgenerators.utilities.file_and_folder_operations import load_json
    from nnunetv2.training.nnUNetTrainer.nnUNetTrainer import nnUNetTrainer

    pre = p["preprocessed"] / DATASET
    plans = load_json(str(pre / f"{PLANS}.json"))
    dataset_json = load_json(str(pre / "dataset.json"))
    plans["continue_training"] = False
    cfg = plans["configurations"][CONFIGURATION]
    log(f"guide model: patch {cfg['patch_size']}, batch {cfg['batch_size']}, "
        f"spacing {cfg['spacing']}; training {epochs} x {iterations} on CPU")
    trainer = nnUNetTrainer(plans, CONFIGURATION, 0, dataset_json, torch.device("cpu"))
    trainer.num_epochs = epochs
    trainer.num_iterations_per_epoch = iterations
    trainer.num_val_iterations_per_epoch = 2
    trainer.oversample_foreground_percent = 1.0
    without_augmentation(trainer).run_training()

    td = p["trainer_dir"]
    for f in ("plans.json", "dataset.json", "dataset_fingerprint.json",
              "fold_0/checkpoint_final.pth"):
        if not (td / f).is_file():
            raise RuntimeError(f"guide model: nnU-Net did not write {td / f}")
    scores = check(p, raw / "imagesTr", raw / "labelsTr" / f"{CASE}.nii.gz", log)
    p["ready"].write_text(f"{epochs}x{iterations} dice {scores}\n")
    return p


def dice_by_class(pred, truth):
    """``{label name: Dice}`` for the foreground classes of two label arrays."""
    out = {}
    for name, value in LABELS.items():
        if value:
            a, b = pred == value, truth == value
            total = int(a.sum() + b.sum())
            out[name] = round(2 * int((a & b).sum()) / total, 3) if total else 0.0
    return out


def check(p, images, label, log=print):
    """Run the trained model on its own scan as the Inference Engine does (mirroring allowed
    where the checkpoint allows it); refuse it unless every class reaches MIN_DICE."""
    import tempfile

    import SimpleITK as sitk
    import torch
    from nnunetv2.inference.predict_from_raw_data import nnUNetPredictor

    predictor = nnUNetPredictor(tile_step_size=0.5, use_gaussian=True, use_mirroring=True,
                                device=torch.device("cpu"), verbose=False,
                                allow_tqdm=False)
    predictor.initialize_from_trained_model_folder(str(p["trainer_dir"]), (0,),
                                                   "checkpoint_final.pth")
    with tempfile.TemporaryDirectory() as out:
        predictor.predict_from_files(str(images), out, save_probabilities=False,
                                     overwrite=True, num_processes_preprocessing=1,
                                     num_processes_segmentation_export=1)
        pred = sitk.GetArrayFromImage(sitk.ReadImage(str(Path(out) / f"{CASE}.nii.gz")))
    scores = dice_by_class(pred, sitk.GetArrayFromImage(sitk.ReadImage(str(label))))
    log(f"guide model: Dice on its own scan {scores}")
    low = {k: v for k, v in scores.items() if v < MIN_DICE}
    if low:
        raise RuntimeError(f"guide model: classes below Dice {MIN_DICE} on its own scan: {low}")
    return scores


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("ct", type=Path)
    ap.add_argument("label", type=Path)
    ap.add_argument("cache", type=Path)
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--iterations", type=int, default=50)
    args = ap.parse_args(argv)
    p = build(args.ct, args.label, args.cache, args.epochs, args.iterations)
    print("ready:", p["trainer_dir"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
