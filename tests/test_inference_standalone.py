"""The Inference Engine's own Python 3.12 for Slicer 5.8 (D74, #476): ``standalone.py``.

Interpreter selection, the pins and their sha256 check, the folder layout, the tar check,
resume and idempotence, Remove, and the worker's cleaned environment. No network (the
download is faked) except ``test_the_pins_match_the_release_checksums``, which skips when
GitHub is unreachable. Nothing downloaded or unpacked here is ever run: the venv step's
commands go to a fake.
"""

import hashlib
import io
import os
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path

import pytest

_MODULE = Path(__file__).resolve().parents[1] / "slicer" / "InferenceEngine"
if str(_MODULE) not in sys.path:
    sys.path.insert(0, str(_MODULE))

from InferenceEngineLib import runner, standalone  # noqa: E402

KEY = "linux-x86_64"


# ------------------------------------------------------------------ which Python


@pytest.mark.parametrize("version,needs", [((3, 9, 10), True), ((3, 9), True),
                                           ((3, 10), False), ((3, 12, 4), False)])
def test_only_a_python_older_than_310_needs_the_modules_own(version, needs):
    assert standalone.needsStandalone(version) is needs


def test_this_python_is_checked_by_default():
    assert standalone.needsStandalone() == (sys.version_info[:2] < (3, 10))


@pytest.mark.parametrize("version,rosetta,want", [
    ((3, 9, 10), False, True),     # Slicer 5.8
    ((3, 12, 10), False, False),   # Slicer 5.12 native: its own Python, as before
    ((3, 12, 10), True, True),     # Slicer 5.12 (x86_64) on Apple silicon: torch 2.2 only
])
def test_which_slicers_run_models_in_the_modules_own_python(version, rosetta, want):
    assert standalone.wanted(version, rosetta=lambda: rosetta) is want


def test_the_set_up_text_says_why_this_slicer_needs_it():
    assert standalone.whyText((3, 9, 10)) == "this Slicer's Python is too old for nnU-Net"
    rosetta = standalone.whyText((3, 12, 10))
    assert "Apple-silicon Mac" in rosetta and "too old for nnU-Net" not in rosetta


def test_an_intel_mac_is_told_plainly_that_models_cannot_run():
    """PyTorch stopped at 2.2 for Intel Macs; the worker needs 2.4 to load a model safely."""
    assert standalone.intelMac("darwin", "macos-x86_64")
    assert not standalone.intelMac("darwin", "macos-arm64")   # Rosetta lands here
    assert not standalone.intelMac("linux", "linux-x86_64")
    text = standalone.INTEL_MAC_TEXT
    assert "Intel processor" in text and "2.4 or newer" in text and "Apple silicon" in text


@pytest.mark.parametrize("plat,machine,rosetta,key", [
    ("linux", "x86_64", False, "linux-x86_64"),
    ("linux", "aarch64", False, None),          # no pin: the module offers none
    ("win32", "AMD64", False, "windows-x86_64"),
    ("win32", "ARM64", False, None),
    ("darwin", "arm64", False, "macos-arm64"),
    ("darwin", "x86_64", False, "macos-x86_64"),
    # Slicer 5.8 is x86_64 only; under Rosetta on Apple silicon the worker runs native.
    ("darwin", "x86_64", True, "macos-arm64"),
    ("freebsd13", "amd64", False, None),
])
def test_the_platform_key(plat, machine, rosetta, key):
    assert standalone.platformKey(plat, machine, rosetta=lambda: rosetta) == key


def test_every_supported_platform_is_pinned_by_release_and_sha256():
    assert set(standalone.PINS) == {"windows-x86_64", "macos-arm64", "macos-x86_64",
                                    "linux-x86_64"}
    assert standalone.PYTHON_VERSION.startswith("3.12.")
    for key in standalone.PINS:
        pin = standalone.pinFor(key)
        assert len(pin.sha256) == 64 and int(pin.sha256, 16) >= 0
        assert pin.filename == "cpython-{}+{}-{}-install_only_stripped.tar.gz".format(
            standalone.PYTHON_VERSION, standalone.PBS_RELEASE, pin.triple)
        assert pin.url.startswith("https://github.com/astral-sh/python-build-standalone/"
                                  "releases/download/{}/".format(standalone.PBS_RELEASE))
        assert "+" not in pin.url.rsplit("/", 1)[1]  # escaped as %2B
    assert standalone.pinFor("linux-arm64") is None


