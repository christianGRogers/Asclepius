"""The *SegQueue14 on janus* workflow's argument checks (D43, #286; #293).

Runs the workflow's own "Which step" script with bash, as Actions would, so what
reaches the shell on janus is checked here and not only by reading the YAML.
"""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/segqueue14-janus.yml"

pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="no bash")


def _script():
    wf = yaml.safe_load(WORKFLOW.read_text())
    steps = wf["jobs"]["run"]["steps"]
    return next(s for s in steps if s.get("id") == "cmd")["run"]


def _which(tmp_path, command, args=""):
    out, summary = tmp_path / "out", tmp_path / "summary"
    out.write_text("")
    done = subprocess.run(
        ["bash", "-c", _script()], capture_output=True, text=True, timeout=30,
        env={"PATH": "/usr/bin:/bin", "INPUT": command, "ARGS": args,
             "GITHUB_OUTPUT": str(out), "GITHUB_STEP_SUMMARY": str(summary)})
    cmd = None
    for line in out.read_text().splitlines():
        if line.startswith("cmd="):
            cmd = line[4:]
    return done.returncode, cmd, done.stdout + done.stderr


@pytest.mark.parametrize("command,args,expected", [
    ("benchmark-seed", "", "benchmark-seed"),
    ("benchmark-seed --apply", "", "benchmark-seed --apply"),
    ("benchmark-seed", "--from-girder=user/christian/Public",
     "benchmark-seed --from-girder=user/christian/Public"),
    ("benchmark-seed --apply",
     "--from-girder=user/christian/Public --from-girder-file=ImageCAS__0855_seg.nii.gz",
     "benchmark-seed --from-girder=user/christian/Public "
     "--from-girder-file=ImageCAS__0855_seg.nii.gz --apply"),
    ("benchmark-create", "--imagecas-id=1", "benchmark-create --imagecas-id=1"),
    ("benchmark-create --apply", "--imagecas-id=1 --replace",
     "benchmark-create --imagecas-id=1 --replace --apply"),
    ("benchmark-assign --apply", "--exclude=a,b --retest",
     "benchmark-assign --exclude=a,b --retest --apply"),
    ("quality-report", "", "quality-report"),
    ("quality-report", "--limit=0", "quality-report --limit=0"),
    ("quality-report", "--limit=500", "quality-report --limit=500"),
    ("quality-report", "--exclude=christian", "quality-report --exclude=christian"),
    ("quality-report", "--exclude=a.b,c_d,e-1", "quality-report --exclude=a.b,c_d,e-1"),
    ("quality-report", "--limit=5 --exclude=a,b", "quality-report --limit=5 --exclude=a,b"),
    ("quality-report", "--exclude=a,b --limit=5", "quality-report --exclude=a,b --limit=5"),
    ("readers-report", "", "readers-report"),
    ("readers-report", "--min=3", "readers-report --min=3"),
    ("readers-report", "--min=10", "readers-report --min=10"),
    # #334: no args; --apply from the step only.
    ("rescore-extended", "", "rescore-extended"),
    ("rescore-extended --apply", "", "rescore-extended --apply"),
    ("revisions-check", "", "revisions-check"),
    # #315: one login and one date, in either order; --apply from the step only.
    ("reopen", "--login=ryoplacv --submitted-before=2026-11-09",
     "reopen --login=ryoplacv --submitted-before=2026-11-09"),
    ("reopen --apply", "--submitted-before=2026-11-09 --login=ryoplacv",
     "reopen --submitted-before=2026-11-09 --login=ryoplacv --apply"),
    # D48: exactly one login; --apply from the step only.
    ("restore-reopened", "--login=ryoplacv", "restore-reopened --login=ryoplacv"),
    ("restore-reopened --apply", "--login=ryoplacv",
     "restore-reopened --login=ryoplacv --apply"),
    # Bradensbay branding: no args; --apply from the step only.
    ("branding", "", "branding"),
    ("branding --apply", "", "branding --apply"),
    # Girder's minimum upload chunk size to 0: no args; --apply from the step only.
    ("upload-chunks", "", "upload-chunks"),
    ("upload-chunks --apply", "", "upload-chunks --apply"),
    # D66: the Inference Engine plugin's rollback switch; no args.
    ("inference-off", "", "inference-off"),
])
def test_accepted(tmp_path, command, args, expected):
    code, cmd, log = _which(tmp_path, command, args)
    assert code == 0, log
    assert cmd == expected


