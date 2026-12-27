"""The Inference Engine module (#446) inside a real 3D Slicer, with no server.

    xvfb-run -a Slicer --no-splash --no-main-window \
        --python-script tests/slicer_selftest_inference.py

It starts the fake Girder + inference server and builds tiny fake model bundles
from ``tests/inference_fake.py`` (standard library only, in a thread inside
Slicer's own Python), then drives ``InferenceEngineLogic`` the way the panel
does:

* login gating: a member of ``inference-users`` gets in and sees the models; a
  non-member is refused with ``not_an_inference_user`` and sees no models;
* the model list: a deprecated model is hidden unless "Show older models";
* the cache: a download cut halfway resumes with a Range request; every file is
  checked by sha256; a tampered bundle, and one whose checkpoint pickle would run
  code, are refused and nothing of them is kept; a manifest with an unknown decoder
  or a newer ``min_module_version`` is refused;
* every run starts from a fresh check: ``startRun`` refuses a model ``verifyModel``
  has not just checked, and (installed module) the panel's Run refuses a cached
  model with one changed checkpoint byte without starting the worker, then runs
  once the byte is back;
* the device choice: macOS is CPU only, a missing GPU or too little VRAM falls
  back to the CPU with a note, and detection on this machine never raises;
* a run on a tiny volume with the stub runner (``INFERENCE_ENGINE_STUB_RUNNER=1``):
  ``predict_worker.py --stub`` in a real subprocess, polled to completion;
* the result loaded as a segmentation with the manifest's labels and colours,
  on the input's geometry; and no request sent the image anywhere;
* (installed module) Set up through the panel with a stubbed install (D75, #485): its
  named steps while it runs, then "Setup finished in N min. You can run models now."
  in the panel, the same in a popup that does not block Slicer, and a failure that
  names its step.

With ``INFERENCE_SELFTEST_INSTALLED=<folder>`` it tests the module Slicer loaded
from that installed folder (the release zip unzipped and added under Additional
module paths) instead of the checkout.

The report goes to ``$INFERENCE_SELFTEST_OUT`` (default
``./selftest-inference.txt``); its last line is ``RESULT PASS`` or
``RESULT FAIL``, and Slicer exits with status 0 or 1.
"""

import os
import sys
import tempfile
import time
import traceback

OUT = os.environ.get("INFERENCE_SELFTEST_OUT", os.path.abspath("selftest-inference.txt"))
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STUB_ENV = "INFERENCE_ENGINE_STUB_RUNNER"
SHAPE = (12, 16, 20)  # k, j, i
RUN_TIMEOUT = 180.0

log = []
checks = []


def say(*parts):
    log.append(" ".join(str(p) for p in parts))


def check(name, passed, detail=""):
    checks.append(bool(passed))
    say("PASS" if passed else "FAIL", name, detail)


def _importModule():
    """The module under test and its library, from the install or the checkout."""
    installed = os.environ.get("INFERENCE_SELFTEST_INSTALLED")
    if not installed:
        sys.path.insert(0, os.path.join(REPO, "slicer", "InferenceEngine"))
    import InferenceEngine as module

    if installed:
        where = os.path.dirname(os.path.abspath(module.__file__))
        check("testing the installed module", os.path.normcase(where)
              == os.path.normcase(os.path.abspath(installed)), where)
    # The fake server only: appended, so nothing in tests/ shadows the module.
    tests = os.path.join(REPO, "tests")
    if tests not in sys.path:
        sys.path.append(tests)
    return module


def _makeLogic(module, cacheRoot):
    """``InferenceEngineLogic`` with its model cache under ``cacheRoot``."""
    from InferenceEngineLib import modelcache

    try:
        logic = module.InferenceEngineLogic(cacheRoot=cacheRoot)
    except TypeError:
        logic = module.InferenceEngineLogic()
    cache = getattr(logic, "cache", None)
    if cache is None or os.path.abspath(getattr(cache, "root", "")) != os.path.abspath(cacheRoot):
        logic.cache = modelcache.ModelCache(cacheRoot)
    return logic


