"""Device detection, install plans and the CPU/GPU choice.

Everything here is safe to call from Slicer's GUI thread at any time:

- ``detect()`` never raises. torch is probed in a short child process
  (``python -c ...``) so a broken or half-installed torch cannot crash or
  hang Slicer, and so torch is never loaded into Slicer's own process (on
  Windows a loaded torch locks its DLLs and a later reinstall would fail).
  The NVIDIA driver is read from ``nvidia-smi`` with a timeout.
- ``chooseDevice()`` turns the user's choice (Auto, NVIDIA GPU, CPU), the
  detected hardware and the model's ``min_vram_gb`` into a device and a
  plain-language note for the widget.
- ``torchInstallPlan()`` / ``nnunetInstallPlan()`` describe an install; the
  widget shows ``plan.description`` and calls ``plan.run(pythonExe, log)``.

Installing PyTorch follows Slicer's PyTorch extension (SlicerPyTorch): if its
``PyTorchUtils`` module is importable, the plan calls
``PyTorchUtils.PyTorchUtilsLogic().installTorch(askConfirmation=False,
forceComputationBackend=<"cuXXX"|"cpu">)``; that extension uses
light-the-torch, which picks the wheel index from the driver the same way the
table below does. Without it, the plan runs pip with the PyTorch wheel index
``https://download.pytorch.org/whl/<cuXXX|cpu>`` chosen from the driver.

macOS: PyTorch has no CUDA there, so the module runs on the CPU, and says so. Intel
Macs cannot run models at all (``standalone.INTEL_MAC_TEXT``): PyTorch stopped at 2.2 there.

On a Slicer whose Python is older than 3.10 (Slicer 5.8), the probe, the plans and the
worker use the module's own Python 3.12 (``standalone.py``, D74): ``detect(pythonExe=...,
env=...)``, ``plan.run(pythonExe, log, env=...)``, and ``standaloneInstallPlan()`` first.

No slicer, qt or numpy import at module level.
"""

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

TORCH_INDEX_BASE = "https://download.pytorch.org/whl/"

MACOS_NOTE = "macOS runs on the CPU: PyTorch has no NVIDIA GPU support on macOS."
#: The device line when there is no NVIDIA GPU (one line, #451 UX review).
NO_GPU_NOTE = "CPU (no NVIDIA GPU found). A run can take many minutes."

# CUDA wheel tags PyTorch publishes on download.pytorch.org (newest first), with
# the minimum NVIDIA driver that supports that CUDA toolkit fully, per the CUDA
# toolkit release notes (Linux, Windows). This is the same table
# light-the-torch (used by SlicerPyTorch) uses to pick a backend. Older indexes
# stop at older torch releases, which is fine: nnU-Net v2 needs torch >= 2.1.
CUDA_WHEELS: Tuple[Tuple[str, Tuple[int, ...], Tuple[int, ...]], ...] = (
    ("cu130", (580, 65, 6), (580, 88)),
    ("cu129", (575, 51, 3), (576, 2)),
    ("cu128", (570, 26), (570, 65)),
    ("cu126", (560, 28, 3), (560, 76)),
    ("cu124", (550, 54, 14), (551, 61)),
    ("cu121", (530, 30, 2), (531, 14)),
    ("cu118", (520, 61, 5), (520, 6)),
)

# GPU architectures dropped from newer CUDA wheels: (wheel tag, minimum compute
# capability that wheel still supports). cu128 builds dropped Maxwell and
# Pascal (sm_5x, sm_6x); cu130 dropped Volta (sm_70). (Blackwell needs cu128+,
# but its drivers are new enough that the driver table already picks that.)
_ARCH_FLOOR = {"cu130": (7, 5), "cu129": (7, 0), "cu128": (7, 0)}

