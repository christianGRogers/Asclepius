"""The local model cache: resumable download, checked unzip, list and delete.
Standard library only (plus the client passed in).

Layout under the cache root::

    <root>/<name>/<version>/            one ready model: the unzipped bundle
        model.json, MODEL_CARD.md, nnunet_results/...
        .inference-ready.json           written last: what was checked, and when
    <root>/.downloads/<name>-<version>.zip(.part)   a download in progress
    <root>/.staging-*/                  an unzip being checked (removed on failure)

A model is used only after **every** file in the manifest's ``files`` has matched
its sha256, the zip itself has matched the list's ``sha256``, and the zip held
nothing else: no unlisted file, no path that leaves the folder, no symlink and no
executable or script. Each checkpoint's pickle is then scanned with the shared
allowlist (``inference_bundle.pickle_scan``, #444 PM decision 2), which loads
nothing, and the manifest's ``labels`` are matched against the model's own
``dataset.json`` (``inference_bundle.labels``, D68). The checked folder is then
moved into place in one rename, so a half-written model is never "ready".

Unpacking is not enough: the folder can change on disk afterwards. So ``verify``
repeats the sha256 of every file and the pickle scan, and the module calls it
before **every** run (in a worker thread), starting the run only from what it
returns.
"""

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import time
import zipfile
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from inference_bundle.labels import label_mismatch
from inference_bundle.pickle_scan import scan_checkpoint

from .manifest import (
    Manifest,
    ManifestError,
    ModelEntry,
    parseListEntry,
    parseManifest,
    safeRelPath,
)

#: Written into a model's folder once it is checked.
READY_MARKER = ".inference-ready.json"
DOWNLOADS_DIR = ".downloads"
MANIFEST_NAME = "model.json"

#: A bundle holds weights and JSON, never code (#444): these are refused.
FORBIDDEN_SUFFIXES = (
    ".py", ".pyc", ".pyo", ".pyd", ".so", ".dll", ".dylib", ".exe", ".sh", ".bat",
    ".cmd", ".ps1", ".js", ".ipynb", ".jar", ".com", ".msi", ".app",
)

#: Refuse a bundle that would unpack to more than this (a zip bomb guard).
MAX_UNPACKED_BYTES = 64 * 1024 ** 3
#: ...or to more than this many times its zip's size (checkpoints barely compress;
#: #451 security review), with a floor for a tiny bundle of small JSON files.
MAX_UNPACK_RATIO = 4
MIN_UNPACK_ALLOWANCE = 64 * 1024 ** 2

HASH_CHUNK = 1024 * 1024

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+-]*$")


class CacheError(RuntimeError):
    """A model could not be downloaded, checked or found, stated usably."""


class CacheCancelled(CacheError):
    """The user cancelled; whatever was downloaded is kept for next time."""

    def __init__(self, message: str = "Cancelled.") -> None:
        super().__init__(message)
        self.code = "cancelled"


@dataclass
class CachedModel:
    """One ready model on disk."""

    name: str
    version: str
    path: str
    manifest: Manifest
    modelFolder: str
    sizeBytes: int
    sha256: str = ""
    #: True only on what ``verify`` or ``installZip`` just checked. ``startRun`` needs
    #: it and clears it, so every run starts from a fresh check (#451 blocker 1).
    verified: bool = False

    @property
    def key(self) -> str:
        return "{}@{}".format(self.name, self.version)


def defaultRoot(cachePath: Optional[str] = None) -> str:
    """``<cachePath or ~/.cache>/InferenceEngine/models``."""
    base = cachePath or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "InferenceEngine", "models")


def sha256File(path: str, cancelled: Optional[Callable[[], bool]] = None) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            if cancelled is not None and cancelled():
                raise CacheCancelled()
            chunk = handle.read(HASH_CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _folderSize(path: str) -> int:
    total = 0
    for dirpath, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(dirpath, name))
            except OSError:
                pass
    return total


def _isForbidden(path: str) -> bool:
    lower = path.lower()
    return any(lower.endswith(suffix) for suffix in FORBIDDEN_SUFFIXES)