@pytest.mark.parametrize("command,args,why", [
    ("benchmark-seed", "--from-girder=user/x;rm -rf ~", "only Girder paths"),
    ("benchmark-seed", "--from-girder='user/x'", "only Girder paths"),
    ("benchmark-seed", "--from-girder=user/$(id)", "only Girder paths"),
    ("benchmark-seed", "--from-girder=user/x/*", "only Girder paths"),
    ("benchmark-seed", "--from-girder=user/x --apply", "is not --from-girder"),
    ("benchmark-seed", "--seed-file=/etc/passwd", "is not --from-girder"),
    ("benchmark-seed", "--from-girder=", "is not --from-girder"),
    ("benchmark-seed", "--from-girder=user/../x", "'..'"),
    ("benchmark-seed", "--from-girder-file=x.nii.gz", "need --from-girder"),
    ("benchmark-create", "--from-girder=x", "is not --imagecas-id"),
    ("benchmark-create", "--imagecas-id=1;id", "may hold only --imagecas-id"),
    ("benchmark-create", "--imagecas-id=*", "may hold only --imagecas-id"),
    ("benchmark-create", "--imagecas-id=1x", "takes 1 to 4 digits"),
    ("benchmark-create", "--imagecas-id=00001", "takes 1 to 4 digits"),
    ("benchmark-create", "--imagecas-id=", "takes 1 to 4 digits"),
    ("benchmark-create", "--imagecas-id=$(id)", "may hold only --imagecas-id"),
    ("benchmark-create", "--replace", "need --imagecas-id"),
    ("benchmark-status", "--imagecas-id=1", "only benchmark-assign, benchmark-seed,"),
    ("quality-report --apply", "", "unknown step"),
    ("quality-report", "--limit=5 --json", "only --limit="),
    ("quality-report", "--limit=1;id", "only --limit="),
    ("quality-report", "--limit=$(id)", "only --limit="),
    ("quality-report", "--limit=", "only --limit="),
    ("quality-report", "--limit=123456", "only --limit="),
    ("quality-report", "--apply", "only --limit="),
    ("quality-report", "--exclude=", "only --limit="),
    ("quality-report", "--exclude=a,", "only --limit="),
    ("quality-report", "--exclude=,a", "only --limit="),
    ("quality-report", "--exclude=a,,b", "only --limit="),
    ("quality-report", "--exclude=Anna", "only --limit="),
    ("quality-report", "--exclude=a;id", "only --limit="),
    ("quality-report", "--exclude=$(id)", "only --limit="),
    ("quality-report", "--exclude=a b", "only --limit="),
    ("quality-report", "--exclude=a --exclude=b", "only --limit="),
    ("quality-report", "--limit=1 --limit=2", "only --limit="),
    ("quality-report", "--limit=1 --exclude=a --json", "only --limit="),
    ("quality-report", "--exclude=a --apply", "only --limit="),
    ("readers-report --apply", "", "unknown step"),
    ("readers-report", "--min=", "only --min="),
    ("readers-report", "--min=123", "only --min="),
    ("readers-report", "--min=-1", "only --min="),
    ("readers-report", "--min=3 --json", "only --min="),
    ("readers-report", "--min=3 --min=4", "only --min="),
    ("readers-report", "--min=3;id", "only --min="),
    ("readers-report", "--min=$(id)", "only --min="),
    ("readers-report", "--limit=5", "only --min="),
    ("readers-report", "--exclude=a", "only --min="),
    ("readers-report", " --min=3", "only --min="),
    ("rescore-extended", "--apply", "only benchmark-assign, benchmark-seed,"),
    ("rescore-extended", "--dry-run", "only benchmark-assign, benchmark-seed,"),
    ("rescore-extended --apply", "--apply", "only benchmark-assign, benchmark-seed,"),
    ("rescore-extended --apply", "--once", "only benchmark-assign, benchmark-seed,"),
    ("rescore-extended", "x;id", "only benchmark-assign, benchmark-seed,"),
    ("rescore-extended --dry-run", "", "unknown step"),
    ("rescore-extended  --apply", "", "unknown step"),
    ("revisions-check", "--json", "only benchmark-assign, benchmark-seed,"),
    ("revisions-check", "$(id)", "only benchmark-assign, benchmark-seed,"),
    ("revisions-check --apply", "", "unknown step"),
    ("benchmark-assign", "--exclude=a/b", "only logins"),
    ("benchmark-assign", "--from-girder=x", "is not --exclude"),
    ("benchmark-assign", "", "needs args"),
    ("reopen", "", "reopen needs args"),
    ("reopen --apply", "", "reopen needs args"),
    ("reopen", "--login=ryoplacv", "exactly --login="),
    ("reopen", "--submitted-before=2026-11-09", "exactly --login="),
    ("reopen", "--login=a,b --submitted-before=2026-11-09", "exactly --login="),
    ("reopen", "--login=a --login=b --submitted-before=2026-11-09", "exactly --login="),
    ("reopen", "--login=Anna --submitted-before=2026-11-09", "exactly --login="),
    ("reopen", "--login=$(id) --submitted-before=2026-11-09", "exactly --login="),
    ("reopen", "--login=a;id --submitted-before=2026-11-09", "exactly --login="),
    ("reopen", "--login=a --submitted-before=2026-11-9", "exactly --login="),
    ("reopen", "--login=a --submitted-before=11/09/2026", "exactly --login="),
    ("reopen", "--login=a --submitted-before=2026-11-09 --apply", "exactly --login="),
    ("reopen", "--login=a  --submitted-before=2026-11-09", "exactly --login="),
    ("reopen --dry-run", "--login=a --submitted-before=2026-11-09", "unknown step"),
    ("restore-reopened", "", "restore-reopened needs args"),
    ("restore-reopened --apply", "", "restore-reopened needs args"),
    ("restore-reopened", "--login=a,b", "exactly --login="),
    ("restore-reopened", "--login=a --login=b", "exactly --login="),
    ("restore-reopened", "--login=Anna", "exactly --login="),
    ("restore-reopened", "--login=$(id)", "exactly --login="),
    ("restore-reopened", "--login=a;id", "exactly --login="),
    ("restore-reopened", "--login=a --apply", "exactly --login="),
    ("restore-reopened", "--login=a --submitted-before=2026-11-09", "exactly --login="),
    ("restore-reopened --dry-run", "--login=a", "unknown step"),
    ("branding", "--apply", "only benchmark-assign, benchmark-seed,"),
    ("branding --apply", "--apply", "only benchmark-assign, benchmark-seed,"),
    ("branding", "--restore={}", "only benchmark-assign, benchmark-seed,"),
    ("branding", "--brand=Other", "only benchmark-assign, benchmark-seed,"),
    ("branding", "x;id", "only benchmark-assign, benchmark-seed,"),
    ("branding", "$(id)", "only benchmark-assign, benchmark-seed,"),
    ("branding --restore", "", "unknown step"),
    ("branding --dry-run", "", "unknown step"),
    ("branding  --apply", "", "unknown step"),
    ("branding --apply;id", "", "unknown step"),
    ("upload-chunks", "--apply", "only benchmark-assign, benchmark-seed,"),
    ("upload-chunks", "--restore={}", "only benchmark-assign, benchmark-seed,"),
    ("upload-chunks", "$(id)", "only benchmark-assign, benchmark-seed,"),
    ("upload-chunks --restore", "", "unknown step"),
    ("upload-chunks  --apply", "", "unknown step"),
    ("upload-chunks --apply;id", "", "unknown step"),
    ("Branding", "", "unknown step"),
    ("inference-off", "--apply", "only benchmark-assign, benchmark-seed,"),
    ("inference-off", "$(id)", "only benchmark-assign, benchmark-seed,"),
    ("inference-off --apply", "", "unknown step"),
    ("inference-on", "", "unknown step"),
])
def test_refused(tmp_path, command, args, why):
    code, cmd, log = _which(tmp_path, command, args)
    assert code != 0 and cmd is None
    assert why in log, log


