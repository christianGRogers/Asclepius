"""Janus 1-L's training rules, torch-free (so CI tests them without torch): the D45
split, the tuning 60 and the fold val of L-A21 (the 10 lowest-id tuning cases), and the key test
the trainer runs on what nnU-Net is about to read. Used by
:mod:`segtrain.nnunet_ext.nnUNetTrainer_janus1l` and by ``trillium/janus1l`` (#306)."""

from __future__ import annotations

import hashlib
import json
import os

from segtrain.nnunet_ext.janus1f_rules import SPLIT_PATH, load_split  # noqa: F401  (the one split)

_REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
#: Crucible's Job 0 lists (tuning 60 = dev 44 + the 16 open-36 cases D45 sends to training)
LISTS_PATH = os.path.join(_REPO, "experiments", "Crucible", "j1l_r1", "lists.json")
#: sha256 of the sorted tuning-60 ids joined by newlines, and of the 10 lowest (fold val, L-A21)
TUNING60_SHA256 = "0225044b6d310ac75823f807d021146f1be9dfbe3becb247863357ce76acb2d5"
VAL10_SHA256 = "cc9e98d0bcd627395aee986ae702bdb940cbef298fdca44d1a46069c582ce689"
J1L_EPOCHS = 250


def ids_sha256(ids) -> str:
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()


def tuning60(split: dict | None = None, path: str = LISTS_PATH) -> list:
    """The tuning 60, pinned, and inside the D45 620."""
    with open(path) as fh:
        ids = sorted(json.load(fh)["tuning60"])
    if ids_sha256(ids) != TUNING60_SHA256 or len(ids) != 60:
        raise RuntimeError(
            f"{path}: the tuning 60 are not the pinned set {TUNING60_SHA256[:8]}...; refusing"
        )
    split = split or load_split()
    if not set(ids) <= set(split["train620"]):
        raise RuntimeError("the tuning 60 are not inside the D45 620; refusing")
    return ids


def val10(split: dict | None = None) -> list:
    """L-A21: nnU-Net's fold val = the 10 lowest-id tuning cases (in-sample display only)."""
    v = tuning60(split)[:10]
    if ids_sha256(v) != VAL10_SHA256:
        raise RuntimeError("the fold val is not the pinned 10 lowest-id tuning cases; refusing")
    return v


def check_keys(tr_keys, val_keys, split: dict) -> None:
    """On what nnU-Net is about to read: train = the 620, val = val10, no locked-100 id anywhere."""
    locked = set(split["locked100"])
    bad = sorted((set(tr_keys) | set(val_keys)) & locked)
    if bad:
        raise RuntimeError(f"refusing to train: locked-100 id(s) in the split: {bad[:3]} (L-A21)")
    if sorted(tr_keys) != sorted(split["train620"]):
        raise RuntimeError("refusing to train: the training keys are not the D45 620")
    if sorted(val_keys) != val10(split):
        raise RuntimeError("refusing to train: val is not the 10 lowest-id tuning cases (L-A21)")
