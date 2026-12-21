"""Annotator activity for reviewers (D63, protocol 22): sessions, active time, the
cases an annotator opened, and their latest unsubmitted draft.

The rules both halves must agree on live here, so the server's sums and the
module's counter can never disagree:

* **A session** begins at a login (``POST session``) or, without one, at the
  first heartbeat after a gap. Every heartbeat extends it; it ends
  ``SESSION_GAP_MINUTES`` after its last heartbeat. Its **online** time is its
  length, first contact to last.
* **Active time** is what heartbeats carry: ``activeSeconds``, the seconds of the
  interval since the module's previous heartbeat that fall in a minute with any
  segmentation edit, effect use or view interaction (``ActiveMinutes``). The
  server only ever adds them up, clamped so a wrong client cannot inflate them.
* **Online now** is a heartbeat within ``ONLINE_WINDOW_MINUTES``.
* **The week** starts Monday 00:00 America/Toronto (``week_start``), worked out
  by the US/Canada DST rule rather than ``zoneinfo``, which has no data in
  Slicer's Python on Windows.

Never a password, token or key: the server records a login, times, counts and the
module version, nothing else.

Stdlib only, Python 3.9, like the rest of the shared code.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from typing import Any, List, Optional

#: A session ends this long after its last heartbeat.
SESSION_GAP_MINUTES = 15
#: "Online now": a heartbeat within this window.
ONLINE_WINDOW_MINUTES = 10
#: How often the module heartbeats, with or without a case open (seconds).
HEARTBEAT_SECONDS = 300
#: At most one draft upload per assignment this often (seconds).
DRAFT_UPLOAD_MIN_SECONDS = 300
#: The most ``activeSeconds`` one heartbeat may carry, whatever the client says:
#: a missed heartbeat or two is fine, an hour from one call is not believable.
MAX_ACTIVE_SECONDS_PER_HEARTBEAT = 3 * HEARTBEAT_SECONDS
#: Rows per page of ``activity/annotator/{login}``: the default, and the most.
ANNOTATOR_PAGE = 50
ANNOTATOR_MAX_PAGE = 200

#: How the annotator came to open a case (``assignment/{id}/open``).
OPEN_NEW = "new"            # a case just served by /next
OPEN_RESUME = "resume"      # an open case picked up again (a restart, "Resume")
OPEN_REVISE = "revise"      # sent back by a reviewer
OPEN_RECALL = "recall"      # taken back from "My submissions"
OPEN_REOPEN = "reopen"      # reopened by an admin from the annotator's own read
OPEN_KINDS = (OPEN_NEW, OPEN_RESUME, OPEN_REVISE, OPEN_RECALL, OPEN_REOPEN)

#: The line every annotator sees under the login box (and the README says).
TRANSPARENCY_LINE = ("Reviewers can see your login times, active time, the cases "
                     "you open and your saved drafts.")


def clean_open_kind(value: Optional[Any]) -> str:
    """An open event's kind as stored; an unknown or missing one is ``resume``,
    never a refusal (an open is a record, not a request)."""
    text = str(value or "").strip().lower()
    return text if text in OPEN_KINDS else OPEN_RESUME


def clamp_active_seconds(value: Optional[Any], elapsed: Optional[float] = None) -> int:
    """``activeSeconds`` as the server adds it up: an integer from 0 to
    ``MAX_ACTIVE_SECONDS_PER_HEARTBEAT``, and no more than ``elapsed`` (the
    seconds since this session's previous contact, plus a minute of slack for
    clocks and the minute bucket the interval began in) when that is known."""
    try:
        seconds = int(float(value or 0))
    except (TypeError, ValueError):
        return 0
    cap = MAX_ACTIVE_SECONDS_PER_HEARTBEAT
    if elapsed is not None:
        cap = min(cap, max(0, int(elapsed) + 60))
    return max(0, min(seconds, cap))


# ------------------------------------------------------------------ the week


def _sunday(year: int, month: int, nth: int) -> datetime.datetime:
    first = datetime.datetime(year, month, 1, tzinfo=datetime.timezone.utc)
    return first + datetime.timedelta(days=(6 - first.weekday()) % 7 + 7 * (nth - 1))


def toronto_offset(utc: datetime.datetime) -> datetime.timedelta:
    """America/Toronto's UTC offset at ``utc``: EDT (-4 h) from 02:00 local on the
    second Sunday of March to 02:00 local on the first Sunday of November, EST
    (-5 h) otherwise -- the US/Canada rule since 2007."""
    utc = _as_utc(utc)
    starts = _sunday(utc.year, 3, 2) + datetime.timedelta(hours=7)    # 02:00 EST
    ends = _sunday(utc.year, 11, 1) + datetime.timedelta(hours=6)     # 02:00 EDT
    return datetime.timedelta(hours=-4 if starts <= utc < ends else -5)


def week_start(now: datetime.datetime) -> datetime.datetime:
    """The start of the week holding ``now``: Monday 00:00 America/Toronto, as UTC."""
    now = _as_utc(now)
    local = now + toronto_offset(now)
    monday = (local - datetime.timedelta(days=local.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0)
    # ``monday`` is local wall time carried in a UTC datetime. DST changes happen
    # on Sundays at 02:00, so the offset a few hours after Monday 00:00 local
    # (Monday 05:00 "UTC") is the offset at it.
    return monday - toronto_offset(monday + datetime.timedelta(hours=5))


def overlap_seconds(start: datetime.datetime, end: datetime.datetime,
                    lo: datetime.datetime, hi: Optional[datetime.datetime] = None) -> float:
    """Seconds of ``[start, end]`` inside ``[lo, hi]`` (``hi`` open-ended if None)."""
    start, end, lo = _as_utc(start), _as_utc(end), _as_utc(lo)
    a = max(start, lo)
    b = end if hi is None else min(end, _as_utc(hi))
    return max(0.0, (b - a).total_seconds())


def _as_utc(dt: datetime.datetime) -> datetime.datetime:
    """Mongo hands datetimes back naive; they are UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


