"""HTTP client for Girder login and the inference plugin's routes (#444, D66).
No Slicer, no Qt, no VTK.

Modelled on ``SegQueue14Lib/client.py`` (and for the same reason not girder-client,
which needs Python 3.10 while Slicer 5.8 ships 3.9): Girder's own login routes,
the D62 saved-login API key flow, and the read-only inference routes:

* ``GET inference/project``: the protocol and the module versions the server wants;
* ``GET inference/models``: every released model (manifest plus status, size, hash);
* ``GET inference/models/{name}/{version}/download``: the bundle zip, resumable with
  ``Range: bytes=N-`` when the server answers ``206``.

Nothing here uploads anything. The CT never leaves the computer: the only request
bodies this client sends are Girder's API key parameters.

Anyone who is not in ``inference-users`` is refused with 403 ``not_an_inference_user``
(nested in ``extra``, as SegQueue does, or flat as ``code``). Both arrive here as
``InferenceError(code=NOT_AN_INFERENCE_USER)``, and so does any 403 from
``inference/project``, so the panel can show its plain "no access" message.
"""

import json
import os
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import quote, urlsplit

import requests

#: The project's server, shown on a fresh install.
DEFAULT_SERVER_URL = "https://janus.bradensbay.com"
#: The inference protocol this client speaks.
PROTOCOL_VERSION = 1
PROTOCOL_HEADER = "Inference-Protocol"
CLIENT_VERSION_HEADER = "Inference-Client-Version"

#: Route paths, relative to ``<server>/api/v1``.
PROJECT_PATH = "inference/project"
MODELS_PATH = "inference/models"

#: Refusal codes (#444).
NOT_AN_INFERENCE_USER = "not_an_inference_user"
NO_SUCH_MODEL = "no_such_model"
#: The client's own code for a download the user cancelled (the ``.part`` is kept).
CANCELLED = "cancelled"
#: The client's own code for a server address that is neither https nor http.
INSECURE_URL = "insecure_url"
#: The client's own code for a redirect, which is never followed.
REDIRECTED = "redirected"

#: What a logged-in user outside ``inference-users`` is told.
NO_ACCESS_MESSAGE = ("You don't have access to models. Ask the project lead to add "
                     "your account to the model users.")

TIMEOUT = (10, 120)
#: Read size while streaming. A dropped connection loses at most the chunk being
#: read, so the ``.part`` a resume starts from is never more than this behind.
CHUNK_BYTES = 64 * 1024

#: Girder core's route that turns an API key into a token.
API_KEY_TOKEN_PATH = "api_key/token"
#: A saved login's key has full user scope (see SegQueue14Lib/client.py, D62).
API_KEY_SCOPE = None
API_KEY_TOKEN_DAYS = 1

#: ``progress(bytesDone, bytesTotal)``; total is 0 when the server sent no length.
Progress = Optional[Callable[[int, int], None]]


