"""HTTP client for the SegQueue14 server routes (``/api/v1/segqueue14``). No
Slicer, no Qt, no VTK.

The live module's client (``slicer/SegQueue/SegQueueLib/client.py``) with the
SegQueue14 protocol: its own prefix, headers and version, sent on every write and
at login, and the ``prelabel`` asset. Kept a separate copy rather than a subclass
so the live module's file is untouched and the two can be installed side by side.

**This deliberately does not use girder-client.** The obvious choice would have
been Kitware's own Python client, and the design sketch assumed it; it turns out
girder-client 5.x declares ``requires-python >= 3.10`` while Slicer 5.8 ships
Python 3.9, so ``pip_install('girder-client')`` inside Slicer either fails or
silently drags in the 3.x line with a different API. Since the extension needs
about a dozen calls, they are written here against ``requests``, which Slicer
already bundles. The result is one fewer moving part in a student's install and
no pip step at all -- matching the promise ``SegmentatorTrainMonitor`` already
makes.

Keeping this file free of Slicer imports is not incidental either: it is what
lets the whole network layer be tested against a stub session on a machine with
no Slicer and no server.
"""

import json
import os
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from segqueue14 import PROTOCOL_VERSION, protocol
from segqueue14 import activity as act
from segqueue.checksum import CHUNK_BYTES
from segqueue.dataset import suffix_for

#: Chunk size for resumable uploads. It must stay under the request-body limit of
#: the reverse proxy in front of Girder: the public server's nginx keeps the
#: default ``client_max_body_size`` of 1 MiB and answers a larger chunk with its
#: own "413 Request Entity Too Large" before Girder sees it, so the old 8 MiB
#: chunk failed every file over 1 MiB (an extended read, a reviewer revision).
#: A chunk is sent as a raw ``application/octet-stream`` body, not multipart, so
#: the body nginx measures is the chunk itself; the offset and upload id travel in
#: the query string and headers. 768 KiB leaves a quarter of the 1 MiB limit as
#: margin for any proxy that counts more than the bare body, and a 20 MB read is
#: still only ~27 round trips. If a proxy is stricter still, ``uploadFile``
#: halves the size on a 413 (down to ``UPLOAD_CHUNK_FLOOR_BYTES``).
UPLOAD_CHUNK_BYTES = 768 * 1024

#: The smallest chunk ``uploadFile`` halves down to after HTTP 413. A proxy that
#: refuses 64 KiB is misconfigured rather than strict; more halving would only
#: turn one clear error into thousands of requests.
UPLOAD_CHUNK_FLOOR_BYTES = 64 * 1024

#: HTTP "Payload Too Large": the proxy (or server) refused the request body size.
HTTP_PAYLOAD_TOO_LARGE = 413

#: Shown when a chunk of the floor size is still refused with 413.
UPLOAD_TOO_LARGE_MESSAGE = (
    "The server's proxy refused the upload because of its size (HTTP 413), even "
    "in the smallest pieces this module sends. Nothing has been submitted, and "
    "your work is still saved on this computer. Please tell the project lead, "
    "who needs to raise the upload size limit on the server.")

#: Girder's own text when a chunk other than the last is under its
#: ``core.upload_minimum_chunk_size`` (5 MiB by default, which no chunk under a
#: 1 MiB proxy limit can meet). A server setting the annotator cannot change.
GIRDER_CHUNK_TOO_SMALL = 'Chunk is smaller than the minimum size'

#: Shown instead of Girder's 400 above.
UPLOAD_CHUNK_REFUSED_MESSAGE = (
    "The server refused the upload's chunk size (a server setting). Nothing has "
    "been submitted, and your work is still saved on this computer. Please tell "
    "the project lead.")

#: Connect/read timeouts. The read timeout is generous because the server hashes
#: an uploaded file before answering /submit, and a large segmentation on a busy
#: server can take a few seconds.
TIMEOUT = (10, 120)

#: Girder core's route that turns an API key into a token.
API_KEY_TOKEN_PATH = 'api_key/token'
#: The scope of a saved login's API key (D62): ``None``, which Girder reads as
#: full user scope. Every SegQueue14 route is ``@access.user``, which only a
#: ``core.user_auth`` token passes; Girder refuses the narrower scopes there
#: (``core.data.read`` and the rest) and refuses ``core.user_auth`` itself as a
#: key scope ("Invalid scopes"), so a key with no scope is the only one that works.
API_KEY_SCOPE = None
#: How long a token minted from a saved login's key lasts, in days (D62): a
#: token copied off the machine is useless by tomorrow, and the client mints a
#: fresh one from the key on 401, so a long session never notices.
API_KEY_TOKEN_DAYS = 1

