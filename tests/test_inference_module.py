"""Static checks on the Inference Engine Slicer module (#446), as
``test_segqueue14_module.py`` does for SegQueue14.

``InferenceEngine.py`` imports Qt, VTK and Slicer, so it is parsed, not imported.
"""

import ast
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
FOLDER = REPO / "slicer" / "InferenceEngine"
MODULE = FOLDER / "InferenceEngine.py"
if str(FOLDER) not in sys.path:
    sys.path.insert(0, str(FOLDER))

INHERITED = {"parent", "layout", "developerMode"}


def _source():
    return MODULE.read_text(encoding="utf-8")


def _tree():
    return ast.parse(_source())


def _classes():
    return [n for n in ast.walk(_tree()) if isinstance(n, ast.ClassDef)]


def _class(name):
    return next(c for c in _classes() if c.name == name)


def _methods(name):
    return {n.name: n for n in _class(name).body if isinstance(n, ast.FunctionDef)}


def _self_attributes(classdef):
    defined, used = set(), {}
    for node in ast.walk(classdef):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defined.add(node.name)
        if (isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name) and node.value.id == "self"):
            if isinstance(node.ctx, ast.Store):
                defined.add(node.attr)
            elif isinstance(node.ctx, ast.Load):
                used.setdefault(node.attr, node.lineno)
    # Tuple targets: ``a, self.b = ...``.
    for node in ast.walk(classdef):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                for sub in ast.walk(target):
                    if (isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name)
                            and sub.value.id == "self"):
                        defined.add(sub.attr)
    return defined, used


def _module_names(tree):
    import builtins

    names = set(dir(builtins)) | {"__file__", "__doc__", "__name__"}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Name):
                        names.add(sub.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add((alias.asname or alias.name).split(".")[0])
    return names


# ------------------------------------------------------------------ structure


def test_the_module_parses_and_is_version_0_4_0():
    tree = _tree()
    versions = [n.value.value for n in tree.body if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "__version__" for t in n.targets)]
    assert versions == ["0.4.0"]


def test_its_title_is_inference_engine():
    assert 'self.parent.title = "Inference Engine"' in _source()


@pytest.mark.parametrize("classdef", _classes(), ids=lambda c: c.name)
def test_every_self_attribute_the_class_reads_is_one_it_defines(classdef):
    defined, used = _self_attributes(classdef)
    missing = {n: ln for n, ln in used.items() if n not in defined and n not in INHERITED}
    assert not missing, "{} reads attributes it never defines: {}".format(
        classdef.name, ", ".join("self.{} (line {})".format(n, ln)
                                 for n, ln in sorted(missing.items())))


def test_every_widget_signal_is_connected_to_something_that_exists():
    widget = _class("InferenceEngineWidget")
    defined, _ = _self_attributes(widget)
    handlers = []
    for node in ast.walk(widget):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "connect"):
            continue
        for arg in node.args:
            for inner in ast.walk(arg):
                if (isinstance(inner, ast.Attribute) and isinstance(inner.value, ast.Name)
                        and inner.value.id == "self"):
                    handlers.append((inner.attr, inner.lineno))
    assert handlers
    dead = [(n, ln) for n, ln in handlers if n not in defined]
    assert not dead, "signals wired to nothing: {}".format(dead)


def test_every_module_level_name_it_uses_exists():
    tree = _tree()
    known = _module_names(tree)
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
        funcs += [n for n in cls.body if isinstance(n, ast.FunctionDef)]
    for func in funcs:
        local = set()
        for node in ast.walk(func):
            if isinstance(node, (ast.FunctionDef, ast.Lambda)):
                a = node.args
                for arg in a.args + a.kwonlyargs + ([a.vararg] if a.vararg else []) + \
                        ([a.kwarg] if a.kwarg else []):
                    local.add(arg.arg)
                if isinstance(node, ast.FunctionDef):
                    local.add(node.name)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                local.add(node.id)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                local.add(node.name)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    local.add((alias.asname or alias.name).split(".")[0])
        for node in ast.walk(func):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                assert node.id in known or node.id in local, (
                    "{} uses undefined name {!r} (line {})".format(
                        func.name, node.id, node.lineno))


