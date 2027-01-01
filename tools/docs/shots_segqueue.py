"""Screenshots for the annotator and reviewer guides, from a real Slicer and a real server.

    GUIDE_SHOTS_OUT=<out> GUIDE_SHOTS_WORK=<server work folder> \\
    xvfb-run -a -s "-screen 0 1600x1050x24" Slicer --no-splash \\
        --additional-module-paths slicer/SegQueue14 --python-script tools/docs/shots_segqueue.py

Against the local test server of ``tools/docs/guide_server.py`` (test accounts, a public
CT, a synthetic seed). ``annotator1`` logs in, opens a case, "trims" its classes (the
synthetic tubes, labelled by vessel, stand in for an annotator's editing), tries the
extended classes, saves a draft and submits; ``annotator2`` submits a second read of the
same case; ``reviewer1`` opens the queue, a submission and Compare reads. Each step that
the guides show is saved under ``<out>/annotator`` or ``<out>/reviewer``.
"""

import os
import sys
import traceback

import slicer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shotlib as S  # noqa: E402

CLASSES = os.environ.get("GUIDE_SHOTS_CLASSES", os.path.join(S.WORK, "..", "data",
                                                              "classes.nii.gz"))
VALUES = {"LM": 1, "LAD": 2, "LCx": 3, "RCA": 4, "D1": 8, "OM1": 14}


def box(w, title):
    import ctk

    for b in w.parent.findChildren(ctk.ctkCollapsibleButton):
        if b.text == title:
            return b
    return None


def widget():
    slicer.util.selectModule("SegQueue14")
    S.pump(0.5)
    return slicer.modules.segqueue14.widgetRepresentation().self()


def login(w, dialogs, user, shot=None, offer_shot=None):
    w.serverEdit.setText(S.PUBLIC_URL)
    w.userEdit.setText(user)
    w.passwordEdit.setText(S.passwords()[user])
    if shot:
        S.grab(w.loginBox, shot, "annotator")
    w.serverEdit.setText(S.URL)
    dialogs.expect(offer_shot, "No")
    w.onLogin()
    S.wait_for(lambda: w.logic.client is not None and "Logged in" in w.statusLabel.text
               or user in w.statusLabel.text, 60, "login")
    S.pump(1.0)
    S.log("status:", w.statusLabel.text)


def logout(w, dialogs):
    dialogs.expect(None, "Yes")
    w.onLogout()
    S.pump(1.5)


def class_arrays():
    node = slicer.util.loadVolume(CLASSES, {"show": False, "labelmap": True})
    array = slicer.util.arrayFromVolume(node).copy()
    slicer.mrmlScene.RemoveNode(node)
    return array


def segment_ids(seg):
    s = seg.GetSegmentation()
    return {s.GetNthSegment(i).GetName(): s.GetNthSegmentID(i)
            for i in range(s.GetNumberOfSegments())}


def put(seg, volume, name, mask):
    ids = segment_ids(seg)
    slicer.util.updateSegmentBinaryLabelmapFromArray(mask.astype("uint8"), seg, ids[name],
                                                     volume)


def show_only(seg, names, also_seed=False):
    display = seg.GetDisplayNode()
    for name, sid in segment_ids(seg).items():
        visible = name in names or (also_seed and "seed" in name.lower())
        display.SetSegmentVisibility(sid, visible)


def case_volume(w):
    node = w.logic.volumeNode if hasattr(w.logic, "volumeNode") else None
    if node is None:
        nodes = slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode")
        node = nodes[0] if nodes else None
    return node


CENTRE = []


def tree_centre():
    """The synthetic tree's centre in RAS (the middle of its voxels), from the classes
    file on the CT grid."""
    import numpy as np
    import vtk

    if not CENTRE:
        node = slicer.util.loadVolume(CLASSES, {"show": False, "labelmap": True})
        k, j, i = np.nonzero(slicer.util.arrayFromVolume(node))
        matrix = vtk.vtkMatrix4x4()
        node.GetIJKToRASMatrix(matrix)
        ras = matrix.MultiplyPoint([float(i.mean()), float(j.mean()), float(k.mean()), 1.0])
        CENTRE.extend(ras[:3])
        slicer.mrmlScene.RemoveNode(node)
    return list(CENTRE)


