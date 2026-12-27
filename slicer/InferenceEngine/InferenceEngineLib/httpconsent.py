"""Plain http servers (D76). No Slicer, no Qt.

The Inference Engine accepts an ``http://`` server for any host, but before the
first login to one the panel says what that means and the user confirms with a
button. The confirmation is remembered per server (the normalized URL, as
``client.normalizeServerUrl`` gives it) in the module's own settings, under
``InferenceEngine/httpConfirmed``, as a JSON list. A control in the server settings
forgets it.

Every function takes ``settings``, any object with ``value(key, default)``,
``setValue(key, value)`` and ``remove(key)``: ``qt.QSettings()`` in Slicer, a
dict-backed stand-in in tests.
"""

import json
from typing import List, Optional

from .client import InferenceError, isPlainHttp, normalizeServerUrl

KEY_HTTP_CONFIRMED = "InferenceEngine/httpConfirmed"

#: Shown above the confirm button, before the first login to an http server.
CONFIRM_TEXT = ("<b>This server uses plain http, not https.</b> Your password and "
                "the session token will be sent unencrypted: anyone on the same "
                "network can read them.")
#: Added to it when "Stay logged in on this computer" is ticked.
CONFIRM_STAY_TEXT = ("Your saved login is also sent unencrypted, each time Slicer "
                     "logs you in.")
CONFIRM_BUTTON = "Send unencrypted and log in"
CANCEL_BUTTON = "Cancel"
#: The standing warning while logged in over http.
WARNING_TEXT = "Not encrypted: this server uses http."
WARNING_DETAIL = "Your password and session token can be read on the same network."
WARNING_SAVED_TEXT = "Your saved login is also sent unencrypted."
FORGET_BUTTON = "Forget the http confirmation for this server"
#: A saved login to an http server whose confirmation was forgotten.
AUTO_LOGIN_NEEDS_CONFIRM = ("This server uses plain http. Log in again to confirm "
                            "sending your login unencrypted.")


def _key(serverUrl: Optional[str]) -> Optional[str]:
    try:
        return normalizeServerUrl(serverUrl)
    except InferenceError:
        return None


def confirmedServers(settings) -> List[str]:
    """Every http server confirmed on this computer (normalized URLs)."""
    raw = settings.value(KEY_HTTP_CONFIRMED, "")
    if isinstance(raw, (list, tuple)):
        values = list(raw)
    else:
        try:
            values = json.loads(str(raw or "") or "[]")
        except ValueError:
            values = []
    if not isinstance(values, list):
        return []
    return [v for v in values if isinstance(v, str) and v]


def isConfirmed(settings, serverUrl: Optional[str]) -> bool:
    key = _key(serverUrl)
    return key is not None and key in confirmedServers(settings)


def needsConfirmation(settings, serverUrl: Optional[str]) -> bool:
    """True for an http server the user has not confirmed yet. False for https,
    and for an address the client refuses (it says why itself)."""
    return isPlainHttp(serverUrl) and not isConfirmed(settings, serverUrl)


def confirm(settings, serverUrl: Optional[str]) -> None:
    """Remember that the user confirmed this http server. https is ignored."""
    key = _key(serverUrl)
    if key is None or not isPlainHttp(key):
        return
    servers = confirmedServers(settings)
    if key not in servers:
        servers.append(key)
    settings.setValue(KEY_HTTP_CONFIRMED, json.dumps(servers))


def forget(settings, serverUrl: Optional[str]) -> bool:
    """Forget this server's confirmation. Returns whether there was one."""
    key = _key(serverUrl)
    servers = confirmedServers(settings)
    if key is None or key not in servers:
        return False
    servers.remove(key)
    if servers:
        settings.setValue(KEY_HTTP_CONFIRMED, json.dumps(servers))
    else:
        settings.remove(KEY_HTTP_CONFIRMED)
    return True


def confirmText(stayLoggedIn: bool) -> str:
    """What the panel says above the confirm button."""
    if stayLoggedIn:
        return "{} {}".format(CONFIRM_TEXT, CONFIRM_STAY_TEXT)
    return CONFIRM_TEXT


def warningText(savedLogin: bool) -> str:
    """The standing warning while logged in over http."""
    text = "<b>{}</b> {}".format(WARNING_TEXT, WARNING_DETAIL)
    if savedLogin:
        text += " " + WARNING_SAVED_TEXT
    return text
