"""Set up's steps, time left and finish message (D75, #485): ``setupsteps.py``, and the
sizes, titles and stages ``device.py`` and ``standalone.py`` give it.

A fake clock and fake byte counts: no network, no pip, no Slicer.
"""

import sys
from pathlib import Path

import pytest

_MODULE = Path(__file__).resolve().parents[1] / "slicer" / "InferenceEngine"
if str(_MODULE) not in sys.path:
    sys.path.insert(0, str(_MODULE))

from InferenceEngineLib import device, setupsteps, standalone  # noqa: E402
from InferenceEngineLib.setupsteps import MB, SetupProgress, Step  # noqa: E402


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def tick(self, seconds):
        self.t += seconds


def _steps():
    return [
        Step("python-download", "downloading Python", downloadBytes=35 * MB, singleFile=True,
             kept="the Python download so far (it resumes)"),
        Step("python-unpack", "checking and unpacking Python", workSeconds=15),
        Step("torch", "PyTorch for NVIDIA GPU (CUDA 12.6)", downloadBytes=2900 * MB,
             workSeconds=150, kept="pip's cache"),
        Step("nnunet", "nnU-Net 2.8.1", downloadBytes=160 * MB, workSeconds=60),
    ]


def _progress():
    clock = Clock()
    progress = SetupProgress(_steps(), clock=clock)
    progress.begin()
    return progress, clock


# ------------------------------------------------------------------ the step model


def test_steps_run_in_order_and_say_which_is_current():
    progress, clock = _progress()
    assert progress.current() is None and progress.running
    progress.start("python-download")
    assert progress.headline() == "Step 1 of 4: downloading Python"
    clock.tick(5)
    progress.start("python-unpack")
    states = [s.state for s in progress.steps]
    assert states == ["done", "running", "pending", "pending"]
    lines = progress.stepsText()
    assert lines[0].startswith("\u2713 1. downloading Python (0:05)")
    assert lines[1].startswith("\u25b6 2.") and lines[3].startswith("\u25cb 4.")


def test_starting_a_later_step_marks_the_skipped_ones_already_done():
    progress, _clock = _progress()
    progress.start("torch")  # the module's Python was there already
    assert [s.state for s in progress.steps[:2]] == ["done", "done"]
    assert all(s.skipped for s in progress.steps[:2])
    assert "(already done)" in progress.stepsText()[0]


def test_finishing_marks_everything_done_and_says_how_long_it_took():
    progress, clock = _progress()
    progress.start("python-download")
    clock.tick(12 * 60 + 10)
    progress.finish(True)
    assert progress.outcome == "done" and not progress.running
    assert all(s.state == "done" for s in progress.steps)
    assert progress.finishedText() == "Setup finished in 12 min. You can run models now."


def test_a_quick_finish_says_less_than_a_minute():
    progress, clock = _progress()
    clock.tick(20)
    progress.finish(True)
    assert progress.finishedText().startswith("Setup finished in less than 1 min.")


def test_a_failure_names_the_step_the_reason_the_fix_and_details():
    progress, _clock = _progress()
    progress.start("torch")
    progress.finish(False, "pip stopped with exit code 1")
    assert progress.outcome == "failed"
    assert progress.steps[2].state == "failed"
    text = progress.failedText("pip stopped with exit code 1", "Press Set up again")
    assert text == ("Setup failed at step 3 of 4 (PyTorch for NVIDIA GPU (CUDA 12.6)). "
                    "pip stopped with exit code 1. Press Set up again. "
                    "The full log is under Details.")
    assert "\u2717 3." in progress.stepsText()[2]


def test_cancel_says_where_it_stopped_and_what_is_kept():
    progress, _clock = _progress()
    progress.start("python-download")
    progress.finish(False, cancelled=True)
    assert progress.outcome == "cancelled"
    text = progress.cancelledText()
    assert text.startswith("Setup cancelled at step 1 of 4 (downloading Python).")
    assert "the Python download so far (it resumes)" in text
    assert text.endswith("Press Set up to continue.")


def test_cancel_after_some_steps_lists_the_finished_ones():
    progress, _clock = _progress()
    progress.start("torch")
    progress.finish(False, cancelled=True)
    text = progress.cancelledText()
    assert "the finished steps (downloading Python, checking and unpacking Python)" in text
    assert "pip's cache" in text


# ------------------------------------------------------------------ bytes, speed, ETA


def test_download_speed_is_measured_and_the_time_left_follows_it():
    progress, clock = _progress()
    progress.start("python-download")
    progress.fileBytes(0, 35 * MB)
    for _ in range(5):
        clock.tick(1)
        progress.fileBytes(progress.current().fileDone + 2 * MB, 35 * MB)
    assert progress.speed() == pytest.approx(2 * MB)
    step = progress.current()
    assert step.bytesDone == 10 * MB and step.exact
    # 25 MB at 2 MB/s, then unpack 15 s, torch 2900 MB + 150 s, nnU-Net 160 MB + 60 s,
    # work scaled by nominal 5 MB/s over measured 2 MB/s = 2.5.
    expected = 25 / 2 + 15 * 2.5 + 2900 / 2 + 150 * 2.5 + 160 / 2 + 60 * 2.5
    assert progress.secondsLeft() == pytest.approx(expected)
    assert progress.fraction() == pytest.approx(10 / 35)
    assert progress.detail() == "downloading 10 MB of 35 MB, 2.0 MB/s"