def frame_views(seg=None, zoom=1.0):
    lm = slicer.app.layoutManager()
    lm.setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
    S.pump(0.5)
    if seg is not None:
        seg.CreateClosedSurfaceRepresentation()
    c = tree_centre()
    # Slices through the tree: axial near the top of the heart, where the LM, LCx
    # and RCA run; coronal and sagittal through the middle.
    offsets = {"Red": c[2] + 18, "Green": c[1], "Yellow": c[0]}
    for name, offset in offsets.items():
        logic = lm.sliceWidget(name).sliceLogic()
        node = logic.GetSliceNode()
        logic.FitSliceToAll()
        fov = node.GetFieldOfView()
        node.SetFieldOfView(160, 160 * fov[1] / fov[0], fov[2])
        node.JumpSliceByCentering(*c)
        logic.SetSliceOffset(offset)
    view = lm.threeDWidget(0).threeDView()
    node = view.mrmlViewNode()
    node.SetBoxVisible(False)
    node.SetAxisLabelsVisible(False)
    cam = slicer.modules.cameras.logic().GetViewActiveCameraNode(node)
    camera = cam.GetCamera()
    camera.SetFocalPoint(*c)
    camera.SetPosition(c[0], c[1] + 340.0 / zoom, c[2])
    camera.SetViewUp(0, 0, 1)
    camera.SetViewAngle(30)
    view.renderWindow().GetRenderers().GetFirstRenderer().ResetCameraClippingRange()
    view.forceRender()
    S.pump(1.0)


def annotator(dialogs):
    w = widget()
    S.grab(w.parent, "00-panel-before-login", "_log")
    # The update banner, as the module shows it when a newer release is out (a
    # made-up next version: the module's own _showUpdate draws it).
    # Run from a checkout, the module would add "updates with git": draw the banner
    # an installed copy shows.
    module = sys.modules[type(w).__module__]
    real = module.updater.canInstall
    module.updater.canInstall = lambda _path: (True, "")
    try:
        w._showUpdate({"tag_name": "segqueue-v0.27.0", "name": "",
                       "html_url": "https://github.com/christianGRogers/Asclepius/releases"})
    finally:
        module.updater.canInstall = real
    S.pump(0.3)
    S.grab(w.updateBanner, "16-update-banner", "annotator")
    w.updateBanner.setVisible(False)
    login(w, dialogs, "annotator1", shot="01-login", offer_shot="02-stay-logged-in")
    S.grab(w.parent, "03-logged-in", "annotator",
           S.rect_of([w.loginBox, w.nextButton.parentWidget()], w.parent))

    w.onNextCase()
    S.wait_for(lambda: w.logic.assignment is not None and w.logic.segmentationNode is not None,
               300, "the case to open")
    S.pump(3.0)
    seg = w.logic.segmentationNode
    volume = case_volume(w)
    S.log("segments:", list(segment_ids(seg)))
    frame_views(seg)
    S.grab(S.main_window(), "04-case-open", "annotator")
    S.grab(w.caseBox, "05-case-section", "annotator")
    S.grab(w.editorBox, "06-segment-editor", "annotator")

    # One class selected: it is shown, still the whole seed.
    ids = segment_ids(seg)
    w.editorWidget.setCurrentSegmentID(ids["LAD"])
    S.pump(1.0)
    S.grab(S.main_window(), "07-class-selected", "annotator")

    # "Trimmed": each class becomes its own vessel (what the annotator's editing gives).
    labels = class_arrays()
    for name in ("LM", "LAD", "LCx", "RCA"):
        put(seg, volume, name, labels == VALUES[name] if name != "LAD"
            else (labels == 2) | (labels == 8))
    put(seg, volume, "LCx", (labels == 3) | (labels == 14))
    show_only(seg, {"LM", "LAD", "LCx", "RCA"})
    w.editorWidget.setCurrentSegmentID(ids["RCA"])
    frame_views(seg)
    S.grab(S.main_window(), "08-classes-trimmed", "annotator")

    for effect, shot in (("Inverse cut", "09-inverse-cut"), ("Scissors", "10-scissors"),
                         ("Draw tube", "11-draw-tube")):
        w.editorWidget.setActiveEffectByName(effect)
        S.pump(0.8)
        S.grab(w.editorBox, shot, "annotator")
    w.editorWidget.setActiveEffectByName("")

    # Extended classes: on, D1 selected, the diagonal moved out of the LAD into D1.
    w.extendedCheck.setChecked(True)
    S.pump(1.5)
    ids = segment_ids(seg)
    w.editorWidget.setCurrentSegmentID(ids["D1"])
    S.pump(1.5)
    put(seg, volume, "D1", labels == 8)
    put(seg, volume, "LAD", labels == 2)
    S.pump(0.5)
    S.grab(w.editorBox, "12-extended-classes", "annotator")
    w.extendedCheck.setChecked(False)
    S.pump(1.0)

    w.noteInput.setText("Distal RCA is faint below the crux.")
    w.onSaveDraft()
    S.pump(2.0)
    S.log("after save:", w.statusLabel.text)
    S.grab(box(w, "Submit"), "13-save-and-submit", "annotator")

    dialogs.expect("14-submit-confirm", "Yes")
    w.onSubmit()
    S.wait_for(lambda: w.logic.assignment is None, 300, "the submit")
    S.pump(2.0)
    if hasattr(w, "mySubmissionsBox"):
        w.mySubmissionsBox.collapsed = False
        S.pump(0.5)
        w.onRefreshMySubmissions()
        S.pump(2.0)
        S.grab(w.parent, "15-my-submissions", "annotator",
               S.rect_of([w.mySubmissionsBox], w.parent))
    logout(w, dialogs)
    return labels


