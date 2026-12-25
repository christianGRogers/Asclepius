"""The #448 end-to-end test's toy model: a tiny **real** nnU-Net v2 model, trained for three
short epochs on CPU by nnU-Net's own stock ``nnUNetTrainer`` on a synthetic dataset.

Why real and not a hand-made checkpoint: the end-to-end test must prove that the bundle
``model-release package`` writes is one the module's runner can load and predict with
through nnU-Net, and that the pickle scan passes what nnU-Net 2.8.1 really saves. Only a
checkpoint written by nnU-Net's ``save_checkpoint``, with plans from nnU-Net's own planner,
proves both.

* **Data:** three 32^3 synthetic "CTs" (no patient data): background -100 HU with noise,
  a bright cube (label 1, ``LM``) and a dimmer ball (label 2, ``LAD``). The cases are named
  ``c0001``, ``c0005`` and ``c0009``: ImageCAS-X train names that no release rule refuses,
  because ``model-release package`` runs the release guard over the training ledger and an
  unknown name is refused. No image of those cases is used: the names only.
* **Ledger:** ``splits_final.json`` is written by hand (one fold: train c0001 + c0005,
  validate c0009): nnU-Net's own five-fold split needs five cases.
* **Training:** three epochs of 25 iterations (three validation iterations each), ending in
  nnU-Net's own ``checkpoint_final.pth``. About a minute on a CI runner; enough that the
  model finds both structures, so the test can check the labels it predicts.

Built once into a cache folder (CI caches it, keyed on this file's hash), then reused:
``build(cache_dir)`` returns the paths, building only when ``READY`` is missing.

Run by hand: ``python tests/inference_e2e_model.py <cache_dir>``.
"""

import json
import os
import shutil
import sys
from pathlib import Path

DATASET_ID = 990
DATASET = f"Dataset{DATASET_ID}_E2EToy"
TRAINER = "nnUNetTrainer"
PLANS = "nnUNetPlans"
CONFIGURATION = "3d_fullres"
CASES = ("c0001", "c0005", "c0009")
LABELS = {"background": 0, "LM": 1, "LAD": 2}
SHAPE = (32, 32, 32)
READY = "READY"
#: The release the tests package it as (``models/<name>.toml`` is :data:`TOML`).
NAME, VERSION = "e2etoy", "0.1.0"
RELEASED_AT = "2026-12-25T12:00:00Z"
#: Bumped when what this builds changes (CI's cache key is this file's hash anyway).
BUILD_VERSION = "1"


TOML = """
name = "{name}"
version = "{version}"
title = "End-to-end toy model"
description = "A tiny nnU-Net model trained on synthetic volumes, for the #448 test only."
decode = "argmax"
license = "CC-BY-4.0"
min_module_version = "0.1.0"
min_vram_gb = 1

[model]
nnunet_version = "2.8.1"
dataset = "{dataset}"
trainer = "nnUNetTrainer"
plans = "nnUNetPlans"
configuration = "3d_fullres"
folds = [0]

[labels]
"1" = "LM"
"2" = "LAD"

[colors]
"1" = [242, 64, 51]
"2" = [51, 179, 77]

[inputs]
modality = "CT"
spacing_note = "Synthetic 1 mm volumes."

[ledger]
splits = "{dataset}/splits_final.json"

[card]
intended_use = "Testing the Inference Engine chain. Not a medical model."
training_data = "Three synthetic volumes; no patient data."
limitations = "Recognises a bright cube and a dimmer ball, nothing else."
evaluation = "The #448 end-to-end test."
"""


def synthetic_case(seed, shape=SHAPE):
    """``(image int16, label uint8)`` in z, y, x. Deterministic for a seed."""
    import numpy as np

    rng = np.random.default_rng(seed)
    img = rng.normal(-100.0, 20.0, size=shape)
    lab = np.zeros(shape, dtype=np.uint8)
    z, y, x = np.indices(shape)
    o = 3 + seed % 4                                    # cases differ a little
    cube = (z >= o) & (z < o + 10) & (y >= o) & (y < o + 10) & (x >= o) & (x < o + 10)
    c = 21 - seed % 3
    ball = (z - c) ** 2 + (y - c) ** 2 + (x - c) ** 2 <= 36
    img[cube] += 600.0
    img[ball] += 350.0
    lab[ball] = 2
    lab[cube] = 1
    return img.astype(np.int16), lab


def write_nifti(array_zyx, path, spacing=(1.0, 1.0, 1.0)):
    import SimpleITK as sitk

    im = sitk.GetImageFromArray(array_zyx)
    im.SetSpacing(spacing)
    sitk.WriteImage(im, str(path))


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
        "probe": root / "probe_0000.nii.gz",
        "ready": root / READY,
    }


