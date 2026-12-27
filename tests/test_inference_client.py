"""Inference Engine (#446): the client and saved login against the fake server
(``tests/inference_fake.py``), so every request is a real HTTP request on
127.0.0.1 with no network beyond it."""

import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
_MODULE = REPO / "slicer" / "InferenceEngine"
if str(_MODULE) not in sys.path:
    sys.path.insert(0, str(_MODULE))
_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))

from inference_fake import FakeInferenceServer, buildModelBundle  # noqa: E402
from InferenceEngineLib import client as ic  # noqa: E402
from InferenceEngineLib import savedlogin  # noqa: E402
from InferenceEngineLib.client import InferenceClient, InferenceError  # noqa: E402


class DictSettings:
    def __init__(self):
        self.data = {}

    def value(self, key, default=None):
        return self.data.get(key, default)

    def setValue(self, key, value):
        self.data[key] = value

    def remove(self, key):
        self.data.pop(key, None)

    def contains(self, key):
        return key in self.data


@pytest.fixture
def server(tmp_path):
    with FakeInferenceServer() as srv:
        srv.bundle = srv.addModel(buildModelBundle(str(tmp_path / "bundles")))
        yield srv


def _client(server):
    return InferenceClient(server.url, moduleVersion="0.1.0")


def test_server_url_is_normalised():
    assert ic.normalizeServerUrl("") == "https://janus.bradensbay.com/api/v1"
    assert ic.normalizeServerUrl(None) == ic.DEFAULT_SERVER_URL + "/api/v1"
    assert ic.normalizeServerUrl("janus.example.com/") == "https://janus.example.com/api/v1"
    assert ic.normalizeServerUrl("https://x:8080/api/v1/") == "https://x:8080/api/v1"
    assert ic.normalizeServerUrl("http://localhost:8080/") == "http://localhost:8080/api/v1"
    assert ic.normalizeServerUrl("http://127.0.0.1:9/api/v1") == "http://127.0.0.1:9/api/v1"
    assert InferenceClient().serverUrl == "https://janus.bradensbay.com/api/v1"


def test_a_member_logs_in_and_sees_the_project_and_models(server):
    client = _client(server)
    user = client.login("alice", "alice-pw")
    assert user["login"] == "alice" and "password" not in user
    project = client.project()
    assert project["protocol"] == 1
    assert project["module"]["min_version"] == "0.1.0"
    rows = client.models()
    assert [r["name"] for r in rows] == ["tinymodel"]
    assert rows[0]["sha256"] == server.bundle.sha256


def test_every_request_carries_the_inference_headers(server):
    client = _client(server)
    client.login("alice", "alice-pw")
    client.project()
    for request in server.requests:
        assert request["headers"].get("Inference-Protocol") == "1"
        assert request["headers"].get("Inference-Client-Version") == "0.1.0"


def test_a_wrong_password_says_so(server):
    with pytest.raises(InferenceError) as info:
        _client(server).login("alice", "nope")
    assert info.value.status == 401
    assert "username and password" in str(info.value)


@pytest.mark.parametrize("style", ["flat", "extra"])
def test_a_non_member_is_refused_with_not_an_inference_user(server, style):
    server.setRefusalStyle(style)
    client = _client(server)
    client.login("bob", "bob-pw")
    for call in (client.project, client.models):
        with pytest.raises(InferenceError) as info:
            call()
        assert info.value.code == ic.NOT_AN_INFERENCE_USER
        assert info.value.noAccess
        assert info.value.status == 403
        assert "don't have access to models" in str(info.value)


def test_any_403_from_project_means_no_access():
    class Response:
        status_code = 403
        text = "Forbidden"
        reason = "Forbidden"

        def json(self):
            return {"message": "Access denied", "type": "access"}

    error = InferenceClient("https://x")._error(Response(), "inference/project")
    assert error.code == ic.NOT_AN_INFERENCE_USER


def test_refusal_code_shapes():
    assert ic.refusalCode({"code": "a"}) == "a"
    assert ic.refusalCode({"segqueueError": "b"}) == "b"
    assert ic.refusalCode({"message": "m", "extra": {"segqueueError": "c"}}) == "c"
    assert ic.refusalCode({"message": "m", "extra": {"code": "d"}}) == "d"
    assert ic.refusalCode({"message": "m", "type": "access"}) is None
    assert ic.refusalCode(None) is None


