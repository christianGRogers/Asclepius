"""Self-update for the Inference Engine module, from GitHub releases.

Generalized from ``SegQueue14Lib/updater.py`` (same API, same safety rules) for
the Inference Engine release line:

* releases are tagged ``inference-v<version>``;
* the archive attached to a release is ``InferenceEngine-<v>-Slicer-<x.y>.zip``,
  rooted at ``InferenceEngine/`` and carrying ``InferenceEngine.py``
  (``slicer/build-extension-inference.py`` builds it);
* the ``-macOS.zip`` next to it is for a first *Install from file* on a Mac only
  (Slicer copies ``Slicer.app/Contents/Extensions-<revision>/InferenceEngine``
  out of it). Once installed, the layout on disk is the same on every OS, so the
  update button always takes the cross-platform archive, never the macOS one.

Unlike SegQueue14 this module is self-contained: the release logic (version
parsing, picking the newest release, the archive member list) lives here rather
than in ``segqueue.release``, so the archive vendors no shared package.

Safety rules unchanged: never touch a checkout, validate the whole archive
before touching anything, back up then swap, delete nothing.

Python 3.9 (Slicer 5.8). ``requests`` is imported when a network call is made,
so the module imports anywhere.
"""

import json
import os
import re
import shutil
import tempfile
import time
import zipfile
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

#: Where releases are published. Read-only, unauthenticated, public.
GITHUB_REPO = "christianGRogers/Asclepius"
RELEASES_URL = "https://api.github.com/repos/{}/releases".format(GITHUB_REPO)
#: Every archive the updater downloads starts with this: this repository's releases.
DOWNLOAD_URL_PREFIX = "https://github.com/{}/releases/download/".format(GITHUB_REPO)

#: The extension (archive, top directory, descriptor) and the module file inside it.
EXTENSION_NAME = "InferenceEngine"
MODULE_FILE = "InferenceEngine.py"

#: Tags this module answers to. Everything else in the repository (SegQueue,
#: training pipeline, model releases) is somebody else's release.
TAG_PREFIX = "inference-v"

#: The cross-platform archive: ``InferenceEngine-0.1.0-Slicer-5.8.zip``. The
#: ``-macOS.zip`` does not match, on purpose (see the module docstring).
ASSET_PATTERN = re.compile(
    r"^InferenceEngine-(?P<version>[0-9][0-9A-Za-z.\-+]*)-Slicer-(?P<slicer>[0-9]+\.[0-9]+)\.zip$")

#: The macOS archive, for Install from file on a Mac (never used by the updater).
MACOS_ASSET_PATTERN = re.compile(
    r"^InferenceEngine-(?P<version>[0-9][0-9A-Za-z.\-+]*)-Slicer-(?P<slicer>[0-9]+\.[0-9]+)"
    r"-macOS\.zip$")

_VERSION_PATTERN = re.compile(r"^(?P<numbers>[0-9]+(?:\.[0-9]+)*)(?P<rest>.*)$")

#: How many releases to look at. This repository publishes SegQueue, model and
#: pipeline releases too, so the newest Inference Engine one may be a page down.
RELEASE_PAGE_SIZE = 50

#: Connect/read timeouts for the check. Short: it runs when the module opens, and
#: a slow GitHub must never be the reason the panel takes ten seconds to appear.
CHECK_TIMEOUT = (4, 6)

#: Timeouts for the download itself.
DOWNLOAD_TIMEOUT = (10, 120)

#: Read size while streaming the archive.
CHUNK_BYTES = 256 * 1024

#: Refuse an archive larger than this. The package is a few hundred KB.
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024


class UpdateError(RuntimeError):
    """An update could not be checked, downloaded or installed, stated usably."""


# ------------------------------------------------------------ release logic

def parseVersion(text: Optional[str]) -> Optional[Tuple[Tuple[int, ...], str]]:
    """``"inference-v0.1.0"`` or ``"0.1.0"`` -> ``((0, 1, 0), "")``; ``None`` if not a version."""
    if not text:
        return None
    candidate = str(text).strip()
    if candidate.startswith(TAG_PREFIX):
        candidate = candidate[len(TAG_PREFIX):]
    elif candidate[:1] in ("v", "V"):
        candidate = candidate[1:]
    match = _VERSION_PATTERN.match(candidate)
    if match is None:
        return None
    numbers = tuple(int(part) for part in match.group("numbers").split("."))
    return numbers, match.group("rest")


