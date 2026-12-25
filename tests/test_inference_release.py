"""Packaging and release of the Inference Engine module (#446).

The archives ``slicer/build-extension-inference.py`` builds, laid out as
SegQueue's are (a cross-platform zip for every OS and the update button, a
macOS zip with one tree per Slicer revision for Install from file on a Mac),
the release workflow that publishes them only on a version bump on main, and the
in-Slicer self-test jobs in slicer-selftest.yml (Linux, macOS 15, macOS Intel).
"""

import ast
import importlib.util
import os
import shutil
import zipfile
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
BUILD = REPO / "slicer" / "build-extension-inference.py"
MODULE_DIR = REPO / "slicer" / "InferenceEngine"
WORKFLOWS = REPO / ".github" / "workflows"
RELEASE = WORKFLOWS / "inference-release.yml"
SELFTEST = WORKFLOWS / "slicer-selftest.yml"
SELFTEST_SCRIPT = REPO / "tests" / "slicer_selftest_inference.py"
SLICER = "5.8"
SCRIPTED = "InferenceEngine/lib/Slicer-5.8/qt-scripted-modules/"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def build():
    return _load("build_inference", BUILD)


@pytest.fixture
def fake_module(tmp_path, build, monkeypatch):
    """A module tree with every required file (the real updater), plus build leftovers."""
    root = tmp_path / "InferenceEngine"
    for rel in build.REQUIRED:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# " + rel + "\n")
    (root / "InferenceEngine.py").write_text('__version__ = "0.3.1"\n')
    shutil.copy(MODULE_DIR / "InferenceEngineLib" / "updater.py",
                root / "InferenceEngineLib" / "updater.py")
    (root / "InferenceEngineLib" / "__pycache__").mkdir()
    (root / "InferenceEngineLib" / "__pycache__" / "client.cpython-39.pyc").write_bytes(b"x")
    (root / "InferenceEngineLib" / "client.py.orig").write_text("x")
    monkeypatch.setattr(build, "MODULE_DIR", str(root))
    return root


def _names(path):
    with zipfile.ZipFile(path) as archive:
        return set(archive.namelist())


# ---------------------------------------------------------------- packaging

def test_the_cross_platform_archive_layout(fake_module, build, tmp_path):
    out = tmp_path / "dist"
    out.mkdir()
    archive, version, _ = build.build(str(out))
    assert version == "0.3.1"
    assert os.path.basename(archive) == "InferenceEngine-0.3.1-Slicer-5.8.zip"
    names = _names(archive)
    for rel in build.REQUIRED:
        assert SCRIPTED + rel in names, rel
    assert "InferenceEngine/share/Slicer-5.8/InferenceEngine.s4ext" in names
    assert all(n.startswith("InferenceEngine/") for n in names)
    assert not any("__pycache__" in n or n.endswith((".pyc", ".orig")) for n in names)
    assert not (out / "_staging-inference").exists()
    with zipfile.ZipFile(archive) as zf:
        s4ext = zf.read("InferenceEngine/share/Slicer-5.8/InferenceEngine.s4ext").decode()
    assert "category Segmentation" in s4ext and "\u2014" not in s4ext


def test_the_macos_archive_has_the_same_tree_under_every_revision(fake_module, build, tmp_path):
    out = tmp_path / "dist"
    out.mkdir()
    archive, _, _ = build.build(str(out))
    macos, _, _ = build.buildMacos(str(out))
    assert os.path.basename(macos) == "InferenceEngine-0.3.1-Slicer-5.8-macOS.zip"
    generic = {n[len("InferenceEngine/"):] for n in _names(archive)}
    macNames = _names(macos)
    revisions = build.MACOS_REVISIONS[SLICER]
    assert revisions
    for revision in revisions:
        prefix = "InferenceEngine/Slicer.app/Contents/Extensions-{}/InferenceEngine/".format(
            revision)
        assert build.macosBundlePrefix(revision) == prefix
        assert {n[len(prefix):] for n in macNames if n.startswith(prefix)} == generic
    assert len(macNames) == len(generic) * len(revisions)


def test_check_accepts_what_build_makes(fake_module, build, tmp_path):
    out = tmp_path / "dist"
    out.mkdir()
    build.build(str(out))
    build.buildMacos(str(out))
    lines = build.check(str(out))
    assert "accepted by the updater" in lines[0]
    assert "macOS Slicer revisions" in lines[1]
    assert build.main(["--check", str(out)]) == 0


