"""Annotator activity for reviewers (D63, protocol 22), against a real Girder and
MongoDB (``needs_mongo``, through ``test_segqueue_server14``'s fixtures; run in CI's
server job, which refuses skips). Synthetic users and cases only.

What is checked: a session starts at a login, is extended by every heartbeat (the
new session heartbeat and the existing assignment heartbeat, from an old module
too) and ends after the gap; the week and overall sums, across the Toronto week
boundary; ``activeSeconds`` credited, clamped and summed per case; an open event
for every kind; the latest draft overwritten, admin-only, and deleted on submit,
release and expiry; the reviewer routes refusing annotators; and that the existing
routes answer as before.
"""

import datetime
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import test_segqueue_server14 as base  # noqa: E402
from test_segqueue_server14 import _as, _readyProject, _refusal, _upload  # noqa: E402

girder_db = base.girder_db
world = base.world

pytestmark = pytest.mark.needs_mongo

UTC = datetime.timezone.utc
MIN = datetime.timedelta(minutes=1)
#: Monday 2026-12-14 00:00 America/Toronto (EST, UTC-5) is 05:00 UTC.
MONDAY = datetime.datetime(2026, 12, 14, 5, 0, tzinfo=UTC)


class Api(base._Api):
    def __init__(self):
        super().__init__()
        from girder_segqueue14.rest import ActivityResource14

        self.activity = ActivityResource14().attachTo(self.queue)

    def __getattr__(self, name):
        for part in (self.queue, self.review, self.admin, self.activity):
            if hasattr(type(part), name):
                return getattr(part, name)
        raise AttributeError(name)


@pytest.fixture
def scene(world):
    from girder_segqueue14.models import ActivityEvent14, Draft14, Session14

    for model in (ActivityEvent14, Session14, Draft14):
        model().collection.delete_many({})
    _readyProject(world)
    world.api = Api()
    return world


def _next(scene, who):
    _as(scene.people[who])
    return scene.api.nextCase(clientProtocol=22)


def _draftFile(scene, who, text=b"draft"):
    from girder_segqueue14.utils import incomingFolder

    path = scene.data / f"{who}-{len(text)}-{abs(hash(text))}.seg.nrrd"
    path.write_bytes(text)
    return _upload(path, incomingFolder(scene.admin), scene.people[who])


def _saveDraft(scene, who, info, text=b"draft"):
    f = _draftFile(scene, who, text)
    _as(scene.people[who])
    return f, scene.api.saveDraft(assignmentId=info["assignmentId"], fileId=str(f["_id"]),
                                  labelFormat="class-stack-nrrd/1", clientVersion="0.26.0")


def _user(scene, who):
    return scene.people[who]


# ------------------------------------------------------------------ sessions


def test_a_session_starts_at_login_is_extended_by_heartbeats_and_ends_after_the_gap(scene):
    from girder_segqueue14 import activity as rec
    from girder_segqueue14.models import ActivityEvent14, Session14

    anna = _user(scene, "anna")
    t0 = MONDAY + datetime.timedelta(days=1, hours=14)
    rec.recordLogin(anna, version="0.26.0", now=t0)
    assert rec.recordHeartbeat(anna, 120, now=t0 + 5 * MIN) == 120
    assert rec.recordHeartbeat(anna, 200, now=t0 + 10 * MIN) == 200
    assert Session14().collection.count_documents({"userId": anna["_id"]}) == 1
    # 15 minutes is still the same session; 15 and a bit is not.
    rec.recordHeartbeat(anna, 0, now=t0 + 25 * MIN)
    assert Session14().collection.count_documents({"userId": anna["_id"]}) == 1
    rec.recordHeartbeat(anna, 60, now=t0 + 41 * MIN)
    assert Session14().collection.count_documents({"userId": anna["_id"]}) == 2

    rows, total = rec.sessionRows(anna["_id"], 10, 0, now=t0 + 50 * MIN)
    assert total == 2
    new, old = rows
    assert old.started_at == t0.timestamp() and old.version == "0.26.0"
    assert old.online == 25 * 60 and old.active == 320
    assert old.ended_at == (t0 + 25 * MIN).timestamp(), "ended at its last contact"
    assert new.ended_at is None, "still within the gap"
    assert new.online == 0 and new.active == 60
    # The login, and one event per heartbeat, each with what it was credited.
    events = list(ActivityEvent14().find({"userId": anna["_id"]}, sort=[("at", 1)]))
    assert [e["kind"] for e in events] == ["login"] + ["heartbeat"] * 4
    assert [e.get("activeSeconds") for e in events[1:]] == [120, 200, 0, 60]
    # Nothing secret is stored: logins, times, counts, ids and the version.
    allowed = {"_id", "userId", "login", "kind", "at", "version", "sessionId",
               "activeSeconds", "assignmentId", "caseId", "openKind"}
    assert all(set(e) <= allowed for e in events)


