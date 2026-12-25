"""D62 (0.25.16): open SegQueue14 when Slicer starts, and stay logged in. Opt-in.

``SegQueue14Lib/savedlogin.py`` holds the rules and has no Qt, so they are run
here against a dict standing in for ``qt.QSettings`` and the real client over a
stub HTTP session. The panel's wiring in ``SegQueue14.py`` is parsed, as
``test_segqueue14_module.py`` does. ``tests/slicer_selftest14.py``
(``run_saved_login``) runs the same paths inside Slicer.
"""

import ast
import sys
from pathlib import Path

import pytest
import requests

REPO = Path(__file__).resolve().parents[1]
_SRC = REPO / "src"
if str(_SRC) not in sys.path:
    sys.path.append(str(_SRC))
_EXTENSION14 = REPO / "slicer" / "SegQueue14"
if str(_EXTENSION14) not in sys.path:
    sys.path.insert(0, str(_EXTENSION14))

from SegQueue14Lib import SegQueue14Client, SegQueue14Error  # noqa: E402
from SegQueue14Lib import client as client14  # noqa: E402
from SegQueue14Lib import savedlogin as sl  # noqa: E402
from test_segqueue_client import FakeResponse, FakeSession  # noqa: E402

MODULE = _EXTENSION14 / "SegQueue14.py"
LIBFILE = _EXTENSION14 / "SegQueue14Lib" / "savedlogin.py"
SERVER = "https://segqueue.example.edu"
PASSWORD = "correct-horse-battery-staple"
KEY = "k" * 40


class Settings:
    """``qt.QSettings`` as the module uses it, recording every write."""

    def __init__(self, values=None):
        self.values = dict(values or {})
        self.writes = []

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.writes.append((key, value))
        self.values[key] = value

    def remove(self, key):
        self.values.pop(key, None)

    def contains(self, key):
        return key in self.values


def _girder(session=None):
    """A stub Girder: password login, API keys, ``user/me`` and the project."""
    state = {"keys": {}, "deleted": [], "tokens": set(), "minted": 0}

    def authenticate(call):
        assert call["auth"] == ("ann", PASSWORD)
        state["tokens"].add("pw-token")
        return FakeResponse(200, {"authToken": {"token": "pw-token"},
                                  "user": {"login": "ann", "_id": "u1"}})

    def createKey(call):
        assert call["headers"].get("Girder-Token") == "pw-token"
        state["created"] = dict(call["params"])
        state["keys"][KEY] = "key1"
        return FakeResponse(200, {"_id": "key1", "key": KEY, "name": call["params"]["name"]})

    def keyToken(call):
        # The key comes in the form body, never the query string (#452).
        assert "key" not in (call.get("params") or {})
        if call["data"]["key"] not in state["keys"]:
            return FakeResponse(400, {"message": "Invalid API key.", "type": "validation"})
        state["minted"] += 1
        token = "key-token-{}".format(state["minted"])
        state["tokens"].add(token)
        return FakeResponse(200, {"authToken": {"token": token}, "user": {"_id": "u1"}})

    def me(call):
        if call["headers"].get("Girder-Token") not in state["tokens"]:
            return FakeResponse(401, {"message": "token expired"})
        return FakeResponse(200, {"login": "ann", "_id": "u1"})

    def deleteKey(call):
        state["deleted"].append(call["url"].rsplit("/", 1)[1])
        state["keys"].clear()
        return FakeResponse(200, {"message": "Deleted"})

    session = session or FakeSession()
    session.responses.update({
        ("GET", "user/authentication"): authenticate,
        ("POST", "api_key/token"): keyToken,
        ("POST", "/api_key"): createKey,
        ("DELETE", "api_key/key1"): deleteKey,
        ("GET", "user/me"): me,
    })
    return session, state


def _passwordClient(session):
    client = SegQueue14Client(SERVER, session=session, extensionVersion="0.25.16")
    client.login("ann", PASSWORD)
    return client


def _accept(settings, session, yes=True, dontShowAgain=False):
    client = _passwordClient(session)
    return sl.answerOffer(settings, yes, dontShowAgain,
                          lambda: sl.saveLogin(settings, client, SERVER, "lab-pc-7"))