def test_check_refuses_a_missing_file(fake_module, build, tmp_path):
    (fake_module / "InferenceEngineLib" / "modelcache.py").unlink()
    out = tmp_path / "dist"
    out.mkdir()
    build.build(str(out))
    build.buildMacos(str(out))
    with pytest.raises(SystemExit, match="modelcache.py"):
        build.check(str(out))


def test_check_refuses_a_macos_archive_that_differs(fake_module, build, tmp_path):
    out = tmp_path / "dist"
    out.mkdir()
    build.build(str(out))
    build.buildMacos(str(out), revisions=build.MACOS_REVISIONS[SLICER][:1])
    with pytest.raises(SystemExit, match="differs"):
        build.check(str(out))


def test_check_wants_exactly_two_archives(fake_module, build, tmp_path):
    out = tmp_path / "dist"
    out.mkdir()
    build.build(str(out))
    with pytest.raises(SystemExit, match="expected one archive and one macOS archive"):
        build.check(str(out))


def test_macos_revisions_are_segqueues(build):
    build14 = _load("build14", REPO / "slicer" / "build-extension14.py")
    assert build.MACOS_REVISIONS == build14.MACOS_REVISIONS
    with pytest.raises(SystemExit, match="MACOS_REVISIONS"):
        build.buildMacos(os.devnull, slicerVersion="4.0")


def test_print_version(build, fake_module, capsys):
    assert build.main(["--print-version"]) == 0
    assert capsys.readouterr().out.strip() == "0.3.1"


def test_the_real_module_builds_and_checks(build, tmp_path):
    """The real tree, exactly as the release workflow builds and checks it."""
    out = tmp_path / "dist"
    assert build.main(["--out", str(out)]) == 0
    lines = build.check(str(out))
    version = build.moduleVersion()
    assert "InferenceEngine-{}-Slicer-5.8.zip".format(version) in lines[0]
    names = _names(out / "InferenceEngine-{}-Slicer-5.8.zip".format(version))
    assert not any("__pycache__" in n for n in names)


def test_build_script_is_clean():
    text = BUILD.read_text(encoding="utf-8")
    assert "\u2014" not in text


# ------------------------------------------------------- release workflow

def _workflow(path):
    data = yaml.safe_load(path.read_text())
    # PyYAML reads the bare key `on` as True.
    return data, data.get("on", data.get(True))


def test_release_triggers():
    _data, on = _workflow(RELEASE)
    assert on["push"]["branches"] == ["main"]
    for trigger in ("push", "pull_request"):
        paths = on[trigger]["paths"]
        for needed in ("slicer/InferenceEngine/**", "slicer/build-extension-inference.py",
                       "tests/test_inference_*.py", ".github/workflows/inference-release.yml"):
            assert needed in paths, (trigger, needed)
    assert "workflow_dispatch" in on


def _steps(data, job="release"):
    return {s.get("name", s.get("uses")): s for s in data["jobs"][job]["steps"]}


def test_release_publishes_only_on_a_version_bump_pushed_to_main():
    data, _on = _workflow(RELEASE)
    # Only the publish job gets a write token; the branch's code runs read-only.
    assert data["permissions"] == {"contents": "read"}
    assert "permissions" not in data["jobs"]["release"]
    job = data["jobs"]["publish"]
    assert job["permissions"] == {"contents": "write"}
    assert job["needs"] == "release"
    condition = job["if"]
    assert "needs.release.outputs.exists == 'false'" in condition
    assert "github.event_name == 'push'" in condition
    assert "github.ref == 'refs/heads/main'" in condition
    publishSteps = _steps(data, "publish")
    assert not any("checkout" in str(s.get("uses", "")) for s in job["steps"])
    download = publishSteps["The archives the release job checked"]
    assert download["with"]["name"] == "InferenceEngine-${{ needs.release.outputs.version }}"
    publish = publishSteps["Publish the release"]
    outputs = data["jobs"]["release"]["outputs"]
    assert outputs["exists"] == "${{ steps.tag.outputs.exists }}"
    steps = _steps(data)
    assert 'gh release create "$TAG" dist/*.zip' in publish["run"]
    assert "\u2014" not in publish["run"]
    assert "inference-v$VERSION" in steps["Read the module version"]["run"]
    assert "refs/tags/${{ steps.version.outputs.tag }}" in \
        steps["Has this version already been released?"]["run"]
    assert "--print-version" in steps["Read the module version"]["run"]