# Roughly what a PyTorch install downloads, in MB (torch and the wheels it pulls), per
# platform and wheel tag: only for Set up's time-left estimate (D75, #485). pip's own sizes
# replace it as the files arrive. Linux CUDA builds pull separate nvidia-* wheels (cuDNN,
# cuBLAS, NCCL, ...); on Windows those libraries are inside torch's own wheel. Rounded up
# from the wheel listings on download.pytorch.org for torch 2.9.
TORCH_DOWNLOAD_MB: Dict[Tuple[str, str], int] = {
    ("linux", "cpu"): 260, ("windows", "cpu"): 260, ("macos", "cpu"): 90,
    ("linux", "cu118"): 2700, ("linux", "cu121"): 2600, ("linux", "cu124"): 2700,
    ("linux", "cu126"): 2900, ("linux", "cu128"): 3200, ("linux", "cu129"): 3200,
    ("linux", "cu130"): 3200,
    ("windows", "cu118"): 2800, ("windows", "cu121"): 2600, ("windows", "cu124"): 2700,
    ("windows", "cu126"): 2900, ("windows", "cu128"): 3200, ("windows", "cu129"): 3200,
    ("windows", "cu130"): 3200,
}
#: A CUDA tag missing from the table above.
TORCH_DOWNLOAD_MB_CUDA = 3200
#: nnU-Net v2 and what it pulls beyond torch (SimpleITK, scipy, scikit-image, ...).
NNUNET_DOWNLOAD_MB = 160
#: Typical time pip takes to install after downloading, at nominal speed (seconds).
TORCH_INSTALL_S_CUDA = 150
TORCH_INSTALL_S_CPU = 45
NNUNET_INSTALL_S = 60
#: pip prints ``Progress a of b`` lines with ``--progress-bar raw`` from this version.
PIP_RAW_PROGRESS = (24, 1)


def torchDownloadMB(platform: str, backend: Optional[str]) -> int:
    """About how many MB installing PyTorch with ``backend`` downloads on ``platform``."""
    tag = backend or "cpu"
    if (platform, tag) in TORCH_DOWNLOAD_MB:
        return TORCH_DOWNLOAD_MB[(platform, tag)]
    return TORCH_DOWNLOAD_MB_CUDA if tag.startswith("cu") else TORCH_DOWNLOAD_MB[
        ("linux", "cpu")]


def pipHasRawProgress(version: Optional[str]) -> bool:
    """pip ``version`` understands ``--progress-bar raw`` (24.1+)."""
    return parseVersionTuple(version)[:2] >= PIP_RAW_PROGRESS


_TORCH_PROBE = r"""
import json, sys
out = {"torchInstalled": False, "torchVersion": None, "cudaAvailable": False,
       "gpuName": None, "vramGb": None, "torchCuda": None, "nnunetVersion": None,
       "pipVersion": None, "error": None}
try:
    from importlib import metadata
    try:
        out["nnunetVersion"] = metadata.version("nnunetv2")
    except Exception:
        pass
    try:
        out["pipVersion"] = metadata.version("pip")
    except Exception:
        pass
except Exception:
    pass
try:
    import torch
    out["torchInstalled"] = True
    out["torchVersion"] = str(torch.__version__)
    out["torchCuda"] = getattr(torch.version, "cuda", None)
    if torch.cuda.is_available():
        out["cudaAvailable"] = True
        p = torch.cuda.get_device_properties(0)
        out["gpuName"] = str(p.name)
        out["vramGb"] = round(p.total_memory / float(1024 ** 3), 2)
except Exception as e:
    out["error"] = "%s: %s" % (type(e).__name__, e)
sys.stdout.write("TORCHPROBE " + json.dumps(out) + "\n")
"""

RunCmd = Callable[[Sequence[str], float], Tuple[int, str]]


class _SkipProbe(Exception):
    pass


