"""Stay logged in on this computer (D62, as SegQueue14 does it). No Slicer, no Qt.

Opt-in, by the "Stay logged in on this computer" box on the login form. It never
stores the password: it stores a Girder API key made for this computer
(``Inference Engine on <hostname>``), the login name and the server address, in
Inference Engine's own settings (``InferenceEngine/savedLogin/...``). The key is
plain text in the OS user's Slicer settings file, so the box says to use it only
on a computer that only you use. "Log out and forget me" deletes the key on the
server (best effort) and every saved setting.

Every function takes ``settings``, any object with ``value(key, default)``,
``setValue(key, value)`` and ``remove(key)``: ``qt.QSettings()`` in Slicer, a
dict-backed stand-in in tests.
"""

from typing import Any, Callable, Dict, Optional, Tuple

from .client import NOT_AN_INFERENCE_USER, InferenceError

KEY_SAVED_API_KEY = "InferenceEngine/savedLogin/apiKey"
KEY_SAVED_KEY_ID = "InferenceEngine/savedLogin/apiKeyId"
KEY_SAVED_LOGIN = "InferenceEngine/savedLogin/login"
KEY_SAVED_SERVER = "InferenceEngine/savedLogin/serverUrl"
SAVED_LOGIN_KEYS = (KEY_SAVED_API_KEY, KEY_SAVED_KEY_ID, KEY_SAVED_LOGIN, KEY_SAVED_SERVER)

STAY_LOGGED_IN = "Stay logged in on this computer"
STAY_LOGGED_IN_TIP = ("Saves a revocable key, never your password. Only tick this on "
                      "a computer that only you use.")
FORGET_ME = "Log out and forget me"
EXPIRED_MESSAGE = "Saved login expired, please log in."
UNREACHABLE_MESSAGE = "Could not reach the server. Log in when you are online."
SAVE_FAILED_MESSAGE = ("You are logged in, but your login could not be saved, so you "
                       "will log in again next time.")

AUTO_NONE = "none"
AUTO_OK = "ok"
AUTO_EXPIRED = "expired"
AUTO_UNREACHABLE = "unreachable"
AUTO_NO_ACCESS = "no_access"
AUTO_FAILED = "failed"

#: Girder refuses an unknown or inactive key with 400 and a dead token with 401.
_KEY_REFUSED = (400, 401)


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def keyName(hostname: str) -> str:
    """The API key's name on the server, so it can be found and deleted there."""
    return "Inference Engine on {}".format((hostname or "").strip() or "this computer")


def saveLogin(settings, client, serverUrl: str, hostname: str) -> None:
    """Make an API key for the logged-in user and save it. Never the password."""
    doc = client.createApiKey(keyName(hostname)) or {}
    key = _text(doc.get("key"))
    if not key:
        raise InferenceError("The server did not return an API key.")
    settings.setValue(KEY_SAVED_API_KEY, key)
    settings.setValue(KEY_SAVED_KEY_ID, _text(doc.get("_id")))
    settings.setValue(KEY_SAVED_LOGIN, _text((client.user or {}).get("login")))
    settings.setValue(KEY_SAVED_SERVER, serverUrl)


def trySaveLogin(settings, client, serverUrl: str, hostname: str) -> Optional[str]:
    """``saveLogin``, returning an error message instead of raising."""
    try:
        saveLogin(settings, client, serverUrl, hostname)
    except InferenceError as exc:
        clearSavedLogin(settings)
        return "{}\n\n{}".format(SAVE_FAILED_MESSAGE, exc)
    return None


def savedLogin(settings) -> Optional[Dict[str, str]]:
    """The saved login (``key``, ``keyId``, ``login``, ``serverUrl``), or None."""
    saved = {
        "key": _text(settings.value(KEY_SAVED_API_KEY, "")),
        "keyId": _text(settings.value(KEY_SAVED_KEY_ID, "")),
        "login": _text(settings.value(KEY_SAVED_LOGIN, "")),
        "serverUrl": _text(settings.value(KEY_SAVED_SERVER, "")),
    }
    if not saved["key"] or not saved["serverUrl"]:
        return None
    return saved


def hasSavedLogin(settings) -> bool:
    return savedLogin(settings) is not None


def clearSavedLogin(settings) -> None:
    for key in SAVED_LOGIN_KEYS:
        settings.remove(key)


def autoLogin(settings, connect: Callable[[str, str], Any]) -> Tuple[str, Any, str]:
    """Log in with the saved key: ``connect(serverUrl, key)`` returns the user.

    Returns ``(outcome, user, message)``. A key the server refuses is dropped
    (``AUTO_EXPIRED``). An unreachable server keeps it (``AUTO_UNREACHABLE``). An
    account outside ``inference-users`` keeps it too (``AUTO_NO_ACCESS``): access
    may be granted later, and a password login would not change the answer.
    """
    saved = savedLogin(settings)
    if saved is None:
        return AUTO_NONE, None, ""
    try:
        user = connect(saved["serverUrl"], saved["key"])
    except InferenceError as exc:
        if exc.code == NOT_AN_INFERENCE_USER:
            return AUTO_NO_ACCESS, None, str(exc)
        if exc.status in _KEY_REFUSED:
            clearSavedLogin(settings)
            return AUTO_EXPIRED, None, EXPIRED_MESSAGE
        if exc.status is None:
            return AUTO_UNREACHABLE, None, UNREACHABLE_MESSAGE
        return AUTO_FAILED, None, str(exc)
    return AUTO_OK, user, ""


def forget(settings, client=None, makeClient: Optional[Callable[[str], Any]] = None) -> bool:
    """Delete the saved key on the server (best effort) and every saved setting.
    Returns whether the server deleted the key."""
    saved = savedLogin(settings)
    deleted = False
    if saved is not None and saved["keyId"]:
        try:
            if client is None or not client.loggedIn:
                client = None
                if makeClient is not None:
                    client = makeClient(saved["serverUrl"])
                    client.loginWithApiKey(saved["key"])
            if client is not None:
                client.deleteApiKey(saved["keyId"])
                deleted = True
        except InferenceError:
            pass
    clearSavedLogin(settings)
    return deleted


class RecordedSettings:
    """A settings object for a worker thread (#451 UX review: no network on the UI
    thread). Reads come from a copy taken on the UI thread; writes and removals are
    recorded and replayed into the real settings with ``applyTo`` once the worker is
    done, so ``qt.QSettings`` is only ever touched on the UI thread."""

    def __init__(self, values: Optional[Dict[str, Any]] = None):
        self._values = dict(values or {})
        self._changes = []  # [(key, value)]; value None means removed

    @classmethod
    def copyOf(cls, settings, keys) -> "RecordedSettings":
        return cls({key: settings.value(key, "") for key in keys})

    def value(self, key: str, default: Any = None) -> Any:
        value = self._values.get(key)
        return default if value is None else value

    def setValue(self, key: str, value: Any) -> None:
        self._values[key] = value
        self._changes.append((key, value))

    def remove(self, key: str) -> None:
        self._values.pop(key, None)
        self._changes.append((key, None))

    def applyTo(self, settings) -> None:
        """Replay the recorded writes and removals, in order, then forget them."""
        changes, self._changes = self._changes, []
        for key, value in changes:
            if value is None:
                settings.remove(key)
            else:
                settings.setValue(key, value)