def test_an_unreachable_server_has_no_status():
    client = InferenceClient("http://127.0.0.1:9")
    with pytest.raises(InferenceError) as info:
        client.login("a", "b")
    assert info.value.status is None


def test_api_key_login_renews_an_expired_token(server):
    client = _client(server)
    client.login("alice", "alice-pw")
    key = client.createApiKey("Inference Engine on test")
    assert key["key"] and key["_id"]
    keyed = _client(server)
    keyed.loginWithApiKey(key["key"])
    assert keyed.user["login"] == "alice"
    server.expireTokens()
    assert keyed.models()  # a 401, a fresh token from the key, the same request again
    keyed.deleteApiKey(key["_id"])
    assert not server.apiKeys


def test_a_password_session_that_expires_says_log_in_again(server):
    client = _client(server)
    client.login("alice", "alice-pw")
    server.expireTokens()
    with pytest.raises(InferenceError) as info:
        client.models()
    assert info.value.status == 401 and "Log in again" in str(info.value)


def test_logout_forgets_locally(server):
    client = _client(server)
    client.login("alice", "alice-pw")
    client.logout()
    assert not client.loggedIn and client.token is None and client.apiKey is None


# ------------------------------------------------------------------- download


def test_download_writes_the_bundle(server, tmp_path):
    client = _client(server)
    client.login("alice", "alice-pw")
    dest = str(tmp_path / "dl" / "b.zip")
    seen = []
    size = client.downloadModel("tinymodel", "1.0.0", dest,
                                progress=lambda d, t: seen.append((d, t)))
    assert size == server.bundle.size
    assert Path(dest).read_bytes() == server.bundle.data
    assert not Path(dest + ".part").exists()
    assert seen[-1] == (server.bundle.size, server.bundle.size)
    assert server.downloads[-1]["user"] == "alice"


def test_a_dropped_download_resumes_with_a_range(server, tmp_path):
    big = server.addModel(buildModelBundle(
        str(tmp_path / "big"), name="bigmodel",
        extraFiles={"weights.bin": os.urandom(600 * 1024)}))
    client = _client(server)
    client.login("alice", "alice-pw")
    dest = str(tmp_path / "b.zip")
    server.cutNextDownloadAfter(400 * 1024)
    with pytest.raises(InferenceError, match="continues where it stopped"):
        client.downloadModel("bigmodel", "1.0.0", dest)
    have = Path(dest + ".part").stat().st_size
    # At most the chunk being read when the connection dropped is lost.
    assert 400 * 1024 - ic.CHUNK_BYTES <= have <= 400 * 1024
    client.downloadModel("bigmodel", "1.0.0", dest)
    assert Path(dest).read_bytes() == big.data
    last = server.downloads[-1]
    assert last["start"] == have and last["status"] == 206
    ranges = [r["headers"].get("Range") for r in server.requests if r["path"].endswith("download")]
    assert ranges[-1] == "bytes={}-".format(have)


def test_a_server_that_ignores_range_restarts_from_zero(server, tmp_path):
    client = _client(server)
    client.login("alice", "alice-pw")
    dest = str(tmp_path / "b.zip")
    Path(dest + ".part").write_bytes(b"garbage that is not the start of the zip")
    server.setIgnoreRange(True)
    client.downloadModel("tinymodel", "1.0.0", dest)
    assert Path(dest).read_bytes() == server.bundle.data
    assert server.downloads[-1]["status"] == 200


def test_a_part_as_long_as_the_file_starts_over(server, tmp_path):
    client = _client(server)
    client.login("alice", "alice-pw")
    dest = str(tmp_path / "b.zip")
    Path(dest + ".part").write_bytes(b"x" * (server.bundle.size + 5))
    client.downloadModel("tinymodel", "1.0.0", dest)
    assert Path(dest).read_bytes() == server.bundle.data


