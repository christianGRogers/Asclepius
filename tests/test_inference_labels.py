"""D68 part 2 (#461): a bundle's ``labels`` must equal its own nnU-Net ``dataset.json``.

One function, ``inference_bundle.label_mismatch``, decides the match; ``model-release
package`` (``tests/test_model_release_package.py``), the server's ``check_bundle`` and the
Slicer module's cache check all refuse with it. This file covers the function, the server
check and the module."""

import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

_TESTS = Path(__file__).resolve().parent
_MODULE = _TESTS.parent / "slicer" / "InferenceEngine"
for p in (_TESTS, _MODULE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import inference_synth  # noqa: E402
from inference_fake import buildModelBundle  # noqa: E402
from InferenceEngineLib import manifest as mf  # noqa: E402
from InferenceEngineLib.modelcache import CacheError, ModelCache  # noqa: E402

from inference_bundle import check_bundle, label_mismatch  # noqa: E402
from inference_bundle.labels import expected_labels  # noqa: E402

DS = {"labels": {"background": 0, "LM": 1, "LAD": 2}}


# ----------------------------------------------------------------- the match


def test_matching_labels_pass():
    assert label_mismatch({"1": "LM", "2": "LAD"}, DS) == []


def test_int_keys_are_read_as_strings():
    assert label_mismatch({1: "LM", 2: "LAD"}, DS) == []


def test_background_and_ignore_are_left_out():
    ds = {"labels": {"background": 0, "LM": 1, "LAD": 2, "ignore": 3}}
    assert expected_labels(ds) == ({"1": "LM", "2": "LAD"}, [])
    assert label_mismatch({"1": "LM", "2": "LAD"}, ds) == []


def test_swapped_labels_are_refused():
    errors = label_mismatch({"1": "LAD", "2": "LM"}, DS)
    assert errors == ["label 1 is 'LAD' in model.json but 'LM' in dataset.json",
                      "label 2 is 'LM' in model.json but 'LAD' in dataset.json"]


def test_a_label_left_out_is_refused():
    assert label_mismatch({"1": "LM"}, DS) == [
        "label 2 ('LAD') is in dataset.json but not in model.json labels"]


def test_an_extra_label_is_refused():
    assert label_mismatch({"1": "LM", "2": "LAD", "3": "LCx"}, DS) == [
        "label 3 ('LCx') is in model.json labels but not in dataset.json"]


def test_janus0_matches_what_icx4_trains():
    """models/janus0.toml's labels against trillium/icx4's dataset.json labels."""
    from modelrelease import spec

    conf = spec.load_toml(spec.find_toml(spec.repo_root(None), "janus0"))
    icx4 = {"labels": {"background": 0, "LM": 1, "LAD": 2, "LCx": 3, "RCA": 4}}
    assert label_mismatch(conf["labels"], icx4) == []


@pytest.mark.parametrize("ds, needle", [
    ({}, "no labels"),
    ({"labels": {}}, "no labels"),
    ([], "not a JSON object"),
    ({"labels": {"background": 0, "tumor": [1, 2]}}, "region-based"),
    ({"labels": {"background": 0, "LM": "1"}}, "not a label number"),
    ({"labels": {"background": 0, "LM": True}}, "not a label number"),
    ({"labels": {"background": 0, "LM": 1, "LAD": 1}}, "two names"),
])
def test_a_dataset_json_without_usable_labels_is_refused(ds, needle):
    errors = label_mismatch({"1": "LM"}, ds)
    assert errors and needle in errors[0]


# ---------------------------------------------------------------- the server


def _bundle_with_dataset(labels_in_manifest, dataset):
    m = inference_synth.manifest(labels=labels_in_manifest,
                                 colors={k: [1, 2, 3] for k in labels_in_manifest})
    files = inference_synth.contents(m)
    run = [p for p in files if p.endswith("/dataset.json")][0]
    files[run] = json.dumps(dataset).encode()
    m["files"] = {p: hashlib.sha256(b).hexdigest() for p, b in files.items()}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("model.json", json.dumps(m))
        for p, b in files.items():
            zf.writestr(p, b)
    return buf.getvalue()


def test_check_bundle_accepts_matching_labels():
    _man, errors = check_bundle(io.BytesIO(inference_synth.bundle()))
    assert errors == []


def test_check_bundle_refuses_labels_that_differ_from_dataset_json():
    data = _bundle_with_dataset({"1": "LAD", "2": "LM"}, DS)
    _man, errors = check_bundle(io.BytesIO(data))
    assert errors and all("labels differ from" in e and "dataset.json" in e for e in errors)
    assert any("label 1 is 'LAD' in model.json but 'LM'" in e for e in errors)


def test_check_bundle_refuses_a_dataset_json_without_labels():
    m = inference_synth.manifest()
    run = [p for p in inference_synth.contents(m) if p.endswith("/dataset.json")][0]
    data = _bundle_with_dataset(m["labels"], {})
    _man, errors = check_bundle(io.BytesIO(data))
    assert any(run in e and "no labels" in e for e in errors)


# ---------------------------------------------------------------- the module


def test_module_installs_a_matching_bundle(tmp_path):
    b = buildModelBundle(str(tmp_path / "b"))
    cached = ModelCache(str(tmp_path / "cache")).installZip(b.zipPath)
    assert cached.manifest.labels == {1: "vessel", 2: "heart"}


def test_module_refuses_labels_that_differ_from_dataset_json(tmp_path):
    b = buildModelBundle(str(tmp_path / "b"), manifestOverrides={
        "labels": {"1": "heart", "2": "vessel"}})
    cache = ModelCache(str(tmp_path / "cache"))
    with pytest.raises(CacheError, match="labels do not match what it was trained on"):
        cache.installZip(b.zipPath)
    assert not cache.isReady("tinymodel", "1.0.0")


def test_module_refuses_a_label_the_manifest_leaves_out(tmp_path):
    b = buildModelBundle(str(tmp_path / "b"), manifestOverrides={
        "labels": {"1": "vessel"}, "colors": {"1": [1, 2, 3]}})
    with pytest.raises(CacheError, match="label 2"):
        ModelCache(str(tmp_path / "cache")).installZip(b.zipPath)


def test_module_verify_rechecks_the_labels(tmp_path, monkeypatch):
    b = buildModelBundle(str(tmp_path / "b"))
    cache = ModelCache(str(tmp_path / "cache"))
    cache.installZip(b.zipPath)
    cache.verify("tinymodel", "1.0.0")
    real = mf.parseManifest

    def swapped(d):
        d = dict(d, labels={"1": "heart", "2": "vessel"})
        return real(d)

    from InferenceEngineLib import modelcache
    monkeypatch.setattr(modelcache, "parseManifest", swapped)
    with pytest.raises(CacheError, match="labels do not match"):
        cache.verify("tinymodel", "1.0.0")
