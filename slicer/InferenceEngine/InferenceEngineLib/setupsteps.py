"""Set up as named steps, with a time-left estimate and the finish message (D75, #485).

*Set up* can take a long time on Slicer 5.8: the module's own Python, then PyTorch
(about 3 GB with CUDA) and nnU-Net. This module turns the install plans into steps the
panel shows ("Step 4 of 5: PyTorch for NVIDIA GPU (CUDA 12.6)"), tracks bytes and
speed, and estimates the time left:

* **Downloads**: bytes done and total, and the speed measured over the last
  ``SPEED_WINDOW_S`` seconds. The total is the server's or pip's where they give it
  (``Content-Length``, pip's ``Downloading x.whl (899.7 MB)`` line and its
  ``--progress-bar raw`` lines), else the size the plan carries
  (``device.TORCH_DOWNLOAD_MB`` and ``standalone.DOWNLOAD_MB``, kept next to the pins).
* **Steps with no byte count** (unpacking, the venv, pip installing): the plan's
  typical duration, scaled by how the measured speed compares with
  ``NOMINAL_BYTES_PER_S``, shown as "about N min". Never a percentage: the panel says
  "working..." with the elapsed time.
* **Before starting**: ``expectedText`` ("about 10 to 25 min on a typical connection,
  about 3.2 GB").

``SetupProgress`` is fed from the UI thread (pip's output) and from a worker thread
(the Python download), so every method takes its lock. The clock is injectable: plain
pytest drives it with a fake one.

Python 3.9-clean, stdlib only, no slicer or qt import.
"""

import math
import re
import threading
import time
from typing import Callable, List, Optional, Sequence, Tuple

#: "A typical connection" (40 Mbit/s): the speed the expected times are worked out at.
NOMINAL_BYTES_PER_S = 5e6
#: Work steps take their typical time times nominal/measured speed, within these bounds.
SCALE_MIN = 0.5
SCALE_MAX = 3.0
#: The speed is measured over this many seconds of samples.
SPEED_WINDOW_S = 15.0
#: The expected range before starting: the estimate at these multiples of nominal speed.
RANGE_FAST = 1.5
RANGE_SLOW = 1.0 / 1.5

PENDING = "pending"
RUNNING = "running"
DONE = "done"
FAILED = "failed"
CANCELLED = "cancelled"

MB = 1e6


class Step:
    """One named step of Set up.

    ``downloadBytes``: what it is expected to download (an estimate, replaced by the real
    sizes as they are known). ``workSeconds``: its typical duration after the download,
    at nominal speed. ``kept``: what Cancel leaves behind, for the cancelled message."""

    def __init__(self, key: str, title: str, downloadBytes: float = 0.0,
                 workSeconds: float = 0.0, kept: str = "", singleFile: bool = False):
        self.key = key
        self.title = title
        self.downloadBytes = float(downloadBytes or 0.0)
        self.workSeconds = float(workSeconds or 0.0)
        self.kept = kept
        #: One file, whose size the server gives (the Python archive): a bar may show it.
        self.singleFile = singleFile
        self.state = PENDING
        self.skipped = False
        #: "download" while bytes are expected, then "work".
        self.phase = "download" if self.downloadBytes > 0 else "work"
        self.startedAt = None  # type: Optional[float]
        self.workStartedAt = None  # type: Optional[float]
        self.finishedAt = None  # type: Optional[float]
        #: Bytes of files finished in this step, and the file in progress.
        self.bytesBase = 0.0
        self.fileDone = 0.0
        self.fileTotal = 0.0
        self.fileReports = 0
        #: Sizes the server or pip gave, summed (0: none known yet).
        self.knownBytes = 0.0
        #: The total is exact: a single-file step whose size the server gave.
        self.exact = False

    @property
    def bytesDone(self) -> float:
        return self.bytesBase + self.fileDone

    @property
    def expectedBytes(self) -> float:
        """The best total: the larger of the estimate and what is known so far."""
        known = self.knownBytes if self.exact else max(self.knownBytes, self.downloadBytes)
        return max(known, self.bytesDone)

    def __repr__(self) -> str:
        return "Step(%r, %s)" % (self.key, self.state)


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def formatBytes(n: float) -> str:
    """``912 MB``, ``2.6 GB`` (decimal, as pip and the browser show them)."""
    n = float(n or 0)
    if n >= 1e9:
        return "%.1f GB" % (n / 1e9)
    if n >= 10 * MB:
        return "%d MB" % round(n / MB)
    if n >= MB:
        return "%.1f MB" % (n / MB)
    return "%d kB" % max(0, round(n / 1e3))