def test_a_resumed_download_does_not_count_its_old_bytes_as_speed():
    progress, clock = _progress()
    progress.start("python-download")
    progress.fileBytes(30 * MB, 35 * MB)  # resumed at 30 MB
    clock.tick(2)
    progress.fileBytes(31 * MB, 35 * MB)
    assert progress.speed() == pytest.approx(0.5 * MB)


def test_the_scale_is_bounded():
    progress, clock = _progress()
    progress.start("python-download")
    progress.fileBytes(0, 35 * MB)
    clock.tick(10)
    progress.fileBytes(1e3, 35 * MB)  # 100 B/s: very slow
    assert progress.scale() == setupsteps.SCALE_MAX
    progress2, clock2 = _progress()
    progress2.start("python-download")
    progress2.fileBytes(0, 35 * MB)
    clock2.tick(1)
    progress2.fileBytes(35 * MB, 35 * MB)  # 35 MB/s: fast
    assert progress2.scale() == setupsteps.SCALE_MIN


def test_before_any_measure_the_nominal_speed_is_used():
    progress, _clock = _progress()
    assert progress.speed() is None and progress.scale() == 1.0
    total = setupsteps.expectedSeconds(progress.steps)
    assert progress.secondsLeft() == pytest.approx(total)


def test_a_work_step_shows_working_and_the_elapsed_time_never_a_percentage():
    progress, clock = _progress()
    progress.start("python-unpack")
    clock.tick(7)
    assert progress.fraction() is None
    assert progress.detail() == "working... 0:07 (usually about 1 min)"
    assert progress.stepSecondsLeft(progress.current()) == pytest.approx(8)
    clock.tick(60)
    assert progress.overdue()
    assert progress.detail() == "working... 1:07 (taking longer than usual)"
    assert progress.stepSecondsLeft(progress.current()) == 0


def test_pip_downloads_add_up_across_files_and_reset_per_file():
    progress, clock = _progress()
    progress.start("torch")
    progress.fileStarted(900 * MB)
    progress.fileBytes(0, 899_700_000)
    clock.tick(10)
    progress.fileBytes(899_700_000, 899_700_000)
    progress.fileStarted(700 * MB)
    progress.fileBytes(0, 700 * MB)
    clock.tick(5)
    progress.fileBytes(350 * MB, 700 * MB)
    step = progress.current()
    assert step.bytesDone == pytest.approx(899_700_000 + 350 * MB)
    assert not step.exact and progress.fraction() is None
    assert progress.detail().startswith("downloading 1.2 GB of about 2.9 GB")
    progress.workPhase()
    assert step.phase == "work" and step.bytesDone == pytest.approx(899_700_000 + 700 * MB)


def test_pip_without_raw_progress_counts_each_file_when_the_next_starts():
    progress, clock = _progress()
    progress.start("torch")
    progress.fileStarted(100 * MB)
    clock.tick(10)
    progress.fileStarted(50 * MB)
    assert progress.current().bytesDone == 100 * MB
    assert progress.speed() == pytest.approx(10 * MB)
    clock.tick(5)
    progress.workPhase()
    assert progress.current().bytesDone == 150 * MB


def test_a_step_without_downloads_left_counts_only_its_work():
    progress, clock = _progress()
    progress.start("nnunet")
    progress.workPhase()  # everything came from pip's cache
    clock.tick(10)
    assert progress.stepSecondsLeft(progress.current()) == pytest.approx(50)


def test_status_text_has_the_step_what_it_does_and_the_time_left():
    progress, clock = _progress()
    progress.start("python-unpack")
    clock.tick(3)
    text = progress.statusText()
    assert text.startswith("Step 2 of 4: checking and unpacking Python. Working... 0:03")
    assert text.endswith("min left.") and "About " in text


def test_formatting():
    assert setupsteps.formatBytes(2.6e9) == "2.6 GB"
    assert setupsteps.formatBytes(912e6) == "912 MB"
    assert setupsteps.formatBytes(3.4e6) == "3.4 MB"
    assert setupsteps.formatClock(125) == "2:05"
    assert setupsteps.formatMinutes(20) == "about 1 min"
    assert setupsteps.formatMinutes(7 * 60) == "about 7 min"
    assert setupsteps.formatMinutes(23 * 60) == "about 25 min"


# ------------------------------------------------------------------ before starting


def test_expected_text_gives_a_range_and_the_size():
    text = setupsteps.expectedText(_steps())
    assert text == "about 9 to 25 min on a typical connection, about 3.1 GB"
    assert setupsteps.expectedText([]) == ""
    assert "\u2013" not in text  # no en dash in the panel's text (#446)