def _checkNames(name: str, version: str) -> None:
    if not _NAME_RE.match(str(name or "")) or not _VERSION_RE.match(str(version or "")) \
            or ".." in str(version):
        raise CacheError("{!r} {!r} is not a model name and version.".format(name, version))


def unpackLimit(zipBytes: Optional[int]) -> int:
    """The most a zip of ``zipBytes`` may unpack to."""
    if not zipBytes or zipBytes <= 0:
        return MAX_UNPACKED_BYTES
    return min(MAX_UNPACKED_BYTES, max(MIN_UNPACK_ALLOWANCE, MAX_UNPACK_RATIO * zipBytes))


def checkZipEntries(zf: zipfile.ZipFile, manifest: Manifest,
                    zipBytes: Optional[int] = None) -> List[zipfile.ZipInfo]:
    """The zip's file entries, refused unless they are exactly ``model.json`` and
    the manifest's ``files``, and unless they unpack to at most ``unpackLimit``
    of the zip's size. Raises ``CacheError``."""
    entries = []
    seen = set()
    total = 0
    for info in zf.infolist():
        raw = info.filename
        if raw.endswith("/"):
            try:
                safeRelPath(raw.rstrip("/"))
            except ManifestError as exc:
                raise CacheError(str(exc)) from None
            continue
        try:
            rel = safeRelPath(raw)
        except ManifestError as exc:
            raise CacheError(str(exc)) from None
        mode = (info.external_attr >> 16) & 0o170000
        if mode and stat.S_ISLNK(mode):
            raise CacheError("The bundle holds a link ({}), which is refused.".format(rel))
        if _isForbidden(rel):
            raise CacheError(
                "The bundle holds a program or script ({}). Model bundles must not "
                "contain code, so it is refused.".format(rel))
        if rel in seen:
            raise CacheError("The bundle lists {} twice.".format(rel))
        seen.add(rel)
        total += max(0, info.file_size)
        if rel != MANIFEST_NAME and rel not in manifest.files:
            raise CacheError(
                "The bundle holds {}, which its manifest does not list.".format(rel))
        entries.append(info)
    if total > unpackLimit(zipBytes):
        raise CacheError("The bundle is too large to unpack.")
    missing = sorted(set(manifest.files) - seen)
    if missing:
        raise CacheError("The bundle is missing {}.".format(", ".join(missing[:3])))
    return entries


def checkModelFolder(root: str, manifest: Manifest) -> str:
    """The nnU-Net results folder inside an unpacked bundle, refused if it lacks
    the files nnU-Net needs. Returns its absolute path."""
    folder = os.path.join(root, *manifest.modelFolderRelPath.split("/"))
    needed = ["plans.json", "dataset.json"] + [
        "{}/{}".format(fold, manifest.checkpoint) for fold in manifest.foldNames]
    missing = [n for n in needed if not os.path.isfile(os.path.join(folder, *n.split("/")))]
    if missing:
        raise CacheError("The bundle's nnU-Net folder is missing {}.".format(
            ", ".join(missing[:3])))
    checkLabels(folder, manifest)
    return folder