def test_the_logic_exposes_what_the_self_test_calls():
    methods = _methods("InferenceEngineLogic")
    expected = {
        "connect": ["self", "server", "user", "pw"],
        "refreshModels": ["self", "showOlder"],
        "ensureModel": ["self", "entry"],
        "startRun": ["self", "volumeNode", "cached", "device"],
        "loadResult": ["self", "labelPath", "manifest"],
    }
    for name, args in expected.items():
        assert name in methods, name
        actual = [a.arg for a in methods[name].args.args]
        assert actual[:len(args)] == args, (name, actual)
    for name in ("pollRun", "cancelRun", "finishRun", "runToCompletion", "chooseDevice",
                 "connectWithApiKey", "disconnect", "cachedModels", "deleteModel",
                 "usableReason", "moduleBlockedReason"):
        assert name in methods, name


def test_it_uses_its_own_library_only():
    source = _source()
    assert "from InferenceEngineLib" in source
    assert not re.search(r"^\s*(from|import) (SegQueue14Lib|SegQueueLib|segqueue)", source, re.M)


def test_every_settings_key_is_its_own():
    keys = re.findall(r'_SETTING_\w+ = "([^"]+)"', _source())
    assert keys and all(k.startswith("InferenceEngine/") for k in keys)
    from InferenceEngineLib import savedlogin

    assert all(k.startswith("InferenceEngine/") for k in savedlogin.SAVED_LOGIN_KEYS)


def test_the_default_server_is_janus():
    from InferenceEngineLib import client

    assert client.DEFAULT_SERVER_URL == "https://janus.bradensbay.com"
    build = ast.get_source_segment(_source(),
                                   _methods("InferenceEngineWidget")["_buildAccountSection"])
    assert "slicer.util.settingsValue(_SETTING_SERVER, DEFAULT_SERVER_URL)" in build


def test_the_branding_assets_ship_with_it():
    icons = FOLDER / "Resources" / "Icons"
    for name in ("InferenceEngine.png", "wordmark-light.png", "wordmark-dark.png"):
        assert (icons / name).is_file(), name
    source = _source()
    assert "_applyPanelBranding" in source and "_restorePanelBranding" in source
    assert "Bradensbay" in source


def test_a_non_member_sees_a_plain_no_access_message():
    source = _source()
    assert 'NO_ACCESS_TEXT = "You don\'t have access to models."' in source
    assert "self.noAccessLabel.setVisible(not self.logic.hasAccess)" in source


def test_show_older_models_and_the_device_choices():
    source = _source()
    assert 'qt.QCheckBox("Show older models")' in source
    assert 'DEVICE_CHOICES = (("Auto", "auto"), ("NVIDIA GPU", "cuda"), ("CPU", "cpu"))' \
        in source


def test_the_run_is_polled_and_never_blocks_the_panel():
    widget = _methods("InferenceEngineWidget")
    run = ast.unparse(widget["_startRun"]) if hasattr(ast, "unparse") else ""
    if run:
        assert "self.pollTimer.start()" in run
        assert ".wait(" not in run
    assert "qt.QTimer()" in _source()


def _segment(cls, name):
    return ast.get_source_segment(_source(), _methods(cls)[name])


def test_every_run_starts_from_a_check_made_on_the_worker_thread():
    """#451 blocker 1: Run verifies the cached model (sha256 of every file, the exact file
    set and the pickle scan) in a _Job, and starts only from what that check returned."""
    onRun = _segment("InferenceEngineWidget", "onRun")
    assert "forRun=True" in onRun and "cache.load" not in onRun
    assert "isReady" not in onRun  # no shortcut past the check for a cached model
    download = _segment("InferenceEngineWidget", "_startDownload")
    assert "logic.prepareModel if forRun" in download and "_Job(work)" in download
    startRun = _segment("InferenceEngineWidget", "_startRun")
    assert "cache.load" not in startRun and "cached=None" not in startRun
    prepare = _segment("InferenceEngineLogic", "prepareModel")
    assert "self.verifyModel(" in prepare and "if not cached.verified" in prepare
    assert "self.cache.verify(" in _segment("InferenceEngineLogic", "verifyModel")
    logicStart = _segment("InferenceEngineLogic", "startRun")
    assert 'getattr(cached, "verified", False)' in logicStart
    assert "cached.verified = False" in logicStart
    assert logicStart.index("verified\", False)") < logicStart.index("job.start(")
    assert "self.verifyModel(" in _segment("InferenceEngineLogic", "runToCompletion")