def test_the_routes_record_a_login_and_heartbeats_with_or_without_a_case(scene):
    from girder_segqueue14.models import ActivityEvent14, Session14

    api, anna = scene.api, _user(scene, "anna")
    _as(anna)
    got = api.startSession(clientProtocol=22, clientVersion="0.26.0")
    assert got["ok"] and got["heartbeatSeconds"] == 300
    assert api.sessionHeartbeat(activeSeconds=30, assignmentId=None,
                                clientVersion="0.26.0") == {"ok": True, "credited": 30}
    info = _next(scene, "anna")
    _as(anna)
    # The existing heartbeat answers exactly as before, with or without the new field.
    assert api.heartbeat(assignmentId=info["assignmentId"], activeSeconds=40,
                         clientVersion="0.26.0") == {"ok": True}
    assert api.heartbeat(assignmentId=info["assignmentId"], activeSeconds=0,
                         clientVersion=None) == {"ok": True}
    session = Session14().findOne({"userId": anna["_id"]})
    assert session["heartbeats"] == 3 and session["activeSeconds"] == 70
    beats = list(ActivityEvent14().find({"userId": anna["_id"], "kind": "heartbeat"},
                                        sort=[("at", 1)]))
    assert [str(b.get("caseId", "")) for b in beats] == ["", info["caseId"], info["caseId"]]
    # A login is refused to an out-of-date module, like /project.
    err = _refusal(api.startSession, clientProtocol=16, clientVersion="0.16.0")
    assert err.code == 426
    # Someone else's case is not credited to it.
    _as(_user(scene, "bobby"))
    api.sessionHeartbeat(activeSeconds=10, assignmentId=info["assignmentId"],
                         clientVersion="0.26.0")
    bobby = ActivityEvent14().findOne({"userId": _user(scene, "bobby")["_id"]})
    assert "caseId" not in bobby


def test_active_seconds_are_clamped_to_what_the_interval_allows(scene):
    from girder_segqueue14 import activity as rec

    anna = _user(scene, "anna")
    t0 = MONDAY + datetime.timedelta(days=2)
    rec.recordLogin(anna, now=t0)
    # Five minutes since the login: at most 5 min + a minute of slack.
    assert rec.recordHeartbeat(anna, 99999, now=t0 + 5 * MIN) == 360
    assert rec.recordHeartbeat(anna, -5, now=t0 + 10 * MIN) == 0
    assert rec.recordHeartbeat(anna, "junk", now=t0 + 11 * MIN) == 0
    # A first contact after a gap gets at most one heartbeat's worth (and the slack).
    assert rec.recordHeartbeat(anna, 5000, now=t0 + 60 * MIN) == 360


# ------------------------------------------------------------------- the week


