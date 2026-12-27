"""The Inference Engine model bundle check (D66, #444): ``src/inference_bundle``.

The Girder plugin refuses a bundle at registration with these checks, the model
release pipeline runs them before upload and the Slicer module before it runs a
model, so a hole here is a hole in all three. The bundles are fakes from
``inference_synth``: the real layout, with a few bytes standing in for weights.
"""

import copy
import hashlib
import io
import json
import stat
import sys
import warnings
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from inference_synth import bundle, contents, manifest  # noqa: E402

import inference_bundle  # noqa: E402
from inference_bundle import manifest as mf  # noqa: E402

RUN = "nnunet_results/Dataset900_Test/nnUNetTrainer__nnUNetPlans__3d_fullres"
CHECKPOINT = RUN + "/fold_0/checkpoint_final.pth"
SHA = "0" * 64


def listed(m):
    """``m`` with ``files`` filled in as ``bundle`` would, so it validates alone."""
    m = dict(m)
    m["files"] = {p: hashlib.sha256(b).hexdigest() for p, b in contents(m).items()}
    return m


def valid_manifest(**overrides):
    return listed(manifest(**overrides))


def errors_for(**overrides):
    return mf.validate_manifest(valid_manifest(**overrides))


def check(data):
    return mf.check_bundle(io.BytesIO(data))


def with_entries(data, *entries):
    """``data`` (a zip) with more raw entries appended: ``(name or ZipInfo, bytes)``."""
    buf = io.BytesIO(data)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # "Duplicate name" is the point
        with zipfile.ZipFile(buf, "a") as zf:
            for name, payload in entries:
                zf.writestr(name, payload)
    return buf.getvalue()


