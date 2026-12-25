"""A fake Girder + inference plugin server and a tiny fake model bundle (#444, #446).

Shared by the pytest suites (``tests/test_inference_*.py``) and the in-Slicer
self-test (``tests/slicer_selftest_inference.py``), so it is standard library only
and Python 3.9-clean. It implements just enough of the #444 contract, on
``http://127.0.0.1:<port>/api/v1``, in a thread:

* Girder core: ``GET user/authentication`` (HTTP basic auth), ``GET user/me``,
  ``POST api_key``, ``DELETE api_key/{id}``, ``POST api_key/token``;
* ``GET inference/project``, ``GET inference/models``;
* ``GET inference/models/{name}/{version}/download`` with ``Range: bytes=N-`` and
  ``206`` (or ``200`` when ``ignoreRange``), and an optional cut after N bytes to
  test a resumed download;
* 403 ``not_an_inference_user`` for anyone outside ``inference-users``, flat
  (``{code, message}``) by default or nested in Girder's ``extra``.

Usage::

    with FakeInferenceServer() as server:
        bundle = buildModelBundle(tmpdir)
        server.addModel(bundle)
        client = InferenceClient(server.url)
        client.login("alice", "pw")
"""

import base64
import collections
import hashlib
import io
import json
import os
import pickle
import re
import threading
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

NOT_AN_INFERENCE_USER = "not_an_inference_user"

#: Users of a fresh fake server: ``login -> (password, inference member?)``.
DEFAULT_USERS = {
    "alice": ("alice-pw", True),
    "bob": ("bob-pw", False),
}


def sha256Bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ----------------------------------------------------------------- the bundle


class FakeBundle:
    """A built bundle: the zip's bytes, its manifest and the list entry fields."""

    def __init__(self, zipPath: str, manifest: Dict[str, Any], status: str = "current",
                 releasedAt: str = "2026-12-25T00:00:00Z") -> None:
        self.zipPath = zipPath
        self.manifest = manifest
        self.status = status
        self.releasedAt = releasedAt
        with open(zipPath, "rb") as handle:
            self.data = handle.read()
        self.sha256 = sha256Bytes(self.data)
        self.size = len(self.data)
        self.fileId = uuid.uuid4().hex[:24]

    @property
    def name(self) -> str:
        return self.manifest["name"]

    @property
    def version(self) -> str:
        return self.manifest["version"]

    def listEntry(self) -> Dict[str, Any]:
        """The row ``GET inference/models`` returns for this bundle."""
        row = dict(self.manifest)
        row.update({"status": self.status, "released_at": self.releasedAt,
                    "size_bytes": self.size, "sha256": self.sha256, "file_id": self.fileId})
        return row


class _UnsafeGlobal:
    """Pickles as a call to ``os.system``. It is only ever pickled here, never loaded."""

    def __reduce__(self):  # type: ignore[no-untyped-def]
        return (os.system, ("echo this checkpoint ran code",))


def fakeCheckpoint(fold: str, unsafe: bool = False, padding: int = 0) -> bytes:
    """A tiny file laid out like a PyTorch zip checkpoint (``<dir>/data.pkl`` plus
    ``version``), whose pickle uses only allowlisted globals, or ``os.system`` when
    ``unsafe``. ``padding`` random bytes go in as tensor data (``data/0``), to make
    the file large. Built with the standard library: the self-test runs without torch."""
    state = collections.OrderedDict([("fold", fold), ("weights", [0.0] * 8)])
    payload = {"network_weights": state, "trainer_name": "nnUNetTrainer"}
    if unsafe:
        payload["init_args"] = _UnsafeGlobal()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("checkpoint_final/data.pkl", pickle.dumps(payload, protocol=2))
        zf.writestr("checkpoint_final/version", b"3\n")
        if padding:
            zf.writestr("checkpoint_final/data/0", os.urandom(padding))
    return out.getvalue()


