"""tools/trillium-run (D65, #439): the allowlist, path containment, refusals, the no-connection exit
and the log. A fake ``ssh`` on PATH answers ``-O check`` from $FAKE_SSH_CHECK and otherwise runs the
remote command with the local bash, against a temporary scratch folder. No network.
"""

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/trillium-run/trillium-run"

pytestmark = pytest.mark.skipif(not (shutil.which("bash") and shutil.which("realpath")),
                                reason="needs bash and realpath")

FAKE_SSH = r"""#!/bin/bash
printf '%s\n' "$*" >> "$FAKE_SSH_LOG"
for a in "$@"; do [ "$a" = "-O" ] && exit "${FAKE_SSH_CHECK:-0}"; done
while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do shift; done
shift
exec bash -c "$*"
"""


def _load():
    loader = importlib.machinery.SourceFileLoader("trillium_run", str(TOOL))
    spec = importlib.util.spec_from_loader("trillium_run", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


tr = _load()


@pytest.fixture
def env(tmp_path):
    home, scratch, fake = tmp_path / "home", tmp_path / "scratch", tmp_path / "bin"
    for d in (home, scratch / "j1l/logs", scratch / "janus1f/logs", fake):
        d.mkdir(parents=True)
    (fake / "ssh").write_text(FAKE_SSH)
    (fake / "ssh").chmod(0o755)
    conf = home / ".config/trillium-run/config.toml"
    conf.parent.mkdir(parents=True)
    conf.write_text('host = "trillium"\ncontrol_path = "~/.ssh/cm-%C"\nscratch = "{}"\n\n'
                    '[janus1l]\nJANUS0_COMPILE = "f"\nJANUS1L_ICX = "{}/icx4/icx"\n\n'
                    '[janus1f]\nJ1F_CLUSTER = "trillium"\n'.format(scratch, scratch))
    e = dict(os.environ, HOME=str(home), PATH="{}:{}".format(fake, os.environ["PATH"]),
             FAKE_SSH_LOG=str(tmp_path / "ssh.log"), FAKE_SSH_CHECK="0",
             TRILLIUM_RUN_CALLER="pytest")
    return {"env": e, "home": home, "scratch": scratch, "ssh_log": tmp_path / "ssh.log",
            "conf": tr.load_config(conf)}


def run(env, *argv, **extra):
    e = dict(env["env"], **extra)
    return subprocess.run([sys.executable, str(TOOL), *argv], env=e, capture_output=True, text=True)


def log_lines(env):
    path = env["home"] / ".local/state/trillium-run/log.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines()]


# ---- the allowlist and argument validation (no ssh involved) ----

@pytest.mark.parametrize("argv", [
    ["squeue"], ["sacct"], ["sacct", "--since", "2026-12-01"], ["sacct", "--job", "12345"],
    ["janus1l", "status"], ["janus1l", "train", "a1"], ["janus1l", "prepare"],
    ["janus1f", "prep"], ["janus1f", "train", "a2"], ["janus1f", "predict", "a1"],
    ["log", "j1l/janus1l-train-1234.out"], ["result", "j1l/rule_t.sha256"], ["git-pull"],
])
def test_allowed(env, argv):
    assert tr.build(argv, env["conf"])


@pytest.mark.parametrize("argv", [
    [], ["ls"], ["ssh"], ["squeue", "-u", "root"], ["squeue; rm -rf ~"],
    ["sacct", "--since", "yesterday"],
    ["sacct", "--since", "2026-13-40"], ["sacct", "--job", "1;id"], ["sacct", "--job"],
    ["sacct", "-o", "ALL"], ["janus1l"], ["janus1l", "train"], ["janus1l", "train", "a3"],
    ["janus1l", "status", "&&", "id"], ["janus1l", "check|tee"], ["janus1f", "predict"],
    ["janus1f", "prepare"], ["janus1l", "prep"], ["git-pull", "origin", "main"],
    ["log", "../etc/passwd"], ["log", "j1l/../../x"], ["log", "j1l/.."], ["log", "/etc/passwd"],
    ["log", "j1l/a/b"], ["log", "j1l/*.out"], ["log", "other/x.out"], ["log", "j1l/x>y"],
    ["result", "j1l/select.json"], ["result", "/etc/passwd"], ["result", "j1l/check.txt", "x"],
])
def test_refused(env, argv):
    with pytest.raises(tr.Refused):
        tr.build(argv, env["conf"])


@pytest.mark.parametrize("argv", [
    ["janus1l", "collect"], ["janus1l", "s-train"], ["janus1l", "s-look"], ["janus1f", "collect"],
    ["janus1f", "identity"], ["janus1l", "collect", "--a1-only"],
])
def test_looks_refused(env, argv):
    with pytest.raises(tr.Refused, match="one-time look"):
        tr.build(argv, env["conf"])


@pytest.mark.parametrize("word", ["icx4", "janus0", "sealed_test.json", "labelsTr", "imagesTr",
                                  "nnUNet_raw", "nnUNet_preprocessed", "pred_fir"])
def test_data_folders_refused(env, word):
    with pytest.raises(tr.Refused, match="data folder"):
        tr.build(["log", "j1l/" + word], env["conf"])


def test_launcher_command_is_quoted_and_fixed(env):
    remote = tr.build(["janus1l", "train", "a1"], env["conf"])
    assert remote.endswith("JANUS0_COMPILE=f JANUS1L_ICX={}/icx4/icx ./janus1l train a1".format(
        env["scratch"]))
    assert "asclepius/repo/trillium/janus1l" in remote
    assert tr.build(["janus1f", "train", "a2"], env["conf"]).endswith(
        "J1F_CLUSTER=trillium J1F_RUN=a2 ./janus1f train")


def test_config_rejects_unknown_env_and_bad_values(env, tmp_path):
    conf = dict(env["conf"], janus1l={"LD_PRELOAD": "/x.so"})
    with pytest.raises(SystemExit):
        tr.build(["janus1l", "status"], conf)
    bad = tmp_path / "bad.toml"
    bad.write_text('host = "t"\ncontrol_path = "c"\nscratch = "/s; id"\n')
    with pytest.raises(SystemExit):
        tr.load_config(bad)


# ---- end to end through the fake ssh ----

def test_no_connection_exits_3_and_never_runs(env):
    r = run(env, "squeue", FAKE_SSH_CHECK="255")
    assert r.returncode == 3
    assert "No open Trillium connection: run `trillium-login` and approve Duo" in r.stderr
    calls = env["ssh_log"].read_text().splitlines()
    assert len(calls) == 1 and "-O check" in calls[0] and "BatchMode=yes" in calls[0]
    assert log_lines(env)[-1]["exit"] == 3


def test_refusal_exits_2_without_ssh_and_is_logged(env):
    r = run(env, "janus1l", "collect")
    assert r.returncode == 2 and "REFUSE" in r.stderr
    assert not env["ssh_log"].exists()
    rec = log_lines(env)[-1]
    assert rec["argv"] == ["janus1l", "collect"] and rec["exit"] == 2 and rec["caller"] == "pytest"


def test_log_tails_200_lines_and_records_output(env):
    f = env["scratch"] / "j1l/logs/train.out"
    f.write_text("".join("line {}\n".format(i) for i in range(500)))
    r = run(env, "log", "j1l/train.out")
    assert r.returncode == 0
    lines = r.stdout.splitlines()
    assert len(lines) == 200 and lines[0] == "line 300" and lines[-1] == "line 499"
    rec = log_lines(env)[-1]
    assert rec["exit"] == 0 and rec["output"].startswith("line 300")
    assert len(rec["output"].encode()) <= tr.LOG_BYTES
    ssh_call = env["ssh_log"].read_text().splitlines()[-1]
    assert "ControlMaster=no" in ssh_call and "BatchMode=yes" in ssh_call


def test_log_symlink_out_is_refused(env, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("SECRET\n")
    (env["scratch"] / "j1l/logs/link.out").symlink_to(secret)
    r = run(env, "log", "j1l/link.out")
    assert r.returncode == 2 and "SECRET" not in r.stdout


def test_log_dir_symlinked_out_is_refused(env, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    (other / "x.out").write_text("SECRET\n")
    logs = env["scratch"] / "janus1f/logs"
    logs.rmdir()
    (env["scratch"] / "janus1f/sub").mkdir()
    (env["scratch"] / "janus1f/sub/x.out").symlink_to(other / "x.out")
    logs.symlink_to(env["scratch"] / "janus1f/sub")
    r = run(env, "log", "janus1f/x.out")
    assert r.returncode == 2 and "SECRET" not in r.stdout


def test_missing_log_is_refused(env):
    assert run(env, "log", "j1l/nope.out").returncode == 2


def test_result_reads_listed_file(env):
    (env["scratch"] / "j1l/rule_t.sha256").write_text("abc  rule_t.json\n")
    r = run(env, "result", "j1l/rule_t.sha256")
    assert r.returncode == 0 and r.stdout == "abc  rule_t.json\n"


def test_remote_exit_code_passes_through(env):
    (env["scratch"] / "asclepius/repo/trillium/janus1l").mkdir(parents=True)
    launcher = env["scratch"] / "asclepius/repo/trillium/janus1l/janus1l"
    launcher.write_text('#!/bin/bash\necho "mode=$* compile=$JANUS0_COMPILE"\nexit 7\n')
    launcher.chmod(0o755)
    r = run(env, "janus1l", "status")
    assert r.returncode == 7 and "mode=status compile=f" in r.stdout
    assert log_lines(env)[-1]["exit"] == 7


def test_git_pull_refuses_other_branch(env):
    repo = env["scratch"] / "asclepius/repo"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    r = run(env, "git-pull")
    assert r.returncode == 2 and "on main, not dev" in r.stdout


def test_git_pull_on_dev_fast_forwards_and_reports_head(env, tmp_path):
    upstream, repo = tmp_path / "up", env["scratch"] / "asclepius/repo"
    g = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q", "-b", "dev", str(upstream)], check=True)
    commit = g + ["-C", str(upstream), "commit", "-q", "--allow-empty", "-m"]
    subprocess.run(commit + ["one"], check=True)
    subprocess.run(["git", "clone", "-q", str(upstream), str(repo)], check=True)
    subprocess.run(commit + ["two"], check=True)
    r = run(env, "git-pull")
    assert r.returncode == 0 and r.stdout.strip().splitlines()[-1].endswith(" two")


def test_check_is_saved_for_result(env):
    d = env["scratch"] / "asclepius/repo/trillium/janus1f"
    d.mkdir(parents=True)
    (d / "janus1f").write_text('#!/bin/bash\necho "check on $J1F_CLUSTER"\nexit 1\n')
    (d / "janus1f").chmod(0o755)
    r = run(env, "janus1f", "check")
    assert r.returncode == 1 and "check on trillium" in r.stdout
    assert run(env, "result", "janus1f/check.txt").stdout == "check on trillium\n"


LOGIN = ROOT / "tools/trillium-run/trillium-login"


def test_login_status_and_stop(env):
    e = env["env"]
    r = subprocess.run([sys.executable, str(LOGIN), "--status"], env=dict(e, FAKE_SSH_CHECK="255"),
                       capture_output=True, text=True)
    assert r.returncode == 3 and "No open connection" in r.stdout
    r = subprocess.run([sys.executable, str(LOGIN), "--stop"], env=e,
                       capture_output=True, text=True)
    assert r.returncode == 0
    assert "-O exit trillium" in env["ssh_log"].read_text()
