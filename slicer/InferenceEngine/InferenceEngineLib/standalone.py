"""A Python 3.12 of the module's own, for the prediction worker on Slicer 5.8 (D74, #476).

nnU-Net 2.8.1 needs Python 3.10 or newer; Slicer 5.8 bundles 3.9. The module itself keeps
running in Slicer's Python. Only the prediction worker (``predict_worker.py``, started by
``runner.py`` as a child process) needs the newer Python. When Slicer's is older than
``MIN_PYTHON``, *Set up* first installs one here:

1. **Download** CPython from python-build-standalone, pinned by release, file and sha256
   for each platform the module supports (``PINS``). The download resumes (HTTP Range)
   into ``downloads/<file>.part``.
2. **Check** the archive's sha256 against the pin. On a mismatch the file is deleted and
   nothing is unpacked: no byte of the download runs before this check passes.
3. **Unpack** into ``python.tmp`` after checking every member (relative paths inside the
   tree, links that stay inside it, no devices), then rename it to ``python``.
4. **venv**: ``python -m venv venv``, then the venv's interpreter is asked its version.

Each step leaves a marker naming the pinned file (``python/.inference-engine-pin``,
``venv/.inference-engine-pin``), so Set up resumes where it stopped and does nothing a
second time. ``remove()`` deletes the folder. PyTorch and nnU-Net are then installed into
the venv by ``device.py``'s plans, run with ``workerEnv()``: Slicer's launcher sets
``PYTHONHOME``, ``PYTHONPATH`` and library paths for its own Python 3.9, which would break
any other interpreter.

Layout, under ``defaultRoot()`` (``<Slicer cache>/InferenceEngine/python``)::

    downloads/cpython-3.12.16+20261215-<triple>-install_only_stripped.tar.gz[.part]
    python/          the unpacked interpreter, and .inference-engine-pin
    venv/            the venv PyTorch and nnU-Net go into, and .inference-engine-pin

Python 3.9-clean, stdlib only, no slicer or qt import: plain pytest tests it.
"""

import hashlib
import os
import platform as _platform
import posixpath
import shutil
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
from typing import Callable, Dict, List, Optional, Sequence, Tuple

#: The oldest Python the prediction worker runs on: nnU-Net 2.8.1 needs 3.10 (D68).
MIN_PYTHON = (3, 10)

#: python-build-standalone release and the CPython it carries (D74).
PBS_RELEASE = "20261215"
PYTHON_VERSION = "3.12.16"
BASE_URL = "https://github.com/astral-sh/python-build-standalone/releases/download/"

#: Platform key -> (target triple, sha256 of the ``install_only_stripped`` archive), from
#: the release's SHA256SUMS. Windows x64, macOS arm64 and x86_64, Linux x86_64 (D74).
PINS: Dict[str, Tuple[str, str]] = {
    "linux-x86_64": ("x86_64-unknown-linux-gnu",
                     "482ab7e324d42b0701f9ae88a8a86e9591b84a9a89d69e91d760796474609aad"),
    "macos-arm64": ("aarch64-apple-darwin",
                    "608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255"),
    "macos-x86_64": ("x86_64-apple-darwin",
                     "c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995"),
    "windows-x86_64": ("x86_64-pc-windows-msvc",
                       "51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da"),
}

#: The marker file in ``python/`` and ``venv/``; it holds the pinned archive's name.
MARKER = ".inference-engine-pin"
#: The archive's top folder (python-build-standalone ``install_only`` layout).
ARCHIVE_TOP = "python"
#: Roughly what the download is, for the Set up text and its time-left estimate (D75).
DOWNLOAD_MB = 35
#: Typical seconds to check and unpack it, and to make the venv (D75, #485).
UNPACK_S = 15
VENV_S = 20

#: ``install``'s steps, as ``stage(key)`` names them and Set up shows them (D75).
STEP_DOWNLOAD = "python-download"
STEP_UNPACK = "python-unpack"
STEP_VENV = "python-venv"

