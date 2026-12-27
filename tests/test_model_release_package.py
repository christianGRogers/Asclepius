"""model-release package (#447): a tiny fake nnU-Net model -> the #444 bundle, and every refusal."""

import io
import json
import os
import pickle
import zipfile
from pathlib import Path

import pytest

from modelrelease import guard as release_guard
from modelrelease import package as pk
from modelrelease import spec

REPO = Path(__file__).resolve().parents[1]
RELEASED = "2026-12-25T12:00:00Z"
# ImageCAS-X train cases no release rule refuses (checked in test_guard_passes_open_cases).
OPEN = ["c0001", "c0005", "c0009"]

TOML = """
name = "tiny"
version = "0.1.0"
title = "Tiny test model"
description = "A fake model for the tests."
decode = "argmax"
license = "CC-BY-4.0"
min_module_version = "0.1.0"
min_vram_gb = 4

[model]
nnunet_version = "2.8.1"
dataset = "Dataset999_Tiny"
trainer = "nnUNetTrainer"
plans = "nnUNetPlans"
configuration = "3d_fullres"
folds = [0, 1]

[labels]
"1" = "LM"
"2" = "LAD"

[colors]
"1" = [242, 64, 51]
"2" = [51, 179, 77]

[inputs]
modality = "CT"
spacing_note = "Any CT."

[ledger]
splits = "Dataset999_Tiny/splits_final.json"
"""