@dataclass
class DeviceInfo:
    platform: str = "linux"  # "linux" | "windows" | "macos"
    torchInstalled: bool = False
    torchVersion: Optional[str] = None
    cudaAvailable: bool = False
    gpuName: Optional[str] = None
    vramGb: Optional[float] = None
    driverVersion: Optional[str] = None
    cudaWheelTag: Optional[str] = None
    nnunetVersion: Optional[str] = None
    # extras
    torchCuda: Optional[str] = None  # CUDA version torch was built with, e.g. "12.4"
    driverCudaVersion: Optional[str] = None  # "CUDA Version" nvidia-smi reports
    computeCapability: Optional[str] = None
    nvidiaGpu: bool = False  # nvidia-smi found a GPU
    torchError: Optional[str] = None
    notes: List[str] = field(default_factory=list)
    #: Slicer's Python is too old and the module's own Python is not set up yet (D74):
    #: torch was not probed, and Set up installs that Python first.
    standaloneMissing: bool = False
    #: pip in the probed Python (D75: ``--progress-bar raw`` from 24.1).
    pipVersion: Optional[str] = None

    def summary(self) -> str:
        """One line for the widget."""
        parts = []
        if self.standaloneMissing:
            parts.append("Python 3.12 for models not installed")
        if self.cudaAvailable:
            gpu = self.gpuName or "NVIDIA GPU"
            if self.vramGb is not None:
                gpu += " (%.1f GB)" % self.vramGb
            parts.append(gpu)
        elif self.nvidiaGpu:
            parts.append("%s found, but PyTorch cannot use it" % (self.gpuName or "NVIDIA GPU"))
        elif self.platform == "macos":
            parts.append("CPU (macOS)")
        else:
            parts.append("No NVIDIA GPU found")
        if self.torchInstalled:
            parts.append("PyTorch %s" % self.torchVersion)
        else:
            parts.append("PyTorch not installed")
        if self.nnunetVersion:
            parts.append("nnU-Net %s" % self.nnunetVersion)
        else:
            parts.append("nnU-Net not installed")
        return ", ".join(parts)


def currentPlatform(sysPlatform: Optional[str] = None) -> str:
    p = sysPlatform if sysPlatform is not None else sys.platform
    if p.startswith("win"):
        return "windows"
    if p == "darwin":
        return "macos"
    return "linux"


def defaultPythonExe() -> str:
    """PythonSlicer next to Slicer's executable if present, else sys.executable.

    This is how slicer.util.pip_install finds the interpreter for child
    processes; inside plain Python it is just sys.executable.
    """
    exeDir = os.path.dirname(sys.executable or "")
    name = "PythonSlicer.exe" if os.name == "nt" else "PythonSlicer"
    cand = os.path.join(exeDir, name)
    if exeDir and os.path.isfile(cand):
        return cand
    return sys.executable


def _noWindowFlags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def _defaultRunCmd(args: Sequence[str], timeout: float,
                   env: Optional[Dict[str, str]] = None) -> Tuple[int, str]:
    """Run a command, return (returncode, stdout+stderr). Never raises."""
    try:
        proc = subprocess.run(
            list(args),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            env=env,
            creationflags=_noWindowFlags(),
        )
        return proc.returncode, proc.stdout.decode("utf-8", "replace")
    except FileNotFoundError:
        return 127, ""
    except subprocess.TimeoutExpired:
        return 124, "timed out after %.0f s" % timeout
    except Exception as e:  # noqa: BLE001
        return 1, "%s: %s" % (type(e).__name__, e)


def parseVersionTuple(s: Optional[str]) -> Tuple[int, ...]:
    if not s:
        return ()
    nums = re.findall(r"\d+", str(s))
    return tuple(int(n) for n in nums)


def parseNvidiaSmi(csvText: str, headerText: str = "") -> dict:
    """Parse ``nvidia-smi --query-gpu=name,memory.total,driver_version,compute_cap
    --format=csv,noheader,nounits`` (first GPU) plus the plain ``nvidia-smi``
    header, which carries "CUDA Version: 12.4". compute_cap may be missing
    (older drivers print an error for it, so it is queried separately)."""
    out = {"gpuName": None, "vramGb": None, "driverVersion": None,
           "driverCudaVersion": None, "computeCapability": None}
    for line in (csvText or "").splitlines():
        cols = [c.strip() for c in line.split(",")]
        if len(cols) < 3 or not cols[0] or "failed" in line.lower():
            continue
        out["gpuName"] = cols[0]
        try:
            out["vramGb"] = round(float(cols[1]) / 1024.0, 2)
        except ValueError:
            pass
        if re.match(r"^\d+(\.\d+)*$", cols[2]):
            out["driverVersion"] = cols[2]
        if len(cols) >= 4 and re.match(r"^\d+\.\d+$", cols[3]):
            out["computeCapability"] = cols[3]
        break
    m = re.search(r"CUDA Version:\s*([0-9]+\.[0-9]+)", headerText or "")
    if m:
        out["driverCudaVersion"] = m.group(1)
    if out["driverVersion"] is None:
        m = re.search(r"Driver Version:\s*([0-9.]+)", headerText or "")
        if m:
            out["driverVersion"] = m.group(1)
    return out