def test_steps_for_plans_cover_python_torch_and_nnunet():
    info = device.DeviceInfo(platform="linux", nvidiaGpu=True, driverVersion="560.35",
                             cudaWheelTag="cu126")
    plans = [device.standaloneInstallPlan("/tmp/x"),
             device.torchInstallPlan(info, usePyTorchUtils=False),
             device.nnunetInstallPlan("2.8.1")]
    steps = setupsteps.stepsForPlans(plans)
    assert [s.key for s in steps] == [standalone.STEP_DOWNLOAD, standalone.STEP_UNPACK,
                                     standalone.STEP_VENV, "torch", "nnunet"]
    assert steps[3].title == "PyTorch for NVIDIA GPU (CUDA 12.6)"
    assert steps[3].downloadBytes == device.TORCH_DOWNLOAD_MB[("linux", "cu126")] * MB
    assert steps[4].title == "nnU-Net 2.8.1"
    assert steps[0].singleFile and steps[0].downloadBytes == standalone.DOWNLOAD_MB * MB
    expected = setupsteps.expectedText(steps)
    assert expected.startswith("about 9 to 25 min")


def test_a_cpu_setup_is_expected_to_be_short():
    info = device.DeviceInfo(platform="linux")
    steps = setupsteps.stepsForPlans([device.torchInstallPlan(info, usePyTorchUtils=False),
                                      device.nnunetInstallPlan("2.8.1")])
    assert steps[0].title == "PyTorch (CPU)"
    assert setupsteps.expectedText(steps).startswith("about 2 to 5 min")


# ------------------------------------------------------------------ pip's output


def test_pip_output_feeds_the_progress_and_keeps_raw_lines_out_of_the_log():
    progress, clock = _progress()
    progress.start("torch")
    pip = setupsteps.PipOutput(progress)
    log = pip.feed("Collecting torch\n  Downloading torch-2.9.1+cu126-cp312-cp312-manylinux_"
                   "2_28_x86_64.whl.metadata (30 kB)\nDownloading torch-2.9.1+cu126-cp312-"
                   "cp312-manylinux_2_28_x86_64.whl (899.7 MB)\nProgress 0 of 899700000\nProg")
    assert log[0] == "Collecting torch" and len(log) == 3
    assert progress.current().fileTotal == 899700000
    clock.tick(2)
    log = pip.feed("ress 10000000 of 899700000\nProgress 20000000 of 899700000\n")
    assert log == [] and progress.current().bytesDone == 20000000
    assert progress.speed() == pytest.approx(10000000)
    log = pip.feed("Installing collected packages: torch\r\n")
    assert log == ["Installing collected packages: torch"]
    assert progress.current().phase == "work"
    assert pip.feed("Successfully installed torch") == []
    assert pip.flush() == ["Successfully installed torch"]


def test_pip_output_without_a_progress_still_passes_the_log_through():
    pip = setupsteps.PipOutput(None)
    assert pip.feed("a\nProgress 1 of 2\nb\n") == ["a", "b"]


# ------------------------------------------------------------------ device and standalone


def test_raw_progress_is_asked_only_of_pip_24_1_and_newer():
    assert device.pipHasRawProgress("24.1")
    assert device.pipHasRawProgress("25.3")
    assert not device.pipHasRawProgress("24.0")
    assert not device.pipHasRawProgress(None)
    plan = device.nnunetInstallPlan("2.8.1")
    assert plan.commandLines("py", rawProgress=True)[-1][-2:] == ["--progress-bar", "raw"]
    assert "--progress-bar" not in plan.commandLines("py")[-1]


def test_raw_progress_is_not_added_to_an_uninstall():
    info = device.DeviceInfo(platform="linux", torchInstalled=True, torchVersion="2.4.0",
                             nvidiaGpu=True, driverVersion="560.35", cudaWheelTag="cu126")
    plan = device.torchInstallPlan(info, usePyTorchUtils=False)
    cmds = plan.commandLines("py", rawProgress=True)
    assert cmds[0] == ["py", "-m", "pip", "uninstall", "-y", "torch"]
    assert cmds[1][-2:] == ["--progress-bar", "raw"]


def test_pip_version_is_read_from_pip():
    def run(args, timeout, env=None):
        assert args[1:] == ["-m", "pip", "--version"]
        return 0, "pip 25.3 from /x/site-packages/pip (python 3.12)\n"
    assert device.pipVersion("py", runCmd=run) == "25.3"
    assert device.pipVersion("py", runCmd=lambda a, t, e=None: (1, "")) is None


def test_the_probe_reports_pip():
    assert '"pipVersion"' in device._TORCH_PROBE


def test_torch_sizes_cover_every_cuda_wheel_on_linux_and_windows():
    for tag, _linux, _win in device.CUDA_WHEELS:
        for platform in ("linux", "windows"):
            assert (platform, tag) in device.TORCH_DOWNLOAD_MB, (platform, tag)
    assert device.torchDownloadMB("linux", "cu999") == device.TORCH_DOWNLOAD_MB_CUDA
    assert device.torchDownloadMB("macos", None) == device.TORCH_DOWNLOAD_MB[("macos", "cpu")]
