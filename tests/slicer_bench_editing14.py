"""Editing a seeded case with the extended classes on, timed (#417).

    BENCH_CLASSES=4|21 BENCH_SURFACES=0|1 BENCH_OUT=bench.json \\
    xvfb-run -a -s "-screen 0 1600x1200x24" Slicer --no-splash --no-main-window \\
        --python-script tests/slicer_bench_editing14.py

Not a test: it measures, it does not pass or fail, and pytest does not collect it.
One Slicer process per run. ``slicer_bench_extended14.py`` times opening the case and
turning the classes on; this one times what an annotator does next, with every class
in the scene: scrolling, painting, Inverse cut, the draft save, and the panel's
network timers.

The case is that bench's (``make_seed``): a 512 x 512 x 300 CT with a vessel seed of
four vessels and 14 branches, opened as an own seeded case (the four filled from the
seed, D26). With ``BENCH_CLASSES=21`` the 17 extended classes are added (D52) and
``BENCH_BRANCHES`` branches get their seed copy by a first selection, as the panel
does. The four and the filled branches are shown; the views are the Four-Up layout
(Red, Yellow, Green, 3D); ``BENCH_SURFACES=1`` shows the classes in 3D (Show in 3D).

Measured, in order:

* **scroll** -- ms per slice step in each slice view: the offset moved one slice and
  the view rendered, ``BENCH_SCROLL_STEPS`` steps through the seed.
* **paint** -- ms per stroke with Slicer's Paint effect, driven through the Red view's
  interactor as a mouse drag (press, move, release), every view rendered after it.
  ``undo_snapshot_ms`` is the editor's own ``saveStateForUndo`` alone, which every
  stroke starts with.
* **inverse cut** -- the module's Inverse cut on the LAD, a lasso round part of it in
  the Red view; undone after.
* **draft save** -- ``SegQueue14Logic.autosave`` (what the two-minute timer and Save
  draft call): seconds, the ``.seg.nrrd`` size, and the segmentation's labelmap layers
  before and after it. A second save with nothing changed since.
* **paint and inverse cut after the save** -- again, on the layers the save left.
* **network** -- ``heartbeat`` and ``caseNotes`` against a stub server that answers
  after ``BENCH_SERVER_DELAY`` seconds (default 3): how long each call holds the
  calling thread, which for the panel's timers is the UI thread.
* resident and peak memory (``/proc/self/status``) after each step.

``BENCH_MODULE`` picks the module version, as in the other bench.

``BENCH_ACTIVITY=1`` (0.26.0 on, D63) turns the active-time counter on for the whole
run, observed as the panel observes it: a press, wheel or key in any view and every
``SegmentModified`` mark the current minute. Run it with 0 and 1 and compare scroll,
paint and inverse cut; ``activity`` also records the cost of one ``markActive``.
"""

import http.server
import json
import os
import statistics
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import slicer_bench_extended14 as case  # noqa: E402  (the case and its helpers)

CLASSES = int(os.environ.get("BENCH_CLASSES", "21"))
SURFACES = os.environ.get("BENCH_SURFACES", "0") == "1"
OUT = os.environ.get("BENCH_OUT", os.path.abspath("bench_editing14.json"))
BRANCHES = int(os.environ.get("BENCH_BRANCHES", "8"))
SCROLL_STEPS = int(os.environ.get("BENCH_SCROLL_STEPS", "30"))
STROKES = int(os.environ.get("BENCH_STROKES", "5"))
SERVER_DELAY = float(os.environ.get("BENCH_SERVER_DELAY", "3"))
ACTIVITY = os.environ.get("BENCH_ACTIVITY", "0") == "1"

#: The branches filled by a first selection, most of the tree.
FILLED = ["D1", "D2", "S1", "OM1", "OM2", "PDA", "PLB", "Ramus", "D3", "S2", "RMA", "SN"]
#: A point inside the LAD tube (k, j, i): a third of the way from the LM's end.
LAD_POINT = (147, 214, 320)


def ms(seconds):
    return round(1000.0 * seconds, 1)


def summary(samples):
    """``{"median_ms", "max_ms"}`` of a list of seconds."""
    if not samples:
        return {}
    return {"median_ms": ms(statistics.median(samples)), "max_ms": ms(max(samples)),
            "n": len(samples)}


class _SlowHandler(http.server.BaseHTTPRequestHandler):
    """Answers every request after ``SERVER_DELAY`` seconds: a slow server."""

    def _answer(self):
        time.sleep(SERVER_DELAY)
        body = b"[]" if "notes" in self.path else b"{}"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _answer

    def log_message(self, *args):
        pass


