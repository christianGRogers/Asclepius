"""Inference Engine device detection, CPU/GPU choice and install plans.

No torch, no GPU, no network: the torch probe and nvidia-smi are faked through
``detect(runCmd=...)``, and installs through ``InstallPlan.run(runner=...)``.
"""

import json
import sys
import types
from pathlib import Path

import pytest

_MODULE = Path(__file__).resolve().parents[1] / "slicer" / "InferenceEngine"
if str(_MODULE) not in sys.path:
    sys.path.insert(0, str(_MODULE))

from InferenceEngineLib import device  # noqa: E402

SMI_HEADER = """
+-----------------------------------------------------------------------------+
| NVIDIA-SMI 550.54.14    Driver Version: 550.54.14    CUDA Version: 12.4     |
+-----------------------------------------------------------------------------+
"""


def fakeRun(probe=None, smiCsv=None, header=SMI_HEADER, cc="8.6", probeRaw=None):
    calls = []

    def run(args, timeout):
        calls.append(list(args))
        if args[0] == "nvidia-smi":
            if smiCsv is None:
                return 127, ""
            if len(args) == 1:
                return 0, header
            if "--query-gpu=compute_cap" in args:
                return (0, cc + "\n") if cc else (2, "Field compute_cap is not valid")
            return 0, smiCsv
        if probeRaw is not None:
            return probeRaw
        return 0, "noise\nTORCHPROBE " + json.dumps(probe or {}) + "\n"

    run.calls = calls
    return run


def test_detect_no_torch_no_gpu_linux():
    info = device.detect(runCmd=fakeRun(probe={}), pythonExe="py", sysPlatform="linux")
    assert info.platform == "linux"
    assert not info.torchInstalled and not info.cudaAvailable and not info.nvidiaGpu
    assert info.cudaWheelTag is None and info.driverVersion is None
    assert "No NVIDIA GPU" in info.summary()


def test_detect_gpu_driver_without_torch():
    run = fakeRun(probe={}, smiCsv="NVIDIA GeForce RTX 3080, 10240, 550.54.14\n")
    info = device.detect(runCmd=run, pythonExe="py", sysPlatform="linux")
    assert info.nvidiaGpu and not info.cudaAvailable
    assert info.gpuName == "NVIDIA GeForce RTX 3080"
    assert info.vramGb == 10.0
    assert info.driverVersion == "550.54.14"
    assert info.driverCudaVersion == "12.4"
    assert info.computeCapability == "8.6"
    assert info.cudaWheelTag == "cu124"
    assert run.calls[0][:2] == ["py", "-c"]


def test_detect_torch_with_cuda_and_nnunet():
    probe = {"torchInstalled": True, "torchVersion": "2.5.1+cu124", "cudaAvailable": True,
             "gpuName": "NVIDIA A100", "vramGb": 39.4, "nnunetVersion": "2.5.1"}
    info = device.detect(runCmd=fakeRun(probe=probe, smiCsv="NVIDIA A100, 40960, 560.35.03"),
                         pythonExe="py", sysPlatform="win32")
    assert info.platform == "windows"
    assert info.cudaAvailable and info.vramGb == 39.4  # torch's number wins
    assert info.nnunetVersion == "2.5.1"
    assert info.cudaWheelTag == "cu124"  # capped by CUDA Version 12.4 in the header


def test_detect_never_raises_on_broken_probe():
    info = device.detect(runCmd=fakeRun(probeRaw=(139, "Segmentation fault")),
                         pythonExe="py", sysPlatform="linux")
    assert not info.torchInstalled
    assert "Segmentation fault" in info.torchError

    def boom(args, timeout):
        raise OSError("nope")

    info = device.detect(runCmd=boom, pythonExe="py", sysPlatform="linux")
    assert info.platform == "linux"


def test_detect_macos_skips_nvidia_smi():
    run = fakeRun(probe={"torchInstalled": True, "torchVersion": "2.5.1"}, smiCsv="x, 1, 1")
    info = device.detect(runCmd=run, pythonExe="py", sysPlatform="darwin")
    assert info.platform == "macos"
    assert not any(c[0] == "nvidia-smi" for c in run.calls)
    assert info.cudaWheelTag is None