#: Variables Slicer's launcher sets for its own Python, or that point a Python elsewhere.
#: The module's Python, pip and the worker run without them.
SCRUBBED_ENV = (
    "PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONEXECUTABLE", "PYTHONUSERBASE",
    "PYTHONSAFEPATH", "PYTHONPLATLIBDIR", "VIRTUAL_ENV", "__PYVENV_LAUNCHER__",
    "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "DYLD_FRAMEWORK_PATH",
    "DYLD_FALLBACK_LIBRARY_PATH", "DYLD_FALLBACK_FRAMEWORK_PATH", "DYLD_INSERT_LIBRARIES",
)

CHUNK = 1 << 20

LogFn = Callable[[str], None]
RunCmd = Callable[[Sequence[str], float, Optional[Dict[str, str]]], Tuple[int, str]]


class StandaloneError(RuntimeError):
    """Set up of the module's Python failed. ``step`` is "platform", "download",
    "checksum", "unpack" or "venv"; the message is plain text for the panel."""

    def __init__(self, message: str, step: str = ""):
        RuntimeError.__init__(self, message)
        self.step = step


class Cancelled(StandaloneError):
    def __init__(self):
        StandaloneError.__init__(self, "Cancelled.", "cancelled")


# ------------------------------------------------------------------ which Python


def needsStandalone(versionInfo: Optional[Sequence[int]] = None) -> bool:
    """True when this Python (Slicer's) is older than ``MIN_PYTHON``."""
    have = tuple(int(x) for x in tuple(versionInfo or sys.version_info)[:2])
    return have < MIN_PYTHON


_ROSETTA: List[bool] = []


def runningUnderRosetta() -> bool:
    """This process (Slicer) is x86_64 on an Apple-silicon Mac. Slicer 5.8 to 5.12 for
    macOS are x86_64 only."""
    return sys.platform == "darwin" and _translatedByRosetta()


def wanted(versionInfo: Optional[Sequence[int]] = None,
           rosetta: Optional[Callable[[], bool]] = None) -> bool:
    """Models run in the module's own Python: Slicer's is older than ``MIN_PYTHON`` (D74),
    or Slicer runs under Rosetta, where PyTorch for its x86_64 Python stops at 2.2, too
    old to load a model safely (2.4 is needed; ``predict_worker.restrictTorchLoad``),
    while the Apple-silicon Python gets the current one."""
    return needsStandalone(versionInfo) or (rosetta or runningUnderRosetta)()


def whyText(versionInfo: Optional[Sequence[int]] = None) -> str:
    """Why models need the module's own Python here, for the Set up text."""
    if needsStandalone(versionInfo):
        return "this Slicer's Python is too old for nnU-Net"
    return ("this Slicer runs as Intel on an Apple-silicon Mac, where PyTorch for it is too "
            "old to load models safely")


#: PyTorch 2.2 is the last with Intel-Mac wheels; the worker needs 2.4 (weights-only
#: loading with an allowlist, #444 PM decision 2), so models cannot run on Intel Macs.
INTEL_MAC_TEXT = ("Models cannot run on a Mac with an Intel processor: loading a model "
                  "safely needs PyTorch 2.4 or newer, and PyTorch stopped at 2.2 for Intel "
                  "Macs. Use a Mac with Apple silicon, or a Windows or Linux computer.")


def intelMac(sysPlatform: Optional[str] = None, key: Optional[str] = None) -> bool:
    """This is an Intel Mac (not an Apple-silicon one running Intel Slicer)."""
    p = sysPlatform if sysPlatform is not None else sys.platform
    if p != "darwin":
        return False
    return (key if key is not None else platformKey()) == "macos-x86_64"