# ------------------------------------------------------------------ the offer


def test_the_offer_is_pending_on_a_fresh_install():
    assert sl.offerPending(Settings())


def test_yes_opens_at_startup_saves_the_login_and_never_asks_again():
    settings = Settings({sl.HOME_MODULE_KEY: "Welcome"})
    session, state = _girder()
    assert _accept(settings, session, yes=True) is None
    assert settings.values[sl.HOME_MODULE_KEY] == "SegQueue14"
    assert sl.openAtStartupOn(settings)
    assert sl.savedLogin(settings) == {"key": KEY, "keyId": "key1", "login": "ann",
                                       "serverUrl": SERVER}
    assert state["created"]["name"] == "SegQueue14 on lab-pc-7"
    assert not sl.offerPending(settings)
    # Even with the saved login forgotten, a Yes is not asked again.
    sl.clearSavedLogin(settings)
    assert not sl.offerPending(settings)


def test_no_changes_nothing_and_asks_again_at_the_next_login():
    settings = Settings({sl.HOME_MODULE_KEY: "Welcome"})
    session, state = _girder()
    assert _accept(settings, session, yes=False, dontShowAgain=False) is None
    assert settings.writes == []
    assert "created" not in state
    assert sl.offerPending(settings)


def test_no_with_dont_show_again_saves_nothing_but_that():
    settings = Settings({sl.HOME_MODULE_KEY: "Welcome"})
    session, state = _girder()
    assert _accept(settings, session, yes=False, dontShowAgain=True) is None
    assert settings.writes == [(sl.KEY_OFFER_ANSWERED, True)]
    assert "created" not in state
    assert not sl.offerPending(settings)
    assert settings.values[sl.HOME_MODULE_KEY] == "Welcome"


def test_the_answer_is_read_back_from_qsettings_strings():
    # QSettings hands back "true"/"false" after a restart.
    assert not sl.offerPending(Settings({sl.KEY_OFFER_ANSWERED: "true"}))
    assert sl.offerPending(Settings({sl.KEY_OFFER_ANSWERED: "false"}))


def test_yes_without_an_api_key_keeps_startup_and_asks_again():
    settings = Settings()
    session, _ = _girder()
    session.responses[("POST", "/api_key")] = FakeResponse(
        400, {"message": "API key functionality is disabled on this instance."})
    error = _accept(settings, session, yes=True)
    assert "could not be saved" in error and "disabled" in error
    assert sl.openAtStartupOn(settings)
    assert not sl.hasSavedLogin(settings)
    assert sl.offerPending(settings)


def test_the_offer_is_not_made_while_a_login_is_saved():
    settings = Settings()
    _accept(settings, _girder()[0])
    settings.remove(sl.KEY_OFFER_ANSWERED)
    assert not sl.offerPending(settings)


# ------------------------------------------------------------- open at startup


@pytest.mark.parametrize("before", ["Welcome", "Data", "SegmentEditor"])
def test_turning_startup_off_restores_the_home_module_it_replaced(before):
    settings = Settings({sl.HOME_MODULE_KEY: before})
    sl.setOpenAtStartup(settings, True)
    assert settings.values[sl.HOME_MODULE_KEY] == "SegQueue14"
    sl.setOpenAtStartup(settings, True)  # twice does not lose the original
    sl.setOpenAtStartup(settings, False)
    assert settings.values[sl.HOME_MODULE_KEY] == before
    assert sl.KEY_PREVIOUS_HOME not in settings.values


def test_turning_startup_off_with_no_home_module_before_removes_it():
    settings = Settings()
    sl.setOpenAtStartup(settings, True)
    sl.setOpenAtStartup(settings, False)
    assert sl.HOME_MODULE_KEY not in settings.values
    assert sl.KEY_PREVIOUS_HOME not in settings.values


def test_a_home_module_chosen_since_in_slicer_is_left_alone():
    settings = Settings({sl.HOME_MODULE_KEY: "Welcome"})
    sl.setOpenAtStartup(settings, True)
    settings.setValue(sl.HOME_MODULE_KEY, "Data")
    assert not sl.openAtStartupOn(settings)
    sl.setOpenAtStartup(settings, False)
    assert settings.values[sl.HOME_MODULE_KEY] == "Data"


