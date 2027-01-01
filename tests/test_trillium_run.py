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
if [ -n "${FAKE_SSH_CHECK_FILE:-}" ]; then      # -O check answers while this file exists
  for a in "$@"; do
    [ "$a" = "-O" ] && { [ -f "$FAKE_SSH_CHECK_FILE" ]; exit $(( $? ? 255 : 0 )); }
  done
fi
for a in "$@"; do [ "$a" = "-O" ] && exit "${FAKE_SSH_CHECK:-0}"; done
if [ -n "${FAKE_SSH_DIE+x}" ]; then             # the master dies under the call
  [ -n "${FAKE_SSH_DIE_GONE:-}" ] && rm -f "$FAKE_SSH_CHECK_FILE"
  [ -n "$FAKE_SSH_DIE" ] && echo "$FAKE_SSH_DIE" >&2
  exit 255
fi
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
    ["squeue"], ["queue-info"], ["sacct"], ["sacct", "--since", "2026-12-01"],
    ["sacct", "--job", "12345"],
    ["janus1l", "status"], ["janus1l", "train", "a1"], ["janus1l", "prepare"],
    ["janus1f", "prep"], ["janus1f", "train", "a2"], ["janus1f", "predict", "a1"],
    ["janus1f", "layout"],
    ["log", "j1l/janus1l-train-1234.out"], ["result", "j1l/rule_t.sha256"], ["git-pull"],
])
def test_allowed(env, argv):
    assert tr.build(argv, env["conf"])


@pytest.mark.parametrize("argv", [
    [], ["ls"], ["ssh"], ["squeue", "-u", "root"], ["squeue; rm -rf ~"],
    ["queue-info", "-u", "root"], ["queue-info", "x"], ["queue-info", ""], ["queue-info;id"],
    ["sacct", "--since", "yesterday"],
    ["sacct", "--since", "2026-13-40"], ["sacct", "--job", "1;id"], ["sacct", "--job"],
    ["sacct", "-o", "ALL"], ["janus1l"], ["janus1l", "train"], ["janus1l", "train", "a3"],
    ["janus1l", "status", "&&", "id"], ["janus1l", "check|tee"], ["janus1f", "predict"],
    ["janus1f", "prepare"], ["janus1l", "prep"],
    ["janus1l", "layout"], ["janus1f", "layout", "x"], ["git-pull", "origin", "main"],
    ["log", "../etc/passwd"], ["log", "j1l/../../x"], ["log", "j1l/.."], ["log", "/etc/passwd"],
    ["log", "j1l/a/b"], ["log", "j1l/*.out"], ["log", "other/x.out"], ["log", "j1l/x>y"],
    ["result", "j1l/select.json"], ["result", "/etc/passwd"], ["result", "j1l/check.txt", "x"],
])
def test_refused(env, argv):
    with pytest.raises(tr.Refused):
        tr.build(argv, env["conf"])


@pytest.mark.parametrize("caller", ["pytest", "pm #502", "swe #502", "research #502"])
def test_queue_info_command_line(env, caller, monkeypatch):
    """#502: the four read-only queries, for $USER only, with fixed formats; any caller."""
    monkeypatch.setenv("TRILLIUM_RUN_CALLER", caller)
    remote = tr.build(["queue-info"], env["conf"])
    for query in ('squeue -u "$USER" --start', 'sprio -u "$USER"', 'sshare -U -u "$USER"',
                  "sinfo -p compute -o '%P %a %D %T'"):
        assert query in remote
    assert remote.index("squeue") < remote.index("sprio") < remote.index("sshare") \
        < remote.index("sinfo")
    assert "scancel" not in remote and "scontrol" not in remote and "SCRATCH" not in remote


def _fake_slurm(env, fail=None):
    """squeue/sprio/sshare/sinfo stand-ins in the fake bin that echo their argv. fail maps a name
    to its exit code, or to "missing" to leave it out (bash then exits 127)."""
    fail = fail or {}
    fake = Path(env["env"]["PATH"].split(":")[0])
    for name in ("squeue", "sprio", "sshare", "sinfo"):
        if fail.get(name) == "missing":
            continue
        (fake / name).write_text(f'#!/bin/bash\necho "{name} $*"\nexit {fail.get(name, 0)}\n')
        (fake / name).chmod(0o755)


def test_queue_info_runs_all_four(env):
    _fake_slurm(env)
    r = run(env, "queue-info", USER="lead")
    assert r.returncode == 0, r.stderr
    out = r.stdout
    assert re.search(r"^squeue -u lead --start$", out, re.M)
    assert re.search(r"^sprio -u lead$", out, re.M)
    assert re.search(r"^sshare -U -u lead$", out, re.M)
    assert "sinfo -p compute -o %P %a %D %T" in out
    assert out.count("== ") == 4
    assert log_lines(env)[-1]["argv"] == ["queue-info"]


def test_queue_info_carries_on_after_failures(env):
    """A failing sprio and a missing sshare: their errors print, sinfo still runs, and the exit
    status is the first failure's."""
    _fake_slurm(env, {"sprio": 3, "sshare": "missing"})
    r = run(env, "queue-info", USER="lead")
    out = r.stdout + r.stderr
    assert r.returncode == 3, out
    assert "queue-info: sprio exited 3" in out
    assert "queue-info: sshare exited 127" in out
    assert "sinfo -p compute" in out and re.search(r"^squeue -u lead --start$", out, re.M)


def test_queue_info_extra_arguments_refused(env):
    _fake_slurm(env)
    r = run(env, "queue-info", "-u", "root")
    assert r.returncode == 2
    assert "queue-info takes no arguments" in r.stderr
    assert log_lines(env)[-1]["exit"] == 2


@pytest.mark.parametrize("caller", ["pytest", "pm #455"])
@pytest.mark.parametrize("argv", [
    ["janus1l", "s-train"], ["janus1l", "s-look"], ["janus1f", "identity"],
])
def test_looks_refused(env, argv, caller, monkeypatch):
    monkeypatch.setenv("TRILLIUM_RUN_CALLER", caller)
    with pytest.raises(tr.Refused, match="one-time look"):
        tr.build(argv, env["conf"])


# ---- collect, the PM only (D65 amended, #455) ----

SHA = "0123456789abcdef" * 4


def test_janus1l_collect_allowed_for_pm_with_sha(env, monkeypatch):
    monkeypatch.setenv("TRILLIUM_RUN_CALLER", "pm #455")
    remote = tr.build(["janus1l", "collect", SHA], env["conf"])
    assert remote.endswith("JANUS0_COMPILE=f JANUS1L_ICX={}/icx4/icx JANUS1L_RULE_T_SHA256={} "
                           "./janus1l collect".format(env["scratch"], SHA))
    assert "setsid" not in remote                           # a Slurm submit: foreground


def test_janus1f_collect_allowed_for_pm_and_detached(env, monkeypatch):
    monkeypatch.setenv("TRILLIUM_RUN_CALLER", "pm #455")
    remote = tr.build(["janus1f", "collect"], env["conf"])
    assert "J1F_CLUSTER=trillium ./janus1f collect" in remote
    assert "setsid nohup" in remote and "collect.exit" in remote and "check.exit" not in remote


@pytest.mark.parametrize("argv", [
    ["janus1l", "collect"], ["janus1l", "collect", SHA[:-1]], ["janus1l", "collect", SHA + "0"],
    ["janus1l", "collect", SHA.upper()], ["janus1l", "collect", "g" * 64],
    ["janus1l", "collect", SHA, "x"], ["janus1l", "collect", "--a1-only"],
    ["janus1l", "collect", SHA + ";id"], ["janus1f", "collect", "a1"], ["janus1f", "collect", SHA],
])
def test_collect_bad_arguments_refused(env, argv, monkeypatch):
    monkeypatch.setenv("TRILLIUM_RUN_CALLER", "pm #455")
    with pytest.raises(tr.Refused):
        tr.build(argv, env["conf"])


@pytest.mark.parametrize("caller", [None, "", "pytest", "swe #455", "researcher #1", "pm",
                                    "PM #455", " pm #455", "lead"])
@pytest.mark.parametrize("argv", [["janus1l", "collect", SHA], ["janus1f", "collect"]])
def test_collect_refused_for_non_pm(env, argv, caller, monkeypatch):
    if caller is None:
        monkeypatch.delenv("TRILLIUM_RUN_CALLER", raising=False)
    else:
        monkeypatch.setenv("TRILLIUM_RUN_CALLER", caller)
    with pytest.raises(tr.Refused, match="only for the PM"):
        tr.build(argv, env["conf"])


def test_janus1l_collect_end_to_end_for_pm(env):
    _launcher_script(env, "janus1l", 'echo "collect rts=$JANUS1L_RULE_T_SHA256 args=$*"\n')
    r = run(env, "janus1l", "collect", SHA, TRILLIUM_RUN_CALLER="pm #455")
    assert r.returncode == 0 and r.stdout == "collect rts={} args=collect\n".format(SHA), r.stderr
    assert log_lines(env)[-1]["caller"] == "pm #455"