def test_default_run_cmd_handles_missing_binary_and_real_probe():
    code, _ = device._defaultRunCmd(["definitely-not-a-binary-xyz"], 5)
    assert code == 127
    # the real probe against this interpreter: torch is absent (or present), never raises
    info = device.detect(pythonExe=sys.executable, sysPlatform="darwin")
    assert info.torchError is None or isinstance(info.torchError, str)


@pytest.mark.parametrize("driver,platform,cap,cc,expect", [
    ("580.95.05", "linux", None, None, "cu130"),
    ("580.95.05", "linux", None, "6.1", "cu126"),  # Pascal: no cu128+
    ("580.95.05", "linux", None, "7.0", "cu129"),  # Volta: no cu130
    ("575.57.08", "linux", "12.9", None, "cu129"),
    ("570.86.10", "linux", None, None, "cu128"),
    ("566.36", "windows", None, None, "cu126"),
    ("552.22", "windows", None, None, "cu124"),
    ("550.54.14", "windows", None, None, "cu121"),  # 550.54 < 551.61 on Windows
    ("535.104.05", "linux", None, None, "cu121"),
    ("525.60.13", "linux", None, None, "cu118"),
    ("470.82.01", "linux", None, None, None),
    (None, "linux", None, None, None),
    ("580.95.05", "macos", None, None, None),
    ("580.95.05", "linux", "12.4", None, "cu124"),
])
def test_cuda_wheel_tag(driver, platform, cap, cc, expect):
    assert device.cudaWheelTagFor(driver, platform, cap, cc) == expect


def test_parse_nvidia_smi_tolerates_errors():
    out = device.parseNvidiaSmi("NVIDIA-SMI has failed because it couldn't communicate", "")
    assert out["gpuName"] is None
    out = device.parseNvidiaSmi("", "Driver Version: 535.1  CUDA Version: 12.2")
    assert out["driverVersion"] == "535.1" and out["driverCudaVersion"] == "12.2"


def info(**kw):
    base = dict(platform="linux")
    base.update(kw)
    return device.DeviceInfo(**base)


def test_choose_device_macos_always_cpu():
    dev, note = device.chooseDevice("cuda", info(platform="macos"), 4)
    assert dev == "cpu" and "macOS runs on the CPU" in note


def test_choose_device_auto_and_fallbacks():
    gpu = info(torchInstalled=True, cudaAvailable=True, nvidiaGpu=True,
               gpuName="RTX", vramGb=12.0)
    assert device.chooseDevice("auto", gpu, 8)[0] == "cuda"
    assert device.chooseDevice("cuda", gpu, 8)[0] == "cuda"
    assert device.chooseDevice("cpu", gpu, 8)[0] == "cpu"
    dev, note = device.chooseDevice("auto", gpu, 16)
    assert dev == "cpu" and "12.0 GB" in note and "16.0 GB" in note and "CPU" in note
    dev, note = device.chooseDevice("cuda", info(), 4)
    assert dev == "cpu" and note.startswith("NVIDIA GPU requested") and "No" not in note[:21]
    dev, note = device.chooseDevice("auto", info(nvidiaGpu=True, torchInstalled=True), 4)
    assert dev == "cpu" and "cannot use the NVIDIA GPU" in note
    dev, note = device.chooseDevice("auto", info(nvidiaGpu=True), 4)
    assert dev == "cpu" and "not installed" in note
    unknown = info(torchInstalled=True, cudaAvailable=True, vramGb=None)
    assert device.chooseDevice("auto", unknown, 8)[0] == "cuda"
    assert "\u2014" not in note


def test_vram_text():
    assert "not enough" in device.vramText(info(vramGb=4.0, gpuName="G"), 8)
    assert "(enough)" in device.vramText(info(vramGb=12.0, gpuName="G"), 8)
    assert "macOS" in device.vramText(info(platform="macos"), 8)


def test_torch_plan_pip_cuda_from_driver():
    i = info(nvidiaGpu=True, driverVersion="550.54.14", cudaWheelTag="cu124")
    plan = device.torchInstallPlan(i, usePyTorchUtils=False)
    assert plan.needed and plan.kind == "pip" and plan.backend == "cu124"
    assert plan.args == ["install", "torch", "--index-url",
                         "https://download.pytorch.org/whl/cu124"]
    assert "CUDA 12.4" in plan.description and not plan.preArgs


