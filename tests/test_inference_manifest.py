"""Inference Engine (#446): ``model.json`` and the model list (``manifest.py``)."""

import copy
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
_MODULE = REPO / "slicer" / "InferenceEngine"
if str(_MODULE) not in sys.path:
    sys.path.insert(0, str(_MODULE))
_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))

from inference_fake import buildModelBundle  # noqa: E402
from InferenceEngineLib import manifest as mf  # noqa: E402


@pytest.fixture
def raw(tmp_path):
    return copy.deepcopy(buildModelBundle(str(tmp_path)).manifest)


def test_a_built_bundle_manifest_parses(raw):
    m = mf.parseManifest(raw)
    assert m.name == "tinymodel" and m.version == "1.0.0"
    assert m.labels == {1: "vessel", 2: "heart"}
    assert m.folds == [0]
    assert m.decode == "argmax"
    assert m.modality == "CT" and m.spacing_note == "any spacing"
    assert m.modelFolderRelPath == \
        "nnunet_results/Dataset900_Tiny/nnUNetTrainer__nnUNetPlans__3d_fullres"
    assert m.foldNames == ["fold_0"]
    assert m.key == "tinymodel@1.0.0"
    assert "model.json" not in m.files
    assert m.min_vram_gb == 0.5


@pytest.mark.parametrize("value,expected", [
    ("#FF0000", (1.0, 0.0, 0.0)),
    ("00ff00", (0.0, 1.0, 0.0)),
    ([0, 0, 255], (0.0, 0.0, 1.0)),
    ([1, 0, 0], (1 / 255.0, 0.0, 0.0)),        # ints are 0..255 (#445's shape)
    ([1.0, 0.5, 0.0], (1.0, 0.5, 0.0)),         # floats in 0..1
    ([255.0, 0.0, 0.0], (1.0, 0.0, 0.0)),       # floats above 1 are 0..255
])
def test_colours_in_every_proposed_shape(value, expected):
    assert mf.parseColor(value) == pytest.approx(expected)


@pytest.mark.parametrize("bad", ["red", "#12345", [1, 2], [-1, 0, 0], [0, 0, 256], [True, 0, 0]])
def test_bad_colours_are_refused(bad):
    with pytest.raises(mf.ManifestError):
        mf.parseColor(bad)


def test_a_label_without_a_colour_gets_a_default(raw):
    raw["colors"] = {"1": "#000000"}
    m = mf.parseManifest(raw)
    assert m.colors[1] == (0.0, 0.0, 0.0)
    assert len(m.colors[2]) == 3


@pytest.mark.parametrize("folds,expected", [
    ([0, 1, 2], [0, 1, 2]), ("all", "all"), (["all"], "all")])
def test_folds(tmp_path, folds, expected):
    raw = buildModelBundle(str(tmp_path), folds=folds).manifest
    m = mf.parseManifest(raw)
    assert m.folds == expected
    assert m.foldNames == (["fold_all"] if expected == "all" else
                           ["fold_{}".format(f) for f in expected])


@pytest.mark.parametrize("folds", [[], "some", [-1], ["0"], [True]])
def test_bad_folds_are_refused(raw, folds):
    raw["folds"] = folds
    with pytest.raises(mf.ManifestError):
        mf.parseManifest(raw)


@pytest.mark.parametrize("key", ["name", "version", "dataset", "trainer", "plans",
                                 "configuration", "folds", "labels", "decode", "files"])
def test_a_missing_required_field_is_refused_in_plain_words(raw, key):
    del raw[key]
    with pytest.raises(mf.ManifestError, match=key):
        mf.parseManifest(raw)


@pytest.mark.parametrize("path", ["/etc/passwd", "../x", "a/../../b", "a\\b", "C:/x",
                                  "a//b", "./a"])
def test_unsafe_file_paths_are_refused(raw, path):
    raw["files"][path] = "0" * 64
    with pytest.raises(mf.ManifestError, match="unsafe"):
        mf.parseManifest(raw)


def test_a_bad_hash_is_refused(raw):
    raw["files"]["MODEL_CARD.md"] = "abc"
    with pytest.raises(mf.ManifestError, match="sha256"):
        mf.parseManifest(raw)


@pytest.mark.parametrize("field,value", [
    ("dataset", "../evil"), ("trainer", "a/b"), ("configuration", ".."),
    ("name", "Bad Name"), ("checkpoint", "../x.pth"), ("framework", "monai")])
def test_values_used_as_paths_or_identity_are_checked(raw, field, value):
    raw[field] = value
    with pytest.raises(mf.ManifestError):
        mf.parseManifest(raw)


@pytest.mark.parametrize("labels", [{}, {"0": "background"}, {"x": "a"}, {"1": ""},
                                    {"01": "a"}])
def test_bad_labels_are_refused(raw, labels):
    raw["labels"] = labels
    with pytest.raises(mf.ManifestError):
        mf.parseManifest(raw)


@pytest.mark.parametrize("text,expected", [
    ("1.2.3", (1, 2, 3)), ("v0.10.0", (0, 10, 0)), ("2.0.0-rc1", (2, 0, 0))])
def test_parse_version(text, expected):
    assert mf.parseVersion(text) == expected


@pytest.mark.parametrize("text", ["1.2", "x", "", None, "1.2.3.4"])
def test_parse_version_refuses(text):
    with pytest.raises(mf.ManifestError):
        mf.parseVersion(text)