def test_the_folder_layout(tmp_path):
    lin = standalone.Layout(str(tmp_path), standalone.pinFor("linux-x86_64"))
    assert lin.downloads == str(tmp_path / "downloads")
    assert lin.archive == str(tmp_path / "downloads" / lin.pin.filename)
    assert lin.partial == lin.archive + ".part"
    assert lin.pythonDir == str(tmp_path / "python")
    assert lin.basePython() == str(tmp_path / "python" / "bin" / "python3")
    assert lin.venvPython() == str(tmp_path / "venv" / "bin" / "python")
    win = standalone.Layout(str(tmp_path), standalone.pinFor("windows-x86_64"))
    assert win.basePython() == os.path.join(str(tmp_path), "python", "python.exe")
    assert win.venvPython() == os.path.join(str(tmp_path), "venv", "Scripts", "python.exe")
    assert standalone.defaultRoot("/c") == os.path.join("/c", "InferenceEngine", "python")


def test_the_worker_environment_drops_slicers_python_and_library_paths():
    env = {"PYTHONHOME": "/slicer/lib/Python", "PYTHONPATH": "/slicer/lib/site",
           "LD_LIBRARY_PATH": "/slicer/lib", "DYLD_LIBRARY_PATH": "/slicer/lib",
           "DYLD_FRAMEWORK_PATH": "/slicer/fw", "VIRTUAL_ENV": "/x", "PATH": "/bin",
           "HOME": "/home/a"}
    out = standalone.workerEnv(env)
    for key in ("PYTHONHOME", "PYTHONPATH", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH",
                "DYLD_FRAMEWORK_PATH", "VIRTUAL_ENV"):
        assert key not in out, key
    assert out["PATH"] == "/bin" and out["HOME"] == "/home/a"
    assert out["PYTHONNOUSERSITE"] == "1"
    assert "PYTHONHOME" in env  # the caller's mapping is not changed


def test_the_worker_runs_with_that_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONHOME", "/slicer/lib/Python")
    req = runner.RunRequest(inputPath="in.nii.gz", outputDir=str(tmp_path),
                            pythonExe="/venv/bin/python", isolatedPython=True)
    env = runner.Runner().buildEnv(req)
    assert "PYTHONHOME" not in env and env["PYTHONUNBUFFERED"] == "1"
    assert runner.Runner().buildCommand(req)[0] == "/venv/bin/python"
    # Slicer 5.12 (Python 3.10+): nothing changes.
    plain = runner.RunRequest(inputPath="in.nii.gz", outputDir=str(tmp_path))
    assert runner.Runner().buildEnv(plain)["PYTHONHOME"] == "/slicer/lib/Python"


# ------------------------------------------------------------------ a fake archive