def slow_server():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _SlowHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def background_calls(module, logic):
    """The heartbeat and the timed notes refresh as the 0.25.12 panel makes them
    (#417): started on a worker thread (``Background.run``) and collected by a
    ``QTimer`` every ``BACKGROUND_DRAIN_MS``, with the UI thread in Qt's event loop
    meanwhile, as it is between an annotator's strokes. Per call: how long starting
    it held the UI thread, the longest gap between ticks of a 20 ms UI timer while
    it was in flight (what a freeze would show as), and when its answer arrived."""
    import qt

    found = {}
    runner = module.background.Background()
    calls = (("heartbeat", logic.heartbeatCall()), ("notes", logic.caseNotesCall("bench")))
    for name, call in calls:
        loop = qt.QEventLoop()
        ticks = []
        done = []

        def finished(result, error, loop=loop, done=done):
            done.append((time.perf_counter(), error))
            loop.quit()

        tick = qt.QTimer()
        tick.setInterval(20)
        tick.timeout.connect(lambda ticks=ticks: ticks.append(time.perf_counter()))
        drain = qt.QTimer()
        drain.setInterval(module.BACKGROUND_DRAIN_MS)
        drain.timeout.connect(lambda: runner.drain())
        guard = qt.QTimer()
        guard.setSingleShot(True)
        guard.setInterval(int((SERVER_DELAY + 30) * 1000))
        guard.timeout.connect(loop.quit)
        began = time.perf_counter()
        runner.run(name, call, finished)
        found[name + "_start_blocks_s"] = round(time.perf_counter() - began, 4)
        for timer in (tick, drain, guard):
            timer.start()
        loop.exec_()
        for timer in (tick, drain, guard):
            timer.stop()
        stamps = [began] + ticks
        found[name + "_max_ui_gap_s"] = round(max(
            (b - a for a, b in zip(stamps, stamps[1:])), default=0.0), 3)
        found[name + "_answered_after_s"] = (round(done[0][0] - began, 3) if done
                                             else None)
        if done and done[0][1] is not None:
            found[name + "_background_error"] = str(done[0][1])[:200]
    return found


def open_case(result):
    """The seeded case open, its classes as ``BENCH_CLASSES`` asks, shown as the
    annotator would have them. Returns ``(module, logic, volume)``."""
    import numpy as np

    import slicer

    sys.path.insert(0, case.SRC)
    sys.path.insert(0, case.MODULE_DIR)
    import SegQueue14 as module

    from segqueue.protocol import ProjectConfig
    from segqueue14 import labels

    result.update({"slicer": slicer.app.applicationVersion, "module": module.__version__,
                   "classes": CLASSES, "surfaces": SURFACES, "shape": case.SHAPE})
    seed = case.make_seed(np)
    volume = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLScalarVolumeNode", "bench-ct")
    slicer.util.updateVolumeFromArray(volume, np.where(seed > 0, 400, -100).astype(np.int16))
    volume.SetSpacing(*case.SPACING)
    cache = os.path.join(os.path.dirname(OUT), "bench-editing-cache")
    logic = module.SegQueue14Logic(cacheRoot=cache)
    logic.project = ProjectConfig(name="bench", instructions=labels.INSTRUCTIONS,
                                  segments=labels.segment_specs())
    logic.extendedClasses = False
    logic.volumeNode = volume

    class Assignment:
        assignment_id = case_name = case_id = "bench"
        attempt = 1
        has_seed, has_prelabel = True, False

    logic.assignment = Assignment()
    logic._loadOrCreateSegmentation({})
    os.makedirs(logic.cache.caseDir("bench"), exist_ok=True)
    seedNode = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLLabelMapVolumeNode", "bench-seed")
    slicer.util.updateVolumeFromArray(seedNode, seed)
    seedNode.CopyOrientation(volume)
    seedPath = os.path.join(logic.cache.caseDir("bench"), "seed.nii.gz")
    slicer.util.saveNode(seedNode, seedPath)
    slicer.mrmlScene.RemoveNode(seedNode)
    logic.seedSegmentId = logic._importHelper(seedPath, "~ vessel seed (not submitted)",
                                              (0.95, 0.85, 0.2), 0.25)
    logic._prefillClassesFromSeed(logic.assignment)
    logic.setClassesVisible(False)
    node = logic.segmentationNode
    display = node.GetDisplayNode()
    shown = [logic.segmentIdFor(n) for n in labels.NAMES]
    if CLASSES == 21:
        logic.extendedClasses = True
        logic.addExtendedClasses()
        for name in FILLED[:BRANCHES]:
            segmentId = logic.segmentIdFor(name)
            logic.seedOnFirstSelection(segmentId)
            shown.append(segmentId)
    for segmentId in shown:
        display.SetSegmentVisibility(segmentId, True)
    if SURFACES:
        logic.showPrelabelIn3d()
    result["segments"] = node.GetSegmentation().GetNumberOfSegments()
    result["shown"] = len(shown)
    result["opened"] = dict(zip(("layers", "layer_voxels"), case.layers(node)),
                            **case.memory())
    return module, logic, volume