# -------------------------------------------------------------- the API key


def test_the_key_has_full_user_scope_and_one_day_tokens():
    """No ``scope`` is Girder's full user scope. Girder refuses ``core.user_auth``
    as a key scope, and every SegQueue14 route is ``@access.user``, which the
    narrower scopes do not pass (checked against Girder 5.0.27 on #429)."""
    settings = Settings()
    session, state = _girder()
    _accept(settings, session)
    params = state["created"]
    assert "scope" not in params
    assert params["tokenDuration"] == 1
    assert client14.API_KEY_SCOPE is None


def test_a_saved_login_logs_in_and_names_the_user():
    settings = Settings()
    session, _ = _girder()
    _accept(settings, session)
    client = SegQueue14Client(SERVER, session=session)
    outcome, user, message = sl.autoLogin(
        settings, lambda url, key: client.loginWithApiKey(key))
    assert (outcome, message) == (sl.AUTO_OK, "")
    assert user["login"] == "ann"
    assert client.loggedIn and client.apiKey == KEY
    assert sl.hasSavedLogin(settings)


def test_a_refused_key_is_dropped_and_says_so():
    settings = Settings()
    session, state = _girder()
    _accept(settings, session)
    state["keys"].clear()  # revoked on the server
    client = SegQueue14Client(SERVER, session=session)
    outcome, user, message = sl.autoLogin(
        settings, lambda url, key: client.loginWithApiKey(key))
    assert outcome == sl.AUTO_EXPIRED and user is None
    assert message == "Saved login expired, please log in."
    assert not client.loggedIn and client.apiKey is None
    for key in sl.SAVED_LOGIN_KEYS:
        assert key not in settings.values
    # The offer comes back only if it was not answered: it was (Yes).
    assert not sl.offerPending(settings)


def test_an_unreachable_server_keeps_the_saved_login():
    settings = Settings()
    _accept(settings, _girder()[0])

    def offline(call):
        raise requests.ConnectionError("no route to host")

    session = FakeSession({("POST", "api_key/token"): offline})
    client = SegQueue14Client(SERVER, session=session)
    outcome, _, message = sl.autoLogin(
        settings, lambda url, key: client.loginWithApiKey(key))
    assert outcome == sl.AUTO_UNREACHABLE and "reach the server" in message
    assert sl.hasSavedLogin(settings)


def test_any_other_failure_keeps_the_login_and_passes_the_servers_words():
    settings = Settings()
    _accept(settings, _girder()[0])

    def tooOld(url, key):
        raise SegQueue14Error("Update the SegQueue14 module", status=426)

    outcome, _, message = sl.autoLogin(settings, tooOld)
    assert outcome == sl.AUTO_FAILED and message == "Update the SegQueue14 module"
    assert sl.hasSavedLogin(settings)


def test_an_account_refused_by_segqueue14_keeps_the_saved_login():
    """403 is "not in the annotator group": the key is fine, the account is not."""
    settings = Settings()
    _accept(settings, _girder()[0])

    def notInGroup(url, key):
        raise SegQueue14Error("Your account is not in the SegQueue14 annotator group",
                              status=403)

    outcome, _, message = sl.autoLogin(settings, notInGroup)
    assert outcome == sl.AUTO_FAILED and "annotator group" in message
    assert sl.hasSavedLogin(settings)


def test_nothing_saved_is_no_auto_login():
    called = []
    outcome, user, _ = sl.autoLogin(Settings(), lambda *a: called.append(a))
    assert (outcome, user, called) == (sl.AUTO_NONE, None, [])


def test_an_expired_token_is_renewed_from_the_key_once():
    session, state = _girder()
    settings = Settings()
    _accept(settings, session)
    client = SegQueue14Client(SERVER, session=session)
    client.loginWithApiKey(KEY)
    state["tokens"].discard(client.token)  # the one-day token lapsed
    old = client.token
    assert client.whoami()["login"] == "ann"
    assert client.token != old
    # A key revoked since is not retried forever: one renewal, then the error.
    state["keys"].clear()
    state["tokens"].clear()
    with pytest.raises(SegQueue14Error, match="session has expired"):
        client.whoami()


