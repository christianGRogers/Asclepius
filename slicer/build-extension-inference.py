"""Package the Inference Engine module as a Slicer extension, for the Extensions
Manager and for the module's update button (#446).

    python slicer/build-extension-inference.py

Produces two archives in ``dist/``:

``InferenceEngine-<version>-Slicer-<x.y>.zip``, the cross-platform archive
(Linux, Windows, the update button on every OS, and the "unzip and add under
Additional module paths" route on any Slicer)::

    InferenceEngine/
      lib/Slicer-5.8/qt-scripted-modules/InferenceEngine.py
      lib/Slicer-5.8/qt-scripted-modules/InferenceEngineLib/...   <- incl. updater.py, standalone.py
      lib/Slicer-5.8/qt-scripted-modules/inference_bundle/...     <- vendored
      lib/Slicer-5.8/qt-scripted-modules/Resources/...
      lib/Slicer-5.8/qt-scripted-modules/README.md
      share/Slicer-5.8/InferenceEngine.s4ext

``InferenceEngine-<version>-Slicer-<x.y>-macOS.zip``: on a Mac, Slicer's
*Install from file* copies ``InferenceEngine/Slicer.app/Contents/Extensions-<revision>/
InferenceEngine`` out of the archive, where ``<revision>`` is the running
Slicer's build number (#94, see ``build-extension14.py``). So the macOS archive
holds the same tree once per released revision of that Slicer minor version.
The revisions are SegQueue's list (``MACOS_REVISIONS`` in build-extension14.py),
read from there so there is one place to add a new Slicer patch release.

One shared package is vendored: ``src/inference_bundle``, whose checkpoint pickle
scan (#444 PM decision 2) the module runs before every model run, with the same
allowlist the server and the release tool use. In a checkout the module finds it
at ``<repo>/src`` (``InferenceEngineLib/__init__.py``); inside an installed
extension it sits beside ``InferenceEngineLib``. The updater carries its own
release logic. Released under ``inference-v<version>`` tags by
``.github/workflows/inference-release.yml`` when ``__version__`` in
``slicer/InferenceEngine/InferenceEngine.py`` goes up on main.
"""

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

EXTENSION_NAME = "InferenceEngine"
MODULE_NAME = "InferenceEngine"
MODULE_DIR = os.path.join(REPO, "slicer", MODULE_NAME)
#: The shared package vendored beside the module (see the docstring).
SHARED_PACKAGE = os.path.join(REPO, "src", "inference_bundle")
DEFAULT_SLICER_VERSION = "5.8"
HOMEPAGE = "https://github.com/christianGRogers/Asclepius"

#: Files that never go into the archive: caches, editor and patch leftovers.
_IGNORED_SUFFIXES = (".pyc", ".pyo", ".orig", ".rej", ".swp", "~")

DESCRIPTION = (
    "Inference Engine by Bradensbay: run released segmentation models on a CT "
    "volume on your own computer (the image never leaves it). Log in, pick a model, "
    "choose CPU or NVIDIA GPU, and load the result as a segmentation."
)

S4EXT_TEMPLATE = """#
# Inference Engine extension description, read by Slicer's Extensions Manager.
#
scm git
scmurl {homepage}
scmrevision {revision}
depends NA
build_subdirectory .
homepage {homepage}
contributors Christian Rogers
category Segmentation
iconurl
status
description {description}
screenshoturls
enabled 1
"""


