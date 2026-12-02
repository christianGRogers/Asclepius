"""#404: both launchers place dataset.json in nnUNet_preprocessed/<DS>/ before
`nnUNetv2_preprocess`, refuse a differing copy, and refuse in seconds if anything preprocess
reads from there is missing.

Each case runs for 1-L's `prepare` (Dataset718) and 1-F's `prep` (Dataset719). The resume tests
drive the real `prepare` / `prep` from `.plans_done` on, with the case-reading steps stubbed out;
the last test runs nnU-Net 2.8.1's real `nnUNetv2_preprocess` on a one-case synthetic dataset
(CI's janus1l job installs nnU-Net; the Tests job skips it). Synthetic data only: no CT, label,
prediction or score of any case is read, and nothing runs on a cluster."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "trillium" / "janus1l" / "lib", ROOT / "trillium" / "janus1f" / "lib"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from janus1f import dataset, ppinputs  # noqa: E402
from janus1l import cases, config, prepare  # noqa: E402


# ------------------------------------------------------------------ the two launchers, driven alike
class L1:
    """1-L: `python -m janus1l.prepare`; Dataset718, labels 0..4."""

    name, mod, err, plans = "1-L", prepare, prepare.PrepareError, config.PLANS

    @staticmethod
    def dataset_json(n):
        return prepare.dataset_json(n)

    @staticmethod
    def stage(work, monkeypatch, calls):
        """Everything before .plans_done is done; the case-reading steps are stubbed."""
        j0 = work / "j0"
        j0.mkdir()
        (j0 / "dataset.json").write_text(json.dumps({"labels": config.LABELS}))
        p = prepare.paths(str(work))
        Path(p["raw"]).mkdir(parents=True)
        (Path(p["raw"]) / prepare.OWN).write_text("made by trillium/janus1l (#306)\n")
        (work / "prepare_census.json").write_text("{}")
        for m in (".raw_done", ".plans_done"):
            (work / m).write_text("ok")
        sp = cases.load()
        monkeypatch.setattr(prepare, "check_raw", lambda w, s: (720, 720))
        monkeypatch.setattr(prepare, "preprocessed_ids", lambda w: cases.index718(sp))
        monkeypatch.setattr(prepare, "run", _fake_run(p["pp"], config.PLANS, calls))
        return p, lambda: prepare.prepare(
            str(work), str(j0), str(work / "cases"), str(work / "icx"), 4
        )

    @staticmethod
    def label_values():
        return [0, 1, 4]


class L1F:
    """1-F: `python -m janus1f.dataset prep`; Dataset719, labels 0..12 and ignore 13."""

    name, mod, err, plans = "1-F", dataset, dataset.PrepError, dataset.PLANS

    @staticmethod
    def dataset_json(n):
        return dataset.dataset_json(n)

    @staticmethod
    def stage(work, monkeypatch, calls):
        p = dataset.paths(str(work))
        Path(p["raw"]).mkdir(parents=True)
        (Path(p["raw"]) / dataset.OWN).write_text("made by trillium/janus1f prep\n")
        (work / "layout.json").write_text("{}")
        (work / "prep_census.json").write_text(json.dumps({"converter": {}}))
        for m in (".labels_done", ".plans_done"):
            (work / m).write_text("ok")
        monkeypatch.setattr(dataset, "check_raw_dataset", lambda w, s: (620, 620))
        monkeypatch.setattr(dataset, "run", _fake_run(p["pp"], dataset.PLANS, calls))
        return p, lambda: dataset.prep(
            str(work), str(work / "layout.json"), str(work / "icx"), str(work / "j0"), 4
        )

    @staticmethod
    def label_values():
        return [0, 1, 12, 13]


LAUNCHERS = [L1, L1F]


def _fake_run(pp, plans, calls):
    """Stands in for the launcher's `run`: records the command and what preprocess would find."""

    def run(cmd, env=None, log=None):
        calls.append(
            (list(cmd), {f: os.path.isfile(os.path.join(pp, f)) for f in ppinputs.needed(plans)})
        )

    return run


def _plans_placed(p, plans):
    """What place_plans leaves (moved plans, Janus 0's fingerprint), as synthetic stand-ins."""
    Path(p["pp"]).mkdir(parents=True, exist_ok=True)
    (Path(p["pp"]) / (plans + ".json")).write_text("{}")
    (Path(p["pp"]) / ppinputs.FINGERPRINT).write_text("{}")