def _comparable(parsed: Tuple[Tuple[int, ...], str], width: int) -> Tuple[Any, ...]:
    numbers, rest = parsed
    return numbers + (0,) * (width - len(numbers)) + (rest,)


def isNewer(candidate: Optional[str], current: Optional[str]) -> bool:
    """Whether ``candidate`` is strictly newer than ``current``. False if either fails to parse."""
    left, right = parseVersion(candidate), parseVersion(current)
    if left is None or right is None:
        return False
    width = max(len(left[0]), len(right[0]))
    return _comparable(left, width) > _comparable(right, width)


def assetFor(release: Dict[str, Any],
             slicerVersion: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The cross-platform archive attached to a release (for this Slicer), or ``None``."""
    for asset in release.get("assets") or []:
        match = ASSET_PATTERN.match(str(asset.get("name") or ""))
        if match is None:
            continue
        if slicerVersion and match.group("slicer") != str(slicerVersion):
            continue
        if not asset.get("browser_download_url"):
            continue
        return asset
    return None


def selectLatest(releases: Iterable[Dict[str, Any]], slicerVersion: Optional[str] = None,
                 allowPrerelease: bool = False) -> Optional[Dict[str, Any]]:
    """The newest usable ``inference-v`` release: not a draft, archive attached, by version."""
    best = None
    bestKey = None
    for release in releases or []:
        if not isinstance(release, dict) or release.get("draft"):
            continue
        if release.get("prerelease") and not allowPrerelease:
            continue
        tag = str(release.get("tag_name") or "")
        if not tag.startswith(TAG_PREFIX):
            continue
        parsed = parseVersion(tag)
        if parsed is None:
            continue
        if assetFor(release, slicerVersion) is None:
            continue
        key = _comparable(parsed, 4)
        if bestKey is None or key > bestKey:
            best, bestKey = release, key
    return best


def updateAvailable(releases: Iterable[Dict[str, Any]], current: str,
                    slicerVersion: Optional[str] = None,
                    allowPrerelease: bool = False) -> Optional[Dict[str, Any]]:
    """The release to offer, or ``None`` when the module is already current."""
    latest = selectLatest(releases, slicerVersion, allowPrerelease)
    if latest is None:
        return None
    return latest if isNewer(latest.get("tag_name"), current) else None


def describe(release: Dict[str, Any]) -> str:
    """A short human label for a release, for logs and the banner."""
    tag = str(release.get("tag_name") or "?")
    parsed = parseVersion(tag)
    version = ".".join(str(n) for n in parsed[0]) + parsed[1] if parsed else tag
    name = str(release.get("name") or "").strip()
    return "{} - {}".format(version, name) if name and name != tag else version


def scriptedPrefix(slicerVersion: str) -> str:
    """``InferenceEngine/lib/Slicer-5.8/qt-scripted-modules/``."""
    return "{}/lib/Slicer-{}/qt-scripted-modules/".format(EXTENSION_NAME, slicerVersion)


def archiveMembers(names: Sequence[str], slicerVersion: str) -> List[str]:
    """The paths inside the archive that belong in ``qt-scripted-modules``."""
    prefix = scriptedPrefix(slicerVersion)
    return [name for name in names if name.startswith(prefix) and not name.endswith("/")]


# ---------------------------------------------------------------- discovery

def checkForUpdate(currentVersion: str, slicerVersion: str, session: Any = None,
                   allowPrerelease: bool = False,
                   timeout: Tuple[float, float] = CHECK_TIMEOUT) -> Optional[Dict[str, Any]]:
    """The release to offer, or ``None``. Raises ``UpdateError`` on a bad reply.

    Callers treat any failure as "no update": a user offline or behind a proxy
    that blocks GitHub must still be able to work.
    """
    if session is None:
        import requests

        session = requests
    try:
        response = session.get(
            RELEASES_URL,
            params={"per_page": RELEASE_PAGE_SIZE},
            headers={"Accept": "application/vnd.github+json"},
            timeout=timeout)
    except Exception as exc:  # requests raises a family, not a single class
        raise UpdateError("Could not reach GitHub to check for updates: "
                          "{}".format(exc)) from exc

    if response.status_code == 403:
        raise UpdateError(
            "GitHub is rate-limiting update checks from this network. This is "
            "temporary; the check will succeed again within the hour.")
    if response.status_code != 200:
        raise UpdateError("GitHub returned HTTP {} when asked for releases."
                          .format(response.status_code))
    try:
        releases = response.json()
    except ValueError:
        raise UpdateError("GitHub's reply to the update check was not JSON.") from None
    if not isinstance(releases, list):
        raise UpdateError("GitHub's reply to the update check was not a release list.")

    return updateAvailable(releases, currentVersion, slicerVersion=slicerVersion,
                           allowPrerelease=allowPrerelease)


# ----------------------------------------------------------------- download

def downloadAsset(asset: Dict[str, Any], destPath: str, session: Any = None,
                  progress: Optional[Callable[[int, int], None]] = None,
                  timeout: Tuple[float, float] = DOWNLOAD_TIMEOUT) -> int:
    """Stream a release asset to ``destPath`` (via ``.part``). Returns the byte count."""
    url = asset.get("browser_download_url")
    if not url:
        raise UpdateError("That release has no downloadable archive attached.")
    if not str(url).startswith(DOWNLOAD_URL_PREFIX):
        raise UpdateError("The update is not one of this project's GitHub releases, so it "
                          "was not downloaded.")

    declared = int(asset.get("size") or 0)
    if declared and declared > MAX_ARCHIVE_BYTES:
        raise UpdateError("The published archive is implausibly large ({} bytes); "
                          "refusing to download it.".format(declared))

    partPath = destPath + ".part"
    written = 0
    try:
        if session is None:
            import requests

            session = requests
        response = session.get(url, stream=True, timeout=timeout)
        if response.status_code != 200:
            raise UpdateError("Downloading the update failed with HTTP {}."
                              .format(response.status_code))
        with open(partPath, "wb") as handle:
            for chunk in response.iter_content(chunk_size=CHUNK_BYTES):
                if not chunk:
                    continue
                written += len(chunk)
                if written > MAX_ARCHIVE_BYTES:
                    raise UpdateError("The download exceeded the size limit and "
                                      "was abandoned.")
                handle.write(chunk)
                if progress is not None:
                    progress(written, declared or written)
    except UpdateError:
        _quietUnlink(partPath)
        raise
    except Exception as exc:
        _quietUnlink(partPath)
        raise UpdateError("Downloading the update failed: {}".format(exc)) from exc

    if declared and written != declared:
        _quietUnlink(partPath)
        raise UpdateError("The download stopped early ({} of {} bytes). Nothing "
                          "has been changed.".format(written, declared))

    os.replace(partPath, destPath)
    return written


# ------------------------------------------------------------------ install

def moduleRoots(moduleDir: str) -> Tuple[str, Optional[str]]:
    """``(scriptedModulesDir, extensionRoot)``; root ``None`` if not an installed layout.

    ``<...>/InferenceEngine/lib/Slicer-5.8/qt-scripted-modules`` ->
    ``<...>/InferenceEngine``.
    """
    scripted = os.path.abspath(moduleDir)
    parts = scripted.replace("\\", "/").split("/")
    if len(parts) < 4 or parts[-1] != "qt-scripted-modules" or not parts[-2].startswith("Slicer-"):
        return scripted, None
    root = os.path.abspath(os.path.join(scripted, os.pardir, os.pardir, os.pardir))
    return scripted, root


def packagedSlicerVersion(moduleDir: str) -> Optional[str]:
    """``"5.8"`` for a module installed under ``lib/Slicer-5.8/qt-scripted-modules``.

    The Slicer version the installed archive was built for, which is the one to
    update from (not the running Slicer's on 5.10 and later). ``None`` otherwise.
    """
    scripted, root = moduleRoots(moduleDir)
    if root is None:
        return None
    version = os.path.basename(os.path.dirname(scripted))[len("Slicer-"):]
    parts = version.split(".")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        return None
    return version


def isCheckout(moduleDir: str) -> bool:
    """Whether this module runs out of a git working tree (walks up for ``.git``)."""
    directory = os.path.abspath(moduleDir)
    previous = None
    while directory and directory != previous:
        if os.path.exists(os.path.join(directory, ".git")):
            return True
        previous, directory = directory, os.path.dirname(directory)
    return False


def canInstall(moduleDir: str) -> Tuple[bool, str]:
    """``(ok, reason)``. ``reason`` is user-facing text when ``ok`` is False."""
    if isCheckout(moduleDir):
        return False, ("This module is running from a source checkout, so it "
                       "updates with git rather than from a release. Run "
                       "'git pull' in the repository and restart Slicer.")
    _scripted, root = moduleRoots(moduleDir)
    if root is None:
        return False, ("This module is not installed as a Slicer extension, so "
                       "it cannot update itself. Reinstall it: unzip the release "
                       "and add its InferenceEngine/lib/Slicer-5.8/qt-scripted-modules "
                       "folder under Additional module paths, or on Slicer 5.8 "
                       "use Extensions Manager -> Install from file.")
    if not os.access(moduleDir, os.W_OK):
        return False, ("Slicer's extension folder is not writable by this "
                       "account, so the update cannot be installed. Ask whoever "
                       "administers this machine, or reinstall through "
                       "Extensions Manager -> Install from file.")
    return True, ""


def inspectArchive(zipPath: str, slicerVersion: str) -> List[str]:
    """Validate a downloaded archive. Returns its ``qt-scripted-modules`` member list."""
    try:
        with zipfile.ZipFile(zipPath) as archive:
            names = archive.namelist()
            bad = archive.testzip()
    except zipfile.BadZipFile:
        raise UpdateError("The downloaded update is not a valid archive. Nothing "
                          "has been changed; try again.") from None
    if bad is not None:
        raise UpdateError("The downloaded update is corrupt ({}). Nothing has "
                          "been changed; try again.".format(bad))

    for name in names:
        parts = name.replace("\\", "/").split("/")
        if name.startswith("/") or name.startswith("\\") or ".." in parts or ":" in parts[0]:
            raise UpdateError("The downloaded update contains an unsafe path "
                              "({}) and was rejected.".format(name))

    members = archiveMembers(names, slicerVersion)
    if scriptedPrefix(slicerVersion) + MODULE_FILE not in members:
        raise UpdateError(
            "The downloaded archive does not contain the Inference Engine module "
            "for Slicer {}. Nothing has been changed.".format(slicerVersion))
    return members


def installArchive(zipPath: str, moduleDir: str, slicerVersion: str,
                   backupRoot: Optional[str] = None) -> str:
    """Replace the installed module with the contents of ``zipPath``.

    Returns the backup path. Raises ``UpdateError`` with the backup already
    restored if the swap fails partway.
    """
    ok, reason = canInstall(moduleDir)
    if not ok:
        raise UpdateError(reason)

    members = inspectArchive(zipPath, slicerVersion)
    scripted, _root = moduleRoots(moduleDir)
    prefix = scriptedPrefix(slicerVersion)

    staging = tempfile.mkdtemp(prefix="inference-engine-update-")
    backup = backupRoot or os.path.join(
        os.path.dirname(scripted), "qt-scripted-modules.backup-{}".format(
            time.strftime("%Y%m%d-%H%M%S")))
    try:
        with zipfile.ZipFile(zipPath) as archive:
            archive.extractall(staging, members=members)

        _copyOver(scripted, backup)

        try:
            _copyOver(os.path.join(staging, *prefix.rstrip("/").split("/")), scripted)
        except Exception as exc:
            _restore(backup, scripted)
            raise UpdateError(
                "Installing the update failed and the previous version has been "
                "put back ({}). Nothing is lost; try again, or install the zip "
                "through Extensions Manager.".format(exc)) from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    return backup


def _copyOver(sourceDir, targetDir):
    """Copy a tree over another, overwriting files and never deleting any."""
    for dirpath, _dirnames, filenames in os.walk(sourceDir):
        relative = os.path.relpath(dirpath, sourceDir)
        destination = targetDir if relative == "." else os.path.join(targetDir, relative)
        if not os.path.isdir(destination):
            os.makedirs(destination)
        for filename in filenames:
            shutil.copy2(os.path.join(dirpath, filename),
                         os.path.join(destination, filename))


def _restore(backup, targetDir):
    try:
        _copyOver(backup, targetDir)
    except Exception:
        pass


def _quietUnlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


# -------------------------------------------------------------------- cache

def readCache(text: Optional[str]) -> Dict[str, Any]:
    """Parse a cached check result. ``{}`` when it is missing or unreadable."""
    if not text:
        return {}
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def cacheIsFresh(cache: Dict[str, Any], maxAgeSeconds: float,
                 now: Optional[float] = None) -> bool:
    """Whether a cached check is recent enough to skip asking GitHub again.

    Unauthenticated GitHub allows 60 requests an hour per address. A missing or
    future timestamp (a clock that jumped backwards) counts as stale.
    """
    now = time.time() if now is None else now
    try:
        checkedAt = float(cache.get("checkedAt", 0.0))
    except (TypeError, ValueError):
        return False
    if checkedAt <= 0:
        return False
    return 0 <= (now - checkedAt) < maxAgeSeconds