def _translatedByRosetta() -> bool:
    """An x86_64 process on an Apple-silicon Mac (Slicer 5.8 is x86_64 only). Asked once
    per process: the panel asks often, from the UI thread."""
    if not _ROSETTA:
        try:
            out = subprocess.run(["sysctl", "-n", "sysctl.proc_translated"],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 stdin=subprocess.DEVNULL, timeout=5)
            _ROSETTA.append(out.stdout.decode("ascii", "replace").strip() == "1")
        except Exception:  # noqa: BLE001
            _ROSETTA.append(False)
    return _ROSETTA[0]


def platformKey(sysPlatform: Optional[str] = None, machine: Optional[str] = None,
                rosetta: Optional[Callable[[], bool]] = None) -> Optional[str]:
    """The ``PINS`` key for this computer, or None where the module has no Python to offer.

    On an Apple-silicon Mac the arm64 Python is chosen even when Slicer itself runs as
    x86_64 under Rosetta: the worker is a separate process, and runs natively."""
    p = sysPlatform if sysPlatform is not None else sys.platform
    m = (machine if machine is not None else _platform.machine() or "").lower()
    if m in ("amd64", "x64", "x86-64"):
        m = "x86_64"
    if m == "aarch64":
        m = "arm64"
    if p.startswith("win"):
        key = "windows-" + m
    elif p == "darwin":
        if m == "x86_64" and (rosetta or _translatedByRosetta)():
            m = "arm64"
        key = "macos-" + m
    elif p.startswith("linux"):
        key = "linux-" + m
    else:
        return None
    return key if key in PINS else None


class Pin:
    """One pinned archive."""

    def __init__(self, key: str, triple: str, sha256: str, release: str = PBS_RELEASE,
                 version: str = PYTHON_VERSION):
        self.key = key
        self.triple = triple
        self.sha256 = sha256.lower()
        self.release = release
        self.version = version

    @property
    def filename(self) -> str:
        return "cpython-{}+{}-{}-install_only_stripped.tar.gz".format(
            self.version, self.release, self.triple)

    @property
    def url(self) -> str:
        return "{}{}/{}".format(BASE_URL, self.release, self.filename.replace("+", "%2B"))

    @property
    def windows(self) -> bool:
        return self.key.startswith("windows-")

    def __repr__(self) -> str:
        return "Pin(%r)" % self.filename


def pinFor(key: Optional[str] = None) -> Optional[Pin]:
    """The pin for ``key`` (default: this computer), or None."""
    key = key if key is not None else platformKey()
    if key not in PINS:
        return None
    triple, sha = PINS[key]
    return Pin(key, triple, sha)


def defaultRoot(cachePath: Optional[str] = None) -> str:
    """``<cachePath or ~/.cache>/InferenceEngine/python``: the module's own data folder,
    beside the model cache (``modelcache.defaultRoot``)."""
    base = cachePath or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "InferenceEngine", "python")


class Layout:
    """Where everything goes under ``root``."""

    def __init__(self, root: str, pin: Pin):
        self.root = os.path.abspath(root)
        self.pin = pin

    @property
    def downloads(self) -> str:
        return os.path.join(self.root, "downloads")

    @property
    def archive(self) -> str:
        return os.path.join(self.downloads, self.pin.filename)

    @property
    def partial(self) -> str:
        return self.archive + ".part"

    @property
    def pythonDir(self) -> str:
        return os.path.join(self.root, "python")

    @property
    def unpacking(self) -> str:
        return os.path.join(self.root, "python.tmp")

    @property
    def venvDir(self) -> str:
        return os.path.join(self.root, "venv")

    def basePython(self) -> str:
        if self.pin.windows:
            return os.path.join(self.pythonDir, "python.exe")
        return os.path.join(self.pythonDir, "bin", "python3")

    def venvPython(self) -> str:
        if self.pin.windows:
            return os.path.join(self.venvDir, "Scripts", "python.exe")
        return os.path.join(self.venvDir, "bin", "python")

    def _marked(self, folder: str) -> bool:
        try:
            with open(os.path.join(folder, MARKER), encoding="utf-8") as handle:
                return handle.read().strip() == self.pin.filename
        except OSError:
            return False

    def unpacked(self) -> bool:
        return self._marked(self.pythonDir) and os.path.isfile(self.basePython())

    def venvReady(self) -> bool:
        return (self.unpacked() and self._marked(self.venvDir)
                and os.path.isfile(self.venvPython()))

    def exists(self) -> bool:
        return os.path.isdir(self.root) and bool(os.listdir(self.root))