def test_device_detection_never_runs_on_the_ui_thread():
    """#451 review item 6: nothing in the panel calls detectDevice() but the _Job."""
    for name, method in _methods("InferenceEngineWidget").items():
        text = ast.get_source_segment(_source(), method)
        if "detectDevice(" not in text:
            continue
        assert name == "_startDeviceDetection", name
        assert "_Job(lambda job: self.logic.detectDevice(refresh=True))" in text
    for name in ("onRun", "_startRun", "_updateDevice"):
        text = _segment("InferenceEngineWidget", name)
        if "chooseDevice(" in text:
            assert "detect=False" in text, name
    missing = _segment("InferenceEngineLogic", "missingForRun")
    assert "detectDevice(" not in missing and "self.deviceInfo" in missing
    assert "self._deviceReady()" in _segment("InferenceEngineWidget", "_updateEnabled")


def test_login_refresh_forget_and_the_update_check_never_block_the_ui_thread():
    """#451 UX review item 1: every network call of the panel but the model download
    (already a _Job) and the update install runs through _startBackground."""
    for name in ("onLogin", "_autoLogin", "onRefreshModels", "onForgetMe",
                 "_checkForUpdateQuietly", "onCheckForUpdates"):
        text = _segment("InferenceEngineWidget", name)
        assert "_busy()" not in text, name
        assert "self._startBackground(" in text, name
    login = _segment("InferenceEngineWidget", "onLogin")
    assert "RecordedSettings()" in login and "recorded.applyTo(self._settings())" in login
    background = _segment("InferenceEngineWidget", "_startBackground")
    assert "_Job(fn).start()" in background and "self.pollTimer.start()" in background
    assert "self._pollBackground()" in _segment("InferenceEngineWidget", "_onPoll")
    assert "self._bgJobs" in _segment("InferenceEngineWidget", "_busyWithWork")


def test_a_logged_out_or_no_access_panel_shows_only_what_applies():
    enabled = _segment("InferenceEngineWidget", "_updateEnabled")
    assert "self.workArea.setVisible(access)" in enabled
    for name in ("_buildModelSection", "_buildInputSection", "_buildDeviceSection",
                 "_buildRunSection", "_buildDownloadedSection"):
        assert "self.layout." not in _segment("InferenceEngineWidget", name), name


def test_one_primary_action_while_pytorch_or_nnunet_is_missing():
    source = _source()
    assert 'qt.QPushButton("Install PyTorch")' not in source
    assert '_primary(qt.QPushButton("Set up"))' in source
    enabled = _segment("InferenceEngineWidget", "_updateEnabled")
    assert "self.setupButton.setVisible(needsSetup)" in enabled
    assert "self.runButton.setVisible(not needsSetup)" in enabled


def test_the_login_form_has_no_placeholders_and_enter_moves_to_password():
    account = _segment("InferenceEngineWidget", "_buildAccountSection")
    assert "setPlaceholderText" not in account
    assert "self.userEdit.returnPressed.connect(self.onUsernameReturn)" in account
    assert "self.passwordEdit.setFocus()" in _segment("InferenceEngineWidget",
                                                       "onUsernameReturn")


def test_a_damaged_model_is_explained_plainly_with_the_detail_in_details():
    poll = _segment("InferenceEngineWidget", "_pollDownload")
    assert "modelcache.CacheError" in poll and "self.logView.appendPlainText(str(error))" in poll
    assert "DAMAGED_TEXT" in poll and "DAMAGED_CACHED_TEXT" in poll


def test_pip_installs_run_in_a_qprocess():
    source = _source()
    assert "qt.QProcess()" in source and "plan.commandLines(" in source
    install = ast.get_source_segment(_source(), _methods("InferenceEngineWidget")["_runPipPlans"])
    assert 'plan.kind == "pytorchutils"' in install