def test_torch_plan_cpu_and_replace_cpu_build():
    plan = device.torchInstallPlan(info(), usePyTorchUtils=False)
    assert plan.backend == "cpu" and plan.args[-1].endswith("/whl/cpu")
    cpuTorch = info(torchInstalled=True, torchVersion="2.5.1+cpu", nvidiaGpu=True,
                    driverVersion="570.86", cudaWheelTag="cu128")
    plan = device.torchInstallPlan(cpuTorch, usePyTorchUtils=False)
    assert plan.preArgs == [["uninstall", "-y", "torch"]]
    assert plan.backend == "cu128" and plan.description.startswith("Replace PyTorch")
    ok = info(torchInstalled=True, torchVersion="2.5.1", cudaAvailable=True)
    assert not device.torchInstallPlan(ok, usePyTorchUtils=False).needed
    cpuOk = info(torchInstalled=True, torchVersion="2.5.1+cpu")
    assert not device.torchInstallPlan(cpuOk, usePyTorchUtils=False).needed


def test_torch_plan_macos():
    plan = device.torchInstallPlan(info(platform="macos"), usePyTorchUtils=False,
                                   machine="arm64")
    assert plan.args == ["install", "torch"] and "macOS runs on the CPU" in plan.description
    done = device.torchInstallPlan(info(platform="macos", torchInstalled=True,
                                        torchVersion="2.5"), usePyTorchUtils=False)
    assert not done.needed


def test_install_plan_run_with_pip(tmp_path):
    seen = []

    def runner(cmd, log):
        seen.append(cmd)
        log("ok")
        return 0

    cpuTorch = info(torchInstalled=True, torchVersion="2.5.1+cpu", nvidiaGpu=True,
                    cudaWheelTag="cu126")
    logs = []
    device.torchInstallPlan(cpuTorch, usePyTorchUtils=False).run("py", logs.append, runner)
    assert seen[0] == ["py", "-m", "pip", "uninstall", "-y", "torch"]
    assert seen[1][:5] == ["py", "-m", "pip", "install", "torch"]
    assert "ok" in logs

    with pytest.raises(device.InstallError):
        device.nnunetInstallPlan("2.5.1").run("py", None, lambda c, log: 1)


def test_install_plan_uses_pytorchutils(monkeypatch):
    calls = []

    class Logic:
        def installTorch(self, askConfirmation=True, forceComputationBackend=None,
                         torchVersionRequirement=None):
            calls.append((askConfirmation, forceComputationBackend))
            return object()

    mod = types.ModuleType("PyTorchUtils")
    mod.PyTorchUtilsLogic = Logic
    monkeypatch.setitem(sys.modules, "PyTorchUtils", mod)
    assert device.pyTorchUtilsAvailable()
    plan = device.torchInstallPlan(info(nvidiaGpu=True, cudaWheelTag="cu126"))
    assert plan.kind == "pytorchutils" and "PyTorch extension" in plan.description
    plan.run("py", None, lambda c, log: pytest.fail("pip must not run"))
    assert calls == [(False, "cu126")]

    # if the extension fails, fall back to pip
    class Broken:
        def installTorch(self, **kw):
            raise RuntimeError("ltt failed")

    mod.PyTorchUtilsLogic = Broken
    seen = []
    device.torchInstallPlan(info()).run("py", None, lambda c, log: seen.append(c) or 0)
    assert seen and seen[0][-1].endswith("/whl/cpu")


def test_nnunet_plan():
    plan = device.nnunetInstallPlan("2.5.1")
    assert plan.args == ["install", "nnunetv2==2.5.1"]
    assert not device.nnunetInstallPlan("2.5.1", info(nnunetVersion="2.5.1")).needed
    assert device.nnunetInstallPlan("v2.6.0", info(nnunetVersion="2.5.1")).description \
        == "Replace nnU-Net 2.5.1 with nnU-Net 2.6.0."
    with pytest.raises(ValueError):
        device.nnunetInstallPlan("")
    with pytest.raises(ValueError):
        device.nnunetInstallPlan("2.5; rm -rf /")