def test_week_and_overall_sums_split_at_monday_midnight_toronto(scene, monkeypatch):
    from girder_segqueue14 import activity as rec

    api, anna = scene.api, _user(scene, "anna")
    info = _next(scene, "anna")
    from girder_segqueue14.models import Assignment14

    a = Assignment14().load(info["assignmentId"], force=True)
    # A session last week only (recorded in time order, as the server's clock does).
    earlier = MONDAY - datetime.timedelta(days=3)
    rec.recordLogin(anna, now=earlier)
    rec.recordOpen(anna, a, "resume", now=earlier + MIN)
    rec.recordHeartbeat(anna, 50, a, now=earlier + 5 * MIN)
    # Sunday 23:50 to Monday 00:10 Toronto: one session across the boundary.
    t0 = MONDAY - 10 * MIN
    rec.recordLogin(anna, now=t0)
    rec.recordOpen(anna, a, "new", now=t0 + MIN)
    rec.recordHeartbeat(anna, 240, a, now=t0 + 5 * MIN)         # last week
    rec.recordHeartbeat(anna, 280, a, now=t0 + 10 * MIN)        # 00:00 sharp: this week
    rec.recordHeartbeat(anna, 290, a, now=t0 + 15 * MIN)
    rec.recordHeartbeat(anna, 100, a, now=t0 + 20 * MIN)

    now = MONDAY + datetime.timedelta(hours=1)
    monkeypatch.setattr(rec, "_now", lambda: now)
    _as(_user(scene, "revy"))
    rows = {r["login"]: r for r in api.activityAnnotators()}
    row = rows["anna"]
    assert row["activeTotal"] == 240 + 280 + 290 + 100 + 50
    assert row["activeWeek"] == 280 + 290 + 100
    assert row["onlineTotal"] == 20 * 60 + 5 * 60
    assert row["onlineWeek"] == 10 * 60, "only the part after Monday 00:00 Toronto"
    assert row["sessionsTotal"] == 2 and row["sessionsWeek"] == 1
    assert row["casesOpenedTotal"] == 1 and row["casesOpenedWeek"] == 0
    assert row["lastLogin"] == t0.timestamp()
    assert row["lastActive"] == (t0 + 20 * MIN).timestamp()
    assert row["onlineNow"] is False and row["currentCase"] == ""
    assert row["openAssignments"] == 1 and row["submissions"] == 0
    assert rows["bobby"]["sessionsTotal"] == 0 and rows["bobby"]["lastLogin"] is None

    # Ten minutes after a heartbeat with her case open, she is online on it.
    monkeypatch.setattr(rec, "_now", lambda: t0 + 29 * MIN)
    row = {r["login"]: r for r in api.activityAnnotators()}["anna"]
    assert row["onlineNow"] is True
    assert row["currentCase"] == info["caseName"] and row["currentCaseId"] == info["caseId"]


def test_summer_time_moves_the_week_start_to_04_00_utc(scene, monkeypatch):
    from girder_segqueue14 import activity as rec

    anna = _user(scene, "anna")
    monday = datetime.datetime(2026, 6, 15, 4, 0, tzinfo=UTC)      # 00:00 EDT
    rec.recordLogin(anna, now=monday - 30 * MIN)
    for minutes, active in ((-20, 100), (-10, 0), (0, 50), (10, 100)):
        rec.recordHeartbeat(anna, active, now=monday + minutes * MIN)
    row = rec.annotatorSummary(anna, now=monday + datetime.timedelta(hours=2))
    assert row.active_total == 250 and row.active_week == 150
    assert row.online_total == 40 * 60 and row.online_week == 10 * 60


# --------------------------------------------------------------------- opens


def test_every_open_kind_is_recorded_and_derived_per_case(scene):
    from girder_segqueue14 import activity as rec
    from girder_segqueue14.models import ActivityEvent14

    api, anna = scene.api, _user(scene, "anna")
    info = _next(scene, "anna")
    _as(anna)
    kinds = ["new", "resume", "revise", "recall", "reopen", "bogus", None]
    got = [api.caseOpened(assignmentId=info["assignmentId"], kind=k,
                          clientVersion="0.26.0")["kind"] for k in kinds]
    assert got == ["new", "resume", "revise", "recall", "reopen", "resume", "resume"]
    events = list(ActivityEvent14().find({"userId": anna["_id"], "kind": "open"}))
    assert len(events) == 7
    assert all(str(e["assignmentId"]) == info["assignmentId"]
               and str(e["caseId"]) == info["caseId"] for e in events)
    api.heartbeat(assignmentId=info["assignmentId"], activeSeconds=45, clientVersion=None)

    rows, total = rec.openedCaseRows(anna["_id"], 10, 0)
    assert total == 1
    row = rows[0]
    assert row.case_id == info["caseId"] and row.case_name == info["caseName"]
    assert row.assignment_id == info["assignmentId"] and row.state == "assigned"
    assert row.times_opened == 7 and row.active == 45
    assert row.kinds == ["new", "recall", "reopen", "resume", "revise"]
    assert row.first_opened <= row.last_opened
    assert row.has_draft is False

    # Only her own: bobby cannot record an open on anna's case, nor an admin for her.
    _as(_user(scene, "bobby"))
    assert _refusal(api.caseOpened, assignmentId=info["assignmentId"], kind="new",
                    clientVersion=None).code == 403
    _as(scene.admin)
    assert _refusal(api.caseOpened, assignmentId=info["assignmentId"], kind="new",
                    clientVersion=None).code == 403