def formatClock(seconds: float) -> str:
    """``0:42``, ``12:05``."""
    s = max(0, int(seconds))
    return "%d:%02d" % (s // 60, s % 60)


def formatMinutes(seconds: float) -> str:
    """``about 1 min``, ``about 7 min``, ``about 25 min`` (fives above 20)."""
    minutes = max(1, int(math.ceil(max(0.0, seconds) / 60.0 - 0.25)))
    if minutes > 20:
        minutes = int(5 * round(minutes / 5.0))
    return "about %d min" % minutes


def _roundRange(low: float, high: float) -> Tuple[int, int]:
    lo = max(1, int(math.floor(low / 60.0)))
    hi = max(lo + 1, int(math.ceil(high / 60.0)))
    if lo >= 10:
        lo = int(5 * math.floor(lo / 5.0))
    if hi >= 10:
        hi = int(5 * math.ceil(hi / 5.0))
    return lo, max(hi, lo + 1)


def expectedSeconds(steps: Sequence[Step], speed: float = NOMINAL_BYTES_PER_S,
                    nominal: float = NOMINAL_BYTES_PER_S) -> float:
    """How long ``steps`` take at ``speed`` bytes per second."""
    scale = min(SCALE_MAX, max(SCALE_MIN, nominal / max(1.0, speed)))
    return sum(s.downloadBytes / max(1.0, speed) + s.workSeconds * scale for s in steps)


def expectedText(steps: Sequence[Step]) -> str:
    """``about 10 to 25 min on a typical connection, about 3.2 GB``, for the Set up button's
    tooltip and its confirmation, before anything has started."""
    if not steps:
        return ""
    low = expectedSeconds(steps, NOMINAL_BYTES_PER_S * RANGE_FAST)
    high = expectedSeconds(steps, NOMINAL_BYTES_PER_S * RANGE_SLOW)
    lo, hi = _roundRange(low, high)
    total = sum(s.downloadBytes for s in steps)
    text = "about %d to %d min on a typical connection" % (lo, hi)
    if total > 0:
        text += ", about %s" % formatBytes(total)
    return text


def stepsForPlans(plans: Sequence[object]) -> List[Step]:
    """The steps for install plans (``device.InstallPlan``), in order. A plan names its
    own steps (``plan.steps()``: the module's own Python has three); any other plan is
    one step from its ``title``, ``downloadMB`` and ``installSeconds``."""
    out = []  # type: List[Step]
    for index, plan in enumerate(plans):
        own = getattr(plan, "steps", None)
        if callable(own):
            out.extend(own())
            continue
        out.append(Step(
            getattr(plan, "stepKey", "") or "plan%d" % index,
            getattr(plan, "title", "") or getattr(plan, "description", "") or "installing",
            downloadBytes=float(getattr(plan, "downloadMB", 0) or 0) * MB,
            workSeconds=float(getattr(plan, "installSeconds", 0) or 0),
            kept=getattr(plan, "kept", "") or ""))
    return out


class SetupProgress:
    """The steps of one Set up, their progress and the time left. Thread-safe."""

    def __init__(self, steps: Sequence[Step], clock: Optional[Callable[[], float]] = None,
                 nominal: float = NOMINAL_BYTES_PER_S):
        self.steps = list(steps)
        self.clock = clock or time.monotonic
        self.nominal = float(nominal)
        self.startedAt = None  # type: Optional[float]
        self.finishedAt = None  # type: Optional[float]
        #: "", "done", "failed" or "cancelled".
        self.outcome = ""
        self.message = ""
        self._lock = threading.RLock()
        #: (time, bytes downloaded in this Set up) samples, for the speed.
        self._samples = []  # type: List[Tuple[float, float]]
        self._downloaded = 0.0
        self._lastSpeed = None  # type: Optional[float]

    # ------------------------------------------------------------ state

    @property
    def running(self) -> bool:
        return self.startedAt is not None and not self.outcome

    def begin(self) -> None:
        with self._lock:
            self.startedAt = self.clock()

    def current(self) -> Optional[Step]:
        with self._lock:
            for step in self.steps:
                if step.state == RUNNING:
                    return step
            return None

    def stepNumber(self, step: Optional[Step]) -> int:
        return self.steps.index(step) + 1 if step in self.steps else 0

    def _find(self, key: str) -> Optional[Step]:
        for step in self.steps:
            if step.key == key:
                return step
        return None

    def start(self, key: str) -> None:
        """Step ``key`` runs now. The running one, and any before ``key`` not done (Set up
        found them done already, e.g. a resumed download), are done."""
        with self._lock:
            step = self._find(key)
            if step is None or step.state == RUNNING:
                return
            now = self.clock()
            if self.startedAt is None:
                self.startedAt = now
            for other in self.steps:
                if other is step:
                    break
                if other.state in (PENDING, RUNNING):
                    other.skipped = other.state == PENDING
                    self._close(other, now)
            for other in self.steps:
                if other is not step and other.state == RUNNING:
                    self._close(other, now)
            step.state = RUNNING
            step.startedAt = now
            if step.phase == "work":
                step.workStartedAt = now
            self._sample(now)

    def _close(self, step: Step, now: float, state: str = DONE) -> None:
        if step.state == RUNNING and step.fileDone < step.fileTotal and state == DONE:
            # The file finished without a last report (pip without raw progress).
            self._count(step.fileTotal - step.fileDone)
            step.fileDone = step.fileTotal
        step.state = state
        step.finishedAt = now
        if step.startedAt is None:
            step.startedAt = now

    def fileStarted(self, totalBytes: float = 0.0) -> None:
        """The running step starts downloading a file of ``totalBytes`` (0: unknown). The
        file before it is finished: without byte reports (pip without raw progress) its
        size counts as downloaded now."""
        with self._lock:
            step = self.current()
            if step is None:
                return
            now = self.clock()
            self._endFile(step)
            step.fileTotal = float(totalBytes or 0)
            step.knownBytes += step.fileTotal
            if step.phase != "download":
                step.phase = "download"
            self._sample(now)

    def _endFile(self, step: Step) -> None:
        if step.fileTotal > step.fileDone:
            self._count(step.fileTotal - step.fileDone)
            step.fileDone = step.fileTotal
        step.bytesBase += step.fileDone
        step.fileDone = 0.0
        step.fileTotal = 0.0
        step.fileReports = 0

    def fileBytes(self, done: float, total: float = 0.0) -> None:
        """Bytes of the running step's current file: ``done`` of ``total`` (0: unknown).
        A first report starting a file (``fileStarted`` not called) opens it; the first
        report is not counted towards the speed (a resumed download starts part way)."""
        with self._lock:
            step = self.current()
            if step is None:
                return
            now = self.clock()
            done = float(done or 0)
            total = float(total or 0)
            if step.fileReports and done < step.fileDone:
                self._endFile(step)  # pip moved on to its next file
            if total and total != step.fileTotal:
                step.knownBytes += total - step.fileTotal
                step.fileTotal = total
            if step.fileReports or step.fileDone:
                self._count(max(0.0, done - step.fileDone))
            step.fileDone = done
            step.fileReports += 1
            if step.phase != "download":
                step.phase = "download"
            if step.singleFile and total:
                step.exact = True
            self._sample(now)

    def workPhase(self) -> None:
        """The running step's downloads are over; it is unpacking or installing now."""
        with self._lock:
            step = self.current()
            if step is None or step.phase == "work":
                return
            now = self.clock()
            self._endFile(step)
            step.phase = "work"
            step.workStartedAt = now
            self._sample(now)

    def finish(self, ok: bool, message: str = "", cancelled: bool = False) -> None:
        """Set up is over: all done, or failed (or cancelled) at the running step."""
        with self._lock:
            now = self.clock()
            self.finishedAt = now
            self.message = message
            if ok:
                for step in self.steps:
                    if step.state in (PENDING, RUNNING):
                        step.skipped = step.state == PENDING
                        self._close(step, now)
                self.outcome = "done"
                return
            self.outcome = "cancelled" if cancelled else "failed"
            step = self.current()
            if step is not None:
                self._close(step, now, CANCELLED if cancelled else FAILED)
            elif not cancelled:
                for step in self.steps:
                    if step.state == PENDING:
                        self._close(step, now, FAILED)
                        break

    # ------------------------------------------------------------ speed and time left

    def _count(self, n: float) -> None:
        self._downloaded += max(0.0, n)

    def _sample(self, now: float) -> None:
        self._samples.append((now, self._downloaded))
        while len(self._samples) > 2 and now - self._samples[0][0] > SPEED_WINDOW_S:
            self._samples.pop(0)
        speed = self._windowSpeed()
        if speed is not None:
            self._lastSpeed = speed

    def _windowSpeed(self) -> Optional[float]:
        if len(self._samples) < 2:
            return None
        (t0, b0), (t1, b1) = self._samples[0], self._samples[-1]
        if t1 - t0 < 1.0 or b1 <= b0:
            return None
        return (b1 - b0) / (t1 - t0)

    def speed(self) -> Optional[float]:
        """Bytes per second, measured over the last ``SPEED_WINDOW_S`` (the last measure
        when nothing is downloading); None before anything was measured."""
        with self._lock:
            return self._lastSpeed

    def scale(self) -> float:
        """Typical durations times this: nominal over measured speed, within bounds."""
        speed = self.speed()
        if not speed:
            return 1.0
        return min(SCALE_MAX, max(SCALE_MIN, self.nominal / speed))

    def _workLeft(self, step: Step, now: float) -> float:
        work = step.workSeconds * self.scale()
        if step.state == RUNNING and step.phase == "work" and step.workStartedAt is not None:
            work = max(0.0, work - (now - step.workStartedAt))
        return work

    def stepSecondsLeft(self, step: Step) -> float:
        with self._lock:
            if step.state not in (PENDING, RUNNING):
                return 0.0
            now = self.clock()
            speed = self.speed() or self.nominal
            download = 0.0
            if step.phase == "download":
                download = max(0.0, step.expectedBytes - step.bytesDone) / speed
            return download + self._workLeft(step, now)

    def secondsLeft(self) -> float:
        with self._lock:
            return sum(self.stepSecondsLeft(s) for s in self.steps)

    def overdue(self, step: Optional[Step] = None) -> bool:
        """The running step's work has taken longer than its typical time."""
        with self._lock:
            step = step or self.current()
            if step is None or step.phase != "work" or step.workStartedAt is None:
                return False
            return self.clock() - step.workStartedAt > step.workSeconds * self.scale()

    def elapsed(self) -> float:
        with self._lock:
            if self.startedAt is None:
                return 0.0
            return (self.finishedAt or self.clock()) - self.startedAt

    def fraction(self) -> Optional[float]:
        """The running download's done fraction, only when its total is exact (one file,
        size from the server); None otherwise: no fake percentage."""
        with self._lock:
            step = self.current()
            if step is None or step.phase != "download" or not step.exact:
                return None
            total = step.expectedBytes
            return min(1.0, step.bytesDone / total) if total else None

    # ------------------------------------------------------------ text

    def headline(self) -> str:
        """``Step 4 of 5: PyTorch for NVIDIA GPU (CUDA 12.6)``."""
        with self._lock:
            step = self.current()
            if step is None:
                return ""
            return "Step %d of %d: %s" % (self.stepNumber(step), len(self.steps), step.title)

    def detail(self) -> str:
        """What the running step is doing: bytes and speed, or "working..." and the time."""
        with self._lock:
            step = self.current()
            if step is None:
                return ""
            now = self.clock()
            if step.phase == "download":
                text = "downloading %s of %s%s" % (
                    formatBytes(step.bytesDone), "" if step.exact else "about ",
                    formatBytes(step.expectedBytes))
                speed = self._windowSpeed()
                if speed:
                    text += ", %s/s" % formatBytes(speed)
                return text
            since = step.workStartedAt if step.workStartedAt is not None else now
            text = "working... %s" % formatClock(now - since)
            if step.workSeconds > 0:
                if self.overdue(step):
                    text += " (taking longer than usual)"
                else:
                    text += " (usually %s)" % formatMinutes(step.workSeconds * self.scale())
            return text

    def statusText(self) -> str:
        """The panel's progress line: step, what it is doing, and the time left."""
        with self._lock:
            head = self.headline()
            if not head:
                return ""
            left = self.secondsLeft()
            tail = _cap("%s left." % formatMinutes(left)) if left >= 30 else "Almost done."
            return "%s. %s. %s" % (head, _cap(self.detail()), tail)

    def stepsText(self) -> List[str]:
        """One line per step: done (with its time), running, failed or still to do."""
        with self._lock:
            lines = []
            for number, step in enumerate(self.steps, 1):
                if step.state == DONE:
                    took = "" if step.skipped else " (%s)" % formatClock(
                        (step.finishedAt or 0) - (step.startedAt or 0))
                    mark, end = "\u2713", took if not step.skipped else " (already done)"
                elif step.state == RUNNING:
                    mark, end = "\u25b6", ""
                elif step.state == FAILED:
                    mark, end = "\u2717", " (failed)"
                elif step.state == CANCELLED:
                    mark, end = "\u2717", " (cancelled)"
                else:
                    mark, end = "\u25cb", ""
                lines.append("%s %d. %s%s" % (mark, number, step.title, end))
            return lines

    def finishedText(self) -> str:
        """``Setup finished in 12 min. You can run models now.``"""
        minutes = int(round(self.elapsed() / 60.0))
        took = "less than 1 min" if minutes < 1 else "%d min" % minutes
        return "Setup finished in %s. You can run models now." % took

    def _stoppedAt(self) -> Optional[Step]:
        for step in self.steps:
            if step.state in (FAILED, CANCELLED):
                return step
        return None

    def failedText(self, reason: str = "", fix: str = "") -> str:
        """``Setup failed at step 4 of 5 (PyTorch ...): reason. fix. The full log is under
        Details.``"""
        with self._lock:
            step = self._stoppedAt()
            where = ""
            if step is not None:
                where = " at step %d of %d (%s)" % (self.stepNumber(step), len(self.steps),
                                                   step.title)
            parts = ["Setup failed%s." % where]
            for extra in (reason, fix):
                extra = (extra or "").strip()
                if extra:
                    parts.append(extra if extra.endswith(".") else extra + ".")
            parts.append("The full log is under Details.")
            return " ".join(parts)

    def cancelledText(self) -> str:
        """What Cancel stopped and what it kept."""
        with self._lock:
            step = self._stoppedAt()
            where = ""
            if step is not None:
                where = " at step %d of %d (%s)" % (self.stepNumber(step), len(self.steps),
                                                   step.title)
            done = [s.title for s in self.steps if s.state == DONE]
            kept = []
            if done:
                kept.append("the finished steps (%s)" % ", ".join(done))
            if step is not None and step.kept:
                kept.append(step.kept)
            text = "Setup cancelled%s." % where
            if kept:
                text += " Kept: %s." % "; ".join(kept)
            return text + " Press Set up to continue."


# ------------------------------------------------------------------ pip's output

_PROGRESS = re.compile(r"^Progress (\d+) of (\d+)\s*$")
_DOWNLOADING = re.compile(r"^\s*Downloading\s+(\S+)\s+\(([\d.]+)\s*(bytes|kB|KB|MB|GB)\)\s*$")
_UNITS = {"bytes": 1.0, "kB": 1e3, "KB": 1e3, "MB": 1e6, "GB": 1e9}


def parseSize(number: str, unit: str) -> float:
    return float(number) * _UNITS.get(unit, 1.0)


class PipOutput:
    """Reads pip's output for a ``SetupProgress``: ``Downloading x.whl (899.7 MB)`` starts
    a file, ``Progress a of b`` (``--progress-bar raw``, pip 24.1+) reports its bytes, and
    ``Installing collected packages`` ends the downloads. ``feed`` takes raw chunks (lines
    can be split across them) and returns the lines for the log, without the raw progress
    ones, which would flood it."""

    def __init__(self, progress: Optional[SetupProgress]):
        self.progress = progress
        self._partial = ""

    def feed(self, text: str) -> List[str]:
        text = self._partial + (text or "").replace("\r\n", "\n").replace("\r", "\n")
        lines = text.split("\n")
        self._partial = lines.pop()
        return [line for line in (self._line(raw) for raw in lines) if line is not None]

    def flush(self) -> List[str]:
        rest, self._partial = self._partial, ""
        line = self._line(rest) if rest else None
        return [line] if line is not None else []

    def _line(self, line: str) -> Optional[str]:
        progress = self.progress
        match = _PROGRESS.match(line.strip())
        if match:
            if progress is not None:
                progress.fileBytes(int(match.group(1)), int(match.group(2)))
            return None
        if progress is not None:
            dl = _DOWNLOADING.match(line)
            if dl and not dl.group(1).endswith(".metadata"):
                progress.fileStarted(parseSize(dl.group(2), dl.group(3)))
            elif line.startswith("Installing collected packages"):
                progress.workPhase()
        return line.rstrip()