def test_an_unknown_decoder_is_refused(raw):
    raw["decode"] = "janus1f_hierarchical"
    m = mf.parseManifest(raw)
    with pytest.raises(mf.ManifestError, match="needs a newer Inference Engine"):
        mf.checkUsable(m, "0.1.0", ["argmax"])
    mf.checkUsable(m, "0.1.0", ["argmax", "janus1f_hierarchical"])


def test_a_model_for_a_newer_module_is_refused(raw):
    raw["min_module_version"] = "0.2.0"
    m = mf.parseManifest(raw)
    with pytest.raises(mf.ManifestError, match="0.2.0"):
        mf.checkUsable(m, "0.1.0", ["argmax"])
    mf.checkUsable(m, "0.2.0", ["argmax"])
    mf.checkUsable(m, "1.0.0", ["argmax"])


def test_refusals_have_no_em_dash(raw):
    raw["decode"] = "nope"
    raw["min_module_version"] = "9.0.0"
    m = mf.parseManifest(raw)
    with pytest.raises(mf.ManifestError) as info:
        mf.checkUsable(m, "0.1.0", ["argmax"])
    assert "\u2014" not in str(info.value)


def test_a_list_entry_parses_with_the_server_fields(tmp_path):
    bundle = buildModelBundle(str(tmp_path))
    row = bundle.listEntry()
    row["registered_at"] = "2026-12-26T00:00:00Z"
    row["notes"] = "first"
    entry = mf.parseListEntry(row)
    assert entry.key == "tinymodel@1.0.0"
    assert entry.sha256 == bundle.sha256
    assert entry.size_bytes == bundle.size
    assert entry.file_id == bundle.fileId
    assert entry.status == "current" and not entry.deprecated
    assert entry.notes == "first"


def test_a_bad_row_does_not_hide_the_others(tmp_path):
    good = buildModelBundle(str(tmp_path)).listEntry()
    bad = dict(good, name="Bad Name")
    entries, problems = mf.parseList([bad, good, "junk"])
    assert [e.key for e in entries] == ["tinymodel@1.0.0"]
    assert len(problems) == 2


def test_deprecated_models_are_hidden_unless_older_is_ticked(tmp_path):
    old = buildModelBundle(str(tmp_path / "a"), version="1.0.0", status="deprecated",
                           releasedAt="2026-01-01T00:00:00Z").listEntry()
    new = buildModelBundle(str(tmp_path / "b"), version="1.1.0",
                           releasedAt="2026-06-01T00:00:00Z").listEntry()
    entries, _ = mf.parseList([old, new])
    assert [e.version for e in mf.visibleEntries(entries)] == ["1.1.0"]
    assert [e.version for e in mf.visibleEntries(entries, showOlder=True)] == \
        ["1.1.0", "1.0.0"]


def test_format_size_and_label_summary(raw):
    assert mf.formatSize(0) == "0 bytes"
    assert mf.formatSize(1536) == "1.5 KB"
    assert mf.formatSize(5 * 1024 ** 3) == "5.0 GB"
    raw["labels"] = {str(i): "L{}".format(i) for i in range(1, 10)}
    raw["colors"] = None
    assert mf.labelSummary(mf.parseManifest(raw)) == "L1, L2, L3, L4, L5, L6 and 3 more"


def test_the_files_must_be_exactly_the_contracts_set(raw):
    """#444 PM decision 1: model card, nnU-Net's three JSON files, one checkpoint per fold."""
    m = mf.parseManifest(raw)
    base = m.modelFolderRelPath
    assert sorted(m.requiredFiles) == sorted([
        "MODEL_CARD.md", base + "/plans.json", base + "/dataset.json",
        base + "/dataset_fingerprint.json", base + "/fold_0/checkpoint_final.pth"])
    extra = copy.deepcopy(raw)
    extra["files"]["notes.txt"] = "0" * 64
    with pytest.raises(mf.ManifestError, match="may not hold"):
        mf.parseManifest(extra)
    missing = copy.deepcopy(raw)
    del missing["files"][base + "/dataset_fingerprint.json"]
    with pytest.raises(mf.ManifestError, match="does not list"):
        mf.parseManifest(missing)
    card = copy.deepcopy(raw)
    card["model_card"] = "README.md"
    with pytest.raises(mf.ManifestError, match="model card"):
        mf.parseManifest(card)


@pytest.mark.parametrize("path", [
    "MODEL_CARD.md:hidden", "nnunet_results/a:b/plans.json", "C:/x", "a/b./c", "a/b /c",
    "a\\b", "/abs", "a/../b", "a//b", "a/./b"])
def test_unsafe_paths_are_refused(path):
    with pytest.raises(mf.ManifestError, match="unsafe"):
        mf.safeRelPath(path)


def test_network_trainer_is_read_and_optional(raw):
    """#494: the stock trainer the worker builds a custom trainer's network with."""
    assert mf.parseManifest(raw).network_trainer == ""
    raw["network_trainer"] = "nnUNetTrainer"
    assert mf.parseManifest(raw).network_trainer == "nnUNetTrainer"
    raw["network_trainer"] = "../evil"
    with pytest.raises(mf.ManifestError, match="network_trainer"):
        mf.parseManifest(raw)