def cudaWheelTagFor(driverVersion: Optional[str], platform: str,
                    driverCudaVersion: Optional[str] = None,
                    computeCapability: Optional[str] = None) -> Optional[str]:
    """Highest PyTorch CUDA wheel tag the driver supports, or None.

    Uses the driver version against CUDA_WHEELS (minimum driver per toolkit);
    if nvidia-smi also reported the highest CUDA version the driver supports,
    the tag is capped at that too. On a GPU too old for the newest wheels the
    tag is capped by compute capability. macOS: always None.
    """
    if platform == "macos":
        return None
    drv = parseVersionTuple(driverVersion)
    cap = parseVersionTuple(driverCudaVersion)[:2]
    cc = parseVersionTuple(computeCapability)[:2]
    if not drv and not cap:
        return None
    for tag, linuxMin, winMin in CUDA_WHEELS:
        if drv:
            need = winMin if platform == "windows" else linuxMin
            if drv < need:
                continue
        tagCuda = (int(tag[2:-1]), int(tag[-1]))
        if cap and tagCuda > cap:
            continue
        floor = _ARCH_FLOOR.get(tag)
        if cc and floor and cc < floor:
            continue
        return tag
    return None


def _probeTorch(pythonExe: str, runCmd: RunCmd, timeout: float) -> dict:
    code, out = runCmd([pythonExe, "-c", _TORCH_PROBE], timeout)
    for line in out.splitlines():
        if line.startswith("TORCHPROBE "):
            try:
                return json.loads(line[len("TORCHPROBE "):])
            except ValueError:
                break
    tail = out.strip().splitlines()[-1:] if out.strip() else []
    return {"error": "torch probe failed (exit %s)%s" % (
        code, (": " + tail[0]) if tail else "")}


def detect(runCmd: Optional[RunCmd] = None, pythonExe: Optional[str] = None,
           sysPlatform: Optional[str] = None, timeout: float = 60.0,
           probeTorch: bool = True, env: Optional[Dict[str, str]] = None) -> DeviceInfo:
    """Detect platform, torch, CUDA, VRAM, the NVIDIA driver and nnU-Net. Never raises.

    ``runCmd(args, timeout) -> (returncode, output)`` is injectable for tests.
    ``pythonExe``/``env``: the interpreter torch is probed in (the module's own Python on
    Slicer 5.8, D74). ``probeTorch=False``: there is no such interpreter yet; torch and
    nnU-Net are reported missing and ``standaloneMissing`` is set.
    """
    info = DeviceInfo(platform=currentPlatform(sysPlatform))
    if runCmd is not None:
        run = runCmd
    elif env is not None:
        def run(args, timeout):
            return _defaultRunCmd(args, timeout, env)
    else:
        run = _defaultRunCmd
    try:
        if not probeTorch:
            info.standaloneMissing = True
            raise _SkipProbe()
        py = pythonExe or defaultPythonExe()
        probe = _probeTorch(py, run, timeout)
        info.torchInstalled = bool(probe.get("torchInstalled"))
        info.torchVersion = probe.get("torchVersion")
        info.cudaAvailable = bool(probe.get("cudaAvailable"))
        info.gpuName = probe.get("gpuName")
        info.vramGb = probe.get("vramGb")
        info.torchCuda = probe.get("torchCuda")
        info.nnunetVersion = probe.get("nnunetVersion")
        info.pipVersion = probe.get("pipVersion")
        info.torchError = probe.get("error")
        if info.torchError and info.torchInstalled:
            info.notes.append("PyTorch is installed but failed to start: %s" % info.torchError)
    except _SkipProbe:
        pass
    except Exception as e:  # noqa: BLE001
        info.torchError = "%s: %s" % (type(e).__name__, e)

    if info.platform != "macos":
        try:
            code, csv = run([
                "nvidia-smi", "--query-gpu=name,memory.total,driver_version",
                "--format=csv,noheader,nounits",
            ], 15.0)
            if code == 0 and csv.strip():
                _, header = run(["nvidia-smi"], 15.0)
                ccCode, ccOut = run([
                    "nvidia-smi", "--query-gpu=compute_cap", "--format=csv,noheader",
                ], 15.0)
                smi = parseNvidiaSmi(csv, header)
                if ccCode == 0:
                    m = re.search(r"^\s*(\d+\.\d+)\s*$", ccOut, re.M)
                    if m:
                        smi["computeCapability"] = m.group(1)
                if smi["gpuName"]:
                    info.nvidiaGpu = True
                    info.gpuName = info.gpuName or smi["gpuName"]
                    if info.vramGb is None:
                        info.vramGb = smi["vramGb"]
                info.driverVersion = smi["driverVersion"]
                info.driverCudaVersion = smi["driverCudaVersion"]
                info.computeCapability = smi["computeCapability"]
        except Exception as e:  # noqa: BLE001
            info.notes.append("nvidia-smi failed: %s" % e)
        if info.cudaAvailable:
            info.nvidiaGpu = True
        info.cudaWheelTag = cudaWheelTagFor(
            info.driverVersion, info.platform, info.driverCudaVersion, info.computeCapability)
    return info


