"""The module's half of annotator activity (D63, protocol 22, module 0.26.0), with no
Slicer and no server.

The client's new routes and what it sends to an older server (nothing new); the
open kinds; the draft-upload throttle; the reviewer tables' texts and sort; and,
statically, the panel: the section gated on a reviewer and protocol 22, fetched on
open and Refresh only, the draft opened read-only through the review loading path,
the counter fed from view and segmentation observers on the existing heartbeat
path, and the transparency line in the panel and both READMEs.
"""

import ast
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
_SRC = REPO / "src"
if str(_SRC) not in sys.path:
    sys.path.append(str(_SRC))
_EXTENSION14 = REPO / "slicer" / "SegQueue14"
if str(_EXTENSION14) not in sys.path:
    sys.path.insert(0, str(_EXTENSION14))

from SegQueue14Lib import SegQueue14Client, activitylog  # noqa: E402
from test_segqueue_client import FakeResponse, FakeSession, girderError  # noqa: E402

from segqueue.protocol import AssignmentInfo, ProjectConfig  # noqa: E402
from segqueue14 import activity as act  # noqa: E402
from segqueue14 import protocol  # noqa: E402

MODULE = REPO / "slicer" / "SegQueue14" / "SegQueue14.py"


def makeClient(session):
    client = SegQueue14Client("https://segqueue.example.edu", session=session,
                              extensionVersion="0.26.0")
    client.token = "tok"
    return client


def _source():
    return MODULE.read_text(encoding="utf-8")


def _method(classname, name):
    tree = ast.parse(_source())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == classname)
    node = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name)
    return ast.get_source_segment(_source(), node)


# -------------------------------------------------------------------- client


def test_the_heartbeat_sends_active_seconds_only_when_asked():
    session = FakeSession()
    client = makeClient(session)
    assert client.heartbeat("a1")
    assert session.calls[0]["params"] == {}, "as to an older server"
    assert client.heartbeat("a1", 120)
    assert session.calls[1]["url"].endswith("/segqueue14/assignment/a1/heartbeat")
    assert session.calls[1]["params"] == {"activeSeconds": 120, "clientVersion": "0.26.0"}


def test_the_activity_routes():
    session = FakeSession()
    client = makeClient(session)
    assert client.startSession()
    assert client.sessionHeartbeat(30)
    assert client.sessionHeartbeat(0, assignmentId="a1")
    assert client.caseOpened("a1", "revise")
    assert client.caseOpened("a1", "nonsense")
    calls = [(c["method"], c["url"].split("/api/v1/")[1], c.get("params")) for c in session.calls]
    assert calls == [
        ("POST", "segqueue14/session", {"clientProtocol": 22, "clientVersion": "0.26.0"}),
        ("POST", "segqueue14/session/heartbeat",
         {"activeSeconds": 30, "clientVersion": "0.26.0"}),
        ("POST", "segqueue14/session/heartbeat",
         {"activeSeconds": 0, "clientVersion": "0.26.0", "assignmentId": "a1"}),
        ("POST", "segqueue14/assignment/a1/open", {"kind": "revise", "clientVersion": "0.26.0"}),
        ("POST", "segqueue14/assignment/a1/open", {"kind": "resume", "clientVersion": "0.26.0"}),
    ]


def test_recording_never_raises():
    refuse = girderError("nope", "no", status=500)
    session = FakeSession({("POST", "/session"): refuse,
                           ("POST", "/session/heartbeat"): refuse,
                           ("POST", "/open"): refuse,
                           ("POST", "/heartbeat"): refuse})
    client = makeClient(session)
    assert client.startSession() is False
    assert client.sessionHeartbeat(5) is False
    assert client.caseOpened("a1", "new") is False
    assert client.heartbeat("a1", 5) is False


def test_a_draft_is_uploaded_then_handed_over(tmp_path):
    path = tmp_path / "draft.seg.nrrd"
    path.write_bytes(b"d" * 100)
    session = FakeSession({
        ("POST", "/file"): FakeResponse(200, {"_id": "up1"}),
        ("POST", "/file/chunk"): FakeResponse(200, {"_id": "file9", "size": 100}),
        ("POST", "/assignment/a1/draft"): FakeResponse(200, {"ok": True, "savedAt": 5.0}),
    })
    got = makeClient(session).saveDraft("a1", str(path), "folder1", "slicer-seg-nrrd")
    assert got == {"ok": True, "savedAt": 5.0}
    init = session.calls[0]["params"]
    assert init["parentId"] == "folder1" and init["name"] == "draft-a1.seg.nrrd"
    assert session.calls[-1]["params"] == {"fileId": "file9", "labelFormat": "slicer-seg-nrrd",
                                           "clientVersion": "0.26.0"}


