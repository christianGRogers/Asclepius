"""Steps 3 and 6 of the Inference Engine end-to-end test (#448), inside a real 3D Slicer.

    INFERENCE_E2E_BUNDLE=<e2etoy-0.1.0.zip> xvfb-run -a Slicer --no-splash \
        --no-main-window --python-script tests/slicer_selftest_inference_e2e.py

``tests/test_inference_e2e.py`` proves the whole chain against a real Girder, with the
module's library in a plain Python. This proves the module's half of it in the Python
users actually have, Slicer's, with the same **real** model: the toy nnU-Net 2.8.1 bundle
that ``model-release package`` wrote (``tests/inference_e2e_model.py --package``), served
by the fake Girder + inference server of ``tests/inference_fake.py``. Through
``InferenceEngineLogic``, as the panel drives it:

* **Step 3:** an outsider is refused; a member of ``inference-users`` logs in, lists the
  model, downloads it through the module's client, and the cache checks the zip's sha256
  against the list, every file against the manifest and the real checkpoint's pickle
  (``inference_bundle``, vendored into the release zip) in Slicer's own Python. Then a
  run on a synthetic volume, loaded as a segmentation with the manifest's labels and
  colours on the input's grid.

  - With ``INFERENCE_E2E_REAL_RUN=1`` PyTorch (CPU) and the manifest's nnU-Net are
    installed with the module's own Set up plans (``logic.installPlans``), and nnU-Net
    really runs: the labels must match the synthetic truth (Dice). Where Slicer's Python
    is older than 3.10 (Slicer 5.8), or Slicer runs as Intel under Rosetta on an
    Apple-silicon Mac (PyTorch for Intel Macs stops at 2.2, and a safe load needs 2.4),
    Set up first installs the module's own Python 3.12
    (D74, ``standalone.py``: pinned download, sha256, venv), PyTorch and nnU-Net go into
    it, and the worker runs in it; a second Set up of it downloads nothing, and Remove
    deletes it at the end. Elsewhere they go into Slicer's Python, as before.
  - An Intel Mac cannot run models (PyTorch 2.2 is its last): the plain refusal is
    checked, with no Set up, and the run falls back to the stub runner.
  - Otherwise the stub runner (``INFERENCE_ENGINE_STUB_RUNNER=1``) runs in a real
    subprocess on the real cached model.
* **Step 6:** the release is deprecated on the server; the module's list hides it unless
  "Show older models".

The report goes to ``$INFERENCE_SELFTEST_OUT`` (default ``./selftest-inference-e2e.txt``);
its last line is ``RESULT PASS`` or ``RESULT FAIL``.
"""

import json
import os
import sys
import tempfile
import time
import traceback
import zipfile

OUT = os.environ.get("INFERENCE_SELFTEST_OUT", os.path.abspath("selftest-inference-e2e.txt"))
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STUB_ENV = "INFERENCE_ENGINE_STUB_RUNNER"
RUN_TIMEOUT = 900.0
INSTALL_TIMEOUT_NOTE = "Set up can take several minutes (PyTorch is large)."

log = []
checks = []


def say(*parts):
    log.append(" ".join(str(p) for p in parts))
    print(*parts, flush=True)


def check(name, passed, detail="", show=False):
    """One line; ``detail`` only on a failure (or with ``show``)."""
    checks.append(bool(passed))
    say("PASS" if passed else "FAIL", name, detail if (show or not passed) else "")


def _importModule():
    installed = os.environ.get("INFERENCE_SELFTEST_INSTALLED")
    if not installed:
        sys.path.insert(0, os.path.join(REPO, "slicer", "InferenceEngine"))
    import InferenceEngine as module

    if installed:
        where = os.path.dirname(os.path.abspath(module.__file__))
        check("testing the installed module", os.path.normcase(where)
              == os.path.normcase(os.path.abspath(installed)), where)
    tests = os.path.join(REPO, "tests")
    if tests not in sys.path:
        sys.path.append(tests)       # the fake server and the toy model's helpers only
    return module


def _standalone():
    from InferenceEngineLib import standalone

    return standalone


def _dice(a, b):
    a, b = a.astype(bool), b.astype(bool)
    return 2.0 * float((a & b).sum()) / max(1, int(a.sum() + b.sum()))