# --- Janus through the gateway (2026-11-20; deploy/janus-ssh.sh) --------------------
# The full wiring and the helper are tested in tests/test_janus_ssh.py, and end to end
# against two real sshd in tests/test_janus_ssh_e2e.py.

def _step_named(name):
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["run"]["steps"]
    return next(s for s in steps if s.get("name", "").startswith(name))


def test_the_step_runs_through_the_gateway():
    run = _step_named("Run the step on janus")["run"]
    assert "bash deploy/janus-ssh.sh run" in run
    assert "printf '%s\\n' \"$SSHPASS\" | bash deploy/janus-ssh.sh run" in run
    assert "sudo -S -p ''" in run and "base64 -d | bash" in run
    assert "sshpass" not in run and "ssh-keyscan" not in run


def test_both_hops_are_pinned_before_any_step():
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["run"]["steps"]
    names = [s.get("name", "") for s in steps]
    trust = names.index("Trust the host keys (gateway, then janus)")
    assert trust < names.index("Run the step on janus")
    assert trust < names.index("Run the backup step")
    env = _step_named("Trust the host keys")["env"]
    for secret in ("GATEWAY_HOST", "GATEWAY_PORT", "MAIN_SERVER_LAN", "SSH_KNOWN_HOSTS",
                   "SSH_KNOWN_HOSTS_GATEWAY"):
        assert f"secrets.{secret} }}}}" in " ".join(env.values())


