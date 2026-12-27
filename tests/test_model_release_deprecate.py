"""``model-release deprecate`` (#495) against a fake janus on 127.0.0.1 (no network)."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from modelrelease import cli, deprecate, upload

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/model-release/model-release"
KEY = "Sekr1tAdminKey-deprecate-41c9"
TOKEN = "tok-" + "7" * 20
NAME = "janus0"  # models/janus0.toml is in this checkout


def _rec(version, status="current", name=NAME):
    return {"name": name, "version": version, "status": status, "sha256": "a" * 64,
            "file_id": "f" + version, "notes": ""}


class FakeJanus:
    def __init__(self, records):
        self.records = records
        self.admin = True
        self.requests = []  # (method, path, query, body)
        self.put_answer = None  # (status, body) to force for PUT
        self.ignore_put = False  # answer 200 but change nothing
        self.on_put = None  # called before a forced PUT answer


def _handler(fake):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, status, body):
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _route(self, method):
            u = urlsplit(self.path)
            route = u.path[len("/api/v1/"):]
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n).decode() if n else ""
            fake.requests.append((method, u.path, u.query, body))
            if route == "api_key/token" and method == "POST":
                form = {k: v[0] for k, v in parse_qs(body).items()}
                if form.get("key") != KEY or u.query:
                    return self._send(401, {"message": "Invalid API key."})
                return self._send(200, {"authToken": {"token": TOKEN}})
            if self.headers.get("Girder-Token") != TOKEN:
                return self._send(401, {"message": "No token."})
            if route == "user/me" and method == "GET":
                return self._send(200, {"_id": "u1", "login": "admin", "admin": fake.admin})
            if route == "inference/models" and method == "GET":
                return self._send(200, fake.records)
            parts = route.split("/")
            if method == "PUT" and parts[:2] == ["inference", "models"] and len(parts) == 4:
                if fake.put_answer:
                    if fake.on_put:
                        fake.on_put()
                    return self._send(*fake.put_answer)
                rec = next((r for r in fake.records
                            if (r["name"], r["version"]) == tuple(parts[2:])), None)
                if rec is None:
                    return self._send(404, {"message": "No such release.",
                                            "extra": {"code": "no_such_model"}})
                if json.loads(body) != {"status": "deprecated"}:
                    return self._send(400, {"message": "bad"})
                if not fake.ignore_put:
                    rec["status"] = "deprecated"
                return self._send(200, rec)
            return self._send(404, {"message": "No matching route."})

        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

        def do_PUT(self):
            self._route("PUT")

    return H


@pytest.fixture
def janus():
    fake = FakeJanus([_rec("0.1.0"), _rec("0.1.1"), _rec("0.2.0", name="janus1l")])
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _handler(fake))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    fake.url = "http://127.0.0.1:{}/api/v1".format(srv.server_address[1])
    yield fake
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def key_file(tmp_path):
    p = tmp_path / "janus-admin.key"
    p.write_text(KEY + "\n")
    p.chmod(0o600)
    return p


def _cli(janus, key_file, capsys, *argv):
    code = cli.main(["deprecate", *argv, "--api-url", janus.url,
                     "--api-key-file", str(key_file)])
    out, err = capsys.readouterr()
    assert KEY not in out and KEY not in err
    return code, out, err


def _puts(janus):
    return [r for r in janus.requests if r[0] == "PUT"]


def test_deprecates_an_old_version_and_prints_before_and_after(janus, key_file, capsys):
    code, out, err = _cli(janus, key_file, capsys, NAME, "0.1.0")
    assert code == 0, err
    assert "janus0 0.1.0: status before: current" in out
    assert "janus0 0.1.0: status after:  deprecated" in out
    assert json.loads(out[out.index("{"):])["status"] == "deprecated"
    (put,) = _puts(janus)
    assert put[1] == "/api/v1/inference/models/janus0/0.1.0"
    assert json.loads(put[3]) == {"status": "deprecated"}
    assert janus.records[0]["status"] == "deprecated" and janus.records[1]["status"] == "current"
    # The key went in a POST body only, never a URL.
    assert all(KEY not in r[1] + r[2] for r in janus.requests)


def test_already_deprecated_exits_0_and_changes_nothing(janus, key_file, capsys):
    janus.records[0]["status"] = "deprecated"
    code, out, err = _cli(janus, key_file, capsys, NAME, "0.1.0")
    assert code == 0 and "already deprecated" in err and "(unchanged)" in out
    assert not _puts(janus)


def test_refuses_a_version_not_registered(janus, key_file, capsys):
    code, _, err = _cli(janus, key_file, capsys, NAME, "0.0.9")
    assert code == 2 and "janus0 0.0.9 is not registered" in err
    assert "registered: 0.1.0, 0.1.1" in err
    assert not _puts(janus)


def test_refuses_the_newest_version_still_shown(janus, key_file, capsys):
    code, _, err = _cli(janus, key_file, capsys, NAME, "0.1.1")
    assert code == 2 and "newest version of janus0 that is not deprecated" in err
    assert not _puts(janus)


def test_refuses_the_only_version_left_shown(janus, key_file, capsys):
    janus.records[1]["status"] = "deprecated"  # 0.1.1 hidden, 0.1.0 the last one shown
    code, _, err = _cli(janus, key_file, capsys, NAME, "0.1.0")
    assert code == 2 and "newest version" in err
    assert not _puts(janus)


def test_newest_is_by_semver_not_by_text(janus, key_file, capsys):
    janus.records[:] = [_rec("0.10.0"), _rec("0.9.0"), _rec("0.10.0-rc.1")]
    assert _cli(janus, key_file, capsys, NAME, "0.10.0")[0] == 2
    assert _cli(janus, key_file, capsys, NAME, "0.10.0-rc.1")[0] == 0
    assert _cli(janus, key_file, capsys, NAME, "0.9.0")[0] == 0


@pytest.mark.parametrize("name,version,why", [
    ("nosuchmodel", "0.1.0", "not a model of this checkout"),
    ("Janus0", "0.1.0", "not a model name"),
    ("janus0", "0.1", "not a semver version"),
    ("janus0", "0.1.0;id", "not a semver version"),
])
def test_refuses_a_name_or_version_this_checkout_does_not_know(janus, key_file, capsys,
                                                              name, version, why):
    code, _, err = _cli(janus, key_file, capsys, name, version)
    assert code == 2 and why in err
    assert not janus.requests  # refused before any request


def test_refuses_a_toml_that_names_another_model(tmp_path):
    (tmp_path / "models").mkdir()
    toml = (ROOT / "models/janus0.toml").read_text().replace('name = "janus0"', 'name = "other"')
    (tmp_path / "models/janus0.toml").write_text(toml)
    with pytest.raises(upload.UploadError) as e:
        deprecate.check_name("janus0", "0.1.0", repo=tmp_path)
    assert e.value.exit_code == 2 and "not a model of this checkout" in str(e.value)


def test_refuses_plain_http_to_a_remote_host(key_file, capsys):
    code = cli.main(["deprecate", NAME, "0.1.0", "--api-url", "http://janus.example/api/v1",
                     "--api-key-file", str(key_file)])
    _, err = capsys.readouterr()
    assert code == 2 and "not https" in err


def test_refuses_a_key_that_is_not_an_admins(janus, key_file, capsys):
    janus.admin = False
    code, _, err = _cli(janus, key_file, capsys, NAME, "0.1.0")
    assert code == 1 and "not_an_inference_admin" in err
    assert not _puts(janus)


def test_a_server_refusal_is_reported_with_its_code(janus, key_file, capsys):
    janus.put_answer = (403, {"message": "Admins only.",
                              "extra": {"code": "not_an_inference_admin"}})
    code, _, err = _cli(janus, key_file, capsys, NAME, "0.1.0")
    assert code == 1 and "HTTP 403" in err and "not_an_inference_admin" in err


def test_deprecated_meanwhile_reads_back_and_succeeds(janus, key_file, capsys):
    """Someone else deprecated it between the read and the PUT: janus answers 409
    release_immutable, and the read-back confirms it is deprecated."""
    janus.put_answer = (409, {"message": "A deprecated release stays deprecated.",
                              "extra": {"code": "release_immutable"}})
    janus.on_put = lambda: janus.records[0].update(status="deprecated")
    code, out, err = _cli(janus, key_file, capsys, NAME, "0.1.0")
    assert code == 0, err
    assert "status after:  deprecated" in out


def test_a_read_back_that_is_not_deprecated_fails(janus, key_file, capsys):
    janus.ignore_put = True
    code, out, err = _cli(janus, key_file, capsys, NAME, "0.1.0")
    assert code == 1 and "as 'current' after the change" in err


def test_the_tool_never_puts_the_key_in_argv_or_output(janus, key_file):
    """The checkout's own wrapper, as trillium-run runs it: the key only in the file."""
    argv = [sys.executable, str(TOOL), "deprecate", NAME, "0.1.0", "--api-url", janus.url,
            "--api-key-file", str(key_file)]
    assert not any(KEY in a for a in argv)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(key_file.parent)}
    r = subprocess.run(argv, capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    assert "status after:  deprecated" in r.stdout
    assert KEY not in r.stdout and KEY not in r.stderr
    assert all(KEY not in m[1] + m[2] for m in janus.requests)


def test_a_wrong_key_is_refused_without_echoing_it(janus, tmp_path, capsys):
    bad = tmp_path / "bad.key"
    bad.write_text("WrongKey-zzzz\n")
    code = cli.main(["deprecate", NAME, "0.1.0", "--api-url", janus.url,
                     "--api-key-file", str(bad)])
    _, err = capsys.readouterr()
    assert code == 1 and "WrongKey-zzzz" not in err and "API key was refused" in err