def test_janus1f_collect_detached_and_followed_with_collect_status(env):
    _launcher_script(env, "janus1f", 'echo "collect on $J1F_CLUSTER: $*"; sleep 0.5; exit 4\n')
    r = run(env, "janus1f", "collect", TRILLIUM_RUN_CALLER="pm #455")
    assert r.returncode == 0 and "collect started detached" in r.stdout, r.stdout + r.stderr
    assert "collect-status janus1f" in r.stdout
    again = run(env, "janus1f", "collect", TRILLIUM_RUN_CALLER="pm #455")
    assert again.returncode == 2 and "a collect is already running" in again.stdout
    import time
    end = time.monotonic() + 20
    while True:
        s = run(env, "collect-status", "janus1f")
        if s.returncode != tr.STILL_RUNNING or time.monotonic() > end:
            break
        time.sleep(0.2)
    assert s.returncode == 4 and "finished, exit 4" in s.stdout
    assert "collect on trillium: collect" in s.stdout
    assert run(env, "result", "janus1f/collect.txt").stdout == "collect on trillium: collect\n"
    assert run(env, "result", "janus1f/collect.exit").stdout == "4\n"
    assert run(env, "check-status", "janus1f").returncode == 1   # the check is separate


@pytest.mark.parametrize("argv", [["collect-status"], ["collect-status", "janus1l"],
                                  ["collect-status", "janus1f", "x"],
                                  ["result", "janus1f/collect.pid"]])
def test_collect_status_refusals(env, argv):
    with pytest.raises(tr.Refused):
        tr.build(argv, env["conf"])


def test_collect_refusal_for_non_pm_never_calls_ssh(env):
    r = run(env, "janus1f", "collect", TRILLIUM_RUN_CALLER="swe #455")
    assert r.returncode == 2 and "only for the PM" in r.stderr
    assert not env["ssh_log"].exists()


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


# ---- model-release package (#447) ----

def test_model_release_package_builds_the_remote_command(env):
    remote = tr.build(["model-release", "package", "mymodel"], env["conf"])
    assert remote == ("cd {}/asclepius/repo && python3 tools/model-release/model-release "
                      "package mymodel".format(env["scratch"]))


def test_model_release_package_accepts_janus0_for_this_mode_only(env):
    assert tr.build(["model-release", "package", "janus0"], env["conf"]).endswith(
        "tools/model-release/model-release package janus0")
    with pytest.raises(tr.Refused, match="data folder"):
        tr.build(["log", "j1l/janus0"], env["conf"])
    with pytest.raises(tr.Refused, match="data folder"):
        tr.build(["janus1l", "janus0"], env["conf"])


@pytest.mark.parametrize("argv", [
    ["model-release"], ["model-release", "package"], ["model-release", "package", "Janus0"],
    ["model-release", "package", "0janus"], ["model-release", "package", "a" * 65],
    ["model-release", "package", "janus0;id"], ["model-release", "package", "../x"],
    ["model-release", "package", "janus0", "--out", "/tmp"],
    ["model-release", "package", "janus0", "x"], ["model-release", "check", "janus0"],
    ["model-release", "package", "janus0", "sealed"], ["model-release", "sealed", "janus0"],
])
def test_model_release_refused(env, argv):
    with pytest.raises(tr.Refused):
        tr.build(argv, env["conf"])


def test_model_release_other_data_words_still_refused(env):
    with pytest.raises(tr.Refused, match="data folder"):
        tr.build(["model-release", "package", "janus0", "icx4"], env["conf"])


@pytest.mark.parametrize("argv", [["model-release", "tag", "janus0", "0.1.0"],
                                  ["model-release", "tag"]])
@pytest.mark.parametrize("caller", ["pytest", "pm #472"])
def test_model_release_tag_is_always_refused(env, argv, caller, monkeypatch):
    monkeypatch.setenv("TRILLIUM_RUN_CALLER", caller)
    with pytest.raises(tr.Refused, match="workflow tags"):
        tr.build(argv, env["conf"])


def test_model_release_env_table_is_filtered(env):
    conf = dict(env["conf"], model_release={
        "MODEL_RELEASE_PYTHON": "/opt/venv/bin/python", "MODEL_RELEASE_OUT": "/s/out dir",
        "nnUNet_results": "/s/res", "nnUNet_preprocessed": "/s/pre"})
    remote = tr.build(["model-release", "package", "janus0"], conf)
    assert remote.endswith("&& nnUNet_results=/s/res nnUNet_preprocessed=/s/pre "
                           "MODEL_RELEASE_OUT='/s/out dir' /opt/venv/bin/python "
                           "tools/model-release/model-release package janus0")
    bad = dict(env["conf"], model_release={"LD_PRELOAD": "/x.so"})
    with pytest.raises(SystemExit, match="unknown names"):
        tr.build(["model-release", "package", "janus0"], bad)


@pytest.mark.parametrize("py", ["python3.11", "venv/bin/python", "/opt/../bin/python"])
def test_model_release_python_must_be_absolute(env, tmp_path, py):
    conf = dict(env["conf"], model_release={"MODEL_RELEASE_PYTHON": py})
    with pytest.raises(SystemExit, match="MODEL_RELEASE_PYTHON"):
        tr.build(["model-release", "package", "janus0"], conf)
    f = tmp_path / "c.toml"
    f.write_text('host = "t"\ncontrol_path = "c"\nscratch = "/s"\n\n[model_release]\n'
                 'MODEL_RELEASE_PYTHON = "{}"\n'.format(py))
    with pytest.raises(SystemExit, match="MODEL_RELEASE_PYTHON"):
        tr.load_config(f)


def test_model_release_package_runs_in_the_foreground(env):
    repo = env["scratch"] / "asclepius/repo/tools/model-release"
    repo.mkdir(parents=True)
    script = repo / "model-release"
    script.write_text("import sys\nprint('packaged', sys.argv[1:])\n")
    r = run(env, "model-release", "package", "janus0")
    assert r.returncode == 0, r.stderr
    assert "packaged ['package', 'janus0']" in r.stdout
    assert log_lines(env)[-1]["argv"] == ["model-release", "package", "janus0"]


# ---- model-release upload, the PM only (D72, #472) ----

FAKE_KEY = "FAKEKEY-0123456789abcdefSECRET"
UPLOAD_CONF = {"MODEL_RELEASE_OUT": "/s/out", "MODEL_RELEASE_KEY_FILE": "/home/u/.janus-key",
               "MODEL_RELEASE_PYTHON": "/opt/venv/bin/python"}


def _upload_conf(env, **table):
    return dict(env["conf"], model_release=dict(UPLOAD_CONF, **table))


def test_model_release_upload_builds_the_remote_command(env, monkeypatch):
    monkeypatch.setenv("TRILLIUM_RUN_CALLER", "pm #472")
    remote = tr.build(["model-release", "upload", "janus0", "0.1.0"],
                      _upload_conf(env, MODEL_RELEASE_API_URL="https://janus.example/api/v1"))
    assert remote.startswith("cd {}/asclepius/repo || exit 1; k=/home/u/.janus-key; "
                             "d=/s/out; z=\"$d\"/janus0-0.1.0.zip; ".format(env["scratch"]))
    # Started detached (#482), with the paths themselves: the detached bash has no $z or $k.
    assert "unset MODEL_RELEASE_GIRDER_KEY; o=/s/out; " in remote
    assert ("/opt/venv/bin/python tools/model-release/model-release upload "
            "/s/out/janus0-0.1.0.zip --api-key-file /home/u/.janus-key "
            "--api-url https://janus.example/api/v1 > ") in remote
    assert "setsid nohup bash -c" in remote and "janus0-0.1.0.upload.exit" in remote
    assert "trillium-run upload-status janus0 0.1.0" in remote
    assert "--discard-upload" not in remote
    assert 'm=$(stat -c %a -- "$k")' in remote and "600|400" in remote and '[ ! -O "$k" ]' in remote
    # No API URL configured: upload's own default.
    plain = tr.build(["model-release", "upload", "janus0", "1.2.3-rc.1"], _upload_conf(env))
    assert "--api-url" not in plain and "janus0-1.2.3-rc.1.zip" in plain


def test_model_release_package_env_never_gets_the_upload_names(env):
    remote = tr.build(["model-release", "package", "janus0"],
                      _upload_conf(env, MODEL_RELEASE_API_URL="https://janus.example/api/v1"))
    assert "janus-key" not in remote and "KEY_FILE" not in remote and "janus.example" not in remote


@pytest.mark.parametrize("caller", ["pytest", "swe #472", "research #1", "pm", "lead", "PM #472"])
def test_model_release_upload_refused_for_non_pm(env, caller, monkeypatch):
    monkeypatch.setenv("TRILLIUM_RUN_CALLER", caller)
    with pytest.raises(tr.Refused, match="only for the PM"):
        tr.build(["model-release", "upload", "janus0", "0.1.0"], _upload_conf(env))