def test_the_reviewer_routes_parse_rows(tmp_path):
    row = act.AnnotatorActivity(login="anna", online_now=True, active_week=60).to_dict()
    case = act.OpenedCase(case_id="c1", case_name="n", assignment_id="a1", state="assigned",
                          has_draft=True).to_dict()
    sess = act.SessionRow(started_at=1.0, last_seen=2.0, online=1).to_dict()
    session = FakeSession({
        ("GET", "/activity/annotators"): FakeResponse(200, [row]),
        ("GET", "/activity/annotator/anna"): FakeResponse(200, {
            "sessions": {"items": [sess], "total": 7}, "cases": {"items": [case], "total": 1}}),
        ("GET", "/activity/draft/a1"): FakeResponse(200, {"assignmentId": "a1", "savedAt": 9.0}),
    })
    client = makeClient(session)
    rows = client.activityAnnotators()
    assert rows[0].login == "anna" and rows[0].online_now and rows[0].active_week == 60
    detail = client.activityAnnotator("anna", limit=10, offset=20)
    assert session.calls[1]["params"] == {"limit": 10, "offset": 20}
    (cases, total), (sessions, stotal) = detail["cases"], detail["sessions"]
    assert total == 1 and cases[0].has_draft and stotal == 7 and sessions[0].online == 1
    info = client.draftInfo("a1")
    assert info.assignment_id == "a1" and info.saved_at == 9.0


# --------------------------------------------------------------- activitylog


def _a(state="assigned", start_from_own=False, recalled=False):
    a = AssignmentInfo(assignment_id="a1", state=state)
    a.start_from_own = start_from_own
    a.recalled = recalled
    return a


def test_every_open_kind():
    assert activitylog.open_kind(_a(), fresh=True) == "new"
    assert activitylog.open_kind(_a()) == "resume"
    assert activitylog.open_kind(_a("downloaded")) == "resume"
    assert activitylog.open_kind(_a("rejected")) == "revise"
    assert activitylog.open_kind(_a(start_from_own=True)) == "reopen"
    assert activitylog.open_kind(_a(start_from_own=True, recalled=True)) == "recall"
    assert activitylog.open_kind(_a(start_from_own=True), recalled=True) == "recall"
    assert set(activitylog.open_kind(_a(*k)) for k in
               (("assigned",), ("rejected",), ("assigned", True))) <= set(act.OPEN_KINDS)


def test_drafts_go_up_after_a_change_at_most_every_five_minutes():
    up = activitylog.DraftUploads()
    assert up.interval == 300
    assert not up.due("a1", now=0), "nothing changed yet"
    up.changed("a1")
    assert up.due("a1", now=0)
    up.started("a1", now=0)
    assert not up.due("a1", now=1), "one at a time"
    up.finished("a1", ok=True)
    up.changed("a1")
    assert not up.due("a1", now=299), "not again within five minutes"
    assert up.due("a1", now=300)
    up.started("a1", now=300)
    up.finished("a1", ok=False)
    assert not up.due("a1", now=400), "a failure waits too"
    assert up.due("a1", now=600), "and is retried without another change"
    up.started("a1", now=600)
    up.finished("a1", ok=True)
    assert not up.due("a1", now=10 ** 6), "sent; nothing new"
    up.changed("a2")
    up.forget("a2")
    assert not up.due("a2", now=0)


def test_the_tables_texts():
    assert activitylog.duration(None) == "--"
    assert activitylog.duration(59) == "0 m"
    assert activitylog.duration(14 * 60 + 5) == "14 m"
    assert activitylog.duration(2 * 3600 + 5 * 60) == "2 h 05 m"
    # 2026-12-21 19:32 UTC is 14:32 EST; 2026-07-01 18:00 UTC is 14:00 EDT.
    assert activitylog.eastern(1797881520.0) == "2026-12-21 14:32 ET"
    assert activitylog.eastern(1782928800.0) == "2026-07-01 14:00 ET"
    assert activitylog.draft_label(1797881520.0) == \
        "DRAFT, not submitted, saved 2026-12-21 14:32 ET"
    row = act.AnnotatorActivity(login="anna", online_now=True, active_week=600,
                                current_case="imagecas_0001")
    cells = activitylog.annotator_cells(row)
    assert len(cells) == len(activitylog.ANNOTATOR_COLUMNS) == 10
    assert cells[0] == "\u25cf" and cells[1] == "anna" and cells[4] == "10 m"
    assert [h for h, _, _ in activitylog.ANNOTATOR_COLUMNS] == [
        "", "Login", "Last login", "Last active", "Active (week)", "Active (all)",
        "Online (week)", "Cases opened", "Submissions", "Current case"]
    s = act.SessionRow(started_at=1797881520.0, ended_at=None, online=600, active=60)
    assert activitylog.session_cells(s)[1] == "still online"


