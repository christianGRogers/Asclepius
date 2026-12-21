"""Annotator activity's shared rules (D63, protocol 22): no Girder, no Slicer.

The Toronto week, the clamp on ``activeSeconds``, the module's minute-bucket
counter, the open kinds, the response shapes and the protocol gate. The server's
use of them is ``test_segqueue_server14_activity.py`` (``needs_mongo``).
"""

import ast
import datetime
import sys
from pathlib import Path

import pytest

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.append(str(_SRC))

from segqueue14 import PROTOCOL_VERSION, protocol  # noqa: E402
from segqueue14 import activity as act  # noqa: E402

UTC = datetime.timezone.utc


def _utc(*args):
    return datetime.datetime(*args, tzinfo=UTC)


# ---------------------------------------------------------------- the protocol


def test_protocol_22_gates_the_activity_section():
    assert PROTOCOL_VERSION == 22 == protocol.ACTIVITY_PROTOCOL
    assert protocol.MIN_CLIENT_PROTOCOL == 17, "older modules still accepted"
    assert protocol.supports_activity(22) and protocol.supports_activity("23")
    for old in (21, "21", 17, None, "", "junk"):
        assert not protocol.supports_activity(old), old
    assert protocol.path(protocol.ACTIVITY_ANNOTATOR, login="anna") \
        == "segqueue14/activity/annotator/anna"
    assert protocol.path(protocol.CASE_DRAFT, assignment_id="a1") \
        == "segqueue14/assignment/a1/draft"
    assert protocol.path(protocol.SESSION_HEARTBEAT) == "segqueue14/session/heartbeat"


def test_the_shared_module_is_stdlib_and_python_3_9():
    source = (_SRC / "segqueue14" / "activity.py").read_text(encoding="utf-8")
    tree = ast.parse(source, feature_version=(3, 9))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            roots.add(node.module.split(".")[0])
    assert roots <= {"__future__", "datetime", "dataclasses", "typing", "time"}, roots


def test_the_transparency_line():
    assert act.TRANSPARENCY_LINE == (
        "Reviewers can see your login times, active time, the cases you open and "
        "your saved drafts.")


# ------------------------------------------------------------------- the week


@pytest.mark.parametrize("now, monday", [
    # Winter (EST, UTC-5): Monday 00:00 is 05:00 UTC.
    (_utc(2026, 12, 14, 5, 0), _utc(2026, 12, 14, 5, 0)),
    (_utc(2026, 12, 14, 4, 59, 59), _utc(2026, 12, 7, 5, 0)),   # Sunday 23:59:59
    (_utc(2026, 12, 20, 23, 0), _utc(2026, 12, 14, 5, 0)),      # Sunday evening
    (_utc(2026, 12, 21, 4, 0), _utc(2026, 12, 14, 5, 0)),       # Sun 23:00 EST
    # Summer (EDT, UTC-4): 04:00 UTC.
    (_utc(2026, 6, 15, 4, 0), _utc(2026, 6, 15, 4, 0)),
    (_utc(2026, 6, 15, 3, 59), _utc(2026, 6, 8, 4, 0)),
    # The week the clocks go forward (Sun 8 Mar 2026) and back (Sun 1 Nov 2026).
    (_utc(2026, 3, 8, 12, 0), _utc(2026, 3, 2, 5, 0)),
    (_utc(2026, 3, 9, 4, 0), _utc(2026, 3, 9, 4, 0)),
    (_utc(2026, 11, 1, 12, 0), _utc(2026, 10, 26, 4, 0)),
    (_utc(2026, 11, 2, 5, 0), _utc(2026, 11, 2, 5, 0)),
    (_utc(2026, 11, 2, 4, 30), _utc(2026, 10, 26, 4, 0)),
])
def test_the_week_starts_monday_midnight_toronto(now, monday):
    assert act.week_start(now) == monday


