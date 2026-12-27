"""Run nnU-Net in a separate process, polled from Slicer's GUI thread.

``Runner.start(request)`` launches ``predict_worker.py`` with
``subprocess.Popen`` and returns at once. The widget calls ``poll()`` from a
``qt.QTimer`` (every ~200 ms); ``poll()`` never blocks: a reader thread moves
the child's output lines into a queue, and ``poll()`` drains it. Slicer never
freezes and torch/nnU-Net never load into Slicer's own process.

Progress comes from the worker's ``PROGRESS``/``MESSAGE`` lines; the outputs
from its ``RESULT <json>`` line (see predict_worker.py for the protocol).

``cancel()`` asks the child to stop (SIGTERM to its process group on posix,
CTRL_BREAK / terminate on Windows) and returns at once; if the child is still
alive ``killAfter`` seconds later, the next ``poll()`` kills it (SIGKILL to
the group). The state becomes "cancelled" once the process has exited.

Decoding: the worker writes nnU-Net's RAW output (label map, plus class
probabilities when the decoder needs them). Decoding runs afterwards,
in-process, through ``decodeOutputs(outputs, manifest)``, which the widget
calls before loading the result. That keeps decoders (module code, versioned
with the module, checked by ``manifest.checkUsable``) out of the child
process and testable without nnU-Net. For the built-in ``argmax`` decoder it
is a no-op that returns the worker's label path.

On Slicer 5.8 (Python 3.9) the worker runs in the module's own Python 3.12 (D74):
``requestFor(..., pythonExe=<its venv>, isolatedPython=True)``. The worker may use
Python 3.10+; this module, and ``predict_worker``'s import-time code that
``decodeOutputs`` uses in-process, stay 3.9-clean.

``StubRunner`` is the same runner with ``--stub``: same subprocess, same
protocol, no torch. The widget uses it when ``INFERENCE_ENGINE_STUB_RUNNER=1``
(``runnerFromEnvironment()``).

No slicer/qt/numpy import at module level.
"""

import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Union

from . import decoders
from . import predict_worker as _worker
from . import standalone

WORKER_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "predict_worker.py")
STUB_ENV = "INFERENCE_ENGINE_STUB_RUNNER"


def defaultPythonExe() -> str:
    """PythonSlicer next to sys.executable (inside Slicer), else sys.executable."""
    exeDir = os.path.dirname(sys.executable or "")
    cand = os.path.join(exeDir, "PythonSlicer.exe" if os.name == "nt" else "PythonSlicer")
    if exeDir and os.path.isfile(cand):
        return cand
    return sys.executable


def _foldsArg(folds: Union[str, List[int], None]) -> str:
    if folds is None or folds == "all" or folds == ["all"]:
        return "all"
    if isinstance(folds, str):
        return folds
    return ",".join(str(int(f)) for f in folds)


@dataclass
class RunRequest:
    inputPath: str
    outputDir: str
    modelFolder: str = ""
    folds: Union[str, List[int]] = "all"
    checkpoint: str = "checkpoint_final.pth"
    device: str = "cpu"
    needsProbabilities: bool = False
    pythonExe: str = field(default_factory=defaultPythonExe)
    # extras
    stubClasses: int = 1  # labels the stub writes (use max(manifest.labels))
    stubDelay: float = 0.0  # seconds the stub takes (tests, cancel)
    disableMirroring: bool = False  # faster, slightly less accurate (CPU)
    stepSize: float = 0.5
    # How the worker combines folds (the decoder's ``foldEnsemble``): "nnunet" (nnU-Net's
    # logit mean) or "softmax_mean" (one run per fold, softmax averaged as
    # nnUNetv2_ensemble does; D69).
    foldEnsemble: str = "nnunet"
    float32Probabilities: bool = False
    # The manifest's ``network_trainer`` (#494): the stock nnU-Net trainer whose network
    # the worker builds when the checkpoint's trainer is not installed. "" for none.
    networkTrainer: str = ""
    extraEnv: Dict[str, str] = field(default_factory=dict)
    # ``pythonExe`` is the module's own Python (D74, Slicer 5.8): the worker runs without
    # Slicer's PYTHONHOME, PYTHONPATH and library paths (``standalone.workerEnv``).
    isolatedPython: bool = False