class InferenceError(RuntimeError):
    """Anything that went wrong talking to the server, with usable text.

    ``code`` is the server's refusal code (``not_an_inference_user``...) or the
    client's own (``cancelled``), else None. ``status`` is the HTTP status when
    there was a response, None when the server could not be reached.
    """

    def __init__(self, message: str, code: Optional[str] = None,
                 status: Optional[int] = None,
                 detail: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.detail = detail if detail is not None else {}

    @property
    def noAccess(self) -> bool:
        return self.code == NOT_AN_INFERENCE_USER


#: Schemes a server address may use. Plain http is allowed for any host (D76); the
#: panel asks before the first login to such a server and warns while logged in.
SCHEMES = ("https", "http")


def normalizeServerUrl(serverUrl: Optional[str]) -> str:
    """``"janus.example.com/"`` -> ``"https://janus.example.com/api/v1"``.

    An address without a scheme gets ``https://``. ``http://`` is kept as typed, for
    any host (D76). Raises ``InferenceError`` (``INSECURE_URL``) for any other
    scheme, or for an address without a host.
    """
    url = (serverUrl or "").strip() or DEFAULT_SERVER_URL
    if "://" not in url:
        url = "https://" + url
    url = url.rstrip("/")
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if not host or scheme not in SCHEMES:
        raise InferenceError(
            "The server address must start with https:// (or http://).",
            code=INSECURE_URL)
    if not url.endswith("/api/v1"):
        url += "/api/v1"
    return url


def isPlainHttp(serverUrl: Optional[str]) -> bool:
    """Whether the address, once normalized, is plain http (unencrypted).
    False for an address ``normalizeServerUrl`` refuses."""
    try:
        url = normalizeServerUrl(serverUrl)
    except InferenceError:
        return False
    return urlsplit(url).scheme.lower() == "http"


def refusalCode(body: Any) -> Optional[str]:
    """The structured refusal code in an error body, in any of its shapes:
    ``{"code"}``, ``{"segqueueError"}``, or either inside Girder's ``extra``."""
    if not isinstance(body, dict):
        return None
    for payload in (body, body.get("extra")):
        if not isinstance(payload, dict):
            continue
        for key in ("segqueueError", "code"):
            value = payload.get(key)
            if isinstance(value, str) and value:
                return value
    return None


def _unlinkQuietly(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


class InferenceClient:
    """One session against one server. Tokens live in memory only."""

    def __init__(self, serverUrl: Optional[str] = None,
                 session: Optional[requests.Session] = None,
                 moduleVersion: str = "0.1.0") -> None:
        self.serverUrl = normalizeServerUrl(serverUrl)
        self.session = session or requests.Session()
        self.moduleVersion = moduleVersion
        self.token = None  # type: Optional[str]
        self.user = None  # type: Optional[Dict[str, Any]]
        #: The saved login's API key (D62), held only after ``loginWithApiKey``,
        #: to mint a fresh short-lived token on 401.
        self.apiKey = None  # type: Optional[str]

    @property
    def baseUrl(self) -> str:
        """The server address without ``/api/v1``, as the user typed it."""
        return self.serverUrl[:-len("/api/v1")]

    def detached(self) -> "InferenceClient":
        """The same login with its own HTTP session, for a worker thread."""
        other = InferenceClient(self.serverUrl, moduleVersion=self.moduleVersion)
        other.token = self.token
        other.user = self.user
        other.apiKey = self.apiKey
        return other

    # ------------------------------------------------------------- plumbing

    def _headers(self) -> Dict[str, str]:
        headers = {
            PROTOCOL_HEADER: str(PROTOCOL_VERSION),
            CLIENT_VERSION_HEADER: self.moduleVersion or "dev",
        }
        if self.token:
            headers["Girder-Token"] = self.token
        return headers

    def _request(self, method: str, path: str, stream: bool = False,
                 _retried: bool = False, **kwargs: Any) -> requests.Response:
        url = "{}/{}".format(self.serverUrl, path.lstrip("/"))
        kwargs.setdefault("timeout", TIMEOUT)
        extraHeaders = kwargs.pop("headers", None)
        headers = self._headers()
        headers.update(extraHeaders or {})
        # Never follow a redirect: requests strips only Authorization when the host
        # changes, so Girder-Token would go to wherever a 3xx points. Girder's API
        # does not redirect, so a 3xx is refused below.
        kwargs["allow_redirects"] = False
        try:
            response = self.session.request(method, url, headers=headers,
                                            stream=stream, **kwargs)
        except requests.RequestException as exc:
            raise InferenceError(
                "Could not reach the server at {}.\n{}\n\nCheck your internet "
                "connection and try again.".format(self.baseUrl, exc)) from exc

        if (response.status_code == 401 and self.apiKey and not _retried
                and path.lstrip("/") != API_KEY_TOKEN_PATH):
            expired = self._error(response, path)
            response.close()
            try:
                self._tokenFromApiKey(self.apiKey)
            except InferenceError as exc:
                raise expired from exc
            return self._request(method, path, stream=stream, _retried=True,
                                 headers=extraHeaders, **kwargs)
        if response.status_code >= 400:
            error = self._error(response, path)
            response.close()
            raise error
        if 300 <= response.status_code < 400:
            status = response.status_code
            response.close()
            raise InferenceError(
                "The server at {} answered with a redirect (HTTP {}), which is not "
                "followed. Check the server address.".format(self.baseUrl, status),
                code=REDIRECTED, status=status)
        return response

    def _error(self, response: requests.Response, path: str = "") -> InferenceError:
        status = response.status_code
        try:
            body = response.json()
        except ValueError:
            body = None
        code = refusalCode(body)
        message = ""
        if isinstance(body, dict):
            message = str(body.get("message") or "")
            if not message and isinstance(body.get("extra"), dict):
                message = str(body["extra"].get("message") or "")
        if code == NOT_AN_INFERENCE_USER or (
                status == 403 and path.lstrip("/").startswith(PROJECT_PATH)):
            return InferenceError(NO_ACCESS_MESSAGE, code=NOT_AN_INFERENCE_USER,
                                  status=status, detail=body if isinstance(body, dict) else {})
        if status == 401 and path.lstrip("/").startswith("user/authentication"):
            return InferenceError("Login failed. Check your username and password.",
                                  code=code, status=status)
        if status == 401:
            message = "Your session has expired. Log in again."
            return InferenceError(message, code=code, status=status)
        if not message:
            message = (response.text or "")[:400] or str(response.reason or "")
        return InferenceError("{} (HTTP {})".format(message, status), code=code,
                              status=status, detail=body if isinstance(body, dict) else {})

    def _json(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self._request(method, path, **kwargs)
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise InferenceError(
                "The server returned something that is not JSON from {}. This usually "
                "means a proxy or captive portal is in the way.".format(path)) from exc

    # ------------------------------------------------------------------ auth

    def login(self, username: str, password: str) -> Dict[str, Any]:
        """Exchange a username and password for a Girder token."""
        response = self._request("GET", "user/authentication", auth=(username, password))
        try:
            data = response.json()
            self.token = data["authToken"]["token"]
        except (ValueError, KeyError, TypeError) as exc:
            raise InferenceError("The server's login answer was not understood.") from exc
        self.user = data.get("user") or {}
        self.apiKey = None
        return self.user

    def loginWithApiKey(self, key: str) -> Dict[str, Any]:
        """Log in with a saved login's API key (D62). The key stays in memory."""
        try:
            self.token = None
            self._tokenFromApiKey(key)
            self.apiKey = key
            self.user = self.whoami() or {}
        except BaseException:
            self.logout()
            raise
        return self.user

    def _tokenFromApiKey(self, key: str) -> None:
        # In the form body, never the URL: a query string lands in the server's access
        # log, and in the text of a requests connection error shown to the user.
        data = self._json("POST", API_KEY_TOKEN_PATH, data={"key": key})
        try:
            self.token = data["authToken"]["token"]
        except (KeyError, TypeError) as exc:
            raise InferenceError("The server's login answer was not understood.") from exc

    def createApiKey(self, name: str) -> Dict[str, Any]:
        """A Girder API key for "Stay logged in" (D62): ``{_id, key, ...}``."""
        params = {"name": name, "tokenDuration": API_KEY_TOKEN_DAYS, "active": "true"}
        if API_KEY_SCOPE is not None:
            params["scope"] = json.dumps(API_KEY_SCOPE)
        return self._json("POST", "api_key", params=params) or {}

    def deleteApiKey(self, keyId: str) -> None:
        self._json("DELETE", "api_key/{}".format(quote(str(keyId), safe="")))

    def whoami(self) -> Optional[Dict[str, Any]]:
        return self._json("GET", "user/me")

    def logout(self) -> None:
        """Forget the token locally; nothing is sent to the server."""
        self.token = None
        self.user = None
        self.apiKey = None

    @property
    def loggedIn(self) -> bool:
        return bool(self.token)

    # ------------------------------------------------------------ inference

    def project(self) -> Dict[str, Any]:
        """``{protocol, server_version, module: {min_version, latest_version}}``.
        A non-member gets ``InferenceError(code="not_an_inference_user")``."""
        data = self._json("GET", PROJECT_PATH, params={"clientProtocol": PROTOCOL_VERSION})
        if not isinstance(data, dict):
            raise InferenceError("The server's inference/project answer was not understood.")
        return data

    def models(self) -> List[Dict[str, Any]]:
        """Every released model, newest first, as the server sends them."""
        data = self._json("GET", MODELS_PATH)
        if data is None:
            return []
        if not isinstance(data, list):
            raise InferenceError("The server's model list was not understood.")
        return [row for row in data if isinstance(row, dict)]

    @staticmethod
    def downloadPath(name: str, version: str) -> str:
        return "{}/{}/{}/download".format(MODELS_PATH, quote(str(name), safe=""),
                                          quote(str(version), safe=""))

    def downloadModel(self, name: str, version: str, destPath: str,
                      progress: Progress = None, resume: bool = True,
                      cancelled: Optional[Callable[[], bool]] = None) -> int:
        """Stream a bundle zip to ``destPath``. Returns its size in bytes.

        Bytes go to ``destPath + ".part"``, renamed only once complete. When a
        ``.part`` exists (and ``resume``), ``Range: bytes=<size>-`` is sent: a 206
        appends, a 200 starts again from 0. A cancel or a dropped connection keeps
        the ``.part`` for the next attempt; a cancel raises ``InferenceError`` with
        ``code="cancelled"``.
        """
        partPath = destPath + ".part"
        parent = os.path.dirname(os.path.abspath(destPath))
        os.makedirs(parent, exist_ok=True)
        have = os.path.getsize(partPath) if (resume and os.path.isfile(partPath)) else 0
        if not resume:
            _unlinkQuietly(partPath)
        for attempt in (0, 1):
            headers = {"Range": "bytes={}-".format(have)} if have else {}
            try:
                response = self._request("GET", self.downloadPath(name, version),
                                         stream=True, headers=headers)
            except InferenceError as exc:
                if exc.status == 416 and have and attempt == 0:
                    # The part is already as long as (or longer than) the file.
                    _unlinkQuietly(partPath)
                    have = 0
                    continue
                raise
            break
        try:
            return self._receive(response, destPath, partPath, have, progress, cancelled)
        finally:
            response.close()

    def _receive(self, response: requests.Response, destPath: str, partPath: str,
                 have: int, progress: Progress,
                 cancelled: Optional[Callable[[], bool]]) -> int:
        length = int(response.headers.get("Content-Length") or 0)
        if response.status_code == 206 and have:
            start = _contentRangeStart(response.headers.get("Content-Range", ""))
            if start != have:
                raise InferenceError(
                    "The server resumed the download at the wrong place. Try again.")
            mode, done = "ab", have
            total = have + length if length else 0
        else:
            mode, done, total = "wb", 0, length
        written = 0
        try:
            with open(partPath, mode) as handle:
                for chunk in response.iter_content(chunk_size=CHUNK_BYTES):
                    if cancelled is not None and cancelled():
                        raise InferenceError("The download was cancelled.", code=CANCELLED)
                    if not chunk:
                        continue
                    handle.write(chunk)
                    written += len(chunk)
                    if progress is not None:
                        progress(done + written, total)
        except requests.RequestException as exc:
            raise InferenceError(
                "The download stopped early ({}). Try again: it continues where it "
                "stopped.".format(exc)) from exc
        if length and written != length:
            raise InferenceError(
                "The download stopped early: got {} of {} bytes. Try again: it "
                "continues where it stopped.".format(done + written, total or length))
        os.replace(partPath, destPath)
        return os.path.getsize(destPath)


def _contentRangeStart(header: str) -> Optional[int]:
    """``"bytes 100-199/200"`` -> ``100``."""
    text = (header or "").strip()
    if not text.lower().startswith("bytes "):
        return None
    try:
        return int(text[6:].split("-", 1)[0])
    except ValueError:
        return None