def _setUp(logic, manifest):
    """Install PyTorch (CPU) and the manifest's nnU-Net with the module's own plans, after
    the module's own Python where Slicer's is too old (D74). Returns ``(ok, detail)``."""
    from InferenceEngineLib import device, standalone

    info = logic.detectDevice(refresh=True)
    say("  device before Set up:", info.summary() if info else None)
    lines = []
    plans = [plan for plan in logic.installPlans(info, manifest, backend="cpu")
             if plan.needed]
    started = time.time()
    try:
        for plan in plans:
            say("  Set up:", plan.description)
            if plan.kind == "standalone":
                # As the panel does it: logic.installStandalone, then pip with its Python.
                python = logic.installStandalone(lines.append)
                say("  module's own Python:", python, "({:.0f} s)".format(
                    time.time() - started))
                continue
            if plan.kind == "pytorchutils":
                plan.kind = "pip"   # CI has no SlicerPyTorch; the pip route is the test
            plan.run(logic.workerPython(), lines.append, env=logic.workerEnv())
    except standalone.StandaloneError:
        return False, "{} | {}".format(logic.standaloneFailure(), " | ".join(lines[-3:]))
    except device.InstallError as exc:
        why = [line for line in lines if "No matching distribution" in line
               or "Requires-Python" in line]
        return False, "{} {}".format(exc, " | ".join((why or lines)[-2:]))
    say("  Set up took {:.0f} s".format(time.time() - started))
    info = logic.detectDevice(refresh=True)
    say("  device after Set up:", info.summary() if info else None)
    missing = logic.missingForRun(manifest)
    return not missing, missing or "PyTorch {} and nnU-Net {} in Slicer".format(
        info.torchVersion, info.nnunetVersion)


