"""Inference Engine: run a released Bradensbay model on a CT, on this computer (#446).

Shown in Slicer as **Inference Engine**. The contract it follows is #444 (D66):

* **Log in** with a Girder username and password, on ``https://janus.bradensbay.com``
  by default. Only members of ``inference-users`` get past login; anyone else sees
  a plain "You don't have access to models". "Stay logged in on this computer"
  saves a revocable API key, never the password (D62, ``savedlogin.py``). A plain
  ``http://`` server is allowed for any host (D76, ``httpconsent.py``): before the
  first login to one, an inline confirm says the password and token go unencrypted;
  while logged in over http a standing warning says so.
* **Models** come from ``GET inference/models``. Deprecated releases are hidden
  unless "Show older models" is ticked. A model whose ``decode`` this module does
  not have, or whose ``min_module_version`` is above ``__version__``, is listed
  but refused (``manifest.checkUsable``).
* **Download** is resumable (``modelcache.py``). **Before every run**, on a worker
  thread, the model on disk is checked again: exactly its listed files, each one's
  sha256, and the shared pickle scan of each checkpoint; the run starts only from
  what that check returns (``prepareModel``, ``startRun``). "Downloaded models"
  lists and deletes local copies.
* **Device**: Auto, NVIDIA GPU or CPU (``device.py``). PyTorch and nnU-Net v2 are
  installed on request, pinned to the manifest's ``nnunet_version``. macOS runs on
  the CPU, and says so. On a Slicer whose Python is older than 3.10 (Slicer 5.8),
  Set up first installs the module's own Python 3.12 (``standalone.py``, D74), and
  PyTorch, nnU-Net and the run use that; "Remove the models' Python" deletes it.
* **Set up** (D75, #485) shows its named steps, which are done and which are left, the
  bytes and speed of each download and the time left (``setupsteps.py``); before it
  starts, the button says about how long it takes. When it ends, Slicer's status bar,
  a popup that does not block Slicer and a message in the panel say so, or say which
  step failed and what to do. Cancel stops it and says what is kept.
* **Run** writes the chosen volume to a temporary NIfTI file and runs nnU-Net in a
  separate process (``runner.py``), polled by a timer, so Slicer never freezes.
  Progress is shown inline, with Cancel. The result is decoded by the manifest's
  built-in decoder and loaded as a segmentation with the manifest's labels and
  colours. **The CT never leaves the computer**: no code path uploads it.
* **Updates**: the banner offers a newer ``inference-v`` release (``updater.py``).

Text rule (#446): no em dash anywhere in this module; ``tests/test_inference_module.py``
fails if one appears.
"""

import json
import os
import platform
import shutil
import socket
import sys
import tempfile
import threading
import time
import traceback

import ctk
import qt
import slicer
import vtk
from slicer.ScriptedLoadableModule import (
    ScriptedLoadableModule,
    ScriptedLoadableModuleLogic,
    ScriptedLoadableModuleWidget,
)

_MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
_RESOURCES = os.path.join(_MODULE_DIR, "Resources")
_LOGO_LABEL_NAME = "LogoLabel"
_PANEL_DOCK_NAME = "PanelDockWidget"

from InferenceEngineLib import manifest as mf  # noqa: E402
from InferenceEngineLib import httpconsent, modelcache, savedlogin  # noqa: E402
from InferenceEngineLib.client import (  # noqa: E402
    DEFAULT_SERVER_URL,
    InferenceClient,
    InferenceError,
)


def _optionalLib(name):
    """``InferenceEngineLib.<name>``, or ``(None, reason)`` if it cannot be imported.

    The decoder, device, runner and updater modules can each fail on a broken
    install; the panel then says what is missing instead of not loading at all."""
    import importlib

    try:
        return importlib.import_module("InferenceEngineLib." + name), ""
    except Exception as exc:  # pragma: no cover - surfaced in the UI
        return None, "{}: {}".format(name, exc)


decoders, _DECODERS_ERROR = _optionalLib("decoders")
device, _DEVICE_ERROR = _optionalLib("device")
runner, _RUNNER_ERROR = _optionalLib("runner")
updater, _UPDATER_ERROR = _optionalLib("updater")
standalone, _STANDALONE_ERROR = _optionalLib("standalone")
setupsteps, _SETUPSTEPS_ERROR = _optionalLib("setupsteps")

#: The module's release. The release tag is ``inference-v`` + this.
__version__ = "0.5.0"

HELP_URL = "https://github.com/christianGRogers/Asclepius/tree/main/slicer/InferenceEngine"

UPDATE_CHECK_HOURS = 6
UPDATE_CHECK_DELAY_MS = 1200
#: How often the panel looks at a download or a run in progress.
POLL_MS = 200

#: The device menu: label and ``device.chooseDevice`` choice.
DEVICE_CHOICES = (("Auto", "auto"), ("NVIDIA GPU", "cuda"), ("CPU", "cpu"))

#: Settings keys, all this module's own.
_SETTING_SERVER = "InferenceEngine/serverUrl"
_SETTING_CACHE = "InferenceEngine/cacheRoot"
_SETTING_DEVICE = "InferenceEngine/device"
_SETTING_SHOW_OLDER = "InferenceEngine/showOlderModels"
_SETTING_UPDATE = "InferenceEngine/updateCheck"

#: Shown to an account outside ``inference-users`` (#446).
NO_ACCESS_TEXT = "You don't have access to models."
NO_ACCESS_DETAIL = "Ask the project lead to add your account to the model users."
#: A model whose files failed a check (#451 UX review). The detail goes to Details.
DAMAGED_TEXT = ("This model's files are damaged or incomplete, so it was not used. "
                "Try again, or tell the project lead.")
DAMAGED_CACHED_TEXT = ("This model's files are damaged or incomplete, so it was not used. "
                       "Delete it under Downloaded models and run again, or tell the "
                       "project lead.")
#: Set up failed in pip (D75): what to do. The module's own Python says its own.
SETUP_PIP_FIX = ("Check the internet connection and press Set up again; the steps already "
                 "finished are kept")
#: How long the finish message stays in Slicer's status bar (ms).
SETUP_STATUS_MS = 30000
#: The table never grows past this; it shrinks to fit one or two models.
MODEL_TABLE_MAX_HEIGHT = 180


def settingIsOn(value):
    """A QSettings value as a bool: QSettings hands back "true"/"false" strings."""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def defaultCacheRoot():
    """The model cache: a saved folder, else Slicer's cache folder."""
    saved = ""
    try:
        saved = str(slicer.util.settingsValue(_SETTING_CACHE, "") or "")
    except Exception:
        pass
    if saved:
        return saved
    base = None
    try:
        base = str(slicer.app.cachePath) or None
    except Exception:
        base = None
    return modelcache.defaultRoot(base)


def defaultPythonRoot():
    """The module's own Python (D74): ``<Slicer cache>/InferenceEngine/python``."""
    base = None
    try:
        base = str(slicer.app.cachePath) or None
    except Exception:
        base = None
    return standalone.defaultRoot(base) if standalone is not None else ""


def stubRunnerOn():
    """``INFERENCE_ENGINE_STUB_RUNNER=1``: the self-test's runner, no torch needed."""
    return str(os.environ.get("INFERENCE_ENGINE_STUB_RUNNER", "")).strip().lower() in (
        "1", "true", "yes")


class InferenceEngine(ScriptedLoadableModule):
    def __init__(self, parent):
        ScriptedLoadableModule.__init__(self, parent)
        self.parent.title = "Inference Engine"
        self.parent.categories = ["Segmentation"]
        self.parent.dependencies = []
        self.parent.contributors = ["Christian Rogers (Bradensbay)"]
        self.parent.helpText = (
            "Run a released Bradensbay model on a CT, on this computer. The CT never "
            'leaves the computer. Documentation: <a href="{0}">{0}</a>'.format(HELP_URL))
        self.parent.acknowledgementText = ""
        icon = os.path.join(_RESOURCES, "Icons", "InferenceEngine.png")
        if os.path.isfile(icon):
            self.parent.icon = qt.QIcon(icon)


# =============================================================================
#  Logic
# =============================================================================


