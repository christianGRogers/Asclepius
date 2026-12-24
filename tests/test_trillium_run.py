"""tools/trillium-run (D65, #439): the allowlist, path containment, refusals, the no-connection exit
and the log. A fake ``ssh`` on PATH answers ``-O check`` from $FAKE_SSH_CHECK and otherwise runs the
remote command with the local bash, against a temporary scratch folder. No network.
"""

import importlib.machinery
import importlib.util
import json
import os
import re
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


# ---- install.sh: the WSL key copy and the Host block when there is none (#440 review) ----

INSTALL = ROOT / "tools/trillium-run/install.sh"
FAKE_SSH_G = r"""#!/bin/bash
# ssh -G <alias> with no config: resolves the alias to itself, as real ssh does.
[ "$1" = "-G" ] && { echo "hostname $2"; echo "user nobody"; exit 0; }
exit 255
"""


def _install(tmp_path, answers, **extra):
    home, fake = tmp_path / "ihome", tmp_path / "ibin"
    home.mkdir(exist_ok=True)
    fake.mkdir(exist_ok=True)
    (fake / "ssh").write_text(FAKE_SSH_G)
    (fake / "ssh").chmod(0o755)
    e = dict(os.environ, HOME=str(home), PATH="{}:{}".format(fake, os.environ["PATH"]))
    e.pop("WSL_DISTRO_NAME", None)
    e.update(extra)
    r = subprocess.run(["bash", str(INSTALL)], input="\n".join(answers) + "\n", env=e,
                       capture_output=True, text=True)
    return r, home


def test_install_without_host_block_asks_hostname_user_key(tmp_path):
    key = tmp_path / "ihome/.ssh/id_ed25519"
    key.parent.mkdir(parents=True)
    key.write_text("KEY\n")
    r, home = _install(tmp_path, [
        "trillium", "/scratch/u/someone", "",        # alias, $SCRATCH, JANUS0_COMPILE
        "", "someone", "",                   # HostName (default), User, IdentityFile (found)
        "y", "n"])                                   # append the block; no PATH links
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Is that Trillium" not in r.stdout       # no ssh -G check against an alias with no block
    block = (home / ".ssh/config").read_text()
    assert block.split() == [
        "Host", "trillium", "HostName", "trillium-gpu.scinet.utoronto.ca", "User", "someone",
        "IdentityFile", str(key), "ControlMaster", "auto", "ControlPath", "~/.ssh/cm-%C",
        "ControlPersist", "8h"]
    assert oct((home / ".ssh/config").stat().st_mode & 0o777) == "0o600"
    assert 'host = "trillium"' in (home / ".config/trillium-run/config.toml").read_text()


@pytest.mark.parametrize("bad", [["evil;id", "u", ""], ["", "u;id", ""], ["", "u", "/no/such/key"],
                                 ["", "u", "/tmp/a key"]])
def test_install_host_block_answers_are_checked(tmp_path, bad):
    r, home = _install(tmp_path, ["trillium", "/scratch/u/x", ""] + bad + ["y", "n"])
    assert r.returncode != 0 and not (home / ".ssh/config").exists()


def test_install_existing_block_is_left_alone(tmp_path):
    ssh_conf = tmp_path / "ihome/.ssh/config"
    ssh_conf.parent.mkdir(parents=True)
    ssh_conf.write_text("Host trillium\n    HostName trillium-gpu.scinet.utoronto.ca\n")
    r, home = _install(tmp_path, ["trillium", "y", "/scratch/u/x", "", "n"])
    assert r.returncode == 0, r.stdout + r.stderr
    assert "already has a Host trillium block" in r.stdout
    assert ssh_conf.read_text() == "Host trillium\n    HostName trillium-gpu.scinet.utoronto.ca\n"


def test_install_wsl_copies_key_mode_600_only_when_asked(tmp_path):
    winkey = tmp_path / "mnt/c/Users/Some One/.ssh/id_ed25519"
    winkey.parent.mkdir(parents=True)
    winkey.write_text("WINKEY\n")
    winkey.chmod(0o777)
    # Declined: nothing copied.
    r, home = _install(tmp_path, [str(winkey), "n", "trillium", "/scratch/u/x", "", "", "u", "",
                                  "n", "n", "n"], WSL_DISTRO_NAME="Ubuntu")
    assert not (home / ".ssh/id_ed25519").exists()
    # Accepted: copied with mode 600 and used as the block's IdentityFile.
    r, home = _install(tmp_path, [str(winkey), "y", "y", "trillium", "/scratch/u/x", "", "", "u",
                                  "", "y", "n", "n"], WSL_DISTRO_NAME="Ubuntu")
    assert r.returncode == 0, r.stdout + r.stderr
    copied = home / ".ssh/id_ed25519"
    assert copied.read_text() == "WINKEY\n" and oct(copied.stat().st_mode & 0o777) == "0o600"
    assert "IdentityFile {}".format(copied) in (home / ".ssh/config").read_text()


