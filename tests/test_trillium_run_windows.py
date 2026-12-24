"""tools/trillium-run/windows/trillium-run.cmd on real cmd.exe (D65, #439, #440 review).

Windows only: CI's trillium-run-windows job runs it. A fake wsl.exe, compiled here with
PowerShell's Add-Type, records the argv and env it was started with. Each case is a command line as
a caller types it into cmd; the shim must hand wsl.exe the arguments as text, so nothing after an &
or | ever runs, % and ! are never expanded, and a caret stays a caret.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe is Windows only")

SHIM = Path(__file__).resolve().parents[1] / "tools/trillium-run/windows/trillium-run.cmd"
FAKE_WSL_CS = r"""
using System; using System.IO; using System.Text;
public static class FakeWsl {
    public static int Main(string[] args) {
        var sb = new StringBuilder();
        foreach (var a in args) sb.Append("ARG\t").Append(a).Append("\n");
        sb.Append("WSLENV\t").Append(Environment.GetEnvironmentVariable("WSLENV")).Append("\n");
        sb.Append("CALLER\t").Append(Environment.GetEnvironmentVariable("TRILLIUM_RUN_CALLER"))
          .Append("\n");
        File.WriteAllText(Environment.GetEnvironmentVariable("FAKE_WSL_LOG"), sb.ToString());
        var code = Environment.GetEnvironmentVariable("FAKE_WSL_EXIT");
        return string.IsNullOrEmpty(code) ? 0 : int.Parse(code);
    }
}
"""


@pytest.fixture(scope="module")
def fake_wsl(tmp_path_factory):
    d = tmp_path_factory.mktemp("wslbin")
    (d / "fake.cs").write_text(FAKE_WSL_CS)
    ps = ("Add-Type -TypeDefinition (Get-Content -Raw $env:FAKE_CS) -Language CSharp "
          "-OutputAssembly $env:FAKE_OUT -OutputType ConsoleApplication")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], check=True,
                   env=dict(os.environ, FAKE_CS=str(d / "fake.cs"), FAKE_OUT=str(d / "wsl.exe")))
    assert (d / "wsl.exe").is_file()
    return d


def run_cmd(fake_wsl, tmp_path, tail, shim=SHIM, **extra):
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    log = tmp_path / "wsl.log"
    env = dict(os.environ, PATH="{};{}".format(fake_wsl, os.environ["PATH"]),
               FAKE_WSL_LOG=str(log), TRILLIUM_RUN_CALLER="pytest")
    env.pop("WSLENV", None)
    env.pop("TRILLIUM_WSL_DISTRO", None)
    env.update(extra)
    # A string, not a list: CreateProcess gets exactly this command line, as if typed into cmd.
    line = 'cmd.exe /d /s /c ""{}" {}"'.format(shim, tail)
    r = subprocess.run(line, env=env, cwd=work, capture_output=True, text=True)
    rec = {"argv": [], "WSLENV": None, "CALLER": None}
    if log.exists():
        for x in log.read_text().splitlines():
            k, _, v = x.partition("\t")
            if k == "ARG":
                rec["argv"].append(v)
            else:
                rec[k] = v
    assert not list(work.iterdir()), "something the arguments named ran"
    assert "PWNED" not in r.stdout + r.stderr
    return r, rec


CASES = [
    ("squeue", ["squeue"]),
    ("", []),
    ('"two words" x', ["two words", "x"]),
    ('"a&echo PWNED>pwned.txt"', ["a&echo PWNED>pwned.txt"]),
    # Caret-escaped, these reach the shim as a bare a&echo ...: a plain `wsl.exe ... %*` runs echo.
    ("a^&echo^ PWNED^>pwned.txt", ["a&echo", "PWNED>pwned.txt"]),
    ("a^|echo^ PWNED", ["a|echo", "PWNED"]),
    ('"x"^&echo^ PWNED', ["x&echo", "PWNED"]),
    ("a^&^&echo^ PWNED", ["a&&echo", "PWNED"]),
    ('"x|y" "p&q" "<in" ">out"', ["x|y", "p&q", "<in", ">out"]),
    ('"100%"', ["100%"]),
    ("^%OS^%", ["%OS%"]),
    ("!OS!", ["!OS!"]),
    ("a^^b", ["a^b"]),
    ('"a^b"', ["a^b"]),
    ('"it\'s"', ["it's"]),
    ('"a\\"b"', ['a"b']),
]


@pytest.mark.parametrize("tail,argv", CASES)
def test_arguments_reach_wsl_as_text(fake_wsl, tmp_path, tail, argv):
    r, rec = run_cmd(fake_wsl, tmp_path, tail)
    assert r.returncode == 0, r.stdout + r.stderr
    assert rec["argv"] == ["-d", "Ubuntu", "-e", "trillium-run"] + argv


def test_exit_code_and_caller_pass_through(fake_wsl, tmp_path):
    r, rec = run_cmd(fake_wsl, tmp_path, "janus1l status", FAKE_WSL_EXIT="7",
                     TRILLIUM_RUN_CALLER="swe #439 & echo PWNED", WSLENV="FOO/p")
    assert r.returncode == 7
    assert rec["CALLER"] == "swe #439 & echo PWNED"
    assert rec["WSLENV"] == "FOO/p:TRILLIUM_RUN_CALLER/u"


@pytest.mark.parametrize("mode", ["push", "status"])
@pytest.mark.parametrize("tail", ["", "--stop", "^& echo PWNED^>pwned.txt",
                                  '"a&echo PWNED>pwned.txt"'])
def test_login_shims_ignore_every_argument(fake_wsl, tmp_path, mode, tail):
    shim = SHIM.with_name("trillium-login-{}.cmd".format(mode))
    r, rec = run_cmd(fake_wsl, tmp_path, tail, shim=shim, FAKE_WSL_EXIT="4",
                     TRILLIUM_RUN_CALLER="pm #439 & echo PWNED", WSLENV="FOO/p")
    assert r.returncode == 4
    assert rec["argv"] == ["-d", "Ubuntu", "-e", "trillium-login", "--" + mode]
    assert rec["CALLER"] == "pm #439 & echo PWNED"
    assert rec["WSLENV"] == "FOO/p:TRILLIUM_RUN_CALLER/u"


SHIMS = {"run": (SHIM, "squeue", ["-e", "trillium-run", "squeue"]),
         "push": (SHIM.with_name("trillium-login-push.cmd"), "",
                  ["-e", "trillium-login", "--push"]),
         "status": (SHIM.with_name("trillium-login-status.cmd"), "",
                    ["-e", "trillium-login", "--status"])}


@pytest.mark.parametrize("which", sorted(SHIMS))
@pytest.mark.parametrize("distro", ["Ubuntu-24.04", "my_distro.2", ""])
def test_wsl_distribution_from_env(fake_wsl, tmp_path, which, distro):
    shim, tail, rest = SHIMS[which]
    r, rec = run_cmd(fake_wsl, tmp_path, tail, shim=shim, TRILLIUM_WSL_DISTRO=distro)
    assert r.returncode == 0, r.stdout + r.stderr
    assert rec["argv"] == ["-d", distro or "Ubuntu"] + rest


@pytest.mark.parametrize("which", sorted(SHIMS))
@pytest.mark.parametrize("distro", [
    "Ubuntu&echo PWNED>pwned.txt", 'Ubuntu" -e bash -c "echo PWNED', "a b", "!OS!", "%OS%",
    "Ub^untu", "x" * 65, "Ubuntu|echo PWNED"])
def test_bad_wsl_distribution_is_refused(fake_wsl, tmp_path, which, distro):
    shim, tail, _ = SHIMS[which]
    r, rec = run_cmd(fake_wsl, tmp_path, tail, shim=shim, TRILLIUM_WSL_DISTRO=distro)
    assert r.returncode == 2 and "TRILLIUM_WSL_DISTRO" in r.stderr
    assert rec["argv"] == []                                 # wsl.exe never started