class InferenceEngineLogic(ScriptedLoadableModuleLogic):
    """Everything the module does, callable without the panel (the self-test does).

    Typical use::

        logic = InferenceEngineLogic(cacheRoot)
        logic.connect(server, user, password)       # InferenceError if refused
        entries = logic.refreshModels(showOlder=False)
        cached = logic.ensureModel(entries[0])      # download + sha256 checks
        dev, note = logic.chooseDevice("auto", cached.manifest)
        logic.startRun(volumeNode, cached, dev)     # separate process
        while not logic.pollRun().finished: ...     # from a QTimer
        segmentationNode = logic.finishRun()        # decode + loadResult
    """

    def __init__(self, cacheRoot=None, pythonRoot=None):
        ScriptedLoadableModuleLogic.__init__(self)
        self.client = None
        self.user = None
        self.project = None
        #: False after a login the server refused as ``not_an_inference_user``.
        self.hasAccess = False
        #: Every parsed model the server listed, and the rows it could not read.
        self.entries = []
        self.problems = []
        self.cache = modelcache.ModelCache(cacheRoot or defaultCacheRoot())
        #: The module's own Python 3.12 for Slicer 5.8 (D74), and why installing it
        #: last failed (a ``StandaloneError``), if it did.
        self.pythonRoot = pythonRoot or defaultPythonRoot()
        self.standaloneError = None
        self.deviceInfo = None
        self.runner = None
        #: The run in progress: ``{workDir, volumeNode, cached, device, startedAt}``.
        self.run = None

    # ------------------------------------------------------------------ login

    def makeClient(self, serverUrl):
        return InferenceClient(serverUrl, moduleVersion=__version__)

    def connect(self, server, user, pw):
        """Log in with a password, then ask the server whether this account may
        use models. Returns the Girder user. Raises ``InferenceError``; a
        non-member's has ``code == "not_an_inference_user"`` and leaves the
        account logged in (``loggedIn`` true, ``hasAccess`` false)."""
        client = self.makeClient(server)
        self.user = client.login(user, pw)
        self.client = client
        self._gate()
        return self.user

    def connectWithApiKey(self, server, key):
        """Log in with a saved login's API key (D62), then gate as ``connect``."""
        client = self.makeClient(server)
        self.user = client.loginWithApiKey(key)
        self.client = client
        self._gate()
        return self.user

    def _gate(self):
        self.hasAccess = False
        self.project = None
        self.entries, self.problems = [], []
        self.project = self.client.project()
        self.hasAccess = True

    def disconnect(self):
        if self.client is not None:
            self.client.logout()
        self.client = None
        self.user = None
        self.project = None
        self.hasAccess = False
        self.entries, self.problems = [], []

    @property
    def loggedIn(self):
        return self.client is not None and self.client.loggedIn

    @property
    def login(self):
        return str((self.user or {}).get("login") or "")

    def moduleBlockedReason(self):
        """Text when the server needs a newer module (``module.min_version``), else ""."""
        module = (self.project or {}).get("module") or {}
        needed = str(module.get("min_version") or "").strip()
        if not needed:
            return ""
        try:
            if mf.parseVersion(needed) > mf.parseVersion(__version__):
                return ("The server needs Inference Engine {} or newer; this is {}. "
                        "Update the module to run models.".format(needed, __version__))
        except mf.ManifestError:
            return ""
        return ""

    # ----------------------------------------------------------------- models

    def knownDecoders(self):
        return decoders.names() if decoders is not None else []

    def checkUsable(self, manifest):
        """``manifest.checkUsable`` with this module's version, decoders and their
        parameter checks. Raises ``ManifestError``."""
        mf.checkUsable(manifest, __version__, self.knownDecoders(),
                       decoders.paramProblems if decoders is not None else None)

    def refreshModels(self, showOlder=False):
        """Fetch the model list. Returns the entries to show (newest first)."""
        if not self.loggedIn:
            raise InferenceError("Log in first.")
        rows = self.client.models()
        self.entries, self.problems = mf.parseList(rows)
        return mf.visibleEntries(self.entries, showOlder)

    def usableReason(self, entry):
        """Why this module cannot run ``entry``'s model, or "" when it can."""
        manifest = getattr(entry, "manifest", entry)
        try:
            self.checkUsable(manifest)
        except mf.ManifestError as exc:
            return str(exc)
        return ""

    def ensureModel(self, entry, progress=None, cancelled=None, stage=None):
        """The model ready in the local cache: downloaded (resumably) and every
        file checked against its sha256, or the copy already here. Safe to call
        from a worker thread. Raises ``ManifestError`` for a model this module
        refuses, ``CacheError`` for a bad bundle, ``InferenceError`` for the
        network (``code == "cancelled"`` when cancelled)."""
        if isinstance(entry, dict):
            entry = mf.parseListEntry(entry)
        self.checkUsable(entry.manifest)
        client = self.client.detached() if self.loggedIn else None
        if client is None and not self.cache.isReady(entry.name, entry.version):
            raise InferenceError("Log in to download models.")
        return self.cache.ensure(client, entry, progress=progress,
                                 cancelled=cancelled or (lambda: False), stage=stage)

    def verifyModel(self, name, version, cancelled=None):
        """Check a downloaded model again as it is on disk now: exact file set, every
        sha256, the checkpoint pickle scan (``ModelCache.verify``). Safe to call from a
        worker thread. Returns the ``CachedModel`` that ``startRun`` accepts."""
        return self.cache.verify(name, version, cancelled)

    def prepareModel(self, entry, progress=None, cancelled=None, stage=None):
        """What a run starts from: ``ensureModel`` (downloading if needed), then
        ``verifyModel`` unless that download has just unpacked and checked it. Safe to
        call from a worker thread; the panel calls it before every run."""
        cached = self.ensureModel(entry, progress=progress, cancelled=cancelled, stage=stage)
        if not cached.verified:
            if stage is not None:
                stage("Checking")
            cached = self.verifyModel(cached.name, cached.version, cancelled)
        return cached

    def cachedModels(self):
        return self.cache.listCached()

    def deleteModel(self, name, version):
        self.cache.delete(name, version)

    # ----------------------------------------------------------------- device

    def usesStandalone(self):
        """Models run in the module's own Python 3.12: this Slicer's Python is too old for
        nnU-Net (D74), or Slicer runs as Intel on an Apple-silicon Mac, where PyTorch for
        its Python is too old to load models safely (``standalone.wanted``). False
        elsewhere: nothing changes there."""
        return standalone is not None and standalone.wanted()

    def workerPython(self):
        """The interpreter PyTorch, nnU-Net and the worker use: Slicer's on Python 3.10+,
        else the module's own once Set up has made it, else None."""
        if not self.usesStandalone():
            return runner.defaultPythonExe() if runner is not None else sys.executable
        return standalone.readyPython(self.pythonRoot)

    def workerEnv(self):
        """The environment for ``workerPython()``'s children: None (inherit) for Slicer's
        Python, ``standalone.workerEnv()`` for the module's own."""
        return standalone.workerEnv() if self.usesStandalone() else None

    def standaloneMissing(self):
        """Set up must install the module's own Python before anything else."""
        return self.usesStandalone() and self.workerPython() is None

    def hasStandalone(self):
        """Something of the module's own Python is on disk (Remove can delete it)."""
        if standalone is None or not self.pythonRoot:
            return False
        return os.path.isdir(self.pythonRoot) and bool(os.listdir(self.pythonRoot))

    def installStandalone(self, log=None, progress=None, cancelled=None, stage=None):
        """Install the module's own Python (``standalone.install``); blocking, so call it
        from a worker thread. Returns its interpreter; records a failure for the panel
        (not a cancel). ``progress(done, total)`` and ``stage(step)`` feed Set up's steps
        (D75)."""
        self.standaloneError = None
        try:
            return standalone.install(self.pythonRoot, log, progress=progress,
                                      cancelled=cancelled, stage=stage)
        except standalone.Cancelled:
            raise
        except standalone.StandaloneError as exc:
            self.standaloneError = exc
            raise
        finally:
            self.deviceInfo = None

    def removeStandalone(self):
        """Delete the module's own Python (D74 Remove)."""
        if standalone is not None and self.pythonRoot:
            standalone.remove(self.pythonRoot)
        self.standaloneError = None
        self.deviceInfo = None

    def standaloneFailure(self):
        """The panel's text for the last failed install of the module's Python, or ""."""
        if self.standaloneError is None or standalone is None:
            return ""
        return standalone.failureReason(self.standaloneError)

    def detectDevice(self, refresh=False):
        """This computer's PyTorch, CUDA and nnU-Net (``device.detect``), cached. On
        Slicer 5.8 torch is probed in the module's own Python, or not at all before Set
        up has installed it (D74)."""
        if device is None:
            return None
        if self.deviceInfo is None or refresh:
            if self.usesStandalone():
                python = self.workerPython()
                self.deviceInfo = device.detect(pythonExe=python, probeTorch=bool(python),
                                                env=self.workerEnv())
            else:
                self.deviceInfo = device.detect()
        return self.deviceInfo

    def installPlans(self, info, manifest, backend=None):
        """What Set up runs, in order, needed or not: the module's own Python (Slicer 5.8
        only, D74), PyTorch, nnU-Net."""
        plans = []
        own = self.usesStandalone()
        if own and self.standaloneMissing():
            plans.append(device.standaloneInstallPlan(self.pythonRoot))
        try:
            plans.append(device.torchInstallPlan(
                info, backend=backend,
                # SlicerPyTorch installs into Slicer's own Python only.
                usePyTorchUtils=False if own else None))
        except Exception:
            pass
        if manifest is not None and manifest.nnunet_version:
            try:
                plans.append(device.nnunetInstallPlan(manifest.nnunet_version, info))
            except Exception:
                pass
        return plans

    def chooseDevice(self, choice, manifest=None, detect=True):
        """``("cuda"|"cpu", note)`` for the menu's choice and the model's needs.
        With ``detect=False`` (the panel, on the UI thread) nothing is probed: before
        detection has finished it answers ``("cpu", "")``."""
        if device is None:
            return "cpu", "Device detection is unavailable ({}).".format(_DEVICE_ERROR)
        info = self.detectDevice() if detect else self.deviceInfo
        if info is None:
            return "cpu", ""
        minVram = getattr(manifest, "min_vram_gb", None) if manifest is not None else None
        return device.chooseDevice(choice or "auto", info, minVram)

    def pythonBlockedReason(self):
        """Text when this Slicer cannot run models at all, else "". The self-test's stub
        runner needs no nnU-Net, so it is never blocked.

        D74: on Python 3.9 models run in the module's own Python, so this is only the
        fallback: where this computer has no such Python (``standalone.platformKey()``
        None), what failed and the fix; where ``standalone.py`` did not load, D68's
        ``device.pythonTooOldReason()``. A failed download is not a block: Set up stays
        offered (it resumes), and ``standaloneFailure()`` says what failed. An Intel Mac
        cannot run models at all (``standalone.INTEL_MAC_TEXT``)."""
        if stubRunnerOn() or device is None:
            return ""
        if standalone is None:
            return device.pythonTooOldReason()
        if standalone.intelMac():
            return standalone.INTEL_MAC_TEXT
        if standalone.wanted() and standalone.platformKey() is None:
            return standalone.failureReason(standalone.StandaloneError(
                "this computer ({} {}) is not one it supports".format(
                    sys.platform, platform.machine()), "platform"))
        return ""

    def missingForRun(self, manifest):
        """What must be installed before a real run, as plain text, or "". Uses what
        detection found and never starts it (``detectDevice`` can take a minute)."""
        if stubRunnerOn():
            return ""
        if device is None:
            return "Device detection is unavailable."
        tooOld = self.pythonBlockedReason()
        if tooOld:
            return tooOld
        if self.standaloneMissing():
            return self.standaloneFailure() or (
                "Install Python {} for models, PyTorch and nnU-Net first (under Device): "
                "{}.".format(standalone.PYTHON_VERSION, standalone.whyText()))
        info = self.deviceInfo
        if info is None:
            return "Checking this computer first. Try again in a moment."
        missing = []
        if not info.torchInstalled:
            missing.append("PyTorch")
        if not info.nnunetVersion:
            missing.append("nnU-Net {}".format(manifest.nnunet_version).strip())
        if not missing:
            return ""
        return "Install {} first (under Device).".format(" and ".join(missing))

    # -------------------------------------------------------------------- run

    def startRun(self, volumeNode, cached, device="cpu"):
        """Write ``volumeNode`` to a temporary NIfTI and start nnU-Net on it in a
        separate process. Returns at once with the runner; poll with ``pollRun``.
        The file stays on this computer and is deleted with the run."""
        if runner is None:
            raise RuntimeError("The runner is unavailable ({}).".format(_RUNNER_ERROR))
        if self.runner is not None and not self.pollRun().finished:
            raise RuntimeError("A run is already in progress.")
        if volumeNode is None:
            raise ValueError("Pick an input volume.")
        if not getattr(cached, "verified", False):
            # Only what verifyModel (or a fresh download) has just checked may run:
            # the checkpoint is a pickle, and the folder can change after unpacking.
            raise RuntimeError("{} was not checked just before this run, so it was not "
                               "started.".format(getattr(cached, "key", "The model")))
        self.checkUsable(cached.manifest)
        self.cleanupRun()
        workDir = tempfile.mkdtemp(prefix="inference-engine-")
        try:
            inputDir = os.path.join(workDir, "input")
            os.makedirs(inputDir)
            inputPath = os.path.join(inputDir, "case_0000.nii.gz")
            writeVolume(volumeNode, inputPath)
            job = runner.runnerFromEnvironment()
            python, isolated = None, False
            if not job.stub and self.usesStandalone():
                # Slicer 5.8: nnU-Net runs in the module's own Python 3.12 (D74).
                python, isolated = self.workerPython(), True
                if python is None:
                    raise RuntimeError(self.missingForRun(cached.manifest))
            request = runner.requestFor(inputPath, os.path.join(workDir, "output"), cached,
                                        device, pythonExe=python, isolatedPython=isolated)
            job.start(request)
        except BaseException:
            shutil.rmtree(workDir, ignore_errors=True)
            raise
        cached.verified = False  # one check, one run
        self.runner = job
        self.run = {"workDir": workDir, "volumeNode": volumeNode, "cached": cached,
                    "device": device, "startedAt": time.time()}
        return job

    def pollRun(self):
        """The run's ``RunStatus`` (state, progress 0..1 or None, message, log)."""
        if self.runner is None:
            return runner.RunStatus(state="idle") if runner is not None else None
        return self.runner.poll()

    def cancelRun(self):
        if self.runner is not None:
            self.runner.cancel()

    def finishRun(self, name=None):
        """Decode a finished run and load it as a segmentation. Returns the node."""
        if self.runner is None or self.run is None:
            raise RuntimeError("No run to finish.")
        status = self.runner.poll()
        if status.state != "done":
            raise RuntimeError(status.message or "The run did not finish.")
        try:
            manifest = self.run["cached"].manifest
            labelPath = runner.decodeOutputs(self.runner.result(), manifest)
            return self.loadResult(labelPath, manifest, self.run["volumeNode"], name=name)
        finally:
            self.cleanupRun()

    def runToCompletion(self, volumeNode, cached, device="cpu", timeout=600.0):
        """``verifyModel``, ``startRun``, wait, ``finishRun``: for scripts and the
        self-test. Raises ``RuntimeError`` with the run's message if it does not finish."""
        cached = self.verifyModel(cached.name, cached.version)
        job = self.startRun(volumeNode, cached, device)
        status = job.wait(timeout)
        if status.state != "done":
            message = status.message or status.state
            self.cancelRun()
            self.cleanupRun()
            raise RuntimeError("The run {}: {}\n{}".format(status.state, message,
                                                          status.log or ""))
        return self.finishRun()

    def cleanupRun(self):
        """Forget the run and delete its temporary folder (the input NIfTI too)."""
        if self.run is not None:
            shutil.rmtree(self.run.get("workDir") or "", ignore_errors=True)
        self.run = None
        self.runner = None

    def resultName(self, volumeNode, manifest):
        base = volumeNode.GetName() if volumeNode is not None else "Volume"
        return "{} ({} {})".format(base, manifest.displayTitle, manifest.version)

    def loadResult(self, labelPath, manifest, volumeNode=None, name=None):
        """Load a label map as a segmentation with the manifest's labels and colours.

        One segment per manifest label, in label order, named and coloured from
        the manifest, each imported from its own 0/1 mask (the SegQueue14 way: no
        guessing how values map to segments). A label with no voxels is still
        added, empty, so the list always matches the model card. Values the
        manifest does not name are dropped. Returns the segmentation node."""
        import numpy as np

        labelNode = scratch = None
        try:
            if labelPath.lower().endswith(".npy"):
                if volumeNode is None:
                    raise ValueError("A .npy result needs the input volume for its geometry.")
                values = np.load(labelPath)
                labelNode = slicer.mrmlScene.AddNewNodeByClass(
                    "vtkMRMLLabelMapVolumeNode", "InferenceEngineResult")
                slicer.util.updateVolumeFromArray(labelNode, values.astype(np.int16))
                labelNode.CopyOrientation(volumeNode)
            else:
                labelNode = slicer.util.loadLabelVolume(labelPath, {"show": False})
                values = slicer.util.arrayFromVolume(labelNode).copy()
            segmentationNode = slicer.mrmlScene.AddNewNodeByClass(
                "vtkMRMLSegmentationNode",
                name or self.resultName(volumeNode, manifest))
            segmentationNode.CreateDefaultDisplayNodes()
            if volumeNode is not None:
                segmentationNode.SetReferenceImageGeometryParameterFromVolumeNode(volumeNode)
            else:
                segmentationNode.SetReferenceImageGeometryParameterFromVolumeNode(labelNode)
            scratch = slicer.mrmlScene.AddNewNodeByClass(
                "vtkMRMLLabelMapVolumeNode", "InferenceEngineClass")
            logic = slicer.modules.segmentations.logic()
            segmentation = segmentationNode.GetSegmentation()
            for value, labelName in sorted(manifest.labels.items()):
                color = manifest.colors.get(value, (0.5, 0.5, 0.5))
                segmentId = segmentation.AddEmptySegment(labelName, labelName, list(color))
                mask = (values == int(value)).astype(np.uint8)
                if not mask.any():
                    continue
                slicer.util.updateVolumeFromArray(scratch, mask)
                scratch.CopyOrientation(labelNode)
                target = vtk.vtkStringArray()
                target.InsertNextValue(segmentId)
                logic.ImportLabelmapToSegmentationNode(scratch, segmentationNode, target)
                segment = segmentation.GetSegment(segmentId)
                if segment is not None:
                    segment.SetName(labelName)
                    segment.SetColor(*color)
            segmentationNode.SetAttribute("InferenceEngine.model", manifest.key)
            segmentationNode.SetAttribute("InferenceEngine.moduleVersion", __version__)
            return segmentationNode
        finally:
            for node in (labelNode, scratch):
                if node is not None:
                    slicer.mrmlScene.RemoveNode(node)


