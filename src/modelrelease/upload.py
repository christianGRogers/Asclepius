"""``model-release upload``: put a bundle on janus's Girder and register it as an inference model.

The bundle (``<name>-<version>.zip`` from ``model-release package``, with its ``.zip.sha256``) is
checked in full before anything touches the network: the zip's sha256, ``model.json`` against
:func:`modelrelease.spec.validate_manifest`, every member's sha256, and no extra members.

Then, as an admin of janus's Girder 5 (an API key from ``--api-key-file`` or
``$MODEL_RELEASE_GIRDER_KEY``, never printed or saved):

1. The zip is uploaded to the admin's own ``Private`` folder (or ``--folder-id``); the Models
   collection is admin-only, and the plugin moves the item there when it registers it (#444). A
   file already in that folder is reused only when ``<bundle>.upload.json`` names it with this
   bundle's sha256; any other item of the bundle's name is refused.
2. The zip goes up in chunks of 768 KiB (janus's nginx caps a request body at 1 MiB), halved on
   HTTP 413 down to 64 KiB, streamed from disk. ``<bundle>.upload.json`` beside the bundle records
   the upload (no key, no token), so running the same command again resumes it. It then holds
   the finished ``file_id`` with the sha256, and is removed only once registering succeeds.
3. ``POST inference/models`` registers the file (#444, as server workstream #445 implements it).

Before step 1 it asks ``GET inference/models`` whether ``name@version`` is registered (D68,
#461). With this bundle's sha256 it prints the record and uploads nothing, so a re-run after a
success leaves no second copy in Private; with another sha256 it refuses before uploading.

If the shared validator ``inference_bundle`` (#445) is importable, its ``check_bundle`` runs too.

Standard library only, Python 3.9+.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import spec

try:  # #445's shared validator; not on every branch yet.
    from inference_bundle import check_bundle as _shared_check_bundle  # type: ignore
except ImportError:  # pragma: no cover - depends on the checkout
    _shared_check_bundle = None

DEFAULT_API_URL = "https://janus.bradensbay.com/api/v1"
ENV_KEY = "MODEL_RELEASE_GIRDER_KEY"
#: The folder of the admin's own the bundle is uploaded to, unless ``--folder-id`` names one.
UPLOAD_FOLDER = "Private"
#: Under janus's nginx ``client_max_body_size`` of 1 MiB, with margin (as SegQueue14's client).
CHUNK_BYTES = 768 * 1024
#: The smallest chunk halving goes down to after HTTP 413; below it the proxy is misconfigured.
CHUNK_FLOOR_BYTES = 64 * 1024
#: Seconds to wait before each retry of a transient failure (connection error, HTTP 5xx).
RETRY_DELAYS: Tuple[float, ...] = (1.0, 2.0, 5.0, 10.0)
TIMEOUT = 120
STATE_SUFFIX = ".upload.json"
MIME_TYPE = "application/zip"
#: Girder's own text for a chunk under ``core.upload_minimum_chunk_size``.
GIRDER_CHUNK_TOO_SMALL = "Chunk is smaller than the minimum size"
LOOPBACK_HOSTS = ("localhost", "127.0.0.1")

EXIT_OK, EXIT_FAIL, EXIT_REFUSED = 0, 1, 2

CHUNK_MINIMUM_MESSAGE = (
    "Girder refused the upload's chunk size: \"{server}\". This is a server setting, not a "
    "problem with the bundle: janus's nginx caps a request at 1 MiB, but Girder's "
    "core.upload_minimum_chunk_size is still above that (5 MiB by default). Ask the lead to run "
    "`bash deploy/segqueue14-deploy.sh upload-chunks` (a dry run, then `upload-chunks --apply`; "
    "see server/girder_segqueue14/DEPLOY.md, \"Girder's minimum upload chunk size\"), then run "
    "this command again; it resumes.")
TOO_LARGE_MESSAGE = (
    "the server's proxy refused even a {floor} KiB chunk (HTTP 413). Its request-size limit "
    "needs raising; run this command again afterwards to resume.")


class UploadError(Exception):
    """Anything that stops an upload. ``exit_code`` is 1 (failed) or 2 (refused/usage)."""

    def __init__(self, message: str, exit_code: int = EXIT_FAIL):
        super().__init__(message)
        self.exit_code = exit_code


class HTTPFailure(UploadError):
    """The server answered with an HTTP error. ``body`` is its JSON object, if it sent one."""

    def __init__(self, message: str, status: int, body: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.status = status
        self.body = body or {}


class TransientFailure(UploadError):
    """No usable answer: the connection failed or dropped, or a 5xx. Worth retrying."""


def _refuse(message: str) -> UploadError:
    return UploadError(message, EXIT_REFUSED)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Follow no redirect. urllib would copy the Girder-Token header to wherever a 3xx points,
    another host or plain http included; Girder's API never redirects, so a 3xx is an error."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# ------------------------------------------------------------------------ the bundle


@dataclass
class Bundle:
    path: Path
    name: str
    version: str
    size: int
    sha256: str
    manifest: Dict[str, Any]

    @property
    def filename(self) -> str:
        return self.path.name

    @property
    def state_path(self) -> Path:
        return self.path.with_name(self.path.name + STATE_SUFFIX)


def _read_sha256_file(path: Path, bundle_filename: str) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise _refuse(f"cannot read {path}: {e.strerror or e}") from None
    lines = [ln for ln in text.splitlines() if ln.strip()]
    m = re.fullmatch(r"([0-9a-fA-F]{64}) [ *](.+)", lines[0]) if len(lines) == 1 else None
    if not m:
        raise _refuse(f"{path} is not one '<sha256>  <filename>' line (sha256sum format)")
    if m.group(2) != bundle_filename:
        raise _refuse(f"{path} names {m.group(2)!r}, not {bundle_filename!r}")
    return m.group(1).lower()


def verify_bundle(path) -> Bundle:
    """Check a bundle zip completely, offline. Raises :class:`UploadError` (exit 2) if not."""
    path = Path(path)
    if not path.is_file():
        raise _refuse(f"no such bundle: {path}")
    want = _read_sha256_file(path.with_name(path.name + ".sha256"), path.name)
    got = spec.sha256_file(path)
    if got != want:
        raise _refuse(f"{path.name}: sha256 is {got}, but {path.name}.sha256 says {want}; "
                      "the zip changed after it was packaged")
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            if spec.MANIFEST_NAME not in names:
                raise _refuse(f"{path.name}: no {spec.MANIFEST_NAME} at the zip's root")
            try:
                man = json.loads(zf.read(spec.MANIFEST_NAME).decode("utf-8"))
                spec.validate_manifest(man, f"{path.name}:{spec.MANIFEST_NAME}")
            except (ValueError, spec.SpecError) as e:
                raise _refuse(str(e)) from None
            files: Dict[str, str] = man["files"]
            bad = spec.zip_name_problems(names)
            if bad:
                raise _refuse(f"{path.name}: zip entries refused (D66 decision 3): "
                              + "; ".join(bad))
            if len(names) != len(set(names)):
                raise _refuse(f"{path.name}: the zip holds a member twice")
            extra = sorted(set(names) - set(files) - {spec.MANIFEST_NAME})
            missing = sorted(set(files) - set(names))
            if extra or missing:
                raise _refuse(f"{path.name}: members do not match model.json's files"
                              + (f"; not listed: {extra}" if extra else "")
                              + (f"; missing: {missing}" if missing else ""))
            for member, digest in files.items():
                h = hashlib.sha256()
                with zf.open(member) as f:
                    for block in iter(lambda f=f: f.read(1 << 20), b""):
                        h.update(block)
                if h.hexdigest() != digest:
                    raise _refuse(f"{path.name}: {member} has sha256 {h.hexdigest()}, "
                                  f"model.json says {digest}")
            if _shared_check_bundle is not None:
                _, errors = _shared_check_bundle(zf)
                if errors:
                    raise _refuse(f"{path.name}: inference_bundle.check_bundle refused it:\n  "
                                  + "\n  ".join(str(e) for e in errors))
    except (zipfile.BadZipFile, OSError) as e:
        raise _refuse(f"{path.name}: not a readable zip ({e})") from None
    expected = spec.bundle_name(man["name"], man["version"])
    if path.name != expected:
        raise _refuse(f"{path.name}: model.json is {man['name']} {man['version']}, "
                      f"so the bundle must be named {expected}")
    return Bundle(path=path, name=man["name"], version=man["version"],
                  size=path.stat().st_size, sha256=got, manifest=man)


# ------------------------------------------------------------------------ inputs


def read_api_key(key_file: Optional[str], environ=None) -> str:
    """The admin API key, from exactly one of ``--api-key-file`` and ``$MODEL_RELEASE_GIRDER_KEY``.

    Messages here never contain the key.
    """
    environ = os.environ if environ is None else environ
    in_env = ENV_KEY in environ
    if key_file and in_env:
        raise _refuse(f"both --api-key-file and ${ENV_KEY} are set; give exactly one")
    if not key_file and not in_env:
        raise _refuse(f"no API key: give --api-key-file PATH or set ${ENV_KEY}")
    if key_file:
        try:
            key = Path(key_file).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as e:
            raise _refuse(f"cannot read --api-key-file {key_file}: "
                          f"{getattr(e, 'strerror', None) or type(e).__name__}") from None
        source = f"--api-key-file {key_file}"
    else:
        key = environ[ENV_KEY].strip()
        source = f"${ENV_KEY}"
    if not key:
        raise _refuse(f"{source} is empty")
    if any(c.isspace() for c in key):
        raise _refuse(f"{source} holds whitespace inside the key; it should hold only the key")
    return key


def check_api_url(url: str) -> str:
    """``url`` without a trailing slash. https only, but http to localhost (tests)."""
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("https", "http") or not p.hostname:
        raise _refuse(f"--api-url {url!r} is not an http(s) URL")
    if p.scheme == "http" and p.hostname not in LOOPBACK_HOSTS:
        raise _refuse(f"--api-url {url!r} is not https; the API key would travel in clear")
    if p.query or p.fragment or p.username or p.password:
        raise _refuse(f"--api-url {url!r} must be a plain URL (no query, fragment or login)")
    return url.rstrip("/")


# ------------------------------------------------------------------------ Girder


class Girder:
    """The few Girder 5 routes ``upload`` needs. Holds the key only to mint and renew a token."""

    def __init__(self, api_url: str, key: str, timeout: float = TIMEOUT):
        self.api_url = api_url
        self._key = key
        self._token: Optional[str] = None
        self.timeout = timeout
        host = urllib.parse.urlsplit(api_url).hostname
        handlers: List[urllib.request.BaseHandler] = [NoRedirect()]
        if host in LOOPBACK_HOSTS:
            handlers.append(urllib.request.ProxyHandler({}))
        self._opener = urllib.request.build_opener(*handlers)

    def _scrub(self, text: str) -> str:
        for secret in (self._key, self._token):
            if secret:
                text = text.replace(secret, "<redacted>")
        return text

    def _once(self, method: str, path: str, params: Optional[Dict[str, Any]],
              data: Optional[bytes], content_type: Optional[str]) -> Any:
        url = f"{self.api_url}/{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Accept": "application/json"}
        if content_type:
            headers["Content-Type"] = content_type
        if self._token:
            headers["Girder-Token"] = self._token
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        # Only the method and path go into a message, never the query string.
        what = f"{method} {path}"
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raw = e.read() if e.fp is not None else b""
            body = None
            try:
                body = json.loads(raw.decode("utf-8"))
            except ValueError:
                pass
            message = ""
            if isinstance(body, dict):
                message = str(body.get("message") or "")
            if not message:
                message = raw.decode("utf-8", "replace").strip()[:300] or str(e.reason)
            message = self._scrub(f"{what}: {message} (HTTP {e.code})")
            body = body if isinstance(body, dict) else None
            if e.code >= 500:
                raise TransientFailure(message) from None
            raise HTTPFailure(message, e.code, body) from None
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            reason = getattr(e, "reason", None) or e
            raise TransientFailure(self._scrub(f"{what}: {type(reason).__name__}: {reason}")
                                   ) from None
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            raise UploadError(f"{what}: the server's answer is not JSON") from None

    def call(self, method: str, path: str, params: Optional[Dict[str, Any]] = None,
             data: Optional[bytes] = None, content_type: Optional[str] = None,
             retry: bool = True) -> Any:
        """One request, retried on a transient failure; a 401 mints a fresh token once."""
        renewed = False
        attempt = 0
        while True:
            try:
                return self._once(method, path, params, data, content_type)
            except TransientFailure:
                if not retry or attempt >= len(RETRY_DELAYS):
                    raise
                time.sleep(RETRY_DELAYS[attempt])
                attempt += 1
            except HTTPFailure as e:
                if e.status != 401 or renewed or self._token is None:
                    raise
                renewed = True
                self.login()

    def json_call(self, method: str, path: str, body: Dict[str, Any]) -> Any:
        return self.call(method, path, data=json.dumps(body).encode("utf-8"),
                         content_type="application/json")

    def login(self) -> None:
        self._token = None
        try:
            # The key goes in a form body, never the URL, so it stays out of janus's access log.
            data = self.call("POST", "api_key/token",
                             data=urllib.parse.urlencode({"key": self._key}).encode("ascii"),
                             content_type="application/x-www-form-urlencoded")
        except HTTPFailure as e:
            raise UploadError(f"the API key was refused (HTTP {e.status}); is it an active "
                              "key of a janus admin?") from None
        try:
            self._token = data["authToken"]["token"]
        except (TypeError, KeyError):
            raise UploadError("POST api_key/token: no authToken in the answer") from None

    # -- files and folders

    def me(self) -> Dict[str, Any]:
        doc = self.call("GET", "user/me")
        if not isinstance(doc, dict) or "_id" not in doc:
            raise UploadError("GET user/me: the token does not belong to a user")
        return doc

    def user_folder(self, user_id: str, name: str) -> Optional[str]:
        docs = self.call("GET", "folder", params={
            "parentType": "user", "parentId": user_id, "name": name}) or []
        return docs[0]["_id"] if docs else None

    def items(self, folder_id: str) -> List[Dict[str, Any]]:
        return self.call("GET", "item", params={"folderId": folder_id, "limit": 0}) or []

    def item_files(self, item_id: str) -> List[Dict[str, Any]]:
        return self.call("GET", f"item/{item_id}/files", params={"limit": 0}) or []

    def start_upload(self, folder_id: str, name: str, size: int) -> str:
        doc = self.call("POST", "file", params={
            "parentType": "folder", "parentId": folder_id, "name": name, "size": size,
            "mimeType": MIME_TYPE})
        return doc["_id"]

    def upload_offset(self, upload_id: str) -> int:
        doc = self.call("GET", "file/offset", params={"uploadId": upload_id})
        return int((doc or {}).get("offset", 0))

    def send_chunk(self, upload_id: str, offset: int, data: bytes) -> Any:
        # Not retried here: the caller asks the server's offset before sending again.
        return self.call("POST", "file/chunk", params={"uploadId": upload_id, "offset": offset},
                         data=data, content_type="application/octet-stream", retry=False)


# ------------------------------------------------------------------------ steps


def find_folder(g: Girder, b: Bundle, folder_id: Optional[str] = None
                ) -> Tuple[str, Optional[str]]:
    """The folder to upload to (the admin's ``Private``, or ``folder_id``), and the id of a
    complete file of this bundle already in it, if there is one.

    A file there is reused only when ``<bundle>.upload.json`` names it with this bundle's
    sha256 (the client wrote that after the file's last chunk). A file of the same name and
    size proves nothing: two packagings of one version differ only in ``released_at``, so they
    have the same size. Any other item of the bundle's name is refused, never registered."""
    if not folder_id:
        me = g.me()
        folder_id = g.user_folder(me["_id"], UPLOAD_FOLDER)
        if not folder_id:
            raise UploadError(f"user {me.get('login', me['_id'])} has no {UPLOAD_FOLDER} folder; "
                              "give --folder-id")
    known = _read_state(b, g.api_url, folder_id).get("file_id")
    for item in g.items(folder_id):
        if item.get("name") != b.filename:
            continue
        files = g.item_files(item["_id"])
        if (known and len(files) == 1 and files[0].get("_id") == known
                and files[0].get("size") == b.size):
            return folder_id, known
        why = ("its file is not the one this client uploaded for this sha256"
               if len(files) == 1 and files[0].get("size") == b.size else
               f"{len(files)} file(s), sizes {[f.get('size') for f in files]}, this one {b.size}")
        raise _refuse(f"the upload folder already holds an item {b.filename} that this client "
                      f"cannot prove is this bundle (sha256 {b.sha256}): {why}. Registering it "
                      "could release a different bundle, and a release is permanent. Remove it "
                      "in Girder first, then run this command again")
    return folder_id, None


def _read_state(b: Bundle, api_url: str, folder_id: str) -> Dict[str, Any]:
    """``<bundle>.upload.json`` if it is for this bundle (sha256 and size), server and folder;
    else ``{}``. It holds ``upload_id`` while uploading and ``file_id`` once the file is whole."""
    try:
        state = json.loads(b.state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(state, dict):
        return {}
    if (state.get("api_url"), state.get("folder_id"), state.get("size"), state.get("sha256")) \
            != (api_url, folder_id, b.size, b.sha256):
        return {}
    out = {}
    for k in ("upload_id", "file_id"):
        v = state.get(k)
        if isinstance(v, str) and v:
            out[k] = v
    return out


def _save_state(b: Bundle, api_url: str, folder_id: str, upload_id: Optional[str] = None,
                file_id: Optional[str] = None) -> None:
    state: Dict[str, Any] = {"api_url": api_url, "folder_id": folder_id}
    if upload_id:
        state["upload_id"] = upload_id
    if file_id:
        state["file_id"] = file_id
    state.update(size=b.size, sha256=b.sha256)
    tmp = b.state_path.with_name(b.state_path.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, b.state_path)


def _leftover_file(b: Bundle) -> Optional[str]:
    """The finished ``file_id`` an earlier run's state file names for this bundle, if any."""
    try:
        state = json.loads(b.state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict) or state.get("sha256") != b.sha256:
        return None
    v = state.get("file_id")
    return v if isinstance(v, str) and v else None


def _clear_state(b: Bundle) -> None:
    try:
        b.state_path.unlink()
    except FileNotFoundError:
        pass


class _Progress:
    def __init__(self, total: int, err):
        self.total, self.err, self.next_pct = total, err, 5

    def __call__(self, done: int) -> None:
        pct = 100 * done // self.total if self.total else 100
        if pct >= self.next_pct or done >= self.total:
            print(f"model-release upload: {done / 2**20:.1f} / {self.total / 2**20:.1f} MiB "
                  f"({pct}%)", file=self.err, flush=True)
            self.next_pct = (pct // 5 + 1) * 5


def upload_bundle(g: Girder, b: Bundle, folder_id: str, chunk_size: int = CHUNK_BYTES,
                  err=None) -> Dict[str, Any]:
    """Upload (or resume) the zip into ``folder_id``. Returns Girder's file document."""
    err = err or sys.stderr
    upload_id = _read_state(b, g.api_url, folder_id).get("upload_id")
    offset = 0
    if upload_id:
        try:
            offset = g.upload_offset(upload_id)
            print(f"model-release upload: resuming at {offset / 2**20:.1f} MiB", file=err)
        except HTTPFailure as e:
            if e.status not in (400, 404):
                raise
            upload_id = None
    if not upload_id:
        upload_id = g.start_upload(folder_id, b.filename, b.size)
        _save_state(b, g.api_url, folder_id, upload_id)
        offset = 0

    floor = min(CHUNK_FLOOR_BYTES, chunk_size)
    progress = _Progress(b.size, err)
    failures = 0
    doc: Any = None
    with open(b.path, "rb") as f:
        while offset < b.size:
            f.seek(offset)
            data = f.read(chunk_size)
            try:
                doc = g.send_chunk(upload_id, offset, data)
            except HTTPFailure as e:
                if e.status == 413:
                    if chunk_size <= floor:
                        raise UploadError(TOO_LARGE_MESSAGE.format(floor=floor // 1024)
                                          ) from None
                    chunk_size = max(floor, chunk_size // 2)
                    print(f"model-release upload: HTTP 413, chunks now {chunk_size // 1024} KiB",
                          file=err)
                    offset = g.upload_offset(upload_id)
                    continue
                if e.status == 400 and GIRDER_CHUNK_TOO_SMALL in str(e):
                    raise UploadError(CHUNK_MINIMUM_MESSAGE.format(
                        server=GIRDER_CHUNK_TOO_SMALL + ".")) from None
                # Perhaps the server holds more than we think (an answer lost earlier).
                server_offset = g.upload_offset(upload_id)
                if server_offset == offset:
                    raise
                offset = server_offset
                continue
            except TransientFailure as e:
                failures += 1
                if failures > len(RETRY_DELAYS):
                    raise UploadError(f"{e}; gave up after {failures} tries. Run the same "
                                      "command again to resume.") from None
                print(f"model-release upload: {e}; retrying", file=err)
                time.sleep(RETRY_DELAYS[failures - 1])
                offset = g.upload_offset(upload_id)
                continue
            failures = 0
            offset += len(data)
            progress(offset)

    if not isinstance(doc, dict) or "_id" not in doc or doc.get("size") != b.size:
        raise UploadError("the server did not return the finished file after the last chunk; "
                          "run the same command again to resume")
    # Kept until register succeeds: the only proof that this file is this bundle.
    _save_state(b, g.api_url, folder_id, file_id=doc["_id"])
    return doc


def find_release(g: Girder, name: str, version: str) -> Optional[Dict[str, Any]]:
    """``name@version`` from ``GET inference/models``, or None."""
    data = g.call("GET", "inference/models")
    if isinstance(data, dict):  # tolerate {"models": [...]} as well as a bare list
        data = next((v for v in data.values() if isinstance(v, list)), [])
    for rec in data or []:
        if isinstance(rec, dict) and (rec.get("name"), rec.get("version")) == (name, version):
            return rec
    return None


def refusal(body: Dict[str, Any]) -> Dict[str, Any]:
    """``{code, message, errors, existing}`` from a refusal body. #450 sends Girder's error body
    with the inference fields under ``extra`` (``extra.code``, ``extra.detail.errors``,
    ``extra.detail.existing``); a flat ``{code, message, errors, existing}`` is read as well."""
    extra = body.get("extra") if isinstance(body.get("extra"), dict) else {}
    detail = extra.get("detail") if isinstance(extra.get("detail"), dict) else {}
    return {"code": extra.get("code") or body.get("code"),
            "message": extra.get("message") or body.get("message"),
            "errors": detail.get("errors") or body.get("errors"),
            "existing": detail.get("existing") or body.get("existing")}


def _different_release(b: Bundle, existing: Dict[str, Any]) -> UploadError:
    return UploadError(f"{b.name} {b.version} is already registered with sha256 "
                       f"{existing.get('sha256')}, not this bundle's {b.sha256}; a released "
                       "version never changes, so release a new version")


def require_admin(g: Girder) -> None:
    """Refuse a key that is not a Girder admin's before anything else: the server's register
    would refuse it (``not_an_inference_admin``), but only after the whole upload, and the
    registered-release check (open to model users) would otherwise report success for it."""
    me = g.me()
    if me.get("admin") is False:
        raise UploadError(f"not_an_inference_admin: {me.get('login') or 'this account'} is not "
                          "a Girder admin, and only an admin may register a model; nothing "
                          "was uploaded. Use a janus admin's API key")


def already_registered(g: Girder, b: Bundle, out=None, err=None) -> bool:
    """D68 part 3 (#461): before any byte is uploaded, ask the server whether ``name@version``
    is registered. With this sha256, print its record and return True (nothing to upload, so
    nothing is left in Private); with another, refuse; unregistered, return False."""
    out, err = out or sys.stdout, err or sys.stderr
    existing = find_release(g, b.name, b.version)
    if existing is None:
        return False
    if existing.get("sha256") != b.sha256:
        raise _different_release(b, existing)
    print(f"model-release upload: {b.name} {b.version} is already registered with this "
          "sha256; nothing uploaded", file=err)
    print(json.dumps(existing, indent=2), file=out)
    return True


def register(g: Girder, b: Bundle, file_id: str, out=None, err=None) -> int:
    """``POST inference/models`` (#444/#445). Prints the record; returns an exit code."""
    out, err = out or sys.stdout, err or sys.stderr
    body = {"name": b.name, "version": b.version, "file_id": file_id}
    try:
        record = g.json_call("POST", "inference/models", body)
    except HTTPFailure as e:
        r = refusal(e.body)
        code, message = r["code"], r["message"] or str(e)
        if e.status == 409 and code == "duplicate_release":
            existing = r["existing"] or find_release(g, b.name, b.version) or {}
            if existing.get("sha256") == b.sha256:
                print(f"model-release upload: {b.name} {b.version} already registered "
                      "with this sha256", file=err)
                print(json.dumps(existing, indent=2), file=out)
                return EXIT_OK
            raise _different_release(b, existing) from None
        if e.status in (400, 403, 409):
            errors = r["errors"]
            detail = "".join(f"\n  {x}" for x in errors) if isinstance(errors, list) else ""
            raise UploadError(f"registering refused (HTTP {e.status}): "
                              f"{code or 'no code'}: {message}{detail}") from None
        raise
    if not isinstance(record, dict) or record.get("sha256") != b.sha256:
        got = record.get("sha256") if isinstance(record, dict) else None
        raise UploadError(f"the server registered sha256 {got}, but this bundle's is {b.sha256}")
    print(json.dumps(record, indent=2), file=out)
    return EXIT_OK


def run(bundle_path, api_url: str, key: str, do_register: bool = True,
        chunk_size: int = CHUNK_BYTES, folder_id: Optional[str] = None,
        out=None, err=None) -> int:
    out, err = out or sys.stdout, err or sys.stderr
    api_url = check_api_url(api_url)
    b = verify_bundle(bundle_path)
    print(f"model-release upload: {b.filename} verified ({b.size} bytes, sha256 {b.sha256})",
          file=err)
    g = Girder(api_url, key)
    g.login()
    require_admin(g)
    if already_registered(g, b, out, err):
        leftover = _leftover_file(b)
        if leftover:
            print(f"model-release upload: {b.state_path.name} names file {leftover}, from an "
                  "earlier upload that was not the registered one; delete it in Girder if it "
                  "is still in your Private folder", file=err)
        _clear_state(b)
        return EXIT_OK
    folder_id, file_id = find_folder(g, b, folder_id)
    if file_id:
        print(f"model-release upload: {b.filename} with this sha256 is already uploaded "
              f"(file {file_id})", file=err)
    else:
        file_id = upload_bundle(g, b, folder_id, chunk_size, err)["_id"]
        print(f"model-release upload: uploaded (file {file_id})", file=err)
    if not do_register:
        print(json.dumps({"name": b.name, "version": b.version, "file_id": file_id,
                          "size": b.size, "sha256": b.sha256}, indent=2), file=out)
        return EXIT_OK
    code = register(g, b, file_id, out, err)
    if code == EXIT_OK:
        _clear_state(b)
    return code


# ------------------------------------------------------------------------ CLI


def _chunk_size(text: str) -> int:
    try:
        n = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of bytes") from None
    if not 1024 <= n <= 1 << 30:
        raise argparse.ArgumentTypeError("chunk size must be 1024 bytes .. 1 GiB")
    return n


def add_parser(subparsers) -> argparse.ArgumentParser:
    p = subparsers.add_parser(
        "upload", help="upload a bundle to janus and register it as an inference model",
        description=__doc__.split("\n\n")[0])
    p.add_argument("bundle", help="<name>-<version>.zip from `model-release package`")
    p.add_argument("--api-url", default=DEFAULT_API_URL, help=f"default {DEFAULT_API_URL}")
    p.add_argument("--api-key-file", metavar="PATH",
                   help=f"a file holding a janus admin API key (or set ${ENV_KEY})")
    p.add_argument("--folder-id", metavar="ID",
                   help=f"Girder folder to upload to (default: your {UPLOAD_FOLDER} folder)")
    p.add_argument("--no-register", action="store_true",
                   help="upload only; do not POST inference/models")
    p.add_argument("--chunk-size", type=_chunk_size, default=CHUNK_BYTES,
                   help=argparse.SUPPRESS)
    p.set_defaults(func=run_cli)
    return p


def run_cli(args) -> int:
    key = None
    try:
        key = read_api_key(args.api_key_file)
        return run(args.bundle, args.api_url, key, do_register=not args.no_register,
                   chunk_size=args.chunk_size, folder_id=args.folder_id)
    except UploadError as e:
        message = str(e)
        if key:
            message = message.replace(key, "<redacted>")
        print(f"model-release upload: {message}", file=sys.stderr)
        return e.exit_code
    except KeyboardInterrupt:
        print("model-release upload: interrupted; run the same command again to resume",
              file=sys.stderr)
        return EXIT_FAIL