def test_header_lists_the_gateway_secrets():
    head = WORKFLOW.read_text().split("\nname:")[0]
    for secret in ("GATEWAY_PORT", "MAIN_SERVER_LAN", "GATEWAY_HOST", "SSH_KNOWN_HOSTS_GATEWAY"):
        assert secret in head


# --- The Inference Engine plugin (D66, #445) ----------------------------------------

SCRIPT = WORKFLOW.parents[2] / "deploy" / "segqueue14-deploy.sh"


def _body(text, name):
    body = text[text.index(f"\n{name}() {{"):]
    return body[:body.index("\n}\n")]


def test_workflow_offers_inference_off():
    wf = yaml.safe_load(WORKFLOW.read_text())
    on = wf.get("on", wf.get(True))
    options = on["workflow_dispatch"]["inputs"]["command"]["options"]
    assert "inference-off" in options
    assert "inference-off" in WORKFLOW.read_text().split("\nname:")[0]


def test_deploy_script_dispatches_inference_off():
    import re

    text = SCRIPT.read_text()
    assert re.search(r'^\s+inference-off\) shift; inference_off "\$@" ;;$', text, re.M)
    body = _body(text, "inference_off")
    assert "pip uninstall -q -y girder-inference" in body
    assert "restart_girder" in body
    assert "inference/project" in body and "segqueue14/project" in body
    # The usage text (printed for an unknown step) reaches the new step.
    usage = int(re.search(r"\*\) sed -n '2,(\d+)p'", text).group(1))
    assert "inference-off" in "\n".join(text.splitlines()[1:usage])


def test_install_installs_inference_after_segqueue14_and_checks_it_last():
    body = _body(SCRIPT.read_text(), "install")
    root = body.index('pip install -q --no-deps "$SRC"')
    sq14 = body.index('"$SRC/server/girder_segqueue14[scoring]"')
    inf = body.index('"$SRC/server/girder_inference"')
    assert root < sq14 < inf
    assert "import girder_inference, inference_bundle" in body
    # SegQueue14's failure is reported first; inference's names the way to turn it off.
    assert body.index("SegQueue14 did not load") < body.index("code_of inference/project")
    assert "SegQueue14 is fine" in body
    assert "INFERENCE_DISABLE" in body and "inference-off" in body


def test_status_and_diagnose_cover_inference():
    text = SCRIPT.read_text()
    assert "inference/project" in _body(text, "status")
    why = _body(text, "why_not_loaded")
    assert "segqueue14|inference|Traceback" in why
    assert "INFERENCE_STRICT=1" in why and "INFERENCE_DISABLE" in why