def fake_checkpoint(n, payload=None):
    """A torch-format checkpoint (a zip holding ``archive/data.pkl``) whose pickle references no
    global at all, so any allowlist passes it."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("archive/data.pkl", payload if payload is not None else pickle.dumps(
            {"epoch": n, "weights": [n] * 1000}, protocol=2))
        zf.writestr("archive/version", "3\n")
    return buf.getvalue()


@pytest.fixture
def scanner(monkeypatch):
    """Spies on the real shared scan (#450's ``inference_bundle.scan_checkpoint``) without
    replacing it: records which checkpoints ``package`` scanned."""
    real = spec.scan_checkpoint
    seen = []

    def scan(source):
        seen.append(Path(source).parent.name)
        return real(source)

    monkeypatch.setattr(spec, "scan_checkpoint", scan)
    return seen


@pytest.fixture
def model(tmp_path, monkeypatch):
    """A results folder with two folds, a ledger, and models/tiny.toml."""
    toml = tmp_path / "models" / "tiny.toml"
    toml.parent.mkdir()
    toml.write_text(TOML)
    td = tmp_path / "results" / "Dataset999_Tiny" / "nnUNetTrainer__nnUNetPlans__3d_fullres"
    for n in (0, 1):
        (td / f"fold_{n}").mkdir(parents=True)
        (td / f"fold_{n}" / "checkpoint_final.pth").write_bytes(fake_checkpoint(n))
    for f in spec.TRAINER_FILES:
        (td / f).write_text(json.dumps({"file": f}))
    (td / "dataset.json").write_text(json.dumps({"file": "dataset.json",
                                                 "labels": {"background": 0, "LM": 1, "LAD": 2},
                                                 "numTraining": len(OPEN)}))
    pre = tmp_path / "pre" / "Dataset999_Tiny"
    pre.mkdir(parents=True)
    (pre / "splits_final.json").write_text(json.dumps(
        [{"train": OPEN[:2], "val": OPEN[2:]}, {"train": OPEN[1:], "val": OPEN[:1]}]))
    monkeypatch.setenv("nnUNet_preprocessed", str(tmp_path / "pre"))
    monkeypatch.setattr(pk, "git_tag_exists", lambda repo, tag, log=None: False)
    return {"toml": toml, "results": tmp_path / "results", "td": td, "out": tmp_path / "out",
            "splits": pre / "splits_final.json", "tmp": tmp_path}


def run(m, **kw):
    args = dict(results=m["results"], out=m["out"], toml=m["toml"], released_at=RELEASED,
                log=lambda *a: None)
    args.update(kw)
    return pk.package("tiny", **args)


def test_package_writes_the_contract_bundle(model):
    r = run(model)
    bundle = model["out"] / "tiny-0.1.0.zip"
    assert r["bundle"] == bundle and bundle.is_file()
    with zipfile.ZipFile(bundle) as zf:
        names = set(zf.namelist())
        man = json.loads(zf.read("model.json"))
        card = zf.read("MODEL_CARD.md").decode()
    td = "nnunet_results/Dataset999_Tiny/nnUNetTrainer__nnUNetPlans__3d_fullres"
    assert names == {"model.json", "MODEL_CARD.md", f"{td}/plans.json", f"{td}/dataset.json",
                     f"{td}/dataset_fingerprint.json", f"{td}/fold_0/checkpoint_final.pth",
                     f"{td}/fold_1/checkpoint_final.pth"}
    assert list(man) == [k for k in spec.MANIFEST_KEYS if k not in spec.OPTIONAL_KEYS]
    assert man["released_at"] == RELEASED and man["folds"] == [0, 1]
    assert man["files"][f"{td}/fold_1/checkpoint_final.pth"] == spec.sha256_file(
        model["td"] / "fold_1" / "checkpoint_final.pth")
    assert "Tiny test model" in card and "\u2014" not in card
    sha_line = (model["out"] / "tiny-0.1.0.zip.sha256").read_text()
    assert r["sha256"] == spec.sha256_file(bundle)
    assert sha_line == f"{r['sha256']}  tiny-0.1.0.zip\n"
    assert json.loads((model["out"] / "tiny-0.1.0.model.json").read_text()) == man
    assert not (model["out"] / "model.json").exists()
    log = json.loads((model["out"] / "tiny-0.1.0.package.json").read_text())
    assert log["guard"]["identifiers"] == 3 and log["guard"]["pins"]
    assert not list(model["out"].glob("*.partial"))
    assert pk.verify_bundle(bundle) == man


def test_package_is_reproducible(model, tmp_path):
    a = run(model)["sha256"]
    b = run(model, out=tmp_path / "out2")["sha256"]
    assert a == b


def test_ledger_from_toml_relative_to_nnunet_preprocessed(model):
    run(model)  # no --splits: [ledger] splits under $nnUNet_preprocessed


def test_missing_fold_refused(model):
    (model["td"] / "fold_1" / "checkpoint_final.pth").unlink()
    with pytest.raises(pk.PackageError, match="fold 1"):
        run(model)
    assert not model["out"].exists() or not any(model["out"].iterdir())


def test_missing_trainer_file_refused(model):
    (model["td"] / "plans.json").unlink()
    with pytest.raises(pk.PackageError, match="plans.json"):
        run(model)


def test_existing_version_refused_by_tag(model, monkeypatch):
    monkeypatch.setattr(pk, "git_tag_exists",
                        lambda repo, tag, log=None: tag == "model-tiny-v0.1.0")
    with pytest.raises(pk.PackageError, match="model-tiny-v0.1.0 already exists"):
        run(model)


def test_existing_version_refused_by_bundle(model):
    run(model)
    with pytest.raises(pk.PackageError, match="already exists"):
        run(model)


@pytest.mark.parametrize("name, why", [
    ("c0002", "A14 sealed"),                                  # sealed ImageCAS-X test
    ("imagecas_0003", "A14 sealed"),                          # the same case, SegQueue's name
    ("c0002__r2", "A14 sealed"),                              # a read of it
    ("TotalSegmentator-cardiac__s0001", "twin"),              # a TotalSegmentator twin
    ("c0003", "Janus-M seal"),                                # JA6
    ("annotator_benchmark_0001", "benchmark"),
    ("some_case", "maps to no case"),
])
def test_refused_training_case(model, name, why):
    model["splits"].write_text(json.dumps([{"train": OPEN + [name], "val": []}]))
    with pytest.raises(release_guard.TrainedOnSealedError, match=why):
        run(model, splits=model["splits"])
    assert not (model["out"] / "tiny-0.1.0.zip").exists()


def test_quality0_refused():
    a14 = json.loads((REPO / "trillium" / "sealed_test.json").read_text())
    g = release_guard.ReleaseGuard()
    for case in a14["excluded_dev_cases_in_quality0"][:3]:
        assert "quality-0" in g.reason(case)
    for case in a14["sealed_quality0"][:3]:
        assert g.reason(case)  # A14 sealed (it is also quality-0)


def test_guard_passes_open_cases():
    g = release_guard.ReleaseGuard()
    assert [g.reason(c) for c in OPEN] == [None, None, None]
    assert g.reason("TotalSegmentator-cardiac__s0002") is None


@pytest.mark.parametrize("content, match", [
    (None, "not found"),
    ("{}", "splits_final"),
    ("[]", "splits_final"),
    ('[{"train": [], "val": []}]', "names no case"),
    ("not json", "training ledger"),
])
def test_bad_ledger_refused(model, content, match):
    if content is None:
        model["splits"].unlink()
    else:
        model["splits"].write_text(content)
    with pytest.raises(release_guard.TrainedOnSealedError, match=match):
        run(model, splits=model["splits"])


def test_empty_license_refused(model):
    model["toml"].write_text(TOML.replace('license = "CC-BY-4.0"', 'license = ""'))
    with pytest.raises(pk.PackageError, match="no license"):
        run(model)


@pytest.mark.parametrize("old, new, match", [
    ('decode = "argmax"', 'decode = "my_decoder"', "not a decoder"),
    ('version = "0.1.0"', 'version = "1.0"', "version"),
    ('folds = [0, 1]', 'folds = []', "folds"),
    ('"2" = [51, 179, 77]', '"2" = [0.2, 0.7, 0.3]', "colour"),
    ('"2" = [51, 179, 77]', '"2" = [51, 179, 300]', "colour"),
    ('[ledger]\nsplits = "Dataset999_Tiny/splits_final.json"', '', "ledger"),
    ('min_vram_gb = 4', 'min_vram_gb = 4\nentrypoint = "run.py"', "unknown key"),
])
def test_bad_toml_refused(model, old, new, match):
    assert old in TOML
    model["toml"].write_text(TOML.replace(old, new))
    with pytest.raises(spec.SpecError, match=match):
        run(model)


def test_em_dash_in_card_refused(model):
    model["toml"].write_text(TOML.replace("A fake model", "A fake \u2014 model"))
    with pytest.raises(pk.PackageError, match="dash"):
        run(model)


def _rezip(src, dst, change):
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(dst, "w") as b:
        for info in a.infolist():
            data = change(info.filename, a.read(info.filename))
            if data is not None:
                b.writestr(info.filename, data)


def test_verify_refuses_tampering(model, tmp_path):
    bundle = run(model)["bundle"]
    bad = tmp_path / "bad" / bundle.name
    bad.parent.mkdir()
    _rezip(bundle, bad, lambda n, d: d + b"x" if n.endswith("fold_0/checkpoint_final.pth") else d)
    with pytest.raises(spec.SpecError, match="sha256"):
        pk.verify_bundle(bad)
    _rezip(bundle, bad, lambda n, d: d)
    with zipfile.ZipFile(bad, "a") as zf:
        zf.writestr("run.py", "print('hi')")
    with pytest.raises(spec.SpecError, match="no code"):  # the shared path rules
        pk.verify_bundle(bad)
    _rezip(bundle, bad, lambda n, d: d)
    with zipfile.ZipFile(bad, "a") as zf:
        zf.writestr("extra.txt", "hi")
    with pytest.raises(spec.SpecError, match="unlisted"):
        pk.verify_bundle(bad)


def test_manifest_refuses_executable_paths():
    man = json.loads(json.dumps(_manifest()))
    man["files"]["hook.py"] = "0" * 64
    with pytest.raises(spec.SpecError, match="executable"):
        spec.validate_manifest(man)


def _manifest():
    conf = spec.load_toml(REPO / "models" / "janus0.toml")
    conf["license"] = "test"
    files = {p: "a" * 64 for p in spec.expected_files({**conf["model"], "folds": [0]})}
    return spec.manifest_from_toml(conf, files, RELEASED)


# D75 (#486), amending D71: no dataset named in the license.
D75_LICENSE = ("Research use only, not for clinical use. Shared only with approved Inference "
               "Engine users.")


def test_janus0_toml_is_valid_licensed_and_names_the_ja6_exception():
    conf = spec.load_toml(REPO / "models" / "janus0.toml")
    assert conf["labels"] == {"1": "LM", "2": "LAD", "3": "LCx", "4": "RCA"}
    assert conf["decode"] == "argmax" and conf["license"] == D75_LICENSE
    assert conf["ledger"]["ja6_exception"] == "D67"
    assert release_guard.ja6_exception(conf) == "D67"
    assert _manifest()["dataset"] == "Dataset715_ICX4"


def _manifest_1l():
    conf = spec.load_toml(REPO / "models" / "janus1l.toml")
    conf["license"] = "test"
    files = {p: "a" * 64 for p in spec.expected_files(conf["model"])}
    return spec.manifest_from_toml(conf, files, RELEASED)


def test_janus1l_toml_is_d69s_model():
    """D69 (#464): folds 0 and 1, fg_threshold at t_C = 0.35, module 0.2.0; D75's license (#486)."""
    conf = spec.load_toml(REPO / "models" / "janus1l.toml")
    assert conf["labels"] == {"1": "LM", "2": "LAD", "3": "LCx", "4": "RCA"}
    assert conf["model"]["folds"] == [0, 1] and conf["model"]["nnunet_version"] == "2.8.1"
    assert conf["model"]["dataset"] == "Dataset718_Janus1L"
    assert conf["model"]["trainer"] == "nnUNetTrainer_janus1l"
    assert conf["decode"] == "fg_threshold" and conf["decode_params"] == {"t": 0.35}
    assert conf["min_module_version"] == "0.2.0" and conf["license"] == D75_LICENSE
    man = _manifest_1l()
    assert man["decode_params"] == {"t": 0.35}
    assert list(man) == [k for k in spec.MANIFEST_KEYS if k != "network_trainer"]
    assert sorted(f for f in man["files"] if f.endswith(".pth")) == [
        spec.trainer_dir(man) + f"/fold_{n}/checkpoint_final.pth" for n in (0, 1)]
    # The shared validator, the one the server runs, takes it too.
    from inference_bundle import validate_manifest as shared_validate
    assert shared_validate(man) == []
    card = pk.model_card(conf, RELEASED)
    assert "`fg_threshold (t = 0.35)`" in card
    assert "A tree-F1 gain over Janus 0 was not shown" in card
    assert "+0.0092" in card and "non-inferior" in card


def test_janus1l_toml_names_the_ja6_exception_as_a_fine_tune_of_janus0():
    """D73 (#475): janus1l.toml loads, its JA6 exception (D69, fine-tuned from janus0) is
    accepted, and a ledger holding an A14 sealed case is still refused for it."""
    conf = spec.load_toml(REPO / "models" / "janus1l.toml")
    assert conf["ledger"]["fine_tuned_from"] == "janus0"
    assert conf["ledger"]["ja6_exception"] == "D69"
    decision = release_guard.ja6_exception(conf)
    assert decision == "D69"
    assert "JA6" in conf["card"]["training_data"]
    ja6 = _ja6_cases()
    log = release_guard.refuse_trained_on_sealed(OPEN + ja6, ja6_exception=decision,
                                                 model="janus1l")
    assert log["ja6_exception"]["cases"] == sorted(ja6)
    with pytest.raises(release_guard.TrainedOnSealedError, match="A14 sealed") as e:
        release_guard.refuse_trained_on_sealed(OPEN + ja6 + ["c0002"], ja6_exception=decision,
                                               model="janus1l")
    assert "1 of" in str(e.value) and "JA6" not in str(e.value)


def test_janus0s_model_json_has_no_decode_params():
    assert "decode_params" not in _manifest()


FG_TOML = (TOML.replace('decode = "argmax"', 'decode = "fg_threshold"')
           .replace('min_module_version = "0.1.0"', 'min_module_version = "0.2.0"')
           + "\n[decode_params]\nt = 0.35\n")


def test_package_fg_threshold_model(model):
    model["toml"].write_text(FG_TOML)
    out = run(model)
    with zipfile.ZipFile(out["bundle"]) as zf:
        man = json.loads(zf.read("model.json"))
        card = zf.read("MODEL_CARD.md").decode()
    assert man["decode"] == "fg_threshold" and man["decode_params"] == {"t": 0.35}
    assert "fg_threshold (t = 0.35)" in card
    pk.verify_bundle(out["bundle"])


@pytest.mark.parametrize("old, new, match", [
    ("t = 0.35", "t = 1.5", "between 0 and 1"),
    ("t = 0.35", 't = "0.35"', "between 0 and 1"),
    ("t = 0.35", "t = 0.35\nu = 1", "does not take"),
    ("\n[decode_params]\nt = 0.35\n", "", "needs decode_params"),
    ('min_module_version = "0.2.0"', 'min_module_version = "0.1.0"', "needs min_module_version"),
])
def test_bad_fg_threshold_toml_refused(model, old, new, match):
    assert old in FG_TOML
    model["toml"].write_text(FG_TOML.replace(old, new))
    with pytest.raises(spec.SpecError, match=match):
        run(model)


def test_argmax_with_decode_params_refused(model):
    model["toml"].write_text(TOML + "\n[decode_params]\nt = 0.35\n")
    with pytest.raises(spec.SpecError, match="takes no decode_params"):
        run(model)


def test_manifest_with_fg_threshold_below_module_0_2_0_refused():
    man = _manifest_1l()
    man["min_module_version"] = "0.1.0"
    with pytest.raises(spec.SpecError, match="needs min_module_version"):
        spec.validate_manifest(man)


def test_cli_package(model, capsys):
    from modelrelease import cli

    code = cli.main(["package", "tiny", "--results", str(model["results"]), "--out",
                     str(model["out"]), "--splits", str(model["splits"]), "--repo", str(REPO),
                     "--released-at", RELEASED])
    # the CLI reads models/tiny.toml from --repo, which has none: a clean refusal
    assert code == 2 and "models/tiny.toml" in capsys.readouterr().err


def test_every_checkpoint_is_pickle_scanned(model, scanner):
    run(model)
    assert sorted(scanner) == ["fold_0", "fold_1"]


def test_pickle_scan_refusal_refuses(model):
    """The real shared scan refuses a checkpoint whose pickle names os.system."""
    evil = pickle.dumps(os.system, protocol=2)  # a GLOBAL 'posix system' / 'nt system'
    (model["td"] / "fold_1" / "checkpoint_final.pth").write_bytes(fake_checkpoint(1, evil))
    with pytest.raises(pk.PackageError, match="pickle scan refuses.*system"):
        run(model)
    assert not (model["out"] / "tiny-0.1.0.zip").exists()


def test_spec_uses_the_shared_module():
    import inference_bundle
    from inference_bundle import manifest as ib_manifest

    assert spec.scan_checkpoint is inference_bundle.scan_checkpoint
    assert spec.check_bundle is inference_bundle.check_bundle
    assert spec.path_problem is ib_manifest.path_problem
    assert spec.required_files is ib_manifest.required_files


def test_ledger_count_must_equal_num_training(model):
    (model["td"] / "dataset.json").write_text(json.dumps({"numTraining": 500}))
    with pytest.raises(pk.PackageError, match="numTraining = 500"):
        run(model)


@pytest.mark.parametrize("labels, needle", [
    ({"background": 0, "LAD": 1, "LM": 2}, "label 1 is 'LM' in model.json but 'LAD'"),
    ({"background": 0, "LM": 1}, "label 2 ('LAD') is in model.json labels but not in"),
    ({"background": 0, "LM": 1, "LAD": 2, "LCx": 3}, "label 3 ('LCx') is in dataset.json"),
])
def test_toml_labels_must_match_dataset_json(model, labels, needle):
    """D68 part 2 (#461): the TOML's labels are what nnU-Net trained, or nothing is written."""
    (model["td"] / "dataset.json").write_text(json.dumps({"labels": labels,
                                                          "numTraining": len(OPEN)}))
    with pytest.raises(pk.PackageError, match="differ from") as exc:
        run(model)
    assert needle in str(exc.value)
    assert not model["out"].exists() or not any(model["out"].iterdir())


def test_dataset_json_ignore_label_is_not_a_mismatch(model):
    (model["td"] / "dataset.json").write_text(json.dumps({
        "labels": {"background": 0, "LM": 1, "LAD": 2, "ignore": 3}, "numTraining": len(OPEN)}))
    assert run(model)["manifest"]["labels"] == {"1": "LM", "2": "LAD"}


def test_dataset_json_without_num_training_refused(model):
    (model["td"] / "dataset.json").write_text(json.dumps({"labels": {}}))
    with pytest.raises(pk.PackageError, match="no numTraining"):
        run(model)


def test_ledger_of_another_dataset_refused(model):
    other = model["tmp"] / "pre" / "Dataset998_Other" / "splits_final.json"
    other.parent.mkdir(parents=True)
    other.write_text(model["splits"].read_text())
    with pytest.raises(pk.PackageError, match="not in a Dataset999_Tiny folder"):
        run(model, splits=other)


def test_manifest_refuses_colon_in_paths():
    for bad in ("MODEL_CARD.md:hidden", "C:/x/plans.json"):
        man = json.loads(json.dumps(_manifest()))
        man["files"][bad] = "0" * 64
        with pytest.raises(spec.SpecError, match="':'"):
            spec.validate_manifest(man)


def test_verify_refuses_colon_entry(model, tmp_path):
    bundle = run(model)["bundle"]
    bad = tmp_path / "bad" / bundle.name
    bad.parent.mkdir()
    _rezip(bundle, bad, lambda n, d: d)
    with zipfile.ZipFile(bad, "a") as zf:
        zf.writestr("MODEL_CARD.md:ads", "hidden")
    with pytest.raises(spec.SpecError, match="':'"):
        pk.verify_bundle(bad)


def test_two_models_keep_their_own_manifest_copy(model, tmp_path):
    run(model)
    toml2 = tmp_path / "models" / "tiny2.toml"
    toml2.write_text(TOML.replace('name = "tiny"', 'name = "tiny2"'))
    pk.package("tiny2", results=model["results"], out=model["out"], toml=toml2,
               released_at=RELEASED, log=lambda *a: None)
    a = json.loads((model["out"] / "tiny-0.1.0.model.json").read_text())
    b = json.loads((model["out"] / "tiny2-0.1.0.model.json").read_text())
    assert (a["name"], b["name"]) == ("tiny", "tiny2")


def test_unreachable_origin_is_logged(tmp_path):
    lines = []
    assert pk.git_tag_exists(tmp_path, "model-x-v1.0.0", log=lines.append) is False
    assert any("unable to check origin" in ln for ln in lines)


# --- D71: the JA6 exception (#469) ----------------------------------------------------------------

def _ja6_cases(n=2):
    g = release_guard.ReleaseGuard()
    out = [c for c in sorted(g.g.janusm["seal"]) if g.is_ja6(c)]
    assert len(out) >= n
    return out[:n]


def _as_model(m, name, ledger_extra):
    """models/<name>.toml from TOML, with ``ledger_extra`` lines appended to [ledger]."""
    toml = m["tmp"] / "models" / f"{name}.toml"
    toml.write_text(TOML.replace('name = "tiny"', f'name = "{name}"') + ledger_extra)
    return toml


def _ledger(m, names):
    m["splits"].write_text(json.dumps([{"train": names[:-1], "val": names[-1:]}]))
    (m["td"] / "dataset.json").write_text(json.dumps(
        {"labels": {"background": 0, "LM": 1, "LAD": 2}, "numTraining": len(names)}))


def test_janus0_with_exception_packages_ja6_and_logs_them(model):
    ja6 = _ja6_cases()
    _ledger(model, OPEN + ja6)
    toml = _as_model(model, "janus0", 'ja6_exception = "D67"\n')
    r = pk.package("janus0", results=model["results"], out=model["out"], toml=toml,
                   released_at=RELEASED, log=lambda *a: None)
    assert r["bundle"].name == "janus0-0.1.0.zip"
    log = json.loads((model["out"] / "janus0-0.1.0.package.json").read_text())
    ex = log["ja6_exception"]
    assert ex == log["guard"]["ja6_exception"]
    assert ex["decision"] == "D67" and ex["model"] == "janus0"
    assert ex["cases"] == sorted(ja6) and ex["count"] == len(ja6)
    assert log["guard"]["release_guard_version"] == "2"


def test_janus0_without_exception_refuses_ja6(model):
    _ledger(model, OPEN + _ja6_cases())
    toml = _as_model(model, "janus0", "")
    with pytest.raises(release_guard.TrainedOnSealedError, match="JA6"):
        pk.package("janus0", results=model["results"], out=model["out"], toml=toml,
                   released_at=RELEASED, log=lambda *a: None)


def test_no_exception_logged_as_none(model):
    run(model)
    log = json.loads((model["out"] / "tiny-0.1.0.package.json").read_text())
    assert log["ja6_exception"] is None


def test_fine_tune_of_janus0_gets_the_exception(model):
    ja6 = _ja6_cases()
    _ledger(model, OPEN + ja6)
    toml = _as_model(model, "janus1l", 'ja6_exception = "D69"\nfine_tuned_from = "janus0"\n')
    pk.package("janus1l", results=model["results"], out=model["out"], toml=toml,
               released_at=RELEASED, log=lambda *a: None)
    ex = json.loads((model["out"] / "janus1l-0.1.0.package.json").read_text())["ja6_exception"]
    assert ex["decision"] == "D69" and ex["cases"] == sorted(ja6)


@pytest.mark.parametrize("name, extra, match", [
    ("tiny", 'ja6_exception = "D67"\n', "only for janus0"),
    ("janus9", 'ja6_exception = "D67"\nfine_tuned_from = "janus1f"\n', "not from 'janus1f'"),
    ("janus0", 'ja6_exception = "D12"\n', "not a decision that allows it"),
    ("janus1l", 'ja6_exception = "D1"\nfine_tuned_from = "janus0"\n', "not a decision"),
])
def test_exception_refused_for_other_models(model, name, extra, match):
    _ledger(model, OPEN)  # even with no JA6 case: naming it is itself refused
    toml = _as_model(model, name, extra)
    with pytest.raises(release_guard.TrainedOnSealedError, match=match):
        pk.package(name, results=model["results"], out=model["out"], toml=toml,
                   released_at=RELEASED, log=lambda *a: None)
    assert not list(model["out"].glob("*.zip"))


def test_fine_tune_needs_janus0_toml_in_the_repo(tmp_path):
    conf = {"name": "janus1l", "ledger": {"ja6_exception": "D69", "fine_tuned_from": "janus0"}}
    with pytest.raises(release_guard.TrainedOnSealedError, match="no models/janus0.toml"):
        release_guard.ja6_exception(conf, root=tmp_path)


@pytest.mark.parametrize("bad, why", [
    ("c0002", "A14 sealed"),                                  # sealed ImageCAS-X test
    ("TotalSegmentator-cardiac__s0001", "twin"),              # TotalSegmentator twin
    ("annotator_benchmark_0001", "benchmark"),
    ("some_case", "maps to no case"),
])
def test_exception_covers_ja6_only(model, bad, why):
    _ledger(model, OPEN + _ja6_cases() + [bad])
    toml = _as_model(model, "janus0", 'ja6_exception = "D67"\n')
    with pytest.raises(release_guard.TrainedOnSealedError, match=why) as e:
        pk.package("janus0", results=model["results"], out=model["out"], toml=toml,
                   released_at=RELEASED, log=lambda *a: None)
    assert "JA6" not in str(e.value) and "1 of" in str(e.value)


def test_exception_keeps_quality0_and_d27_refused():
    """Quality-0 and the D27 pool seal are refused with the exception on, as without it; a JA6
    case that is also A14 or quality-0 is refused as that, not let through."""
    g = release_guard.ReleaseGuard()
    a14 = json.loads((REPO / "trillium" / "sealed_test.json").read_text())
    for case in a14["excluded_dev_cases_in_quality0"][:3] + a14["sealed_quality0"][:3]:
        assert g.reason(case, ja6_exception=True)
        assert not g.is_ja6(case)
    for case in sorted(g.g.janusm["seal"]):
        if case in g.g.icx["a14_sealed"] or case in g.quality0:
            assert g.reason(case, ja6_exception=True)
    seal_names = _d27_names(g)[:3]
    assert seal_names
    for n in seal_names:
        assert "coronary pool seal" in g.reason(n, ja6_exception=True)
    assert "PLOS" in g.reason("PLOS-Peng2016__case001", ja6_exception=True)


def _d27_names(g):
    """<Source>__<case> names the D27 pool seal refuses (its sealed volumes, as stems)."""
    return sorted(v for v in g.g.seal.volumes if "__" in v)


def test_toml_rejects_bad_exception_forms(model):
    for line, match in [('ja6_exception = "67"\n', "ja6_exception"),
                        ('ja6_exception = 67\n', "ja6_exception"),
                        ('fine_tuned_from = "Janus 0"\n', "fine_tuned_from")]:
        model["toml"].write_text(TOML + line)
        with pytest.raises(spec.SpecError, match=match):
            spec.load_toml(model["toml"])


# --- #480: [ledger] predict_only (Dataset 718: the 620 + the locked 100) --------------------------

def _d45_split():
    return json.loads((REPO / "configs" / "janus1" / "split-2026-11.json").read_text())


def _janus1l_shaped(m, train=None, num_training=None):
    """Dataset 718's shape: a ledger of the D45 620 (two identical folds, val = 10 of them) and a
    dataset.json whose numTraining also counts the locked 100."""
    sp = _d45_split()
    train = sorted(sp["train620"]) if train is None else train
    entry = {"train": train, "val": train[:10]}
    m["splits"].write_text(json.dumps([entry, entry]))
    (m["td"] / "dataset.json").write_text(json.dumps(
        {"labels": {"background": 0, "LM": 1, "LAD": 2},
         "numTraining": len(set(train)) + 100 if num_training is None else num_training}))
    return _as_model(m, "janus1l", 'ja6_exception = "D69"\nfine_tuned_from = "janus0"\n'
                                   'predict_only = "locked100"\n')


def _package_1l(m, toml):
    return pk.package("janus1l", results=m["results"], out=m["out"], toml=toml,
                      released_at=RELEASED, log=lambda *a: None)


def test_janus1l_shaped_dataset_packages_and_logs_the_predict_only_list(model):
    toml = _janus1l_shaped(model)
    _package_1l(model, toml)
    log = json.loads((model["out"] / "janus1l-0.1.0.package.json").read_text())
    assert log["predict_only"] == {
        "list": "locked100", "count": 100, "ids_sha256": pk.LOCKED100_SHA256,
        "split": "configs/janus1/split-2026-11.json",
        "split_sha256": "19b832fee023986e1dc64b724fbf218fce71942b7f3908f5ae110388ca1b4dd3"}
    assert log["guard"]["identifiers"] == 620


def test_janus1l_ledger_with_a_locked_case_refused(model):
    sp = _d45_split()
    train = sorted(sp["train620"])[1:] + [sorted(sp["locked100"])[0]]
    toml = _janus1l_shaped(model, train=train, num_training=720)
    with pytest.raises(pk.PackageError, match="1 locked100 case.*prediction only"):
        _package_1l(model, toml)
    assert not list(model["out"].glob("*.zip"))


@pytest.mark.parametrize("n", [620, 719, 721])
def test_janus1l_wrong_count_still_refused(model, n):
    toml = _janus1l_shaped(model, num_training=n)
    with pytest.raises(pk.PackageError, match=f"720 in all.*numTraining = {n}"):
        _package_1l(model, toml)


def test_without_predict_only_count_is_unchanged(model):
    """Janus 0 (no predict_only): the 620 + 100 count is refused; the ledger alone must match."""
    toml = _janus1l_shaped(model)
    toml.write_text(toml.read_text().replace('predict_only = "locked100"\n', ""))
    with pytest.raises(pk.PackageError, match="names 620 cases.*numTraining = 720"):
        _package_1l(model, toml)


@pytest.mark.parametrize("value", ['"locked20"', '"val80"', "100", '["locked100"]'])
def test_predict_only_is_a_closed_set(model, value):
    model["toml"].write_text(TOML + f"predict_only = {value}\n")
    with pytest.raises(spec.SpecError, match="predict_only"):
        spec.load_toml(model["toml"])


def test_predict_only_refuses_a_changed_split(model, tmp_path):
    repo = tmp_path / "repo"
    (repo / "configs" / "janus1").mkdir(parents=True)
    sp = _d45_split()
    (repo / "configs" / "janus1" / "split-2026-11.json").write_text(json.dumps(sp))
    with pytest.raises(pk.PackageError, match="not the pinned D45 split"):
        pk.predict_only_list({"ledger": {"predict_only": "locked100"}}, repo)
    assert pk.predict_only_list({"ledger": {}}, repo) is None


def test_janus1l_toml_names_the_locked100_as_predict_only():
    conf = spec.load_toml(REPO / "models" / "janus1l.toml")
    assert conf["ledger"]["predict_only"] == "locked100"
    held = pk.predict_only_list(conf, REPO)
    assert held["count"] == 100 and held["ids_sha256"] == pk.LOCKED100_SHA256
    assert "predict_only" not in spec.load_toml(REPO / "models" / "janus0.toml")["ledger"]


# --------------------------------------------------------------------------
# network_trainer (#494): the stock class the module builds a custom trainer's network with


NT_TOML = (TOML.replace('trainer = "nnUNetTrainer"',
                        'trainer = "nnUNetTrainer_custom"\nnetwork_trainer = "nnUNetTrainer"')
           .replace('min_module_version = "0.1.0"', 'min_module_version = "0.5.0"'))


def _nt_model(model):
    model["toml"].write_text(NT_TOML)
    td = model["td"].parent / "nnUNetTrainer_custom__nnUNetPlans__3d_fullres"
    model["td"].rename(td)
    model["td"] = td
    return model


def test_package_writes_network_trainer_only_after_its_check(model, monkeypatch):
    _nt_model(model)
    calls = []

    def check(conf, sources, log=print, find_trainer=None):
        calls.append(conf["model"]["trainer"])
        return {"trainer": conf["model"]["trainer"], "network_trainer": "nnUNetTrainer"}

    monkeypatch.setattr(pk, "check_network_trainer", check)
    out = run(model, splits=model["splits"])
    assert calls == ["nnUNetTrainer_custom"]
    man = out["manifest"]
    assert man["network_trainer"] == "nnUNetTrainer" and man["trainer"] == "nnUNetTrainer_custom"
    assert list(man) == [k for k in spec.MANIFEST_KEYS if k != "decode_params"]
    pk.verify_bundle(out["bundle"])
    log = json.loads((model["out"] / "tiny-0.1.0.package.json").read_text())
    assert log["network_trainer"]["trainer"] == "nnUNetTrainer_custom"


def test_package_without_torch_or_nnunet_refuses_network_trainer(model, monkeypatch):
    """The check needs nnU-Net; without it nothing is written (run package on Trillium)."""
    import sys

    _nt_model(model)
    monkeypatch.setitem(sys.modules, "nnunetv2", None)
    with pytest.raises(pk.PackageError, match="needs torch and nnU-Net"):
        run(model, splits=model["splits"])
    assert not model["out"].exists() or not list(model["out"].glob("*.zip"))


def test_no_network_trainer_runs_no_check_and_writes_no_field(model, monkeypatch):
    monkeypatch.setattr(pk, "check_network_trainer", lambda *a, **k: None)
    out = run(model, splits=model["splits"])
    assert "network_trainer" not in out["manifest"]


@pytest.mark.parametrize("old, new, match", [
    ('network_trainer = "nnUNetTrainer"', 'network_trainer = "nnUNetTrainerNoMirroring"',
     "must be one of nnUNetTrainer"),
    ('min_module_version = "0.5.0"', 'min_module_version = "0.4.0"',
     "needs min_module_version 0.5.0"),
    ('trainer = "nnUNetTrainer_custom"', 'trainer = "nnUNetTrainer"', "only for a custom trainer"),
])
def test_bad_network_trainer_toml_refused(model, old, new, match):
    assert old in NT_TOML
    model["toml"].write_text(NT_TOML.replace(old, new))
    with pytest.raises(spec.SpecError, match=match):
        run(model)


@pytest.mark.parametrize("name, trainer", [("janus0", "nnUNetTrainerICX4"),
                                           ("janus1l", "nnUNetTrainer_janus1l")])
def test_janus_tomls_take_network_trainer(tmp_path, name, trainer):
    """The PM's follow-up (0.1.2): each Janus TOML with network_trainer and module 0.5.0 loads,
    and its model.json carries the field, which the shared validator (the server's) accepts."""
    import re

    from inference_bundle import validate_manifest

    text = (REPO / "models" / f"{name}.toml").read_text(encoding="utf-8")
    text = text.replace(f'trainer = "{trainer}"',
                        f'trainer = "{trainer}"\nnetwork_trainer = "nnUNetTrainer"')
    text = re.sub(r'min_module_version = "[^"]*"', 'min_module_version = "0.5.0"', text)
    toml = tmp_path / f"{name}.toml"
    toml.write_text(text, encoding="utf-8")
    conf = spec.load_toml(toml)
    files = {p: "a" * 64 for p in spec.expected_files(conf["model"])}
    man = spec.manifest_from_toml(conf, files, RELEASED)
    assert man["network_trainer"] == "nnUNetTrainer" and man["trainer"] == trainer
    assert validate_manifest(man) == []
    man["min_module_version"] = "0.4.0"
    assert any("needs min_module_version 0.5.0" in e for e in validate_manifest(man))