@pytest.mark.parametrize("args", [
    [], ["janus0"], ["janus0", "0.1.0", "x"], ["Janus0", "0.1.0"], ["../x", "0.1.0"],
    ["janus0", "1.0"], ["janus0", "v1.0.0"], ["janus0", "01.0.0"], ["janus0", "1.0.0+b1"],
    ["janus0", "1.0.0;id"], ["janus0", "0.1.0-sealed"], ["janus0", "0.1.0", "--api-key-file"],
    ["janus0", "0.1.0", "--no-register"], ["janus0", "0.1.0", "--discard-upload", "x"],
    ["janus0", "0.1.0", "--discard-upload", "--discard-upload"],
])
def test_model_release_upload_bad_arguments_refused(env, args, monkeypatch):
    monkeypatch.setenv("TRILLIUM_RUN_CALLER", "pm #472")
    with pytest.raises(tr.Refused):
        tr.build(["model-release", "upload", *args], _upload_conf(env))


def test_model_release_upload_needs_a_key_file_in_the_config(env, monkeypatch):
    monkeypatch.setenv("TRILLIUM_RUN_CALLER", "pm #472")
    with pytest.raises(tr.Refused, match="MODEL_RELEASE_KEY_FILE"):
        tr.build(["model-release", "upload", "janus0", "0.1.0"], env["conf"])


@pytest.mark.parametrize("name,value", [
    ("MODEL_RELEASE_KEY_FILE", "key.txt"), ("MODEL_RELEASE_KEY_FILE", "/home/u/../k"),
    ("MODEL_RELEASE_KEY_FILE", "/home/u/"),
    ("MODEL_RELEASE_API_URL", "http://janus.example/api/v1"),
    ("MODEL_RELEASE_API_URL", "https://u:p@janus.example/api/v1"),
    ("MODEL_RELEASE_API_URL", "https://janus.example/api/v1?x=1"),
    ("MODEL_RELEASE_API_URL", "ftp://janus.example"), ("MODEL_RELEASE_API_URL", "https://"),
])
def test_model_release_upload_config_validated(env, tmp_path, name, value, monkeypatch):
    monkeypatch.setenv("TRILLIUM_RUN_CALLER", "pm #472")
    with pytest.raises(SystemExit, match=name):
        tr.build(["model-release", "upload", "janus0", "0.1.0"], _upload_conf(env, **{name: value}))
    f = tmp_path / "c.toml"
    f.write_text('host = "t"\ncontrol_path = "c"\nscratch = "/s"\n\n[model_release]\n'
                 '{} = "{}"\n'.format(name, value))
    with pytest.raises(SystemExit):
        tr.load_config(f)


@pytest.fixture
def upload(env, tmp_path):
    """A key file (mode 600) holding FAKE_KEY, a packaged zip, and a config naming both."""
    key, out = tmp_path / "keys/janus-admin.key", tmp_path / "release-out"
    key.parent.mkdir()
    out.mkdir()
    key.write_text(FAKE_KEY + "\n")
    key.chmod(0o600)
    (out / "janus0-0.1.0.zip").write_bytes(b"PK not really a zip")
    conf = env["home"] / ".config/trillium-run/config.toml"
    conf.write_text(conf.read_text() + '\n[model_release]\nMODEL_RELEASE_OUT = "{}"\n'
                    'MODEL_RELEASE_KEY_FILE = "{}"\nMODEL_RELEASE_PYTHON = "{}"\n'
                    'MODEL_RELEASE_API_URL = "https://janus.example/api/v1"\n'
                    .format(out, key, sys.executable))
    return {"key": key, "out": out, "zip": out / "janus0-0.1.0.zip"}


def _fake_model_release(env):
    tool = env["scratch"] / "asclepius/repo/tools/model-release"
    tool.mkdir(parents=True)
    (tool / "model-release").write_text(
        "import os, sys\n"
        "print('uploading', sys.argv[1:])\n"
        "key = open(sys.argv[sys.argv.index('--api-key-file') + 1]).read().strip()\n"
        "print('key in env:', any(key in v for v in os.environ.values()))\n"
        "print('key in argv:', any(key in a for a in sys.argv))\n")


def _assert_no_key(env, r):
    assert FAKE_KEY not in r.stdout and FAKE_KEY not in r.stderr
    log = (env["home"] / ".local/state/trillium-run/log.jsonl").read_text()
    assert FAKE_KEY not in log
    assert FAKE_KEY not in env["ssh_log"].read_text()


def wait_upload(env, name="janus0", version="0.1.0", timeout=20):
    import time
    end = time.monotonic() + timeout
    while True:
        r = run(env, "upload-status", name, version)
        if r.returncode != tr.STILL_RUNNING or time.monotonic() > end:
            return r
        time.sleep(0.2)


def test_model_release_upload_end_to_end_for_pm(env, upload):
    _fake_model_release(env)
    r = run(env, "model-release", "upload", "janus0", "0.1.0", TRILLIUM_RUN_CALLER="pm #472",
            MODEL_RELEASE_GIRDER_KEY=FAKE_KEY)
    assert r.returncode == 0, r.stderr
    assert "janus0-0.1.0.upload started detached" in r.stdout
    assert "trillium-run upload-status janus0 0.1.0" in r.stdout
    rec = log_lines(env)[-1]
    assert rec["argv"] == ["model-release", "upload", "janus0", "0.1.0"] and rec["exit"] == 0
    assert rec["caller"] == "pm #472"
    s = wait_upload(env)
    assert s.returncode == 0 and "upload (janus0 0.1.0): done: finished, exit 0" in s.stdout
    assert "uploading ['upload', '{}', '--api-key-file', '{}', '--api-url', " \
           "'https://janus.example/api/v1']".format(upload["zip"], upload["key"]) in s.stdout
    assert "key in env: False" in s.stdout and "key in argv: False" in s.stdout
    assert (upload["out"] / "janus0-0.1.0.upload.exit").read_text() == "0\n"
    _assert_no_key(env, r)
    _assert_no_key(env, s)
    assert FAKE_KEY not in (upload["out"] / "janus0-0.1.0.upload.txt").read_text()


def test_model_release_upload_passes_discard_upload_through(env, upload):
    _fake_model_release(env)
    r = run(env, "model-release", "upload", "janus0", "0.1.0", "--discard-upload",
            TRILLIUM_RUN_CALLER="pm #482")
    assert r.returncode == 0, r.stderr
    s = wait_upload(env)
    assert s.returncode == 0
    assert "'https://janus.example/api/v1', '--discard-upload']" in s.stdout
    assert log_lines(env)[-2]["argv"][-1] == "--discard-upload"


def test_discard_upload_is_the_pms_only(env, upload):
    r = run(env, "model-release", "upload", "janus0", "0.1.0", "--discard-upload",
            TRILLIUM_RUN_CALLER="swe #482")
    assert r.returncode == 2 and "only for the PM" in r.stderr
    assert not env["ssh_log"].exists()


def test_a_second_upload_while_one_runs_is_refused(env, upload):
    tool = env["scratch"] / "asclepius/repo/tools/model-release"
    tool.mkdir(parents=True)
    gate = upload["out"] / "go"
    (tool / "model-release").write_text(
        "import os, sys, time\nprint('slow upload', flush=True)\n"
        "while not os.path.exists({!r}):\n    time.sleep(0.05)\n".format(str(gate)))
    r = run(env, "model-release", "upload", "janus0", "0.1.0", TRILLIUM_RUN_CALLER="pm #482")
    assert r.returncode == 0, r.stderr
    s = run(env, "upload-status", "janus0", "0.1.0")
    assert s.returncode == tr.STILL_RUNNING and ": running: running since" in s.stdout
    again = run(env, "model-release", "upload", "janus0", "0.1.0", TRILLIUM_RUN_CALLER="pm #482")
    assert again.returncode == 2 and "is already running" in again.stdout
    gate.write_text("")
    s = wait_upload(env)
    assert s.returncode == 0 and "slow upload" in s.stdout


def test_upload_status_with_none_started_exits_1(env, upload):
    r = run(env, "upload-status", "janus0", "0.1.0")
    assert r.returncode == 1 and "upload (janus0 0.1.0): none: no " in r.stdout


def test_upload_status_reports_the_uploads_own_exit_code(env, upload):
    tool = env["scratch"] / "asclepius/repo/tools/model-release"
    tool.mkdir(parents=True)
    (tool / "model-release").write_text("import sys\nprint('refused')\nsys.exit(2)\n")
    assert run(env, "model-release", "upload", "janus0", "0.1.0",
               TRILLIUM_RUN_CALLER="pm #482").returncode == 0
    s = wait_upload(env)
    assert s.returncode == 2 and "finished, exit 2" in s.stdout and "refused" in s.stdout


@pytest.mark.parametrize("argv", [
    ["upload-status"], ["upload-status", "janus0"], ["upload-status", "janus0", "1.0"],
    ["upload-status", "../x", "0.1.0"], ["upload-status", "janus0", "0.1.0", "x"],
    ["upload-status", "janus0", "0.1.0;id"],
])
def test_upload_status_refusals(env, argv):
    r = run(env, *argv)
    assert r.returncode == 2
    assert not env["ssh_log"].exists()