#: ``progress(bytesDone, bytesTotal)``; total is 0 when the server sent no length.
Progress = Optional[Callable[[int, int], None]]


class SegQueue14Error(RuntimeError):
    """Anything that went wrong talking to the server, with usable text.

    ``code`` is the server's structured refusal code (a ``protocol.ERR_*``) and
    ``detail`` its extra fields, when the failure was such a refusal; otherwise
    ``None`` and ``{}``. Every instance carries both, so callers can branch on
    ``exc.code`` without first asking whether it is there.

    ``status`` is the HTTP status code when the failure was an HTTP response
    (``None`` when the server could not be reached, or the error is the
    client's own), so callers can tell a proxy's 413 from any other refusal.
    """

    def __init__(self, message: str, code: Optional[str] = None,
                 detail: Optional[Dict[str, Any]] = None,
                 status: Optional[int] = None) -> None:
        super().__init__(message)
        self.code = code
        self.detail = detail if detail is not None else {}
        self.status = status


def _unlinkQuietly(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def filenameFromResponse(response: requests.Response) -> str:
    """The filename a server suggested in Content-Disposition, or ''.

    Girder sends one on every file download. It is the only way to learn the
    extension of a helper mask without adding a field to the wire protocol for
    each one -- and the extension is what Slicer reads to choose a loader.
    """
    header = response.headers.get('Content-Disposition', '') or ''
    for part in header.split(';'):
        part = part.strip()
        if part.lower().startswith('filename='):
            return part.split('=', 1)[1].strip().strip('"\'')
    return ''


class SegQueue14Client:
    """One logged-in session against one server.

    Tokens are held in memory only and never written to disk. On a shared
    undergraduate laptop that is the difference between "log in each session"
    and "anyone who opens Slicer is you".
    """

    def __init__(self, serverUrl: str, session: Optional[requests.Session] = None,
                 extensionVersion: str = '') -> None:
        self.serverUrl = serverUrl.rstrip('/')
        if not self.serverUrl.endswith('/api/v1'):
            self.serverUrl += '/api/v1'
        self.session = session or requests.Session()
        self.token = None
        self.user = None
        #: The saved login's Girder API key (D62), held only after
        #: ``loginWithApiKey``. Its tokens are short-lived (``API_KEY_TOKEN_DAYS``),
        #: so a 401 is answered by minting a fresh token from it once.
        self.apiKey = None
        self.extensionVersion = extensionVersion
        #: Upload chunk size for this session. Starts at ``UPLOAD_CHUNK_BYTES``
        #: and is halved on HTTP 413 by ``uploadFile``; the reduced size is kept
        #: for every later upload, so only the first one pays for the probing.
        self.uploadChunkBytes = UPLOAD_CHUNK_BYTES

    def detached(self) -> 'SegQueue14Client':
        """A client for a worker thread (#417): the same server, login and version,
        with an HTTP session of its own -- ``requests.Session`` is not safe to share
        between threads. A later logout here does not reach it; it is made for one
        call and dropped."""
        other = SegQueue14Client(self.serverUrl, extensionVersion=self.extensionVersion)
        other.token = self.token
        other.user = self.user
        other.apiKey = self.apiKey
        return other

    # ------------------------------------------------------------- plumbing

    def _headers(self):
        headers = {
            protocol.PROTOCOL_HEADER: str(PROTOCOL_VERSION),
            protocol.CLIENT_VERSION_HEADER: self.extensionVersion or 'dev',
        }
        if self.token:
            headers['Girder-Token'] = self.token
        return headers

    def _request(self, method, path, stream=False, _retried=False, **kwargs):
        url = f'{self.serverUrl}/{path.lstrip("/")}'
        kwargs.setdefault('timeout', TIMEOUT)
        headers = self._headers()
        extraHeaders = kwargs.pop('headers', None)
        headers.update(extraHeaders or {})
        try:
            response = self.session.request(method, url, headers=headers,
                                            stream=stream, **kwargs)
        except requests.RequestException as exc:
            raise SegQueue14Error(
                f'Could not reach the server at {self.serverUrl}.\n{exc}\n\n'
                'Check your internet connection and try again. '
                'If it keeps happening, tell the project lead.'
            ) from exc

        if (response.status_code == 401 and self.apiKey and not _retried
                and path.lstrip('/') != API_KEY_TOKEN_PATH):
            # A saved login's token outlived its short life (D62): mint a fresh
            # one from the key and ask again, once. Every body this client sends
            # is bytes or query parameters, so the retry sends the same request.
            # A key revoked since gives the usual "session expired" message.
            expired = self._error(response)
            if hasattr(response, 'close'):
                response.close()
            try:
                self._tokenFromApiKey(self.apiKey)
            except SegQueue14Error as exc:
                raise expired from exc
            return self._request(method, path, stream=stream, _retried=True,
                                 headers=extraHeaders, **kwargs)
        if response.status_code >= 400:
            raise self._error(response)
        return response

    def _error(self, response):
        """Turn an HTTP failure into the most useful message we can manage."""
        try:
            body = response.json()
        except ValueError:
            body = None

        structured = protocol.parse_error(body)
        status = response.status_code
        if structured is not None:
            return SegQueue14Error(str(structured), structured.code, structured.detail,
                                   status=status)

        message = ''
        if isinstance(body, dict):
            message = body.get('message', '')
        if not message:
            message = response.text[:400] or response.reason

        if response.status_code == 401:
            message = 'Your session has expired. Log in again.'
        return SegQueue14Error(f'{message} (HTTP {status})', status=status)

    @staticmethod
    def _writeBody(response, handle, total=0, progress=None):
        """Copy a streamed response body into an open file. Returns bytes written.

        ``total`` is only passed through to ``progress``; nothing here checks it.
        """
        written = 0
        for chunk in response.iter_content(chunk_size=CHUNK_BYTES):
            if not chunk:
                continue
            handle.write(chunk)
            written += len(chunk)
            if progress is not None:
                progress(written, total)
        return written

    def _saveBody(self, response, destPath, progress=None, reportTotal=True):
        """Save a streamed response at ``destPath``. Returns bytes written.

        Written to ``destPath + '.part'`` and renamed only once the whole body
        has arrived, checked against ``Content-Length`` when the server sent
        one. A dropped connection or a short body removes the ``.part`` file
        and raises, so nothing at ``destPath`` is ever a partial download.
        ``reportTotal=False`` passes 0 as the total to ``progress``.
        """
        partPath = destPath + '.part'
        total = int(response.headers.get('Content-Length') or 0)
        try:
            with open(partPath, 'wb') as handle:
                written = self._writeBody(
                    response, handle, total if reportTotal else 0, progress)
        except BaseException:
            _unlinkQuietly(partPath)
            raise

        if total and written != total:
            _unlinkQuietly(partPath)
            raise SegQueue14Error(
                f'The download stopped early: got {written} of {total} bytes. '
                'Check your connection and try again.')

        os.replace(partPath, destPath)
        return written

    def _json(self, method, path, **kwargs):
        response = self._request(method, path, **kwargs)
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise SegQueue14Error(
                f'The server returned something that is not JSON from {path}. '
                'This usually means a proxy or captive portal is in the way.'
            ) from exc

    # ------------------------------------------------------------------ auth

    def login(self, username: str, password: str) -> Dict[str, Any]:
        """Exchange a username and password for a Girder token."""
        response = self._request('GET', 'user/authentication',
                                 auth=(username, password))
        data = response.json()
        self.token = data['authToken']['token']
        self.user = data.get('user', {})
        return self.user

    def loginWithApiKey(self, key: str) -> Dict[str, Any]:
        """Log in with a Girder API key: a saved login (D62), or a reviewer
        running unattended. The key is kept in memory, to renew the token."""
        try:
            self.token = None
            self._tokenFromApiKey(key)
            self.apiKey = key
            self.user = self.whoami()
        except BaseException:
            self.logout()
            raise
        return self.user

    def _tokenFromApiKey(self, key: str) -> None:
        # The key goes in the form body, never the query string (#452): a URL
        # lands in the server's and any proxy's access log, and the key is a
        # long-lived, full-scope credential. Girder reads POST form fields as
        # it reads query parameters.
        data = self._json('POST', API_KEY_TOKEN_PATH, data={'key': key})
        self.token = data['authToken']['token']

    def createApiKey(self, name: str) -> Dict[str, Any]:
        """A Girder API key for this user, for "stay logged in" (D62). Returns
        Girder's key document (``_id``, ``key``, ...).

        Full user scope (``API_KEY_SCOPE``: no ``scope`` is sent). Tokens made
        from it last ``API_KEY_TOKEN_DAYS``; Girder gives a key itself no
        expiry, so "forget me" deletes it."""
        params = {
            'name': name,
            'tokenDuration': API_KEY_TOKEN_DAYS,
            'active': 'true',
        }
        if API_KEY_SCOPE is not None:
            params['scope'] = json.dumps(API_KEY_SCOPE)
        return self._json('POST', 'api_key', params=params)

    def deleteApiKey(self, keyId: str) -> None:
        """Delete one of this user's API keys on the server (D62 "forget me")."""
        self._json('DELETE', f'api_key/{keyId}')

    def whoami(self) -> Optional[Dict[str, Any]]:
        """The logged-in user's Girder document."""
        return self._json('GET', 'user/me')

    def logout(self) -> None:
        """Forget the token locally; nothing is sent to the server."""
        self.token = None
        self.user = None
        self.apiKey = None

    @property
    def loggedIn(self) -> bool:
        return bool(self.token)

    # --------------------------------------------------------------- queue

    def project(self) -> 'protocol.ProjectConfig':
        """The project protocol. Refused (426) for an out-of-date module."""
        return protocol.ProjectConfig.from_dict(
            self._json('GET', protocol.path(protocol.PROJECT),
                       params={'clientProtocol': PROTOCOL_VERSION}))

    def myAssignments(self, includeFinished: bool = False
                      ) -> List['protocol.AssignmentInfo14']:
        """This user's assignments; finished ones too only when asked."""
        rows = self._json('GET', protocol.path(protocol.MINE),
                          params={'includeFinished': str(bool(includeFinished)).lower()})
        return [protocol.AssignmentInfo14.from_dict(r) for r in rows or []]

    def nextCase(self) -> Optional['protocol.AssignmentInfo14']:
        """Ask for a case. ``None`` when the queue is empty for this user.

        An empty queue is a normal outcome, not an error -- at the end of a
        project every annotator hits it -- so it is a return value rather than
        an exception the UI has to catch.
        """
        try:
            data = self._json('POST', protocol.path(protocol.NEXT),
                              params={'clientProtocol': PROTOCOL_VERSION})
        except SegQueue14Error as exc:
            if exc.code == protocol.ERR_QUEUE_EMPTY:
                return None
            raise
        return protocol.AssignmentInfo14.from_dict(data)

    def downloadCase(self, caseId: str, destPath: str, progress: Progress = None) -> int:
        """Stream a volume to ``destPath``. Returns the byte count written.

        Written to a ``.part`` file and renamed only on success, so an
        interrupted download can never be mistaken for a complete one by the
        code that hashes it next.
        """
        response = self._request(
            'GET', protocol.path(protocol.CASE_DOWNLOAD, case_id=caseId), stream=True)
        return self._saveBody(response, destPath, progress)

    def downloadAsset(self, caseId: str, kind: str, destPath: str,
                      progress: Progress = None) -> Optional[str]:
        """Fetch a case's helper mask. ``None`` when the case has none.

        A missing asset is the common answer, not an error -- most cases have no
        coronary seed -- so it is a return value the UI can branch on rather
        than an exception it has to catch around every case load.

        ``destPath`` is a stem: the server's own extension is appended, because
        Slicer chooses its reader from the filename and a NIfTI written as
        ``.nrrd`` fails to open with an error that never mentions the name.
        Returns the path actually written.
        """
        try:
            response = self._request(
                'GET', protocol.path(protocol.CASE_ASSET, case_id=caseId, kind=kind),
                stream=True)
        except SegQueue14Error as exc:
            if exc.code == protocol.ERR_NO_ASSET:
                return None
            raise

        suffix = suffix_for(filenameFromResponse(response), default='.nii.gz')
        if not destPath.lower().endswith(suffix):
            destPath += suffix

        # Through a ``.part`` file like every other download: the panel caches
        # helpers by name and reuses whatever it finds, so a half-written mask
        # left at ``destPath`` would be reused on every reopen (#64).
        self._saveBody(response, destPath, progress, reportTotal=False)
        return destPath

    def mySubmissions(self, limit: int = 0, offset: int = 0
                      ) -> Tuple[List['protocol.MySubmission'], int]:
        """My submitted, not yet approved reads, newest first: ``(rows, total)``.

        Protocol 20; ask only a server whose ``/project`` says it has it
        (``protocol.supports_recall``).
        """
        data = self._json('GET', protocol.path(protocol.MY_SUBMISSIONS),
                          params={'limit': int(limit or protocol.MY_SUBMISSIONS_PAGE),
                                  'offset': int(offset or 0)}) or {}
        rows = [protocol.MySubmission.from_dict(r) for r in data.get('items') or []]
        return rows, int(data.get('total', len(rows)) or 0)

    def recall(self, assignmentId: str) -> 'protocol.AssignmentInfo14':
        """Take one of my submitted reads back for revision; the assignment to open.

        A refusal (a reviewer has it, it was approved, I hold another case...)
        raises ``SegQueue14Error`` with the server's sentence and ``code``.
        """
        data = self._json('POST', protocol.path(protocol.CASE_RECALL,
                                                assignment_id=assignmentId),
                          params={'clientProtocol': PROTOCOL_VERSION})
        return protocol.AssignmentInfo14.from_dict(data)

    def heartbeat(self, assignmentId: str, activeSeconds: Optional[int] = None) -> bool:
        """Best-effort. A failed heartbeat must never interrupt segmenting.

        ``activeSeconds`` (protocol 22, D63) is sent only when given, which the
        module does only on a protocol-22 server: an older one is asked exactly
        what it was asked before.
        """
        params = {}
        if activeSeconds is not None:
            params = {'activeSeconds': int(activeSeconds),
                      'clientVersion': self.extensionVersion or 'dev'}
        try:
            self._json('POST', protocol.path(protocol.HEARTBEAT,
                                             assignment_id=assignmentId),
                       params=params)
            return True
        except SegQueue14Error:
            return False

    # ------------------------------------------- activity (protocol 22, D63)

    def startSession(self) -> bool:
        """Record this login (D63). Best-effort: a login never fails because of it."""
        try:
            self._json('POST', protocol.path(protocol.SESSION),
                       params={'clientProtocol': PROTOCOL_VERSION,
                               'clientVersion': self.extensionVersion or 'dev'})
            return True
        except SegQueue14Error:
            return False

    def sessionHeartbeat(self, activeSeconds: int = 0,
                         assignmentId: Optional[str] = None) -> bool:
        """Logged in with no case open (D63): time online counts too. Best-effort."""
        params = {'activeSeconds': int(activeSeconds or 0),
                  'clientVersion': self.extensionVersion or 'dev'}
        if assignmentId:
            params['assignmentId'] = assignmentId
        try:
            self._json('POST', protocol.path(protocol.SESSION_HEARTBEAT), params=params)
            return True
        except SegQueue14Error:
            return False

    def caseOpened(self, assignmentId: str, kind: str) -> bool:
        """Record that a case was opened, and how (D63). Best-effort."""
        try:
            self._json('POST', protocol.path(protocol.CASE_OPENED,
                                             assignment_id=assignmentId),
                       params={'kind': act.clean_open_kind(kind),
                               'clientVersion': self.extensionVersion or 'dev'})
            return True
        except SegQueue14Error:
            return False

    def saveDraft(self, assignmentId: str, path: str, folderId: str,
                  labelFormat: str = '') -> Dict[str, Any]:
        """Upload the latest draft and hand it to the server (D63), which keeps
        only the latest per assignment. Raises on failure; the caller, on a worker
        thread, ignores it and tries again later."""
        name = 'draft-{}.seg.nrrd'.format(assignmentId)
        uploaded = self.uploadFile(path, folderId, name=name)
        return self._json('POST', protocol.path(protocol.CASE_DRAFT,
                                                assignment_id=assignmentId),
                          params={'fileId': uploaded['_id'],
                                  'labelFormat': labelFormat,
                                  'clientVersion': self.extensionVersion or 'dev'}) or {}

    def activityAnnotators(self) -> List['act.AnnotatorActivity']:
        """Every annotator's logins and time (reviewers, protocol 22)."""
        rows = self._json('GET', protocol.path(protocol.ACTIVITY_ANNOTATORS)) or []
        return [act.AnnotatorActivity.from_dict(r) for r in rows]

    def activityAnnotator(self, login: str, limit: int = act.ANNOTATOR_PAGE,
                          offset: int = 0) -> Dict[str, Any]:
        """One annotator's sessions and opened cases (reviewers, protocol 22):
        ``{'sessions': ([SessionRow], total), 'cases': ([OpenedCase], total)}``."""
        data = self._json('GET', protocol.path(protocol.ACTIVITY_ANNOTATOR, login=login),
                          params={'limit': int(limit), 'offset': int(offset)}) or {}
        sessions = data.get('sessions') or {}
        cases = data.get('cases') or {}
        return {
            'sessions': ([act.SessionRow.from_dict(r) for r in sessions.get('items') or []],
                         int(sessions.get('total') or 0)),
            'cases': ([act.OpenedCase.from_dict(r) for r in cases.get('items') or []],
                      int(cases.get('total') or 0)),
        }

    def draftInfo(self, assignmentId: str) -> 'act.DraftInfo':
        """The latest draft's metadata (reviewers, protocol 22)."""
        return act.DraftInfo.from_dict(self._json(
            'GET', protocol.path(protocol.ACTIVITY_DRAFT, assignment_id=assignmentId))
            or {})

    def downloadDraft(self, assignmentId: str, destPath: str,
                      progress: Progress = None) -> int:
        """The latest draft itself (reviewers, protocol 22). Read-only."""
        return self._stream(
            protocol.path(protocol.ACTIVITY_DRAFT_DOWNLOAD, assignment_id=assignmentId),
            destPath, progress=progress)

    def releaseCase(self, assignmentId: str, reason: str = '') -> Any:
        """Give an assignment back to the pool."""
        return self._json('POST', protocol.path(protocol.CASE_RELEASE,
                                                assignment_id=assignmentId),
                          params={'reason': reason})

    # --------------------------------------------------------------- notes

    def caseNotes(self, caseId: str,
                  limit: Optional[int] = None) -> List['protocol.CaseNote']:
        """The case's note thread, oldest first. ``[]`` when there is none.

        Read every time a case is opened and on a slow timer while it is open,
        so it is deliberately cheap and deliberately forgiving: a thread that
        cannot be fetched is a missing panel, not a case an annotator cannot
        work on.
        """
        params = {}
        if limit:
            params['limit'] = int(limit)
        rows = self._json('GET', protocol.path(protocol.CASE_NOTES, case_id=caseId),
                          params=params) or []
        return [protocol.CaseNote.from_dict(row) for row in rows]

    def addCaseNote(self, caseId: str, text: str) -> 'protocol.CaseNote':
        """Append one note. Returns it as the server stored it.

        The author is not sent: the server resolves it from the session. A
        client-supplied name in a thread people use to judge segmentations would
        be a claim about identity rather than a fact about it.
        """
        cleaned = protocol.clean_note(text)
        if not cleaned:
            raise SegQueue14Error('There is nothing to post.')
        row = self._json('POST', protocol.path(protocol.CASE_NOTES, case_id=caseId),
                         params={'text': cleaned})
        return protocol.CaseNote.from_dict(row or {})

    # -------------------------------------------------------------- upload

    def uploadFile(self, path: str, folderId: str, name: Optional[str] = None,
                   progress: Progress = None) -> Dict[str, Any]:
        """Chunked, resumable upload. Returns the Girder file document.

        Resumable is the point. A 20 MB segmentation over a student's home
        upstream can take a minute, and a dropped connection at second fifty
        should cost seconds, not the whole transfer -- so a failed chunk asks
        the server how much it actually has and continues from there.

        A chunk refused with HTTP 413 (a proxy's body-size limit) halves the
        chunk size, down to ``UPLOAD_CHUNK_FLOOR_BYTES``, and continues from the
        server's offset. The smaller size is kept on the client for the rest of
        this upload and every later one. A 413 at the floor raises
        ``UPLOAD_TOO_LARGE_MESSAGE``; nothing is deleted locally either way.

        Girder's HTTP 400 "Chunk is smaller than the minimum size" (its
        ``core.upload_minimum_chunk_size``, a server setting) raises
        ``UPLOAD_CHUNK_REFUSED_MESSAGE`` at once: no chunk size can fix it.
        """
        name = name or os.path.basename(path)
        size = os.path.getsize(path)

        upload = self._json('POST', 'file', params={
            'parentType': 'folder', 'parentId': folderId,
            'name': name, 'size': size,
        })
        uploadId = upload['_id']

        with open(path, 'rb') as handle:
            offset = 0
            while offset < size:
                handle.seek(offset)
                chunk = handle.read(self.uploadChunkBytes)
                try:
                    upload = self._sendChunk(uploadId, offset, chunk)
                except SegQueue14Error as exc:
                    if exc.status == HTTP_PAYLOAD_TOO_LARGE:
                        if self.uploadChunkBytes <= UPLOAD_CHUNK_FLOOR_BYTES:
                            raise SegQueue14Error(
                                UPLOAD_TOO_LARGE_MESSAGE,
                                status=HTTP_PAYLOAD_TOO_LARGE) from exc
                        self.uploadChunkBytes = max(
                            UPLOAD_CHUNK_FLOOR_BYTES, self.uploadChunkBytes // 2)
                        # A refused body was never stored, but resume from what
                        # the server says it has rather than assume.
                        offset = self._uploadOffset(uploadId)
                        continue
                    if exc.status == 400 and GIRDER_CHUNK_TOO_SMALL in str(exc):
                        raise SegQueue14Error(UPLOAD_CHUNK_REFUSED_MESSAGE,
                                              status=400) from exc
                    # Ask the server what it really has, then continue. If it
                    # agrees with us the chunk genuinely failed, so re-raise
                    # rather than spin.
                    serverOffset = self._uploadOffset(uploadId)
                    if serverOffset <= offset:
                        raise
                    offset = serverOffset
                    continue

                offset += len(chunk)
                if progress is not None:
                    progress(offset, size)

        if '_id' not in upload or upload.get('size') != size:
            # Girder returns the finished file document on the last chunk.
            raise SegQueue14Error(
                'The server did not confirm the completed upload. Nothing has '
                'been submitted -- please try again.')
        return upload

    def _sendChunk(self, uploadId, offset, chunk):
        return self._json(
            'POST', 'file/chunk',
            params={'uploadId': uploadId, 'offset': offset},
            data=chunk,
            headers={'Content-Type': 'application/octet-stream'},
        )

    def _uploadOffset(self, uploadId):
        data = self._json('GET', 'file/offset', params={'uploadId': uploadId})
        return int((data or {}).get('offset', 0))

    # -------------------------------------------------------------- submit

    def submit(self, assignmentId: str, meta: 'protocol.SubmissionMeta', fileId: str,
               geometry: Optional[Dict[str, Any]] = None,
               labelFormat: str = protocol.LABEL_FORMAT_CLASS_STACK) -> Any:
        """Hand an uploaded file to the queue as a finished segmentation.

        ``labelFormat`` names what the file is (``segqueue14.labelfile``): from
        protocol 17 a class stack, every class whole (D39).
        """
        return self._json(
            'POST', protocol.path(protocol.CASE_SUBMIT, assignment_id=assignmentId),
            params={
                'fileId': fileId,
                'meta': json.dumps(meta.to_dict()),
                'geometry': json.dumps(geometry or {}),
                'labelFormat': labelFormat,
                'clientProtocol': PROTOCOL_VERSION,
            },
        )

    # -------------------------------------------------------------- review

    def reviewQueue(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Submissions sampled for review and awaiting a verdict."""
        return self._json('GET', protocol.path(protocol.REVIEW_QUEUE),
                          params={'limit': limit}) or []

    def caseOverview(self, limit: int = 200, offset: int = 0, state: Optional[str] = None,
                     unassigned: bool = False, name: str = '',
                     defect: bool = False) -> List[Dict[str, Any]]:
        """Every case and every lease ever taken on it.

        The submission viewer's own call, and deliberately not ``reviewQueue``:
        that returns only the sampled fraction awaiting a verdict, which cannot
        answer "where is case s0042?" -- the question a reviewer actually has.

        ``name`` (a case-insensitive substring) and ``defect`` filter in the
        server's query (protocol 21), so they cover every page; sent only when
        set, so an older server is asked exactly what it was asked before.
        """
        params = {'limit': limit, 'offset': offset}
        if state:
            params['state'] = state
        if unassigned:
            params['unassigned'] = True
        if (name or '').strip():
            params['name'] = name.strip()
        if defect:
            params['defect'] = True
        return self._json('GET', protocol.path(protocol.REVIEW_CASES),
                          params=params) or []

    def allCases(self, state: Optional[str] = None, unassigned: bool = False,
                 page: int = 200, progress: Optional[Callable[[int], None]] = None,
                 name: str = '', defect: bool = False) -> List[Dict[str, Any]]:
        """Every case in the project, paged.

        One request would be simpler and wrong: the endpoint pages, and a
        project of a thousand cases silently returns the first page to a caller
        who asked for all of them -- which looks like the pool being smaller
        than it is, the one mistake a reviewer cannot detect by eye.

        A filtered page can also come back *short* without the listing being
        over, because the state filter is applied after the page is read. So the
        loop stops on an empty page, not on a short one.
        """
        out, offset = [], 0
        while True:
            batch = self.caseOverview(limit=page, offset=offset, state=state,
                                      unassigned=unassigned, name=name, defect=defect)
            if not batch:
                return out
            out.extend(batch)
            offset += page
            if progress is not None:
                progress(len(out))
            if len(out) > 100000:  # pragma: no cover - a loop that cannot end
                raise SegQueue14Error(
                    'The server kept returning cases past any plausible project '
                    'size; stopping rather than filling memory.')

    def caseSubmissions(self, caseId: str) -> List[Dict[str, Any]]:
        """Every submission ever made against one case, oldest first."""
        return self._json('GET', protocol.path(protocol.REVIEW_CASE_SUBMISSIONS,
                                               case_id=caseId)) or []

    def reviseSubmission(self, submissionId: str, meta: 'protocol.SubmissionMeta',
                         fileId: str,
                         labelFormat: str = protocol.LABEL_FORMAT_CLASS_STACK) -> Any:
        """Store a reviewer's corrected version, which also approves the case."""
        return self._json(
            'POST', protocol.path(protocol.REVIEW_REVISE,
                                  submission_id=submissionId),
            params={'fileId': fileId, 'meta': json.dumps(meta.to_dict()),
                    'labelFormat': labelFormat,
                    'clientProtocol': PROTOCOL_VERSION})

    def annotators(self) -> List[Dict[str, Any]]:
        """Who a case can be handed to, with how much each already holds."""
        return self._json('GET', protocol.path(protocol.REVIEW_ANNOTATORS)) or []

    def assignCase(self, caseId: str, userId: str) -> Any:
        """Hand one case to one annotator."""
        return self._json('POST', protocol.path(protocol.REVIEW_ASSIGN,
                                                case_id=caseId),
                          params={'userId': userId})

    def markDefect(self, caseId: str, reason: str = '') -> Dict[str, Any]:
        """Mark a case defect (protocol 21): never served until unmarked. Returns
        the case's defect fields, ``changed`` and ``holders``."""
        params = {'reason': reason} if (reason or '').strip() else {}
        return self._json('POST', protocol.path(protocol.REVIEW_CASE_DEFECT,
                                                case_id=caseId), params=params) or {}

    def unmarkDefect(self, caseId: str) -> Dict[str, Any]:
        """Unmark a defect case (protocol 21): servable again under the normal rules."""
        return self._json('DELETE', protocol.path(protocol.REVIEW_CASE_DEFECT,
                                                  case_id=caseId)) or {}

    def downloadCaseVolume(self, caseId: str, destPath: str,
                           progress: Progress = None) -> int:
        """A case's source volume, for a reviewer who does not hold it."""
        return self._stream(
            protocol.path(protocol.REVIEW_CASE_VOLUME, case_id=caseId),
            destPath, progress=progress)

    def downloadCaseAsset(self, caseId: str, kind: str, destPath: str,
                          progress: Progress = None) -> Optional[int]:
        """A case's helper mask, or None when it ships none."""
        try:
            return self._stream(
                protocol.path(protocol.REVIEW_CASE_ASSET, case_id=caseId,
                              kind=kind),
                destPath, progress=progress)
        except SegQueue14Error as exc:
            # Most cases ship neither mask and the panel asks for both on every
            # one, so absence is an answer rather than a failure.
            if exc.code == protocol.ERR_NO_ASSET:
                return None
            raise

    def _stream(self, path, destPath, progress=None):
        """Download to a file, reporting progress. Returns the bytes written."""
        response = self._request('GET', path, stream=True)
        return self._saveBody(response, destPath, progress)

    def returnToPool(self, submissionId: str, reason: str = '') -> Any:
        """Send a submitted case back to the pool for a different annotator."""
        return self._json('POST', protocol.path(protocol.REVIEW_POOL,
                                                submission_id=submissionId),
                          params={'reason': reason})

    def claimReview(self, submissionId: str) -> Any:
        """Take a sampled submission to review."""
        return self._json('POST', protocol.path(protocol.REVIEW_CLAIM,
                                                submission_id=submissionId))

    def submitVerdict(self, submissionId: str, verdict: str, comment: str = '',
                      secondsSpent: Optional[float] = None) -> Any:
        """Record a reviewer's decision on a submission."""
        params = {'verdict': verdict, 'comment': comment}
        if secondsSpent is not None:
            params['secondsSpent'] = secondsSpent
        return self._json('POST', protocol.path(protocol.REVIEW_VERDICT,
                                                submission_id=submissionId),
                          params=params)

    def downloadReviewFile(self, submissionId: str, what: str, destPath: str,
                           progress: Progress = None) -> int:
        """Fetch a reviewer's copy of the submission (``download``) or the
        source volume (``volume``).

        ``destPath`` has to carry the *right* extension. Slicer picks its reader
        from the name, so a gzipped NIfTI written as ``volume.nrrd`` downloads
        cleanly, verifies cleanly and then refuses to open -- which is what
        "review does not load" looked like before 0.9.0. The names travel with
        the submission row for exactly this; see ``_reviewPaths``."""
        return self._stream(
            protocol.path(protocol.REVIEW_FILE, submission_id=submissionId, what=what),
            destPath, progress=progress)