def _loadBuild14():
    path = os.path.join(REPO, "slicer", "build-extension14.py")
    spec = importlib.util.spec_from_file_location("_build_extension14", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


#: Build revisions of each released Slicer, by minor version (shared with SegQueue).
MACOS_REVISIONS = dict(_loadBuild14().MACOS_REVISIONS)


def moduleVersion():
    with open(os.path.join(MODULE_DIR, MODULE_NAME + ".py"), encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("__version__"):
                return line.split("=", 1)[1].strip().strip("\"'")
    return "0.0.0"


def gitRevision():
    try:
        return subprocess.check_output(["git", "-C", REPO, "rev-parse", "--short", "HEAD"],
                                       stderr=subprocess.DEVNULL).decode().strip()
    except Exception:
        return "unknown"


def _ignore(_directory, names):
    return {n for n in names if n == "__pycache__" or n.endswith(_IGNORED_SUFFIXES)}


def _stage(root, slicerVersion, revision):
    """Lay the extension out under ``root`` (the directory named InferenceEngine)."""
    scripted = os.path.join(root, "lib", f"Slicer-{slicerVersion}", "qt-scripted-modules")
    share = os.path.join(root, "share", f"Slicer-{slicerVersion}")
    os.makedirs(scripted)
    os.makedirs(share)

    shutil.copy(os.path.join(MODULE_DIR, MODULE_NAME + ".py"), scripted)
    shutil.copytree(os.path.join(MODULE_DIR, MODULE_NAME + "Lib"),
                    os.path.join(scripted, MODULE_NAME + "Lib"), ignore=_ignore)
    shutil.copytree(SHARED_PACKAGE, os.path.join(scripted, "inference_bundle"),
                    ignore=_ignore)
    for extra in ("README.md", "Resources"):
        path = os.path.join(MODULE_DIR, extra)
        if os.path.isdir(path):
            shutil.copytree(path, os.path.join(scripted, extra), ignore=_ignore)
        elif os.path.isfile(path):
            shutil.copy(path, scripted)

    with open(os.path.join(share, EXTENSION_NAME + ".s4ext"), "w", encoding="utf-8",
              newline="\n") as handle:
        handle.write(S4EXT_TEMPLATE.format(homepage=HOMEPAGE, revision=revision,
                                           description=DESCRIPTION))


def _zip(staging, archive):
    if os.path.exists(archive):
        os.unlink(archive)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for dirpath, dirnames, filenames in os.walk(staging):
            dirnames.sort()
            for filename in sorted(filenames):
                full = os.path.join(dirpath, filename)
                zf.write(full, os.path.relpath(full, staging).replace(os.sep, "/"))


def archiveName(version, slicerVersion=DEFAULT_SLICER_VERSION, macos=False):
    return "{}-{}-Slicer-{}{}.zip".format(EXTENSION_NAME, version, slicerVersion,
                                          "-macOS" if macos else "")


def macosBundlePrefix(slicerRevision):
    """Where a Mac's Slicer looks for the extension inside the archive."""
    return f"{EXTENSION_NAME}/Slicer.app/Contents/Extensions-{slicerRevision}/{EXTENSION_NAME}/"


def build(outDir, slicerVersion=DEFAULT_SLICER_VERSION, keepStaging=False):
    """The cross-platform archive. Returns ``(path, version, gitRevision)``."""
    version, revision = moduleVersion(), gitRevision()
    staging = os.path.join(outDir, "_staging-inference")
    shutil.rmtree(staging, ignore_errors=True)
    _stage(os.path.join(staging, EXTENSION_NAME), slicerVersion, revision)

    archive = os.path.join(outDir, archiveName(version, slicerVersion))
    _zip(staging, archive)
    if not keepStaging:
        shutil.rmtree(staging, ignore_errors=True)
    return archive, version, revision


def buildMacos(outDir, slicerVersion=DEFAULT_SLICER_VERSION, revisions=None):
    """The macOS archive: the same tree under each Slicer revision's bundle path.

    Raises ``SystemExit`` for a Slicer version with no known revisions.
    """
    revisions = tuple(revisions or MACOS_REVISIONS.get(slicerVersion, ()))
    if not revisions:
        raise SystemExit(f"no known Slicer {slicerVersion} revisions for the macOS "
                         "archive; add them to MACOS_REVISIONS in build-extension14.py")
    version, revision = moduleVersion(), gitRevision()
    staging = os.path.join(outDir, "_staging-inference-macos")
    shutil.rmtree(staging, ignore_errors=True)
    for slicerRevision in revisions:
        _stage(os.path.join(staging, *macosBundlePrefix(slicerRevision).rstrip("/").split("/")),
               slicerVersion, revision)

    archive = os.path.join(outDir, archiveName(version, slicerVersion, macos=True))
    _zip(staging, archive)
    shutil.rmtree(staging, ignore_errors=True)
    return archive, version, revision


#: What every archive must carry under qt-scripted-modules/ (relative paths).
REQUIRED = (
    "InferenceEngine.py",
    "README.md",
    "InferenceEngineLib/__init__.py",
    "InferenceEngineLib/client.py",
    "InferenceEngineLib/savedlogin.py",
    "InferenceEngineLib/httpconsent.py",
    "InferenceEngineLib/manifest.py",
    "InferenceEngineLib/modelcache.py",
    "InferenceEngineLib/decoders.py",
    "InferenceEngineLib/device.py",
    "InferenceEngineLib/runner.py",
    "InferenceEngineLib/predict_worker.py",
    "InferenceEngineLib/standalone.py",
    "InferenceEngineLib/setupsteps.py",
    "InferenceEngineLib/updater.py",
    "inference_bundle/pickle_scan.py",
    "inference_bundle/labels.py",
    "Resources/Icons/InferenceEngine.png",
    "Resources/Icons/wordmark-light.png",
    "Resources/Icons/wordmark-dark.png",
)


def _loadUpdater():
    path = os.path.join(MODULE_DIR, MODULE_NAME + "Lib", "updater.py")
    spec = importlib.util.spec_from_file_location("_inference_updater", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check(outDir, slicerVersion=DEFAULT_SLICER_VERSION, revisions=None):
    """Verify the two archives in ``outDir`` as a release would ship them.

    Exactly one cross-platform and one macOS archive, named the way the updater
    expects, not corrupt, carrying ``REQUIRED`` and the ``.s4ext``, no caches,
    accepted by the module's own updater, and the macOS one holding exactly the
    cross-platform tree under every known revision's bundle path. Returns a list
    of human-readable lines; raises ``SystemExit`` on the first problem.
    """
    updater = _loadUpdater()
    zips = sorted(n for n in os.listdir(outDir) if n.endswith(".zip"))
    generic = [n for n in zips if not n.endswith("-macOS.zip")]
    macos = [n for n in zips if n.endswith("-macOS.zip")]
    if len(generic) != 1 or len(macos) != 1:
        raise SystemExit("expected one archive and one macOS archive, found %r" % zips)
    name, macName = generic[0], macos[0]
    match = updater.ASSET_PATTERN.match(name)
    if match is None:
        raise SystemExit("%s is not named the way the updater expects" % name)
    if match.group("slicer") != slicerVersion:
        raise SystemExit("%s is not built for Slicer %s" % (name, slicerVersion))
    if match.group("version") != moduleVersion():
        raise SystemExit("%s does not carry __version__ %s" % (name, moduleVersion()))
    if macName != name[:-len(".zip")] + "-macOS.zip" or not updater.MACOS_ASSET_PATTERN.match(
            macName):
        raise SystemExit("%s does not match %s" % (macName, name))

    path = os.path.join(outDir, name)
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        broken = archive.testzip()
    if broken is not None:
        raise SystemExit("%s is corrupt at %s" % (name, broken))
    prefix = updater.scriptedPrefix(slicerVersion)
    missing = [r for r in REQUIRED if prefix + r not in names]
    if missing:
        raise SystemExit("%s is missing %s" % (name, ", ".join(missing)))
    descriptor = "%s/share/Slicer-%s/%s.s4ext" % (EXTENSION_NAME, slicerVersion, EXTENSION_NAME)
    if descriptor not in names:
        raise SystemExit("%s has no .s4ext; the Extensions Manager will refuse it" % name)
    stray = [n for n in names if "__pycache__" in n or n.endswith(_IGNORED_SUFFIXES)]
    if stray:
        raise SystemExit("%s carries build leftovers: %s" % (name, ", ".join(stray[:5])))
    outside = [n for n in names if not n.startswith(EXTENSION_NAME + "/")]
    if outside:
        raise SystemExit("%s has files outside %s/: %s" % (name, EXTENSION_NAME, outside[:5]))
    members = updater.inspectArchive(path, slicerVersion)
    lines = ["%s: %d module files, descriptor present, accepted by the updater"
             % (name, len(members))]

    revisions = tuple(revisions or MACOS_REVISIONS.get(slicerVersion, ()))
    with zipfile.ZipFile(os.path.join(outDir, macName)) as archive:
        macNames = set(archive.namelist())
        broken = archive.testzip()
    if broken is not None:
        raise SystemExit("%s is corrupt at %s" % (macName, broken))
    expected = {n[len(EXTENSION_NAME + "/"):] for n in names if not n.endswith("/")}
    covered = set()
    for slicerRevision in revisions:
        bundle = macosBundlePrefix(slicerRevision)
        tree = {n[len(bundle):] for n in macNames if n.startswith(bundle)}
        if tree != expected:
            raise SystemExit("%s differs from %s under %s" % (macName, name, bundle))
        covered |= {bundle + n for n in tree}
    extra = sorted(n for n in macNames - covered if not n.endswith("/"))
    if extra:
        raise SystemExit("%s has files outside the known revisions: %s" % (macName, extra[:5]))
    lines.append("%s: installable on macOS Slicer revisions %s"
                 % (macName, ", ".join(revisions)))
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(prog="build-extension-inference.py",
                                     description="Package the Inference Engine module.")
    parser.add_argument("--out", default=os.path.join(REPO, "dist"))
    parser.add_argument("--slicer-version", default=DEFAULT_SLICER_VERSION)
    parser.add_argument("--keep-staging", action="store_true")
    parser.add_argument("--macos-revision", action="append",
                        help="Slicer revision for the macOS archive (repeatable); "
                             "default: MACOS_REVISIONS for --slicer-version")
    parser.add_argument("--print-version", action="store_true")
    parser.add_argument("--check", metavar="DIR",
                        help="verify the two archives already built in DIR, build nothing")
    args = parser.parse_args(argv)
    if args.print_version:
        print(moduleVersion())
        return 0
    if args.check:
        for line in check(args.check, args.slicer_version, args.macos_revision):
            print(line)
        return 0
    os.makedirs(args.out, exist_ok=True)
    archive, version, revision = build(args.out, args.slicer_version, args.keep_staging)
    macos, _, _ = buildMacos(args.out, args.slicer_version, args.macos_revision)
    print(f"{MODULE_NAME} {version} ({revision}) for Slicer {args.slicer_version}")
    print(f"  {archive}  [{os.path.getsize(archive) / 1024:.0f} KB]")
    print(f"  {macos}  [{os.path.getsize(macos) / 1024:.0f} KB]  (macOS)")
    print("\nFirst install on any Slicer: unzip the zip and add "
          "InferenceEngine/lib/Slicer-{0}/qt-scripted-modules under Application "
          "Settings -> Modules -> Additional module paths -> restart. On Slicer {0} "
          "also: Extensions Manager -> Install from file -> pick the zip (the -macOS "
          "one on a Mac) -> restart.".format(args.slicer_version))
    return 0


if __name__ == "__main__":
    sys.exit(main())