def test_sorting_is_by_value_and_missing_last():
    rows = [act.AnnotatorActivity(login=n, active_week=w, last_login=t)
            for n, w, t in (("cathy", 3600, None), ("anna", 540, 5.0), ("bobby", 540, 9.0))]
    byWeek = activitylog.sort_annotators(rows, 4, descending=True)
    assert [r.login for r in byWeek] == ["cathy", "anna", "bobby"], "9 m before 1 h, ties by login"
    assert [r.login for r in activitylog.sort_annotators(rows, 4)] == ["anna", "bobby", "cathy"]
    byLogin = activitylog.sort_annotators(rows, 2, descending=True)
    assert [r.login for r in byLogin] == ["bobby", "anna", "cathy"], "never logged in: last"


def test_a_draft_is_offered_only_on_an_open_case_that_has_one():
    case = act.OpenedCase(case_id="c", assignment_id="a", state="downloaded", has_draft=True)
    assert activitylog.draft_openable(case)
    for change in ({"has_draft": False}, {"state": "submitted"}, {"state": "approved"},
                   {"assignment_id": ""}):
        other = act.OpenedCase(**dict(case.__dict__, **change))
        assert not activitylog.draft_openable(other), change


# ------------------------------------------------------------- the panel


def test_the_module_is_0_26_0():
    assert re.search(r'^__version__ = "0\.26\.0"$', _source(), re.M)


def test_the_section_is_for_reviewers_on_protocol_22_only():
    gate = _method("SegQueue14Logic", "supportsActivity")
    assert "protocol.supports_activity(self.project.protocol_version)" in gate
    shown = _method("SegQueue14Widget", "_updateActivityVisible")
    assert "reviewer and self.logic is not None and self.logic.supportsActivity()" in shown
    assert "self.activityBox.setVisible(shown)" in shown
    build = _method("SegQueue14Widget", "_buildActivitySection")
    assert 'box.text = "Logins and live sessions"' in build
    assert "box.setVisible(False)" in build and "box.collapsed = True" in build
    loggedIn = _method("SegQueue14Widget", "_loggedIn")
    assert "self._updateActivityVisible(reviewer)" in loggedIn
    assert "self._updateActivityVisible(False)" in _method("SegQueue14Widget", "_logOut")


def test_the_protocol_gate_against_project_versions():
    """``supportsActivity``'s rule, on the project an old and a new server report."""
    for version, shown in ((21, False), (20, False), (22, True), (23, True)):
        project = ProjectConfig(protocol_version=version)
        assert protocol.supports_activity(project.protocol_version) is shown


def test_it_fetches_on_open_and_refresh_only_never_polls():
    source = _source()
    build = _method("SegQueue14Widget", "_buildActivitySection")
    assert "box.toggled.connect(self.onActivityToggled)" in build
    assert "self.refreshActivityButton.clicked.connect(self.onRefreshActivity)" in build
    assert "QTimer" not in build
    timers = _method("SegQueue14Widget", "_startTimers")
    assert "Activity" not in timers and "activity" not in timers
    assert source.count("activityAnnotators()") == 1
    assert "activityAnnotators()" in _method("SegQueue14Widget", "onRefreshActivity")


def test_the_draft_opens_read_only_through_the_review_loading_path():
    opened = _method("SegQueue14Widget", "onOpenDraft")
    assert "self._loadReviewScene(volumePath, draftPath, {}, what=\"draft\")" in opened
    assert "self._loadReviewScene(volumePath, segPath, entry)" in _method(
        "SegQueue14Widget", "onOpenReview")
    assert "activitylog.draft_label(info.saved_at)" in opened
    # Read-only: never a claimed submission, so no revise and no Segment Editor.
    assert "_claimedSubmission" not in opened
    assert "self._endReview()" in opened
    for forbidden in (".submit(", "reviseSubmission", "submitVerdict", "saveDraft",
                      "uploadFile", "claimReview", "onVerdict"):
        assert forbidden not in opened, forbidden
    fetch = _method("SegQueue14Logic", "fetchDraft")
    assert "downloadDraft" in fetch and "downloadCaseVolume" in fetch
    for forbidden in ("upload", ".submit(", "saveDraft", "release"):
        assert forbidden not in fetch, forbidden
    editor = _method("SegQueue14Widget", "_updateEnabled")
    assert "self.editorBox.setEnabled(hasCase or reviewing)" in editor
    assert 'reviewing = loggedIn and bool(self._claimedSubmission)' in editor