# -------------------------------------------------------------------- drafts


def test_only_the_latest_draft_is_kept_admin_only(scene):
    from girder.models.folder import Folder
    from girder.models.item import Item
    from girder_segqueue14.models import Draft14

    api = scene.api
    info = _next(scene, "anna")
    first, saved = _saveDraft(scene, "anna", info, b"first draft")
    assert saved["ok"] and saved["savedAt"]
    second, _ = _saveDraft(scene, "anna", info, b"second, longer draft")
    drafts = list(Draft14().find({}))
    assert len(drafts) == 1 and drafts[0]["fileId"] == second["_id"]
    assert drafts[0]["version"] == "0.26.0"
    assert Item().load(first["itemId"], force=True) is None, "the older one is gone"
    item = Item().load(second["itemId"], force=True)
    folder = Folder().load(item["folderId"], force=True)
    assert folder["name"] == "drafts"
    assert folder["public"] is False and not folder["access"].get("groups"), "admin-only"
    for who in ("anna", "revy"):
        assert not Folder().hasAccess(folder, scene.people[who])

    # The reviewer sees it, and downloads exactly what was uploaded.
    _as(_user(scene, "revy"))
    meta = api.getDraft(assignmentId=info["assignmentId"])
    assert meta["login"] == "anna" and meta["caseName"] == info["caseName"]
    assert meta["sizeBytes"] == len(b"second, longer draft")
    assert meta["labelFormat"] == "class-stack-nrrd/1" and meta["version"] == "0.26.0"
    assert b"".join(api.downloadDraft(assignmentId=info["assignmentId"])()) \
        == b"second, longer draft"
    from girder_segqueue14 import activity as rec

    row = rec.openedCaseRows(scene.people["anna"]["_id"], 10, 0)
    assert row == ([], 0), "no open was recorded, so the case is not listed"

    # Not someone else's, not even by an admin.
    f = _draftFile(scene, "bobby", b"x")
    _as(_user(scene, "bobby"))
    assert _refusal(api.saveDraft, assignmentId=info["assignmentId"], fileId=str(f["_id"]),
                    labelFormat=None, clientVersion=None).code == 403


def test_the_draft_goes_when_the_case_is_submitted(scene):
    import numpy as np
    from bson import ObjectId
    from girder.models.item import Item
    from girder_segqueue14.models import Draft14

    info = _next(scene, "anna")
    f, _ = _saveDraft(scene, "anna", info)
    base._submit(scene, scene.api.queue, scene.people["anna"], info,
                 base._tree(np))
    assert Draft14().forAssignment(ObjectId(info["assignmentId"])) is None
    assert Item().load(f["itemId"], force=True) is None
    _as(_user(scene, "revy"))
    assert _refusal(scene.api.getDraft, assignmentId=info["assignmentId"]).code == 404

    # A late autosave of a submitted case is refused, and its upload not kept.
    late = _draftFile(scene, "anna", b"late")
    _as(_user(scene, "anna"))
    err = _refusal(scene.api.saveDraft, assignmentId=info["assignmentId"],
                   fileId=str(late["_id"]), labelFormat=None, clientVersion=None)
    assert err.code == 409
    assert Item().load(late["itemId"], force=True) is None
    assert Draft14().collection.count_documents({}) == 0