def test_model_release_upload_with_the_real_tool_never_shows_the_key(env, upload):
    """The real `model-release upload` reads the fake key, then refuses the fake zip."""
    (env["scratch"] / "asclepius").mkdir()
    (env["scratch"] / "asclepius/repo").symlink_to(ROOT)
    r = run(env, "model-release", "upload", "janus0", "0.1.0", TRILLIUM_RUN_CALLER="pm #472")
    assert r.returncode == 0 and "trillium-run: REFUSE" not in r.stdout + r.stderr, r.stdout
    s = wait_upload(env)
    assert s.returncode == 2 and "model-release upload: cannot read" in s.stdout, s.stdout
    _assert_no_key(env, r)
    _assert_no_key(env, s)


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o604, 0o700, 0o660])
def test_model_release_upload_refuses_a_loose_key_file(env, upload, mode):
    _fake_model_release(env)
    upload["key"].chmod(mode)
    r = run(env, "model-release", "upload", "janus0", "0.1.0", TRILLIUM_RUN_CALLER="pm #472")
    assert r.returncode == 2 and "must be 600 or 400" in r.stdout
    assert "uploading" not in r.stdout
    _assert_no_key(env, r)


def test_model_release_upload_accepts_mode_400(env, upload):
    _fake_model_release(env)
    upload["key"].chmod(0o400)
    r = run(env, "model-release", "upload", "janus0", "0.1.0", TRILLIUM_RUN_CALLER="pm #472")
    assert r.returncode == 0, r.stderr
    _assert_no_key(env, r)


def test_model_release_upload_refuses_a_symlinked_or_missing_key_file(env, upload, tmp_path):
    _fake_model_release(env)
    real = tmp_path / "real.key"
    upload["key"].rename(real)
    upload["key"].symlink_to(real)
    r = run(env, "model-release", "upload", "janus0", "0.1.0", TRILLIUM_RUN_CALLER="pm #472")
    assert r.returncode == 2 and "not a regular file" in r.stdout
    upload["key"].unlink()
    r = run(env, "model-release", "upload", "janus0", "0.1.0", TRILLIUM_RUN_CALLER="pm #472")
    assert r.returncode == 2 and "not a regular file" in r.stdout
    assert "uploading" not in r.stdout


def test_model_release_upload_refuses_a_zip_not_packaged_in_out(env, upload, tmp_path):
    _fake_model_release(env)
    r = run(env, "model-release", "upload", "janus0", "9.9.9", TRILLIUM_RUN_CALLER="pm #472")
    assert r.returncode == 2 and "not a packaged bundle" in r.stdout
    elsewhere = tmp_path / "elsewhere.zip"
    upload["zip"].rename(elsewhere)
    upload["zip"].symlink_to(elsewhere)
    r = run(env, "model-release", "upload", "janus0", "0.1.0", TRILLIUM_RUN_CALLER="pm #472")
    assert r.returncode == 2 and "not a packaged bundle" in r.stdout
    assert "uploading" not in r.stdout


def test_model_release_upload_refusal_for_non_pm_never_calls_ssh(env, upload):
    r = run(env, "model-release", "upload", "janus0", "0.1.0", TRILLIUM_RUN_CALLER="swe #472")
    assert r.returncode == 2 and "only for the PM" in r.stderr
    assert not env["ssh_log"].exists()


# ---- end to end through the fake ssh ----

def test_no_connection_exits_3_and_never_runs(env):
    r = run(env, "squeue", FAKE_SSH_CHECK="255")
    assert r.returncode == 3
    assert "No open Trillium connection: run `trillium-login` and approve Duo" in r.stderr
    calls = env["ssh_log"].read_text().splitlines()
    assert len(calls) == 1 and "-O check" in calls[0] and "BatchMode=yes" in calls[0]
    assert log_lines(env)[-1]["exit"] == 3


def test_refusal_exits_2_without_ssh_and_is_logged(env):
    r = run(env, "janus1l", "s-look")
    assert r.returncode == 2 and "REFUSE" in r.stderr
    assert not env["ssh_log"].exists()
    rec = log_lines(env)[-1]
    assert rec["argv"] == ["janus1l", "s-look"] and rec["exit"] == 2 and rec["caller"] == "pytest"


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


def wait_check(env, name="janus1f", timeout=20):
    import time
    end = time.monotonic() + timeout
    while True:
        r = run(env, "check-status", name)
        if r.returncode != tr.STILL_RUNNING or time.monotonic() > end:
            return r
        time.sleep(0.2)


def test_check_is_saved_for_result(env):
    d = env["scratch"] / "asclepius/repo/trillium/janus1f"
    d.mkdir(parents=True)
    (d / "janus1f").write_text('#!/bin/bash\necho "check on $J1F_CLUSTER"\nexit 1\n')
    (d / "janus1f").chmod(0o755)
    r = run(env, "janus1f", "check")
    assert r.returncode == 0 and "started detached" in r.stdout, r.stdout + r.stderr
    r = wait_check(env)
    assert r.returncode == 1 and "finished, exit 1" in r.stdout and "check on trillium" in r.stdout
    assert run(env, "result", "janus1f/check.txt").stdout == "check on trillium\n"
    assert run(env, "result", "janus1f/check.exit").stdout == "1\n"


LOGIN = ROOT / "tools/trillium-run/trillium-login"