def test_the_ct_is_written_locally_and_nothing_is_uploaded():
    source = _source()
    assert "vtkMRMLVolumeArchetypeStorageNode" in source
    for word in ("files=", "requests.", ".post("):
        assert word not in source, word
    identifiers = {n.id for n in ast.walk(_tree()) if isinstance(n, ast.Name)} | \
        {n.attr for n in ast.walk(_tree()) if isinstance(n, ast.Attribute)} | \
        {n.name for n in ast.walk(_tree()) if isinstance(n, ast.FunctionDef)}
    assert not [i for i in identifiers if "upload" in i.lower()]


def test_a_readme_exists_and_covers_the_topics():
    readme = (FOLDER / "README.md").read_text(encoding="utf-8")
    for topic in ("## Install", "## Log in", "## Pick a model", "## CPU or GPU",
                  "## Troubleshooting"):
        assert topic in readme, topic


# ---------------------------------------------------------- text rules (#446)


def _files():
    return sorted(p for p in FOLDER.rglob("*")
                  if p.is_file() and "__pycache__" not in p.parts
                  and p.suffix.lower() in (".py", ".md", ".txt", ".json", ".ui", ".cmake",
                                           ".html", ".css"))


def test_no_em_dash_anywhere_in_the_module():
    """#446: no em dash in any text the module shows. Wider than that on purpose:
    no em dash (or its HTML entity) in any text file under slicer/InferenceEngine,
    docstrings, comments and README included, so none can slip into the panel."""
    files = _files()
    assert MODULE in files and len(files) > 5
    found = []
    for path in files:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "\u2014" in line or "&mdash;" in line or "&#8212;" in line:
                found.append("{}:{}".format(path.relative_to(REPO), number))
    assert found == []


def test_no_en_dash_in_the_panel_text():
    found = ["{}:{}".format(p.name, n)
             for p in _files() if p.suffix == ".py"
             for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
             if "\u2013" in line]
    assert found == []


@pytest.mark.parametrize("path", [p for p in sorted(FOLDER.rglob("*.py"))
                                  if "__pycache__" not in p.parts],
                         ids=lambda p: p.name)
def test_every_python_file_is_python_3_9(path):
    """Slicer 5.8 bundles Python 3.9."""
    source = path.read_text(encoding="utf-8")
    ast.parse(source, filename=str(path), feature_version=(3, 9))
    tree = ast.parse(source)
    for node in ast.walk(tree):
        # ``X | None`` in an annotation is evaluated at definition time on 3.9.
        annotation = getattr(node, "annotation", None) or getattr(node, "returns", None)
        if annotation is not None:
            for sub in ast.walk(annotation):
                assert not (isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.BitOr)), (
                    "{}:{} uses X | Y in an annotation".format(path.name, node.lineno))


def test_a_slicer_that_cannot_run_models_is_refused_plainly_and_offered_no_set_up():
    """D68 (#461), D74 (#476): where this Slicer cannot run models at all (no module Python
    for this computer, or ``standalone.py`` did not load: then D68's
    ``device.pythonTooOldReason()``) the panel says so where the device line is, offers no
    Set up, and Run stays off; the self-test's stub runner is exempt."""
    reason = _segment("InferenceEngineLogic", "pythonBlockedReason")
    assert "stubRunnerOn()" in reason and "device.pythonTooOldReason()" in reason
    update = _segment("InferenceEngineWidget", "_updateDevice")
    tooOld = update.index("self.logic.pythonBlockedReason()")
    assert tooOld < update.index("if info is None")
    assert update.index("self._setupPlans = []", tooOld) < update.index("return", tooOld)
    assert update.index("self.deviceNote.setText(", tooOld) < update.index("return", tooOld)
    assert "self.logic.pythonBlockedReason()" in _segment("InferenceEngineWidget",
                                                         "_updateEnabled")
    assert "self.logic.pythonBlockedReason()" in _segment("InferenceEngineWidget", "onRun")
    assert "self.pythonBlockedReason()" in _segment("InferenceEngineLogic", "missingForRun")
    detect = _segment("InferenceEngineWidget", "_startDeviceDetection")
    assert detect.index("pythonBlockedReason()") < detect.index("_Job(")


# ------------------------------------------------- D74: the module's own Python


