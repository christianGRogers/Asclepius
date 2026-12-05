"""#417: the draft save skips an unchanged segmentation, and the panel's network
timers run off the UI thread -- ``draftstate.py``, ``background.py`` and
``SegQueue14Client.detached``, on stand-ins.

Inside Slicer, ``tests/slicer_selftest14.py`` (``run_autosave``) checks the same
against a real segmentation: a second save with nothing changed writes nothing, and
a stroke, an undo, a rename or a new segment are all saved; and that the cropped
draft reopens voxel for voxel. ``tests/slicer_bench_editing14.py`` measures it.
"""

import importlib.util
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIB = REPO / "slicer" / "SegQueue14" / "SegQueue14Lib"
MODULE = REPO / "slicer" / "SegQueue14" / "SegQueue14.py"


def _load(name):
    spec = importlib.util.spec_from_file_location(name + "_test417", LIB / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


draftstate = _load("draftstate")
background = _load("background")

# ------------------------------------------------------------------ stand-ins

_CLOCK = [0]


def _tick():
    """VTK's modification time: one global counter."""
    _CLOCK[0] += 1
    return _CLOCK[0]


class _Obj:
    def __init__(self):
        self.mtime = _tick()

    def Modified(self):
        self.mtime = _tick()

    def GetMTime(self):
        return self.mtime


class _Segment(_Obj):
    def __init__(self, name):
        super().__init__()
        self.name = name

    def SetName(self, name):
        self.name = name
        self.Modified()


class _Segmentation(_Obj):
    """Segments and labelmap layers, as ``vtkSegmentation`` lists them."""

    def __init__(self, names):
        super().__init__()
        self.order = list(names)
        self.segments = {name: _Segment(name) for name in names}
        self.layers = [_Obj() for _ in names]

    def GetNumberOfSegments(self):
        return len(self.order)

    def GetNthSegmentID(self, index):
        return self.order[index]

    def GetSegment(self, segment_id):
        return self.segments.get(segment_id)

    def GetNumberOfLayers(self):
        return len(self.layers)

    def GetLayerDataObject(self, index):
        return self.layers[index]


def _state(seg, path="/cache/a1/work.seg.nrrd"):
    state = draftstate.DraftState()
    state.saved(seg, path)
    return state, path


def _exists(_path):
    return True


# ------------------------------------------------------------------ draftstate


def test_nothing_changed_is_unchanged():
    seg = _Segmentation(["LM", "LAD"])
    state, path = _state(seg)
    assert state.unchanged(seg, path, exists=_exists)
    assert state.unchanged(seg, path, exists=_exists)


def test_a_stroke_is_a_change():
    """Paint, Erase, Inverse cut and the seed copies modify a layer in place."""
    seg = _Segmentation(["LM", "LAD"])
    state, path = _state(seg)
    seg.layers[1].Modified()
    assert not state.unchanged(seg, path, exists=_exists)


def test_a_layer_replaced_is_a_change_even_with_an_older_stamp():
    """Undo puts an earlier copy back: another object, made before the save."""
    seg = _Segmentation(["LM", "LAD"])
    earlier = _Obj()                      # the undo snapshot, made first
    seg.layers[1].Modified()
    state, path = _state(seg)
    replaced, seg.layers[1] = seg.layers[1], earlier
    assert earlier.GetMTime() < replaced.GetMTime()
    assert not state.unchanged(seg, path, exists=_exists)


def test_a_rename_a_new_segment_a_removal_and_a_reorder_are_changes():
    seg = _Segmentation(["LM", "LAD", "LCx"])
    state, path = _state(seg)
    seg.segments["LAD"].SetName("D1")
    assert not state.unchanged(seg, path, exists=_exists)

    state, path = _state(seg)
    seg.order.append("RCA")
    seg.segments["RCA"] = _Segment("RCA")
    assert not state.unchanged(seg, path, exists=_exists)

    state, path = _state(seg)
    seg.order.remove("LCx")
    assert not state.unchanged(seg, path, exists=_exists)

    state, path = _state(seg)
    seg.order.reverse()
    assert not state.unchanged(seg, path, exists=_exists)


def test_the_segmentations_own_settings_are_a_change():
    seg = _Segmentation(["LM"])
    state, path = _state(seg)
    seg.Modified()                        # e.g. a conversion parameter
    assert not state.unchanged(seg, path, exists=_exists)


def test_another_file_a_missing_file_or_nothing_saved_yet_is_saved():
    seg = _Segmentation(["LM"])
    assert not draftstate.DraftState().unchanged(seg, "/x", exists=_exists)
    state, path = _state(seg)
    assert not state.unchanged(seg, "/cache/other/work.seg.nrrd", exists=_exists)
    assert not state.unchanged(seg, path, exists=lambda p: False)
    state.forget()
    assert not state.unchanged(seg, path, exists=_exists)


def test_a_segmentation_that_cannot_be_read_is_always_saved():
    class Broken:
        def GetNumberOfSegments(self):
            raise RuntimeError("gone")

        def GetMTime(self):
            return 1

    assert draftstate.fingerprint(Broken()) is None
    assert draftstate.fingerprint(None) is None
    state = draftstate.DraftState()
    state.saved(Broken(), "/p")
    assert not state.unchanged(Broken(), "/p", exists=_exists)


def test_a_vtk_objects_address_is_part_of_it():
    class Wrapped(_Obj):
        def __init__(self, address):
            super().__init__()
            self.__this__ = address

    a = Wrapped("_0000aa_p_vtkOrientedImageData")
    assert draftstate._address(a) == "_0000aa_p_vtkOrientedImageData"
    assert draftstate._address(_Obj()) != draftstate._address(_Obj())


def test_autosave_consults_the_draft_state_and_crops_the_file():
    """The module's autosave: skips through ``draftState``, records only after a
    successful save, forgets on failure and on close, and crops the write."""
    source = MODULE.read_text(encoding="utf-8")
    notes = "    # " + "-" * 61 + " notes"
    body = source[source.index("    def autosave(self):"):source.index(notes)]
    assert "self.draftState.unchanged(segmentation, path)" in body
    assert "slicer.util.saveNode(self.segmentationNode, path, DRAFT_WRITE)" in body
    assert body.index("with _renderingPaused():") < body.index("slicer.util.saveNode")
    paused = source[source.index("class _renderingPaused"):source.index("def _segmentIdIn")]
    assert "self.app.pauseRender()" in paused and "self.app.resumeRender()" in paused
    assert body.index("slicer.util.saveNode") < body.index("self.draftState.saved(")
    assert body.count("self.draftState.forget()") == 2
    close = source[source.index("    def closeCase(self"):source.index("    def bankTime(self)")]
    assert "self.draftState.forget()" in close
    assert 'DRAFT_WRITE = {"cropToMinimumExtent": True}' in source


# ------------------------------------------------------------------ background


def _drain_until(runner, count, timeout=5.0):
    done = 0
    deadline = time.time() + timeout
    while done < count and time.time() < deadline:
        done += runner.drain()
        time.sleep(0.01)
    return done


def test_a_call_runs_off_the_calling_thread_and_its_result_comes_back_on_drain():
    runner = background.Background()
    seen = []
    caller = threading.get_ident()
    assert runner.run("notes", lambda: threading.get_ident(),
                      lambda result, error: seen.append((result, error, threading.get_ident())))
    assert _drain_until(runner, 1) == 1
    (worker, error, drained_on), = seen
    assert worker != caller and error is None and drained_on == caller
    assert not runner.busy("notes")


def test_a_slow_call_does_not_hold_the_caller_and_is_not_started_twice():
    runner = background.Background()
    release = threading.Event()
    calls = []

    def slow():
        calls.append(1)
        release.wait(5)
        return "late"

    began = time.perf_counter()
    assert runner.run("heartbeat", slow)
    assert time.perf_counter() - began < 0.5
    assert runner.busy("heartbeat")
    assert not runner.run("heartbeat", slow)        # still running: not again
    assert runner.run("notes", lambda: "other")     # another key is free
    release.set()
    assert _drain_until(runner, 2) == 2
    assert calls == [1]
    assert runner.run("heartbeat", lambda: None)    # free again once drained
    _drain_until(runner, 1)


def test_errors_reach_on_done_and_on_done_errors_are_swallowed():
    runner = background.Background()
    got = []

    def fails():
        raise RuntimeError("server down")

    runner.run("notes", fails, lambda result, error: got.append((result, str(error))))
    runner.run("heartbeat", lambda: 1, lambda result, error: 1 / 0)
    assert _drain_until(runner, 2) == 2
    assert got == [(None, "server down")]


def test_the_panel_runs_heartbeat_and_timed_notes_in_the_background():
    """The widget's timers go through ``Background``; Refresh stays immediate."""
    source = MODULE.read_text(encoding="utf-8")
    heartbeat = source[source.index("    def onHeartbeat(self):"):
                       source.index("    def onDrainBackground")]
    assert 'self.background.run("heartbeat", call)' in heartbeat
    assert "self.logic.heartbeat()" not in heartbeat
    notes = source[source.index("    def onNotesTimer(self):"):source.index("    def _notesCaseId")]
    assert 'self.background.run("notes", call, done)' in notes
    assert "self.onRefreshNotes" not in notes
    assert "self.drainTimer.timeout.connect(self.onDrainBackground)" in source
    assert "self.notesTimer, self.drainTimer):" in source  # stopped on cleanup


# ------------------------------------------------------------------ client


def test_a_detached_client_has_its_own_session_and_the_same_login():
    sys.path.insert(0, str(REPO / "src"))
    sys.path.insert(0, str(REPO / "slicer" / "SegQueue14"))
    from SegQueue14Lib import SegQueue14Client

    client = SegQueue14Client("https://segqueue.example.edu", extensionVersion="0.25.12")
    client.token, client.user = "tok", {"login": "a"}
    other = client.detached()
    assert other is not client and other.session is not client.session
    assert (other.serverUrl, other.token, other.user, other.extensionVersion) == (
        client.serverUrl, "tok", {"login": "a"}, "0.25.12")
    assert other.loggedIn