def chooseDevice(choice: str, info: DeviceInfo, minVramGb: Optional[float]) -> Tuple[str, str]:
    """Return (device, note): device is "cuda" or "cpu"; note is plain text for the widget
    ("" when there is nothing to say). ``choice`` is "auto", "cuda" or "cpu"."""
    choice = (choice or "auto").lower()
    if choice not in ("auto", "cuda", "cpu"):
        choice = "auto"
    if info.platform == "macos":
        return "cpu", MACOS_NOTE
    if choice == "cpu":
        return "cpu", "Running on the CPU. This can take many minutes."
    fallback = " Running on the CPU instead, which can take many minutes."
    if not info.cudaAvailable:
        if info.nvidiaGpu and not info.torchInstalled:
            why = "PyTorch is not installed yet."
        elif info.nvidiaGpu:
            why = "The installed PyTorch cannot use the NVIDIA GPU (install the GPU build)."
        else:
            if choice == "auto":
                return "cpu", NO_GPU_NOTE
            return "cpu", "NVIDIA GPU requested, but none was found. " + NO_GPU_NOTE
        if choice == "auto":
            return "cpu", why + fallback
        return "cpu", "NVIDIA GPU requested, but " + why[0].lower() + why[1:] + fallback
    need = float(minVramGb or 0.0)
    gpu = info.gpuName or "NVIDIA GPU"
    if info.vramGb is not None and need > 0 and info.vramGb < need:
        return "cpu", (
            "%s has %.1f GB of GPU memory; this model needs %.1f GB.%s"
            % (gpu, info.vramGb, need, fallback)
        )
    if info.vramGb is None:
        return "cuda", "Running on %s (GPU memory unknown)." % gpu
    if need > 0:
        return "cuda", "Running on %s: %.1f GB of GPU memory, model needs %.1f GB." % (
            gpu, info.vramGb, need)
    return "cuda", "Running on %s: %.1f GB of GPU memory." % (gpu, info.vramGb)


def vramText(info: DeviceInfo, minVramGb: Optional[float]) -> str:
    """Short "VRAM vs requirement" text for the device row."""
    need = float(minVramGb or 0.0)
    if info.platform == "macos":
        return MACOS_NOTE
    if info.vramGb is None:
        return ("Model needs %.1f GB of GPU memory; no NVIDIA GPU found." % need
                if need else "No NVIDIA GPU found.")
    have = "%s: %.1f GB of GPU memory" % (info.gpuName or "NVIDIA GPU", info.vramGb)
    if need:
        ok = "enough" if info.vramGb >= need else "not enough, will use the CPU"
        return "%s, model needs %.1f GB (%s)." % (have, need, ok)
    return have + "."


# ---------------------------------------------------------------- install plans

LogFn = Callable[[str], None]


