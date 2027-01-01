"""Screenshots for the Inference Engine guide, from a real Slicer and a real server.

    GUIDE_SHOTS_OUT=<out> GUIDE_SHOTS_WORK=<server work folder> \\
    GUIDE_SHOTS_URL=https://localhost:8443 GUIDE_SHOTS_INPUT=heart.nii.gz \\
    xvfb-run -a -s "-screen 0 1600x1050x24" Slicer --no-splash \\
        --additional-module-paths slicer/InferenceEngine \\
        --python-script tools/docs/shots_inference.py

Against ``tools/docs/guide_server.py`` (with ``--model-cache``: "Demo model (one scan
only)" of ``tools/docs/guide_model.py``, 0.1.0 deprecated and 0.2.0) behind
``tools/docs/tls_proxy.py``. ``annotator2`` (not in inference-users) shows the no-access
message; ``annotator1`` logs in, lists the models, shows the older one, runs the
module's real **Set up** (on Slicer 5.8.1: its own Python 3.12, CPU PyTorch and nnU-Net,
downloaded now), then runs the demo model on the public ImageCAS 0011 scan cropped to
the heart (the scan it was trained on), and the result is loaded and framed on itself.
Saved under ``<out>/inference-engine``. Set ``GUIDE_SHOTS_SKIP_SETUP=1`` to stop before
Set up.
"""

import os
import sys
import time
import traceback

import qt

import slicer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shotlib as S  # noqa: E402

SUB = "inference-engine"
INPUT = os.environ.get("GUIDE_SHOTS_INPUT", "")


def widget():
    slicer.util.selectModule("InferenceEngine")
    S.pump(0.5)
    return slicer.modules.inferenceengine.widgetRepresentation().self()


def panel(w):
    return w.parent


def login(w, user, shot=None):
    if w.accountRow.isVisible():
        w.onLogout()
        S.pump(1.0)
    w.onChangeServer()
    w.serverEdit.setText(S.URL)
    w._setServerShown(False)
    w.userEdit.setText(user)
    w.passwordEdit.setText(S.passwords()[user])
    if shot:
        S.grab(panel(w), shot, SUB, S.rect_of([w.loginForm], panel(w), 8))
    w.onLogin()
    S.wait_for(lambda: w.accountRow.isVisible() or w.noAccessLabel.isVisible(), 60, "login")
    S.pump(2.0)


def visible_notice(exclude):
    for top in qt.QApplication.topLevelWidgets():
        if top.isVisible() and isinstance(top, qt.QMessageBox) and top not in exclude:
            return top
    return None