def zip_of(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, payload in files.items():
            zf.writestr(name, payload)
    return buf.getvalue()


def any_contains(errors, text):
    return any(text in e for e in errors)


# --------------------------------------------------------------------------
# The package surface


def test_the_package_exports_what_the_plugin_and_module_use():
    for name in inference_bundle.__all__:
        assert hasattr(inference_bundle, name)
    assert inference_bundle.PROTOCOL_VERSION == 1
    assert inference_bundle.KNOWN_DECODERS == ("argmax", "fg_threshold")
    assert inference_bundle.OPTIONAL_KEYS == ("decode_params", "network_trainer")
    assert inference_bundle.BUNDLE_MODEL_JSON == "model.json"


REQUIRED_KEYS = tuple(k for k in mf.MANIFEST_KEYS if k not in mf.OPTIONAL_KEYS)


def test_the_synth_manifest_has_exactly_the_contract_keys():
    assert set(manifest()) == set(REQUIRED_KEYS)
    assert len(mf.MANIFEST_KEYS) == len(set(mf.MANIFEST_KEYS))


# --------------------------------------------------------------------------
# parse_semver and semver_key


@pytest.mark.parametrize("text, parsed", [
    ("0.0.0", (0, 0, 0, "")),
    ("1.2.3", (1, 2, 3, "")),
    ("10.20.30", (10, 20, 30, "")),
    ("1.0.0-rc.1", (1, 0, 0, "rc.1")),
    ("1.0.0-alpha-2", (1, 0, 0, "alpha-2")),
])
def test_parse_semver_accepts(text, parsed):
    assert mf.parse_semver(text) == parsed


@pytest.mark.parametrize("text", [
    "", "1", "1.0", "1.0.0.0", "v1.0.0", "01.0.0", "1.00.0", "1.0.01", "1.0.0-",
    "1.0.0-.rc", "1.0.0+build", " 1.0.0", "1.0.0 ", "a.b.c", "-1.0.0",
    None, 1, 1.0, ["1.0.0"],
])
def test_parse_semver_refuses(text):
    assert mf.parse_semver(text) is None


def test_semver_key_orders_releases_after_their_prereleases():
    versions = ["1.0.0", "0.9.9", "1.0.0-rc.1", "1.0.1", "0.10.0", "1.0.0-beta", "2.0.0"]
    assert sorted(versions, key=mf.semver_key) == [
        "0.9.9", "0.10.0", "1.0.0-beta", "1.0.0-rc.1", "1.0.0", "1.0.1", "2.0.0"]


def test_semver_key_sorts_unparseable_first():
    assert sorted(["1.0.0", "junk", "0.0.0"], key=mf.semver_key) == ["junk", "0.0.0", "1.0.0"]
    assert mf.semver_key(None) < mf.semver_key("0.0.0-a")


# --------------------------------------------------------------------------
# parse_released_at


@pytest.mark.parametrize("text, iso", [
    ("2026-12-20", "2026-12-20T00:00:00+00:00"),
    ("2026-12-20T12:00:00Z", "2026-12-20T12:00:00+00:00"),
    ("2026-12-20T12:00:00+00:00", "2026-12-20T12:00:00+00:00"),
    ("2026-12-20T12:00:00", "2026-12-20T12:00:00+00:00"),  # naive is taken as UTC
    ("2026-12-20T14:30:00+02:00", "2026-12-20T12:30:00+00:00"),
    ("2026-12-20T12:00:00.123456Z", "2026-12-20T12:00:00.123456+00:00"),
])
def test_parse_released_at_accepts_and_normalises_to_utc(text, iso):
    got = mf.parse_released_at(text)
    assert got is not None and got.utcoffset().total_seconds() == 0
    assert got.isoformat() == iso


@pytest.mark.parametrize("text", [
    "", "yesterday", "2026-13-01", "2026-02-30", "2026/12/20", "12/20/2026",
    "2026-12-20T25:00:00Z", None, 20261220, ["2026-12-20"],
])
def test_parse_released_at_refuses(text):
    assert mf.parse_released_at(text) is None


# --------------------------------------------------------------------------
# path_problem


@pytest.mark.parametrize("path", [
    "model.json", "MODEL_CARD.md", CHECKPOINT, "a/b/c.json", "weights.pth", "x.pyi.txt",
])
def test_path_problem_accepts_plain_relative_paths(path):
    assert mf.path_problem(path) is None


@pytest.mark.parametrize("path", [
    "", None, 7,
    "/etc/passwd", "/model.json",
    "..", "../x", "a/../../x", "a/./b", "./a", "a//b", "a/",
    "a\\b", "..\\x", "C:/x", "C:x", "c:\\windows\\x",
])
def test_path_problem_refuses_paths_that_leave_or_bend_the_bundle(path):
    assert mf.path_problem(path) is not None


@pytest.mark.parametrize("suffix", mf.EXECUTABLE_SUFFIXES)
def test_path_problem_refuses_every_executable_suffix(suffix):
    assert "executable" in mf.path_problem("nnunet_results/x" + suffix)
    assert "executable" in mf.path_problem("X" + suffix.upper())


# --------------------------------------------------------------------------
# required_files


def test_required_files_for_one_fold():
    assert mf.required_files(manifest()) == [
        "MODEL_CARD.md", RUN + "/plans.json", RUN + "/dataset.json",
        RUN + "/dataset_fingerprint.json", CHECKPOINT]


def test_required_files_for_five_folds_and_for_all():
    five = mf.required_files(manifest(folds=[0, 1, 2, 3, 4]))
    assert [p for p in five if "/fold_" in p] == [
        "{}/fold_{}/checkpoint_final.pth".format(RUN, n) for n in range(5)]
    everything = mf.required_files(manifest(folds=["all"]))
    assert everything[-1] == RUN + "/fold_all/checkpoint_final.pth"


def test_required_files_follows_the_run_names():
    m = manifest(dataset="Dataset501_X", trainer="T", plans="P", configuration="2d",
                 checkpoint="checkpoint_best.pth")
    assert "nnunet_results/Dataset501_X/T__P__2d/fold_0/checkpoint_best.pth" \
        in mf.required_files(m)


# --------------------------------------------------------------------------
# validate_manifest: the whole thing


def test_a_valid_manifest_has_no_errors():
    assert mf.validate_manifest(valid_manifest()) == []


@pytest.mark.parametrize("not_an_object", [None, [], "model", 1, [manifest()]])
def test_a_manifest_that_is_not_an_object(not_an_object):
    assert mf.validate_manifest(not_an_object) == ["model.json is not a JSON object"]


@pytest.mark.parametrize("key", REQUIRED_KEYS)
def test_each_missing_key_is_named(key):
    m = valid_manifest()
    del m[key]
    errors = mf.validate_manifest(m)
    assert any(e.startswith("model.json is missing:") and key in e for e in errors)


def test_an_empty_object_lists_every_key_once():
    errors = mf.validate_manifest({})
    assert errors == ["model.json is missing: " + ", ".join(REQUIRED_KEYS)]


@pytest.mark.parametrize("key", ["notes", "status", "sha256", "Name", "entrypoint"])
def test_an_unknown_top_level_key_is_refused(key):
    m = valid_manifest()
    m[key] = "x"
    errors = mf.validate_manifest(m)
    assert errors == ["model.json has keys the contract does not define: {!r}".format(key)]


# --------------------------------------------------------------------------
# validate_manifest: identity


@pytest.mark.parametrize("name", ["janus0", "a", "janus1f_hierarchical", "m-2", "0", "a" * 64])
def test_good_names(name):
    assert errors_for(name=name) == []


@pytest.mark.parametrize("name", [
    "", "Janus0", "-janus", "_janus", "janus 0", "janus.0", "janus/0", "a" * 65, "jänus",
    None, 0, ["janus0"],
])
def test_bad_names(name):
    assert any_contains(errors_for(name=name), "name must be lowercase")


@pytest.mark.parametrize("key", ["version", "min_module_version"])
@pytest.mark.parametrize("value", ["1.0", "v1.0.0", "1.0.0.0", "latest", "", None, 1, 1.0])
def test_bad_versions(key, value):
    assert errors_for(**{key: value}) == [
        "{} must be a semantic version, MAJOR.MINOR.PATCH".format(key)]


@pytest.mark.parametrize("key", ["version", "min_module_version"])
def test_prerelease_versions_are_accepted(key):
    assert errors_for(**{key: "2.0.0-rc.1"}) == []


@pytest.mark.parametrize("key", ["title", "description", "nnunet_version", "license",
                                 "model_card"])
@pytest.mark.parametrize("value", ["", "   ", None, 3, ["x"]])
def test_text_fields_must_be_non_empty_strings(key, value):
    assert errors_for(**{key: value}) == ["{} must be a non-empty string".format(key)]


@pytest.mark.parametrize("value", ["", "soon", "2026-13-40", None, 1766232000])
def test_bad_released_at(value):
    assert errors_for(released_at=value) == [
        "released_at must be an ISO 8601 date or date-time"]


@pytest.mark.parametrize("value", ["2026-12-20", "2026-12-20T12:00:00+01:00"])
def test_good_released_at(value):
    assert errors_for(released_at=value) == []


# --------------------------------------------------------------------------
# validate_manifest: model


@pytest.mark.parametrize("value", ["nnunetv1", "nnUNetv2", "pytorch", "", None])
def test_framework_must_be_nnunetv2(value):
    assert errors_for(framework=value) == ["framework must be 'nnunetv2'"]


@pytest.mark.parametrize("key", ["dataset", "trainer", "plans", "configuration", "checkpoint"])
@pytest.mark.parametrize("value", ["", "..", ".hidden", "a/b", "a\\b", "a b", "_x", None, 5])
def test_run_names_must_be_single_path_parts(key, value):
    m = manifest(**{key: value})
    m["files"] = {"MODEL_CARD.md": SHA}
    assert any_contains(mf.validate_manifest(m), "{} must be a single path part".format(key))


@pytest.mark.parametrize("checkpoint", ["model.py", "weights.so", "run.EXE", "x.pyc"])
def test_checkpoint_must_not_be_executable(checkpoint):
    m = manifest(checkpoint=checkpoint)
    m["files"] = {"MODEL_CARD.md": SHA}
    assert "checkpoint names an executable file" in mf.validate_manifest(m)


@pytest.mark.parametrize("folds", [[0], [0, 1, 2, 3, 4], [4, 2], [7], ["all"]])
def test_good_folds(folds):
    assert errors_for(folds=folds) == []


@pytest.mark.parametrize("folds", [
    [], "all", ["all", 0], ["all", "all"], [0, 0], [1, 2, 1], [-1], [0, -2], [True],
    [False], [0, True], [0.0], [1.5], ["0"], None, 0, {"0": 1},
])
def test_bad_folds(folds):
    m = manifest(folds=folds)
    m["files"] = {"MODEL_CARD.md": SHA}
    assert any_contains(mf.validate_manifest(m), "folds must be a non-empty list")


# --------------------------------------------------------------------------
# validate_manifest: labels and colors


def test_many_labels_with_matching_colors():
    labels = {str(n): "L{}".format(n) for n in range(1, 13)}
    colors = {str(n): [n, 255 - n, 0] for n in range(1, 13)}
    assert errors_for(labels=labels, colors=colors) == []


@pytest.mark.parametrize("key", ["0", "01", "a", "-1", "+1", "1.0", " 1", "", "1e2"])
def test_label_keys_must_be_positive_canonical_integers(key):
    errors = errors_for(labels={key: "X"}, colors={key: [1, 2, 3]})
    assert "label value {!r} must be a positive integer string".format(key) in errors


@pytest.mark.parametrize("name", ["", "  ", None, 1, ["LM"]])
def test_label_names_must_be_non_empty(name):
    errors = errors_for(labels={"1": name, "2": "LAD"})
    assert errors == ["label '1' needs a name"]


@pytest.mark.parametrize("labels", [{}, [], ["LM"], "LM", None])
def test_labels_must_be_a_non_empty_object(labels):
    errors = errors_for(labels=labels)
    assert "labels must be a non-empty object of label value to name" in errors


@pytest.mark.parametrize("colors", [
    {"1": [255, 0, 0]},                                          # one missing
    {"1": [255, 0, 0], "2": [0, 255, 0], "3": [0, 0, 255]},      # one extra
    {"1": [255, 0, 0], "02": [0, 255, 0]},                       # spelled differently
    {},
])
def test_colors_must_have_exactly_the_label_keys(colors):
    assert "colors must have exactly the keys of labels" in errors_for(colors=colors)


@pytest.mark.parametrize("rgb", [
    [256, 0, 0], [-1, 0, 0], [0, 0], [0, 0, 0, 0], [0.5, 0, 0], [True, 0, 0], ["255", 0, 0],
    "#ff0000", (255, 0, 0), None, {"r": 255},
])
def test_each_color_must_be_three_bytes(rgb):
    errors = errors_for(colors={"1": rgb, "2": [0, 255, 0]})
    assert errors == ["color '1' must be [r, g, b] with each 0 to 255"]


@pytest.mark.parametrize("rgb", [[0, 0, 0], [255, 255, 255]])
def test_color_range_is_inclusive(rgb):
    assert errors_for(colors={"1": rgb, "2": rgb}) == []


@pytest.mark.parametrize("colors", [[], "red", None, [[255, 0, 0]]])
def test_colors_must_be_an_object(colors):
    assert errors_for(colors=colors) == ["colors must be an object of label value to [r, g, b]"]


# --------------------------------------------------------------------------
# validate_manifest: inputs, decode, compatibility


def test_inputs_with_an_empty_spacing_note_are_fine():
    assert errors_for(inputs={"modality": "CT", "spacing_note": ""}) == []


@pytest.mark.parametrize("modality", ["MR", "ct", "PET", "", None])
def test_modality_must_be_ct(modality):
    errors = errors_for(inputs={"modality": modality, "spacing_note": "x"})
    assert errors == ["inputs.modality must be 'CT'"]


def test_modality_missing():
    assert errors_for(inputs={"spacing_note": "x"}) == ["inputs.modality must be 'CT'"]


@pytest.mark.parametrize("note", [None, 1, ["x"]])
def test_spacing_note_must_be_a_string(note):
    errors = errors_for(inputs={"modality": "CT", "spacing_note": note})
    assert errors == ["inputs.spacing_note must be a string"]


def test_spacing_note_missing():
    assert errors_for(inputs={"modality": "CT"}) == ["inputs.spacing_note must be a string"]


def test_an_unknown_inputs_key_is_refused():
    errors = errors_for(inputs={"modality": "CT", "spacing_note": "x", "contrast": True})
    assert errors == ["inputs has keys the contract does not define: 'contrast'"]


@pytest.mark.parametrize("inputs", [[], "CT", None])
def test_inputs_must_be_an_object(inputs):
    assert errors_for(inputs=inputs) == ["inputs must be an object"]


@pytest.mark.parametrize("decode", ["janus1f_hierarchical", "softmax", "ARGMAX", "", None])
def test_an_unknown_decoder_is_refused(decode):
    errors = errors_for(decode=decode)
    assert len(errors) == 1 and errors[0].startswith("decode {!r} is not a decoder".format(decode))


def test_decode_params_is_optional_and_checked():
    """D69: decode_params is optional; argmax takes none, fg_threshold exactly {"t": 0<t<1}."""
    assert errors_for(decode_params={}) == []
    assert errors_for(decode_params={"t": 0.35}) == ["decode 'argmax' takes no decode_params"]
    assert errors_for(decode="fg_threshold", decode_params={"t": 0.35}) == []
    assert errors_for(decode="fg_threshold") == [
        'decode "fg_threshold" needs decode_params {"t": <threshold>}']
    for t in (0, 1, 1.5, -0.1, float("nan"), float("inf"), True, "0.35", None):
        assert errors_for(decode="fg_threshold", decode_params={"t": t}) == [
            "decode_params.t must be a number between 0 and 1"], t
    assert errors_for(decode="fg_threshold", decode_params={"t": 0.35, "x": 1}) == [
        "decode_params has keys fg_threshold does not take: 'x'"]
    assert errors_for(decode_params=[1]) == ["decode_params must be an object"]


@pytest.mark.parametrize("vram", [0, 4, 0.5, 24.0])
def test_good_min_vram_gb(vram):
    assert errors_for(min_vram_gb=vram) == []


@pytest.mark.parametrize("vram", [-1, -0.5, True, False, "4", None, [4]])
def test_bad_min_vram_gb(vram):
    assert errors_for(min_vram_gb=vram) == ["min_vram_gb must be a number, 0 or more"]


# --------------------------------------------------------------------------
# validate_manifest: files


def files_errors(**changes):
    """Errors for a valid manifest whose ``files`` has ``changes`` applied (None drops)."""
    m = valid_manifest()
    for path, digest in changes.items():
        if digest is None:
            m["files"].pop(path)
        else:
            m["files"][path] = digest
    return mf.validate_manifest(m)


@pytest.mark.parametrize("path", [
    "../evil.pth", "a/../../evil", "/abs/path.pth", "a\\b.pth", "C:/x.pth",
    "nnunet_results/hook.py", "lib/native.so", "tools/run.exe", "x.ipynb", "a//b", "a/",
])
def test_files_refuses_bad_paths(path):
    errors = files_errors(**{path: SHA})
    assert any(e.startswith("files: ") and repr(path) in e for e in errors)


def test_files_must_not_list_model_json():
    assert files_errors(**{"model.json": SHA}) == ["files must not list model.json itself"]


@pytest.mark.parametrize("digest", ["", "abc", SHA.upper().replace("0", "A"), "g" * 64,
                                    "0" * 63, "0" * 65, None, 0])
def test_files_needs_lowercase_hex_sha256(digest):
    m = valid_manifest()
    m["files"]["MODEL_CARD.md"] = digest
    assert mf.validate_manifest(m) == ["files: 'MODEL_CARD.md' needs a lowercase hex sha256"]


@pytest.mark.parametrize("files", [{}, [], None, "MODEL_CARD.md"])
def test_files_must_be_a_non_empty_object(files):
    m = valid_manifest()
    m["files"] = files
    assert mf.validate_manifest(m) == ["files must be a non-empty object of path to sha256"]


@pytest.mark.parametrize("required", mf.required_files(manifest()))
def test_every_required_file_must_be_listed(required):
    assert files_errors(**{required: None}) == [
        "files does not list {}, which every bundle has".format(required)]


@pytest.mark.parametrize("extra", [
    RUN + "/fold_0/progress.png", RUN + "/fold_0/checkpoint_best.pth", "notes.txt",
    RUN + "/extra.pkl", "x.pickle", "dep.whl", "dep.egg", "inner.zip", RUN + "/x.npy",
])
def test_files_must_be_exactly_the_contract_set(extra):
    """#444 PM decision 1: anything listed beyond the required set is refused."""
    assert files_errors(**{extra: SHA}) == [
        "files lists {}, which is not one of the contract's files; a bundle holds "
        "exactly those".format(extra)]


def test_a_listed_extra_is_refused_by_check_bundle_too():
    m = valid_manifest()
    m["files"]["notes.txt"] = hashlib.sha256(b"x").hexdigest()
    _, errors = check(bundle(m, extra={"notes.txt": b"x"}))
    assert any_contains(errors, "files lists notes.txt")


# --------------------------------------------------------------------------
# check_bundle: valid bundles, every input type


def test_a_valid_bundle_from_a_file_object():
    m, errors = check(bundle())
    assert errors == []
    assert m["name"] == "janus0" and m["version"] == "1.0.0"
    assert set(m["files"]) == set(mf.required_files(m))


def test_a_valid_bundle_from_a_path(tmp_path):
    path = tmp_path / "janus0-1.0.0.zip"
    path.write_bytes(bundle())
    for source in (path, str(path)):
        m, errors = mf.check_bundle(source)
        assert errors == [] and m["name"] == "janus0"


def test_a_valid_bundle_from_a_zipfile():
    with zipfile.ZipFile(io.BytesIO(bundle())) as zf:
        m, errors = mf.check_bundle(zf)
    assert errors == [] and m["version"] == "1.0.0"


def test_a_valid_bundle_from_an_open_file(tmp_path):
    path = tmp_path / "b.zip"
    path.write_bytes(bundle())
    with path.open("rb") as handle:
        assert mf.check_bundle(handle)[1] == []


@pytest.mark.parametrize("folds", [[0, 1, 2, 3, 4], ["all"], [3]])
def test_valid_bundles_with_other_folds(folds):
    assert check(bundle(manifest(folds=folds)))[1] == []


def test_explicit_directory_entries_are_tolerated():
    assert check(with_entries(bundle(), ("nnunet_results/", b"")))[1] == []


def test_check_bundle_does_not_modify_the_manifest():
    m = manifest()
    before = copy.deepcopy(m)
    check(bundle(m))
    assert m == before


# --------------------------------------------------------------------------
# check_bundle: integrity


def test_a_tampered_file_fails_its_sha256():
    m, errors = check(bundle(tamper=CHECKPOINT))
    assert len(errors) == 1
    assert errors[0].startswith(CHECKPOINT + ": sha256 is ")
    assert errors[0].endswith("model.json says " + m["files"][CHECKPOINT])


def test_a_listed_file_absent_from_the_zip():
    _, errors = check(bundle(drop=RUN + "/plans.json"))
    assert errors == [RUN + "/plans.json is listed in files but not in the zip"]


@pytest.mark.parametrize("extra", [
    "notes.txt", RUN + "/fold_0/checkpoint_best.pth", "nnunet_results/README",
])
def test_an_unlisted_extra_file_is_refused(extra):
    _, errors = check(bundle(extra={extra: b"surprise"}))
    assert errors == ["{} is in the zip but not listed in files".format(extra)]


@pytest.mark.parametrize("extra", [
    "setup.py", RUN + "/fold_0/hook.py", "lib/x.so", "run.exe", "Run.BAT", "x.pyc",
])
def test_an_executable_extra_is_refused(extra):
    _, errors = check(bundle(extra={extra: b"print('hi')"}))
    assert any(e.startswith("entry ") and "executable" in e for e in errors)


def test_an_executable_listed_in_files_is_refused_too():
    m = valid_manifest()
    m["files"]["hook.py"] = hashlib.sha256(b"x").hexdigest()
    _, errors = check(bundle(m, extra={"hook.py": b"x"}))
    assert any_contains(errors, "'hook.py' is an executable")


@pytest.mark.parametrize("name", ["../escape.txt", "/abs.txt", "a\\b.txt", "a/./b", "C:/x"])
def test_an_entry_that_leaves_the_bundle_is_refused(name):
    _, errors = check(with_entries(bundle(), (name, b"x")))
    assert any(e.startswith("entry ") and repr(name) in e for e in errors)


def test_a_bad_directory_entry_is_refused():
    _, errors = check(with_entries(bundle(), ("../up/", b"")))
    assert any_contains(errors, "'../up'")


def test_a_symlink_entry_is_refused():
    info = zipfile.ZipInfo("link")
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    _, errors = check(with_entries(bundle(), (info, b"/etc/passwd")))
    assert "entry 'link' is a symbolic link" in errors


def test_a_symlink_over_a_listed_file_is_refused():
    info = zipfile.ZipInfo(RUN + "/plans.json")
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    _, errors = check(with_entries(bundle(drop=RUN + "/plans.json"), (info, b"../../x")))
    assert any_contains(errors, "is a symbolic link")


@pytest.mark.parametrize("name", ["MODEL_CARD.md", CHECKPOINT, "model.json"])
def test_a_duplicate_entry_is_refused(name):
    _, errors = check(with_entries(bundle(), (name, b"second copy")))
    assert "entry {!r} appears twice".format(name) in errors


def test_a_valid_manifest_does_not_mask_entry_errors():
    m, errors = check(bundle(extra={"x.sh": b"rm -rf /"}))
    assert m is not None and errors and all(e.startswith("entry ") for e in errors)


def test_manifest_errors_are_reported_from_the_zip():
    m = manifest(decode="softmax")
    m, errors = check(bundle(m))
    assert m["decode"] == "softmax"
    assert len(errors) == 1 and errors[0].startswith("decode 'softmax'")


# --------------------------------------------------------------------------
# check_bundle: not a bundle at all


@pytest.mark.parametrize("data", [b"", b"not a zip", b"PK\x03\x04garbage", json.dumps({}).encode()])
def test_not_a_zip(data):
    m, errors = check(data)
    assert m is None and len(errors) == 1 and errors[0].startswith("not a readable zip")


def test_a_path_that_does_not_exist(tmp_path):
    m, errors = mf.check_bundle(tmp_path / "missing.zip")
    assert m is None and errors[0].startswith("not a readable zip")


def test_no_model_json():
    m, errors = check(zip_of(contents(manifest())))
    assert m is None
    assert errors == ["the bundle has no model.json at its top level"]


def test_model_json_in_a_subfolder_does_not_count():
    m, errors = check(zip_of({"janus0/model.json": json.dumps(valid_manifest())}))
    assert m is None and errors[-1] == "the bundle has no model.json at its top level"


@pytest.mark.parametrize("raw", ["", "{", "{not json}", "{'name': 'janus0'}", b"\xff\xfe\x00"])
def test_model_json_that_is_not_json(raw):
    m, errors = check(bundle(raw_manifest=raw))
    assert m is None and len(errors) == 1
    assert errors[0].startswith("model.json is not valid JSON")


@pytest.mark.parametrize("raw", ["[]", "null", "1", '"janus0"'])
def test_model_json_that_is_json_but_not_an_object(raw):
    _, errors = check(bundle(raw_manifest=raw))
    assert errors == ["model.json is not a JSON object"]


def test_an_oversize_model_json_is_refused_before_parsing():
    m = valid_manifest(description="x" * mf.MAX_MANIFEST_BYTES)
    m_out, errors = check(bundle(m, raw_manifest=json.dumps(m)))
    assert m_out is None and errors == ["model.json is larger than 1 MiB"]


def test_a_model_json_just_under_the_limit_is_read():
    m = valid_manifest()
    pad = mf.MAX_MANIFEST_BYTES - len(json.dumps(m)) - 10
    m["description"] = "x" * pad
    raw = json.dumps(m)
    assert len(raw.encode()) <= mf.MAX_MANIFEST_BYTES
    assert check(bundle(m, raw_manifest=raw))[1] == []


# --------------------------------------------------------------------------
# Edge cases found in review (#445): each is refused, never raised.


@pytest.mark.parametrize("field, value", [
    ("name", "janus0\n"), ("version", "1.0.0\n"), ("min_module_version", "0.1.0\n"),
])
def test_edge_trailing_newline_is_accepted(field, value):
    assert errors_for(**{field: value}) != []


def test_edge_sha256_with_trailing_newline_is_accepted():
    m = valid_manifest()
    m["files"]["MODEL_CARD.md"] += "\n"
    assert mf.validate_manifest(m) != []


def test_edge_superscript_label_key_raises_instead_of_reporting():
    errors = errors_for(labels={"\u00b2": "X"}, colors={"\u00b2": [1, 2, 3]})
    assert any_contains(errors, "positive integer string")


def test_edge_nan_min_vram_gb_is_accepted():
    assert errors_for(min_vram_gb=float("nan")) != []


def test_edge_corrupt_entry_data_raises():
    data = bytearray(bundle())
    with zipfile.ZipFile(io.BytesIO(bytes(data))) as zf:
        info = zf.getinfo("MODEL_CARD.md")
    start = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra)
    data[start] ^= 0xFF
    _, errors = check(bytes(data))
    assert errors