def annotator2(dialogs, labels):
    import numpy as np
    from scipy import ndimage

    w = widget()
    login(w, dialogs, "annotator2")
    w.onNextCase()
    S.wait_for(lambda: w.logic.assignment is not None and w.logic.segmentationNode is not None,
               300, "the second read to open")
    S.pump(2.0)
    seg, volume = w.logic.segmentationNode, case_volume(w)
    # A second read that differs: a fuller LAD, the diagonal left in it, and a
    # shorter RCA.
    lad = ndimage.binary_dilation((labels == 2) | (labels == 8), iterations=1)
    rca = labels == 4
    zs = np.nonzero(rca)[0]
    rca[: int(np.percentile(zs, 35))] = False
    put(seg, volume, "LM", labels == 1)
    put(seg, volume, "LAD", lad)
    put(seg, volume, "LCx", (labels == 3) | (labels == 14))
    put(seg, volume, "RCA", rca)
    dialogs.expect(None, "Yes")
    w.onSubmit()
    S.wait_for(lambda: w.logic.assignment is None, 300, "the second submit")
    logout(w, dialogs)


def reviewer(dialogs):
    w = widget()
    login(w, dialogs, "reviewer1")
    w.caseBox.collapsed = True
    w.reviewBox.collapsed = False
    w.onRefreshReview()
    S.pump(2.0)
    table = w.reviewTable
    row = next((r for r in range(table.rowCount)
                if table.item(r, 1) and table.item(r, 1).text() == "annotator1"), 0)
    table.selectRow(row)
    S.pump(1.5)
    S.grab(w.reviewBox, "01-queue", "reviewer")
    w.onOpenReview()
    S.wait_for(lambda: bool(w._claimedSubmission), 300, "the submission to open")
    S.pump(3.0)
    seg = next(iter(slicer.util.getNodesByClass("vtkMRMLSegmentationNode")), None)
    frame_views(seg)
    S.grab(S.main_window(), "02-review-open", "reviewer")
    S.grab(w.reviewBox, "03-review-section", "reviewer")
    S.grab(w.editorBox, "04-review-editor", "reviewer")

    if w.compareButton.enabled:
        w.onCompareReads()
        S.pump(4.0)
        frame_views()
        S.grab(S.main_window(), "05-compare", "reviewer")
        S.grab(w.reviewBox, "06-compare-panel", "reviewer")
        w.onCloseComparison()
        S.pump(1.0)
    else:
        S.log("Compare reads is not enabled")

    dialogs.expect("07-mark-defect", "Cancel")
    w.onToggleDefect()
    S.pump(1.5)
    w.reviewFilter.setCurrentIndex(3)
    S.pump(2.0)
    S.grab(w.reviewBox, "08-waiting-filter", "reviewer",
           S.rect_of([w.reviewFilter, w.reviewTable], w.reviewBox, 8))
    if hasattr(w, "activityBox"):
        w.activityBox.collapsed = False
        S.pump(2.0)
        S.grab(w.activityBox, "09-logins-and-sessions", "reviewer")
    logout(w, dialogs)


def main():
    S.setup_window()
    dialogs = S.Dialogs("annotator")
    try:
        labels = annotator(dialogs)
        annotator2(dialogs, labels)
        dialogs.subdir = "reviewer"
        reviewer(dialogs)
        code = 0
    except Exception:
        S.log(traceback.format_exc())
        S.grab(S.main_window(), "failure", "_log")
        code = 1
    S.finish(code)


main()