def test_the_draft_goes_when_the_case_is_released_or_expires(scene):
    from bson import ObjectId
    from girder.models.item import Item
    from girder_segqueue14 import maintenance
    from girder_segqueue14.models import Assignment14, Draft14

    info = _next(scene, "anna")
    f, _ = _saveDraft(scene, "anna", info)
    _as(_user(scene, "anna"))
    scene.api.release(assignmentId=info["assignmentId"], reason="")
    assert Draft14().forAssignment(ObjectId(info["assignmentId"])) is None
    assert Item().load(f["itemId"], force=True) is None

    info = _next(scene, "bobby")
    f, _ = _saveDraft(scene, "bobby", info)
    Assignment14().collection.update_one(
        {"_id": ObjectId(info["assignmentId"])},
        {"$set": {"deadline": datetime.datetime.now(UTC) - datetime.timedelta(days=1)}})
    released = maintenance.sweep()["released"]
    assert info["assignmentId"] in [r["assignmentId"] for r in released]
    assert Draft14().forAssignment(ObjectId(info["assignmentId"])) is None
    assert Item().load(f["itemId"], force=True) is None


def test_the_case_list_offers_the_draft_of_an_open_case(scene):
    from girder_segqueue14 import activity as rec

    info = _next(scene, "anna")
    _as(_user(scene, "anna"))
    scene.api.caseOpened(assignmentId=info["assignmentId"], kind="new", clientVersion=None)
    _saveDraft(scene, "anna", info)
    _as(_user(scene, "revy"))
    detail = scene.api.annotatorDetail(login="anna", limit=50, offset=0)
    case = detail["cases"]["items"][0]
    assert case["hasDraft"] is True and case["draftSavedAt"]
    assert case["assignmentId"] == info["assignmentId"]
    assert detail["summary"]["login"] == "anna"
    assert detail["cases"]["total"] == 1
    rows, _ = rec.openedCaseRows(scene.people["anna"]["_id"], 10, 0)
    assert rows[0].has_draft


# --------------------------------------------------------- reviewer routes


def test_reviewer_routes_refuse_annotators_and_page(scene):
    from girder_segqueue14 import activity as rec

    api = scene.api
    info = _next(scene, "anna")
    _saveDraft(scene, "anna", info)
    _as(_user(scene, "anna"))
    for fn, kw in ((api.activityAnnotators, {}),
                   (api.annotatorDetail, {"login": "anna", "limit": 10, "offset": 0}),
                   (api.getDraft, {"assignmentId": info["assignmentId"]}),
                   (api.downloadDraft, {"assignmentId": info["assignmentId"]})):
        err = _refusal(fn, **kw)
        assert err.code == 403 and err.extra["segqueueError"] == "not_a_reviewer", fn

    for who in ("revy", None):
        _as(scene.admin if who is None else _user(scene, who))
        logins = {r["login"] for r in api.activityAnnotators()}
        # The annotator group's members (its creator, the admin, among them).
        assert {"anna", "bobby", "cathy", "revy"} <= logins
    assert _refusal(api.annotatorDetail, login="nobody", limit=10, offset=0).code == 404

    anna = _user(scene, "anna")
    t0 = MONDAY
    for k in range(5):
        rec.recordLogin(anna, now=t0 + k * datetime.timedelta(hours=1))
    page = api.annotatorDetail(login="anna", limit=2, offset=0)
    assert page["sessions"]["total"] == 5 and len(page["sessions"]["items"]) == 2
    starts = [s["startedAt"] for s in page["sessions"]["items"]]
    assert starts == sorted(starts, reverse=True), "newest first"
    rest = api.annotatorDetail(login="anna", limit=2, offset=4)
    assert len(rest["sessions"]["items"]) == 1
    assert api.annotatorDetail(login="anna", limit=10000, offset=0)["limit"] == 200


def test_old_routes_and_old_module_calls_are_unchanged(scene):
    """A protocol-21 module never calls the new routes; what it does call answers
    as before, and its heartbeats count as time online."""
    from girder_segqueue14.models import Session14

    api, anna = scene.api, _user(scene, "anna")
    info = _next(scene, "anna")
    _as(anna)
    project = api.getProject(clientProtocol=21)
    assert project["protocolVersion"] == 22
    assert api.heartbeat(assignmentId=info["assignmentId"], activeSeconds=0,
                         clientVersion=None) == {"ok": True}
    assert Session14().collection.count_documents({"userId": anna["_id"]}) == 1
    mine = api.listMine(includeFinished=False)
    assert [m["assignmentId"] for m in mine] == [info["assignmentId"]]
    assert json.dumps(mine)  # serialisable as ever