def test_install_wsl_refuses_public_key(tmp_path):
    pub = tmp_path / "id_ed25519.pub"
    pub.write_text("ssh-ed25519 AAAA\n")
    r, home = _install(tmp_path, [str(pub)], WSL_DISTRO_NAME="Ubuntu")
    assert r.returncode != 0 and "public key" in r.stdout


# ---- the Windows shims (tools/trillium-run/windows): arguments can never become commands ----

SHIM_DIR = ROOT / "tools/trillium-run/windows"
NASTY = ["a&echo PWNED>pwned", "a|touch pwned", "x && touch pwned", "100%", "%OS%", "!OS!", "a^b",
         "^&touch pwned", '"quoted"', "it's", "two words", "$(touch pwned)", "`touch pwned`",
         "; touch pwned", "> pwned", ""]
FAKE_WSL = r"""#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_WSL_LOG"], "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "WSLENV": os.environ.get("WSLENV"),
                        "caller": os.environ.get("TRILLIUM_RUN_CALLER")}) + "\n")
if os.environ.get("FAKE_WSL_EXEC"):
    # Stand in for WSL: run the real trillium-run with what followed `-e trillium-run`.
    assert sys.argv[1:3] == ["-e", "trillium-run"]
    os.execv(sys.executable, [sys.executable, os.environ["FAKE_WSL_EXEC"]] + sys.argv[3:])
sys.exit(int(os.environ.get("FAKE_WSL_EXIT", "0")))
"""


@pytest.fixture
def wsl(env, tmp_path):
    fake = tmp_path / "wslbin"
    fake.mkdir()
    (fake / "wsl.exe").write_text(FAKE_WSL)
    (fake / "wsl.exe").chmod(0o755)
    e = dict(env["env"], PATH="{}:{}".format(fake, env["env"]["PATH"]),
             FAKE_WSL_LOG=str(tmp_path / "wsl.log"))
    e.pop("WSL_DISTRO_NAME", None)
    e.pop("WSLENV", None)
    work = tmp_path / "work"
    work.mkdir()
    return dict(env, env=e, wsl_log=tmp_path / "wsl.log", work=work)


def shim(wsl, *argv, **extra):
    return subprocess.run([str(SHIM_DIR / "trillium-run"), *argv], env=dict(wsl["env"], **extra),
                          cwd=wsl["work"], capture_output=True, text=True)


def test_bash_shim_passes_each_argument_through_literally(wsl):
    r = shim(wsl, *NASTY, FAKE_WSL_EXIT="7")
    assert r.returncode == 7
    calls = [json.loads(x) for x in wsl["wsl_log"].read_text().splitlines()]
    assert calls == [{"argv": ["-e", "trillium-run", *NASTY], "WSLENV": "TRILLIUM_RUN_CALLER/u",
                      "caller": "pytest"}]
    assert not list(wsl["work"].iterdir()) and "PWNED" not in r.stdout + r.stderr


def test_bash_shim_keeps_existing_wslenv(wsl):
    shim(wsl, "squeue", WSLENV="FOO/p")
    assert json.loads(wsl["wsl_log"].read_text())["WSLENV"] == "FOO/p:TRILLIUM_RUN_CALLER/u"


@pytest.mark.parametrize("arg", [a for a in NASTY if a])
def test_bash_shim_nasty_argument_is_refused_by_trillium_run(wsl, arg):
    r = shim(wsl, "log", arg, FAKE_WSL_EXEC=str(TOOL))
    assert r.returncode == 2 and "REFUSE" in r.stderr
    assert not wsl["ssh_log"].exists() and not list(wsl["work"].iterdir())
    assert log_lines(wsl)[-1]["argv"] == ["log", arg]


def test_bash_shim_refuses_to_run_inside_wsl(wsl):
    r = shim(wsl, "squeue", WSL_DISTRO_NAME="Ubuntu")
    assert r.returncode == 2 and "inside WSL" in r.stderr and not wsl["wsl_log"].exists()


def test_cmd_shim_expands_arguments_only_inside_rem():
    """Its shape. What it does runs on a Windows runner (test_trillium_run_windows.py)."""
    raw = (SHIM_DIR / "trillium-run.cmd").read_bytes()
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")    # CRLF (.gitattributes)
    lines = raw.decode().splitlines()
    uses = [x for x in lines if "%*" in x or re.search(r"%~?[0-9]", x)]
    assert uses == ["    for %%b in (1) do rem * #%*#"]
    assert lines.index("setlocal EnableExtensions DisableDelayedExpansion") < lines.index(uses[0])
    assert "wsl.exe -e trillium-run !TR_ARGS!" in lines
    assert not any("%TR_ARGS" in x for x in lines)