def _streamCommand(args: Sequence[str], log: LogFn,
                   env: Optional[Dict[str, str]] = None) -> int:
    log("$ " + " ".join(args))
    proc = subprocess.Popen(
        list(args),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        env=env,
        creationflags=_noWindowFlags(),
    )
    assert proc.stdout is not None
    for raw in proc.stdout:
        log(raw.decode("utf-8", "replace").rstrip())
    return proc.wait()


class InstallError(RuntimeError):
    pass


@dataclass
class InstallPlan:
    """An install the widget can show and run.

    ``kind``: "pip" (``args`` are pip arguments after ``python -m pip``),
    "pytorchutils" (SlicerPyTorch's installer, in-process), "standalone" (the module's
    own Python, ``standalone.install(root)``, D74; no command lines) or "none"
    (nothing to do: ``needed`` False). ``preArgs`` are pip invocations run
    first (e.g. uninstalling a CPU-only torch before installing the GPU one).
    """

    description: str
    args: List[str] = field(default_factory=list)
    kind: str = "pip"
    needed: bool = True
    backend: Optional[str] = None  # "cuXXX" | "cpu" | None (PyPI default)
    preArgs: List[List[str]] = field(default_factory=list)
    torchRequirement: Optional[str] = None
    #: kind "standalone": the folder the module's Python goes into.
    root: Optional[str] = None
    #: D75 (#485): the step's name in the panel ("PyTorch for NVIDIA GPU (CUDA 12.6)"),
    #: about what it downloads (MB) and how long pip installs after that (seconds), and
    #: what Cancel keeps. ``stepKey`` names the step in ``setupsteps.SetupProgress``.
    title: str = ""
    downloadMB: float = 0.0
    installSeconds: float = 0.0
    stepKey: str = ""
    kept: str = ""

    def commandLines(self, pythonExe: str, rawProgress: bool = False) -> List[List[str]]:
        """The pip command lines. ``rawProgress``: pip is 24.1 or newer, so its install
        prints ``Progress a of b`` lines for the time-left estimate (D75)."""
        if self.kind in ("standalone", "none"):
            return []
        cmds = [[pythonExe, "-m", "pip"] + list(a) for a in self.preArgs]
        if self.args:
            args = list(self.args)
            if rawProgress and args[:1] == ["install"]:
                args += ["--progress-bar", "raw"]
            cmds.append([pythonExe, "-m", "pip"] + args)
        return cmds

    def steps(self) -> list:
        """Set up's steps for this plan (``setupsteps.Step``): the module's own Python is
        three (download, unpack, venv); any other plan is one."""
        from . import setupsteps

        if self.kind == "standalone":
            from . import standalone

            return standalone.setupSteps()
        return [setupsteps.Step(self.stepKey or self.kind, self.title or self.description,
                                downloadBytes=self.downloadMB * setupsteps.MB,
                                workSeconds=self.installSeconds, kept=self.kept)]

    def run(self, pythonExe: Optional[str] = None, log: Optional[LogFn] = None,
            runner: Optional[Callable[..., int]] = None,
            env: Optional[Dict[str, str]] = None) -> Optional[str]:
        """Run the install (blocking; pip runs in a child process). Raises InstallError.
        ``env``: the child's environment (``standalone.workerEnv()`` for the module's own
        Python). A "standalone" plan returns that Python's interpreter."""
        log = log or (lambda s: None)
        if not self.needed or self.kind == "none":
            log(self.description)
            return None
        if self.kind == "standalone":
            from . import standalone

            try:
                return standalone.install(self.root, log)
            except standalone.StandaloneError as exc:
                raise InstallError(str(exc)) from exc
        if self.kind == "pytorchutils":
            if self._runPyTorchUtils(log):
                return
            log("PyTorch extension installer failed; falling back to pip.")
        py = pythonExe or defaultPythonExe()
        stream = runner or _streamCommand
        for i, cmd in enumerate(self.commandLines(py)):
            code = stream(cmd, log, env) if env is not None else stream(cmd, log)
            isPre = i < len(self.preArgs)
            if code != 0 and not isPre:
                raise InstallError(
                    "Install failed (pip exit code %d). See the log for details." % code)
        return None

    def _runPyTorchUtils(self, log: LogFn) -> bool:
        try:
            import PyTorchUtils  # SlicerPyTorch extension

            logic = PyTorchUtils.PyTorchUtilsLogic()
            if self.preArgs:
                uninstall = getattr(logic, "uninstallTorch", None)
                if callable(uninstall):
                    uninstall(askConfirmation=False)
                else:
                    for a in self.preArgs:
                        _streamCommand([defaultPythonExe(), "-m", "pip"] + list(a), log)
            kwargs = {"askConfirmation": False}
            if self.backend:
                kwargs["forceComputationBackend"] = self.backend
            if self.torchRequirement:
                kwargs["torchVersionRequirement"] = self.torchRequirement
            log("Installing PyTorch with the PyTorch extension (%s)" % (self.backend or "auto"))
            try:
                torch = logic.installTorch(**kwargs)
            except TypeError:
                kwargs.pop("torchVersionRequirement", None)
                torch = logic.installTorch(**kwargs)
            return torch is not None
        except Exception as e:  # noqa: BLE001
            log("PyTorch extension installer error: %s" % e)
            return False