def checkLabels(folder: str, manifest: Manifest) -> None:
    """Refuse a model whose manifest ``labels`` differ from its own ``dataset.json``
    (D68), the match the release tool and the server check too: otherwise segments
    would be wrongly named, or a structure silently dropped. Raises ``CacheError``."""
    path = os.path.join(folder, "dataset.json")
    try:
        with open(path, "rb") as handle:
            dataset = json.loads(handle.read().decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise CacheError("The model's dataset.json cannot be read ({}).".format(exc)) from None
    labels = manifest.raw.get("labels") if isinstance(manifest.raw, dict) else None
    if not isinstance(labels, dict):
        labels = {str(k): v for k, v in manifest.labels.items()}
    problems = label_mismatch(labels, dataset)
    if problems:
        raise CacheError("This model's labels do not match what it was trained on ({}), so "
                         "it was refused.".format(problems[0]))


def scanCheckpoints(root: str, manifest: Manifest,
                    cancelled: Optional[Callable[[], bool]] = None) -> None:
    """Refuse a model whose checkpoint pickle imports anything off the shared allowlist
    (#444 PM decision 2). Nothing is loaded. Raises ``CacheError``."""
    for rel in manifest.checkpointRelPaths:
        if cancelled is not None and cancelled():
            raise CacheCancelled()
        problems = scan_checkpoint(os.path.join(root, *rel.split("/")))
        if problems:
            raise CacheError(
                "{} could run code when loaded ({}), so the model is refused.".format(
                    rel, problems[0]))


def readManifestFromZip(zf: zipfile.ZipFile) -> Manifest:
    try:
        with zf.open(MANIFEST_NAME) as handle:
            data = json.loads(handle.read().decode("utf-8"))
    except KeyError:
        raise CacheError("The bundle has no model.json.") from None
    except (ValueError, UnicodeDecodeError) as exc:
        raise CacheError("The bundle's model.json is not valid JSON ({}).".format(exc)) from None
    try:
        return parseManifest(data)
    except ManifestError as exc:
        raise CacheError(str(exc)) from None


class ModelCache:
    """Downloaded models under one root folder."""

    def __init__(self, rootDir: str) -> None:
        self.root = os.path.abspath(rootDir)

    # ---------------------------------------------------------------- paths

    def pathFor(self, name: str, version: str) -> str:
        _checkNames(name, version)
        return os.path.join(self.root, name, version)

    def downloadPathFor(self, name: str, version: str) -> str:
        _checkNames(name, version)
        return os.path.join(self.root, DOWNLOADS_DIR, "{}-{}.zip".format(name, version))

    def isReady(self, name: str, version: str) -> bool:
        path = self.pathFor(name, version)
        return (os.path.isfile(os.path.join(path, READY_MARKER))
                and os.path.isfile(os.path.join(path, MANIFEST_NAME)))

    def partialBytes(self, name: str, version: str) -> int:
        """How much of an interrupted download is on disk (0 when none)."""
        part = self.downloadPathFor(name, version) + ".part"
        return os.path.getsize(part) if os.path.isfile(part) else 0

    # ----------------------------------------------------------------- load

    def load(self, name: str, version: str) -> CachedModel:
        """A ready model from disk, without re-hashing it. Raises ``CacheError``."""
        if not self.isReady(name, version):
            raise CacheError("{} {} is not downloaded.".format(name, version))
        path = self.pathFor(name, version)
        try:
            with open(os.path.join(path, MANIFEST_NAME), encoding="utf-8") as handle:
                manifest = parseManifest(json.load(handle))
            with open(os.path.join(path, READY_MARKER), encoding="utf-8") as handle:
                marker = json.load(handle)
        except (OSError, ValueError, ManifestError) as exc:
            raise CacheError("The downloaded {} {} is damaged ({}). Delete it and download "
                             "it again.".format(name, version, exc)) from None
        folder = os.path.join(path, *manifest.modelFolderRelPath.split("/"))
        return CachedModel(name=name, version=version, path=path, manifest=manifest,
                           modelFolder=folder,
                           sizeBytes=int(marker.get("sizeBytes") or _folderSize(path)),
                           sha256=str(marker.get("sha256") or ""))

    def listCached(self) -> List[CachedModel]:
        """Every ready model, by name then version."""
        found = []
        if not os.path.isdir(self.root):
            return found
        for name in sorted(os.listdir(self.root)):
            if name.startswith(".") or not _NAME_RE.match(name):
                continue
            folder = os.path.join(self.root, name)
            if not os.path.isdir(folder):
                continue
            for version in sorted(os.listdir(folder)):
                try:
                    if self.isReady(name, version):
                        found.append(self.load(name, version))
                except CacheError:
                    continue
        return found

    def delete(self, name: str, version: str) -> None:
        """Remove a model and any half-finished download of it."""
        path = self.pathFor(name, version)
        if os.path.isdir(path):
            shutil.rmtree(path)
        zipPath = self.downloadPathFor(name, version)
        for leftover in (zipPath, zipPath + ".part"):
            if os.path.isfile(leftover):
                os.unlink(leftover)
        parent = os.path.dirname(path)
        try:
            if os.path.isdir(parent) and not os.listdir(parent):
                os.rmdir(parent)
        except OSError:
            pass

    def verify(self, name: str, version: str,
               cancelled: Optional[Callable[[], bool]] = None) -> CachedModel:
        """Check a ready model again, as it is on disk now: exactly the manifest's
        files (plus ``model.json`` and the ready marker), no links, every sha256, and
        the checkpoint pickle scan. Returns the model, or raises ``CacheError`` naming
        the first problem. Run before every run (#451 blocker 1)."""
        cached = self.load(name, version)
        allowed = set(cached.manifest.files) | {MANIFEST_NAME, READY_MARKER}
        for dirpath, dirs, files in os.walk(cached.path):
            for entry in dirs + files:
                full = os.path.join(dirpath, entry)
                rel = os.path.relpath(full, cached.path).replace(os.sep, "/")
                if os.path.islink(full):
                    raise CacheError("{} in the downloaded model is a link, which is "
                                     "refused.".format(rel))
                if entry in files and rel not in allowed:
                    raise CacheError("The downloaded model holds {}, which its manifest "
                                     "does not list.".format(rel))
        for rel, expected in sorted(cached.manifest.files.items()):
            path = os.path.join(cached.path, *rel.split("/"))
            if not os.path.isfile(path):
                raise CacheError("{} is missing from the downloaded model.".format(rel))
            if sha256File(path, cancelled) != expected:
                raise CacheError("{} does not match its checksum. Delete the model and "
                                 "download it again.".format(rel))
        checkModelFolder(cached.path, cached.manifest)
        scanCheckpoints(cached.path, cached.manifest, cancelled)
        cached.verified = True
        return cached

    # --------------------------------------------------------------- ensure

    def ensure(self, client: Any, entry: Any,
               progress: Optional[Callable[[int, int], None]] = None,
               cancelled: Callable[[], bool] = lambda: False,
               stage: Optional[Callable[[str], None]] = None) -> CachedModel:
        """The model ready on disk: downloaded (resuming a ``.part``), checked
        and unpacked, or the copy already here. ``entry`` is a ``ModelEntry`` or
        its list dictionary. ``progress(done, total)`` reports download bytes;
        ``stage(text)`` says what is happening. Raises ``CacheError`` (or the
        client's ``InferenceError`` for a failed or cancelled download).
        """
        if isinstance(entry, dict):
            try:
                entry = parseListEntry(entry)
            except ManifestError as exc:
                raise CacheError(str(exc)) from None
        assert isinstance(entry, ModelEntry)
        name, version = entry.name, entry.version
        say = stage or (lambda _text: None)
        if self.isReady(name, version):
            cached = self.load(name, version)
            if not entry.sha256 or not cached.sha256 or cached.sha256 == entry.sha256:
                return cached
            # The server lists a different bundle under the same name@version than
            # the one we have: never mix them; fetch it again.
            self.delete(name, version)

        zipPath = self.downloadPathFor(name, version)
        os.makedirs(os.path.dirname(zipPath), exist_ok=True)
        if not os.path.isfile(zipPath):
            if client is None:
                raise CacheError("Log in to download {} {}.".format(name, version))
            say("Downloading")
            client.downloadModel(name, version, zipPath, progress=progress, resume=True,
                                 cancelled=cancelled)
        if cancelled():
            raise CacheCancelled()
        say("Checking")
        try:
            return self.installZip(zipPath, entry, cancelled=cancelled)
        except CacheCancelled:
            raise
        except CacheError:
            # A bad zip is never retried by resuming it.
            if os.path.isfile(zipPath):
                os.unlink(zipPath)
            raise

    def installZip(self, zipPath: str, entry: Optional[ModelEntry] = None,
                   cancelled: Callable[[], bool] = lambda: False) -> CachedModel:
        """Check a bundle zip and move it into place. The zip is deleted on success."""
        if entry is not None and entry.size_bytes and os.path.getsize(zipPath) != entry.size_bytes:
            raise CacheError("The downloaded bundle is {} bytes, not the {} the server "
                             "listed. It was deleted; try again.".format(
                                 os.path.getsize(zipPath), entry.size_bytes))
        if entry is not None and not entry.sha256:
            # Without the server's sha256 the only hashes left are the bundle's own.
            raise CacheError("The server did not list a checksum for {}, so it cannot be "
                             "checked and was not installed.".format(entry.key))
        zipSha = sha256File(zipPath, cancelled)
        if entry is not None and zipSha != entry.sha256:
            raise CacheError("The downloaded bundle does not match its checksum. It was "
                             "deleted; try again.")
        try:
            zf = zipfile.ZipFile(zipPath)
        except (zipfile.BadZipFile, OSError) as exc:
            raise CacheError("The downloaded bundle is not a valid zip ({}).".format(exc)) from None
        with zf:
            manifest = readManifestFromZip(zf)
            if entry is not None and (manifest.name, manifest.version) != (entry.name,
                                                                           entry.version):
                raise CacheError("The bundle holds {} but {} was asked for.".format(
                    manifest.key, entry.key))
            entries = checkZipEntries(zf, manifest, os.path.getsize(zipPath))
            os.makedirs(self.root, exist_ok=True)
            staging = tempfile.mkdtemp(prefix=".staging-", dir=self.root)
            try:
                self._unpack(zf, entries, staging, manifest, cancelled)
                folder = checkModelFolder(staging, manifest)
                scanCheckpoints(staging, manifest, cancelled)
                size = _folderSize(staging)
                marker = {"name": manifest.name, "version": manifest.version,
                          "sha256": zipSha, "sizeBytes": size,
                          "checkedAt": time.time(), "files": len(manifest.files)}
                with open(os.path.join(staging, READY_MARKER), "w", encoding="utf-8") as h:
                    json.dump(marker, h, indent=1)
                final = self.pathFor(manifest.name, manifest.version)
                if os.path.isdir(final):
                    shutil.rmtree(final)
                os.makedirs(os.path.dirname(final), exist_ok=True)
                os.replace(staging, final)
            except BaseException:
                shutil.rmtree(staging, ignore_errors=True)
                raise
        try:
            os.unlink(zipPath)
        except OSError:
            pass
        rel = os.path.relpath(folder, staging)
        return CachedModel(name=manifest.name, version=manifest.version, path=final,
                           manifest=manifest, modelFolder=os.path.join(final, rel),
                           sizeBytes=size, sha256=zipSha, verified=True)

    @staticmethod
    def _unpack(zf: zipfile.ZipFile, entries: List[zipfile.ZipInfo], dest: str,
                manifest: Manifest, cancelled: Callable[[], bool]) -> None:
        """Extract each entry, hashing as it is written, and refuse any mismatch."""
        destReal = os.path.realpath(dest)
        for info in entries:
            rel = safeRelPath(info.filename)
            target = os.path.realpath(os.path.join(dest, *rel.split("/")))
            if not target.startswith(destReal + os.sep):
                raise CacheError("The bundle names an unsafe file path: {!r}.".format(rel))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            digest = hashlib.sha256()
            with zf.open(info) as source, open(target, "wb") as out:
                while True:
                    if cancelled():
                        raise CacheCancelled()
                    chunk = source.read(HASH_CHUNK)
                    if not chunk:
                        break
                    digest.update(chunk)
                    out.write(chunk)
            expected = manifest.files.get(rel)
            if expected is not None and digest.hexdigest() != expected:
                raise CacheError(
                    "{} does not match its checksum in the manifest, so the model is "
                    "refused.".format(rel))


def cachedSummary(cached: CachedModel) -> Dict[str, Any]:
    """A plain dictionary for logs and the self-test."""
    return {"name": cached.name, "version": cached.version, "path": cached.path,
            "modelFolder": cached.modelFolder, "sizeBytes": cached.sizeBytes,
            "sha256": cached.sha256}