def main():
    S.setup_window(width=1700, height=1050, panel=560)
    dialogs = S.Dialogs(SUB)
    code = 0
    try:
        volume = slicer.util.loadVolume(INPUT)
        volume.SetName("ImageCAS-0011")
        slicer.app.layoutManager().setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
        w = widget()
        w.updateBanner.setVisible(False)
        S.grab(panel(w), "01-logged-out", SUB, S.rect_of([w.loginForm], panel(w), 8))

        login(w, "annotator2")
        S.grab(panel(w), "02-no-access", SUB,
               S.rect_of([w.accountRow, w.noAccessLabel], panel(w), 8))
        login(w, "annotator1", shot="03-login")
        S.wait_for(lambda: w.modelTable.rowCount > 0, 60, "the model list")
        w.showOlderCheck.setChecked(False)
        S.pump(1.0)
        w.modelTable.selectRow(0)
        S.pump(2.0)
        S.grab(panel(w), "04-models", SUB,
               S.rect_of([w.accountRow, w.modelSection], panel(w), 8))
        w.showOlderCheck.setChecked(True)
        S.pump(1.5)
        S.grab(panel(w), "05-older-models", SUB, S.rect_of([w.modelSection], panel(w), 8))
        w.showOlderCheck.setChecked(False)
        S.pump(1.0)
        for r in range(w.modelTable.rowCount):
            if w.modelTable.item(r, 1) and w.modelTable.item(r, 1).text() == "0.2.0":
                w.modelTable.selectRow(r)
        w.volumeSelector.setCurrentNode(volume)
        S.wait_for(lambda: w.setupButton.isVisible() or w.runButton.isVisible(), 120,
                   "device detection")
        S.pump(3.0)
        S.log("device:", w.deviceNote.text, "| setup:", w.setupButton.text)
        S.grab(panel(w), "06-before-setup", SUB,
               S.rect_of([w.modelSection, w.setupButton, w.runButton, w.runStatus],
                         panel(w), 8))

        if os.environ.get("GUIDE_SHOTS_SKIP_SETUP"):
            raise SystemExit(0)
        if w.setupButton.isVisible():
            dialogs.expect("07-setup-confirm", "OK")
            w.onSetup()
            S.pump(2.0)
            shots = [(25, "08-setup-running"), (120, "08b-setup-running")]
            start = time.time()
            while w.setupButton.isVisible() or w.cancelButton.isVisible():
                elapsed = time.time() - start
                if shots and elapsed > shots[0][0]:
                    S.grab(panel(w), shots.pop(0)[1], SUB,
                           S.rect_of([w.setupButton, w.setupStepsLabel, w.cancelButton,
                                      w.runStatus], panel(w), 8))
                if elapsed > 2400:
                    S.log("Set up did not finish in 40 min")
                    break
                if "Setup failed" in w.runStatus.text or "Setup failed" in w.setupNote.text:
                    S.log("Set up failed:", w.runStatus.text or w.setupNote.text)
                    raise RuntimeError("Set up failed")
                S.pump(1.0)
            S.pump(2.0)
            S.log("setup note:", w.setupNote.text, "| status:", w.runStatus.text)
            notice = visible_notice([])
            if notice is not None:
                S.grab(notice, "09-setup-done-notice", SUB)
            S.grab(panel(w), "10-setup-done", SUB,
                   S.rect_of([w.deviceNote, w.runButton, w.setupStepsLabel, w.setupNote,
                              w.runStatus], panel(w), 8))
            if notice is not None:
                notice.close()
        # The run.
        S.wait_for(lambda: w.runButton.isVisible() and w.runButton.enabled, 120, "Run")
        start = time.time()
        w.onRun()
        took = None
        shot_at = [8, 40]
        while True:
            S.pump(1.0)
            elapsed = time.time() - start
            if shot_at and elapsed > shot_at[0]:
                S.grab(panel(w), f"11-running-{shot_at.pop(0)}s", SUB,
                       S.rect_of([w.runButton, w.progressBar, w.cancelButton, w.runStatus],
                                 panel(w), 8))
            if not w.cancelButton.isVisible() and elapsed > 5:
                took = elapsed
                break
            if elapsed > 1800:
                break
        S.log("run took", took, "s; status:", w.runStatus.text)
        S.pump(2.0)
        segs = slicer.util.getNodesByClass("vtkMRMLSegmentationNode")
        S.log("segmentations:", [n.GetName() for n in segs])
        if segs:
            seg = segs[-1]
            seg.CreateClosedSurfaceRepresentation()
            labelmap = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLLabelMapVolumeNode")
            slicer.modules.segmentations.logic().ExportVisibleSegmentsToLabelmapNode(
                seg, labelmap, volume)
            points = S.mask_points_ras(labelmap)
            slicer.mrmlScene.RemoveNode(labelmap)
            S.log("result voxels:", len(points))
            if len(points):
                S.frame_on(points, fov=120.0, distance=300.0)
            S.pump(1.5)
        S.grab(S.main_window(), "12-result", SUB)
        S.grab(panel(w), "13-after-run", SUB,
               S.rect_of([w.runButton, w.runStatus, w.downloadedBox], panel(w), 8))
        w.downloadedBox.collapsed = False
        S.pump(1.0)
        S.grab(w.downloadedBox, "14-downloaded-models", SUB)
        w.onToggleDetails()
        S.pump(0.5)
        S.grab(panel(w), "15-details", SUB,
               S.rect_of([w.runStatus, w.logView], panel(w), 8))
        w.onToggleDetails()

        module = sys.modules[type(w).__module__]
        real = module.updater.canInstall
        module.updater.canInstall = lambda _path: (True, "")
        try:
            w._showUpdate({"tag_name": "inference-v0.6.0", "name": "",
                           "html_url": "https://github.com/christianGRogers/Asclepius/releases"})
        finally:
            module.updater.canInstall = real
        S.pump(0.3)
        S.grab(w.updateBanner, "16-update-banner", SUB)
        w.updateBanner.setVisible(False)
    except SystemExit:
        pass
    except Exception:
        S.log(traceback.format_exc())
        S.grab(S.main_window(), "failure-inference", "_log")
        code = 1
    S.finish(code)


main()