def test_a_cancelled_download_keeps_its_part(server, tmp_path):
    client = _client(server)
    client.login("alice", "alice-pw")
    dest = str(tmp_path / "b.zip")
    with pytest.raises(InferenceError) as info:
        client.downloadModel("tinymodel", "1.0.0", dest, cancelled=lambda: True)
    assert info.value.code == ic.CANCELLED
    assert not Path(dest).exists()


def test_an_unknown_model_is_a_404(server, tmp_path):
    client = _client(server)
    client.login("alice", "alice-pw")
    with pytest.raises(InferenceError) as info:
        client.downloadModel("nothere", "1.0.0", str(tmp_path / "x.zip"))
    assert info.value.status == 404 and info.value.code == "no_such_model"


def test_a_non_member_cannot_download(server, tmp_path):
    client = _client(server)
    client.login("bob", "bob-pw")
    with pytest.raises(InferenceError) as info:
        client.downloadModel("tinymodel", "1.0.0", str(tmp_path / "x.zip"))
    assert info.value.noAccess


def test_the_client_never_sends_a_request_body(server, tmp_path):
    """The CT never leaves the computer: no upload route, and the only body is the API
    key's form field (kept out of the URL)."""
    source = (REPO / "slicer" / "InferenceEngine" / "InferenceEngineLib" /
              "client.py").read_text(encoding="utf-8")
    assert source.count("data=") == 1 and 'data={"key": key}' in source
    for word in ("files=", "json=", "'PUT'", '"PUT"'):
        assert word not in source, word


# --------------------------------------------------------------- saved login


def test_stay_logged_in_saves_a_key_and_never_the_password(server):
    settings = DictSettings()
    client = _client(server)
    client.login("alice", "alice-pw")
    assert savedlogin.trySaveLogin(settings, client, server.url, "lab-pc") is None
    saved = savedlogin.savedLogin(settings)
    assert saved["login"] == "alice" and saved["serverUrl"] == server.url
    assert "alice-pw" not in repr(settings.data)
    assert all(k.startswith("InferenceEngine/") for k in settings.data)
    assert next(iter(server.apiKeys.values()))["name"] == "Inference Engine on lab-pc"


def test_auto_login_outcomes(server):
    settings = DictSettings()
    client = _client(server)
    client.login("alice", "alice-pw")
    savedlogin.saveLogin(settings, client, server.url, "pc")

    def connect(url, key):
        c = _client(server)
        c.loginWithApiKey(key)
        c.project()
        return c.user

    outcome, user, _ = savedlogin.autoLogin(settings, connect)
    assert outcome == savedlogin.AUTO_OK and user["login"] == "alice"

    server.setMember("alice", False)
    outcome, _, message = savedlogin.autoLogin(settings, connect)
    assert outcome == savedlogin.AUTO_NO_ACCESS and savedlogin.hasSavedLogin(settings)
    server.setMember("alice", True)

    assert savedlogin.forget(settings, None, lambda url: _client(server)) is True
    assert not savedlogin.hasSavedLogin(settings) and not server.apiKeys
    assert savedlogin.autoLogin(settings, connect)[0] == savedlogin.AUTO_NONE


def test_recorded_settings_replay_a_worker_threads_writes_on_the_ui_thread(server):
    """#451 UX review: login, auto-login and forget run on a worker thread, which
    writes only to a RecordedSettings; the panel replays it into QSettings after."""
    real = DictSettings()
    client = _client(server)
    client.login("alice", "alice-pw")
    recorded = savedlogin.RecordedSettings()
    assert savedlogin.trySaveLogin(recorded, client, server.url, "pc") is None
    assert not real.data  # nothing touched the real settings yet
    recorded.applyTo(real)
    assert savedlogin.savedLogin(real)["login"] == "alice"
    assert "alice-pw" not in repr(real.data)

    # A refused key: autoLogin on a copy removes it, and so does the replay.
    real.setValue(savedlogin.KEY_SAVED_API_KEY, "not-a-key")
    copy = savedlogin.RecordedSettings.copyOf(real, savedlogin.SAVED_LOGIN_KEYS)

    def connect(url, key):
        c = _client(server)
        c.loginWithApiKey(key)
        return c.user

    assert savedlogin.autoLogin(copy, connect)[0] == savedlogin.AUTO_EXPIRED
    assert savedlogin.hasSavedLogin(real)
    copy.applyTo(real)
    assert not savedlogin.hasSavedLogin(real)
    real.setValue(savedlogin.KEY_SAVED_API_KEY, "kept")
    copy.applyTo(real)  # the changes are replayed once only
    assert real.data[savedlogin.KEY_SAVED_API_KEY] == "kept"