def _key(entry):
    if isinstance(entry, dict):
        return "{}@{}".format(entry.get("name"), entry.get("version"))
    return entry.key


def _connectRefused(logic, server, login, password):
    """``(refused, detail)``: refused means the logic said "no access", not some other error."""
    from InferenceEngineLib.client import InferenceError

    try:
        result = logic.connect(server, login, password)
    except InferenceError as exc:
        return bool(exc.noAccess), "{} ({})".format(exc, exc.code)
    # A logic that reports instead of raising: a falsy result, or one saying no access.
    noAccess = (result is False or getattr(result, "noAccess", False)
                or getattr(logic, "noAccess", False)
                or (isinstance(result, dict) and result.get("noAccess")))
    return bool(noAccess), repr(result)


def _models(logic, showOlder):
    from InferenceEngineLib.client import InferenceError

    try:
        return [_key(e) for e in (logic.refreshModels(showOlder) or [])]
    except InferenceError as exc:
        return "refused: {} ({})".format(exc, exc.code)


def run_gating_and_list(module, fake, tmp):
    import InferenceEngineLib.manifest as manifestLib

    server = fake.FakeInferenceServer().start()
    try:
        # Padded past the client's 1 MB read size with incompressible bytes, so a
        # download cut halfway leaves a partial file to resume from.
        current = server.addModel(fake.buildModelBundle(
            os.path.join(tmp, "b1"), name="tinymodel", version="1.1.0",
            releasedAt="2026-12-20T00:00:00Z", checkpointPadding=3 * 1024 * 1024))
        server.addModel(fake.buildModelBundle(
            os.path.join(tmp, "b0"), name="tinymodel", version="1.0.0", status="deprecated",
            releasedAt="2026-11-01T00:00:00Z"))

        # Non-member: refused at login, sees no models.
        outsider = _makeLogic(module, os.path.join(tmp, "cache-bob"))
        refused, detail = _connectRefused(outsider, server.url, "bob", "bob-pw")
        check("a non-member of inference-users is refused with no-access", refused, detail)
        shown = _models(outsider, True)
        check("  and sees no models", not isinstance(shown, list) or shown == [], shown)
        text = getattr(module, "NO_ACCESS_TEXT", "") or open(module.__file__,
                                                             encoding="utf-8").read()
        check("  the panel says \"You don't have access to models\"",
              "have access to models" in text)

        # Member: gets in, sees the current model; the deprecated one only with Show older.
        logic = _makeLogic(module, os.path.join(tmp, "cache"))
        result = logic.connect(server.url, "alice", "alice-pw")
        check("a member of inference-users logs in", result is not False
              and not getattr(result, "noAccess", False), repr(result))
        shown = _models(logic, False)
        check("the list shows the current model", shown == [current.manifest["name"] + "@1.1.0"],
              shown)
        older = _models(logic, True)
        check("  and the deprecated one only with Show older models",
              older == ["tinymodel@1.1.0", "tinymodel@1.0.0"], older)

        # The cache: a cut download resumes; every file is checked by sha256.
        entries = [e if not isinstance(e, dict) else manifestLib.parseListEntry(e)
                   for e in logic.refreshModels(False)]
        entry = entries[0]
        server.cutNextDownloadAfter(max(1, current.size // 2))
        try:
            logic.ensureModel(entry)
            interrupted = False
        except Exception as exc:
            interrupted = True
            say("  (interrupted as intended: {})".format(exc))
        cached = logic.ensureModel(entry)
        downloads = server.downloads
        check("a cut download resumes where it stopped", interrupted and len(downloads) >= 2
              and downloads[-1]["start"] > 0 and downloads[-1]["status"] == 206, downloads)
        check("  the model is in the cache, checked", logic.cache.isReady("tinymodel", "1.1.0")
              and os.path.isdir(cached.modelFolder), cached)
        check("  and its files verify by sha256", _verifies(logic, "tinymodel", "1.1.0"))
        again = logic.ensureModel(entry)
        check("  a second ensure uses the copy on disk", len(server.downloads) == len(downloads)
              and again.path == cached.path)

        # A tampered bundle (one file's bytes no longer match the manifest) is refused.
        bad = server.addModel(fake.buildModelBundle(
            os.path.join(tmp, "bad"), name="tampered", version="1.0.0",
            corruptFile="MODEL_CARD.md", releasedAt="2026-12-21T00:00:00Z"))
        badEntry = manifestLib.parseListEntry(bad.listEntry())
        try:
            logic.ensureModel(badEntry)
            refusedBad, why = False, "accepted"
        except Exception as exc:
            refusedBad, why = True, str(exc)
        check("a tampered bundle is refused", refusedBad, why)
        check("  and nothing of it is kept", not logic.cache.isReady("tampered", "1.0.0")
              and not os.path.isdir(logic.cache.pathFor("tampered", "1.0.0")))

        # Intact, correctly hashed, but its checkpoint pickle would call os.system.
        unsafe = server.addModel(fake.buildModelBundle(
            os.path.join(tmp, "unsafe"), name="unsafe", version="1.0.0",
            unsafeCheckpoint=True, releasedAt="2026-12-19T00:00:00Z"))
        try:
            logic.ensureModel(manifestLib.parseListEntry(unsafe.listEntry()))
            refusedUnsafe, why = False, "accepted"
        except Exception as exc:
            refusedUnsafe, why = "could run code" in str(exc), str(exc)
        check("a checkpoint whose pickle would run code is refused (pickle scan)",
              refusedUnsafe, why)
        check("  and nothing of it is kept", not logic.cache.isReady("unsafe", "1.0.0"))

        # Manifests this module cannot honour are refused before anything runs.
        from InferenceEngineLib import decoders

        version = getattr(module, "__version__", "0.1.0")
        for label, overrides in (("an unknown decoder", {"decode": "janus1f_hierarchical"}),
                                 ("a newer min_module_version", {"min_module_version": "99.0.0"})):
            m = manifestLib.parseManifest(dict(current.manifest, **overrides))
            try:
                manifestLib.checkUsable(m, version, decoders.names())
                ok = False
            except manifestLib.ManifestError:
                ok = True
            check("a manifest with {} is refused".format(label), ok)

        # Janus 1-L's decoder (D69) compares in float32 under Slicer's numpy, as the export did.
        import numpy as np

        prob = np.zeros((5, 1, 1, 2), dtype=np.float32)
        prob[0] = 1 - np.float32(0.35)
        prob[2, ..., 0] = np.float32(0.35)
        prob[3, ..., 1] = np.nextafter(np.float32(0.35), np.float32(0))
        got = decoders.get("fg_threshold").decode(None, prob, {"decode_params": {"t": 0.35}})
        check("fg_threshold decodes as Janus 1-L's export (float32 compare at t = 0.35)",
              got.ravel().tolist() == [2, 0], str(got.ravel().tolist()))

        # Nothing but small GETs and the API-key routes: no image left the computer.
        sent = [(r["method"], r["path"]) for r in server.requests
                if r["method"] not in ("GET", "HEAD") and not r["path"].startswith("api_key")]
        check("no request sent data to the server", sent == [], sent)
        return logic, cached, server
    except Exception:
        server.stop()
        raise


def _verifies(logic, name, version):
    try:
        return bool(logic.verifyModel(name, version).verified)
    except Exception as exc:
        say("  verify failed:", exc)
        return False


def _checkpointPath(cached):
    rel = cached.manifest.checkpointRelPaths[0]
    return os.path.join(cached.path, *rel.split("/"))


def _flipByte(path):
    with open(path, "r+b") as handle:
        handle.seek(os.path.getsize(path) // 2)
        byte = handle.read(1)
        handle.seek(-1, os.SEEK_CUR)
        handle.write(bytes([byte[0] ^ 0x01]))


def run_device():
    from InferenceEngineLib import device

    mac = device.DeviceInfo(platform="macos")
    choice, note = device.chooseDevice("cuda", mac, 1.0)
    check("macOS runs on the CPU, said plainly", choice == "cpu" and "macOS" in note, note)
    none = device.DeviceInfo(platform="linux", torchInstalled=True, torchVersion="2.5.1")
    choice, note = device.chooseDevice("cuda", none, 1.0)
    check("NVIDIA GPU asked for but absent falls back to the CPU with a note",
          choice == "cpu" and "CPU" in note, note)
    small = device.DeviceInfo(platform="windows", torchInstalled=True, cudaAvailable=True,
                              gpuName="Tiny GPU", vramGb=2.0, nvidiaGpu=True)
    choice, note = device.chooseDevice("auto", small, 8.0)
    check("too little VRAM falls back to the CPU and says why",
          choice == "cpu" and "8.0" in note and "2.0" in note, note)
    big = device.DeviceInfo(platform="linux", torchInstalled=True, cudaAvailable=True,
                            gpuName="Big GPU", vramGb=24.0, nvidiaGpu=True)
    check("enough VRAM runs on the GPU", device.chooseDevice("auto", big, 8.0)[0] == "cuda")
    check("CPU chosen is CPU", device.chooseDevice("cpu", big, 8.0)[0] == "cpu")
    started = time.time()
    try:
        info = device.detect()
        detail = info.summary()
        ok = info.platform in ("linux", "windows", "macos")
    except Exception:
        ok, detail = False, traceback.format_exc()
    check("detecting this machine's device does not raise", ok,
          "{} ({:.1f} s)".format(detail, time.time() - started))
    return "cpu"


def run_inference(module, logic, cached, deviceName):
    import numpy as np
    from InferenceEngineLib import runner as runnerLib

    import slicer

    os.environ[STUB_ENV] = "1"
    k, j, i = np.meshgrid(np.arange(SHAPE[0]), np.arange(SHAPE[1]), np.arange(SHAPE[2]),
                          indexing="ij")
    ct = (k * 37 + j * 11 + i * 5 - 300).astype(np.int16)
    volume = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLScalarVolumeNode", "tiny ct")
    slicer.util.updateVolumeFromArray(volume, ct)
    volume.SetSpacing(0.8, 0.8, 1.5)
    volume.SetOrigin(-10.0, 5.0, 20.0)

    # Only a model checked just before the run may start (#451 blocker 1).
    unchecked = logic.cache.load(cached.name, cached.version)
    try:
        logic.startRun(volume, unchecked, deviceName)
        refused, why = False, "started"
    except RuntimeError as exc:
        refused, why = True, str(exc)
    check("startRun refuses a model that was not checked just before", refused
          and logic.runner is None, why)
    cached = logic.verifyModel(cached.name, cached.version)
    started = logic.startRun(volume, cached, deviceName)
    check("  a checked model starts, and its check is used up", not cached.verified)
    run = started if hasattr(started, "poll") else getattr(logic, "runner", None)
    check("the run starts with the stub runner (a real subprocess)",
          isinstance(run, runnerLib.StubRunner), repr(run))
    if run is None:
        return
    deadline = time.time() + RUN_TIMEOUT
    status = run.poll()
    progressSeen = []
    while status.state in ("idle", "running") and time.time() < deadline:
        slicer.app.processEvents()
        time.sleep(0.05)
        status = run.poll()
        if status.progress is not None:
            progressSeen.append(status.progress)
    check("the run finishes", status.state == "done",
          "{}: {}\n{}".format(status.state, status.message, status.log))
    if status.state != "done":
        return
    check("  progress was reported", bool(progressSeen), progressSeen[-3:])
    outputs = run.result()
    check("  and wrote a label map", bool(outputs.get("labels"))
          and os.path.isfile(outputs["labels"]), outputs)

    # finishRun: decode with the manifest's decoder, then loadResult on the input's grid.
    workDir = (getattr(logic, "run", None) or {}).get("workDir")
    if hasattr(logic, "finishRun"):
        segmentation = logic.finishRun()
    else:
        labelPath = runnerLib.decodeOutputs(outputs, cached.manifest)
        segmentation = logic.loadResult(labelPath, cached.manifest)
    check("the result loads as a segmentation", segmentation is not None
          and segmentation.IsA("vtkMRMLSegmentationNode"), repr(segmentation))
    if segmentation is None:
        return
    if workDir:
        check("  and the temporary input file is gone", not os.path.exists(workDir), workDir)
    seg = segmentation.GetSegmentation()
    found = {}
    for index in range(seg.GetNumberOfSegments()):
        segment = seg.GetNthSegment(index)
        found[segment.GetName()] = tuple(segment.GetColor())
    labels = cached.manifest.labels
    colors = cached.manifest.colors
    check("  with the manifest's labels", sorted(found) == sorted(labels.values()),
          (found, labels))
    colourOk = all(name in found and all(abs(a - b) < 0.01 for a, b in
                                         zip(found[name], colors[value]))
                   for value, name in labels.items() if value in colors)
    check("  and colours", colourOk, (found, colors))
    voxels = {}
    for name in labels.values():
        segmentId = seg.GetSegmentIdBySegmentName(name)
        array = slicer.util.arrayFromSegmentBinaryLabelmap(segmentation, segmentId, volume)
        voxels[name] = int((array > 0).sum()) if array is not None else 0
    check("  every label has voxels on the input's grid", all(v > 0 for v in voxels.values())
          and sum(voxels.values()) <= ct.size, voxels)
    return volume


def _waitForPanel(widget, logic, timeout):
    """Let the panel's timer run until its check and its run are both over."""
    import slicer

    deadline = time.time() + timeout
    def busy():
        return widget._job is not None or logic.runner is not None or bool(widget._bgJobs)

    while time.time() < deadline and busy():
        slicer.app.processEvents()
        time.sleep(0.02)
    return not busy()


def run_panel(module, logic, cached, volume, server):
    """The panel itself (installed module only): Input, then Run on a cached model
    with one changed checkpoint byte, which must be refused before any worker starts."""
    import slicer

    widget = slicer.util.getModuleWidget("InferenceEngine")
    selector = widget.volumeSelector
    names = [selector.nodeFromIndex(i).GetName() for i in range(selector.nodeCount())]
    check("the panel's Input lists the scalar volume", volume.GetName() in names, names)

    check("logged out, the panel shows only Account", widget.workArea.isHidden()
          and not widget.loginForm.isHidden())
    # Log in through the panel: the HTTP calls run on a worker thread (#451 UX
    # review), so onLogin returns before the server has answered.
    widget.logic = logic
    logic.disconnect()
    widget.serverEdit.setText(server.url)
    widget.userEdit.setText("alice")
    widget.passwordEdit.setText("alice-pw")
    widget.stayLoggedInCheck.setChecked(False)
    # D76: the fake server is plain http, so the first login asks first.
    from InferenceEngineLib import httpconsent

    httpconsent.forget(widget._settings(), server.url)
    widget.onLogin()
    check("an http server shows the confirm before any request",
          not widget.httpConfirmBox.isHidden() and not widget._bgJobs
          and not logic.loggedIn and widget.passwordEdit.text == "alice-pw",
          widget.httpConfirmLabel.text)
    check("  saying the password and token go unencrypted",
          "unencrypted" in widget.httpConfirmLabel.text
          and "token" in widget.httpConfirmLabel.text, widget.httpConfirmLabel.text)
    widget.onConfirmHttp()
    check("  confirmed, it is remembered for this server",
          httpconsent.isConfirmed(widget._settings(), server.url)
          and widget.httpConfirmBox.isHidden())
    check("the panel's login runs off the UI thread", bool(widget._bgJobs)
          and not widget.loginButton.enabled, widget._bgJobs)
    _waitForPanel(widget, logic, 60)
    check("  and, logged in as a member, the panel shows the rest", logic.loggedIn
          and not widget.workArea.isHidden() and widget.loginForm.isHidden(),
          widget.loginStatus.text)
    check("logged in over http, the panel shows the standing warning",
          not widget.httpWarningLabel.isHidden()
          and httpconsent.WARNING_TEXT in widget.httpWarningLabel.text,
          widget.httpWarningLabel.text)
    _waitForPanel(widget, logic, 60)
    widget.onRefreshModels()
    check("Refresh runs off the UI thread too", bool(widget._bgJobs))
    _waitForPanel(widget, logic, 60)
    keys = [e.key for e in widget._shownEntries]
    check("the panel lists the models", cached.key in keys, keys)
    widget.modelTable.selectRow(keys.index(cached.key) if cached.key in keys else 0)
    selector.setCurrentNode(volume)
    # isHidden, not visible: with --no-main-window the panel itself is never shown.
    check("  and Run is enabled for a member with a volume", widget.runButton.enabled
          and not widget.runButton.isHidden() and widget.setupButton.isHidden())

    path = _checkpointPath(cached)
    _flipByte(path)
    widget.onRun()
    check("Run checks the cached model on the worker thread", widget._job is not None
          and logic.runner is None)
    _waitForPanel(widget, logic, 60)
    details = widget.logView.toPlainText()
    check("Run refuses a cached model with one changed checkpoint byte",
          logic.runner is None and logic.run is None
          and widget.runStatus.text == module.DAMAGED_CACHED_TEXT, widget.runStatus.text)
    check("  without starting the worker, the checksum detail in Details",
          "does not match its checksum" in details and logic.runner is None, details)

    _flipByte(path)
    before = len(slicer.util.getNodesByClass("vtkMRMLSegmentationNode"))
    widget.onRun()
    finished = _waitForPanel(widget, logic, RUN_TIMEOUT)
    after = len(slicer.util.getNodesByClass("vtkMRMLSegmentationNode"))
    check("with the byte back, the panel's Run checks, runs and adds the result",
          finished and after == before + 1 and widget.runStatus.text.startswith("Done in"),
          widget.runStatus.text)

    widget._logOut()
    check("logged out, the http warning is gone", widget.httpWarningLabel.isHidden())
    httpconsent.forget(widget._settings(), server.url)


_STUB_PIP = (
    "import sys, time\n"
    "print('Collecting fakepkg')\n"
    "print('Downloading fakepkg-1.0-py3-none-any.whl (2.0 MB)')\n"
    "for done in (0, 1000000, 2000000):\n"
    "    print('Progress %d of 2000000' % done); sys.stdout.flush(); time.sleep(0.3)\n"
    "print('Installing collected packages: fakepkg')\n"
    "time.sleep(0.3)\n"
    "print('Successfully installed fakepkg-1.0')\n"
    "sys.exit(int(sys.argv[1]))\n")


def run_setup_panel(module, logic):
    """D75 (#485): Set up through the panel, with a stubbed install (a Python that prints
    what pip prints, nothing installed): its steps show while it runs, and when it ends
    the panel keeps "Setup finished in N min. You can run models now.", the status bar
    and a popup that does not block Slicer say so; a failure names the step."""
    import slicer

    widget = slicer.util.getModuleWidget("InferenceEngine")
    python = module.runner.defaultPythonExe()

    class StubPlan(module.device.InstallPlan):
        def commandLines(self, pythonExe, rawProgress=False):
            return [[python, "-c", _STUB_PIP, self.args[0]]]

    def plan(code):
        return StubPlan("Install a stub package.", args=[str(code)], title="a stub package",
                        stepKey="stub", downloadMB=2, installSeconds=1)

    # Slicer's own Python and environment, also on Slicer 5.8 (no module Python here).
    logic.workerPython = lambda: python
    logic.workerEnv = lambda: None
    try:
        for code in (0, 3):
            widget._runInstall([plan(code)], "stub", confirm=False)
            check("Set up {}: the steps show while it runs".format(code),
                  widget._setup is not None and widget._setup.running
                  and not widget.setupStepsLabel.isHidden()
                  and not widget.cancelButton.isHidden(), widget.runStatus.text)
            deadline = time.time() + 60
            seen = set()
            while time.time() < deadline and widget._setup.running:
                slicer.app.processEvents()
                seen.add(widget.runStatus.text)
                time.sleep(0.02)
            check("  and it ends", not widget._setup.running, widget._setup.outcome)
            check("  naming the step while it runs",
                  any(t.startswith("Step 1 of 1: a stub package") for t in seen), seen)
            note = widget.setupNote.text
            title, text = widget._lastNotification or ("", "")
            box = widget._setupNotice
            if code == 0:
                check("  the panel keeps the finished message", not widget.setupNote.isHidden()
                      and note.startswith("Setup finished in")
                      and note.endswith("You can run models now."), note)
            else:
                check("  a failure names the step and the fix in the panel",
                      note.startswith("Setup failed at step 1 of 1 (a stub package)")
                      and "exit code 3" in note and "Details" in note, note)
            check("  and the notification says the same", text == note and title, title)
            check("  in a popup that does not block Slicer", box is not None
                  and not box.isModal() and box.isVisible(), box)
    finally:
        if widget._setupNotice is not None:
            widget._setupNotice.close()
        # The detection Set up starts at its end uses the stubbed Python: let it finish.
        deadline = time.time() + 60
        while time.time() < deadline and widget._deviceJob is not None:
            slicer.app.processEvents()
            time.sleep(0.02)
        del logic.workerPython
        del logic.workerEnv


def run():
    module = _importModule()
    import inference_fake as fake

    tmp = tempfile.mkdtemp(prefix="inference-selftest-")
    say("Inference Engine", getattr(module, "__version__", "?"), "from",
        os.path.dirname(os.path.abspath(module.__file__)))
    try:
        import slicer

        if os.environ.get("INFERENCE_SELFTEST_INSTALLED"):
            widget = slicer.util.getModuleWidget("InferenceEngine")
            check("Slicer loaded the module and its panel", widget is not None)
            title = slicer.util.getModule("InferenceEngine").title
            check("  titled Inference Engine", title == "Inference Engine", title)
    except Exception:
        check("Slicer loaded the module and its panel", False, traceback.format_exc())

    logic, cached, server = run_gating_and_list(module, fake, tmp)
    try:
        deviceName = run_device()
        volume = run_inference(module, logic, cached, deviceName)
        if os.environ.get("INFERENCE_SELFTEST_INSTALLED") and volume is not None:
            run_panel(module, logic, cached, volume, server)
            run_setup_panel(module, logic)
        logic.cache.delete(cached.name, cached.version)
        check("a downloaded model can be deleted",
              not logic.cache.isReady(cached.name, cached.version))
    finally:
        server.stop()


try:
    run()
except Exception:
    say("EXCEPTION", traceback.format_exc())
    checks.append(False)

passed = bool(checks) and all(checks)
say("RESULT", "PASS" if passed else "FAIL")
with open(OUT, "w") as handle:
    handle.write("\n".join(log) + "\n")

import slicer  # noqa: E402  (only importable inside Slicer)

slicer.app.exit(0 if passed else 1)