def test_login_status_and_stop(env):
    e = env["env"]
    r = subprocess.run([sys.executable, str(LOGIN), "--status"], env=dict(e, FAKE_SSH_CHECK="255"),
                       capture_output=True, text=True)
    assert r.returncode == 3 and r.stdout.startswith("Down")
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
        "ControlPersist", "yes", "ServerAliveInterval", "15", "ServerAliveCountMax", "8",
        "TCPKeepAlive", "yes"]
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
    assert sys.argv[1:5] == ["-d", "Ubuntu", "-e", "trillium-run"]
    os.execv(sys.executable, [sys.executable, os.environ["FAKE_WSL_EXEC"]] + sys.argv[5:])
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
    assert calls == [{"argv": ["-d", "Ubuntu", "-e", "trillium-run", *NASTY],
                      "WSLENV": "TRILLIUM_RUN_CALLER/u",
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
    assert 'wsl.exe -d "!TR_DISTRO!" -e trillium-run !TR_ARGS!' in lines
    assert not any("%TRILLIUM_WSL_DISTRO" in x or "%TR_DISTRO" in x for x in lines)
    assert not any("%TR_ARGS" in x for x in lines)


# ---- trillium-login --push, the askpass, keep-alive, --status (#440: 8023635711, 8023776643) ----

ASKPASS = ROOT / "tools/trillium-run/trillium-askpass"
DUO_MENU = ("Duo two-factor login for someone\n\nEnter a passcode or select one of the following "
            "options:\n\n 1. Duo Push to XXX-XXX-1234\n 2. Phone call to XXX-XXX-1234\n"
            " 3. SMS passcodes to XXX-XXX-1234\n\nPasscode or option (1-3): ")


def askpass(prompt, home, **extra):
    e = {k: v for k, v in os.environ.items() if k != "SSH_ASKPASS_PROMPT"}
    return subprocess.run([sys.executable, str(ASKPASS), prompt],
                          env=dict(e, HOME=str(home), **extra), capture_output=True, text=True)


@pytest.mark.parametrize("prompt, want", [
    (DUO_MENU, "1"),
    (DUO_MENU.replace(" 1. Duo Push", " 1. Phone call").replace(" 2. Phone call", " 2. Duo Push"),
     "2"),
    ("Passcode or option (1-3): ", "push"),          # no menu shown in the prompt
    ("Passcode or option (1-2):", "push"),
])
def test_askpass_answers_duo_with_push(tmp_path, prompt, want):
    r = askpass(prompt, tmp_path)
    assert r.returncode == 0 and r.stdout == want + "\n"


HOSTKEY = "Are you sure you want to continue connecting (yes/no/[fingerprint])? "


@pytest.mark.parametrize("prompt, extra", [
    ("Password: ", {}),
    ("someone@trillium-gpu.scinet.utoronto.ca's password: ", {}),
    ("Enter passphrase for key '/home/someone/.ssh/id_ed25519': ", {}),
    (HOSTKEY, {"SSH_ASKPASS_PROMPT": "confirm"}),
    (HOSTKEY, {}),
    ("Allow use of key id_ed25519?", {"SSH_ASKPASS_PROMPT": "confirm"}),
    (DUO_MENU, {"SSH_ASKPASS_PROMPT": "none"}),
    ("Passcode or option (1-3): ; touch pwned", {}),
    ("Passcode or option (1-3): \nPassword: ", {}),
    ("Verification code: ", {}),
    ("Duo password or option (1-3): ", {}),
    ("", {}),
    (DUO_MENU + " " * 5000, {}),
    (DUO_MENU.replace(" 2. Phone call", " 2. Duo Push"), {}),     # two push lines: ambiguous
])
def test_askpass_refuses_every_other_prompt(tmp_path, prompt, extra):
    r = askpass(prompt, tmp_path, **extra)
    assert r.returncode == 1 and r.stdout == "" and "not answering" in r.stderr


def test_askpass_settings_override(tmp_path):
    conf = tmp_path / ".config/trillium-run/duo.conf"
    conf.parent.mkdir(parents=True)
    conf.write_text("# from the lead's first manual login\n"
                    "prompt = Enter a passcode or option \\(1-[1-9]\\):\nanswer = 1\n")
    assert askpass("Enter a passcode or option (1-4):", tmp_path).stdout == "1\n"
    assert askpass("Passcode or option (1-3): ", tmp_path).returncode == 1   # the default no longer
    conf.write_text("answer = rm -rf\n")
    assert askpass("Passcode or option (1-3): ", tmp_path).returncode == 1   # bad settings


FAKE_SSH_LOGIN = r"""#!/bin/bash
# -O check/exit from $FAKE_MASTER (the pid); -fNM asks $SSH_ASKPASS like ssh does, per $FAKE_PUSH.
printf '%s\n' "$*" >> "$FAKE_SSH_LOG"
if [ "$1" = "-G" ]; then                 # ssh -G: the ControlPath with its tokens expanded
  [ -n "${FAKE_CONTROL_PATH:-}" ] && echo "controlpath $FAKE_CONTROL_PATH"
  exit 0
fi
for a in "$@"; do
  if [ "$a" = "-O" ]; then
    case "$*" in
      *"-O check"*) [ -f "$FAKE_MASTER" ] || exit 255
                    echo "Master running (pid=$(cat "$FAKE_MASTER"))" >&2; exit 0 ;;
      *"-O exit"*) rm -f "$FAKE_MASTER"; exit 0 ;;
    esac
  fi
done
if [ "$1" = "-fNM" ]; then
  echo "SSH_ASKPASS_REQUIRE=$SSH_ASKPASS_REQUIRE" >> "$FAKE_SSH_LOG"
  [ -t 0 ] && echo "stdin is a terminal" >> "$FAKE_SSH_LOG"
  [ "$FAKE_PUSH" = hang ] && { echo $$ > "$FAKE_SSH_LOG.pid"; sleep 30; exit 0; }
  if [ -n "$SSH_ASKPASS" ]; then
    ans="$("$SSH_ASKPASS" "$FAKE_PROMPT")" \
      || { echo "Permission denied (keyboard-interactive)." >&2; exit 255; }
    echo "ANSWER=$ans" >> "$FAKE_SSH_LOG"
  fi
  [ "$FAKE_PUSH" = deny ] && { echo "Permission denied (keyboard-interactive)." >&2; exit 255; }
  echo 4242 > "$FAKE_MASTER"; exit 0
fi
exit 255
"""


@pytest.fixture
def login(env, tmp_path):
    ssh = tmp_path / "bin/ssh"
    ssh.write_text(FAKE_SSH_LOGIN)
    e = dict(env["env"], FAKE_MASTER=str(tmp_path / "master"), FAKE_PROMPT=DUO_MENU,
             FAKE_PUSH="approve", TRILLIUM_LOGIN_NO_WATCH="1")
    e.pop("FAKE_SSH_CHECK")
    return dict(env, env=e, master=tmp_path / "master",
                state=env["home"] / ".local/state/trillium-run")


def tl(login, *argv, **extra):
    return subprocess.run([sys.executable, str(LOGIN), *argv], env=dict(login["env"], **extra),
                          capture_output=True, text=True, timeout=60)


def exit3(login):
    r = run(login, "squeue")
    assert r.returncode == 3


def pushes(login):
    return [x for x in login["ssh_log"].read_text().splitlines() if x.startswith("-fNM")]


def test_push_answers_duo_and_opens_the_master(login):
    exit3(login)
    r = tl(login, "--push", TRILLIUM_RUN_CALLER="pm #439")
    assert r.returncode == 0 and "connected" in r.stdout, r.stdout + r.stderr
    ssh_log = login["ssh_log"].read_text()
    assert "ANSWER=1" in ssh_log and "SSH_ASKPASS_REQUIRE=force" in ssh_log
    assert "stdin is a terminal" not in ssh_log
    (args,) = pushes(login)
    for opt in ("ControlPersist=yes", "ServerAliveInterval=15", "ServerAliveCountMax=8",
                "TCPKeepAlive=yes", "PasswordAuthentication=no", "StrictHostKeyChecking=yes",
                "BatchMode=no"):
        assert "-o " + opt in args
    assert " -v -E {} ".format(login["state"] / "master.log") in args
    rec = log_lines(login)[-1]
    assert rec["argv"] == ["trillium-login", "--push"] and rec["login"] == "push"
    assert rec["outcome"] == "connected" and rec["exit"] == 0 and rec["caller"] == "pm #439"
    assert json.loads((login["state"] / "master.json").read_text())["pid"] == 4242


def test_push_only_right_after_a_trillium_run_exit_3(login):
    r = tl(login, "--push")
    assert r.returncode == 2 and "not allowed" in r.stderr and not pushes(login)
    login["master"].write_text("4242")
    run(login, "squeue")                  # exit 0 now: the latest call did not return 3
    login["master"].unlink()
    r = tl(login, "--push")
    assert r.returncode == 2 and not pushes(login)
    assert log_lines(login)[-1]["outcome"] == "not allowed"


def test_push_when_already_connected_sends_nothing(login):
    exit3(login)
    login["master"].write_text("4242")
    r = tl(login, "--push")
    assert r.returncode == 0 and "already open" in r.stdout and not pushes(login)
    assert not (login["state"] / "push.lock").exists()


def test_push_has_no_wait_between_pushes(login):
    # D65 amended 2026-12-25: no 10-minute limit; each push still needs its own exit 3.
    exit3(login)
    assert tl(login, "--push").returncode == 0
    tl(login, "--stop")
    r = tl(login, "--push")
    assert r.returncode == 2 and "not allowed" in r.stderr and len(pushes(login)) == 1
    exit3(login)
    assert tl(login, "--push").returncode == 0 and len(pushes(login)) == 2
    assert not (login["state"] / "last-push").exists()


def test_push_again_right_after_a_refused_one(login):
    exit3(login)
    assert tl(login, "--push", FAKE_PUSH="deny").returncode == 1
    exit3(login)
    assert tl(login, "--push").returncode == 0 and len(pushes(login)) == 2


def test_push_refused_while_another_push_holds_the_lock(login):
    import fcntl
    exit3(login)
    login["state"].mkdir(parents=True, exist_ok=True)
    with open(login["state"] / "push.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)           # a push in progress
        r = tl(login, "--push")
    assert r.returncode == 2 and "busy" in r.stderr and not pushes(login)
    assert log_lines(login)[-1]["outcome"] == "busy"
    assert tl(login, "--push").returncode == 0 and len(pushes(login)) == 1   # lock released


def test_each_exit_3_allows_one_push(login):
    exit3(login)
    assert tl(login, "--push", FAKE_PUSH="hang", TRILLIUM_LOGIN_PUSH_WAIT="1").returncode == 4
    r = tl(login, "--push")                     # same exit 3: used up by the timed-out push
    assert r.returncode == 2 and "not allowed" in r.stderr and len(pushes(login)) == 1


def test_push_lock_is_held_for_the_whole_push(login):
    import time
    exit3(login)
    first = subprocess.Popen([sys.executable, str(LOGIN), "--push"],
                             env=dict(login["env"], FAKE_PUSH="hang", TRILLIUM_LOGIN_PUSH_WAIT="3"),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 10
    while not pushes(login) and time.monotonic() < deadline:
        time.sleep(0.05)
    r = tl(login, "--push")
    assert r.returncode == 2 and "busy" in r.stderr, r.stdout + r.stderr
    assert first.wait(timeout=20) == 4 and len(pushes(login)) == 1


def test_push_refused_when_ssh_asks_anything_but_duo(login):
    exit3(login)
    r = tl(login, "--push", FAKE_PROMPT="Enter passphrase for key '/home/x/.ssh/id_ed25519': ")
    assert r.returncode == 1 and "refused" in r.stderr
    assert "ANSWER=" not in login["ssh_log"].read_text() and not login["master"].exists()
    rec = log_lines(login)[-1]
    assert rec["outcome"] == "refused" and rec["exit"] == 1 and "Permission denied" in rec["output"]


def test_push_times_out_and_stops_ssh(login):
    import time
    exit3(login)
    t = time.monotonic()
    r = tl(login, "--push", FAKE_PUSH="hang", TRILLIUM_LOGIN_PUSH_WAIT="1")
    assert r.returncode == 4 and "timed out" in r.stderr and time.monotonic() - t < 15
    pid = int(Path(str(login["ssh_log"]) + ".pid").read_text())
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert log_lines(login)[-1]["outcome"] == "timed out"


def test_push_wait_is_never_longer_than_90_s():
    src = LOGIN.read_text()
    assert "PUSH_WAIT = 90 " in src and "min(PUSH_WAIT," in src and "PUSH_EVERY" not in src


def test_status_up_since_and_down(login):
    r = tl(login, "--status")
    assert r.returncode == 3 and r.stdout.startswith("Down")
    assert tl(login).returncode == 0                   # the lead's own login, Duo in their terminal
    (args,) = pushes(login)
    for opt in ("ControlPersist=yes", "ServerAliveInterval=15", "ServerAliveCountMax=8",
                "TCPKeepAlive=yes"):
        assert "-o " + opt in args
    assert " -v -E {} ".format(login["state"] / "master.log") in args
    r = tl(login, "--status")
    assert r.returncode == 0
    assert re.match(r"Up since \d{4}-\d\d-\d\d \d\d:\d\d .*\(0h 0m\), pid 4242", r.stdout)
    rec = json.loads((login["state"] / "master.json").read_text())
    rec["since"] -= 3 * 3600 + 5 * 60
    (login["state"] / "master.json").write_text(json.dumps(rec))
    assert "(3h 5m)" in tl(login, "--status").stdout
    login["master"].write_text("999")                  # a master trillium-login did not open
    r = tl(login, "--status")
    assert r.returncode == 0 and "unknown time" in r.stdout


def test_trillium_run_logs_the_master_age(login):
    login["master"].write_text("4242")
    (login["state"]).mkdir(parents=True, exist_ok=True)
    (login["state"] / "master.json").write_text(json.dumps({"pid": 4242, "since": 0}))
    sub = run(login, "squeue")
    assert sub.returncode != 3
    assert log_lines(login)[-1]["master_age_s"] > 10 ** 9
    login["master"].write_text("999")
    run(login, "squeue")
    assert log_lines(login)[-1]["master_age_s"] is None


# ---- janus1f check writes check.txt to J1F_WORK, and result reads it there (#441 review) ----

def test_check_txt_follows_j1f_work(env, tmp_path):
    work = tmp_path / "work1f"
    conf = env["home"] / ".config/trillium-run/config.toml"
    conf.write_text(conf.read_text() + 'J1F_WORK = "{}"\n'.format(work))
    d = env["scratch"] / "asclepius/repo/trillium/janus1f"
    d.mkdir(parents=True)
    (d / "janus1f").write_text('#!/bin/bash\necho "check in $J1F_WORK"\n')
    (d / "janus1f").chmod(0o755)
    (env["scratch"] / "janus1f/check.txt").write_text("STALE\n")
    r = run(env, "janus1f", "check")
    assert r.returncode == 0, r.stderr
    assert (work / "check.txt").read_text() == "check in {}\n".format(work)
    assert run(env, "result", "janus1f/check.txt").stdout == "check in {}\n".format(work)
    assert (env["scratch"] / "janus1f/check.txt").read_text() == "STALE\n"
    assert run(env, "result", "j1l/rule_t.sha256").returncode == 2    # j1l is not moved by J1F_WORK
    assert "{}/logs".format(work) in tr.build(["log", "janus1f/x.out"], tr.load_config(conf))


@pytest.mark.parametrize("bad", ["relative/work", "/scratch/../etc"])
def test_j1f_work_must_be_absolute(env, bad):
    conf = env["home"] / ".config/trillium-run/config.toml"
    conf.write_text(conf.read_text() + 'J1F_WORK = "{}"\n'.format(bad))
    with pytest.raises(SystemExit):
        tr.load_config(conf)


def test_bash_login_shim_takes_only_push_or_status(wsl):
    def login_shim(*argv):
        return subprocess.run([str(SHIM_DIR / "trillium-login"), *argv], env=wsl["env"],
                              cwd=wsl["work"], capture_output=True, text=True)
    for argv in [[], ["--stop"], [""], ["--push", "x"], ["--push;id"], ["$(touch pwned)"]]:
        r = login_shim(*argv)
        assert r.returncode == 2 and not wsl["wsl_log"].exists(), argv
    assert login_shim("--push").returncode == 0
    assert login_shim("--status").returncode == 0
    calls = [json.loads(x)["argv"] for x in wsl["wsl_log"].read_text().splitlines()]
    assert calls == [["-d", "Ubuntu", "-e", "trillium-login", "--push"],
                     ["-d", "Ubuntu", "-e", "trillium-login", "--status"]]
    assert not list(wsl["work"].iterdir())


@pytest.mark.parametrize("mode", ["push", "status"])
def test_cmd_login_shims_expand_no_argument(mode):
    raw = (SHIM_DIR / "trillium-login-{}.cmd".format(mode)).read_bytes()
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
    text = raw.decode()
    # No argument is expanded; the only %% is the distribution check's own for-variable, %%c.
    assert not re.search(r"%~?[0-9*]", text) and "%%" not in text.replace("%%c", "")
    assert not re.search(r"%(TRILLIUM_WSL_DISTRO|TR_DISTRO)", text)
    assert 'wsl.exe -d "!TR_DISTRO!" -e trillium-login --{}\r\n'.format(mode) in text


# ---- #439 in use: the master's lifetime, exit 255, the detached check, the WSL distribution ----

def _launcher_script(env, name, body):
    d = env["scratch"] / "asclepius/repo/trillium" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text("#!/bin/bash\n" + body)
    (d / name).chmod(0o755)


@pytest.mark.parametrize("name, out", [("janus1f", "janus1f"), ("janus1l", "j1l")])
def test_check_runs_detached_and_returns_at_once(env, name, out):
    import time
    _launcher_script(env, name, 'echo "sid $(ps -o sid= $$)"; sleep 1.5; echo counted; exit 3\n')
    t = time.monotonic()
    r = run(env, name, "check")
    assert r.returncode == 0 and "started detached" in r.stdout, r.stdout + r.stderr
    assert time.monotonic() - t < 1.4                       # it did not wait for the check
    pid_file = (env["scratch"] / out / "check.pid").read_text().split()
    assert len(pid_file) == 3 and pid_file[1].isdigit()
    r = run(env, "check-status", name)
    assert r.returncode == tr.STILL_RUNNING and "running since" in r.stdout
    again = run(env, name, "check")                         # one at a time
    assert again.returncode == 2 and "already running" in again.stdout   # ssh merges stderr
    r = wait_check(env, name)
    assert r.returncode == 3 and "finished, exit 3" in r.stdout and "counted" in r.stdout
    sid = int(re.search(r"sid\s+(\d+)", (env["scratch"] / out / "check.txt").read_text()).group(1))
    assert sid != os.getsid(0)                              # its own session, not ssh's
    assert run(env, "result", out + "/check.exit").stdout == "3\n"


def test_check_survives_the_ssh_session_ending(env):
    """The fake ssh's bash is gone once trillium-run returns; the check carries on and finishes."""
    _launcher_script(env, "janus1f", "sleep 1; echo done-after-ssh-ended\n")
    assert run(env, "janus1f", "check").returncode == 0
    r = wait_check(env)
    assert r.returncode == 0 and "done-after-ssh-ended" in r.stdout


def test_check_status_none_lost_and_elsewhere(env):
    r = run(env, "check-status", "janus1f")
    assert r.returncode == 1 and "none" in r.stdout
    out = env["scratch"] / "janus1f"
    host = subprocess.run(["hostname"], capture_output=True, text=True).stdout.strip()
    (out / "check.pid").write_text("{} 999999999 1766000000\n".format(host))
    r = run(env, "check-status", "janus1f")
    assert r.returncode == 1 and "lost" in r.stdout and "killed?" in r.stdout
    (out / "check.pid").write_text("tri-login02 12345 1766000000\n")
    r = run(env, "check-status", "janus1f")
    assert r.returncode == tr.STILL_RUNNING and "started on tri-login02" in r.stdout
    assert run(env, "janus1f", "check").returncode == 2     # it may still run there


def test_check_status_ignores_symlinked_state(env, tmp_path):
    (tmp_path / "x").write_text("0\n")
    (env["scratch"] / "janus1f/check.exit").symlink_to(tmp_path / "x")
    r = run(env, "check-status", "janus1f")
    assert r.returncode == 1 and "none" in r.stdout


@pytest.mark.parametrize("argv", [["check-status"], ["check-status", "janus1f", "x"],
                                  ["check-status", "j1l"], ["check-status", "../x"],
                                  ["result", "janus1f/check.pid"]])
def test_check_status_refusals(env, argv):
    with pytest.raises(tr.Refused):
        tr.build(argv, env["conf"])


def test_master_died_with_broken_pipe_is_exit_3_and_allows_push(env, tmp_path):
    msg = "mux_client_request_session: read from master failed: Broken pipe"
    r = run(env, "squeue", FAKE_SSH_DIE=msg)
    assert r.returncode == 3 and "master died" in r.stderr
    rec = log_lines(env)[-1]
    assert rec["exit"] == 3 and rec["ssh_exit"] == 255 and rec["master_died"] is True
    assert msg in rec["output"]
    mlog = (env["home"] / ".local/state/trillium-run/master.log").read_text()
    assert re.search(r"^\d{4}-\d\d-\d\dT\S+ trillium-run: master died under 'squeue'", mlog, re.M)
    login_mod = _load_login()
    assert login_mod.recent_exit3(tr_with_home(env))            # notify-then-push applies


def test_master_gone_after_255_is_exit_3(env, tmp_path):
    check = tmp_path / "master-up"
    check.write_text("")
    r = run(env, "squeue", FAKE_SSH_CHECK_FILE=str(check), FAKE_SSH_DIE="", FAKE_SSH_DIE_GONE="1")
    assert r.returncode == 3 and log_lines(env)[-1]["master_died"] is True


def test_remote_255_with_master_alive_passes_through(env):
    r = run(env, "squeue", FAKE_SSH_DIE="")
    assert r.returncode == 255 and "master_died" not in log_lines(env)[-1]


def _load_login():
    loader = importlib.machinery.SourceFileLoader("trillium_login", str(LOGIN))
    spec = importlib.util.spec_from_loader("trillium_login", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def tr_with_home(env):
    class T:
        LOG = env["home"] / ".local/state/trillium-run/log.jsonl"
    return T


def test_login_notes_open_in_master_log(login):
    assert tl(login).returncode == 0
    text = (login["state"] / "master.log").read_text()
    assert re.search(r"trillium-login: opening \(manual\)", text)
    assert re.search(r"trillium-login: master open \(manual, launcher ssh\), pid 4242", text)
    tl(login, "--stop")
    assert "closed by trillium-login --stop" in (login["state"] / "master.log").read_text()


def test_push_refusal_reads_ssh_lines_from_master_log(login):
    """With -E, ssh's own errors are in master.log, not on stderr: the refusal still names them."""
    fake = login["home"].parent / "bin/ssh"
    fake.write_text(fake.read_text().replace(
        'echo "Permission denied (keyboard-interactive)." >&2; exit 255; }\n  fi',
        'echo "Permission denied (keyboard-interactive)." >> "$5"; exit 255; }\n  fi'))
    exit3(login)
    r = tl(login, "--push", FAKE_PROMPT="Password: ")
    assert r.returncode == 1 and "Permission denied" in r.stderr
    assert "--push did not open: ssh exit 255" in (login["state"] / "master.log").read_text()


def test_watcher_notes_the_master_end_and_ssh_last_line(login, tmp_path):
    import time
    master = subprocess.Popen(["bash", "-c", "exec -a ssh-master sleep 30"])
    try:
        state = login["state"]
        state.mkdir(parents=True, exist_ok=True)
        (state / "master.json").write_text(json.dumps({"pid": master.pid,
                                                       "since": time.time() - 3700}))
        mlog = state / "master.log"
        mlog.write_text("debug1: before the watcher\n")
        w = subprocess.Popen([sys.executable, str(LOGIN), "--watch", str(master.pid)],
                             env=dict(login["env"], TRILLIUM_LOGIN_WATCH_EVERY="0.1"))
        time.sleep(0.5)
        with mlog.open("a") as f:
            f.write("debug1: client_input_channel_req: channel 0 rtype keepalive@openssh.com\n"
                    "Timeout, server trillium-gpu.scinet.utoronto.ca not responding.\n")
        time.sleep(0.5)
        master.kill()
        master.wait()
        assert w.wait(timeout=10) == 0
    finally:
        master.kill()
    text = mlog.read_text()
    assert "(the ssh lines above were written by now" in text
    assert re.search(r"master pid {} is gone, after 1h 1m \(\d+ s\); ssh's last line: 'Timeout, "
                     r"server trillium-gpu".format(master.pid), text)
    rec = log_lines(login)[-1]
    assert rec["login"] == "master-ended" and rec["last"].startswith("Timeout, server")
    assert rec["lived_s"] >= 3700


def test_watcher_says_when_ssh_said_nothing(login):
    p = subprocess.Popen(["true"])
    p.wait()
    r = tl(login, "--watch", str(p.pid), TRILLIUM_LOGIN_WATCH_EVERY="0.1")
    assert r.returncode == 0
    assert "killed from outside ssh" in (login["state"] / "master.log").read_text()


def test_systemd_run_launcher(login):
    fake = login["home"].parent / "bin/systemd-run"
    fake.write_text('#!/bin/bash\necho "systemd-run $*" >> "$FAKE_SSH_LOG"\n'
                    'while [ "${1#--}" != "$1" ]; do shift; done\nexec "$@"\n')
    fake.chmod(0o755)
    conf = login["home"] / ".config/trillium-run/config.toml"
    conf.write_text('master_launcher = "systemd-run"\n' + conf.read_text())
    assert tl(login).returncode == 0
    assert "systemd-run --user --scope --quiet --collect ssh -fNM" in login["ssh_log"].read_text()
    assert "launcher systemd-run" in (login["state"] / "master.log").read_text()
    conf.write_text(conf.read_text().replace('"systemd-run"', '"nohup"'))
    tl(login, "--stop")
    r = tl(login)
    assert r.returncode != 0 and "master_launcher must be one of" in r.stderr


@pytest.mark.parametrize("which", ["trillium-run", "trillium-login"])
def test_bash_shims_pass_the_wsl_distribution(wsl, which):
    arg = "squeue" if which == "trillium-run" else "--status"

    def go(**extra):
        return subprocess.run([str(SHIM_DIR / which), arg], env=dict(wsl["env"], **extra),
                              cwd=wsl["work"], capture_output=True, text=True)
    assert go(TRILLIUM_WSL_DISTRO="Ubuntu-24.04").returncode == 0
    assert go(TRILLIUM_WSL_DISTRO="").returncode == 0          # empty: the default
    for bad in ["Ubuntu;touch pwned", "a b", "$(touch pwned)", "x" * 65, "Ubuntu\n"]:
        r = go(TRILLIUM_WSL_DISTRO=bad)
        assert r.returncode == 2 and "TRILLIUM_WSL_DISTRO" in r.stderr, bad
    calls = [json.loads(x)["argv"][:4] for x in wsl["wsl_log"].read_text().splitlines()]
    assert calls == [["-d", "Ubuntu-24.04", "-e", which], ["-d", "Ubuntu", "-e", which]]
    assert not list(wsl["work"].iterdir())


def test_janus1f_layout_runs_in_the_foreground_with_the_config_env(env):
    remote = tr.build(["janus1f", "layout"], env["conf"])
    assert remote.endswith("./janus1f layout") and "setsid" not in remote
    assert "J1F_RUN" not in remote
    assert "J1F_CLUSTER=trillium" in remote


# ---- model-release deprecate, the PM only (#495) ----

def test_model_release_deprecate_builds_a_foreground_command(env, monkeypatch):
    monkeypatch.setenv("TRILLIUM_RUN_CALLER", "pm #495")
    remote = tr.build(["model-release", "deprecate", "janus0", "0.1.0"],
                      _upload_conf(env, MODEL_RELEASE_API_URL="https://janus.example/api/v1"))
    assert remote.startswith("cd {}/asclepius/repo || exit 1; k=/home/u/.janus-key; "
                             .format(env["scratch"]))
    assert 'm=$(stat -c %a -- "$k")' in remote and "600|400" in remote and '[ ! -O "$k" ]' in remote
    assert remote.endswith("unset MODEL_RELEASE_GIRDER_KEY; /opt/venv/bin/python "
                           "tools/model-release/model-release deprecate janus0 0.1.0 "
                           '--api-key-file "$k" --api-url https://janus.example/api/v1')
    assert "setsid" not in remote and "nohup" not in remote  # short: foreground
    plain = tr.build(["model-release", "deprecate", "janus1l", "1.2.3-rc.1"], _upload_conf(env))
    assert plain.endswith('deprecate janus1l 1.2.3-rc.1 --api-key-file "$k"')


@pytest.mark.parametrize("caller", ["pytest", "swe #495", "research #1", "pm", "lead", "PM #495"])
def test_model_release_deprecate_refused_for_non_pm(env, caller, monkeypatch):
    monkeypatch.setenv("TRILLIUM_RUN_CALLER", caller)
    with pytest.raises(tr.Refused, match="only for the PM"):
        tr.build(["model-release", "deprecate", "janus0", "0.1.0"], _upload_conf(env))


@pytest.mark.parametrize("args", [
    [], ["janus0"], ["janus0", "0.1.0", "x"], ["Janus0", "0.1.0"], ["../x", "0.1.0"],
    ["janus0", "1.0"], ["janus0", "v1.0.0"], ["janus0", "1.0.0+b1"], ["janus0", "1.0.0;id"],
    ["janus0", "0.1.0-sealed"], ["janus0", "0.1.0", "--api-key-file"],
    ["janus0", "0.1.0", "--api-url"], ["janus0", "0.1.0", "--discard-upload"],
    ["janus0", "--api-url", "https://evil.example"],
])
def test_model_release_deprecate_bad_arguments_refused(env, args, monkeypatch):
    monkeypatch.setenv("TRILLIUM_RUN_CALLER", "pm #495")
    with pytest.raises(tr.Refused):
        tr.build(["model-release", "deprecate", *args], _upload_conf(env))


def test_model_release_deprecate_needs_a_key_file_in_the_config(env, monkeypatch):
    monkeypatch.setenv("TRILLIUM_RUN_CALLER", "pm #495")
    with pytest.raises(tr.Refused, match="MODEL_RELEASE_KEY_FILE"):
        tr.build(["model-release", "deprecate", "janus0", "0.1.0"], env["conf"])


def _fake_deprecate(env):
    tool = env["scratch"] / "asclepius/repo/tools/model-release"
    tool.mkdir(parents=True)
    (tool / "model-release").write_text(
        "import os, sys\n"
        "print('deprecating', sys.argv[1:])\n"
        "key = open(sys.argv[sys.argv.index('--api-key-file') + 1]).read().strip()\n"
        "print('key in env:', any(key in v for v in os.environ.values()))\n"
        "print('key in argv:', any(key in a for a in sys.argv))\n")


def test_model_release_deprecate_end_to_end_for_pm(env, upload):
    _fake_deprecate(env)
    r = run(env, "model-release", "deprecate", "janus0", "0.1.0", TRILLIUM_RUN_CALLER="pm #495",
            MODEL_RELEASE_GIRDER_KEY=FAKE_KEY)
    assert r.returncode == 0, r.stderr
    assert "deprecating ['deprecate', 'janus0', '0.1.0', '--api-key-file', '{}', '--api-url', " \
           "'https://janus.example/api/v1']".format(upload["key"]) in r.stdout
    assert "key in env: False" in r.stdout and "key in argv: False" in r.stdout
    rec = log_lines(env)[-1]
    assert rec["argv"] == ["model-release", "deprecate", "janus0", "0.1.0"] and rec["exit"] == 0
    assert rec["caller"] == "pm #495"
    _assert_no_key(env, r)


@pytest.mark.parametrize("problem", ["mode", "symlink", "missing"])
def test_model_release_deprecate_checks_the_key_file(env, upload, problem):
    _fake_deprecate(env)
    key = upload["key"]
    if problem == "mode":
        key.chmod(0o644)
    elif problem == "symlink":
        real = key.with_name("real.key")
        key.rename(real)
        key.symlink_to(real)
    else:
        key.unlink()
    r = run(env, "model-release", "deprecate", "janus0", "0.1.0", TRILLIUM_RUN_CALLER="pm #495")
    assert r.returncode == 2 and "trillium-run: REFUSE: the key file" in r.stderr + r.stdout
    assert "deprecating" not in r.stdout


def test_model_release_deprecate_passes_the_tools_exit_code_through(env, upload):
    tool = env["scratch"] / "asclepius/repo/tools/model-release"
    tool.mkdir(parents=True)
    (tool / "model-release").write_text("import sys\nprint('newest, refused')\nsys.exit(2)\n")
    r = run(env, "model-release", "deprecate", "janus0", "0.1.1", TRILLIUM_RUN_CALLER="pm #495")
    assert r.returncode == 2 and "newest, refused" in r.stdout


# ---- a stale control socket and an orphan master (#492) ----

@pytest.fixture
def sock(login):
    """A short socket path (AF_UNIX paths are limited to ~104 bytes) that ssh -G names."""
    import tempfile
    d = Path(tempfile.mkdtemp(prefix="tl"))
    path = d / "cm-0e27"
    yield dict(login, sock=path, env=dict(login["env"], FAKE_CONTROL_PATH=str(path)))
    shutil.rmtree(d, ignore_errors=True)


def _stale(path):
    """A socket file left by a master that died: bound, then closed, so a connect is refused."""
    import socket
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(str(path))
    s.close()


def test_status_reports_a_stale_socket(sock):
    _stale(sock["sock"])
    r = tl(sock, "--status")
    assert r.returncode == 3 and r.stdout.startswith("Down (stale socket from "), r.stdout
    assert sock["sock"].exists()                       # --status only reports it


def test_push_clears_a_stale_socket_and_opens(sock):
    _stale(sock["sock"])
    other = sock["sock"].with_name("known_hosts")
    other.write_text("keep me\n")
    exit3(sock)
    r = tl(sock, "--push")
    assert r.returncode == 0 and "connected" in r.stdout, r.stdout + r.stderr
    assert "removed a stale control socket from " in r.stderr
    assert not sock["sock"].exists() and other.read_text() == "keep me\n"
    assert len(pushes(sock)) == 1
    mlog = (sock["state"] / "master.log").read_text()
    assert re.search(r"trillium-login: removed a stale control socket from \d{4}-", mlog)
    assert any(rec.get("login") == "cleared" for rec in log_lines(sock))


def test_manual_login_clears_a_stale_socket(sock):
    _stale(sock["sock"])
    r = tl(sock)
    assert r.returncode == 0 and "removed a stale control socket" in r.stderr
    assert not sock["sock"].exists()


def test_live_master_socket_is_left_alone(sock):
    import socket
    _stale(sock["sock"])
    sock["master"].write_text("4242")                  # -O check answers: the master is alive
    sock["state"].mkdir(parents=True, exist_ok=True)   # a fresh exit 3, as trillium-run logs it
    tr_log = sock["state"] / "log.jsonl"
    tr_log.write_text(json.dumps({"time": __import__("datetime").datetime.now().astimezone()
                                  .isoformat(), "argv": ["squeue"], "exit": 3}) + "\n")
    assert tl(sock, "--push").returncode == 0 and sock["sock"].exists() and not pushes(sock)
    assert tl(sock).returncode == 0 and sock["sock"].exists()
    sock["master"].unlink()
    sock["sock"].unlink()
    # -O check fails but something still listens on the socket: not stale, never removed.
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(sock["sock"]))
    listener.listen(1)
    try:
        assert tl(sock, "--status").stdout.startswith("Down: ")
        exit3(sock)
        assert tl(sock, "--push").returncode == 0
    finally:
        listener.close()
    assert sock["sock"].exists()


def test_a_regular_file_or_link_at_the_path_is_never_removed(sock):
    sock["sock"].write_text("not a socket\n")
    exit3(sock)
    tl(sock, "--push")
    assert sock["sock"].read_text() == "not a socket\n"


def _fake_proc(sock, tmp_path, argvs):
    """Real sleeping processes, with the argv each is given in a fake /proc."""
    proc = tmp_path / "proc"
    procs = []
    for argv in argvs:
        p = subprocess.Popen(["sleep", "300"])
        procs.append(p)
        (proc / str(p.pid)).mkdir(parents=True)
        (proc / str(p.pid) / "cmdline").write_bytes(b"".join(a.encode() + b"\0" for a in argv))
    return proc, procs


def test_orphan_master_is_stopped_and_others_are_not(sock, tmp_path):
    login_mod = _load_login()
    conf = tr.load_config(sock["home"] / ".config/trillium-run/config.toml")
    mlog = sock["state"] / "master.log"
    orphan = login_mod.push_args(conf, mlog)              # a refused --push's ssh, left running
    other = list(orphan)
    other[other.index("ControlPath=~/.ssh/cm-%C")] = "ControlPath=/elsewhere"
    proc, (p_orphan, p_other) = _fake_proc(sock, tmp_path, [orphan, other])
    try:
        exit3(sock)
        r = tl(sock, "--push", TRILLIUM_LOGIN_PROC=str(proc))
        assert r.returncode == 0, r.stdout + r.stderr
        assert "stopped an orphan ssh master, pid {}".format(p_orphan.pid) in r.stderr
        assert p_orphan.wait(timeout=5) == -15
        assert p_other.poll() is None                     # not ours: left alone
    finally:
        for p in (p_orphan, p_other):
            p.kill()
            p.wait()


def test_recorded_master_pid_is_stopped_only_without_a_socket(sock, tmp_path):
    argv = ["ssh", "-fNM", "-o", "ControlPath=~/.ssh/cm-%C", "trillium"]   # not an exact match
    proc, (p,) = _fake_proc(sock, tmp_path, [argv])
    sock["state"].mkdir(parents=True, exist_ok=True)
    (sock["state"] / "master.json").write_text(json.dumps({"pid": p.pid, "since": 0}))
    try:
        sock["sock"].write_text("x")                      # something at the path: nothing stopped
        exit3(sock)
        r = tl(sock, "--push", TRILLIUM_LOGIN_PROC=str(proc))
        assert r.returncode == 0 and "orphan" not in r.stderr and p.poll() is None
        tl(sock, "--stop")
        sock["sock"].unlink()
        (sock["state"] / "master.json").write_text(json.dumps({"pid": p.pid, "since": 0}))
        exit3(sock)
        r = tl(sock, "--push", TRILLIUM_LOGIN_PROC=str(proc))
        assert r.returncode == 0 and "orphan" in r.stderr, r.stdout + r.stderr
        assert p.wait(timeout=5) == -15
    finally:
        p.kill()
        p.wait()