def _assertKeyNeverInAUrl(session):
    """No request's URL or query string carries the key (#452)."""
    assert session.calls
    for call in session.calls:
        assert KEY not in call["url"]
        assert KEY not in repr(call.get("params"))
        prepared = requests.Request(call["method"], call["url"],
                                    params=call.get("params"),
                                    data=call.get("data")).prepare()
        assert KEY not in prepared.url


def test_the_key_never_travels_in_a_url():
    """A URL lands in janus's nginx access log and any proxy's (#452), so the
    key goes in the POST body: on login, and on every token renewal."""
    session, state = _girder()
    _accept(Settings(), session)
    session.calls.clear()
    client = SegQueue14Client(SERVER, session=session)
    client.loginWithApiKey(KEY)
    state["tokens"].discard(client.token)  # force a renewal from the key
    client.whoami()
    minted = [c for c in session.calls if c["url"].endswith("api_key/token")]
    assert len(minted) == 2
    for call in minted:
        assert call["method"] == "POST"
        assert call["data"] == {"key": KEY}
        prepared = requests.Request("POST", call["url"], params=call.get("params"),
                                    data=call["data"]).prepare()
        assert prepared.body == "key=" + KEY
    _assertKeyNeverInAUrl(session)


def test_a_password_login_is_never_renewed():
    session, _ = _girder()
    client = _passwordClient(session)
    client.token = "stale"
    with pytest.raises(SegQueue14Error, match="session has expired"):
        client.whoami()
    assert not session.pathsFor("POST")


def test_a_worker_threads_client_carries_the_key():
    client = SegQueue14Client(SERVER, session=FakeSession())
    client.apiKey, client.token = KEY, "t"
    assert client.detached().apiKey == KEY
    client.logout()
    assert client.apiKey is None


# ------------------------------------------------------------------ forget me


def test_forget_me_deletes_the_key_on_the_server_and_every_saved_setting():
    settings = Settings({sl.HOME_MODULE_KEY: "Welcome"})
    session, state = _girder()
    _accept(settings, session)
    client = SegQueue14Client(SERVER, session=session)
    client.loginWithApiKey(KEY)
    assert sl.forget(settings, client) is True
    assert state["deleted"] == ["key1"]
    for key in sl.SAVED_LOGIN_KEYS:
        assert key not in settings.values
    assert not sl.hasSavedLogin(settings)


def test_forget_me_logged_out_logs_in_with_the_key_just_to_delete_it():
    settings = Settings()
    session, state = _girder()
    _accept(settings, session)
    made = []

    def makeClient(url):
        made.append(url)
        return SegQueue14Client(url, session=session)

    assert sl.forget(settings, None, makeClient) is True
    assert made == [SERVER] and state["deleted"] == ["key1"]
    assert not any(k in settings.values for k in sl.SAVED_LOGIN_KEYS)


def test_forget_me_offline_still_clears_this_computer():
    settings = Settings()
    _accept(settings, _girder()[0])

    def offline(call):
        raise requests.ConnectionError("offline")

    session = FakeSession({("POST", "api_key/token"): offline})
    assert sl.forget(settings, None, lambda url: SegQueue14Client(url, session=session)) is False
    assert not any(k in settings.values for k in sl.SAVED_LOGIN_KEYS)


# --------------------------------------------------- the password is never saved


def test_no_saved_value_is_the_password_or_a_session_token():
    settings = Settings({sl.HOME_MODULE_KEY: "Welcome"})
    session, state = _girder()
    _accept(settings, session)
    client = SegQueue14Client(SERVER, session=session)
    sl.autoLogin(settings, lambda url, key: client.loginWithApiKey(key))
    sl.setOpenAtStartup(settings, False)
    sl.forget(settings, client)
    written = " ".join("{}={}".format(k, v) for k, v in settings.writes)
    assert PASSWORD not in written
    for token in state["tokens"]:
        assert token not in written


