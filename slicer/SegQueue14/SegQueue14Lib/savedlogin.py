"""Open SegQueue14 when Slicer starts, and stay logged in (D62). No Slicer, no Qt.

Both are opt-in. They are offered once, right after a successful password login,
with Yes, No and "Don't show this again". Yes turns both on. No changes nothing,
and the offer comes back at the next login unless "Don't show this again" was
ticked.

**Open at startup** sets Slicer's ``Modules/HomeModule`` to ``SegQueue14``. The
value it replaced is kept, so turning it off puts that value back.

**Stay logged in never stores the password.** It stores a Girder API key made
for this computer (``SegQueue14 on <hostname>``), with the login name and the
server address. The key is plain text in the OS user's Slicer settings file, so
it is offered only for "a computer that only you use". "Log out and forget me"
deletes the key on the server (best effort) and every saved setting.

Every function takes ``settings``, any object with ``value(key, default)``,
``setValue(key, value)``, ``remove(key)`` and ``contains(key)``. In Slicer that
is ``qt.QSettings()``, which is per OS user. In tests it is a dict.
"""

from typing import Any, Callable, Dict, Optional, Tuple

from .client import SegQueue14Error

#: Slicer's setting for the module it opens at startup.
HOME_MODULE_KEY = "Modules/HomeModule"
#: This module's name, as ``Modules/HomeModule`` names it.
MODULE_NAME = "SegQueue14"

#: Set when the offer has been answered for good: Yes, or No with "Don't show
#: this again".
KEY_OFFER_ANSWERED = "SegQueue14/startupOffer/answered"
#: ``Modules/HomeModule`` as it was before "open at startup" replaced it ("" if
#: it was not set).
KEY_PREVIOUS_HOME = "SegQueue14/openAtStartup/previousHomeModule"
#: The saved login. Never the password, and never a session token.
KEY_SAVED_API_KEY = "SegQueue14/savedLogin/apiKey"
KEY_SAVED_KEY_ID = "SegQueue14/savedLogin/apiKeyId"
KEY_SAVED_LOGIN = "SegQueue14/savedLogin/login"
KEY_SAVED_SERVER = "SegQueue14/savedLogin/serverUrl"
SAVED_LOGIN_KEYS = (KEY_SAVED_API_KEY, KEY_SAVED_KEY_ID, KEY_SAVED_LOGIN, KEY_SAVED_SERVER)

#: The offer, word for word from D62.
OFFER_TEXT = ("Open SegQueue when Slicer starts, and keep you logged in on this "
              "computer? Only choose Yes on a computer that only you use.")
DONT_SHOW_AGAIN = "Don't show this again"
OPEN_AT_STARTUP = "Open SegQueue when Slicer starts"
FORGET_ME = "Log out and forget me on this computer"
#: Shown when a saved login no longer works (revoked, deleted, another server).
EXPIRED_MESSAGE = "Saved login expired, please log in."
#: Shown when the server could not be reached with a saved login. The login is
#: kept: a laptop that starts offline has not lost it.
UNREACHABLE_MESSAGE = "Could not reach the server. Log in when you are online."

#: ``autoLogin`` outcomes.
AUTO_NONE = "none"
AUTO_OK = "ok"
AUTO_EXPIRED = "expired"
AUTO_UNREACHABLE = "unreachable"
AUTO_FAILED = "failed"

#: The HTTP statuses that mean the key itself was refused: Girder answers an
#: unknown or inactive key with 400 ("Invalid API key."), and a token it no
#: longer honours with 401. Not 403: that is SegQueue14 refusing the account
#: (not in the annotator group), which a fresh password login would not fix.
_KEY_REFUSED = (400, 401)


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _isOn(value: Any) -> bool:
    """A QSettings value as a bool: QSettings hands back "true"/"false" strings."""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


# ------------------------------------------------------------------ the offer


def offerPending(settings) -> bool:
    """Whether to offer at this login: not answered for good, and no saved login."""
    return not _isOn(settings.value(KEY_OFFER_ANSWERED, False)) and not hasSavedLogin(settings)