def pyTorchUtilsAvailable() -> bool:
    try:
        import PyTorchUtils  # noqa: F401

        return hasattr(PyTorchUtils, "PyTorchUtilsLogic")
    except Exception:  # noqa: BLE001
        return False


def torchInstallPlan(info: DeviceInfo, backend: Optional[str] = None,
                     usePyTorchUtils: Optional[bool] = None,
                     torchRequirement: Optional[str] = None) -> InstallPlan:
    """Plan to install (or switch to) the right PyTorch build.

    ``backend``: force "cpu" or "cuXXX"; default picks ``info.cudaWheelTag``
    (CUDA build when an NVIDIA driver was found) or "cpu". On macOS the CPU
    build from PyPI. If torch already works with the wanted backend, the plan
    is ``needed=False``. If a CPU-only torch is installed and a CUDA build is
    wanted, torch is uninstalled first (pip would otherwise keep it).
    """
    if usePyTorchUtils is None:
        usePyTorchUtils = pyTorchUtilsAvailable()
    req = "torch" + (torchRequirement or "")

    kept = "pip's cache keeps the files it finished downloading"
    if info.platform == "macos":
        if info.torchInstalled and not info.torchError:
            return InstallPlan("PyTorch %s is installed. %s" % (info.torchVersion, MACOS_NOTE),
                               kind="none", needed=False)
        return InstallPlan("Install PyTorch (CPU). " + MACOS_NOTE,
                           args=["install", req], backend=None, torchRequirement=torchRequirement,
                           title="PyTorch (CPU)", stepKey="torch", kept=kept,
                           downloadMB=torchDownloadMB("macos", "cpu"),
                           installSeconds=TORCH_INSTALL_S_CPU)

    want = backend or info.cudaWheelTag or "cpu"
    if info.torchInstalled and not info.torchError:
        if want == "cpu" or info.cudaAvailable:
            return InstallPlan("PyTorch %s is installed%s." % (
                info.torchVersion, " and can use the GPU" if info.cudaAvailable else ""),
                kind="none", needed=False, backend=want)

    pre: List[List[str]] = []
    if info.torchInstalled:
        pre = [["uninstall", "-y", "torch"]]
        verb = "Replace PyTorch %s with" % (info.torchVersion or "")
    else:
        verb = "Install"
    if want == "cpu":
        title = what = "PyTorch (CPU)"
        if not info.nvidiaGpu:
            what += ": no NVIDIA GPU found"
        elif not info.driverVersion:
            what += ": NVIDIA driver version unknown"
        else:
            what += ": NVIDIA driver %s is too old for current PyTorch GPU builds" % (
                info.driverVersion)
    else:
        title = what = "PyTorch for NVIDIA GPU (CUDA %s.%s)" % (want[2:-1], want[-1])
        if info.driverVersion:
            what += " for driver %s" % info.driverVersion
    desc = "%s %s." % (verb, what)
    args = ["install", req, "--index-url", TORCH_INDEX_BASE + want]
    kind = "pytorchutils" if usePyTorchUtils else "pip"
    if kind == "pytorchutils":
        desc += " Uses the PyTorch extension."
    return InstallPlan(desc, args=args, kind=kind, backend=want, preArgs=pre,
                       torchRequirement=torchRequirement, title=title, stepKey="torch",
                       kept=kept, downloadMB=torchDownloadMB(info.platform, want),
                       installSeconds=TORCH_INSTALL_S_CPU if want == "cpu"
                       else TORCH_INSTALL_S_CUDA)