def test_on_slicer_58_models_run_in_the_modules_own_python():
    """D74 (#476): below Python 3.10 Set up installs the module's Python first, torch is
    probed in it, pip and the worker run with it and its cleaned environment."""
    logic = "InferenceEngineLogic"
    plans = _segment(logic, "installPlans")
    assert plans.index("device.standaloneInstallPlan(") < plans.index("device.torchInstallPlan(")
    assert "usePyTorchUtils=False if own" in plans
    detect = _segment(logic, "detectDevice")
    assert "probeTorch=bool(python)" in detect and "env=self.workerEnv()" in detect
    start = _segment(logic, "startRun")
    assert "pythonExe=python, isolatedPython=isolated" in start and "not job.stub" in start
    assert "self.standaloneMissing()" in _segment(logic, "missingForRun")
    assert "standalone.wanted()" in _segment(logic, "usesStandalone")
    blocked = _segment(logic, "pythonBlockedReason")
    assert blocked.index("standalone.intelMac()") < blocked.index("standalone.wanted()")
    assert "standalone.INTEL_MAC_TEXT" in blocked
    assert "standalone.remove(self.pythonRoot)" in _segment(logic, "removeStandalone")
    widget = "InferenceEngineWidget"
    run = _segment(widget, "_runInstall")
    assert 'plan.kind == "standalone"' in run and "self._installStandaloneThen(" in run
    # Installing it is a download and an unpack: off the UI thread.
    assert "self._startBackground(work, then)" in _segment(widget, "_installStandaloneThen")
    pip = _segment(widget, "_runPipPlans")
    assert "self.logic.workerPython()" in pip and "self.logic.workerEnv()" in pip
    assert "setProcessEnvironment" in _segment(widget, "_nextInstallCommand")
    assert "self.logic.standaloneFailure()" in _segment(widget, "_updateDevice")
    assert "self.removePythonButton.setVisible(" in _segment(widget, "_updateEnabled")
    assert "confirmOkCancelDisplay" in _segment(widget, "onRemovePython")


# ------------------------------------------------- D75: Set up's steps and finish


def test_set_up_shows_steps_time_left_and_says_when_it_is_done():
    """D75 (#485): Set up runs as named steps with the time left, and when it ends the
    status bar, a popup that does not block Slicer and a message that stays in the panel
    say so; failures name the step and the fix; Cancel works and says what is kept."""
    widget = "InferenceEngineWidget"
    run = _segment(widget, "_runInstall")
    assert "setupsteps.SetupProgress(" in run and "setupsteps.PipOutput(" in run
    assert "confirm and not slicer.util.confirmOkCancelDisplay(" in run
    assert "self.cancelButton.setVisible(False)" not in run  # Cancel stays offered
    finished = _segment(widget, "_installFinished")
    for word in ("setup.finishedText()", "setup.cancelledText()", "setup.failedText(",
                 "self._showSetupNote(", "self._notifySetup(", "SETUP_PIP_FIX"):
        assert word in finished, word
    notify = _segment(widget, "_notifySetup")
    assert "slicer.util.showStatusMessage(" in notify
    assert "box.setModal(False)" in notify and "box.show()" in notify
    assert ".exec_()" not in notify and "Display(" not in notify  # nothing modal
    refresh = _segment(widget, "_refreshSetup")
    assert "setup.fraction()" in refresh and "self.progressBar.setRange(0, 0)" in refresh
    cancel = _segment(widget, "onCancel")
    assert "self._installStandaloneJob.cancel()" in cancel
    assert "self._installProcess.kill()" in cancel
    assert "self._refreshSetup()" in _segment(widget, "_onPoll")
    assert "self._pipOutput.feed(" in _segment(widget, "_onInstallOutput")
    pip = _segment(widget, "_runPipPlans")
    assert "rawProgress=" in pip and "device.pipHasRawProgress(" in pip
    assert "self._setup.start(key)" in _segment(widget, "_nextInstallCommand")
    own = _segment(widget, "_installStandaloneThen")
    assert "cancelled=job.cancelled" in own and "stage=setup.start" in own
    assert "self._expectedText(" in _segment(widget, "_setupDescription")
    assert "self.setupButton.setText(" in _segment(widget, "_updateDevice")
    assert "except standalone.Cancelled:" in _segment("InferenceEngineLogic",
                                                      "installStandalone")