def test_the_counter_is_fed_by_observers_and_read_on_the_heartbeat_path():
    source = _source()
    assert "\"MouseMoveEvent\"" not in source, "hovering is not activity, and costs most"
    watch = _method("SegQueue14Widget", "_watchActivity")
    assert "interactor.AddObserver(event, self._onActivity)" in watch
    segment = _method("SegQueue14Widget", "_watchSegmentActivity")
    assert "slicer.vtkSegmentation.SegmentModified" in segment
    assert "self._watchSegmentActivity(segmentationNode)" in _method(
        "SegQueue14Widget", "_bindEditor")
    assert "self._unwatchActivity()" in _method("SegQueue14Widget", "cleanup")
    assert "logic.markActive()" in _method("SegQueue14Widget", "_onActivity")
    beat = _method("SegQueue14Logic", "heartbeatCall")
    assert "self.activeMinutes.take()" in beat
    assert "client.sessionHeartbeat(active)" in beat
    assert "client.heartbeat(assignmentId, active)" in beat
    # Older server: exactly the old call.
    assert "return lambda: client.heartbeat(assignmentId)\n" in beat
    widget = _method("SegQueue14Widget", "onHeartbeat")
    assert widget.index('self.background.busy("heartbeat")') < widget.index("heartbeatCall")


def test_drafts_upload_on_the_background_thread_after_a_changed_autosave():
    save = _method("SegQueue14Logic", "autosave")
    assert save.index("self.draftUploads.changed(") > save.index("self.draftState.saved(")
    call = _method("SegQueue14Logic", "draftUploadCall")
    assert "shutil.copyfile(path, copy)" in call
    assert "self.draftUploads.due(assignmentId, now=now)" in call
    upload = _method("SegQueue14Widget", "_uploadDraft")
    assert 'self.background.run(\n            "draft", call,' in upload
    assert "uploads.finished(assignmentId, error is None)" in upload
    for handler in ("onAutosave", "onSaveDraft"):
        assert "self._uploadDraft()" in _method("SegQueue14Widget", handler)
    assert "self.draftUploads.forget(" in _method("SegQueue14Logic", "closeCase")


def test_logins_and_opens_are_recorded_in_the_background():
    loggedIn = _method("SegQueue14Widget", "_loggedIn")
    assert 'self.background.run("session", call)' in loggedIn
    opened = _method("SegQueue14Widget", "_openAssignment")
    assert "activitylog.open_kind(assignment, fresh=fresh, recalled=recalled)" in opened
    assert 'self.background.run("opened", call)' in opened
    assert "self._openAssignment(assignment, fresh=fresh)" in _method(
        "SegQueue14Widget", "onNextCase")
    assert "self._openAssignment(assignment, recalled=True)" in _method(
        "SegQueue14Widget", "onRevise")


@pytest.mark.parametrize("path", ["slicer/SegQueue14/SegQueue14.py", "README.md",
                                  "slicer/SegQueue14/README.md"])
def test_the_transparency_line(path):
    line = act.TRANSPARENCY_LINE
    text = (REPO / path).read_text(encoding="utf-8")
    if path.endswith(".py"):
        build = _method("SegQueue14Widget", "_buildLoginSection")
        assert "act.TRANSPARENCY_LINE" in build and "form.addRow(self.transparencyLabel)" in build
    else:
        assert line in text


def test_setup_survives_no_layout_manager():
    """Without a main window Slicer has no layout manager: the layout-change
    hook is connected only when there is one (found by the in-Slicer self-test)."""
    import ast
    import pathlib

    source = (pathlib.Path(__file__).resolve().parents[1]
              / "slicer" / "SegQueue14" / "SegQueue14.py").read_text()
    tree = ast.parse(source)
    setup = next(n for c in tree.body if isinstance(c, ast.ClassDef)
                 and c.name == "SegQueue14Widget" for n in c.body
                 if isinstance(n, ast.FunctionDef) and n.name == "setup")
    text = ast.get_source_segment(source, setup)
    assert "slicer.app.layoutManager().layoutChanged" not in text
    assert "if layoutManager is not None:" in text


def test_activity_attributes_exist_before_setup():
    """Without a parent, Slicer's base widget calls ``setup`` from its own
    ``__init__``: the D63 attributes ``setup`` uses are set before that call
    (found by the in-Slicer self-test)."""
    import ast
    import pathlib

    source = (pathlib.Path(__file__).resolve().parents[1]
              / "slicer" / "SegQueue14" / "SegQueue14.py").read_text()
    tree = ast.parse(source)
    init = next(n for c in tree.body if isinstance(c, ast.ClassDef)
                and c.name == "SegQueue14Widget" for n in c.body
                if isinstance(n, ast.FunctionDef) and n.name == "__init__")
    text = ast.get_source_segment(source, init)
    base = text.index("ScriptedLoadableModuleWidget.__init__")
    for name in ("_activityObservations", "_activityRows", "_activitySort",
                 "_activityCases", "_viewingDraft", "_segmentActivityObservation"):
        assert -1 < text.index("self.{} =".format(name)) < base, name