def _tar(entries):
    """A .tar.gz from ``(name, kind, data_or_target)``; kind "file", "dir", "sym", "hard"
    or "fifo"."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, kind, data in entries:
            info = tarfile.TarInfo(name)
            if kind == "file":
                info.size = len(data)
                info.mode = 0o755
                tar.addfile(info, io.BytesIO(data))
                continue
            info.type = {"dir": tarfile.DIRTYPE, "sym": tarfile.SYMTYPE,
                         "hard": tarfile.LNKTYPE, "fifo": tarfile.FIFOTYPE}[kind]
            if kind == "dir":
                info.mode = 0o755
            if kind in ("sym", "hard"):
                info.linkname = data
            tar.addfile(info)
    return buf.getvalue()


GOOD = [
    ("python", "dir", None),
    ("python/bin", "dir", None),
    ("python/bin/python3.12", "file", b"#!/not/run\n"),
    ("python/bin/python3", "sym", "python3.12"),
    ("python/lib", "dir", None),
    ("python/lib/os.py", "file", b"# stdlib\n"),
]


@pytest.fixture()
def fakePin(monkeypatch):
    """Pin linux-x86_64 to a fake archive; returns its bytes."""
    data = _tar(GOOD)
    triple = standalone.PINS[KEY][0]
    monkeypatch.setitem(standalone.PINS, KEY, (triple, hashlib.sha256(data).hexdigest()))
    return data


class FakeResponse:
    def __init__(self, data, status=200, length=True):
        self._buf = io.BytesIO(data)
        self.status = status
        self.headers = {"Content-Length": str(len(data))} if length else {}

    def read(self, n=-1):
        return self._buf.read(n)

    def getcode(self):
        return self.status

    def close(self):
        pass


def serving(data, calls=None, supportsRange=True):
    def opener(request, timeout):
        rng = request.get_header("Range")
        if calls is not None:
            calls.append(rng)
        if rng and supportsRange:
            start = int(rng.split("=")[1].rstrip("-"))
            if start >= len(data):
                raise urllib.error.HTTPError(request.full_url, 416, "range", {}, None)
            return FakeResponse(data[start:], status=206)
        return FakeResponse(data)
    return opener


class FakeVenv:
    """Stands in for ``python -m venv`` and the venv's version check; runs nothing."""

    def __init__(self, layout, version="3.12"):
        self.layout, self.version, self.calls = layout, version, []

    def __call__(self, args, timeout, env=None):
        self.calls.append((list(args), env))
        if args[1:3] == ["-m", "venv"]:
            exe = self.layout.venvPython()
            os.makedirs(os.path.dirname(exe), exist_ok=True)
            Path(exe).write_text("fake")
            return 0, ""
        return 0, "PYVERSION %s\n" % self.version


def _install(tmp_path, data, **kw):
    layout = standalone.layoutFor(str(tmp_path), KEY)
    venv = kw.pop("venv", None) or FakeVenv(layout)
    opener = kw.pop("opener", None) or serving(data)
    exe = standalone.install(str(tmp_path), key=KEY, opener=opener, runCmd=venv, **kw)
    return exe, layout, venv


# ------------------------------------------------------------------ the steps


def test_install_downloads_checks_unpacks_and_makes_the_venv(tmp_path, fakePin):
    lines = []
    exe, layout, venv = _install(tmp_path, fakePin, log=lines.append)
    assert exe == layout.venvPython() and standalone.readyPython(str(tmp_path), KEY) == exe
    assert (tmp_path / "python" / "bin" / "python3.12").read_bytes() == b"#!/not/run\n"
    assert os.path.islink(tmp_path / "python" / "bin" / "python3")
    assert (tmp_path / "python" / standalone.MARKER).read_text().strip() == layout.pin.filename
    assert (tmp_path / "venv" / standalone.MARKER).read_text().strip() == layout.pin.filename
    assert not os.path.exists(layout.archive) and not os.path.exists(layout.partial)
    assert not os.path.exists(layout.unpacking)
    (make, makeEnv), (check, _env) = venv.calls
    assert make == [layout.basePython(), "-m", "venv", layout.venvDir]
    assert check[0] == layout.venvPython()
    assert "PYTHONHOME" not in makeEnv and makeEnv["PYTHONNOUSERSITE"] == "1"
    assert any("checked" in line for line in lines)


def test_a_second_set_up_does_nothing(tmp_path, fakePin):
    _install(tmp_path, fakePin)
    calls = []
    exe, layout, venv = _install(tmp_path, fakePin, opener=serving(fakePin, calls))
    assert calls == [] and venv.calls == [] and exe == layout.venvPython()


def test_a_cut_download_resumes_where_it_stopped(tmp_path, fakePin):
    layout = standalone.layoutFor(str(tmp_path), KEY)
    os.makedirs(layout.downloads)
    cut = len(fakePin) // 2
    Path(layout.partial).write_bytes(fakePin[:cut])
    calls = []
    _install(tmp_path, fakePin, opener=serving(fakePin, calls))
    assert calls == ["bytes=%d-" % cut]
    assert standalone.readyPython(str(tmp_path), KEY)


def test_a_server_that_ignores_range_restarts_the_file(tmp_path, fakePin):
    layout = standalone.layoutFor(str(tmp_path), KEY)
    os.makedirs(layout.downloads)
    Path(layout.partial).write_bytes(b"garbage" * 10)
    _install(tmp_path, fakePin, opener=serving(fakePin, supportsRange=False))
    assert standalone.readyPython(str(tmp_path), KEY)