def _raw_dataset_json(L, p, n):
    raw = Path(p["raw"]) / "dataset.json"
    raw.write_text(json.dumps(L.dataset_json(n), indent=1))
    return raw


# ---------------------------------------------------- the three re-run cases, per launcher
@pytest.mark.parametrize("L", LAUNCHERS, ids=lambda L: L.name)
def test_a_run_resuming_after_plans_done_places_dataset_json(L, tmp_path, monkeypatch):
    calls = []
    p, go = L.stage(tmp_path, monkeypatch, calls)
    raw = _raw_dataset_json(L, p, 720 if L is L1 else 620)
    _plans_placed(p, L.plans)
    assert not (
        Path(p["pp"]) / "dataset.json"
    ).exists()  # the lead's case: .plans_done, no preprocessed copy
    assert go() == 0
    assert (Path(p["pp"]) / "dataset.json").read_bytes() == raw.read_bytes()
    [(cmd, present)] = calls
    assert cmd[0] == "nnUNetv2_preprocess" and all(present.values()), present


@pytest.mark.parametrize("L", LAUNCHERS, ids=lambda L: L.name)
def test_an_identical_existing_copy_is_accepted(L, tmp_path, monkeypatch):
    calls = []
    p, go = L.stage(tmp_path, monkeypatch, calls)
    raw = _raw_dataset_json(L, p, 720 if L is L1 else 620)
    _plans_placed(p, L.plans)
    cp = Path(p["pp"]) / "dataset.json"
    cp.write_bytes(raw.read_bytes())  # the lead's hand copy
    before = os.stat(cp).st_mtime_ns
    assert go() == 0
    assert cp.read_bytes() == raw.read_bytes() and os.stat(cp).st_mtime_ns == before
    assert [c[0][0] for c in calls] == ["nnUNetv2_preprocess"]


@pytest.mark.parametrize("L", LAUNCHERS, ids=lambda L: L.name)
def test_a_differing_copy_refuses_and_is_not_overwritten(L, tmp_path, monkeypatch):
    calls = []
    p, go = L.stage(tmp_path, monkeypatch, calls)
    raw = _raw_dataset_json(L, p, 720 if L is L1 else 620)
    _plans_placed(p, L.plans)
    cp = Path(p["pp"]) / "dataset.json"
    other = json.dumps(L.dataset_json(5))  # same labels, other numTraining: still a difference
    cp.write_text(other)
    with pytest.raises(ppinputs.InputError, match="differs"):
        go()
    assert cp.read_text() == other and calls == []
    cp.write_bytes(raw.read_bytes() + b"\n")  # one byte more
    with pytest.raises(ppinputs.InputError, match="differs"):
        go()
    assert calls == []


# ---------------------------------------------------- the preprocess guard, per launcher
@pytest.mark.parametrize("L", LAUNCHERS, ids=lambda L: L.name)
@pytest.mark.parametrize("gone", ["fingerprint", "plans"])
def test_the_guard_refuses_a_missing_input_before_preprocess(L, gone, tmp_path, monkeypatch):
    calls = []
    p, _ = L.stage(tmp_path, monkeypatch, calls)
    _raw_dataset_json(L, p, 3)
    _plans_placed(p, L.plans)
    f = ppinputs.FINGERPRINT if gone == "fingerprint" else L.plans + ".json"
    (Path(p["pp"]) / f).unlink()
    with pytest.raises(ppinputs.InputError, match=f"lacks {f}"):
        L.mod.preprocess(str(tmp_path), 1)
    assert calls == []


@pytest.mark.parametrize("L", LAUNCHERS, ids=lambda L: L.name)
def test_no_raw_dataset_json_or_no_preprocessed_folder_refuses(L, tmp_path, monkeypatch):
    calls = []
    p, _ = L.stage(tmp_path, monkeypatch, calls)
    with pytest.raises(ppinputs.InputError, match="raw dataset"):
        L.mod.preprocess(str(tmp_path), 1)
    _raw_dataset_json(L, p, 3)
    with pytest.raises(ppinputs.InputError, match="plans were not placed"):
        L.mod.preprocess(str(tmp_path), 1)
    assert calls == []