def writeVolume(volumeNode, path):
    """Write a volume to ``path`` without changing the node's own storage (so the
    scene does not start pointing at a temporary file)."""
    storage = slicer.vtkMRMLVolumeArchetypeStorageNode()
    storage.SetFileName(path)
    storage.SetUseCompression(True)
    if not storage.WriteData(volumeNode):
        raise RuntimeError("Could not write the input volume for the model.")
    return path


# =============================================================================
#  Background work for the panel
# =============================================================================


class _Job:
    """A function run on a worker thread; the panel polls ``done`` from a timer.

    ``fn(job)`` may set ``job.progress = (done, total)`` and ``job.stage``, and
    should check ``job.cancelled()``. Its return value lands in ``result``, an
    exception in ``error``."""

    def __init__(self, fn):
        self.fn = fn
        self.done = False
        self.result = None
        self.error = None
        self.progress = (0, 0)
        self.stage = ""
        #: Set by the panel: the model was already downloaded (only a check is due).
        self.cachedAlready = False
        self._cancel = False
        self.thread = threading.Thread(target=self._main, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def _main(self):
        try:
            self.result = self.fn(self)
        except BaseException as exc:  # handed to the UI thread
            self.error = exc
        finally:
            self.done = True

    def cancel(self):
        self._cancel = True

    def cancelled(self):
        return self._cancel


# =============================================================================
#  Widget
# =============================================================================


class InferenceEngineWidget(ScriptedLoadableModuleWidget):
    def __init__(self, parent=None):
        ScriptedLoadableModuleWidget.__init__(self, parent)
        self.logic = None
        self._slicerLogo = None
        self._pendingUpdate = None
        self._shownEntries = []
        #: The model download in progress (a ``_Job``), and what to do after it.
        self._job = None
        self._afterJob = None
        self._deviceJob = None
        #: Network calls off the UI thread (login, refresh, forget, the update
        #: check): ``(job, then, busy)``, finished by the poll timer.
        self._bgJobs = []
        self._runStartedAt = None
        self._cachedModels = []
        #: A pip install in progress (``qt.QProcess``) and the commands after it.
        self._installProcess = None
        self._installQueue = []
        self._lastInstallProcess = None
        #: Slicer 5.8 (D74): installing the module's own Python (a ``_Job``), and the
        #: environment pip runs in (None: Slicer's own).
        self._installStandaloneJob = None
        self._installEnv = None
        #: D75 (#485): Set up's steps and time left (``setupsteps.SetupProgress``), pip's
        #: output reader, whether Cancel was pressed, why it failed, and the last
        #: notification (title, text) with its popup.
        self._setup = None
        self._pipOutput = None
        self._setupCancelled = False
        self._installFailure = ""
        self._lastNotification = None
        self._setupNotice = None
        self.pollTimer = None

    # ------------------------------------------------------------------ setup

    def setup(self):
        ScriptedLoadableModuleWidget.setup(self)
        self.logic = InferenceEngineLogic()
        self.layout.setSpacing(10)

        self._buildUpdateBanner()
        self._buildAccountSection()
        # Everything below Account needs a member's login: hidden until then, so a
        # logged-out or no-access panel shows only what applies (#451 UX review).
        self.workArea = qt.QWidget()
        self.workLayout = qt.QVBoxLayout(self.workArea)
        self.workLayout.setContentsMargins(0, 0, 0, 0)
        self.workLayout.setSpacing(10)
        self.layout.addWidget(self.workArea)
        self._buildModelSection()
        self._buildInputSection()
        self._buildDeviceSection()
        self._buildRunSection()
        self._buildDownloadedSection()
        self._buildFooter()
        self.layout.addStretch(1)

        self.pollTimer = qt.QTimer()
        self.pollTimer.setInterval(POLL_MS)
        self.pollTimer.timeout.connect(self._onPoll)

        problems = [p for p in (_DECODERS_ERROR, _DEVICE_ERROR, _RUNNER_ERROR) if p]
        if problems:
            self.runStatus.setText("Part of the module did not load: " + "; ".join(problems))
            self._loginMessage(self.runStatus.text)
        self._refreshDownloaded()
        self._updateEnabled()
        if savedlogin.hasSavedLogin(self._settings()):
            qt.QTimer.singleShot(0, self._autoLogin)

    def _settings(self):
        """Where settings live (Slicer's, per OS user). The self-test replaces it."""
        return qt.QSettings()

    # --------------------------------------------------------- update banner

    def _buildUpdateBanner(self):
        frame = qt.QFrame()
        frame.setFrameShape(qt.QFrame.StyledPanel)
        frame.setVisible(False)
        self.updateBanner = frame
        layout = qt.QVBoxLayout(frame)
        layout.setContentsMargins(8, 6, 8, 6)
        self.updateLabel = qt.QLabel()
        self.updateLabel.setWordWrap(True)
        layout.addWidget(self.updateLabel)
        row = qt.QHBoxLayout()
        self.updateButton = _primary(qt.QPushButton("Update and restart"))
        self.updateButton.setToolTip(
            "Downloads the new version, installs it over this one and restarts Slicer.")
        self.updateButton.clicked.connect(self.onUpdateNow)
        row.addWidget(self.updateButton)
        self.updateNotesButton = _link(qt.QPushButton("What changed"))
        self.updateNotesButton.clicked.connect(self.onOpenReleaseNotes)
        row.addWidget(self.updateNotesButton)
        self.updateLaterButton = _link(qt.QPushButton("Not now"))
        self.updateLaterButton.clicked.connect(lambda: self.updateBanner.setVisible(False))
        row.addWidget(self.updateLaterButton)
        row.addStretch(1)
        layout.addLayout(row)
        self.updateProgress = qt.QProgressBar()
        self.updateProgress.setVisible(False)
        layout.addWidget(self.updateProgress)
        self.layout.addWidget(frame)

    def _slicerMinorVersion(self):
        try:
            return "{}.{}".format(int(slicer.app.majorVersion), int(slicer.app.minorVersion))
        except Exception:
            return ""

    def _updateSlicerVersion(self):
        packaged = None
        if updater is not None:
            try:
                packaged = updater.packagedSlicerVersion(_MODULE_DIR)
            except Exception:
                packaged = None
        return packaged or self._slicerMinorVersion()

    def _checkForUpdateQuietly(self):
        """The startup check: silent about everything but a real update."""
        if updater is None:
            return
        try:
            cached = updater.readCache(slicer.util.settingsValue(_SETTING_UPDATE, ""))
            if updater.cacheIsFresh(cached, UPDATE_CHECK_HOURS * 3600):
                return
            slicerVersion = self._updateSlicerVersion()
        except Exception:
            return

        def then(job):
            if job.error is not None:
                return
            self._recordCheck(job.result)
            if job.result is not None:
                self._showUpdate(job.result)

        self._startBackground(
            lambda job: updater.checkForUpdate(__version__, slicerVersion), then, busy=False)

    def onCheckForUpdates(self):
        if updater is None:
            slicer.util.errorDisplay("The updater did not load: {}".format(_UPDATER_ERROR))
            return
        slicerVersion = self._updateSlicerVersion()

        def then(job):
            if job.error is not None:
                slicer.util.errorDisplay(str(job.error))
                return
            self._recordCheck(job.result)
            if job.result is None:
                slicer.util.infoDisplay(
                    "Inference Engine {} is the newest published version.".format(__version__))
                return
            self._showUpdate(job.result)

        self._startBackground(
            lambda job: updater.checkForUpdate(__version__, slicerVersion), then, busy=False)

    def _recordCheck(self, release):
        tag = str((release or {}).get("tag_name") or "")
        self._settings().setValue(_SETTING_UPDATE, json.dumps(
            {"checkedAt": time.time(), "tag": tag}))

    def _describeRelease(self, release):
        describe = getattr(updater, "describe", None)
        if describe is not None:
            try:
                return describe(release)
            except Exception:
                pass
        return str(release.get("tag_name") or "?")

    def _showUpdate(self, release):
        self._pendingUpdate = release
        ok, reason = updater.canInstall(_MODULE_DIR)
        self.updateLabel.setText(
            "<b>Inference Engine {} is available.</b> You are running {}.{}".format(
                _escape(self._describeRelease(release)), __version__,
                "" if ok else "<br>{}".format(_escape(reason))))
        self.updateButton.setEnabled(ok)
        self.updateNotesButton.setEnabled(bool(release.get("html_url")))
        self.updateBanner.setVisible(True)

    def onOpenReleaseNotes(self):
        url = str((self._pendingUpdate or {}).get("html_url") or "")
        if url:
            qt.QDesktopServices.openUrl(qt.QUrl(url))

    def onUpdateNow(self):
        release = self._pendingUpdate
        if not release or updater is None:
            return
        ok, reason = updater.canInstall(_MODULE_DIR)
        if not ok:
            slicer.util.errorDisplay(reason)
            return
        asset = updater.assetFor(release, self._updateSlicerVersion())
        if asset is None:
            slicer.util.errorDisplay("That release has no archive for Slicer {}.".format(
                self._updateSlicerVersion()))
            return
        if self._busyWithWork():
            slicer.util.errorDisplay("Wait for the current download or run to finish.")
            return
        if not slicer.util.confirmYesNoDisplay(
                "Install Inference Engine {} and restart Slicer?".format(
                    self._describeRelease(release))):
            return
        self.updateProgress.setVisible(True)
        self.updateProgress.setValue(0)
        self.updateButton.setEnabled(False)
        staging = tempfile.mkdtemp(prefix="inference-engine-update-")
        try:
            with _busy():
                archive = os.path.join(staging, str(asset.get("name") or "update.zip"))
                updater.downloadAsset(asset, archive, progress=_progressInto(self.updateProgress))
                backup = updater.installArchive(archive, _MODULE_DIR, self._updateSlicerVersion())
        except Exception as exc:
            slicer.util.errorDisplay(
                "The update failed:\n\n{}\n\nThe previous version is still installed.".format(
                    exc))
            return
        finally:
            self.updateProgress.setVisible(False)
            self.updateButton.setEnabled(True)
            shutil.rmtree(staging, ignore_errors=True)
        self._settings().remove(_SETTING_UPDATE)
        self.updateBanner.setVisible(False)
        if slicer.util.confirmOkCancelDisplay(
                "Inference Engine {} is installed.\n\nSlicer needs to restart to load it. "
                "The previous version was backed up to:\n{}".format(
                    self._describeRelease(release), backup)):
            self._restartSlicer()

    def _restartSlicer(self):
        for restart in (getattr(slicer.util, "restart", None),
                        getattr(slicer.app, "restart", None)):
            if restart is None:
                continue
            try:
                restart()
                return
            except Exception:
                continue
        slicer.util.infoDisplay("Please close and reopen Slicer to finish the update.")

    # --------------------------------------------------------------- branding

    def enter(self):
        if self.logic is None:
            return
        self._applyPanelBranding()
        self._selectCurrentVolume(onlyIfEmpty=True)
        qt.QTimer.singleShot(UPDATE_CHECK_DELAY_MS, self._checkForUpdateQuietly)

    def exit(self):
        self._restorePanelBranding()

    def cleanup(self):
        if self.pollTimer is not None:
            self.pollTimer.stop()
        if self._job is not None:
            self._job.cancel()
        if self._installProcess is not None:
            self._installProcess.kill()
        if self.logic is not None and self.logic.runner is not None:
            self.logic.cancelRun()
        self._restorePanelBranding()

    def _logoLabel(self):
        try:
            main = slicer.util.mainWindow()
        except Exception:
            return None
        if main is None:
            return None
        label = main.findChild(qt.QLabel, _LOGO_LABEL_NAME)
        if label is not None:
            return label
        dock = main.findChild(qt.QDockWidget, _PANEL_DOCK_NAME)
        widget = dock.titleBarWidget() if dock is not None else None
        return widget if hasattr(widget, "setPixmap") else None

    def _applyPanelBranding(self):
        """The Bradensbay wordmark in place of Slicer's logo, as SegQueue14 does."""
        label = self._logoLabel()
        if label is None:
            return
        if self._slicerLogo is None:
            try:
                self._slicerLogo = qt.QPixmap(label.pixmap)
            except Exception:
                self._slicerLogo = qt.QPixmap()
        wordmark = self._wordmarkPixmap()
        if wordmark is None:
            return
        label.setPixmap(wordmark)
        label.setToolTip("Inference Engine {} - Bradensbay".format(__version__))

    def _restorePanelBranding(self):
        label = self._logoLabel()
        if label is None or self._slicerLogo is None:
            return
        try:
            if self._slicerLogo.isNull():
                label.clear()
            else:
                label.setPixmap(self._slicerLogo)
            label.setToolTip("")
        except Exception:
            pass

    def _wordmarkPixmap(self):
        dark = False
        try:
            dark = slicer.app.palette().color(qt.QPalette.Window).lightness() < 128
        except Exception:
            pass
        path = os.path.join(_RESOURCES, "Icons",
                            "wordmark-dark.png" if dark else "wordmark-light.png")
        if not os.path.isfile(path):
            return None
        pixmap = qt.QPixmap(path)
        if pixmap.isNull():
            return None
        height, ratio = 0, 1.0
        original = self._slicerLogo
        if original is not None and not original.isNull():
            height = int(original.height())
            try:
                ratio = float(original.devicePixelRatio()) or 1.0
            except Exception:
                ratio = 1.0
        if height <= 0:
            height, ratio = 24, 1.0
        pixmap = pixmap.scaledToHeight(height, qt.Qt.SmoothTransformation)
        try:
            pixmap.setDevicePixelRatio(ratio)
        except Exception:
            pass
        return pixmap

    # ---------------------------------------------------------------- account

    def _buildAccountSection(self):
        self.layout.addWidget(_heading("Account"))

        self.loginForm = qt.QWidget()
        form = qt.QFormLayout(self.loginForm)
        form.setContentsMargins(0, 0, 0, 0)
        self.serverEdit = qt.QLineEdit(
            slicer.util.settingsValue(_SETTING_SERVER, DEFAULT_SERVER_URL))
        self.serverEdit.setToolTip("The model server, https:// (or http://, unencrypted). "
                                   "/api/v1 is added automatically.")
        self.serverEdit.textChanged.connect(self._onServerTextChanged)
        self.serverLabel = qt.QLabel("Server")
        form.addRow(self.serverLabel, self.serverEdit)
        # D76: forgets this http server's confirmation, so the next login asks again.
        self.forgetHttpButton = _link(qt.QPushButton(httpconsent.FORGET_BUTTON))
        self.forgetHttpButton.setToolTip("The next login to this server asks again before "
                                         "sending your password unencrypted.")
        self.forgetHttpButton.clicked.connect(self.onForgetHttp)
        form.addRow(self.forgetHttpButton)
        self.userEdit = qt.QLineEdit()
        self.userEdit.returnPressed.connect(self.onUsernameReturn)
        form.addRow("Username", self.userEdit)
        self.passwordEdit = qt.QLineEdit()
        self.passwordEdit.setEchoMode(qt.QLineEdit.Password)
        self.passwordEdit.setToolTip("Never saved.")
        self.passwordEdit.returnPressed.connect(self.onLogin)
        form.addRow("Password", self.passwordEdit)
        self.stayLoggedInCheck = qt.QCheckBox(savedlogin.STAY_LOGGED_IN)
        self.stayLoggedInCheck.setToolTip(savedlogin.STAY_LOGGED_IN_TIP)
        self.stayLoggedInCheck.toggled.connect(self._onStayToggled)
        form.addRow(self.stayLoggedInCheck)
        self.loginButton = _primary(qt.QPushButton("Log in"))
        self.loginButton.clicked.connect(self.onLogin)
        form.addRow(self.loginButton)
        # D76: before the first login to a plain http server, an inline confirm.
        self.httpConfirmBox = qt.QWidget()
        confirmLayout = qt.QVBoxLayout(self.httpConfirmBox)
        confirmLayout.setContentsMargins(0, 0, 0, 0)
        self.httpConfirmLabel = qt.QLabel(httpconsent.confirmText(False))
        self.httpConfirmLabel.setWordWrap(True)
        _tint(self.httpConfirmLabel, "warn")
        confirmLayout.addWidget(self.httpConfirmLabel)
        confirmButtons = qt.QHBoxLayout()
        self.httpConfirmButton = qt.QPushButton(httpconsent.CONFIRM_BUTTON)
        self.httpConfirmButton.clicked.connect(self.onConfirmHttp)
        confirmButtons.addWidget(self.httpConfirmButton)
        self.httpCancelButton = _link(qt.QPushButton(httpconsent.CANCEL_BUTTON))
        self.httpCancelButton.clicked.connect(self.onCancelHttp)
        confirmButtons.addWidget(self.httpCancelButton)
        confirmButtons.addStretch(1)
        confirmLayout.addLayout(confirmButtons)
        self.httpConfirmBox.setVisible(False)
        form.addRow(self.httpConfirmBox)
        self.changeServerButton = _link(qt.QPushButton("Change server"))
        self.changeServerButton.setToolTip("Use a model server other than the default.")
        self.changeServerButton.clicked.connect(self.onChangeServer)
        form.addRow(self.changeServerButton)
        # Nearly everyone uses the default server: show it only when asked, or when
        # this computer already uses another one.
        self._setServerShown(self.serverEdit.text.strip().rstrip("/") not in (
            "", DEFAULT_SERVER_URL))
        self.layout.addWidget(self.loginForm)

        self.accountRow = qt.QWidget()
        row = qt.QHBoxLayout(self.accountRow)
        row.setContentsMargins(0, 0, 0, 0)
        self.accountLabel = qt.QLabel("")
        row.addWidget(self.accountLabel, 1)
        self.forgetButton = _link(qt.QPushButton(savedlogin.FORGET_ME))
        self.forgetButton.setToolTip("Deletes the saved login on this computer and the server.")
        self.forgetButton.clicked.connect(self.onForgetMe)
        row.addWidget(self.forgetButton)
        self.logoutButton = _link(qt.QPushButton("Log out"))
        self.logoutButton.clicked.connect(self.onLogout)
        row.addWidget(self.logoutButton)
        self.accountRow.setVisible(False)
        self.layout.addWidget(self.accountRow)

        # D76: a standing warning while logged in over plain http.
        self.httpWarningLabel = qt.QLabel(httpconsent.warningText(False))
        self.httpWarningLabel.setWordWrap(True)
        _tint(self.httpWarningLabel, "warn")
        self.httpWarningLabel.setVisible(False)
        self.layout.addWidget(self.httpWarningLabel)

        self.loginStatus = _caption("")
        self.loginStatus.setVisible(False)
        self.layout.addWidget(self.loginStatus)

        self.noAccessLabel = qt.QLabel(
            "<b>{}</b><br>{}".format(NO_ACCESS_TEXT, NO_ACCESS_DETAIL))
        self.noAccessLabel.setWordWrap(True)
        _tint(self.noAccessLabel, "warn")
        self.noAccessLabel.setVisible(False)
        self.layout.addWidget(self.noAccessLabel)

    def _setServerShown(self, on):
        self.serverLabel.setVisible(bool(on))
        self.serverEdit.setVisible(bool(on))
        self.changeServerButton.setVisible(not on)
        self._updateHttpControls()

    def _serverText(self):
        return self.serverEdit.text.strip() or DEFAULT_SERVER_URL

    def _updateHttpControls(self):
        """The forget control shows only for a confirmed http server, in the server
        settings (D76)."""
        if not hasattr(self, "forgetHttpButton"):
            return
        self.forgetHttpButton.setVisible(
            not self.serverEdit.isHidden()
            and httpconsent.isConfirmed(self._settings(), self._serverText()))

    def _onServerTextChanged(self, _text=None):
        # A confirm shown for one address does not carry over to another.
        self.httpConfirmBox.setVisible(False)
        self._updateHttpControls()

    def _onStayToggled(self, on):
        self.httpConfirmLabel.setText(httpconsent.confirmText(bool(on)))

    def onConfirmHttp(self):
        """The user read the http warning and confirmed: remember it, then log in."""
        httpconsent.confirm(self._settings(), self._serverText())
        self.httpConfirmBox.setVisible(False)
        self._updateHttpControls()
        self.onLogin()

    def onCancelHttp(self):
        self.httpConfirmBox.setVisible(False)
        self._loginMessage("")

    def onForgetHttp(self):
        httpconsent.forget(self._settings(), self._serverText())
        self._updateHttpControls()

    def onChangeServer(self):
        self._setServerShown(True)
        self.serverEdit.setFocus()
        self.serverEdit.selectAll()

    def onUsernameReturn(self):
        """Enter in Username moves to Password while it is empty, else logs in."""
        if not self.passwordEdit.text:
            self.passwordEdit.setFocus()
            return
        self.onLogin()

    def onLogin(self):
        server = self._serverText()
        username = self.userEdit.text.strip()
        if not username:
            self._loginMessage("Enter your username.")
            return
        if self._busyWithWork():
            return
        if httpconsent.needsConfirmation(self._settings(), server):
            # D76: nothing is sent until the user confirms; the password stays typed.
            self._onStayToggled(self.stayLoggedInCheck.checked)
            self.httpConfirmBox.setVisible(True)
            self._loginMessage("")
            return
        self.httpConfirmBox.setVisible(False)
        password = self.passwordEdit.text
        self.passwordEdit.setText("")
        stay = bool(self.stayLoggedInCheck.checked)
        # The settings are written back on the UI thread, after the worker.
        recorded = savedlogin.RecordedSettings()
        logic = self.logic

        def work(job):
            logic.connect(server, username, password)
            if stay:
                return savedlogin.trySaveLogin(recorded, logic.client, server,
                                               socket.gethostname())
            return None

        def then(job):
            exc = job.error
            if exc is not None:
                if isinstance(exc, InferenceError) and exc.noAccess and logic.loggedIn:
                    self._settings().setValue(_SETTING_SERVER, server)
                    self._loggedIn(saved=False)
                    return
                logic.disconnect()
                self._loginMessage(str(exc) if isinstance(exc, InferenceError)
                                   else "Login failed: {}".format(exc))
                return
            self._settings().setValue(_SETTING_SERVER, server)
            recorded.applyTo(self._settings())
            self._loggedIn(saved=False)
            if job.result:
                slicer.util.warningDisplay(job.result)

        self._loginMessage("Logging in...")
        self._startBackground(work, then)

    def _loginMessage(self, text):
        self.loginStatus.setText(text)
        self.loginStatus.setVisible(bool(text))

    def _autoLogin(self):
        if self.logic is None or self.logic.loggedIn:
            return
        settings = self._settings()
        saved = savedlogin.savedLogin(settings)
        if saved is None:
            return
        self.serverEdit.setText(saved["serverUrl"])
        self._setServerShown(saved["serverUrl"].strip().rstrip("/") != DEFAULT_SERVER_URL)
        self.userEdit.setText(saved["login"])
        if httpconsent.needsConfirmation(settings, saved["serverUrl"]):
            # D76: its confirmation was forgotten; a password login asks again.
            self._loginMessage(httpconsent.AUTO_LOGIN_NEEDS_CONFIRM)
            return
        self._loginMessage("Logging in as {}...".format(saved["login"] or "you"))
        recorded = savedlogin.RecordedSettings.copyOf(settings, savedlogin.SAVED_LOGIN_KEYS)
        logic = self.logic

        def then(job):
            recorded.applyTo(settings)
            if job.error is not None:
                outcome, message = savedlogin.AUTO_FAILED, str(job.error)
            else:
                outcome, _user, message = job.result
            if outcome == savedlogin.AUTO_OK or (
                    outcome == savedlogin.AUTO_NO_ACCESS and logic.loggedIn):
                self._loggedIn(saved=True)
                return
            logic.disconnect()
            self._loginMessage({
                savedlogin.AUTO_EXPIRED: savedlogin.EXPIRED_MESSAGE,
                savedlogin.AUTO_UNREACHABLE: savedlogin.UNREACHABLE_MESSAGE,
            }.get(outcome, message or "Saved login failed, please log in."))
            self._updateEnabled()

        self._startBackground(
            lambda job: savedlogin.autoLogin(recorded, logic.connectWithApiKey), then)

    def _loggedIn(self, saved):
        self._loginMessage("")
        login = self.logic.login or self.userEdit.text.strip()
        self.accountLabel.setText("Logged in as <b>{}</b>".format(_escape(login)))
        self.accountLabel.setToolTip("{}{}".format(
            self.logic.client.baseUrl if self.logic.client else "",
            " (saved login on this computer)" if saved else ""))
        self.loginForm.setVisible(False)
        self.accountRow.setVisible(True)
        hasSaved = savedlogin.hasSavedLogin(self._settings())
        self.forgetButton.setVisible(hasSaved)
        plainHttp = bool(self.logic.client) and httpconsent.isPlainHttp(
            self.logic.client.serverUrl)
        self.httpWarningLabel.setText(httpconsent.warningText(hasSaved))
        self.httpWarningLabel.setVisible(plainHttp)
        self.noAccessLabel.setVisible(not self.logic.hasAccess)
        if self.logic.hasAccess:
            blocked = self.logic.moduleBlockedReason()
            if blocked:
                self.runStatus.setText(blocked)
                qt.QTimer.singleShot(0, self._checkForUpdateQuietly)
            self.onRefreshModels()
            self._startDeviceDetection()
        self._updateEnabled()

    def onLogout(self):
        if self._busyWithWork():
            slicer.util.errorDisplay("Wait for the current download or run to finish.")
            return
        self._logOut()

    def onForgetMe(self):
        if self._busyWithWork():
            slicer.util.errorDisplay("Wait for the current download or run to finish.")
            return
        settings = self._settings()
        recorded = savedlogin.RecordedSettings.copyOf(settings, savedlogin.SAVED_LOGIN_KEYS)
        logic = self.logic

        def then(job):
            recorded.applyTo(settings)
            if job.error is not None:
                # The server key may survive; the saved login on this computer does not.
                savedlogin.clearSavedLogin(settings)
            self._logOut()

        self._loginMessage("Logging out...")
        self._startBackground(
            lambda job: savedlogin.forget(recorded, logic.client, logic.makeClient), then)

    def _logOut(self):
        self.logic.disconnect()
        self.loginForm.setVisible(True)
        self.accountRow.setVisible(False)
        self.httpWarningLabel.setVisible(False)
        self.noAccessLabel.setVisible(False)
        self._loginMessage("")
        self._updateHttpControls()
        self._shownEntries = []
        self._fillModelTable()
        self._updateEnabled()

    # ----------------------------------------------------------------- models

    def _buildModelSection(self):
        self.modelSection = qt.QWidget()
        layout = qt.QVBoxLayout(self.modelSection)
        layout.setContentsMargins(0, 0, 0, 0)
        header = qt.QHBoxLayout()
        header.addWidget(_heading("Model"), 1)
        self.showOlderCheck = qt.QCheckBox("Show older models")
        self.showOlderCheck.setChecked(settingIsOn(
            slicer.util.settingsValue(_SETTING_SHOW_OLDER, False)))
        self.showOlderCheck.toggled.connect(self.onShowOlderToggled)
        header.addWidget(self.showOlderCheck)
        self.refreshButton = _link(qt.QPushButton("Refresh"))
        self.refreshButton.clicked.connect(self.onRefreshModels)
        header.addWidget(self.refreshButton)
        layout.addLayout(header)

        table = qt.QTableWidget()
        table.setColumnCount(4)
        table.setHorizontalHeaderLabels(["Model", "Version", "Size", "Status"])
        table.setSelectionBehavior(qt.QAbstractItemView.SelectRows)
        table.setSelectionMode(qt.QAbstractItemView.SingleSelection)
        table.setEditTriggers(qt.QAbstractItemView.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.setShowGrid(False)
        table.setAlternatingRowColors(True)
        table.horizontalHeader().setStretchLastSection(False)
        table.horizontalHeader().setSectionResizeMode(0, qt.QHeaderView.Stretch)
        for column in (1, 2, 3):
            table.horizontalHeader().setSectionResizeMode(
                column, qt.QHeaderView.ResizeToContents)
        table.itemSelectionChanged.connect(self.onModelSelected)
        self.modelTable = table
        layout.addWidget(table)

        self.modelDetails = _caption("Log in to see the models.")
        self.modelDetails.setTextFormat(qt.Qt.RichText)
        layout.addWidget(self.modelDetails)
        self.workLayout.addWidget(self.modelSection)

    def onShowOlderToggled(self, on):
        self._settings().setValue(_SETTING_SHOW_OLDER, bool(on))
        if self.logic.loggedIn and self.logic.hasAccess:
            self._shownEntries = mf.visibleEntries(self.logic.entries, bool(on))
            self._fillModelTable()

    def onRefreshModels(self):
        if not (self.logic.loggedIn and self.logic.hasAccess) or self._busyWithWork():
            return
        showOlder = bool(self.showOlderCheck.checked)
        logic = self.logic

        def then(job):
            exc = job.error
            if exc is None:
                self._shownEntries = job.result
            elif isinstance(exc, InferenceError) and exc.noAccess:
                logic.hasAccess = False
                self.noAccessLabel.setVisible(True)
                self._shownEntries = []
            else:
                self.modelDetails.setText(_escape(str(exc)))
            self._fillModelTable()
            self._updateEnabled()

        self.modelDetails.setText("Loading the models...")
        self._startBackground(lambda job: logic.refreshModels(showOlder), then)

    def _statusText(self, entry):
        if self.logic.usableReason(entry):
            return "Not usable"
        if self.logic.cache.isReady(entry.name, entry.version):
            return "Downloaded"
        if entry.deprecated:
            return "Older"
        if self.logic.cache.partialBytes(entry.name, entry.version):
            return "Partly downloaded"
        return "Available"

    def _fillModelTable(self):
        previous = self._selectedEntry()
        table = self.modelTable
        table.blockSignals(True)
        table.setRowCount(0)
        for entry in self._shownEntries:
            row = table.rowCount
            table.insertRow(row)
            cells = (entry.manifest.displayTitle, entry.version,
                     mf.formatSize(entry.size_bytes), self._statusText(entry))
            for column, text in enumerate(cells):
                item = qt.QTableWidgetItem(text)
                if column == 0:
                    item.setToolTip(entry.manifest.description or entry.key)
                table.setItem(row, column, item)
        table.blockSignals(False)
        self._fitModelTable()
        selectRow = 0 if self._shownEntries else -1
        if previous is not None:
            for index, entry in enumerate(self._shownEntries):
                if entry.key == previous.key:
                    selectRow = index
        if selectRow >= 0:
            table.selectRow(selectRow)
        if not self._shownEntries:
            if not self.logic.loggedIn:
                self.modelDetails.setText("Log in to see the models.")
            elif not self.logic.hasAccess:
                self.modelDetails.setText("")
            else:
                self.modelDetails.setText("No models have been released yet.")
        self.onModelSelected()

    def _fitModelTable(self):
        """Size the table to its rows (one row's height when empty), capped."""
        table = self.modelTable
        try:
            rowHeight = int(table.verticalHeader().defaultSectionSize)
            rows = sum(int(table.rowHeight(r)) for r in range(int(table.rowCount)))
            hint = table.horizontalHeader().sizeHint
            header = int((hint() if callable(hint) else hint).height())
            height = header + max(rows, rowHeight) + 2 * int(table.frameWidth) + 2
        except Exception:
            return
        table.setFixedHeight(min(MODEL_TABLE_MAX_HEIGHT, height))

    def _selectedEntry(self):
        rows = self.modelTable.selectionModel().selectedRows() if \
            self.modelTable.selectionModel() else []
        if not rows:
            return None
        index = rows[0].row()
        if 0 <= index < len(self._shownEntries):
            return self._shownEntries[index]
        return None

    def onModelSelected(self):
        entry = self._selectedEntry()
        if entry is not None:
            self.modelDetails.setText(self._detailsText(entry))
        self._updateDevice()
        self._updateEnabled()

    def _detailsText(self, entry):
        m = entry.manifest
        lines = []
        if m.description:
            lines.append(_escape(m.description))
        lines.append("Labels: {}".format(_escape(mf.labelSummary(m))))
        facts = ["{} input".format(_escape(m.modality))]
        if m.min_vram_gb:
            facts.append("needs {:g} GB of GPU memory".format(m.min_vram_gb))
        if m.license:
            facts.append("license: {}".format(_escape(m.license)))
        lines.append(", ".join(facts))
        if entry.notes:
            lines.append("Notes: {}".format(_escape(entry.notes)))
        if entry.deprecated:
            lines.append("An older release.")
        reason = self.logic.usableReason(entry)
        if reason:
            lines.append("<span style='color:{}'>{}</span>".format(
                _themeColours()["warn"], _escape(reason)))
        return "<br>".join(lines)

    # ------------------------------------------------------------------ input

    def _buildInputSection(self):
        self.workLayout.addWidget(_heading("Input"))
        self.volumeSelector = slicer.qMRMLNodeComboBox()
        self.volumeSelector.nodeTypes = ["vtkMRMLScalarVolumeNode"]
        # Not addAttribute("LabelMap", 0): label maps are their own node type now,
        # and on Slicer 5.12 that filter hides every volume, leaving Input empty.
        self.volumeSelector.hideChildNodeTypes = ["vtkMRMLLabelMapVolumeNode"]
        self.volumeSelector.selectNodeUponCreation = True
        self.volumeSelector.addEnabled = False
        self.volumeSelector.removeEnabled = False
        self.volumeSelector.noneEnabled = True
        self.volumeSelector.showHidden = False
        self.volumeSelector.setMRMLScene(slicer.mrmlScene)
        self.volumeSelector.setToolTip(
            "The CT to segment. It stays on this computer; nothing is uploaded.")
        self.volumeSelector.currentNodeChanged.connect(self.onVolumeChanged)
        self.workLayout.addWidget(self.volumeSelector)
        self._selectCurrentVolume(onlyIfEmpty=False)

    def _selectCurrentVolume(self, onlyIfEmpty=True):
        """Pick the volume shown in the views, unless one is already chosen."""
        if onlyIfEmpty and self.volumeSelector.currentNode() is not None:
            return
        node = _defaultInputVolume()
        if node is not None:
            self.volumeSelector.setCurrentNode(node)

    def onVolumeChanged(self, _node=None):
        self._updateEnabled()

    # ----------------------------------------------------------------- device

    def _buildDeviceSection(self):
        self.workLayout.addWidget(_heading("Device"))
        self.deviceCombo = qt.QComboBox()
        for label, choice in DEVICE_CHOICES:
            self.deviceCombo.addItem(label, choice)
        saved = str(slicer.util.settingsValue(_SETTING_DEVICE, "auto") or "auto")
        for index, (_label, choice) in enumerate(DEVICE_CHOICES):
            if choice == saved:
                self.deviceCombo.setCurrentIndex(index)
        self.deviceCombo.currentIndexChanged.connect(self.onDeviceChanged)
        self.workLayout.addWidget(self.deviceCombo)
        self.deviceNote = _caption("Checking this computer...")
        self.workLayout.addWidget(self.deviceNote)
        #: Slicer 5.8 only (D74): delete the module's own Python 3.12.
        self.removePythonButton = _link(qt.QPushButton("Remove the models' Python"))
        self.removePythonButton.setToolTip(
            "Deletes the Python 3.12 this module installed for models, with its PyTorch "
            "and nnU-Net. Set up installs it again.")
        self.removePythonButton.clicked.connect(self.onRemovePython)
        self.workLayout.addWidget(self.removePythonButton)
        #: What "Set up" would install for the selected model (``InstallPlan``s).
        self._setupPlans = []

    def _deviceChoice(self):
        index = max(0, int(self.deviceCombo.currentIndex))
        return DEVICE_CHOICES[min(index, len(DEVICE_CHOICES) - 1)][1]

    def onDeviceChanged(self, _index=None):
        self._settings().setValue(_SETTING_DEVICE, self._deviceChoice())
        self._updateDevice()

    def _startDeviceDetection(self, refresh=False):
        """Detect PyTorch and the GPU off the UI thread (it starts a Python)."""
        if device is None or self._deviceJob is not None:
            return
        if self.logic.pythonBlockedReason():
            self._updateDevice()  # nothing to detect for: this Slicer cannot run models
            return
        if self.logic.deviceInfo is not None and not refresh:
            self._updateDevice()
            return
        self.deviceNote.setText("Checking this computer...")
        self._deviceJob = _Job(lambda job: self.logic.detectDevice(refresh=True)).start()
        self.pollTimer.start()

    def _deviceReady(self):
        """Run needs what detection found; detection itself never runs on this thread."""
        return stubRunnerOn() or (self.logic.deviceInfo is not None
                                  and self._deviceJob is None)

    def _updateDevice(self):
        info = self.logic.deviceInfo
        if device is None:
            self.deviceNote.setText("Device detection did not load: {}".format(_DEVICE_ERROR))
            return
        tooOld = self.logic.pythonBlockedReason()
        if tooOld:
            # Nothing to set up on this Slicer: say why, and offer no Set up (D68).
            self._setupPlans = []
            self.deviceNote.setText("<span style='color:{}'>{}</span>".format(
                _themeColours()["warn"], _escape(tooOld)))
            self.deviceNote.setToolTip(info.summary() if info is not None else "")
            return
        if info is None:
            self._setupPlans = []
            return
        macos = info.platform == "macos"
        model = self.deviceCombo.model()
        try:
            model.item(1).setEnabled(not macos)
        except Exception:
            pass
        if macos and self._deviceChoice() == "cuda":
            self.deviceCombo.setCurrentIndex(0)
        entry = self._selectedEntry()
        manifest = entry.manifest if entry is not None else None
        _chosen, note = self.logic.chooseDevice(self._deviceChoice(), manifest, detect=False)
        if not note and manifest is not None:
            note = device.vramText(info, manifest.min_vram_gb)
        failure = self.logic.standaloneFailure()
        if failure:
            # D74: the module's own Python did not install. Say what failed and the fix;
            # Set up stays offered, and resumes.
            self.deviceNote.setText("<span style='color:{}'>{}</span>".format(
                _themeColours()["warn"], _escape(failure)))
        else:
            # One line; what is missing is the Set up button's to say.
            self.deviceNote.setText(_escape(note or info.summary()))
        self.deviceNote.setToolTip(info.summary())
        self._setupPlans = [plan for plan in self._installPlans(info, manifest)
                            if plan is not None and plan.needed]
        self.setupButton.setToolTip(self._setupDescription())
        expected = self._expectedText(self._setupPlans)
        # D75: the expected time on the button itself, before anything starts.
        self.setupButton.setText("Set up ({})".format(expected.split(" on ")[0])
                                 if expected else "Set up")

    def _installPlans(self, info, manifest):
        return self.logic.installPlans(info, manifest)

    def _setupDescription(self):
        names = []
        if self.logic.standaloneMissing():
            names.append("Python {} for models".format(standalone.PYTHON_VERSION))
        info = self.logic.deviceInfo
        if info is not None and not info.torchInstalled:
            names.append("PyTorch")
        entry = self._selectedEntry()
        if info is not None and not info.nnunetVersion and entry is not None:
            names.append("nnU-Net {}".format(entry.manifest.nnunet_version).strip())
        if not names:
            names = ["what this model needs"]
        expected = self._expectedText(self._setupPlans)
        return "Installs {}: {}.".format(" and ".join(names),
                                         expected or "several minutes")

    def _setupStepsFor(self, plans):
        """Set up's steps for ``plans`` (D75), or [] if ``setupsteps`` did not load."""
        if setupsteps is None:
            return []
        try:
            return setupsteps.stepsForPlans(plans)
        except Exception:
            return []

    def _expectedText(self, plans):
        """``about 10 to 25 min on a typical connection, about 3.2 GB``, or ""."""
        steps = self._setupStepsFor(plans)
        return setupsteps.expectedText(steps) if steps else ""

    def onSetup(self):
        """Install the module's own Python (Slicer 5.8 only), PyTorch and nnU-Net, in that
        order, with one confirmation."""
        if not self._setupPlans or self._busyWithWork():
            return
        self._runInstall(list(self._setupPlans), self._setupDescription())

    def onRemovePython(self):
        """Delete the module's own Python 3.12 (D74), after a confirmation."""
        if self._busyWithWork() or not self.logic.hasStandalone():
            return
        if not slicer.util.confirmOkCancelDisplay(
                "Remove the Python {} this module installed for models, with its PyTorch "
                "and nnU-Net?\n\nSet up installs it again.".format(
                    standalone.PYTHON_VERSION)):
            return
        with _busy():
            self.logic.removeStandalone()
        self.runStatus.setText("Removed the models' Python.")
        self._startDeviceDetection(refresh=True)
        self._updateEnabled()

    def _runInstall(self, plans, description, confirm=True):
        """Run install plans in order, with their output in Details.

        A pip plan runs its command lines one after another in a ``qt.QProcess``,
        so Slicer stays responsive; only the PyTorch extension's installer
        (``kind == "pytorchutils"``) runs in-process, under a wait cursor. The module's
        own Python (``kind == "standalone"``, Slicer 5.8, D74) installs first, on a
        worker thread; the pip plans then run with its interpreter and environment."""
        plans = [plan for plan in plans if plan.needed]
        if not plans or self._installProcess is not None:
            self._updateDevice()
            return
        if confirm and not slicer.util.confirmOkCancelDisplay(
                "{}\n\nThis downloads packages from the internet. You can keep using "
                "Slicer meanwhile; it tells you when Set up is done.".format(description)):
            return
        self.logView.clear()
        self._setDetailsVisible(True)
        # D75: named steps with the time left, fed by the download and pip's output.
        steps = self._setupStepsFor(plans)
        self._setup = setupsteps.SetupProgress(steps) if steps else None
        if self._setup is not None:
            self._setup.begin()
        self._pipOutput = setupsteps.PipOutput(self._setup) if setupsteps is not None else None
        self._setupCancelled = False
        self._installFailure = ""
        self.setupNote.setVisible(False)
        self._showProgress("Setting up...")
        self._refreshSetup()
        self.pollTimer.start()
        own = [plan for plan in plans if plan.kind == "standalone"]
        if own:
            self._installStandaloneThen([plan for plan in plans if plan.kind != "standalone"])
            return
        self._runPipPlans(plans)

    def _installStandaloneThen(self, plans):
        """Install the module's own Python on a worker thread, then ``plans`` with it."""
        lines = []
        logic = self.logic
        setup = self._setup

        def work(job):
            python = logic.installStandalone(
                lines.append, progress=setup.fileBytes if setup is not None else None,
                cancelled=job.cancelled, stage=setup.start if setup is not None else None)
            if job.cancelled():
                raise standalone.Cancelled()
            # pip 24.1+ reports its download bytes (``--progress-bar raw``, D75).
            return device.pipVersion(python, env=logic.workerEnv()) if device else None

        def then(job):
            for line in lines:
                self.logView.appendPlainText(str(line))
            if job.error is not None:
                if not self._setupCancelled:
                    self.logView.appendPlainText(str(job.error))
                    self._installFailure = str(job.error)
                self._installFinished(False)
                return
            self._runPipPlans(plans, rawProgress=device.pipHasRawProgress(job.result))

        self._installQueue = []
        self._installStandaloneJob = self._startBackground(work, then)

    def _runPipPlans(self, plans, rawProgress=None):
        """``rawProgress``: pip prints its download bytes (24.1+); None: ask the detected
        pip (``DeviceInfo.pipVersion``)."""
        pythonExe = self.logic.workerPython()
        if pythonExe is None:
            pythonExe = runner.defaultPythonExe() if runner is not None else sys.executable
        self._installEnv = self.logic.workerEnv()
        if rawProgress is None:
            info = self.logic.deviceInfo
            rawProgress = (device is not None and info is not None
                           and device.pipHasRawProgress(info.pipVersion))
        queue = []
        for plan in plans:
            key = getattr(plan, "stepKey", "") or plan.kind
            if plan.kind == "pytorchutils":
                def log(line):
                    self.logView.appendPlainText(str(line))
                    slicer.app.processEvents()

                if self._setup is not None:
                    self._setup.start(key)
                    self._refreshSetup()
                try:
                    with _busy():
                        plan.run(pythonExe, log, env=self._installEnv)
                except Exception as exc:
                    log(str(exc))
                    self._installFailure = str(exc)
                    self._installFinished(False)
                    return
                continue
            queue += [(key, list(c)) for c in plan.commandLines(pythonExe,
                                                                rawProgress=bool(rawProgress))]
        self._installQueue = queue
        self._nextInstallCommand()

    def _nextInstallCommand(self):
        if not self._installQueue:
            self._installFinished(True)
            return
        key, command = self._installQueue.pop(0)
        if self._setup is not None:
            self._setup.start(key)
            self._refreshSetup()
        self.logView.appendPlainText("$ " + " ".join(command))
        process = qt.QProcess()
        process.setProcessChannelMode(qt.QProcess.MergedChannels)
        if self._installEnv is not None:
            # The module's own Python (D74): without Slicer's PYTHONHOME and PYTHONPATH.
            environment = qt.QProcessEnvironment()
            for key, value in self._installEnv.items():
                environment.insert(key, value)
            process.setProcessEnvironment(environment)
        process.readyReadStandardOutput.connect(self._onInstallOutput)
        process.finished.connect(self._onInstallCommandFinished)
        self._installProcess = process
        self._updateEnabled()
        process.start(command[0], command[1:])

    def _onInstallOutput(self):
        if self._installProcess is None:
            return
        data = self._installProcess.readAllStandardOutput()
        try:
            text = bytes(data).decode("utf-8", "replace")
        except Exception:
            text = str(data)
        # pip's lines feed Set up's steps; its raw progress lines stay out of the log.
        lines = self._pipOutput.feed(text) if self._pipOutput is not None else [text]
        text = "\n".join(lines)
        if text.strip():
            self.logView.appendPlainText(text.rstrip())

    def _onInstallCommandFinished(self, *args):
        process, self._installProcess = self._installProcess, None
        # Kept until the next install: freeing a QProcess inside its own
        # finished signal can crash Qt.
        self._lastInstallProcess = process
        if self._pipOutput is not None:
            rest = "\n".join(self._pipOutput.flush())
            if rest.strip():
                self.logView.appendPlainText(rest.rstrip())
        code = int(process.exitCode()) if process is not None else 1
        ok = process is not None and code == 0 and \
            process.exitStatus() == qt.QProcess.NormalExit
        if self._setupCancelled:
            self._installFinished(False)
            return
        if not ok:
            self.logView.appendPlainText("Exited with code {}.".format(code))
            self._installFailure = "pip stopped with exit code {}".format(code)
            self._installQueue = []
            self._installFinished(False)
            return
        self._nextInstallCommand()

    def _installFinished(self, ok):
        """Set up is over (D75): say so in the panel, where it stays, and outside it
        (``_notifySetup``), done, failed at which step and what to do, or cancelled and
        what is kept."""
        self._installProcess = None
        self._installStandaloneJob = None
        self._installQueue = []
        self._hideProgress()
        setup, cancelled = self._setup, self._setupCancelled
        if setup is not None:
            setup.finish(ok, self._installFailure, cancelled=cancelled)
        if ok:
            title = "Inference Engine: setup finished"
            text = (setup.finishedText() if setup is not None
                    else "Setup finished. You can run models now.")
        elif cancelled:
            title = "Inference Engine: setup cancelled"
            text = setup.cancelledText() if setup is not None else "Setup cancelled."
        else:
            title = "Inference Engine: setup failed"
            # The module's own Python says what failed and what to do; pip, the fix here.
            own = self.logic.standaloneFailure()
            reason = own or self._installFailure or "see Details"
            fix = "" if own else SETUP_PIP_FIX
            text = (setup.failedText(reason, fix) if setup is not None
                    else "Setup failed: {}. {}. The full log is under Details.".format(
                        reason, fix))
            self._setDetailsVisible(True)
        self.runStatus.setText("")
        self._refreshSetup()
        self._showSetupNote(text, "ok" if ok else "warn")
        self._notifySetup(title, text, ok)
        self.logic.deviceInfo = None
        self._startDeviceDetection(refresh=True)
        self._updateEnabled()

    def _refreshSetup(self):
        """Set up's progress line, its steps and the bar, from ``self._setup``."""
        setup = self._setup
        if setup is None:
            self.setupStepsLabel.setVisible(False)
            return
        self.setupStepsLabel.setText("<br>".join(_escape(line) for line in setup.stepsText()))
        self.setupStepsLabel.setVisible(True)
        if not setup.running:
            return
        text = setup.statusText()
        if not text:
            text = "Setting up... {}".format(setupsteps.formatClock(setup.elapsed()))
        if self._setupCancelled:
            text = "Cancelling..."
        self.runStatus.setText(text)
        fraction = setup.fraction()
        if fraction is None:
            # No measure for this step: a busy bar, never a made-up percentage.
            self.progressBar.setRange(0, 0)
        else:
            self.progressBar.setRange(0, 1000)
            self.progressBar.setValue(int(1000 * fraction))

    def _showSetupNote(self, text, kind):
        """The message that stays in the panel after Set up (until the next one)."""
        self.setupNote.setText(text)
        _tint(self.setupNote, kind)
        self.setupNote.setVisible(True)
        qt.QTimer.singleShot(0, lambda: self._keepInView(self.setupNote))

    def _notifySetup(self, title, text, ok):
        """Tell the user Set up is over even when the panel is not in view (D75): Slicer's
        status bar, a popup that does not block Slicer, and the taskbar or Dock. Never a
        modal dialog."""
        self._lastNotification = (title, text)
        mainWindow = None
        try:
            mainWindow = slicer.util.mainWindow()
        except Exception:
            pass
        try:
            slicer.util.showStatusMessage(text, SETUP_STATUS_MS)
        except Exception:
            pass
        try:
            if self._setupNotice is not None:
                self._setupNotice.close()
            box = qt.QMessageBox(mainWindow)
            box.setIcon(qt.QMessageBox.Information if ok else qt.QMessageBox.Warning)
            box.setWindowTitle(title)
            box.setText(text)
            box.setStandardButtons(qt.QMessageBox.Ok)
            box.setModal(False)
            box.setWindowModality(qt.Qt.NonModal)
            box.show()
            self._setupNotice = box
        except Exception:
            traceback.print_exc()
        try:
            if mainWindow is not None:
                qt.QApplication.alert(mainWindow, 0)
        except Exception:
            pass

    # -------------------------------------------------------------------- run

    def _buildRunSection(self):
        self.runButton = _primary(qt.QPushButton("Run"))
        self.runButton.setToolTip(
            "Downloads the model if needed, then segments the input on this computer.")
        self.runButton.clicked.connect(self.onRun)
        self.workLayout.addWidget(self.runButton)
        # Shown in Run's place while PyTorch or nnU-Net is missing (every first run):
        # one primary action, not three (#451 UX review).
        self.setupButton = _primary(qt.QPushButton("Set up"))
        self.setupButton.clicked.connect(self.onSetup)
        self.setupButton.setVisible(False)
        self.workLayout.addWidget(self.setupButton)

        row = qt.QHBoxLayout()
        self.progressBar = qt.QProgressBar()
        self.progressBar.setTextVisible(False)
        self.progressBar.setMaximumHeight(8)
        self.progressBar.setVisible(False)
        row.addWidget(self.progressBar, 1)
        self.cancelButton = _link(qt.QPushButton("Cancel"))
        self.cancelButton.clicked.connect(self.onCancel)
        self.cancelButton.setVisible(False)
        row.addWidget(self.cancelButton)
        self.workLayout.addLayout(row)
        #: D75: Set up's steps (done, running, left), shown while it runs and after.
        self.setupStepsLabel = _caption("")
        self.setupStepsLabel.setVisible(False)
        self.workLayout.addWidget(self.setupStepsLabel)
        #: D75: how Set up ended ("Setup finished in N min..."); stays until the next one.
        self.setupNote = qt.QLabel("")
        self.setupNote.setWordWrap(True)
        self.setupNote.setVisible(False)
        self.workLayout.addWidget(self.setupNote)

        statusRow = qt.QHBoxLayout()
        self.runStatus = _caption("")
        statusRow.addWidget(self.runStatus, 1)
        self.detailsButton = _link(qt.QPushButton("Details"))
        self.detailsButton.clicked.connect(self.onToggleDetails)
        statusRow.addWidget(self.detailsButton)
        self.workLayout.addLayout(statusRow)
        self.logView = qt.QPlainTextEdit()
        self.logView.setReadOnly(True)
        self.logView.setMaximumHeight(140)
        self.logView.setVisible(False)
        self.workLayout.addWidget(self.logView)

    def onToggleDetails(self):
        self._setDetailsVisible(not self.logView.visible)

    def _setDetailsVisible(self, on):
        self.logView.setVisible(bool(on))
        self.detailsButton.setText("Hide details" if on else "Details")

    def _busyWithWork(self):
        return (self._job is not None or self._installProcess is not None
                or self._installStandaloneJob is not None
                or any(busy for _job, _then, busy in self._bgJobs)
                or (self.logic is not None and self.logic.runner is not None))

    def _startBackground(self, fn, then, busy=True):
        """Run ``fn(job)`` (a network call) on a worker thread, then ``then(job)`` on
        the UI thread from the poll timer, so a slow or unreachable server never
        freezes Slicer (#451 UX review). ``busy`` disables the panel's actions
        meanwhile."""
        job = _Job(fn).start()
        self._bgJobs.append((job, then, busy))
        self.pollTimer.start()
        self._updateEnabled()
        return job

    def _pollBackground(self):
        """Finish the background jobs that are done. Returns whether any remain."""
        for entry in [e for e in self._bgJobs if e[0].done]:
            self._bgJobs.remove(entry)
            job, then, _busy = entry
            try:
                then(job)
            finally:
                self._updateEnabled()
        return bool(self._bgJobs)

    def onRun(self):
        entry = self._selectedEntry()
        volumeNode = self.volumeSelector.currentNode()
        if entry is None or volumeNode is None or self._busyWithWork():
            return
        reason = (self.logic.usableReason(entry) or self.logic.moduleBlockedReason()
                  or self.logic.pythonBlockedReason())
        if reason:
            slicer.util.errorDisplay(reason)
            return
        if not self._deviceReady():
            self._startDeviceDetection()
            self.runStatus.setText("Checking this computer first. Try again in a moment.")
            return
        missing = self.logic.missingForRun(entry.manifest)
        if missing:
            self._updateDevice()
            self.runStatus.setText(missing)
            self._updateEnabled()
            return
        # Every run starts from a fresh check of the files on disk, made on the worker
        # thread (#451 blocker 1): download if needed, else verify the cached copy.
        self._startDownload(entry, then=lambda cached: self._startRun(entry, volumeNode,
                                                                      cached),
                            forRun=True)

    def _startDownload(self, entry, then=None, forRun=False):
        logic = self.logic
        cachedAlready = logic.cache.isReady(entry.name, entry.version)

        def work(job):
            def progress(done, total):
                job.progress = (done, total)

            def stage(text):
                job.stage = text

            prepare = logic.prepareModel if forRun else logic.ensureModel
            return prepare(entry, progress=progress, cancelled=job.cancelled, stage=stage)

        job = _Job(work)
        job.cachedAlready = cachedAlready
        self._job = job.start()
        self._afterJob = then
        what = "{} {}".format(entry.manifest.displayTitle, entry.version)
        self._showProgress(("Checking " if cachedAlready else "Downloading ") + what)
        self.pollTimer.start()
        self._updateEnabled()

    def onDownload(self):
        entry = self._selectedEntry()
        if entry is None or self._busyWithWork():
            return
        reason = self.logic.usableReason(entry)
        if reason:
            slicer.util.errorDisplay(reason)
            return
        self._startDownload(entry)

    def _startRun(self, entry, volumeNode, cached):
        """Start the run from ``cached``, the result of the check just made."""
        try:
            chosen, note = self.logic.chooseDevice(self._deviceChoice(), cached.manifest,
                                                   detect=False)
            self.logView.clear()
            self.logic.startRun(volumeNode, cached, chosen)
        except Exception as exc:
            self._hideProgress()
            self.runStatus.setText("Could not start: {}".format(exc))
            self._updateEnabled()
            return
        self._runStartedAt = time.time()
        where = "the GPU" if chosen == "cuda" else "the CPU"
        self._showProgress("Running on {}{}".format(where, ". " + note if note and
                                                     chosen == "cpu" else ""))
        self.pollTimer.start()
        self._updateEnabled()

    def onCancel(self):
        if self._installStandaloneJob is not None or self._installProcess is not None:
            # D75: stop Set up; downloads resume and finished steps are kept.
            self._setupCancelled = True
            self.runStatus.setText("Cancelling...")
            if self._installStandaloneJob is not None:
                self._installStandaloneJob.cancel()
            elif self._installProcess is not None:
                self._installProcess.kill()
            return
        if self._job is not None:
            self._job.cancel()
            self.runStatus.setText("Cancelling...")
        elif self.logic.runner is not None:
            self.logic.cancelRun()
            self.runStatus.setText("Cancelling...")

    def _showProgress(self, text):
        self.progressBar.setRange(0, 0)
        self.progressBar.setVisible(True)
        self.cancelButton.setVisible(True)
        self.runStatus.setText(text)
        # At the panel's default height the status sits below the fold.
        qt.QTimer.singleShot(0, lambda: self._keepInView(self.runStatus))

    def _keepInView(self, widget):
        """Scroll Slicer's module panel so ``widget`` is visible."""
        parent = self.parent
        while parent is not None and not isinstance(parent, qt.QScrollArea):
            parent = parent.parentWidget()
        if parent is not None:
            try:
                parent.ensureWidgetVisible(widget)
            except Exception:
                pass

    def _hideProgress(self):
        self.progressBar.setVisible(False)
        self.cancelButton.setVisible(False)

    def _onPoll(self):
        """The one timer: device detection, the download, then the run."""
        active = False
        if self._deviceJob is not None:
            if self._deviceJob.done:
                self._deviceJob = None
                self._updateDevice()
                self._updateEnabled()
            else:
                active = True
        if self._bgJobs:
            active = self._pollBackground() or active
        if self._job is not None:
            active = self._pollDownload() or active
        if self.logic.runner is not None:
            active = self._pollRun() or active
        if self._setup is not None and self._setup.running:
            self._refreshSetup()
            active = True
        if not active:
            self.pollTimer.stop()

    def _pollDownload(self):
        job = self._job
        if not job.done:
            done, total = job.progress
            if total:
                self.progressBar.setRange(0, 1000)
                self.progressBar.setValue(int(1000.0 * done / max(1, total)))
                self.runStatus.setText("{} {} of {}".format(
                    job.stage or "Downloading", mf.formatSize(done), mf.formatSize(total)))
            elif job.stage == "Checking":
                self.progressBar.setRange(0, 0)
                self.runStatus.setText("Checking the model files...")
            return True
        self._job = None
        then, self._afterJob = self._afterJob, None
        self._refreshDownloaded()
        self._fillModelTable()
        if job.error is not None:
            self._hideProgress()
            error = job.error
            if getattr(error, "code", None) == "cancelled":
                self.runStatus.setText("Cancelled." if getattr(job, "cachedAlready", False)
                                       else "Download paused. Run again to continue.")
            elif isinstance(error, modelcache.CacheError):
                # Plain words in the panel; the file and checksum detail in Details.
                self.logView.appendPlainText(str(error))
                self.runStatus.setText(DAMAGED_CACHED_TEXT
                                       if getattr(job, "cachedAlready", False)
                                       else DAMAGED_TEXT)
            else:
                self.runStatus.setText("Download failed: {}".format(error))
            self._updateEnabled()
            return False
        if then is not None:
            then(job.result)
            return self.logic.runner is not None
        self._hideProgress()
        self.runStatus.setText("{} is downloaded and checked.".format(job.result.key))
        self._updateEnabled()
        return False

    def _pollRun(self):
        status = self.logic.pollRun()
        if status.log:
            text = status.log if isinstance(status.log, str) else "\n".join(status.log)
            if text != self.logView.toPlainText():
                self.logView.setPlainText(text)
        if not status.finished:
            if status.progress is not None:
                self.progressBar.setRange(0, 1000)
                self.progressBar.setValue(int(1000 * status.progress))
            if status.message:
                elapsed = int(time.time() - (self._runStartedAt or time.time()))
                self.runStatus.setText("{} ({}:{:02d})".format(
                    status.message, elapsed // 60, elapsed % 60))
            return True
        self._hideProgress()
        if status.state == "done":
            try:
                with _busy():
                    node = self.logic.finishRun()
                self._showResult(node)
                elapsed = int(time.time() - (self._runStartedAt or time.time()))
                self.runStatus.setText("Done in {}:{:02d}. Added {}.".format(
                    elapsed // 60, elapsed % 60, node.GetName()))
            except Exception as exc:
                traceback.print_exc()
                self.runStatus.setText("The result could not be loaded: {}".format(exc))
        elif status.state == "cancelled":
            self.logic.cleanupRun()
            self.runStatus.setText("Cancelled.")
        else:
            self.logic.cleanupRun()
            self.runStatus.setText("The run failed: {}".format(
                status.message or "see Details"))
            self._setDetailsVisible(True)
        self._updateEnabled()
        return False

    def _showResult(self, segmentationNode):
        """Show the new segmentation over its CT, in 2D and 3D."""
        volumeNode = self.volumeSelector.currentNode()
        try:
            if volumeNode is not None:
                slicer.util.setSliceViewerLayers(background=volumeNode, fit=False)
            segmentationNode.CreateClosedSurfaceRepresentation()
        except Exception:
            pass

    # ------------------------------------------------------ downloaded models

    def _buildDownloadedSection(self):
        box = ctk.ctkCollapsibleButton()
        box.text = "Downloaded models"
        box.collapsed = True
        self.downloadedBox = box
        layout = qt.QVBoxLayout(box)
        self.downloadedList = qt.QListWidget()
        self.downloadedList.setMaximumHeight(110)
        self.downloadedList.itemSelectionChanged.connect(self._updateEnabled)
        layout.addWidget(self.downloadedList)
        row = qt.QHBoxLayout()
        self.cacheLabel = _caption("")
        row.addWidget(self.cacheLabel, 1)
        self.downloadButton = _link(qt.QPushButton("Download selected model"))
        self.downloadButton.setToolTip("Download the model selected above without running it.")
        self.downloadButton.clicked.connect(self.onDownload)
        row.addWidget(self.downloadButton)
        self.deleteButton = qt.QPushButton("Delete")
        self.deleteButton.clicked.connect(self.onDeleteCached)
        row.addWidget(self.deleteButton)
        layout.addLayout(row)
        self.workLayout.addWidget(box)

    def _refreshDownloaded(self):
        self.downloadedList.clear()
        self._cachedModels = self.logic.cachedModels()
        total = 0
        for cached in self._cachedModels:
            total += cached.sizeBytes
            item = qt.QListWidgetItem("{} {}  ({})".format(
                cached.manifest.displayTitle, cached.version, mf.formatSize(cached.sizeBytes)))
            item.setToolTip(cached.path)
            self.downloadedList.addItem(item)
        self.downloadedBox.text = "Downloaded models ({})".format(len(self._cachedModels)) \
            if self._cachedModels else "Downloaded models"
        self.cacheLabel.setText("{} in {}".format(mf.formatSize(total), self.logic.cache.root)
                                if self._cachedModels else "None yet.")
        self.cacheLabel.setToolTip(self.logic.cache.root)

    def onDeleteCached(self):
        row = int(self.downloadedList.currentRow)
        if row < 0 or row >= len(self._cachedModels) or self._busyWithWork():
            return
        cached = self._cachedModels[row]
        if not slicer.util.confirmYesNoDisplay("Delete {} {} from this computer?".format(
                cached.manifest.displayTitle, cached.version)):
            return
        try:
            self.logic.deleteModel(cached.name, cached.version)
        except Exception as exc:
            slicer.util.errorDisplay(str(exc))
        self._refreshDownloaded()
        self._fillModelTable()

    # ----------------------------------------------------------------- footer

    def _buildFooter(self):
        row = qt.QHBoxLayout()
        self.versionLabel = _caption("Inference Engine {}".format(__version__))
        row.addWidget(self.versionLabel, 1)
        self.checkUpdateButton = _link(qt.QPushButton("Check for updates"))
        self.checkUpdateButton.clicked.connect(self.onCheckForUpdates)
        row.addWidget(self.checkUpdateButton)
        self.layout.addLayout(row)

    # ---------------------------------------------------------------- enabled

    def _updateEnabled(self):
        if self.logic is None:
            return
        busy = self._busyWithWork()
        loggedIn = self.logic.loggedIn
        access = loggedIn and self.logic.hasAccess
        entry = self._selectedEntry()
        usable = entry is not None and not self.logic.usableReason(entry)
        blocked = bool(self.logic.moduleBlockedReason()) if access else False
        blocked = blocked or bool(self.logic.pythonBlockedReason())
        self.loginButton.setEnabled(not busy)
        self.httpConfirmButton.setEnabled(not busy)
        self.workArea.setVisible(access)
        self.modelTable.setEnabled(access and not busy)
        self.refreshButton.setEnabled(access and not busy)
        self.showOlderCheck.setEnabled(access and not busy)
        self.volumeSelector.setEnabled(not busy)
        self.deviceCombo.setEnabled(not busy)
        hasVolume = self.volumeSelector.currentNode() is not None
        needsSetup = (access and entry is not None and not stubRunnerOn()
                      and bool(self._setupPlans))
        self.setupButton.setVisible(needsSetup)
        self.setupButton.setEnabled(not busy)
        self.removePythonButton.setVisible(access and self.logic.usesStandalone()
                                           and self.logic.hasStandalone())
        self.removePythonButton.setEnabled(not busy)
        self.runButton.setVisible(not needsSetup)
        self.runButton.setEnabled(access and usable and hasVolume and not busy and not blocked
                                  and runner is not None and self._deviceReady())
        ready = entry is not None and self.logic.cache.isReady(entry.name, entry.version)
        self.downloadButton.setEnabled(access and usable and not busy and not ready)
        self.deleteButton.setEnabled(not busy and int(self.downloadedList.currentRow) >= 0)
        self.logoutButton.setEnabled(not busy)
        self.forgetButton.setEnabled(not busy)


# =============================================================================
#  Look
# =============================================================================


def _defaultInputVolume():
    """The selection's active volume, else the red slice's background, else the only
    scalar volume in the scene, else None."""
    candidates = []
    try:
        selection = slicer.app.applicationLogic().GetSelectionNode()
        candidates.append(selection.GetActiveVolumeID() if selection else None)
    except Exception:
        pass
    try:
        red = slicer.app.layoutManager().sliceWidget("Red")
        candidates.append(red.sliceLogic().GetSliceCompositeNode().GetBackgroundVolumeID())
    except Exception:
        pass
    for volumeId in candidates:
        node = slicer.mrmlScene.GetNodeByID(volumeId) if volumeId else None
        if node is not None and not node.IsA("vtkMRMLLabelMapVolumeNode"):
            return node
    volumes = [n for n in slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode")
               if not n.IsA("vtkMRMLLabelMapVolumeNode")]
    return volumes[0] if len(volumes) == 1 else None


def _escape(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _progressInto(bar):
    def progress(done, total):
        bar.setMaximum(max(1, total))
        bar.setValue(done)
        slicer.app.processEvents()
    return progress


_THEMES = {
    "dark": {"muted": "#9aa3ad", "accent": "#4c9be8", "accentHover": "#63aaf0",
             "accentText": "#10171f", "warn": "#e8a24c", "ok": "#5fb878",
             "line": "#4a515b"},
    "light": {"muted": "#5a5f66", "accent": "#1a6fb5", "accentHover": "#2280cd",
              "accentText": "#ffffff", "warn": "#8a3b00", "ok": "#1d7a3a",
              "line": "#d4d8dd"},
    "unknown": {"muted": "#808a94", "accent": "#2f8fd8", "accentHover": "#46a0e4",
                "accentText": "#ffffff", "warn": "#c07000", "ok": "#2f9152",
                "line": "#808a94"},
}


def _themeColours():
    try:
        window = qt.QApplication.palette().color(qt.QPalette.Window)
        return _THEMES["dark" if window.lightness() < 128 else "light"]
    except Exception:  # pragma: no cover
        return _THEMES["unknown"]


def _muted(label):
    label.setStyleSheet("QLabel { color: %s; }" % _themeColours()["muted"])
    return label


def _tint(label, kind):
    label.setStyleSheet("QLabel { color: %s; }" % _themeColours()[kind])
    return label


def _caption(text):
    label = qt.QLabel(text)
    label.setWordWrap(True)
    return _muted(label)


def _heading(text):
    label = qt.QLabel(text)
    label.setStyleSheet("QLabel { font-weight: bold; padding-top: 4px; }")
    return label


def _primary(button):
    """The one action a section exists for."""
    button.setStyleSheet(
        "QPushButton {"
        " background-color: %(accent)s; color: %(accentText)s; border: none;"
        " border-radius: 4px; padding: 7px 14px; font-weight: bold; }"
        "QPushButton:hover { background-color: %(accentHover)s; }"
        "QPushButton:disabled {"
        " background-color: transparent; color: %(muted)s;"
        " border: 1px solid %(line)s; font-weight: normal; }" % _themeColours())
    return button


def _link(button):
    """A rarely-wanted action: reads as text, behaves as a button."""
    button.setFlat(True)
    button.setStyleSheet(
        "QPushButton { border: none; padding: 2px 6px; color: %s; }"
        "QPushButton:hover { text-decoration: underline; }"
        "QPushButton:disabled { color: %s; }"
        % (_themeColours()["accent"], _themeColours()["muted"]))
    return button


class _busy:
    """Wait cursor for the duration of a block, restored even on an exception."""

    def __enter__(self):
        qt.QApplication.setOverrideCursor(qt.Qt.WaitCursor)
        return self

    def __exit__(self, *exc):
        qt.QApplication.restoreOverrideCursor()
        return False


class InferenceEngineTest(ScriptedLoadableModuleWidget):
    """Placeholder for Slicer's test machinery. The tests are
    ``tests/test_inference_*.py`` (pytest) and ``tests/slicer_selftest_inference.py``
    (inside Slicer)."""

    def runTest(self):
        slicer.util.infoDisplay(
            "Inference Engine's tests run outside this panel:\n"
            "    pytest tests/test_inference_*.py\n"
            "    Slicer --python-script tests/slicer_selftest_inference.py")