def answerOffer(settings, yes: bool, dontShowAgain: bool,
                saveLoginNow: Callable[[], None]) -> Optional[str]:
    """Apply the annotator's answer. Returns an error message, or None.

    Yes turns on open at startup and calls ``saveLoginNow`` (which makes the API
    key and saves it), then the offer is never shown again. If the key cannot be
    made, open at startup stays on, nothing else is saved, and the offer comes
    back at the next login. No changes nothing; with ``dontShowAgain`` the offer
    is never shown again.
    """
    if not yes:
        if dontShowAgain:
            settings.setValue(KEY_OFFER_ANSWERED, True)
        return None
    setOpenAtStartup(settings, True)
    try:
        saveLoginNow()
    except SegQueue14Error as exc:
        clearSavedLogin(settings)
        return ("SegQueue will open when Slicer starts, but your login could not be "
                "saved, so you will still log in each time.\n\n{}".format(exc))
    settings.setValue(KEY_OFFER_ANSWERED, True)
    return None


# -------------------------------------------------------------- open at startup


def openAtStartupOn(settings) -> bool:
    return _text(settings.value(HOME_MODULE_KEY, "")) == MODULE_NAME


def setOpenAtStartup(settings, on: bool) -> None:
    """Make SegQueue14 Slicer's startup module, or put back the one it replaced.

    Turning it off when someone has since chosen another startup module in
    Slicer's own settings leaves their choice alone.
    """
    current = _text(settings.value(HOME_MODULE_KEY, ""))
    if on:
        if current != MODULE_NAME:
            settings.setValue(KEY_PREVIOUS_HOME, current)
            settings.setValue(HOME_MODULE_KEY, MODULE_NAME)
        return
    if current == MODULE_NAME:
        previous = _text(settings.value(KEY_PREVIOUS_HOME, ""))
        if previous and previous != MODULE_NAME:
            settings.setValue(HOME_MODULE_KEY, previous)
        else:
            settings.remove(HOME_MODULE_KEY)
    settings.remove(KEY_PREVIOUS_HOME)


# --------------------------------------------------------------- stay logged in


def keyName(hostname: str) -> str:
    """The API key's name on the server, so it can be found and deleted there."""
    return "SegQueue14 on {}".format((hostname or "").strip() or "this computer")


def saveLogin(settings, client, serverUrl: str, hostname: str) -> None:
    """Make an API key for the logged-in user and save it, with the login name
    and the server. The password is not an argument: it is never saved."""
    doc = client.createApiKey(keyName(hostname)) or {}
    key = _text(doc.get("key"))
    if not key:
        raise SegQueue14Error("The server did not return an API key.")
    settings.setValue(KEY_SAVED_API_KEY, key)
    settings.setValue(KEY_SAVED_KEY_ID, _text(doc.get("_id")))
    settings.setValue(KEY_SAVED_LOGIN, _text((client.user or {}).get("login")))
    settings.setValue(KEY_SAVED_SERVER, serverUrl)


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
    (``AUTO_EXPIRED``). An unreachable server keeps it (``AUTO_UNREACHABLE``),
    as does any other failure (``AUTO_FAILED``, with the server's message).
    Every failure leaves the caller showing the login form: nothing is lost.
    """
    saved = savedLogin(settings)
    if saved is None:
        return AUTO_NONE, None, ""
    try:
        user = connect(saved["serverUrl"], saved["key"])
    except SegQueue14Error as exc:
        if exc.status in _KEY_REFUSED:
            clearSavedLogin(settings)
            return AUTO_EXPIRED, None, EXPIRED_MESSAGE
        if exc.status is None:
            return AUTO_UNREACHABLE, None, UNREACHABLE_MESSAGE
        return AUTO_FAILED, None, str(exc)
    return AUTO_OK, user, ""


def forget(settings, client=None,
           makeClient: Optional[Callable[[str], Any]] = None) -> bool:
    """Delete the saved key on the server (best effort) and every saved setting.

    Uses ``client`` when it is logged in, else logs in with the saved key through
    ``makeClient(serverUrl)`` just to delete it. Returns whether the server
    deleted the key. The local settings are cleared either way.
    """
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
        except SegQueue14Error:
            pass
    clearSavedLogin(settings)
    return deleted