def test_release_builds_and_verifies_both_archives_before_publishing():
    data, _on = _workflow(RELEASE)
    names = [s.get("name", s.get("uses")) for s in data["jobs"]["release"]["steps"]]
    steps = _steps(data)
    assert "build-extension-inference.py --out dist" in steps["Build both archives"]["run"]
    assert "build-extension-inference.py --check dist" in \
        steps["Check both archives are installable"]["run"]
    assert "tests/test_inference_*.py" in steps["Test the module"]["run"]
    order = [names.index(n) for n in (
        "The module's library imports on Python 3.9 with only requests", "Test the module",
        "Is it the next version?", "Build both archives",
        "Check both archives are installable", "Keep the archives on the run",
        "Has this version already been released?")]
    assert order == sorted(order)
    upload = steps["Keep the archives on the run"]
    assert upload["with"]["path"] == "dist/*.zip"


def test_release_version_check_uses_the_updaters_own_rules():
    data, _on = _workflow(RELEASE)
    run = _steps(data)["Is it the next version?"]["run"]
    assert "refs/tags/inference-v*" in run
    assert "from InferenceEngineLib.updater import" in run


# ------------------------------------------------------ in-Slicer self-test

def _selftest():
    return _workflow(SELFTEST)


def test_the_inference_selftest_runs_on_linux_and_both_macs():
    data, _on = _selftest()
    job = data["jobs"]["selftest-inference"]
    assert job["strategy"]["matrix"]["runner"] == ["ubuntu-24.04", "macos-15", "macos-15-intel"]
    assert job["strategy"]["fail-fast"] is False
    steps = {s.get("name", s.get("uses")): s for s in job["steps"]}
    assert "runner.arch == 'ARM64'" in steps["Rosetta"]["if"]
    run = steps["Inference Engine self-test on the installed module"]
    assert run["env"]["INFERENCE_ENGINE_STUB_RUNNER"] == "1"
    assert "--python-script tests/slicer_selftest_inference.py" in run["run"]
    assert 'tail -n 1 selftest-inference.txt | grep -q "RESULT PASS"' in run["run"]
    assert "INFERENCE_SELFTEST_INSTALLED" in run["run"]
    assert "--additional-module-paths" in run["run"]
    build = steps["Build, check and unzip the zip"]["run"]
    assert "build-extension-inference.py --check dist" in build
    uploads = [s for s in job["steps"]
               if str(s.get("uses", "")).startswith("actions/upload-artifact")]
    assert uploads and all("${{ matrix.runner }}" in s["with"]["name"] for s in uploads)


def test_the_report_variables_match_the_script():
    data, _on = _selftest()
    steps = {s.get("name"): s for s in data["jobs"]["selftest-inference"]["steps"]}
    env = steps["Inference Engine self-test on the installed module"]["env"]
    text = SELFTEST_SCRIPT.read_text(encoding="utf-8")
    assert "INFERENCE_SELFTEST_OUT" in env and "INFERENCE_SELFTEST_OUT" in text
    assert "INFERENCE_SELFTEST_INSTALLED" in text
    assert "RESULT" in text


def test_the_inference_selftest_can_be_dispatched_alone():
    data, on = _selftest()
    inputs = on["workflow_dispatch"]["inputs"]
    assert "inference" in inputs["suite"]["options"] and inputs["suite"]["default"] == "all"
    assert inputs["inference_slicer_version"]["default"] == "5.8.1"
    job = data["jobs"]["selftest-inference"]
    assert job["needs"] == "changes"
    assert job["if"] == "needs.changes.outputs.inference == 'true'"
    which = data["jobs"]["changes"]["steps"][-1]["run"]
    assert '[ "$SUITE" != segqueue ] && inference=true' in which
    assert '[ "$SUITE" != inference ] && segqueue=true' in which
    for name in ("selftest", "selftest-macos", "install", "install-anywhere"):
        assert "needs.changes.outputs.segqueue == 'true'" in data["jobs"][name]["if"], name


def test_pull_requests_touching_the_module_run_it():
    data, on = _selftest()
    paths = on["pull_request"]["paths"]
    which = data["jobs"]["changes"]["steps"][-1]["run"]
    for needed in ("slicer/InferenceEngine/**", "slicer/build-extension-inference.py",
                   "tests/slicer_selftest_inference.py", "tests/inference_fake.py"):
        assert needed in paths, needed
        # The `changes` job routes each of them to the inference suite.
        assert needed.replace("**", "*") in which, needed
    # Every path that triggers the workflow is routed somewhere by `changes`.
    for path in paths:
        assert path.replace("**", "*") in which, path


def test_the_selftest_script_is_python39_clean():
    text = SELFTEST_SCRIPT.read_text(encoding="utf-8")
    ast.parse(text, feature_version=(3, 9))
    assert "\u2014" not in text