def _setValueCalls(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "setValue"):
            yield ast.get_source_segment(path.read_text(encoding="utf-8"), node)


@pytest.mark.parametrize("path", [MODULE, LIBFILE], ids=lambda p: p.name)
def test_no_code_path_writes_a_password_or_token_to_settings(path):
    calls = list(_setValueCalls(path))
    assert calls
    for call in calls:
        lowered = call.lower()
        assert "password" not in lowered and "token" not in lowered, call


def test_save_login_is_never_handed_the_password():
    tree = ast.parse(LIBFILE.read_text(encoding="utf-8"))
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef):
            assert not any("password" in a.arg.lower() for a in fn.args.args), fn.name


# ------------------------------------------------------------- the panel wiring


def _body(name):
    source = MODULE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    cls = next(n for n in ast.walk(tree)
               if isinstance(n, ast.ClassDef) and n.name == "SegQueue14Widget")
    fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name)
    return ast.get_source_segment(source, fn)


def test_the_offer_follows_a_password_login_and_never_an_auto_login():
    login = _body("onLogin")
    assert login.index("self._loggedIn(") < login.index("self._offerStayLoggedIn(server)")
    assert "_offerStayLoggedIn" not in _body("_autoLogin")


def test_the_offer_is_yes_no_and_dont_show_again():
    box = _body("_stayLoggedInBox")
    assert "qt.QDialog(" in box and "savedlogin.OFFER_TEXT" in box
    # Never parentless: PythonQt would own it, and deleteLater crashed Slicer at exit.
    assert "qt.QDialog(slicer.util.mainWindow() or self.parent)" in box
    assert "qt.QCheckBox(savedlogin.DONT_SHOW_AGAIN)" in box
    assert 'qt.QPushButton("Yes")' in box and 'qt.QPushButton("No")' in box
    assert "no.setDefault(True)" in box
    # A bare ``clicked.connect(dialog.reject)`` never closes it in PythonQt.
    assert "no.clicked.connect(lambda: dialog.reject())" in box
    assert "yes.clicked.connect(lambda: dialog.accept())" in box
    # Not QMessageBox.setCheckBox: on macOS Qt 6 keeps that box in a native alert.
    assert "qt.QMessageBox(" not in box and ".setCheckBox(" not in box
    ask = _body("_askStayLoggedIn")
    assert "bool(dontShow.checked)" in ask and "bool(clicked)" in ask
    assert sl.OFFER_TEXT == ("Open SegQueue when Slicer starts, and keep you logged in on "
                             "this computer? Only choose Yes on a computer that only you use.")


def test_a_saved_login_is_tried_when_the_module_opens():
    source = MODULE.read_text(encoding="utf-8")
    assert "qt.QTimer.singleShot(0, self._autoLogin)" in source
    auto = _body("_autoLogin")
    assert "self.logic.connectWithApiKey" in auto
    assert "saved=True" in auto
    assert "savedlogin.EXPIRED_MESSAGE" in auto
    assert "self.loginBox.collapsed = False" in auto


def test_the_status_line_starts_with_the_login_name():
    assert "self.statusLabel.setText(login + quota)" in _body("_loggedIn")


def test_forget_me_and_the_startup_checkbox_are_in_the_panel():
    build = _body("_buildLoginSection")
    assert "qt.QCheckBox(savedlogin.OPEN_AT_STARTUP)" in build
    assert "self.openAtStartupCheck.toggled.connect(self.onOpenAtStartupToggled)" in build
    assert "qt.QPushButton(savedlogin.FORGET_ME)" in build
    assert "self.forgetButton.clicked.connect(self.onForgetMe)" in build
    forget = _body("onForgetMe")
    assert forget.index("savedlogin.forget(") < forget.index("self._logOut()")
    assert "self.forgetButton.setVisible(savedlogin.hasSavedLogin(settings))" in _body(
        "_syncSavedLoginControls")
    assert "savedlogin.setOpenAtStartup(self._settings(), bool(on))" in _body(
        "onOpenAtStartupToggled")
    assert "self._syncSavedLoginControls()" in MODULE.read_text(encoding="utf-8")
    assert "self._logOut()" in _body("onLogout")