# ------------------------------------------------------------- D68: Python 3.10+


@pytest.mark.parametrize("version", [(3, 10), (3, 12, 4), (3, 13)])
def test_python_310_or_newer_is_not_blocked(version):
    assert device.pythonTooOldReason(version) == ""


def test_slicer_58s_python_39_is_refused_plainly():
    """D68 (#461): Slicer 5.8 ships Python 3.9; nnU-Net 2.8.1 needs 3.10. The panel says so
    and names the current Slicer, instead of offering a Set up that fails in pip."""
    text = device.pythonTooOldReason((3, 9, 10))
    assert "Python is 3.9" in text and "3.10 or newer" in text
    assert "Slicer ({} or newer)".format(device.CURRENT_SLICER) in text
    assert device.CURRENT_SLICER == "5.12" and device.MIN_PYTHON == (3, 10)
    assert "pip" not in text and "\u2014" not in text


def test_this_python_is_checked_by_default():

    assert (device.pythonTooOldReason() == "") == (sys.version_info[:2] >= (3, 10))


# ------------------------------------------------- D74: Intel Macs, the module's Python


def test_an_intel_mac_gets_the_last_torch_with_x86_64_wheels_and_numpy_1():
    """PyTorch stopped publishing x86_64 macOS wheels at 2.2, built against NumPy 1; nnU-Net
    2.8.1's ``intel-macos`` extra pins the same."""
    mac = info(platform="macos")
    plan = device.torchInstallPlan(mac, usePyTorchUtils=False, machine="x86_64")
    assert plan.args == ["install", "torch<2.3", "numpy<2"]
    nn = device.nnunetInstallPlan("2.8.1", mac, machine="x86_64")
    assert nn.args == ["install", "nnunetv2[intel-macos]==2.8.1"]
    assert device.nnunetInstallPlan("2.8.1", mac, machine="arm64").args == [
        "install", "nnunetv2==2.8.1"]
    # nnU-Net before 2.8 has no such extra; Linux and Windows never get it.
    assert device.nnunetInstallPlan("2.5.1", mac, machine="x86_64").args == [
        "install", "nnunetv2==2.5.1"]
    assert device.nnunetInstallPlan("2.8.1", info(), machine="x86_64").args == [
        "install", "nnunetv2==2.8.1"]
    assert not device.isIntelMac(info(platform="windows"), "x86_64")


def test_the_standalone_plan_runs_before_pip_and_has_no_command_lines(monkeypatch, tmp_path):
    from InferenceEngineLib import standalone

    plan = device.standaloneInstallPlan(str(tmp_path))
    assert plan.kind == "standalone" and plan.needed and plan.root == str(tmp_path)
    assert "Python 3.12" in plan.description and plan.commandLines("python") == []
    seen = []
    monkeypatch.setattr(standalone, "install", lambda root, log: seen.append(root) or "py")
    assert plan.run(log=lambda s: None) == "py" and seen == [str(tmp_path)]

    def fail(root, log):
        raise standalone.StandaloneError("no network", "download")

    monkeypatch.setattr(standalone, "install", fail)
    with pytest.raises(device.InstallError, match="no network"):
        plan.run()


def test_detect_without_the_modules_python_probes_no_torch():
    """D74: before Set up has installed the module's Python there is nothing to probe torch
    in; torch and nnU-Net read as missing, and the summary says what is."""
    run = fakeRun(probe={"torchInstalled": True, "torchVersion": "2.5"})
    got = device.detect(runCmd=run, sysPlatform="linux", probeTorch=False)
    assert got.standaloneMissing and not got.torchInstalled and got.nnunetVersion is None
    assert not [c for c in run.calls if c[0] != "nvidia-smi"]
    assert got.summary().startswith("Python 3.12 for models not installed")


def test_pip_runs_with_the_environment_it_is_given():
    seen = []

    def runner(cmd, log, env=None):
        seen.append((cmd, env))
        return 0

    plan = device.nnunetInstallPlan("2.8.1")
    plan.run("/venv/bin/python", runner=runner, env={"A": "1"})
    assert seen == [(["/venv/bin/python", "-m", "pip", "install", "nnunetv2==2.8.1"],
                     {"A": "1"})]
