"""trillium/janus1l, the Janus 1-L launcher (#306; L-A38): every `check` self-test, every refusal
L-A38 and the master plan §5 name, the Trillium headers, and the reuse of track 1-F's modules.
Synthetic data only: no CT, label, model output or score of any case is read.

Self-tests 4, 6, 8 and 13 need torch and nnU-Net 2.8.1. The ordinary Tests job has neither and
skips them; CI's `janus1l` job installs both and fails on any skip."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "trillium" / "janus1l"
LAUNCHER = HERE / "janus1l"
for p in (HERE / "lib", ROOT / "trillium" / "janus1f" / "lib"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from janus1l import (  # noqa: E402
    cases,
    cli,
    config,
    guards,
    jobs,
    ledger,
    plans1l,
    prepare,
    sbatch,
    selftest,
)


# ------------------------------------------------------------------ every self-test `check` runs
@pytest.mark.parametrize("test", selftest.TESTS, ids=lambda t: t.__name__[2:])
def test_check_selftest_passes(test):
    try:
        assert test()
    except selftest.Skip as e:
        pytest.skip(str(e))


def test_check_runs_every_selftest_l_a38_names():
    assert [t.__name__[2:] for t in selftest.TESTS] == [
        "split",
        "sealed",
        "no_plan_step",
        "strict_load",
        "fingerprint",
        "trainer_diff",
        "t_applied",
        "ensemble",
        "gate",
        "compile",
        "folders15",
        "ledger_first",
        "tp_equals_sp",
        "select_pin",
    ]


def test_a_missing_dependency_fails_check_but_skips_in_pytest(monkeypatch):
    def needs():
        raise selftest.Skip("torch is not installed")

    monkeypatch.setattr(selftest, "TESTS", (needs,))
    assert selftest.run(strict=True) == 1
    assert selftest.run(strict=False) == 0


# ------------------------------------------------------------------ reuse of 1-F (L-A38)
def test_shared_pieces_are_imported_from_janus1f_not_copied():
    import janus1f.pins
    import janus1f.plans
    import janus1f.split

    for m in (janus1f.pins, janus1f.split, janus1f.plans):
        assert (
            Path(m.__file__).resolve().parent == ROOT / "trillium" / "janus1f" / "lib" / "janus1f"
        )
    own = {p.name for p in (HERE / "lib" / "janus1l").glob("*.py")}
    assert not own & {"pins.py", "split.py", "plans.py"}
    assert cases.split is janus1f.split and plans1l.plans1f is janus1f.plans


def test_ledger_has_1l_order_and_no_readings():
    assert ledger.ORDER == ("Janus 1-L.1", "Janus 1-L.2") and ledger.MAX_LOOKS == 2


# ------------------------------------------------------------------ headers (D57, Q-R3-2)
def _ctx(tmp_path, **kw):
    return {**selftest._ctx(str(tmp_path)), "DRY": False, "USER": "", **kw}


def test_every_mode_writes_the_trillium_gpu_header(tmp_path):
    scripts = jobs.all_scripts(_ctx(tmp_path))
    assert {"prepare", "predict", "transfer", "collect", "s_predict", "s_collect"} <= set(scripts)
    for name, text in scripts.items():
        assert sbatch.check(text) == [], name
        hdr = [line for line in text.splitlines() if line.startswith("#SBATCH")]
        assert "#SBATCH --account=def-aso22" in hdr and "#SBATCH --gpus-per-node=1" in hdr, name
        assert not any("--mem" in h or "--partition" in h for h in hdr), name
    want = {
        "prepare": "3:00:00",
        "train_a1_link1": "23:50:00",
        "predict": "6:00:00",
        "transfer": "5:00:00",
        "collect": "3:00:00",
        "s_train_link3": "23:50:00",
    }
    for name, t in want.items():
        assert f"#SBATCH --time={t}" in scripts[name]


def test_sbatch_check_catches_a_fir_header():
    fir = sbatch.header("train", "x", "/l").replace(
        "--account=def-aso22", "--account=def-aso22_gpu"
    )
    assert sbatch.check(fir) and sbatch.check(
        sbatch.header("train", "x", "/l") + "#SBATCH --mem=280G\n"
    )
    with pytest.raises(ValueError):
        sbatch.header("cpu", "x", "/l")


# ---------------------------------------------- what the mode bodies carry (§5.3)
def test_train_body_is_the_recipe(tmp_path):
    t = jobs.train_link(_ctx(tmp_path, COMPILE="t"), "a2", 1)
    for s in (
        "SEGTRAIN_CT_WINDOW=off",
        "SEGTRAIN_SAVE_EVERY=10",
        "SEGTRAIN_SAVE_PROBABILITIES=0",
        "SEGTRAIN_MAX_SECONDS=84000",
        "nnUNet_compile=t",
        "unset SEGTRAIN_ITERATIONS SEGTRAIN_EPOCHS",
        'SEGTRAIN_FINETUNE_FROM="$M/fold_0/checkpoint_final.pth"',
        "SEGTRAIN_SEALED_LIST=",
        "nnUNetv2_train 718 3d_fullres 1 -tr nnUNetTrainer_janus1l"
        " -p nnUNetResEncUNetPlans_60G_iso05",
        "janus1l.guards ce-log",
    ):
        assert s in t, s
    assert "-pretrained_weights" not in t


def test_predict_runs_each_fold_and_ensembles_with_save_npz(tmp_path):
    t = jobs.predict(_ctx(tmp_path))
    assert "for f in 0 1" in t and "nnUNetv2_predict -f 0 1" not in t
    assert "--save_npz" in t and "nnUNet_compile=f" in t and "--disable_tta" in t
    assert "-chk checkpoint_final.pth" in t and "checkpoint_best" not in t
    assert "-d 715 -f 0 -tr nnUNetTrainerICX4" in t and guards.scores_nothing(t) == []
    a1 = jobs.predict(_ctx(tmp_path, A1_ONLY=True))
    assert "for f in 0;" in a1 and "nnUNetv2_ensemble" not in a1


def test_transfer_uses_the_0025_grid_and_deletes_the_d60_npz(tmp_path):
    t = jobs.transfer(_ctx(tmp_path))
    assert 'G="0.600 0.575 0.550' in t and "0.425" in t and '0.250"' in t
    assert t.count("--name-digits 3") == 2 and "--grid $G" in t
    assert "'%.2f' % float(" in t  # L-A35 #1, chosen_t is a string
    assert 'rm -f "$W/p/$m/d60/"*.npz' in t and "locked100" not in t
    assert guards.scores_nothing(t) == []


def test_status_reads_nothing_of_the_locked_100_before_collect(tmp_path):
    w = tmp_path / "j1l"
    (w / "results").mkdir(parents=True)
    (w / "results" / "gate_C.json").write_text(json.dumps({"verdict": "adopted", "branch": "x"}))
    out = subprocess.run(
        [sys.executable, "-m", "janus1l.cli", "status"],
        capture_output=True,
        text=True,
        env=_env(tmp_path, JANUS1L_DRYRUN="1"),
    )
    assert out.returncode == 0 and "adopted" not in out.stdout  # no .collect_done yet


# ------------------------------------------------------------------ refusals through the launcher
def _env(tmp_path, **kw):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("JANUS", "SEGTRAIN_"))}
    env.update(
        SCRATCH=str(tmp_path),
        JANUS1L_PYTHON=sys.executable,
        PYTHONPATH=os.pathsep.join([str(HERE / "lib"), str(ROOT / "trillium" / "janus1f" / "lib")]),
    )
    env.update(kw)
    return env


def _launch(tmp_path, *args, **env):
    return subprocess.run(
        ["bash", str(LAUNCHER), *args],
        capture_output=True,
        text=True,
        env=_env(tmp_path, JANUS1L_DRYRUN="1", **env),
    )


@pytest.mark.parametrize("value", [None, "", "x", "true"])
@pytest.mark.parametrize("mode", [["train", "a1"], ["s-train"], ["check"]])
def test_train_and_check_refuse_an_unset_or_malformed_compile_flag(tmp_path, mode, value):
    env = {} if value is None else {"JANUS0_COMPILE": value}
    r = _launch(tmp_path, *mode, **env)
    assert r.returncode != 0 and "REFUSE: JANUS0_COMPILE" in r.stderr


def test_train_dry_run_writes_two_chained_links(tmp_path):
    r = _launch(tmp_path, "train", "a1", JANUS0_COMPILE="f")
    assert r.returncode == 0, r.stderr
    assert (
        r.stdout.count("#SBATCH --job-name=janus1l-train-a1") == 2
        and "afterany:DRYRUN-" in r.stdout
    )


def test_launcher_refuses_an_unknown_mode_and_run(tmp_path):
    assert _launch(tmp_path, "score").returncode != 0
    r = _launch(tmp_path, "train", "a3", JANUS0_COMPILE="f")
    assert r.returncode != 0 and "a1|a2" in r.stderr


@pytest.mark.parametrize("mode", ["s-train", "s-look"])
def test_s_refuses_unless_collect_printed_s_triggers_true(tmp_path, mode):
    r = _launch(tmp_path, mode, JANUS0_COMPILE="f")
    assert r.returncode != 0 and "S is refused" in r.stderr
    g = tmp_path / "j1l" / "results"
    g.mkdir(parents=True)
    (g / "gate_C.json").write_text(json.dumps({"S_trigger": {"fires": False}}))
    r = _launch(tmp_path, mode, JANUS0_COMPILE="f")
    assert r.returncode != 0 and "S_triggers is not true" in r.stderr
    (g / "gate_C.json").write_text(json.dumps({"S_trigger": {"fires": True}}))
    r = _launch(tmp_path, mode, JANUS0_COMPILE="f")
    assert r.returncode == 0, r.stderr
    assert "janus1l-s-" in r.stdout


def test_collect_refuses_without_the_posted_rule_t_hash(tmp_path):
    r = _launch(tmp_path, "collect")
    assert r.returncode != 0 and "JANUS1L_RULE_T_SHA256 is unset" in r.stderr
    r = _launch(tmp_path, "collect", JANUS1L_RULE_T_SHA256="a" * 64)
    assert r.returncode == 0 and "RTS=" + "a" * 64 in r.stdout


def test_collect_refuses_a_second_run(tmp_path):
    ledger.open_look(str(tmp_path / "j1l" / "looks.json"), config.MODEL_C)
    r = _launch(tmp_path, "collect", JANUS1L_RULE_T_SHA256="a" * 64)
    assert r.returncode != 0 and "a second collect refuses" in r.stderr


# ---------------------------------------------- refusals in cli (as on Trillium, not a dry run)
def _checked(tmp_path, compile_="f"):
    ctx = _ctx(tmp_path, COMPILE=compile_)
    os.makedirs(ctx["W"], exist_ok=True)
    Path(ctx["W"], ".check_ok").write_text("JANUS0_COMPILE=f\n")
    return ctx


def test_every_mode_needs_a_check_with_the_same_compile_flag(tmp_path):
    ctx = _ctx(tmp_path)
    os.makedirs(ctx["W"])
    with pytest.raises(cli.Refuse, match="check"):
        cli.mode_prepare(ctx, [])
    ctx = _checked(tmp_path, "t")
    with pytest.raises(cli.Refuse, match="re-run check"):
        cli.mode_train(ctx, ["a1"])


def test_predict_refuses_without_the_completed_markers(tmp_path):
    ctx = _checked(tmp_path)
    with pytest.raises(cli.Refuse, match="completed"):
        cli.mode_predict(ctx, [])
    Path(ctx["W"], ".completed_a1").touch()
    with pytest.raises(cli.Refuse, match="completed_a2"):
        cli.mode_predict(ctx, [])
    Path(ctx["W"], ".completed_a2").touch()
    with pytest.raises(cli.Refuse, match="a2 has finished"):
        cli.mode_predict(ctx, ["--a1-only"])


def test_train_refuses_before_prepare_was_submitted(tmp_path):
    with pytest.raises(cli.Refuse, match="prepare"):
        cli.mode_train(_checked(tmp_path), ["a1"])


def test_collect_refuses_a_select_json_that_is_not_of_record(tmp_path):
    ctx = _checked(tmp_path)
    os.makedirs(ctx["W0"])
    Path(ctx["W0"], "select.json").write_text('{"chosen_t": "0.35"}')
    with pytest.raises(guards.GuardError, match="not the select.json of record"):
        cli.mode_collect(ctx, [])
    with pytest.raises(guards.GuardError, match="not the select.json of record"):
        cli.mode_transfer(ctx, [])


def test_collect_refuses_a_rule_t_json_other_than_the_posted(tmp_path, monkeypatch):
    ctx = _checked(tmp_path)
    os.makedirs(ctx["W0"])
    sel = Path(ctx["W0"], "select.json")
    sel.write_text('{"chosen_t": "0.35"}')
    monkeypatch.setattr(config, "SEL", guards.pins.sha256_file(str(sel)))
    Path(ctx["W"], "rule_t.json").write_text('{"t_C": 0.35}')
    with pytest.raises(guards.GuardError, match="not the posted"):
        cli.mode_collect(dict(ctx, RTS="b" * 64), [])
    with pytest.raises(guards.GuardError, match="unset"):
        cli.mode_collect(dict(ctx, RTS=""), [])


def test_check_refuses_a_class_weighted_ce_line(tmp_path):
    ctx = _ctx(tmp_path, DRY=True)
    d = Path(jobs.fold_dir(ctx, 0))
    d.mkdir(parents=True)
    (d / "training_log_2026_12_1.txt").write_text(
        "epoch 0\nICX4: class-weighted CE from x: [1, 2]\n"
    )
    with pytest.raises(guards.GuardError, match="class-weighted CE"):
        cli.check_lines(ctx)
    (d / "training_log_2026_12_1.txt").write_text("epoch 0\n")
    assert any("no class-weighted CE line" in line for line in cli.check_lines(ctx))


def test_guards_ce_log_exit_code(tmp_path):
    (tmp_path / "training_log_1.txt").write_text("class-weighted CE\n")
    assert guards.main(["ce-log", str(tmp_path)]) == 4
    (tmp_path / "training_log_1.txt").write_text("fine\n")
    assert guards.main(["ce-log", str(tmp_path)]) == 0


# ------------------------------------------------------------------ prepare and the data rules
def test_prepare_refuses_a_used_dataset_id(tmp_path):
    (tmp_path / "nnunet_raw" / "Dataset718_Other").mkdir(parents=True)
    with pytest.raises(prepare.PrepareError, match="already used"):
        prepare.refuse_used_id(str(tmp_path))


def test_prepare_refuses_every_fingerprint_or_plan_command(tmp_path):
    for c in prepare.FORBIDDEN:
        with pytest.raises(prepare.PrepareError, match="refusing"):
            prepare.run([c, "-d", "718"])


def test_prepare_refuses_janus0_labels_that_are_not_the_four(tmp_path):
    (tmp_path / "dataset.json").write_text(json.dumps({"labels": {"background": 0, "LM": 1}}))
    with pytest.raises(prepare.PrepareError, match="labels"):
        prepare.check_labels_match_janus0(str(tmp_path))
    with pytest.raises(prepare.PrepareError, match="Step T"):
        prepare.check_labels_match_janus0(str(tmp_path / "none"))


def test_index_and_predict_inputs_hold_only_their_sets():
    sp = cases.load()
    assert len(cases.index718(sp)) == 720
    assert cases.refuse_predict(sp["locked100"], sp, "locked100") == 100
    assert cases.refuse_predict(sp["d60"], sp, "d60") == 60
    with pytest.raises(cases.CaseError, match="tuning"):
        cases.refuse_predict(sp["d60"][1:] + [sp["tuning60"][0]], sp, "d60")
    with pytest.raises(cases.CaseError, match="training"):
        cases.refuse_predict(
            sp["locked100"][1:] + [sorted(set(sp["train620"]) - set(sp["tuning60"]))[0]],
            sp,
            "locked100",
        )
    with pytest.raises(cases.CaseError, match="exactly"):
        cases.refuse_predict(sp["locked100"][1:], sp, "locked100")
    assert not set(sp["d60"]) & (set(sp["train620"]) | set(sp["locked100"]) | sp["sealed"])


def test_inputs_link_refuses_a_stray_file(tmp_path):
    sp = cases.load()
    d = tmp_path / "in" / "d60"
    d.mkdir(parents=True)
    (d / f"{sorted(sp['sealed'])[0]}_0000.nii.gz").touch()
    from janus1l import inputs

    with pytest.raises(cases.CaseError, match="sealed"):
        inputs.link(str(tmp_path), str(tmp_path / "cases"), sp)


def test_trainer_key_test_without_torch():
    from segtrain.nnunet_ext import janus1l_rules as R

    sp = R.load_split()
    tr, val = sp["train620"], R.val10(sp)
    R.check_keys(tr, val, sp)
    with pytest.raises(RuntimeError, match="locked"):
        R.check_keys(tr, val[:-1] + [sp["locked100"][0]], sp)
    with pytest.raises(RuntimeError, match="10 lowest"):
        R.check_keys(tr, sorted(tr)[:10], sp)
    with pytest.raises(RuntimeError, match="620"):
        R.check_keys(tr[1:], val, sp)
    assert val == sorted(R.tuning60(sp))[:10]


def test_plans1l_adds_plans_name_and_data_identifier_to_1f_check():
    j0 = selftest._toy_plans()
    b = json.dumps(j0).encode()
    t = dict(j0, dataset_name=config.DS, image_reader_writer="NibabelIOWithReorient")
    assert plans1l.check(b, json.dumps(t).encode(), pins=False) == []
    t2 = json.loads(json.dumps(t))
    t2["plans_name"] = "other"
    t2["configurations"]["3d_fullres"]["data_identifier"] = "other_3d_fullres"
    errs = plans1l.check(b, json.dumps(t2).encode(), pins=False)
    assert any("plans_name" in e for e in errs) and any("data_identifier" in e for e in errs)
    assert plans1l.check(b, json.dumps(t).encode(), pins=True)  # not Step T's bytes: refused


def test_no_change_to_the_frozen_tf1():
    from janus1f import pins

    assert pins.sha256_file(str(ROOT / "src" / "segtrain" / "tf1.py")) == pins.TF1_SHA256


# ------------------------------------------------------------------ JANUS1L_ICX (#402)
def _icx_fixture(d, ids):
    d.mkdir(parents=True, exist_ok=True)
    for c in ids:
        Path(prepare.icx_path(str(d), c)).write_bytes(b"")  # empty synthetic placeholders


def test_context_reads_janus1l_icx_and_defaults_to_janus0_icx(tmp_path):
    ctx = cli.context({"SCRATCH": str(tmp_path)})
    assert ctx["ICX"] == str(tmp_path / "janus0" / "icx")
    ctx = cli.context({"SCRATCH": str(tmp_path), "JANUS1L_ICX": "/x/icx4/icx"})
    assert ctx["ICX"] == "/x/icx4/icx" and ctx["J0"] == str(tmp_path / "janus0")


def test_prepare_script_uses_janus1l_icx_and_predict_collect_keep_janus0(tmp_path):
    ctx = _ctx(tmp_path, ICX="/x/icx4/icx")
    assert 'python -m janus1l.prepare "$W" "$M" "$CASES" /x/icx4/icx 20' in jobs.prepare(ctx)
    assert "$J0/icx" not in jobs.prepare(ctx)
    for text in (jobs.collect(ctx), jobs.s_collect(ctx)):
        assert "--icx $J0/icx" in text and "/x/icx4/icx" not in text
    assert "/x/icx4/icx" not in jobs.predict(ctx)
    default = _ctx(tmp_path)  # no ICX key: $J0/icx, as before
    assert f'"$CASES" {jobs.icx_dir(default)} 20' in jobs.prepare(default)
    assert jobs.icx_dir(default) == os.path.join(default["J0"], "icx")


def test_dry_run_prepare_prints_the_override(tmp_path):
    icx = tmp_path / "icx4" / "icx"
    r = _launch(tmp_path, "prepare", JANUS1L_ICX=str(icx))
    assert r.returncode == 0, r.stderr
    assert f'"$CASES" {icx} 20' in r.stdout
    r = _launch(tmp_path, "prepare")  # unset: Janus 0's directory, as before
    assert r.returncode == 0, r.stderr
    assert f'"$CASES" {tmp_path / "janus0" / "icx"} 20' in r.stdout
    # check's dry run (CI's janus1l job) with no label directory notes it and goes on
    lines = cli.check_lines(
        cli.context(_env(tmp_path, JANUS1L_DRYRUN="1", JANUS0_COMPILE="f", JANUS1L_ICX=str(icx)))
    )
    assert f"dry run: no {icx}; ImageCAS-X labels not checked" in lines


def test_check_refuses_a_label_directory_missing_any_of_the_720(tmp_path):
    sp = cases.load()
    ids = cases.index718(sp)
    icx = tmp_path / "icx"
    _icx_fixture(icx, ids[:160])
    ctx = _ctx(tmp_path, DRY=True, ICX=str(icx))
    with pytest.raises(cli.Refuse) as e:
        cli.check_lines(ctx)
    assert f"560 of the 720 have no ImageCAS-X label in {icx} " in str(e.value)
    assert "160 *.coronary.nii.gz" in str(e.value) and "JANUS1L_ICX" in str(e.value)
    with pytest.raises(cli.Refuse, match="no ImageCAS-X label directory"):
        cli.icx_line(_ctx(tmp_path, DRY=False, ICX=str(tmp_path / "absent")), sp)


def test_check_prints_the_label_directory_and_its_count(tmp_path):
    sp = cases.load()
    icx = tmp_path / "icx"
    _icx_fixture(icx, cases.index718(sp))
    (icx / "99999.coronary.nii.gz").write_bytes(b"")  # an extra label is counted, not refused
    lines = cli.check_lines(_ctx(tmp_path, DRY=True, ICX=str(icx)))
    want = f"(JANUS1L_ICX): {icx}, 721 *.coronary.nii.gz, all 720 present OK"
    assert f"ImageCAS-X labels for prepare {want}" in lines


def test_write_raw_names_the_directory_the_count_and_janus1l_icx(tmp_path):
    sp = cases.load()
    ids = cases.index718(sp)
    cdir = tmp_path / "cases"
    for c in ids:
        (cdir / c).mkdir(parents=True)
        (cdir / c / "ct.nii.gz").write_bytes(b"")
    icx = tmp_path / "icx"
    _icx_fixture(icx, ids[:700])
    with pytest.raises(prepare.PrepareError) as e:
        prepare.write_raw(str(tmp_path / "w"), sp, str(cdir), str(icx), 1)
    msg = str(e.value)
    assert f"0 of the 720 have no CT in {cdir}" in msg
    assert f"20 have no ImageCAS-X label in {icx}" in msg and "JANUS1L_ICX" in msg


# ------------------------------------------- #302: transfer resumes after a timeout
_STUB_TE = r'''
import json, os, sys
a = sys.argv[1:]
out, ts = a[a.index("--out") + 1], []
for x in a[a.index("--t") + 1:]:
    if x.startswith("--"):
        break
    ts.append(float(x))
ids = json.load(open(os.environ["D60"]))["drift60"]
for t in ts:
    os.makedirs(os.path.join(out, "t%.3f" % t), exist_ok=True)
    for c in ids:
        open(os.path.join(out, "t%.3f" % t, c + ".nii.gz"), "w").close()
json.dump([{"case": c} for c in ids], open(os.path.join(out, "voxels.json"), "w"))
open(os.environ["CALLS"], "a").write("TE " + out + "\n")
'''
_STUB_RT = r'''
import hashlib, json, os, sys
a = sys.argv[1:]
cand, out, sel = (a[a.index(k) + 1] for k in ("--cand", "--out", "--select"))
grid = []
for x in a[a.index("--grid") + 1:]:
    if x.startswith("--"):
        break
    grid.append(round(float(x), 3))
open(os.environ["CALLS"], "a").write("RT " + cand + "\n")
if os.environ.get("FAIL_ON") and os.environ["FAIL_ON"] in cand:
    sys.exit("killed (TIMEOUT)")
s = json.dumps({"grid": grid, "n_cases": 60, "t_C": 0.35, "cand": cand,
                "select_sha256": hashlib.sha256(open(sel, "rb").read()).hexdigest()}, indent=1)
open(out, "w").write(s)
print("sha256", hashlib.sha256(s.encode()).hexdigest())
'''


def _transfer_env(tmp_path):
    import hashlib

    repo, w, w0 = tmp_path / "repo", tmp_path / "j1l", tmp_path / "j1l_job0"
    for d in ("experiments/Crucible/j1l_r1", "experiments/Delta/j1l_r2"):
        (repo / d).mkdir(parents=True)
    (repo / "experiments/Crucible/j1l_r1/threshold_export.py").write_text(_STUB_TE)
    (repo / "experiments/Delta/j1l_r2/rule_t.py").write_text(_STUB_RT)
    w0.mkdir()
    (w0 / "select.json").write_text(json.dumps({"chosen_t": "0.35"}))
    for m in ("E", "f0", "f1", "j0"):
        (w / "p" / m / "d60").mkdir(parents=True)
        (w / "p" / m / "d60" / "x.npz").write_bytes(b"")
    (w / ".predict_done").write_text("")
    sel = hashlib.sha256((w0 / "select.json").read_bytes()).hexdigest()
    body = jobs.transfer(_ctx(tmp_path))
    body = body[body.index("# ---- transfer"):]
    pre = f'set -euo pipefail\nR="{repo}"; W="{w}"; W0="{w0}"; SEL={sel}\n'
    (tmp_path / "t.sh").write_text(pre + body)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "python").symlink_to(sys.executable)
    env = dict(
        os.environ,
        PATH=f"{bindir}{os.pathsep}{os.environ['PATH']}",
        PYTHONPATH=os.pathsep.join([str(HERE / "lib"), str(ROOT / "trillium" / "janus1f" / "lib")]),
        D60=config.D60_PATH,
        CALLS=str(tmp_path / "calls.txt"),
    )
    return w, env


def _calls(tmp_path):
    f = tmp_path / "calls.txt"
    out = f.read_text().splitlines() if f.exists() else []
    f.write_text("")
    return [line.replace(str(tmp_path), "") for line in out]


def test_transfer_resumes_after_a_timeout_in_the_reports(tmp_path):
    w, env = _transfer_env(tmp_path)
    r = subprocess.run(["bash", str(tmp_path / "t.sh")], env=dict(env, FAIL_ON="/thr/f1/"),
                       capture_output=True, text=True)
    assert r.returncode != 0, r.stdout + r.stderr
    first = _calls(tmp_path)
    assert first == [
        "TE /j1l/thr/E/d60", "TE /j1l/thr/f0/d60", "TE /j1l/thr/f1/d60", "TE /j1l/thr/j0/d60",
        "RT /j1l/thr/E/d60", "RT /j1l/thr/f0/d60", "RT /j1l/thr/f1/d60",
    ]
    sha = (w / "rule_t.sha256").read_text()  # written before the reports
    assert not (w / ".transfer_done").exists()
    r = subprocess.run(["bash", str(tmp_path / "t.sh")], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert _calls(tmp_path) == ["RT /j1l/thr/f1/d60"]  # only the unfinished report
    assert (w / "rule_t.sha256").read_text() == sha and (w / ".transfer_done").exists()
    assert not list((w / "p").rglob("*.npz"))
    assert r.stdout.count("SKIP") == 4 + 2


def test_transfer_recomputes_a_rule_t_json_without_its_marker(tmp_path):
    w, env = _transfer_env(tmp_path)
    assert subprocess.run(["bash", str(tmp_path / "t.sh")], env=env).returncode == 0
    _calls(tmp_path)
    sha = (w / "rule_t.sha256").read_text()
    (w / "rule_t.json.done").unlink()  # as jobs 1634897 and 1642012 left it
    (w / ".transfer_done").unlink()
    assert subprocess.run(["bash", str(tmp_path / "t.sh")], env=env).returncode == 0
    assert _calls(tmp_path) == ["RT /j1l/thr/E/d60"]
    assert (w / "rule_t.sha256").read_text() == sha  # deterministic: the same bytes


def test_resume_refuses_partial_exports_and_changed_rule_t(tmp_path):
    from janus1l import resume

    ids = resume.d60_ids()
    d = tmp_path / "thr"
    assert not resume.exported(str(d), ["0.5"])[0]
    (d / "t0.500").mkdir(parents=True)
    for c in ids:
        (d / "t0.500" / (c + ".nii.gz")).write_bytes(b"")
    (d / "voxels.json").write_text(json.dumps([{"case": c} for c in ids[:59]]))
    assert not resume.exported(str(d), ["0.5"])[0]  # a case short
    (d / "voxels.json").write_text(json.dumps([{"case": c} for c in ids]))
    assert resume.exported(str(d), ["0.5"])[0]
    assert not resume.exported(str(d), ["0.5", "0.475"])[0]  # a threshold folder missing
    (d / "voxels.json").write_text('[{"case": ')  # cut off
    assert not resume.exported(str(d), ["0.5"])[0]

    out = tmp_path / "rule_t.json"
    out.write_text(json.dumps({"grid": [0.5], "n_cases": 60, "select_sha256": "s", "t_C": 0.5}))
    assert not resume.rule_t_done(str(out), "E", "s", ["0.5"])[0]  # no marker
    resume.mark(str(out), "E", "s", ["0.5"])
    assert resume.rule_t_done(str(out), "E", "s", ["0.5"])[0]
    assert not resume.rule_t_done(str(out), "f0", "s", ["0.5"])[0]  # another candidate
    assert not resume.rule_t_done(str(out), "E", "t", ["0.5"])[0]  # another select.json
    assert not resume.rule_t_done(str(out), "E", "s", ["0.5", "0.475"])[0]  # another grid
    out.write_text(out.read_text() + " ")
    assert not resume.rule_t_done(str(out), "E", "s", ["0.5"])[0]  # the file changed