def test_1f_reads_the_copy_with_check_dataset_json(tmp_path, monkeypatch):
    """1-F's copy must pass check_dataset_json (ignore 13, labels 0..12)."""
    calls = []
    p, _ = L1F.stage(tmp_path, monkeypatch, calls)
    _plans_placed(p, dataset.PLANS)
    d = dataset.dataset_json(3)
    d["labels"]["ignore"] = 255
    (Path(p["raw"]) / "dataset.json").write_text(json.dumps(d))
    with pytest.raises(dataset.PrepError, match="ignore"):
        dataset.preprocess(str(tmp_path), 1)
    assert calls == []


def test_the_list_is_what_nnunet_2_8_1_preprocess_and_the_trainer_read():
    assert ppinputs.needed("P") == ("dataset.json", "dataset_fingerprint.json", "P.json")


def test_no_fingerprint_or_plan_command_is_added():
    for m in (prepare, dataset):
        src = Path(m.__file__).read_text()
        assert "plan_experiment(" not in src and "extract_fingerprint(" not in src
    assert prepare.FORBIDDEN == (
        "nnUNetv2_extract_fingerprint",
        "nnUNetv2_plan_experiment",
        "nnUNetv2_plan_and_preprocess",
    )


# ---------------------------------------------------- the real nnUNetv2_preprocess, per launcher
def _real_plans(ds):
    src = ROOT / "trillium-results" / "round5" / "atlas" / "results" / (config.PLANS + ".json")
    plans = json.loads(src.read_text())
    plans["dataset_name"] = ds
    plans["image_reader_writer"] = "NibabelIOWithReorient"
    return plans


@pytest.mark.parametrize("L", LAUNCHERS, ids=lambda L: L.name)
def test_real_nnunet_preprocess_finds_every_input_it_reads(L, tmp_path):
    """nnU-Net 2.8.1's own `nnUNetv2_preprocess` on one synthetic case. With only the plans and
    the fingerprint in the preprocessed folder it fails on dataset.json (#404); after the
    launcher's placement and guard it completes with nothing else in that folder, so the guard's
    list is complete."""
    pytest.importorskip("nnunetv2")
    nib = pytest.importorskip("nibabel")
    w = tmp_path / "w"
    p = L.mod.paths(str(w))
    for d in ("imagesTr", "labelsTr"):
        Path(p["raw"], d).mkdir(parents=True)
    rng = np.random.default_rng(0)
    aff = np.diag([0.5, 0.5, 0.5, 1.0])
    img = rng.normal(0, 100, (12, 12, 12)).astype(np.int16)
    lab = np.zeros((12, 12, 12), np.uint8)
    for i, v in enumerate(L.label_values()[1:]):
        lab[2 + 3 * i : 4 + 3 * i, 3:9, 3:9] = v
    nib.save(nib.Nifti1Image(img, aff), str(Path(p["raw"], "imagesTr", "c0000_0000.nii.gz")))
    nib.save(nib.Nifti1Image(lab, aff), str(Path(p["raw"], "labelsTr", "c0000.nii.gz")))
    _raw_dataset_json(L, p, 1)
    Path(p["pp"]).mkdir(parents=True)
    plans = _real_plans(os.path.basename(p["pp"]))
    ident = plans["configurations"]["3d_fullres"]["data_identifier"]
    (Path(p["pp"]) / (L.plans + ".json")).write_text(json.dumps(plans))
    (Path(p["pp"]) / ppinputs.FINGERPRINT).write_text("{}")  # the trainer's, not preprocess's
    ds_id = dataset.DS_ID if L is L1F else config.DS_ID
    cmd = ["nnUNetv2_preprocess", "-d", str(ds_id), "-plans_name", L.plans, "-c", "3d_fullres"]
    env = L.mod.nnunet_env(str(w))
    # the bug: plans and fingerprint placed, no dataset.json: fails in DefaultPreprocessor.run
    r = subprocess.run(cmd + ["-np", "1"], env=env, capture_output=True, text=True)
    assert r.returncode != 0 and "dataset.json" in r.stderr, r.stderr[-600:]
    # the fix: the launcher's own preprocess (placement, guard, then the real command)
    L.mod.preprocess(str(w), 1)
    assert sorted(os.listdir(p["pp"])) == sorted(
        list(ppinputs.needed(L.plans)) + ["gt_segmentations", ident]
    )
    out = os.listdir(Path(p["pp"]) / ident)
    assert any(f.startswith("c0000") for f in out), out