def buildModelBundle(destDir: str, name: str = "tinymodel", version: str = "1.0.0",
                     labels: Optional[Dict[str, str]] = None,
                     colors: Optional[Dict[str, Any]] = None,
                     decode: str = "argmax", folds: Any = None,
                     minModuleVersion: str = "0.1.0", minVramGb: float = 0.5,
                     nnunetVersion: str = "2.5.1", status: str = "current",
                     releasedAt: str = "2026-12-25T00:00:00Z",
                     extraFiles: Optional[Dict[str, bytes]] = None,
                     listExtraFiles: bool = True,
                     corruptFile: Optional[str] = None,
                     omitFromZip: Optional[str] = None,
                     unsafeCheckpoint: bool = False,
                     checkpointPadding: int = 0,
                     manifestOverrides: Optional[Dict[str, Any]] = None) -> FakeBundle:
    """A tiny nnU-Net v2 bundle zip in ``destDir`` with correct sha256s.

    ``extraFiles`` are added to the zip (and to ``files`` unless
    ``listExtraFiles=False``). ``corruptFile`` names a file whose bytes in the zip
    differ from its listed sha256. ``omitFromZip`` names a listed file left out.
    ``unsafeCheckpoint`` makes each checkpoint's pickle import ``os.system``, with a
    correct sha256 (a bundle that is intact but would run code). ``checkpointPadding``
    makes each checkpoint that many bytes larger.
    """
    labels = labels or {"1": "vessel", "2": "heart"}
    if colors is None:
        # #444 settled: [r, g, b] ints 0..255, keyed like labels.
        palette = ([224, 64, 48], [80, 160, 220], [90, 180, 90], [230, 200, 60])
        colors = {k: palette[i % len(palette)] for i, k in enumerate(sorted(labels, key=int))}
    folds = [0] if folds is None else folds
    if folds == "all":
        folds = ["all"]
    dataset, trainer, plans, config = "Dataset900_Tiny", "nnUNetTrainer", "nnUNetPlans", \
        "3d_fullres"
    folder = "nnunet_results/{}/{}__{}__{}".format(dataset, trainer, plans, config)
    foldNames = ["fold_all"] if folds == "all" or folds == ["all"] else [
        "fold_{}".format(f) for f in folds]
    contents = {
        "MODEL_CARD.md": "# {} {}\n\nA tiny fake model for tests.\n".format(
            name, version).encode("utf-8"),
        folder + "/plans.json": json.dumps({"plans_name": plans}).encode("utf-8"),
        folder + "/dataset.json": json.dumps({
            "labels": dict({"background": 0}, **{v: int(k) for k, v in labels.items()}),
            "channel_names": {"0": "CT"}, "file_ending": ".nii.gz"}).encode("utf-8"),
        folder + "/dataset_fingerprint.json": b"{}",
    }
    for fold in foldNames:
        contents["{}/{}/checkpoint_final.pth".format(folder, fold)] = fakeCheckpoint(
            fold, unsafe=unsafeCheckpoint, padding=checkpointPadding)
    files = {path: sha256Bytes(data) for path, data in contents.items()}
    for path, data in (extraFiles or {}).items():
        contents[path] = data
        if listExtraFiles:
            files[path] = sha256Bytes(data)
    if corruptFile is not None:
        contents[corruptFile] = contents[corruptFile] + b"tampered"
    manifest = {
        "name": name, "version": version, "title": "Tiny {}".format(name),
        "description": "A tiny fake model for tests.", "released_at": releasedAt,
        "framework": "nnunetv2", "nnunet_version": nnunetVersion, "dataset": dataset,
        "trainer": trainer, "plans": plans, "configuration": config, "folds": folds,
        "checkpoint": "checkpoint_final.pth", "labels": labels, "colors": colors,
        "inputs": {"modality": "CT", "spacing_note": "any spacing"},
        "decode": decode, "min_module_version": minModuleVersion,
        "min_vram_gb": minVramGb, "license": "test only", "model_card": "MODEL_CARD.md",
        "files": files,
    }
    manifest.update(manifestOverrides or {})
    os.makedirs(destDir, exist_ok=True)
    zipPath = os.path.join(destDir, "{}-{}.zip".format(name, version))
    with zipfile.ZipFile(zipPath, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("model.json", json.dumps(manifest, indent=1))
        for path, data in sorted(contents.items()):
            if path == omitFromZip:
                continue
            zf.writestr(path, data)
    return FakeBundle(zipPath, manifest, status=status, releasedAt=releasedAt)


# ----------------------------------------------------------------- the server


class _State:
    def __init__(self, users: Dict[str, Tuple[str, bool]]) -> None:
        self.lock = threading.Lock()
        self.users = {}  # login -> {"_id", "login", "password", "member", "admin"}
        for login, (password, member) in users.items():
            self.addUser(login, password, member)
        self.tokens = {}  # token -> login
        self.apiKeys = {}  # key -> {"_id", "key", "login", "name", "active"}
        self.models = []  # type: List[FakeBundle]
        self.project = {"protocol": 1, "server_version": "0.1.0",
                        "module": {"min_version": "0.1.0", "latest_version": "0.1.0"}}
        self.refusalStyle = "flat"
        self.ignoreRange = False
        self.cutAfterBytes = None  # type: Optional[int]
        self.requests = []  # type: List[Dict[str, Any]]
        self.downloads = []  # type: List[Dict[str, Any]]

    def addUser(self, login: str, password: str, member: bool, admin: bool = False) -> None:
        self.users[login] = {"_id": uuid.uuid4().hex[:24], "login": login,
                             "password": password, "member": member, "admin": admin,
                             "firstName": login.title(), "lastName": "Test"}


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "FakeInference/1"

    # The ThreadingHTTPServer carries the shared state.
    @property
    def state(self) -> _State:
        return self.server.state  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass

    # ---------------------------------------------------------- plumbing

    def _send(self, status: int, body: Any = None, headers: Optional[Dict[str, str]] = None,
              raw: Optional[bytes] = None) -> None:
        data = raw if raw is not None else (b"" if body is None else
                                            json.dumps(body).encode("utf-8"))
        self.send_response(status)
        if raw is None:
            self.send_header("Content-Type", "application/json")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _refuse(self, status: int, code: str, message: str) -> None:
        if self.state.refusalStyle == "extra":
            body = {"message": message, "type": "rest",
                    "extra": {"segqueueError": code, "message": message}}
        else:
            body = {"code": code, "message": message}
        self._send(status, body)

    def _user(self) -> Optional[Dict[str, Any]]:
        token = self.headers.get("Girder-Token") or ""
        with self.state.lock:
            login = self.state.tokens.get(token)
            return self.state.users.get(login) if login else None

    def _newToken(self, login: str) -> Dict[str, Any]:
        token = uuid.uuid4().hex
        with self.state.lock:
            self.state.tokens[token] = login
        return {"token": token, "expires": "2099-01-01T00:00:00Z", "scope": ["core.user_auth"]}

    @staticmethod
    def _public(user: Dict[str, Any]) -> Dict[str, Any]:
        return {k: v for k, v in user.items() if k not in ("password", "member")}

    def _route(self) -> Tuple[str, Dict[str, List[str]]]:
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/v1"):
            path = path[len("/api/v1"):]
        return path.strip("/"), parse_qs(parsed.query)

    def _record(self, path: str) -> None:
        with self.state.lock:
            self.state.requests.append({"method": self.command, "path": path,
                                        "headers": dict(self.headers.items())})

    def _drainBody(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    # ------------------------------------------------------------ routes

    def do_GET(self) -> None:  # noqa: N802
        path, query = self._route()
        self._record(path)
        if path == "user/authentication":
            return self._authenticate()
        if path == "user/me":
            user = self._user()
            return self._send(200, self._public(user) if user else None)
        if path.startswith("inference/"):
            return self._inference(path, query)
        self._send(404, {"message": "No such route: {}".format(path), "type": "rest"})

    def do_POST(self) -> None:  # noqa: N802
        path, query = self._route()
        self._record(path)
        body = self._drainBody()
        if path == "api_key/token":
            if "key" in query:  # Girder would take it, but it must never be in a URL
                return self._send(400, {"message": "API key in the URL.", "type": "rest"})
            form = parse_qs(body.decode("utf-8", "replace"))
            key = (form.get("key") or [""])[0]
            with self.state.lock:
                doc = self.state.apiKeys.get(key)
            if not doc or not doc["active"]:
                return self._send(400, {"message": "Invalid API key.", "type": "rest"})
            return self._send(200, {"authToken": self._newToken(doc["login"])})
        if path == "api_key":
            user = self._user()
            if user is None:
                return self._send(401, {"message": "You must be logged in.", "type": "access"})
            key = uuid.uuid4().hex + uuid.uuid4().hex[:8]
            doc = {"_id": uuid.uuid4().hex[:24], "key": key, "login": user["login"],
                   "name": (query.get("name") or [""])[0], "active": True,
                   "tokenDuration": (query.get("tokenDuration") or [""])[0]}
            with self.state.lock:
                self.state.apiKeys[key] = doc
            return self._send(200, {k: v for k, v in doc.items() if k != "login"})
        self._send(404, {"message": "No such route: {}".format(path), "type": "rest"})

    def do_DELETE(self) -> None:  # noqa: N802
        path, _query = self._route()
        self._record(path)
        self._drainBody()
        match = re.match(r"^api_key/([^/]+)$", path)
        if match:
            user = self._user()
            if user is None:
                return self._send(401, {"message": "You must be logged in.", "type": "access"})
            with self.state.lock:
                for key, doc in list(self.state.apiKeys.items()):
                    if doc["_id"] == match.group(1) and doc["login"] == user["login"]:
                        del self.state.apiKeys[key]
                        return self._send(200, {"message": "Deleted API key."})
            return self._send(400, {"message": "Invalid key id.", "type": "rest"})
        self._send(404, {"message": "No such route: {}".format(path), "type": "rest"})

    def _authenticate(self) -> None:
        header = self.headers.get("Authorization") or ""
        login = password = ""
        if header.lower().startswith("basic "):
            try:
                login, password = base64.b64decode(header[6:]).decode("utf-8").split(":", 1)
            except (ValueError, UnicodeDecodeError):
                pass
        with self.state.lock:
            user = self.state.users.get(login)
        if user is None or user["password"] != password:
            return self._send(401, {"message": "Login failed.", "type": "access"})
        self._send(200, {"user": self._public(user), "authToken": self._newToken(login)})

    def _inference(self, path: str, query: Dict[str, List[str]]) -> None:
        user = self._user()
        if user is None:
            return self._send(401, {"message": "You must be logged in.", "type": "access"})
        if not (user["member"] or user["admin"]):
            return self._refuse(403, NOT_AN_INFERENCE_USER,
                                "You are not a member of inference-users.")
        if path == "inference/project":
            with self.state.lock:
                return self._send(200, json.loads(json.dumps(self.state.project)))
        if path == "inference/models":
            with self.state.lock:
                rows = [m.listEntry() for m in self.state.models]
            rows.sort(key=lambda r: r.get("released_at") or "", reverse=True)
            return self._send(200, rows)
        match = re.match(r"^inference/models/([^/]+)/([^/]+)/download$", path)
        if match:
            return self._download(user, unquote(match.group(1)), unquote(match.group(2)))
        self._send(404, {"message": "No such route: {}".format(path), "type": "rest"})

    def _download(self, user: Dict[str, Any], name: str, version: str) -> None:
        with self.state.lock:
            bundle = next((m for m in self.state.models
                           if m.name == name and m.version == version), None)
            cut = self.state.cutAfterBytes
            self.state.cutAfterBytes = None
            ignoreRange = self.state.ignoreRange
        if bundle is None:
            return self._refuse(404, "no_such_model", "No model {}@{}.".format(name, version))
        data = bundle.data
        start = 0
        rangeHeader = self.headers.get("Range") or ""
        match = re.match(r"^bytes=(\d+)-$", rangeHeader.strip())
        status = 200
        headers = {"Content-Type": "application/zip", "Accept-Ranges": "bytes",
                   "Content-Disposition": 'attachment; filename="{}-{}.zip"'.format(
                       name, version)}
        if match and not ignoreRange:
            start = int(match.group(1))
            if start >= len(data):
                headers["Content-Range"] = "bytes */{}".format(len(data))
                return self._send(416, {"message": "Range not satisfiable"}, headers=headers)
            status = 206
            headers["Content-Range"] = "bytes {}-{}/{}".format(start, len(data) - 1, len(data))
        body = data[start:]
        with self.state.lock:
            self.state.downloads.append({"user": user["login"], "model": name,
                                         "version": version, "start": start,
                                         "status": status})
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if cut is not None and cut < len(body):
            # Send part of the body, then drop the connection.
            self.wfile.write(body[:cut])
            self.wfile.flush()
            self.close_connection = True
            return
        self.wfile.write(body)


class FakeInferenceServer:
    """The fake server on ``127.0.0.1`` in a daemon thread. ``url`` has no ``/api/v1``."""

    def __init__(self, users: Optional[Dict[str, Tuple[str, bool]]] = None,
                 host: str = "127.0.0.1", port: int = 0) -> None:
        self.state = _State(dict(DEFAULT_USERS if users is None else users))
        self.httpd = ThreadingHTTPServer((host, port), _Handler)
        self.httpd.daemon_threads = True
        self.httpd.state = self.state  # type: ignore[attr-defined]
        self.thread = None  # type: Optional[threading.Thread]

    @property
    def url(self) -> str:
        host, port = self.httpd.server_address[:2]
        return "http://{}:{}".format(host, port)

    def start(self) -> "FakeInferenceServer":
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def __enter__(self) -> "FakeInferenceServer":
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.stop()

    # --------------------------------------------------------- test controls

    def addModel(self, bundle: FakeBundle) -> FakeBundle:
        with self.state.lock:
            self.state.models.append(bundle)
        return bundle

    def addUser(self, login: str, password: str, member: bool = True) -> None:
        with self.state.lock:
            self.state.addUser(login, password, member)

    def setMember(self, login: str, member: bool) -> None:
        with self.state.lock:
            self.state.users[login]["member"] = member

    def expireTokens(self) -> None:
        """Every session token stops working (API keys still mint new ones)."""
        with self.state.lock:
            self.state.tokens.clear()

    def setProject(self, **fields: Any) -> None:
        with self.state.lock:
            self.state.project.update(fields)

    def setModuleVersions(self, minVersion: str, latestVersion: Optional[str] = None) -> None:
        with self.state.lock:
            self.state.project["module"] = {"min_version": minVersion,
                                            "latest_version": latestVersion or minVersion}

    def cutNextDownloadAfter(self, nbytes: int) -> None:
        """The next download sends ``nbytes`` of its body, then drops the connection."""
        with self.state.lock:
            self.state.cutAfterBytes = nbytes

    def setIgnoreRange(self, ignore: bool = True) -> None:
        with self.state.lock:
            self.state.ignoreRange = ignore

    def setRefusalStyle(self, style: str) -> None:
        """``"flat"`` (``{code, message}``) or ``"extra"`` (Girder's nested form)."""
        with self.state.lock:
            self.state.refusalStyle = style

    @property
    def requests(self) -> List[Dict[str, Any]]:
        with self.state.lock:
            return list(self.state.requests)

    @property
    def downloads(self) -> List[Dict[str, Any]]:
        with self.state.lock:
            return list(self.state.downloads)

    @property
    def apiKeys(self) -> Dict[str, Dict[str, Any]]:
        with self.state.lock:
            return dict(self.state.apiKeys)


def bundleBytes(manifest: Dict[str, Any], contents: Dict[str, bytes]) -> bytes:
    """A zip in memory from a manifest and files (for hand-made bad bundles)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("model.json", json.dumps(manifest))
        for path, data in contents.items():
            zf.writestr(path, data)
    return buffer.getvalue()