#: The oldest Python the Inference Engine runs models on (D68, #461): nnU-Net 2.8.1, which
#: Janus 0 was trained with, needs Python 3.10. Slicer 5.8 ships 3.9; 5.12 ships 3.12.
#: Below it the worker runs in the module's own Python 3.12 (D74, ``standalone.py``).
MIN_PYTHON = (3, 10)
#: The Slicer release the install notes name (D68).
CURRENT_SLICER = "5.12"


def pythonTooOldReason(versionInfo: Optional[Sequence[int]] = None) -> str:
    """Plain text when this Slicer's Python is older than ``MIN_PYTHON``, else "".

    D74: only the fallback, where the module's own Python cannot be used at all (its
    library did not load). A failed install of it says what failed and the fix instead
    (``standalone.failureReason``)."""
    have = tuple(int(x) for x in tuple(versionInfo or sys.version_info)[:2])
    if have >= MIN_PYTHON:
        return ""
    return ("This Slicer is too old to run models: its Python is {}.{}, and the Inference "
            "Engine needs Python {}.{} or newer. Install the current Slicer ({} or newer) "
            "from download.slicer.org, then add this module to it.".format(
                have[0], have[1], MIN_PYTHON[0], MIN_PYTHON[1], CURRENT_SLICER))


def standaloneInstallPlan(root: Optional[str] = None) -> InstallPlan:
    """Plan to install the module's own Python 3.12 into ``root`` (D74): download, sha256
    check, unpack, venv (``standalone.install``). Run it before the PyTorch and nnU-Net
    plans, which then install into that Python."""
    from . import standalone

    return InstallPlan(
        "Install Python %s for models (about %d MB): %s." % (
            standalone.PYTHON_VERSION, standalone.DOWNLOAD_MB, standalone.whyText()),
        kind="standalone", root=root, title="Python %s for models" % standalone.PYTHON_VERSION,
        stepKey="python", downloadMB=standalone.DOWNLOAD_MB,
        installSeconds=standalone.UNPACK_S + standalone.VENV_S)


def nnunetInstallPlan(version: Optional[str], info: Optional[DeviceInfo] = None) -> InstallPlan:
    """Plan to install nnU-Net v2 pinned to ``version`` (the manifest's nnunet_version).

    Install PyTorch first: nnunetv2 depends on torch, and pip would otherwise
    pull a default torch build (CPU-only on Windows).
    """
    if not version:
        raise ValueError("the model does not name an nnU-Net version")
    version = str(version).strip().lstrip("v")
    if not re.match(r"^[0-9][0-9A-Za-z.+-]*$", version):
        raise ValueError("invalid nnU-Net version %r" % version)
    if info is not None and info.nnunetVersion == version:
        return InstallPlan("nnU-Net %s is installed." % version, kind="none", needed=False)
    verb = "Install"
    if info is not None and info.nnunetVersion:
        verb = "Replace nnU-Net %s with" % info.nnunetVersion
    return InstallPlan("%s nnU-Net %s." % (verb, version),
                       args=["install", "nnunetv2==%s" % version],
                       title="nnU-Net %s" % version, stepKey="nnunet",
                       kept="pip's cache keeps the files it finished downloading",
                       downloadMB=NNUNET_DOWNLOAD_MB, installSeconds=NNUNET_INSTALL_S)


def pipVersion(pythonExe: str, env: Optional[Dict[str, str]] = None,
               runCmd: Optional[Callable[..., Tuple[int, str]]] = None) -> Optional[str]:
    """pip's version in ``pythonExe`` (``python -m pip --version``), or None. Blocking:
    call it off the UI thread."""
    run = runCmd or _defaultRunCmd
    code, out = run([pythonExe, "-m", "pip", "--version"], 60.0, env)
    match = re.match(r"\s*pip\s+(\S+)", out or "")
    return match.group(1) if code == 0 and match else None