# --------------------------------------------------------- the module's counter


class ActiveMinutes:
    """The module's active-time counter: minute buckets, one set entry per minute.

    ``mark`` is called from an event filter on every edit, effect use or view
    interaction, so it does no more than compare one integer and, once a minute,
    add one to a set. ``take`` is called on the background heartbeat path and
    returns the seconds since the previous ``take`` that fall in a marked minute.
    The minute in progress is kept, so activity later in it is counted at the next
    take rather than lost.
    """

    def __init__(self, now: Optional[float] = None) -> None:
        import time

        self._since = float(time.time() if now is None else now)
        self._minutes = set()
        self._last = None

    def mark(self, now: Optional[float] = None) -> None:
        if now is None:
            import time

            now = time.time()
        minute = int(now // 60)
        if minute != self._last:
            self._last = minute
            self._minutes.add(minute)

    def take(self, now: Optional[float] = None) -> int:
        import time

        now = float(time.time() if now is None else now)
        since, self._since = self._since, now
        if now <= since:
            return 0
        total = 0.0
        current = int(now // 60)
        for minute in list(self._minutes):
            lo, hi = minute * 60.0, minute * 60.0 + 60.0
            total += max(0.0, min(hi, now) - max(lo, since))
            if minute < current:
                self._minutes.discard(minute)
        return int(round(total))


# ----------------------------------------------------------------- responses


def _f(value: Any) -> Optional[float]:
    return None if value is None else float(value)


@dataclass
class AnnotatorActivity:
    """One row of ``activity/annotators``. Times are Unix seconds, UTC; durations
    are seconds."""

    login: str = ""
    name: str = ""
    last_login: Optional[float] = None
    last_active: Optional[float] = None
    last_seen: Optional[float] = None
    online_now: bool = False
    current_case: str = ""
    current_case_id: str = ""
    active_week: int = 0
    active_total: int = 0
    online_week: int = 0
    online_total: int = 0
    sessions_week: int = 0
    sessions_total: int = 0
    cases_opened_week: int = 0
    cases_opened_total: int = 0
    submissions: int = 0
    open_assignments: int = 0

    def to_dict(self) -> dict:
        return {
            "login": self.login, "name": self.name,
            "lastLogin": self.last_login, "lastActive": self.last_active,
            "lastSeen": self.last_seen, "onlineNow": self.online_now,
            "currentCase": self.current_case, "currentCaseId": self.current_case_id,
            "activeWeek": self.active_week, "activeTotal": self.active_total,
            "onlineWeek": self.online_week, "onlineTotal": self.online_total,
            "sessionsWeek": self.sessions_week, "sessionsTotal": self.sessions_total,
            "casesOpenedWeek": self.cases_opened_week,
            "casesOpenedTotal": self.cases_opened_total,
            "submissions": self.submissions, "openAssignments": self.open_assignments,
        }

    @classmethod
    def from_dict(cls, data: dict) -> AnnotatorActivity:
        g = data.get
        return cls(
            login=str(g("login", "") or ""), name=str(g("name", "") or ""),
            last_login=_f(g("lastLogin")), last_active=_f(g("lastActive")),
            last_seen=_f(g("lastSeen")), online_now=bool(g("onlineNow", False)),
            current_case=str(g("currentCase", "") or ""),
            current_case_id=str(g("currentCaseId", "") or ""),
            active_week=int(g("activeWeek", 0) or 0),
            active_total=int(g("activeTotal", 0) or 0),
            online_week=int(g("onlineWeek", 0) or 0),
            online_total=int(g("onlineTotal", 0) or 0),
            sessions_week=int(g("sessionsWeek", 0) or 0),
            sessions_total=int(g("sessionsTotal", 0) or 0),
            cases_opened_week=int(g("casesOpenedWeek", 0) or 0),
            cases_opened_total=int(g("casesOpenedTotal", 0) or 0),
            submissions=int(g("submissions", 0) or 0),
            open_assignments=int(g("openAssignments", 0) or 0),
        )


@dataclass
class SessionRow:
    """One session of ``activity/annotator/{login}``."""

    started_at: Optional[float] = None
    last_seen: Optional[float] = None
    #: ``None`` while it is still going (a heartbeat within the gap).
    ended_at: Optional[float] = None
    online: int = 0
    active: int = 0
    version: str = ""

    def to_dict(self) -> dict:
        return {"startedAt": self.started_at, "lastSeen": self.last_seen,
                "endedAt": self.ended_at, "online": self.online,
                "active": self.active, "version": self.version}

    @classmethod
    def from_dict(cls, data: dict) -> SessionRow:
        return cls(started_at=_f(data.get("startedAt")), last_seen=_f(data.get("lastSeen")),
                   ended_at=_f(data.get("endedAt")), online=int(data.get("online", 0) or 0),
                   active=int(data.get("active", 0) or 0),
                   version=str(data.get("version", "") or ""))


@dataclass
class OpenedCase:
    """One case of ``activity/annotator/{login}``: every case they opened."""

    case_id: str = ""
    case_name: str = ""
    #: Their latest assignment on the case, and its state now.
    assignment_id: str = ""
    state: str = ""
    first_opened: Optional[float] = None
    last_opened: Optional[float] = None
    times_opened: int = 0
    active: int = 0
    kinds: List[str] = field(default_factory=list)
    #: A draft is on the server for the (open) latest assignment.
    has_draft: bool = False
    draft_saved_at: Optional[float] = None

    def to_dict(self) -> dict:
        return {"caseId": self.case_id, "caseName": self.case_name,
                "assignmentId": self.assignment_id, "state": self.state,
                "firstOpened": self.first_opened, "lastOpened": self.last_opened,
                "timesOpened": self.times_opened, "active": self.active,
                "kinds": list(self.kinds), "hasDraft": self.has_draft,
                "draftSavedAt": self.draft_saved_at}

    @classmethod
    def from_dict(cls, data: dict) -> OpenedCase:
        g = data.get
        return cls(case_id=str(g("caseId", "") or ""), case_name=str(g("caseName", "") or ""),
                   assignment_id=str(g("assignmentId", "") or ""),
                   state=str(g("state", "") or ""), first_opened=_f(g("firstOpened")),
                   last_opened=_f(g("lastOpened")),
                   times_opened=int(g("timesOpened", 0) or 0),
                   active=int(g("active", 0) or 0),
                   kinds=[str(k) for k in (g("kinds") or [])],
                   has_draft=bool(g("hasDraft", False)),
                   draft_saved_at=_f(g("draftSavedAt")))


@dataclass
class DraftInfo:
    """``activity/draft/{assignmentId}``: the latest draft's metadata."""

    assignment_id: str = ""
    case_id: str = ""
    case_name: str = ""
    login: str = ""
    saved_at: Optional[float] = None
    version: str = ""
    size_bytes: int = 0
    name: str = ""
    label_format: str = ""

    def to_dict(self) -> dict:
        return {"assignmentId": self.assignment_id, "caseId": self.case_id,
                "caseName": self.case_name, "login": self.login,
                "savedAt": self.saved_at, "version": self.version,
                "sizeBytes": self.size_bytes, "name": self.name,
                "labelFormat": self.label_format}

    @classmethod
    def from_dict(cls, data: dict) -> DraftInfo:
        g = data.get
        return cls(assignment_id=str(g("assignmentId", "") or ""),
                   case_id=str(g("caseId", "") or ""),
                   case_name=str(g("caseName", "") or ""),
                   login=str(g("login", "") or ""), saved_at=_f(g("savedAt")),
                   version=str(g("version", "") or ""),
                   size_bytes=int(g("sizeBytes", 0) or 0), name=str(g("name", "") or ""),
                   label_format=str(g("labelFormat", "") or ""))
