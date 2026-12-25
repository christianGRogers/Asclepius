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


def test_the_module_parses_and_is_version_0_1_0():
    tree = _tree()
    versions = [n.value.value for n in tree.body if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "__version__" for t in n.targets)]
    assert versions == ["0.1.0"]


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


def test_pip_installs_run_in_a_qprocess():
    source = _source()
    assert "qt.QProcess()" in source and "plan.commandLines(" in source
    install = ast.get_source_segment(_source(), _methods("InferenceEngineWidget")["_runInstall"])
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