def test_a_revoked_key_is_dropped(server):
    settings = DictSettings()
    settings.setValue(savedlogin.KEY_SAVED_API_KEY, "not-a-key")
    settings.setValue(savedlogin.KEY_SAVED_SERVER, server.url)

    def connect(url, key):
        return _client(server).loginWithApiKey(key)

    outcome, _, message = savedlogin.autoLogin(settings, connect)
    assert outcome == savedlogin.AUTO_EXPIRED and message == savedlogin.EXPIRED_MESSAGE
    assert not savedlogin.hasSavedLogin(settings)


def test_an_unreachable_server_keeps_the_saved_login():
    settings = DictSettings()
    settings.setValue(savedlogin.KEY_SAVED_API_KEY, "k")
    settings.setValue(savedlogin.KEY_SAVED_SERVER, "http://127.0.0.1:9")

    def connect(url, key):
        return InferenceClient(url).loginWithApiKey(key)

    assert savedlogin.autoLogin(settings, connect)[0] == savedlogin.AUTO_UNREACHABLE
    assert savedlogin.hasSavedLogin(settings)


def test_the_api_key_never_goes_in_a_url(server):
    client = _client(server)
    client.login("alice", "alice-pw")
    key = client.createApiKey("Inference Engine on test")["key"]
    keyed = _client(server)
    keyed.loginWithApiKey(key)  # the fake refuses a key in the query string
    assert all(key not in r["path"] for r in server.requests)


@pytest.mark.parametrize("url, expected", [
    ("http://janus.bradensbay.com", "http://janus.bradensbay.com/api/v1"),
    ("http://10.0.0.5:8080/", "http://10.0.0.5:8080/api/v1"),
    ("HTTP://Lab-Server.example.org/api/v1", "HTTP://Lab-Server.example.org/api/v1"),
])
def test_plain_http_is_accepted_for_any_host(url, expected):
    """D76: http for any host, kept as typed; the panel confirms and warns."""
    assert ic.normalizeServerUrl(url) == expected
    assert ic.isPlainHttp(url)
    assert InferenceClient(url).serverUrl == expected


def test_an_address_without_a_scheme_gets_https():
    assert ic.normalizeServerUrl("lab.example.org:8080") == "https://lab.example.org:8080/api/v1"
    assert not ic.isPlainHttp("lab.example.org")
    assert not ic.isPlainHttp("")  # the default, janus over https
    assert not ic.isPlainHttp("https://janus.bradensbay.com")


@pytest.mark.parametrize("url", [
    "ftp://janus.bradensbay.com", "file:///etc/passwd", "ws://10.0.0.5", "http://",
    "https://"])
def test_other_schemes_and_hostless_addresses_are_refused(url):
    with pytest.raises(InferenceError) as info:
        ic.normalizeServerUrl(url)
    assert info.value.code == ic.INSECURE_URL
    assert not ic.isPlainHttp(url)
    with pytest.raises(InferenceError):
        InferenceClient(url)


def test_a_redirect_is_refused_and_not_followed():
    """A 3xx is never followed, so Girder-Token never goes to another host."""
    import requests

    sent = []

    class Response:
        status_code = 302
        headers = {"Location": "https://elsewhere.example/steal"}

        def close(self):
            pass

    class Session(requests.Session):
        def request(self, method, url, **kwargs):
            sent.append((url, kwargs))
            return Response()

    client = InferenceClient("https://janus.example.com", session=Session())
    client.token = "secret-token"
    with pytest.raises(InferenceError) as info:
        client.models()
    assert info.value.code == ic.REDIRECTED and info.value.status == 302
    assert len(sent) == 1
    url, kwargs = sent[0]
    assert url.startswith("https://janus.example.com/") and kwargs["allow_redirects"] is False