def layoutFor(root: Optional[str] = None, key: Optional[str] = None) -> Optional[Layout]:
    pin = pinFor(key)
    if pin is None:
        return None
    return Layout(root or defaultRoot(), pin)


def readyPython(root: Optional[str] = None, key: Optional[str] = None) -> Optional[str]:
    """The venv's interpreter once Set up has finished it, else None."""
    layout = layoutFor(root, key)
    if layout is None or not layout.venvReady():
        return None
    return layout.venvPython()


def workerEnv(env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """``env`` (default ``os.environ``) without Slicer's Python and library settings, and
    without the user's own site-packages, for the module's Python, its pip and the worker."""
    out = dict(os.environ if env is None else env)
    for key in SCRUBBED_ENV:
        out.pop(key, None)
    out["PYTHONNOUSERSITE"] = "1"
    out["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    return out


# ------------------------------------------------------------------ the steps


def sha256File(path: str, cancelled: Optional[Callable[[], bool]] = None) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            if cancelled is not None and cancelled():
                raise Cancelled()
            chunk = handle.read(CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _urlopen(request, timeout):
    return urllib.request.urlopen(request, timeout=timeout)


def download(pin: Pin, layout: Layout, log: Optional[LogFn] = None,
             progress: Optional[Callable[[int, int], None]] = None,
             cancelled: Optional[Callable[[], bool]] = None,
             opener: Optional[Callable] = None, timeout: float = 60.0) -> str:
    """Fetch the pinned archive to ``layout.partial``, resuming what is there, then check
    its sha256 and only then rename it to ``layout.archive``. Returns that path. A file
    that fails the check is deleted (``StandaloneError``, step "checksum")."""
    log = log or (lambda s: None)
    cancelled = cancelled or (lambda: False)
    opener = opener or _urlopen
    os.makedirs(layout.downloads, exist_ok=True)
    if os.path.isfile(layout.archive):
        return checkArchive(pin, layout, log, cancelled)
    have = os.path.getsize(layout.partial) if os.path.isfile(layout.partial) else 0
    headers = {"User-Agent": "InferenceEngine-Slicer"}
    if have:
        headers["Range"] = "bytes=%d-" % have
        log("Resuming the Python download at %.1f MB." % (have / 1e6))
    else:
        log("Downloading Python %s (%s)." % (pin.version, pin.url))
    request = urllib.request.Request(pin.url, headers=headers)
    try:
        response = opener(request, timeout)
    except urllib.error.HTTPError as exc:
        if exc.code == 416 and have:
            response = None  # the partial file is already whole
        else:
            raise StandaloneError("Downloading Python failed: HTTP %s from %s."
                                  % (exc.code, pin.url), "download") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise StandaloneError("Downloading Python failed: %s." % (
            getattr(exc, "reason", None) or exc), "download") from exc
    if response is not None:
        try:
            status = getattr(response, "status", None) or response.getcode()
            mode = "ab" if (have and status == 206) else "wb"
            if mode == "wb":
                have = 0
            length = response.headers.get("Content-Length")
            total = have + int(length) if length and length.isdigit() else 0
            with open(layout.partial, mode) as handle:
                done = have
                while True:
                    if cancelled():
                        raise Cancelled()
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    handle.write(chunk)
                    done += len(chunk)
                    if progress is not None:
                        progress(done, total)
        except (urllib.error.URLError, OSError) as exc:
            raise StandaloneError("Downloading Python failed: %s. Press Set up again to "
                                  "resume." % (getattr(exc, "reason", None) or exc),
                                  "download") from exc
        finally:
            try:
                response.close()
            except Exception:  # noqa: BLE001
                pass
    os.replace(layout.partial, layout.archive)
    return checkArchive(pin, layout, log, cancelled)


def checkArchive(pin: Pin, layout: Layout, log: Optional[LogFn] = None,
                 cancelled: Optional[Callable[[], bool]] = None) -> str:
    """sha256 of ``layout.archive`` against the pin; deletes it on a mismatch."""
    log = log or (lambda s: None)
    got = sha256File(layout.archive, cancelled)
    if got != pin.sha256:
        try:
            os.remove(layout.archive)
        except OSError:
            pass
        raise StandaloneError(
            "The downloaded Python failed its check (sha256 %s, expected %s), so it was "
            "deleted and not used. Press Set up to download it again; if this repeats, "
            "tell the project lead." % (got[:12], pin.sha256[:12]), "checksum")
    log("Python archive checked (sha256 %s)." % got[:12])
    return layout.archive


def _inside(name: str) -> bool:
    """``name`` is a relative path that stays inside the tree."""
    if not name or name.startswith(("/", "\\")) or ":" in name.split("/")[0]:
        return False
    norm = posixpath.normpath(name.replace("\\", "/"))
    return norm != ".." and not norm.startswith("../") and not posixpath.isabs(norm)


def checkMembers(members: Sequence[tarfile.TarInfo]) -> List[tarfile.TarInfo]:
    """Every member under ``python/``, regular file, folder or a link that stays inside
    the tree. Raises ``StandaloneError`` (step "unpack") naming the first bad one."""
    out = []
    for m in members:
        name = m.name.replace("\\", "/")
        top = name.split("/", 1)[0]
        if not _inside(name) or top != ARCHIVE_TOP:
            raise StandaloneError("The Python archive has an unexpected path (%s), so it "
                                  "was not unpacked." % m.name, "unpack")
        if m.issym() or m.islnk():
            target = m.linkname.replace("\\", "/")
            if m.issym():
                target = posixpath.join(posixpath.dirname(name), target)
            if posixpath.isabs(m.linkname) or not _inside(target) or \
                    posixpath.normpath(target).split("/", 1)[0] != ARCHIVE_TOP:
                raise StandaloneError("The Python archive has a link out of its folder "
                                      "(%s), so it was not unpacked." % m.name, "unpack")
        elif not (m.isfile() or m.isdir()):
            raise StandaloneError("The Python archive has a special file (%s), so it was "
                                  "not unpacked." % m.name, "unpack")
        out.append(m)
    return out


def unpack(pin: Pin, layout: Layout, log: Optional[LogFn] = None,
           cancelled: Optional[Callable[[], bool]] = None) -> str:
    """Check the archive (sha256 again: it may have sat on disk), check every member, and
    unpack it to ``layout.pythonDir`` through ``python.tmp``. Returns the base Python."""
    log = log or (lambda s: None)
    checkArchive(pin, layout, log, cancelled)
    shutil.rmtree(layout.unpacking, ignore_errors=True)
    os.makedirs(layout.unpacking)
    try:
        with tarfile.open(layout.archive, "r:gz") as tar:
            members = checkMembers(tar.getmembers())
            for m in members:
                if cancelled is not None and cancelled():
                    raise Cancelled()
                if not m.issym():
                    m.mode = (m.mode | 0o600) & 0o755
                if hasattr(tarfile, "data_filter"):
                    # Python 3.12+ (and patched 3.9-3.11): the stdlib's own check as well.
                    tar.extract(m, layout.unpacking, filter="data")
                else:
                    tar.extract(m, layout.unpacking)
    except StandaloneError:
        shutil.rmtree(layout.unpacking, ignore_errors=True)
        raise
    except (tarfile.TarError, OSError, EOFError) as exc:
        shutil.rmtree(layout.unpacking, ignore_errors=True)
        raise StandaloneError("Unpacking Python failed: %s." % exc, "unpack") from exc
    shutil.rmtree(layout.pythonDir, ignore_errors=True)
    os.replace(os.path.join(layout.unpacking, ARCHIVE_TOP), layout.pythonDir)
    shutil.rmtree(layout.unpacking, ignore_errors=True)
    with open(os.path.join(layout.pythonDir, MARKER), "w", encoding="utf-8") as handle:
        handle.write(pin.filename + "\n")
    log("Python %s unpacked to %s." % (pin.version, layout.pythonDir))
    return layout.basePython()


def _noWindowFlags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def runCommand(args: Sequence[str], timeout: float,
               env: Optional[Dict[str, str]] = None) -> Tuple[int, str]:
    """(returncode, output). Never raises."""
    try:
        proc = subprocess.run(list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              stdin=subprocess.DEVNULL, timeout=timeout, env=env,
                              creationflags=_noWindowFlags())
        return proc.returncode, proc.stdout.decode("utf-8", "replace")
    except FileNotFoundError:
        return 127, "not found: %s" % args[0]
    except subprocess.TimeoutExpired:
        return 124, "timed out after %.0f s" % timeout
    except Exception as e:  # noqa: BLE001
        return 1, "%s: %s" % (type(e).__name__, e)


def makeVenv(pin: Pin, layout: Layout, log: Optional[LogFn] = None,
             runCmd: Optional[RunCmd] = None) -> str:
    """``python -m venv venv`` with the unpacked Python, then ask the venv's Python its
    version. Returns the venv's interpreter."""
    log = log or (lambda s: None)
    run = runCmd or runCommand
    shutil.rmtree(layout.venvDir, ignore_errors=True)
    env = workerEnv()
    code, out = run([layout.basePython(), "-m", "venv", layout.venvDir], 300.0, env)
    if code != 0:
        shutil.rmtree(layout.venvDir, ignore_errors=True)
        raise StandaloneError("Creating the Python environment failed (exit %s): %s" % (
            code, _lastLine(out)), "venv")
    code, out = run([layout.venvPython(), "-c",
                     "import sys; print('PYVERSION %d.%d' % sys.version_info[:2])"], 120.0, env)
    version = ""
    for line in out.splitlines():
        if line.startswith("PYVERSION "):
            version = line.split(" ", 1)[1].strip()
    parsed = tuple(int(x) for x in version.split(".") if x.isdigit())
    if code != 0 or parsed < MIN_PYTHON:
        shutil.rmtree(layout.venvDir, ignore_errors=True)
        raise StandaloneError("The new Python environment does not start (exit %s): %s" % (
            code, _lastLine(out)), "venv")
    with open(os.path.join(layout.venvDir, MARKER), "w", encoding="utf-8") as handle:
        handle.write(pin.filename + "\n")
    log("Python environment ready: %s (Python %s)." % (layout.venvPython(), version))
    return layout.venvPython()


def _lastLine(text: str) -> str:
    lines = [line for line in (text or "").strip().splitlines() if line.strip()]
    return lines[-1] if lines else "no output"


def setupSteps() -> list:
    """Set up's steps for installing this Python (``setupsteps.Step``, D75)."""
    from . import setupsteps

    kept = "the Python download so far (it resumes)"
    return [
        setupsteps.Step(STEP_DOWNLOAD, "downloading Python %s for models" % PYTHON_VERSION,
                        downloadBytes=DOWNLOAD_MB * setupsteps.MB, kept=kept,
                        singleFile=True),
        setupsteps.Step(STEP_UNPACK, "checking and unpacking Python", workSeconds=UNPACK_S,
                        kept="the checked Python download"),
        setupsteps.Step(STEP_VENV, "creating the Python environment", workSeconds=VENV_S,
                        kept="the unpacked Python"),
    ]


def install(root: Optional[str] = None, log: Optional[LogFn] = None,
            progress: Optional[Callable[[int, int], None]] = None,
            cancelled: Optional[Callable[[], bool]] = None, key: Optional[str] = None,
            opener: Optional[Callable] = None, runCmd: Optional[RunCmd] = None,
            stage: Optional[Callable[[str], None]] = None) -> str:
    """Download, check, unpack and make the venv, skipping whatever is already done.
    Returns the venv's interpreter. Raises ``StandaloneError``. ``stage(key)`` is told
    each step as it starts (``STEP_DOWNLOAD``, ``STEP_UNPACK``, ``STEP_VENV``); a step
    already done is not announced."""
    log = log or (lambda s: None)
    stage = stage or (lambda k: None)
    pin = pinFor(key)
    if pin is None:
        raise StandaloneError("There is no Python for models for this computer (%s %s): "
                              "the module offers one for Windows x64, macOS and Linux "
                              "x86_64." % (sys.platform, _platform.machine()), "platform")
    layout = Layout(root or defaultRoot(), pin)
    if layout.venvReady():
        log("Python for models is ready: %s" % layout.venvPython())
        return layout.venvPython()
    os.makedirs(layout.root, exist_ok=True)
    if not layout.unpacked():
        if not os.path.isfile(layout.archive):
            stage(STEP_DOWNLOAD)
        download(pin, layout, log, progress, cancelled, opener)
        stage(STEP_UNPACK)
        unpack(pin, layout, log, cancelled)
        try:
            os.remove(layout.archive)  # unpacked and marked: the archive is not needed
        except OSError:
            pass
    if cancelled is not None and cancelled():
        raise Cancelled()
    stage(STEP_VENV)
    return makeVenv(pin, layout, log, runCmd)


def remove(root: Optional[str] = None) -> None:
    """Delete the module's Python (``root`` and everything in it)."""
    root = os.path.abspath(root or defaultRoot())
    if not os.path.isdir(root):
        return
    known = {"downloads", "python", "python.tmp", "venv"}
    strangers = [n for n in os.listdir(root) if n not in known]
    if strangers:
        # Never delete a folder this module did not make (a mistyped root, say).
        for name in known:
            shutil.rmtree(os.path.join(root, name), ignore_errors=True)
        return
    shutil.rmtree(root, ignore_errors=True)


def failureReason(error: object, versionInfo: Optional[Sequence[int]] = None) -> str:
    """The panel's text when installing the module's Python failed (D74): what failed and
    what to do. This replaces D68's "too old" refusal, which is now only this fallback."""
    have = tuple(int(x) for x in tuple(versionInfo or sys.version_info)[:2])
    step = getattr(error, "step", "")
    if have >= MIN_PYTHON:
        # Python 3.10+: only an Intel Slicer under Rosetta uses the module's own Python.
        what = str(error).strip().rstrip(".") or type(error).__name__
        return ("This Slicer runs as Intel on an Apple-silicon Mac, so models run in the "
                "module's own Apple-silicon Python {}, and setting it up failed: {}. "
                "Check the internet connection and press Set up again (it resumes)."
                .format(PYTHON_VERSION, what))
    if step == "platform":
        fix = ("Install the current Slicer (5.12 or newer) from download.slicer.org, "
               "which runs models with its own Python.")
    else:
        fix = ("Check the internet connection and press Set up again (it resumes), or "
               "install the current Slicer (5.12 or newer) from download.slicer.org.")
    what = str(error).strip().rstrip(".") or type(error).__name__
    return ("This Slicer's Python is {}.{}, too old to run models, and setting up the "
            "module's own Python {} failed: {}. {}".format(
                have[0], have[1], PYTHON_VERSION, what, fix))
