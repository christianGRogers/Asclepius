"""Inference Engine, plain http servers (D76): the per-server confirmation
(``InferenceEngineLib/httpconsent.py``) and the panel's use of it."""

import ast
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
_MODULE = REPO / "slicer" / "InferenceEngine"
if str(_MODULE) not in sys.path:
    sys.path.insert(0, str(_MODULE))

from InferenceEngineLib import httpconsent  # noqa: E402

SOURCE = (_MODULE / "InferenceEngine.py").read_text(encoding="utf-8")


class DictSettings:
    def __init__(self):
        self.data = {}

    def value(self, key, default=None):
        return self.data.get(key, default)

    def setValue(self, key, value):
        self.data[key] = value

    def remove(self, key):
        self.data.pop(key, None)


def _method(cls, name):
    tree = ast.parse(SOURCE)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == cls:
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == name:
                    return ast.get_source_segment(SOURCE, item)
    raise AssertionError("{}.{} not found".format(cls, name))


def test_an_http_server_needs_confirmation_and_https_never_does():
    settings = DictSettings()
    assert httpconsent.needsConfirmation(settings, "http://lab.example.org:8080")
    assert not httpconsent.needsConfirmation(settings, "https://lab.example.org")
    assert not httpconsent.needsConfirmation(settings, "lab.example.org")  # gets https
    assert not httpconsent.needsConfirmation(settings, "")  # janus, https
    assert not httpconsent.needsConfirmation(settings, "ftp://x")  # the client refuses it


def test_the_confirmation_is_remembered_per_normalized_server():
    settings = DictSettings()
    httpconsent.confirm(settings, "http://lab.example.org:8080/")
    for same in ("http://lab.example.org:8080", "http://lab.example.org:8080/api/v1",
                 "  http://lab.example.org:8080/  "):
        assert httpconsent.isConfirmed(settings, same), same
        assert not httpconsent.needsConfirmation(settings, same), same
    # Another port, another host, or the same host on https are other servers.
    assert httpconsent.needsConfirmation(settings, "http://lab.example.org:9090")
    assert httpconsent.needsConfirmation(settings, "http://other.example.org:8080")
    assert json.loads(settings.data[httpconsent.KEY_HTTP_CONFIRMED]) == [
        "http://lab.example.org:8080/api/v1"]


def test_confirming_twice_stores_once_and_https_is_never_stored():
    settings = DictSettings()
    httpconsent.confirm(settings, "http://a.example")
    httpconsent.confirm(settings, "http://a.example/")
    httpconsent.confirm(settings, "https://b.example")
    httpconsent.confirm(settings, "ftp://c.example")
    assert httpconsent.confirmedServers(settings) == ["http://a.example/api/v1"]


def test_forget_drops_one_server_and_the_key_with_the_last():
    settings = DictSettings()
    httpconsent.confirm(settings, "http://a.example")
    httpconsent.confirm(settings, "http://b.example")
    assert httpconsent.forget(settings, "http://a.example/")
    assert not httpconsent.forget(settings, "http://a.example")
    assert httpconsent.needsConfirmation(settings, "http://a.example")
    assert httpconsent.isConfirmed(settings, "http://b.example")
    assert httpconsent.forget(settings, "http://b.example")
    assert httpconsent.KEY_HTTP_CONFIRMED not in settings.data


def test_a_damaged_setting_reads_as_nothing_confirmed():
    for raw in ("not json", json.dumps({"a": 1}), json.dumps([3, None, ""]), None):
        settings = DictSettings()
        settings.data[httpconsent.KEY_HTTP_CONFIRMED] = raw
        assert httpconsent.confirmedServers(settings) == []
        assert httpconsent.needsConfirmation(settings, "http://a.example")
    settings = DictSettings()
    settings.data[httpconsent.KEY_HTTP_CONFIRMED] = ["http://a.example/api/v1"]  # a QStringList
    assert httpconsent.isConfirmed(settings, "http://a.example")


def test_the_words_say_unencrypted_password_token_and_the_saved_login():
    text = httpconsent.confirmText(False).lower()
    assert "unencrypted" in text and "password" in text and "token" in text
    assert "same network" in text and "saved login" not in text
    assert "saved login is also sent unencrypted" in httpconsent.confirmText(True).lower()
    warning = httpconsent.warningText(False)
    assert "Not encrypted: this server uses http" in warning
    assert "saved login" not in warning
    assert "saved login is also sent unencrypted" in httpconsent.warningText(True).lower()
    for value in vars(httpconsent).values():
        if isinstance(value, str):
            assert "\u2014" not in value  # the module's text rule: no em dash


def test_the_setting_is_the_modules_own():
    assert httpconsent.KEY_HTTP_CONFIRMED.startswith("InferenceEngine/")


def test_the_panel_asks_before_sending_anything_over_http():
    login = _method("InferenceEngineWidget", "onLogin")
    ask = login.index("httpconsent.needsConfirmation(")
    # The check comes before the password is read and cleared, and before the worker.
    assert ask < login.index("self.passwordEdit.setText(\"\")")
    assert ask < login.index("self._startBackground(")
    assert "self.httpConfirmBox.setVisible(True)" in login
    confirm = _method("InferenceEngineWidget", "onConfirmHttp")
    assert "httpconsent.confirm(self._settings()" in confirm and "self.onLogin()" in confirm
    assert "httpconsent.forget(self._settings()" in _method("InferenceEngineWidget",
                                                            "onForgetHttp")


def test_the_panel_warns_while_logged_in_over_http():
    logged = _method("InferenceEngineWidget", "_loggedIn")
    assert "httpconsent.isPlainHttp(" in logged
    assert "self.httpWarningLabel.setVisible(plainHttp)" in logged
    assert "httpconsent.warningText(hasSaved)" in logged
    assert "self.httpWarningLabel.setVisible(False)" in _method("InferenceEngineWidget",
                                                                "_logOut")


def test_a_saved_http_login_whose_confirmation_was_forgotten_does_not_log_in():
    auto = _method("InferenceEngineWidget", "_autoLogin")
    assert auto.index("httpconsent.needsConfirmation(") < auto.index("self._startBackground(")


def test_segqueue14_and_model_release_upload_stay_https_only():
    """D76 is the Inference Engine's alone."""
    import re

    seg = (REPO / "slicer" / "SegQueue14" / "SegQueue14Lib" / "client.py")
    if seg.is_file():
        assert "httpconsent" not in seg.read_text(encoding="utf-8")
    hits = [p for p in REPO.glob("src/**/*.py")
            if re.search(r"httpconsent|isPlainHttp", p.read_text(encoding="utf-8"))]
    assert hits == []