@dataclass
class RunStatus:
    state: str  # "idle" | "running" | "done" | "failed" | "cancelled"
    progress: Optional[float] = None
    message: str = ""
    log: str = ""  # last lines of the child's output

    @property
    def finished(self) -> bool:
        return self.state in ("done", "failed", "cancelled")


class RunError(RuntimeError):
    pass


class Runner:
    """nnU-Net in a child process. One run per instance at a time."""

    stub = False
    logLines = 200
    killAfter = 5.0  # seconds between terminate and kill on cancel

    def __init__(self):
        self._reset()
        self.request: Optional[RunRequest] = None

    def _reset(self) -> None:
        self._proc: Optional[subprocess.Popen] = None
        self._queue = queue.Queue()  # lines, None at EOF
        self._reader: Optional[threading.Thread] = None
        self._log: deque = deque(maxlen=self.logLines)
        self._state = "idle"
        self._progress: Optional[float] = None
        self._message = ""
        self._error = ""
        self._result: Optional[Dict[str, Any]] = None
        self._cancelRequested = False
        self._killAt: Optional[float] = None
        self._eof = False

    # ------------------------------------------------------------ command

    def buildCommand(self, request: RunRequest) -> List[str]:
        cmd = [
            request.pythonExe or defaultPythonExe(), "-u", WORKER_SCRIPT,
            "--input", request.inputPath,
            "--output-dir", request.outputDir,
            "--device", "cuda" if request.device == "cuda" else "cpu",
            "--folds", _foldsArg(request.folds),
            "--checkpoint", request.checkpoint or "checkpoint_final.pth",
            "--step-size", str(request.stepSize),
        ]
        if request.modelFolder:
            cmd += ["--model-folder", request.modelFolder]
        if request.needsProbabilities:
            cmd.append("--probabilities")
        if request.disableMirroring:
            cmd.append("--no-mirroring")
        if request.foldEnsemble and request.foldEnsemble != "nnunet":
            cmd += ["--fold-ensemble", request.foldEnsemble]
        if request.float32Probabilities:
            cmd.append("--float32-probabilities")
        if request.networkTrainer:
            cmd += ["--network-trainer", request.networkTrainer]
        if self.stub:
            cmd += ["--stub", "--stub-classes", str(max(1, int(request.stubClasses))),
                    "--stub-delay", str(float(request.stubDelay))]
        return cmd

    def buildEnv(self, request: RunRequest) -> Dict[str, str]:
        env = standalone.workerEnv() if request.isolatedPython else dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        # nnU-Net warns on import when these are unset; prediction does not use them.
        for key in ("nnUNet_raw", "nnUNet_preprocessed", "nnUNet_results"):
            env.setdefault(key, request.outputDir)
        if request.device != "cuda":
            env["CUDA_VISIBLE_DEVICES"] = ""
        env.update(request.extraEnv or {})
        return env

    # ------------------------------------------------------------ lifecycle

    def start(self, request: RunRequest) -> None:
        if self._state == "running":
            raise RunError("A run is already in progress")
        self._reset()
        self.request = request
        os.makedirs(request.outputDir, exist_ok=True)
        kwargs: Dict[str, Any] = {}
        if os.name == "nt":
            kwargs["creationflags"] = (getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                                       | getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            kwargs["start_new_session"] = True
        try:
            self._proc = subprocess.Popen(
                self.buildCommand(request),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                env=self.buildEnv(request),
                cwd=request.outputDir,
                **kwargs,
            )
        except OSError as e:
            self._state = "failed"
            self._message = "Could not start the inference process: %s" % e
            raise RunError(self._message) from e
        self._state = "running"
        self._progress = 0.0
        self._message = "Starting"
        self._reader = threading.Thread(target=self._readLoop, args=(self._proc,), daemon=True)
        self._reader.start()

    def _readLoop(self, proc: subprocess.Popen) -> None:
        try:
            assert proc.stdout is not None
            for raw in iter(proc.stdout.readline, b""):
                self._queue.put(raw.decode("utf-8", "replace").rstrip("\r\n"))
        except Exception:  # noqa: BLE001
            pass
        finally:
            self._queue.put(None)

    def _handleLine(self, line: str) -> None:
        if line.startswith("PROGRESS "):
            try:
                self._progress = max(0.0, min(1.0, float(line.split(" ", 1)[1])))
            except ValueError:
                self._log.append(line)
            return
        if line.startswith("MESSAGE "):
            self._message = line[len("MESSAGE "):]
            self._log.append(line[len("MESSAGE "):])
            return
        if line.startswith("ERROR "):
            self._error = line[len("ERROR "):]
            self._log.append(line)
            return
        if line.startswith("RESULT "):
            try:
                self._result = json.loads(line[len("RESULT "):])
            except ValueError:
                self._log.append(line)
            return
        self._log.append(line)

    def _drain(self) -> None:
        while True:
            try:
                line = self._queue.get_nowait()
            except queue.Empty:
                return
            if line is None:
                self._eof = True
            else:
                self._handleLine(line)

    def poll(self) -> RunStatus:
        """Non-blocking status update."""
        if self._proc is not None and self._state == "running":
            self._drain()
            if self._cancelRequested and self._killAt is not None and time.time() >= self._killAt:
                self._kill()
                self._killAt = None
            code = self._proc.poll()
            if code is not None:
                # process gone: wait briefly for the reader to hand over the last lines
                if self._reader is not None:
                    self._reader.join(timeout=2.0)
                self._drain()
                self._finish(code)
        return self.status()

    def _finish(self, code: int) -> None:
        if self._cancelRequested:
            self._state = "cancelled"
            self._message = "Cancelled"
        elif code == 0 and self._result and self._result.get("labels"):
            self._state = "done"
            self._progress = 1.0
            self._message = "Done"
        else:
            self._state = "failed"
            if self._error:
                self._message = "Inference failed: %s" % self._error
            else:
                self._message = "Inference failed (exit code %s). See the log." % code

    def status(self) -> RunStatus:
        return RunStatus(self._state, self._progress, self._message, "\n".join(self._log))

    def wait(self, timeout: Optional[float] = None, interval: float = 0.05) -> RunStatus:
        """Poll until finished (tests and scripts; the widget uses a QTimer)."""
        deadline = None if timeout is None else time.time() + timeout
        st = self.poll()
        while not st.finished:
            if deadline is not None and time.time() > deadline:
                raise RunError("Timed out waiting for the inference process")
            time.sleep(interval)
            st = self.poll()
        return st

    def cancel(self) -> None:
        """Ask the child to stop; returns at once. poll() kills it after killAfter s."""
        if self._proc is None or self._state != "running":
            return
        self._cancelRequested = True
        self._message = "Cancelling"
        self._killAt = time.time() + self.killAfter
        self._terminate()

    def _terminate(self) -> None:
        proc = self._proc
        if proc is None or proc.poll() is not None:
            return
        try:
            if os.name == "nt":
                try:
                    proc.send_signal(signal.CTRL_BREAK_EVENT)  # type: ignore[attr-defined]
                except Exception:  # noqa: BLE001
                    proc.terminate()
            else:
                os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.terminate()
            except OSError:
                pass

    def _kill(self) -> None:
        proc = self._proc
        if proc is None or proc.poll() is not None:
            return
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if proc.poll() is None:
                    proc.kill()
            else:
                os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.kill()
            except OSError:
                pass

    def result(self) -> Dict[str, Optional[str]]:
        """Outputs of a finished run: {"labels": path, "probabilities": path|None, ...}."""
        if self._state != "done" or not self._result:
            raise RunError("No result: the run is %s" % self._state)
        out: Dict[str, Optional[str]] = {
            "labels": self._result.get("labels"),
            "probabilities": self._result.get("probabilities"),
        }
        for k in ("axes", "device", "seconds"):
            if k in self._result:
                out[k] = self._result[k]
        return out


class StubRunner(Runner):
    """Same subprocess and protocol, but ``predict_worker.py --stub``: no torch, no nnU-Net."""

    stub = True


def runnerFromEnvironment(env=None) -> Runner:
    """StubRunner when INFERENCE_ENGINE_STUB_RUNNER=1 (self-test), else Runner."""
    env = os.environ if env is None else env
    return StubRunner() if str(env.get(STUB_ENV, "")).strip() in ("1", "true", "yes") else Runner()


def requestFor(inputPath: str, outputDir: str, cached, device: str,
               pythonExe: Optional[str] = None, isolatedPython: bool = False) -> RunRequest:
    """Build a RunRequest from a modelcache.CachedModel (duck typed: .modelFolder, .manifest).
    ``pythonExe``/``isolatedPython``: the module's own Python on Slicer 5.8 (D74)."""
    m = cached.manifest
    decoder = decoders.get(m.decode)
    try:
        decoder.checkParams(getattr(m, "decode_params", None) or {})
    except ValueError as exc:
        raise RunError(str(exc)) from None
    labels = getattr(m, "labels", None) or {}
    try:
        stubClasses = max(int(k) for k in labels) if labels else 1
    except (TypeError, ValueError):
        stubClasses = max(1, len(labels))
    req = RunRequest(
        inputPath=inputPath,
        outputDir=outputDir,
        modelFolder=str(cached.modelFolder),
        folds=getattr(m, "folds", "all"),
        checkpoint=getattr(m, "checkpoint", None) or "checkpoint_final.pth",
        device=device,
        needsProbabilities=bool(decoder.needsProbabilities),
        stubClasses=max(1, stubClasses),
        # The decoder's run recipe (D69): how folds are combined, whether test-time
        # mirroring runs, and the probabilities' precision.
        disableMirroring=not getattr(decoder, "mirroring", True),
        foldEnsemble=getattr(decoder, "foldEnsemble", "nnunet") or "nnunet",
        float32Probabilities=bool(getattr(decoder, "float32Probabilities", False)),
        networkTrainer=getattr(m, "network_trainer", "") or "",
    )
    if pythonExe:
        req.pythonExe = pythonExe
    req.isolatedPython = bool(isolatedPython)
    return req


def decodeOutputs(outputs: Dict[str, Optional[str]], manifest) -> str:
    """Apply the manifest's decoder to a finished run's outputs; return the label path to load.

    In-process (needs numpy, plus SimpleITK or nibabel for NIfTI, which Slicer
    has). A passthrough decoder (argmax) with a label map returns that path
    unchanged without reading it. Otherwise the decoded label map is written
    next to it as ``labels_decoded.<ext>`` with the same geometry.
    """
    decoder = decoders.get(manifest.decode)
    labelPath = outputs.get("labels")
    probPath = outputs.get("probabilities")
    if decoder.passthrough and labelPath and os.path.isfile(labelPath):
        return labelPath
    if decoder.needsProbabilities and not probPath:
        raise RunError("Decoder '%s' needs class probabilities, but the run wrote none"
                       % decoder.name)
    labelArray, geometry, axes = None, None, "zyx"
    if labelPath and os.path.isfile(labelPath):
        labelArray, geometry, axes = _worker.readImage(labelPath)
    probs = _worker.readProbabilities(probPath, axes) if probPath else None
    if geometry is None:
        raise RunError("The run wrote no label map to take the geometry from")
    decoded = decoder.decode(labelArray, probs, manifest)
    base = os.path.dirname(labelPath)
    ext = ".npy" if labelPath.lower().endswith(".npy") else ".nii.gz"
    outPath = os.path.join(base, _worker.LABEL_BASENAME + "_decoded" + ext)
    _worker.writeLabel(decoded, geometry, outPath)
    return outPath