def test_a_whole_partial_file_is_not_fetched_again(tmp_path, fakePin):
    layout = standalone.layoutFor(str(tmp_path), KEY)
    os.makedirs(layout.downloads)
    Path(layout.partial).write_bytes(fakePin)
    _install(tmp_path, fakePin)  # the server answers 416
    assert standalone.readyPython(str(tmp_path), KEY)


def test_a_download_that_fails_its_sha256_is_deleted_and_never_unpacked_or_run(
        tmp_path, fakePin):
    tampered = _tar(GOOD + [("python/bin/evil", "file", b"x")])
    layout = standalone.layoutFor(str(tmp_path), KEY)
    venv = FakeVenv(layout)
    with pytest.raises(standalone.StandaloneError) as err:
        _install(tmp_path, fakePin, opener=serving(tampered), venv=venv)
    assert err.value.step == "checksum" and "failed its check" in str(err.value)
    assert not os.path.exists(layout.archive) and not os.path.exists(layout.partial)
    assert not os.path.exists(layout.pythonDir) and not os.path.exists(layout.unpacking)
    assert venv.calls == []
    # Set up again downloads afresh, and this time the file is right.
    _install(tmp_path, fakePin)
    assert standalone.readyPython(str(tmp_path), KEY)


def test_a_network_error_says_so_and_keeps_what_was_downloaded(tmp_path, fakePin):
    def broken(request, timeout):
        raise urllib.error.URLError("no route to host")

    with pytest.raises(standalone.StandaloneError) as err:
        _install(tmp_path, fakePin, opener=broken)
    assert err.value.step == "download" and "no route to host" in str(err.value)


@pytest.mark.parametrize("bad", [
    ("python/../../etc/passwd", "file", b"x"),
    ("/python/abs", "file", b"x"),
    ("other/top", "file", b"x"),
    ("python/bin/out", "sym", "../../../etc"),
    ("python/bin/abs", "sym", "/etc/passwd"),
    ("python/bin/hard", "hard", "elsewhere/file"),
    ("python/dev", "fifo", None),
])
def test_an_archive_with_a_path_out_of_its_folder_is_refused(tmp_path, monkeypatch, bad):
    data = _tar(GOOD + [bad])
    triple = standalone.PINS[KEY][0]
    monkeypatch.setitem(standalone.PINS, KEY, (triple, hashlib.sha256(data).hexdigest()))
    layout = standalone.layoutFor(str(tmp_path), KEY)
    venv = FakeVenv(layout)
    with pytest.raises(standalone.StandaloneError) as err:
        _install(tmp_path, data, venv=venv)
    assert err.value.step == "unpack"
    assert not os.path.exists(layout.pythonDir) and not os.path.exists(layout.unpacking)
    assert venv.calls == [] and not (tmp_path.parent / "etc").exists()


def test_an_interrupted_unpack_is_redone(tmp_path, fakePin):
    layout = standalone.layoutFor(str(tmp_path), KEY)
    os.makedirs(os.path.join(layout.pythonDir, "bin"))
    Path(layout.basePython()).write_text("half")  # no marker: never finished
    os.makedirs(layout.unpacking)
    _install(tmp_path, fakePin)
    assert (tmp_path / "python" / "bin" / "python3.12").exists()
    assert not os.path.exists(layout.unpacking)


def test_a_venv_that_does_not_start_is_not_marked_ready(tmp_path, fakePin):
    layout = standalone.layoutFor(str(tmp_path), KEY)
    with pytest.raises(standalone.StandaloneError) as err:
        _install(tmp_path, fakePin, venv=FakeVenv(layout, version="3.9"))
    assert err.value.step == "venv" and not os.path.exists(layout.venvDir)
    assert layout.unpacked()  # the next Set up only makes the venv again
    calls = []
    _install(tmp_path, fakePin, opener=serving(fakePin, calls))
    assert calls == [] and standalone.readyPython(str(tmp_path), KEY)


def test_another_pin_means_set_up_again(tmp_path, fakePin, monkeypatch):
    _install(tmp_path, fakePin)
    monkeypatch.setattr(standalone, "PBS_RELEASE", "20990101")
    monkeypatch.setattr(standalone.Pin.__init__, "__defaults__", ("20990101", "3.12.99"))
    assert standalone.readyPython(str(tmp_path), KEY) is None


