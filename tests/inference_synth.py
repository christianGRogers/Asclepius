"""A small fake Inference Engine bundle (D66) for the tests: real layout, fake weights
(a torch-style zip whose pickle passes the allowlist scan)."""

import collections
import hashlib
import io
import json
import pickle
import zipfile


def checkpoint(fold=0, payload=None):
    """A stand-in ``checkpoint_final.pth``: a torch-style zip whose ``data.pkl`` names
    only an allowed global (``collections.OrderedDict``). ``payload``: any object to
    pickle instead, to make a refused checkpoint."""
    obj = payload if payload is not None else {
        "network_weights": collections.OrderedDict([("w", fold)]), "current_epoch": 1,
        "trainer_name": "nnUNetTrainer", "inference_allowed_mirroring_axes": (0, 1, 2)}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("archive/data.pkl", pickle.dumps(obj, protocol=2))
        zf.writestr("archive/byteorder", b"little")
        zf.writestr("archive/version", b"3\n")
    return buf.getvalue()


def manifest(name="janus0", version="1.0.0", **overrides):
    m = {
        "name": name, "version": version, "title": "Janus 0",
        "description": "A test model.", "released_at": "2026-12-20T12:00:00Z",
        "framework": "nnunetv2", "nnunet_version": "2.6.2",
        "dataset": "Dataset900_Test", "trainer": "nnUNetTrainer", "plans": "nnUNetPlans",
        "configuration": "3d_fullres", "folds": [0], "checkpoint": "checkpoint_final.pth",
        "labels": {"1": "LM", "2": "LAD"}, "colors": {"1": [255, 0, 0], "2": [0, 255, 0]},
        "inputs": {"modality": "CT", "spacing_note": "any; resampled by nnU-Net"},
        "decode": "argmax", "min_module_version": "0.1.0", "min_vram_gb": 4,
        "license": "CC-BY-NC-4.0", "model_card": "MODEL_CARD.md", "files": {},
    }
    m.update(overrides)
    return m


def dataset_json(labels):
    """nnU-Net's ``dataset.json`` for manifest ``labels`` (D68: they must match)."""
    names = {"background": 0}
    for value, name in labels.items():
        try:
            names[name] = int(value) if str(value).isascii() else value
        except (TypeError, ValueError):
            pass  # an invalid manifest label: validate_manifest reports it

    return json.dumps({"labels": names, "numTraining": 3,
                       "channel_names": {"0": "CT"}}).encode("utf-8")


def contents(m):
    """The files a bundle for manifest ``m`` holds (beside model.json)."""
    base = "nnunet_results/{dataset}/{trainer}__{plans}__{configuration}".format(**m)
    out = {"MODEL_CARD.md": b"# Janus 0\n\nTest card.\n",
           base + "/plans.json": b'{"plans": 1}',
           base + "/dataset.json": dataset_json(m["labels"]) if isinstance(m.get("labels"), dict)
           else b'{"labels": {}}',
           base + "/dataset_fingerprint.json": b"{}"}
    for fold in m["folds"]:
        out[f"{base}/fold_{fold}/{m['checkpoint']}"] = checkpoint(fold)
    return out


def bundle(m=None, extra=None, tamper=None, drop=None, raw_manifest=None):
    """The zip as bytes. ``extra``: more files (unlisted); ``tamper``: a path whose bytes
    change after hashing; ``drop``: a listed path left out of the zip."""
    m = dict(m or manifest())
    files = contents(m)
    if not m.get("files"):
        m["files"] = {p: hashlib.sha256(b).hexdigest() for p, b in files.items()}
    if tamper:
        files[tamper] = files[tamper] + b"tampered"
    if drop:
        files.pop(drop)
    files.update(extra or {})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("model.json", raw_manifest if raw_manifest is not None else json.dumps(m))
        for path, data in files.items():
            zf.writestr(path, data)
    return buf.getvalue()