def test_the_week_agrees_with_zoneinfo_where_it_has_data():
    zoneinfo = pytest.importorskip("zoneinfo")
    try:
        tz = zoneinfo.ZoneInfo("America/Toronto")
    except Exception:  # pragma: no cover - no tz database on this machine
        pytest.skip("no America/Toronto in this machine's time-zone data")
    t = _utc(2025, 1, 1)
    while t < _utc(2028, 1, 1):
        local = t.astimezone(tz)
        m = (local - datetime.timedelta(days=local.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0)
        expected = datetime.datetime(m.year, m.month, m.day, tzinfo=tz).astimezone(UTC)
        assert act.week_start(t) == expected, t
        t += datetime.timedelta(minutes=173)


def test_naive_datetimes_are_utc_and_overlap_is_clipped():
    assert act.week_start(datetime.datetime(2026, 12, 14, 5, 0)) == _utc(2026, 12, 14, 5)
    lo = _utc(2026, 12, 14, 5)
    assert act.overlap_seconds(lo - datetime.timedelta(minutes=10),
                               lo + datetime.timedelta(minutes=10), lo) == 600
    assert act.overlap_seconds(lo - datetime.timedelta(hours=2),
                               lo - datetime.timedelta(hours=1), lo) == 0
    assert act.overlap_seconds(lo, lo + datetime.timedelta(hours=3), lo,
                               lo + datetime.timedelta(hours=1)) == 3600


# --------------------------------------------------------- activeSeconds


def test_active_seconds_are_clamped():
    cap = act.MAX_ACTIVE_SECONDS_PER_HEARTBEAT
    assert cap == 900
    assert act.clamp_active_seconds(120) == 120
    assert act.clamp_active_seconds("200") == 200
    assert act.clamp_active_seconds(10 ** 9) == cap
    assert act.clamp_active_seconds(-1) == 0
    assert act.clamp_active_seconds(None) == 0
    assert act.clamp_active_seconds("junk") == 0
    # Never more than the interval since the last contact, plus a minute.
    assert act.clamp_active_seconds(500, elapsed=300) == 360
    assert act.clamp_active_seconds(500, elapsed=0) == 60
    assert act.clamp_active_seconds(500, elapsed=-90) == 0


def test_the_counter_adds_up_marked_minutes_within_the_interval():
    t0 = 16_667 * 60 + 20.0   # 20 s into a minute
    c = act.ActiveMinutes(now=t0)
    assert c.take(now=t0 + 300) == 0, "nothing marked, nothing active"

    t0 += 300                 # 20 s into a minute again
    c.mark(now=t0 + 5)        # the minute the interval starts in: its last 40 s
    c.mark(now=t0 + 6)        # same minute: no new bucket
    c.mark(now=t0 + 100)      # a whole minute in the middle
    assert len(c._minutes) == 2
    t1 = t0 + 300             # 20 s into a minute again
    c.mark(now=t1 - 10)       # and the minute in progress at the take: its first 20 s
    assert c.take(now=t1) == 40 + 60 + 20

    # The minute in progress at a take is kept and counted on, never lost twice
    # or dropped: its other 40 s fall in the next intervals.
    assert c.take(now=t1 + 30) == 30
    assert c.take(now=t1 + 70) == 10, "the rest of that minute, then it is dropped"
    assert c._minutes == set()
    assert c.take(now=t1 + 70) == 0
    assert c.take(now=t1 + 60) == 0, "a clock going backwards credits nothing"


def test_marking_is_one_comparison_after_the_first_in_a_minute():
    c = act.ActiveMinutes(now=0)
    for k in range(10_000):
        c.mark(now=120.0 + k * 0.001)
    assert c._minutes == {2}
    assert c.take(now=180) == 60


# ------------------------------------------------------------------- shapes


def test_open_kinds():
    assert act.OPEN_KINDS == ("new", "resume", "revise", "recall", "reopen")
    for kind in act.OPEN_KINDS:
        assert act.clean_open_kind(kind) == kind
        assert act.clean_open_kind(kind.upper() + " ") == kind
    assert act.clean_open_kind("anything") == "resume"
    assert act.clean_open_kind(None) == "resume"


def test_rows_round_trip():
    row = act.AnnotatorActivity(login="anna", name="A X", last_login=1.0, online_now=True,
                                current_case="c1", active_week=5, open_assignments=1)
    assert act.AnnotatorActivity.from_dict(row.to_dict()) == row
    assert act.AnnotatorActivity.from_dict({}) == act.AnnotatorActivity()
    s = act.SessionRow(started_at=1.0, last_seen=2.0, online=1, active=1, version="0.26.0")
    assert act.SessionRow.from_dict(s.to_dict()) == s
    c = act.OpenedCase(case_id="c", case_name="n", times_opened=2, kinds=["new"],
                       has_draft=True, draft_saved_at=3.0)
    assert act.OpenedCase.from_dict(c.to_dict()) == c
    d = act.DraftInfo(assignment_id="a", saved_at=4.0, size_bytes=10, login="anna")
    assert act.DraftInfo.from_dict(d.to_dict()) == d