def test_no_python_for_this_computer_is_a_platform_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(standalone, "platformKey", lambda *a, **k: None)
    with pytest.raises(standalone.StandaloneError) as err:
        standalone.install(str(tmp_path))
    assert err.value.step == "platform"


def test_remove_deletes_the_folder(tmp_path, fakePin):
    root = tmp_path / "InferenceEngine" / "python"
    _install(root, fakePin)
    standalone.remove(str(root))
    assert not root.exists() and (tmp_path / "InferenceEngine").exists()
    standalone.remove(str(root))  # nothing there: no error


def test_remove_never_deletes_what_it_did_not_make(tmp_path, fakePin):
    _install(tmp_path, fakePin)
    (tmp_path / "notes.txt").write_text("mine")
    standalone.remove(str(tmp_path))
    assert (tmp_path / "notes.txt").read_text() == "mine"
    assert not (tmp_path / "python").exists() and not (tmp_path / "venv").exists()


def test_the_failure_text_names_the_failure_and_the_fix():
    """D74: the "too old" message stays only as this fallback."""
    text = standalone.failureReason(
        standalone.StandaloneError("Downloading Python failed: timed out.", "download"),
        (3, 9, 10))
    assert "Python is 3.9" in text and "Downloading Python failed: timed out." in text
    assert "press Set up again" in text and "5.12 or newer" in text
    assert ".." not in text and "\u2014" not in text
    plat = standalone.failureReason(standalone.StandaloneError("no pin", "platform"), (3, 9))
    assert "Set up again" not in plat and "5.12 or newer" in plat
    rosetta = standalone.failureReason(
        standalone.StandaloneError("Downloading Python failed: timed out.", "download"),
        (3, 12, 10))
    assert "Apple-silicon Mac" in rosetta and "too old" not in rosetta
    assert "press Set up again" in rosetta


# ------------------------------------------------------------------ the real pins


@pytest.mark.needs_network
def test_the_pins_match_the_release_checksums():
    url = "{}{}/SHA256SUMS".format(standalone.BASE_URL, standalone.PBS_RELEASE)
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            sums = response.read().decode("utf-8")
    except Exception as exc:  # noqa: BLE001
        pytest.skip("GitHub unreachable: %s" % exc)
    listed = {}
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) == 2:
            listed[parts[1]] = parts[0]
    for key in standalone.PINS:
        pin = standalone.pinFor(key)
        assert listed.get(pin.filename) == pin.sha256, pin.filename


# ------------------------------------------------------------------ D75: steps for Set up


def test_install_announces_each_step_and_reports_the_download(tmp_path, fakePin):
    stages, bytesSeen = [], []
    _install(tmp_path, fakePin, stage=stages.append,
             progress=lambda done, total: bytesSeen.append((done, total)))
    assert stages == [standalone.STEP_DOWNLOAD, standalone.STEP_UNPACK, standalone.STEP_VENV]
    assert bytesSeen and bytesSeen[-1] == (len(fakePin), len(fakePin))
    again = []
    _install(tmp_path, fakePin, stage=again.append)
    assert again == []  # all done: nothing announced


def test_a_cancel_before_the_venv_stops_without_making_it(tmp_path, fakePin):
    stages = []

    def cancelled():
        return standalone.STEP_UNPACK in stages and len(stages) >= 2 and _unpacked(tmp_path)

    with pytest.raises(standalone.Cancelled):
        _install(tmp_path, fakePin, stage=stages.append, cancelled=cancelled)
    assert standalone.STEP_VENV not in stages
    layout = standalone.layoutFor(str(tmp_path), KEY)
    assert layout.unpacked() and not layout.venvReady()


def _unpacked(tmp_path):
    return standalone.layoutFor(str(tmp_path), KEY).unpacked()


def test_setup_steps_name_the_three_python_steps():
    steps = standalone.setupSteps()
    assert [s.key for s in steps] == [standalone.STEP_DOWNLOAD, standalone.STEP_UNPACK,
                                     standalone.STEP_VENV]
    assert steps[0].singleFile and "resumes" in steps[0].kept