def test_edge_prerelease_numbers_sort_as_numbers():
    order = ["1.0.0-rc.2", "1.0.0-rc.10", "1.0.0-alpha", "1.0.0", "0.9.9"]
    assert sorted(order, key=mf.semver_key) == [
        "0.9.9", "1.0.0-alpha", "1.0.0-rc.2", "1.0.0-rc.10", "1.0.0"]


@pytest.mark.parametrize("text", ["20261220", "2026-W51-1", "2026-12-20 12:00"])
def test_edge_released_at_forms_outside_the_shared_subset_are_refused(text):
    assert mf.parse_released_at(text) is None


@pytest.mark.parametrize("path", ["evil.py ", "evil.py.", "dir./x.json"])
def test_edge_windows_trailing_space_or_dot_is_refused(path):
    assert mf.path_problem(path)


@pytest.mark.parametrize("path", [
    "MODEL_CARD.md:x", RUN + "/fold_0/checkpoint_final.pth:stream", "a/b:c/d.json", "a:",
])
def test_a_colon_anywhere_is_refused(path):
    """#444 PM decision 3: Windows alternate data streams, not only drive letters."""
    assert "':'" in mf.path_problem(path)


@pytest.mark.parametrize("path", ["CON", "nul.txt", "a/COM1/x.json", "lpt9.md", "Aux"])
def test_windows_reserved_names_are_refused(path):
    assert "reserves" in mf.path_problem(path)


@pytest.mark.parametrize("path", ["console.md", "a/nullable.json", "com10.txt", "lpt.md"])
def test_names_that_only_start_like_reserved_ones_are_fine(path):
    assert mf.path_problem(path) is None


def test_entries_that_differ_only_in_case_are_refused():
    _, errors = check(with_entries(bundle(), ("model_card.md", b"x")))
    assert any_contains(errors, "differ only in case")


def test_a_bundle_that_unpacks_too_large_is_refused_unread(monkeypatch):
    monkeypatch.setattr(mf, "MAX_BUNDLE_UNCOMPRESSED", 100)
    m, errors = check(bundle())
    assert m is None and any_contains(errors, "unpacks to more than")


def test_edge_missing_required_file_is_reported_with_other_errors():
    m = valid_manifest()
    m["title"] = ""
    m["files"].pop("MODEL_CARD.md")
    errors = mf.validate_manifest(m)
    assert any_contains(errors, "title") and any_contains(errors, "MODEL_CARD.md")
