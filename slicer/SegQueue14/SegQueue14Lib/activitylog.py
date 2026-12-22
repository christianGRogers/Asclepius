"""The module's side of annotator activity (D63, protocol 22), free of Slicer, Qt
and VTK so pytest checks it.

* ``open_kind``: how a case came to be opened, for ``assignment/{id}/open``.
* ``DraftUploads``: when the latest autosaved draft may go to the server -- at
  most once every ``DRAFT_UPLOAD_MIN_SECONDS`` per assignment, only after a
  change, and again after a failure (silently) once the interval has passed.
* What the reviewer's "Logins and live sessions" tables show: durations, US
  Eastern times, the draft label, and the sort the header clicks ask for.

The active-time counter itself is ``segqueue14.activity.ActiveMinutes``, shared
with the server's rules. Python 3.9-clean.
"""

import datetime
import time

from segqueue14 import activity as act


def open_kind(assignment, fresh=False, recalled=False):
    """``new`` for a case just served by /next (``fresh``), ``recall`` for one
    taken back from "My submissions", ``reopen`` for one an admin reopened from
    the annotator's own read, ``revise`` for one a reviewer sent back, and
    ``resume`` for anything else picked up again."""
    if recalled or bool(getattr(assignment, "recalled", False)):
        return act.OPEN_RECALL
    if bool(getattr(assignment, "start_from_own", False)):
        return act.OPEN_REOPEN
    if getattr(assignment, "state", "") == "rejected":
        return act.OPEN_REVISE
    if fresh:
        return act.OPEN_NEW
    return act.OPEN_RESUME


class DraftUploads:
    """Which assignments have a draft waiting to go up, and whether now is a time
    it may. Read and written on the UI thread only; the upload itself runs on a
    worker (``background.Background``)."""

    def __init__(self, interval=act.DRAFT_UPLOAD_MIN_SECONDS):
        self.interval = float(interval)
        self._dirty = set()
        self._attempted = {}
        self._inFlight = set()

    def changed(self, assignmentId):
        """The autosave just wrote a new draft for it."""
        self._dirty.add(assignmentId)

    def due(self, assignmentId, now=None):
        """Whether to start an upload now: changed since the last success, none
        running, and the interval passed since the last attempt."""
        now = time.time() if now is None else now
        if assignmentId not in self._dirty or assignmentId in self._inFlight:
            return False
        last = self._attempted.get(assignmentId)
        return last is None or now - last >= self.interval

    def started(self, assignmentId, now=None):
        self._attempted[assignmentId] = time.time() if now is None else now
        self._inFlight.add(assignmentId)
        # A change during the upload makes it dirty again; this one is taken.
        self._dirty.discard(assignmentId)

    def finished(self, assignmentId, ok):
        """The worker's answer. A failure leaves it dirty, to retry later."""
        self._inFlight.discard(assignmentId)
        if not ok:
            self._dirty.add(assignmentId)

    def forget(self, assignmentId):
        """Submitted, released or closed for good: nothing more to send."""
        self._dirty.discard(assignmentId)
        self._attempted.pop(assignmentId, None)


# ------------------------------------------------------------- the tables


def duration(seconds):
    """``2 h 05 m``, ``14 m``, ``0 m``; ``--`` for nothing."""
    if seconds is None:
        return "--"
    minutes = int(max(0, seconds)) // 60
    hours, minutes = divmod(minutes, 60)
    if hours:
        return "{} h {:02d} m".format(hours, minutes)
    return "{} m".format(minutes)


def eastern(seconds):
    """Unix seconds as ``2026-12-21 14:32 ET`` (America/Toronto), ``--`` for none."""
    if seconds is None:
        return "--"
    utc = datetime.datetime.fromtimestamp(float(seconds), datetime.timezone.utc)
    local = utc + act.toronto_offset(utc)
    return local.strftime("%Y-%m-%d %H:%M") + " ET"


def draft_label(saved_at):
    """What the scene says while a reviewer looks at a draft."""
    return "DRAFT, not submitted, saved {}".format(eastern(saved_at))


#: The annotator table's columns: header, the row's field, and how it is shown.
ANNOTATOR_COLUMNS = (
    ("", "online_now", lambda v: "\u25cf" if v else ""),
    ("Login", "login", str),
    ("Last login", "last_login", eastern),
    ("Last active", "last_active", eastern),
    ("Active (week)", "active_week", duration),
    ("Active (all)", "active_total", duration),
    ("Online (week)", "online_week", duration),
    ("Cases opened", "cases_opened_total", str),
    ("Submissions", "submissions", str),
    ("Current case", "current_case", str),
)

CASE_COLUMNS = ("Case", "First opened", "Last opened", "Times", "Active", "State", "")
SESSION_COLUMNS = ("Start", "End", "Online", "Active")


def annotator_cells(row):
    """The display texts of one ``AnnotatorActivity``, in ``ANNOTATOR_COLUMNS`` order."""
    return [show(getattr(row, field)) for _, field, show in ANNOTATOR_COLUMNS]


def sort_annotators(rows, column, descending=False):
    """Rows sorted by a column's value (not its text: ``9 m`` before ``1 h``).
    Missing values always sort last; ties fall back to the login."""
    field = ANNOTATOR_COLUMNS[column][1]

    def value(row):
        v = getattr(row, field)
        if isinstance(v, str):
            v = v.lower()
        return v

    present = [r for r in rows if value(r) not in (None, "")]
    absent = [r for r in rows if value(r) in (None, "")]
    present.sort(key=lambda r: r.login)
    present.sort(key=value, reverse=descending)
    absent.sort(key=lambda r: r.login)
    return present + absent


def case_cells(case):
    """The display texts of one ``OpenedCase``, without the button column."""
    return [case.case_name or case.case_id, eastern(case.first_opened),
            eastern(case.last_opened), str(case.times_opened), duration(case.active),
            case.state or "--"]


def session_cells(session):
    return [eastern(session.started_at),
            "still online" if session.ended_at is None else eastern(session.ended_at),
            duration(session.online), duration(session.active)]


def draft_openable(case):
    """Whether "Open draft (not submitted)" is offered on a case row."""
    return bool(case.has_draft and case.assignment_id
                and case.state in ("assigned", "downloaded", "rejected"))