def _env(p):
    os.environ["nnUNet_raw"] = str(p["raw"])
    os.environ["nnUNet_preprocessed"] = str(p["preprocessed"])
    os.environ["nnUNet_results"] = str(p["results"])
    # One process, no torch.compile: small, deterministic enough, CI-friendly.
    # nnUNet_n_proc_DA=0 (no augmentation workers) is set for training only: the planner
    # passes it to torch.set_num_threads, which refuses 0.
    os.environ["nnUNet_n_proc_DA"] = "1"
    os.environ.setdefault("nnUNet_compile", "false")
    os.environ.setdefault("nnUNet_def_n_proc", "1")


def build(cache_dir, log=print):
    """The toy model in ``cache_dir`` (built if missing). Returns :func:`paths`."""
    p = paths(cache_dir)
    if p["ready"].is_file() and (p["trainer_dir"] / "fold_0" / "checkpoint_final.pth").is_file():
        return p
    for key in ("raw", "preprocessed", "results"):
        shutil.rmtree(p[key], ignore_errors=True)
    _env(p)

    import torch

    torch.manual_seed(0)
    raw = p["raw"] / DATASET
    (raw / "imagesTr").mkdir(parents=True)
    (raw / "labelsTr").mkdir(parents=True)
    for i, case in enumerate(CASES):
        img, lab = synthetic_case(i)
        write_nifti(img, raw / "imagesTr" / f"{case}_0000.nii.gz")
        write_nifti(lab, raw / "labelsTr" / f"{case}.nii.gz")
    (raw / "dataset.json").write_text(json.dumps({
        "channel_names": {"0": "CT"}, "labels": LABELS, "numTraining": len(CASES),
        "file_ending": ".nii.gz", "name": DATASET,
    }, indent=1))
    # A volume none of the training cases is: what the test segments.
    img, _ = synthetic_case(7)
    write_nifti(img, p["probe"])

    from nnunetv2.experiment_planning.plan_and_preprocess_api import (
        extract_fingerprints,
        plan_experiments,
        preprocess,
    )

    log("toy model: fingerprint, plans, preprocessing")
    extract_fingerprints([DATASET_ID], check_dataset_integrity=True, clean=True, verbose=False)
    plan_experiments([DATASET_ID])
    preprocess([DATASET_ID], configurations=(CONFIGURATION,), num_processes=(1,), verbose=False)
    p["splits"].write_text(json.dumps([{"train": list(CASES[:2]), "val": [CASES[2]]}]))

    from batchgenerators.utilities.file_and_folder_operations import load_json
    from nnunetv2.training.nnUNetTrainer.nnUNetTrainer import nnUNetTrainer

    pre = p["preprocessed"] / DATASET
    plans = load_json(str(pre / f"{PLANS}.json"))
    dataset_json = load_json(str(pre / "dataset.json"))
    plans["continue_training"] = False      # nnU-Net 2.8.1's run_training entry sets this
    log("toy model: training three short epochs on CPU")
    os.environ["nnUNet_n_proc_DA"] = "0"
    trainer = nnUNetTrainer(plans, CONFIGURATION, 0, dataset_json, torch.device("cpu"))
    trainer.num_epochs = 3
    trainer.num_iterations_per_epoch = 25
    trainer.num_val_iterations_per_epoch = 3
    trainer.run_training()

    td = p["trainer_dir"]
    for f in ("plans.json", "dataset.json", "dataset_fingerprint.json",
              "fold_0/checkpoint_final.pth"):
        if not (td / f).is_file():
            raise RuntimeError(f"nnU-Net did not write {td / f}")
    # Keep only what the bundle needs: the rest (validation outputs, logs, progress
    # plots, the best checkpoint) would be refused by package's exact file set anyway.
    for extra in (td / "fold_0").iterdir():
        if extra.name != "checkpoint_final.pth":
            shutil.rmtree(extra) if extra.is_dir() else extra.unlink()
    p["ready"].write_text(json.dumps({"build_version": BUILD_VERSION}) + "\n")
    return p


def package_bundle(p, out, log=lambda *a: None):
    """``model-release package`` of the built model ``p`` into ``out``, as the lead runs it
    (the release guard, the pickle scan, the exact file set). Returns package's record."""
    from modelrelease import package as pk

    out = Path(out)
    toml = out / "models" / f"{NAME}.toml"
    toml.parent.mkdir(parents=True, exist_ok=True)
    toml.write_text(TOML.format(name=NAME, version=VERSION, dataset=DATASET))
    return pk.package(NAME, results=p["results"], out=out / "bundle", splits=p["splits"],
                      released_at=RELEASED_AT, check_tags=False, toml=toml, log=log)


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("cache_dir", nargs="?", default="inference-e2e-model")
    ap.add_argument("--package", metavar="OUT",
                    help="also package it with model-release into OUT/bundle")
    args = ap.parse_args()
    built = build(args.cache_dir)
    print("built", built["trainer_dir"])
    if args.package:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
        record = package_bundle(built, args.package, log=print)
        print("packaged", record["bundle"], record["sha256"])