def run():
    import slicer

    module = _importModule()
    import inference_e2e_model as toy
    import inference_fake as fake
    from InferenceEngineLib.client import InferenceError

    say("Inference Engine", getattr(module, "__version__", "?"), "in Slicer",
        slicer.app.applicationVersion, "Python", sys.version.split()[0])
    bundlePath = os.environ.get("INFERENCE_E2E_BUNDLE", "")
    check("the real toy bundle is here", os.path.isfile(bundlePath), bundlePath)
    with zipfile.ZipFile(bundlePath) as zf:
        manifestDict = json.loads(zf.read("model.json"))
    tmp = tempfile.mkdtemp(prefix="inference-e2e-")

    server = fake.FakeInferenceServer({"mona": ("mona-pw", True),
                                       "otto": ("otto-pw", False)}).start()
    try:
        bundle = server.addModel(fake.FakeBundle(bundlePath, manifestDict,
                                                 releasedAt=manifestDict["released_at"]))
        key = "{}@{}".format(bundle.name, bundle.version)

        # ---- Step 3: an outsider is refused, a member gets the model and runs it.
        outsider = module.InferenceEngineLogic(cacheRoot=os.path.join(tmp, "cache-otto"))
        try:
            outsider.connect(server.url, "otto", "otto-pw")
            refused = "let in"
        except InferenceError as exc:
            refused = exc.code
        check("an outsider is refused (not_an_inference_user)",
              refused == "not_an_inference_user" and not outsider.hasAccess, refused)

        logic = module.InferenceEngineLogic(cacheRoot=os.path.join(tmp, "cache"),
                                            pythonRoot=os.path.join(tmp, "python"))
        logic.connect(server.url, "mona", "mona-pw")
        check("a member of inference-users logs in", logic.hasAccess)
        shown = logic.refreshModels(False)
        check("the list shows the released model", [e.key for e in shown] == [key],
              [e.key for e in shown])
        entry = shown[0]
        check("  and the module can run it", logic.usableReason(entry) == "",
              logic.usableReason(entry))

        cached = logic.prepareModel(entry)
        check("the module downloads it and checks the zip's sha256",
              cached.sha256 == bundle.sha256 and cached.verified, cached.sha256)
        check("  every file and the real nnU-Net checkpoint's pickle, in Slicer's Python",
              logic.verifyModel(bundle.name, bundle.version).verified)
        downloads = server.downloads
        check("  one download, by the member", [d["user"] for d in downloads] == ["mona"],
              downloads)

        realRun = os.environ.get("INFERENCE_E2E_REAL_RUN") == "1"
        real = False
        own = logic.usesStandalone()
        os.environ[STUB_ENV] = "0"
        intelMac = _standalone().intelMac()
        if realRun and intelMac:
            # PyTorch stopped at 2.2 for Intel Macs; loading a model safely needs 2.4. The
            # module says so before any Set up, and the run falls back to the stub runner.
            reason = logic.pythonBlockedReason()
            check("expected refusal: an Intel Mac is told plainly that models cannot run, "
                  "with no Set up; stub run instead",
                  reason == _standalone().INTEL_MAC_TEXT
                  and logic.missingForRun(cached.manifest) == reason, reason, show=True)
        elif realRun:
            say("Real run requested.", INSTALL_TIMEOUT_NOTE)
            if own:
                # D74: no "too old" refusal; Set up offers the module's own Python first.
                missing = logic.missingForRun(cached.manifest)
                check("Slicer with Python {} (under Rosetta: {}) is not refused; Set up "
                      "installs Python {} for models first (D74)".format(
                          sys.version.split()[0], _standalone().runningUnderRosetta(),
                          _standalone().PYTHON_VERSION),
                      logic.usesStandalone() and logic.pythonBlockedReason() == ""
                      and logic.standaloneMissing() and "Python 3.12" in missing,
                      missing, show=True)
            ok, detail = _setUp(logic, cached.manifest)
            check("Set up installs PyTorch (CPU) and nnU-Net {} into {}".format(
                cached.manifest.nnunet_version,
                "the module's own Python" if own else "Slicer"), ok, detail, show=True)
            real = ok
            if ok and own:
                python = logic.workerPython() or ""
                check("  the worker's Python is the module's own, under its folder",
                      os.path.normcase(os.path.abspath(python)).startswith(
                          os.path.normcase(os.path.abspath(logic.pythonRoot))), python)
                info = logic.detectDevice(refresh=True)
                check("  and PyTorch and nnU-Net are found in it", info is not None
                      and info.torchInstalled and info.nnunetVersion
                      == cached.manifest.nnunet_version,
                      info.summary() if info else None, show=True)
                again = time.time()
                logic.installStandalone(lambda line: None)
                check("  a second Set up of it downloads nothing ({:.1f} s)".format(
                    time.time() - again), time.time() - again < 30)
        os.environ[STUB_ENV] = "0" if real else "1"
        say("Run:", "real nnU-Net on the CPU" if real else "stub runner (no nnU-Net)")

        img, truth = toy.synthetic_case(7)
        volume = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLScalarVolumeNode", "probe ct")
        slicer.util.updateVolumeFromArray(volume, img)
        volume.SetSpacing(1.0, 1.0, 1.0)
        volume.SetOrigin(-16.0, 4.0, 30.0)
        started = time.time()
        segmentation = logic.runToCompletion(volume, logic.verifyModel(bundle.name,
                                                                       bundle.version),
                                             "cpu", timeout=RUN_TIMEOUT)
        say("  the run took {:.0f} s".format(time.time() - started))
        check("the result loads as a segmentation", segmentation is not None
              and segmentation.IsA("vtkMRMLSegmentationNode"))
        seg = segmentation.GetSegmentation()
        found = {seg.GetNthSegment(i).GetName(): tuple(seg.GetNthSegment(i).GetColor())
                 for i in range(seg.GetNumberOfSegments())}
        labels, colors = cached.manifest.labels, cached.manifest.colors
        check("  with the manifest's labels", sorted(found) == sorted(labels.values()),
              (found, labels))
        check("  and colours", all(all(abs(a - b) < 0.01 for a, b in zip(found[n], colors[v]))
                                   for v, n in labels.items()), (found, colors))
        for value, name in sorted(labels.items()):
            mask = slicer.util.arrayFromSegmentBinaryLabelmap(
                segmentation, seg.GetSegmentIdBySegmentName(name), volume)
            check("  {} is on the input's grid".format(name), mask is not None
                  and mask.shape == img.shape, getattr(mask, "shape", None))
            if real and mask is not None:
                d = _dice(mask > 0, truth == int(value))
                check("  {} matches the synthetic truth (Dice {:.3f})".format(name, d), d > 0.8)
        check("the image went nowhere: every request was a GET",
              all(r.get("method") == "GET" for r in server.requests),
              [(r.get("method"), r.get("path")) for r in server.requests])

        if real and own:
            logic.removeStandalone()
            check("Remove deletes the module's own Python",
                  not os.path.exists(logic.pythonRoot) and logic.workerPython() is None
                  and logic.standaloneMissing(), logic.pythonRoot)

        # ---- Step 6: deprecation hides the model.
        bundle.status = "deprecated"
        check("once deprecated, the list hides it", logic.refreshModels(False) == [],
              [e.key for e in logic.refreshModels(False)])
        older = [e.key for e in logic.refreshModels(True)]
        check("  unless Show older models", older == [key], older)
        check("  and says so", all(e.deprecated for e in logic.entries))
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