def main():
    import numpy as np
    import qt
    import vtk

    import slicer

    result = {}
    module, logic, volume = open_case(result)
    node = logic.segmentationNode

    # ------------------------------------------------------------- the views
    viewport = None
    layoutManager = slicer.app.layoutManager()
    if layoutManager is None:  # --no-main-window: a layout of our own
        viewport = qt.QWidget()
        viewport.resize(1400, 1000)
        layoutManager = slicer.qSlicerLayoutManager(viewport)
        layoutManager.setMRMLScene(slicer.mrmlScene)
        slicer.app.setLayoutManager(layoutManager)
        viewport.show()
    layoutManager.setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
    slicer.util.setSliceViewerLayers(background=volume, fit=True)
    slicer.app.processEvents()
    views = {name: layoutManager.sliceWidget(name) for name in ("Red", "Yellow", "Green")}
    threeD = layoutManager.threeDWidget(0).threeDView()
    if SURFACES:
        threeD.resetFocalPoint()
    ijkToRas = vtk.vtkMatrix4x4()
    volume.GetIJKToRASMatrix(ijkToRas)
    k, j, i = LAD_POINT
    ladRas = ijkToRas.MultiplyPoint([i, j, k, 1])[:3]

    def centre():
        for widget in views.values():
            widget.sliceLogic().FitSliceToAll()
            widget.mrmlSliceNode().JumpSliceByCentering(*ladRas)
        slicer.app.processEvents()

    def renderAll():
        slicer.app.processEvents()
        for widget in views.values():
            widget.sliceView().forceRender()
        threeD.forceRender()

    centre()
    renderAll()

    # ------------------------------------------------- the activity counter
    activity = {"on": False}
    if ACTIVITY and getattr(module, "ACTIVITY_VIEW_EVENTS", None) and module.act:
        logic.activeMinutes = module.act.ActiveMinutes()
        interactors = [w.sliceView().interactor() for w in views.values()]
        interactors.append(threeD.interactor())
        for interactor in interactors:
            for event in module.ACTIVITY_VIEW_EVENTS:
                interactor.AddObserver(event, lambda *a: logic.markActive())
        node.GetSegmentation().AddObserver(slicer.vtkSegmentation.SegmentModified,
                                           lambda *a: logic.markActive())
        began = time.perf_counter()
        for _ in range(100000):
            logic.markActive()
        activity = {"on": True, "mark_us": round(
            1e6 * (time.perf_counter() - began) / 100000, 3)}
    result["activity"] = activity

    # ---------------------------------------------------------------- scroll
    scroll = {}
    for name, widget in views.items():
        sliceLogic = widget.sliceLogic()
        start = sliceLogic.GetSliceOffset()
        step = {"Red": case.SPACING[2], "Yellow": case.SPACING[0],
                "Green": case.SPACING[1]}[name]
        samples = []
        for n in range(1, SCROLL_STEPS + 1):
            began = time.perf_counter()
            sliceLogic.SetSliceOffset(start + n * step)
            slicer.app.processEvents()
            widget.sliceView().forceRender()
            samples.append(time.perf_counter() - began)
        sliceLogic.SetSliceOffset(start)
        scroll[name] = summary(samples)
    renderAll()
    result["scroll"] = scroll
    # The CT alone: the same steps in Red with the segmentation hidden in 2D.
    display = node.GetDisplayNode()
    display.SetVisibility2D(False)
    sliceLogic = views["Red"].sliceLogic()
    start = sliceLogic.GetSliceOffset()
    samples = []
    for n in range(1, SCROLL_STEPS + 1):
        began = time.perf_counter()
        sliceLogic.SetSliceOffset(start + n * case.SPACING[2])
        slicer.app.processEvents()
        views["Red"].sliceView().forceRender()
        samples.append(time.perf_counter() - began)
    sliceLogic.SetSliceOffset(start)
    display.SetVisibility2D(True)
    renderAll()
    result["scroll_ct_only"] = {"Red": summary(samples)}

    # ---------------------------------------------------------- the editor
    module.registerInverseCutEffect()  # before the editor: it lists the effects once
    editorNode = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLSegmentEditorNode")
    module.overlap.allow_overlap(editorNode, slicer.vtkMRMLSegmentEditorNode)
    editor = slicer.qMRMLSegmentEditorWidget()
    editor.setMRMLScene(slicer.mrmlScene)
    editor.setMRMLSegmentEditorNode(editorNode)
    editor.setSegmentationNode(node)
    try:
        editor.setSourceVolumeNode(volume)
    except AttributeError:
        editor.setMasterVolumeNode(volume)
    editorNode.SetSelectedSegmentID(logic.segmentIdFor("LAD"))
    editor.show()
    slicer.app.processEvents()

    red = views["Red"]
    interactor = red.sliceView().interactor()
    width, height = red.sliceView().renderWindow().GetSize()
    cx, cy = width // 2, height // 2

    def ladVoxels():
        return int(np.count_nonzero(slicer.util.arrayFromSegmentBinaryLabelmap(
            node, logic.segmentIdFor("LAD"), volume)))

    surfaceEvents = []

    @vtk.calldata_type(vtk.VTK_STRING)
    def onRepresentation(caller, event, segmentId):
        surfaceEvents.append(segmentId)

    # A segment whose closed surface (or any non-source representation) was
    # rebuilt: what a stroke costs the 3D view, beyond drawing it.
    node.GetSegmentation().AddObserver(slicer.vtkSegmentation.RepresentationModified,
                                       onRepresentation)

    def drag(points):
        interactor.SetEventPosition(int(points[0][0]), int(points[0][1]))
        interactor.InvokeEvent(vtk.vtkCommand.LeftButtonPressEvent)
        for x, y in points[1:]:
            interactor.SetEventPosition(int(x), int(y))
            interactor.InvokeEvent(vtk.vtkCommand.MouseMoveEvent)
        interactor.InvokeEvent(vtk.vtkCommand.LeftButtonReleaseEvent)

    def paint():
        editor.setActiveEffectByName("Paint")
        effect = editor.activeEffect()
        effect.setParameter("BrushSphere", 0)
        effect.setCommonParameter("BrushRelativeDiameter", 1.0)
        effect.setCommonParameter("BrushAbsoluteDiameter", 2.0)
        effect.setCommonParameter("BrushDiameterIsRelative", 0)
        slicer.app.processEvents()
        before = ladVoxels()
        rebuilt, edit, slices, view3d, total, redraws = [], [], [], [], [], []
        window = threeD.renderWindow()
        for n in range(STROKES):
            del surfaceEvents[:]
            drawn = []
            tag = window.AddObserver(vtk.vtkCommand.EndEvent,
                                     lambda *a, drawn=drawn: drawn.append(1))
            offset = 4 * n
            stroke = [(cx - 20 + offset + s, cy - 10 + s // 2) for s in range(0, 40, 2)]
            began = time.perf_counter()
            drag(stroke)
            slicer.app.processEvents()
            edited = time.perf_counter()
            for widget in views.values():
                widget.sliceView().forceRender()
            sliced = time.perf_counter()
            threeD.forceRender()
            done = time.perf_counter()
            edit.append(edited - began)
            slices.append(sliced - edited)
            view3d.append(done - sliced)
            total.append(done - began)
            window.RemoveObserver(tag)
            redraws.append(len(drawn))
            rebuilt.append(len(set(surfaceEvents)))
        editor.setActiveEffectByName("")
        return dict(summary(total), edit=summary(edit), render_2d=summary(slices),
                    render_3d=summary(view3d), lad_voxels_added=ladVoxels() - before,
                    segments_rebuilt_per_stroke=max(rebuilt) if rebuilt else 0,
                    redraws_3d_per_stroke=max(redraws) if redraws else 0)

    def undoSnapshot():
        samples = []
        for _ in range(3):
            began = time.perf_counter()
            editor.saveStateForUndo()
            samples.append(time.perf_counter() - began)
        return summary(samples)

    statuses = []
    slicer.util.showStatusMessage = lambda text, *args: statuses.append(text)

    def inverseCut():
        before = ladVoxels()
        editor.setActiveEffectByName("Inverse cut")
        slicer.app.processEvents()
        active = editor.activeEffect()
        if active is None or active.name != "Inverse cut":
            raise RuntimeError("Inverse cut is not active: {}".format(
                active.name if active else None))
        # Round a 24 x 24 voxel square of the LAD's slice, centred on LAD_POINT,
        # mapped to the Red view's XY as the mouse would have to go round it.
        xyFromRas = vtk.vtkMatrix4x4()
        vtk.vtkMatrix4x4.Invert(red.mrmlSliceNode().GetXYToRAS(), xyFromRas)
        k, j, i = LAD_POINT
        lasso = []
        for di, dj in ((-12, -12), (12, -12), (12, 12), (-12, 12), (-12, -12)):
            ras = ijkToRas.MultiplyPoint([i + di, j + dj, k, 1])
            lasso.append(xyFromRas.MultiplyPoint(ras)[:2])
        began = time.perf_counter()
        drag(lasso)
        renderAll()
        took = time.perf_counter() - began
        after = dict(zip(("layers", "layer_voxels"), case.layers(node)),
                     lad_voxels_kept=ladVoxels(), lad_voxels_before=before)
        editor.undo()
        renderAll()
        editor.setActiveEffectByName("")
        return dict(ms=ms(took), status=statuses[-1:], **after)

    def layerState():
        count, voxels = case.layers(node)
        return {"layers": count, "layer_voxels": voxels,
                "largest_layer": (case.layer_extents(node) or [None])[0]}

    result["undo_snapshot"] = undoSnapshot()
    result["paint"] = dict(paint(), **layerState())
    result["inverse_cut"] = inverseCut()
    result["before_save"] = dict(layerState(), **case.memory())

    # ------------------------------------------------------------ draft save
    path = logic.cache.workPath("bench")
    del surfaceEvents[:]
    renders = []
    renderTag = threeD.renderWindow().AddObserver(
        vtk.vtkCommand.EndEvent, lambda *a: renders.append(time.perf_counter()))
    began = time.perf_counter()
    saved = logic.autosave()
    took = time.perf_counter() - began
    threeD.renderWindow().RemoveObserver(renderTag)
    # Redraws of the 3D view inside the save: with software OpenGL (xvfb) each
    # costs what ``paint``'s ``render_3d`` does, so they dominate there.
    result["autosave_3d_renders"] = len(renders)
    result["autosave_segments_rebuilt"] = len(set(surfaceEvents))
    result["autosave_rebuild_events"] = len(surfaceEvents)
    began = time.perf_counter()
    renderAll()
    result["render_after_save_s"] = round(time.perf_counter() - began, 3)
    result["autosave"] = dict(saved=bool(saved), seconds=round(took, 3),
                              mb=round(os.path.getsize(path) / 1e6, 2)
                              if os.path.exists(path) else None,
                              **layerState())
    renderAll()
    began = time.perf_counter()
    logic.autosave()
    result["autosave_unchanged"] = {"seconds": round(time.perf_counter() - began, 3)}

    result["undo_snapshot_after_save"] = undoSnapshot()
    result["paint_after_save"] = dict(paint(), **layerState())
    result["inverse_cut_after_save"] = inverseCut()
    result["after_save"] = dict(layerState(), **case.memory())

    # ------------------------------------------------------------- network
    from SegQueue14Lib.client import SegQueue14Client

    server = slow_server()
    logic.client = SegQueue14Client("http://127.0.0.1:{}".format(server.server_port),
                                    extensionVersion=module.__version__)
    logic.client.token = "bench"
    network = {"server_delay_s": SERVER_DELAY}
    for name, call in (("heartbeat", logic.heartbeat), ("notes", logic.caseNotes)):
        began = time.perf_counter()
        try:
            call()
        except Exception as exc:  # the timing is the point, not the answer
            network[name + "_error"] = str(exc)[:200]
        network[name + "_blocks_s"] = round(time.perf_counter() - began, 3)
    if hasattr(module, "background"):  # 0.25.12 on: the panel's timers, on a thread
        network.update(background_calls(module, logic))
    server.shutdown()
    result["network"] = network
    if activity["on"]:
        activity["active_seconds_counted"] = logic.activeMinutes.take(time.time() + 120)
    result["memory"] = case.memory()
    return result


if __name__ == "__main__":
    try:
        report = main()
    except Exception:
        report = {"error": traceback.format_exc()}
    with open(OUT, "w") as handle:
        json.dump(report, handle, indent=1)

    import slicer  # noqa: E402  (only importable inside Slicer)

    slicer.app.exit(0 if "error" not in report else 1)
