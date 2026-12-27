"""modelrelease.tag (#447): the GitHub release assets of a registered model, the refusals, the dry
run, and the *Model release* workflow's shape. No network: janus is a local HTTP server.
"""

import argparse
import copy
import http.server
import json
import re
import subprocess
import tempfile
import threading
from pathlib import Path

import pytest
import yaml

from modelrelease import spec, tag

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/model-release.yml"
SHA = "ab" * 32


def _base_manifest():
    """A valid model.json built through spec itself, from janus0.toml, licensed, at 0.1.0."""
    with tempfile.TemporaryDirectory() as d:
        toml = Path(d) / "janus0.toml"
        text = (ROOT / "models/janus0.toml").read_text(encoding="utf-8")
        text = re.sub(r'(?m)^license = ".*"$', 'license = "CC-BY-NC-4.0"', text)
        # Pinned, so these tests don't follow the real TOML's version (0.1.1 since #486).
        text = re.sub(r'(?m)^version = ".*"$', 'version = "0.1.0"', text)
        # And as 0.1.0 shipped: no network_trainer, module 0.1.0 (0.1.2 adds both, #498).
        text = re.sub(r'(?m)^network_trainer = ".*"\n', "", text)
        text = re.sub(r'(?m)^min_module_version = ".*"$', 'min_module_version = "0.1.0"', text)
        toml.write_text(text, encoding="utf-8")
        conf = spec.load_toml(toml)
    m = dict(conf["model"])
    m["folds"] = [0, 1]
    conf["model"] = m
    files = {p: "%064x" % i for i, p in enumerate(spec.expected_files(m))}
    return spec.manifest_from_toml(conf, files, "2026-12-20T10:00:00Z")


BASE = _base_manifest()


def manifest(**over):
    return dict(copy.deepcopy(BASE), **over)


def record(status="current", **over):
    """What janus's GET inference/models lists: the manifest's keys plus its own (#445)."""
    r = manifest(**over)
    r.update(status=status, size_bytes=123456789, sha256=SHA, file_id="65f0c0ffee",
             registered_at="2026-12-24T09:00:00Z", notes="registered by the lead")
    return r


# ---- the assets ----

def test_release_assets_round_trip(tmp_path):
    model_json, sha_file = tag.release_assets(record(), tmp_path / "out")
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == [
        "janus0-0.1.0.zip.sha256", "model.json"]
    text = model_json.read_text()
    man = json.loads(text)
    assert man == BASE
    assert list(man) == [k for k in spec.MANIFEST_KEYS if k not in spec.OPTIONAL_KEYS]
    assert text == spec.dumps_manifest(BASE)
    for k in ("status", "size_bytes", "sha256", "file_id", "registered_at", "notes"):
        assert k not in man
    assert man["released_at"] == "2026-12-20T10:00:00Z"  # the manifest's own
    assert sha_file.read_text() == SHA + "  janus0-0.1.0.zip\n"
    # No weights: only the two small text files.
    assert all(p.stat().st_size < 10000 for p in (tmp_path / "out").iterdir())


def test_release_assets_refuse_a_bad_record(tmp_path):
    with pytest.raises(spec.SpecError, match="unknown key"):
        tag.release_assets(dict(record(), weights_url="x"), tmp_path)
    with pytest.raises(spec.SpecError, match="released_at"):
        tag.release_assets(dict(record(), released_at="yesterday"), tmp_path)
    with pytest.raises(spec.SpecError, match="license"):
        tag.release_assets(record(license=""), tmp_path)
    with pytest.raises(tag.TagError, match="sha256"):
        tag.release_assets(dict(record(), sha256="nothex"), tmp_path)
    assert not (tmp_path / "model.json").exists()


def test_find_registered():
    recs = [record(), record(version="0.2.0", status="deprecated"), {"junk": 1}]
    assert tag.find_registered(recs, "janus0", "0.1.0")["version"] == "0.1.0"
    with pytest.raises(tag.TagError, match="not registered.*0.1.0, 0.2.0"):
        tag.find_registered(recs, "janus0", "0.3.0")
    with pytest.raises(tag.TagError, match="not registered"):
        tag.find_registered(recs, "other", "0.1.0")
    with pytest.raises(tag.TagError, match="deprecated.*--allow-deprecated"):
        tag.find_registered(recs, "janus0", "0.2.0")
    assert tag.find_registered(recs, "janus0", "0.2.0", allow_deprecated=True)
    with pytest.raises(tag.TagError, match="status 'pending'"):
        tag.find_registered([record(status="pending")], "janus0", "0.1.0", allow_deprecated=True)


def test_notes_have_the_facts_and_no_dashes():
    r = record(description="Four territories \u2014 LM, LAD \u2013 LCx, RCA.")
    notes = tag.release_notes(r)
    assert "\u2014" not in notes and "\u2013" not in notes
    for want in ("# Janus 0", "0.1.0", "1 LM, 2 LAD, 3 LCx, 4 RCA", "argmax", "8 GB",
                 "CC-BY-NC-4.0", SHA, "123,456,789 bytes", "janus0-0.1.0.zip",
                 "weights are on janus, never on GitHub"):
        assert want in notes, want
    assert "\u2014" not in tag.release_notes(record())


# ---- janus ----

class _Janus(http.server.BaseHTTPRequestHandler):
    seen = []
    forbid = None

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        self.seen.append(("POST", self.path, body))
        if self.path == "/api/v1/api_key/token" and body == "key=SECRETKEY":
            self._send(200, {"authToken": {"token": "TOK"}})
        else:
            self._send(401, {"message": "bad key"})

    def do_GET(self):
        self.seen.append(("GET", self.path, self.headers.get("Girder-Token")))
        if self.forbid:
            self._send(403, {"message": self.forbid, "type": "access"})
        elif self.headers.get("Girder-Token") == "TOK":
            self._send(200, [record()])
        else:
            self._send(403, {"message": "no"})


@pytest.fixture
def janus():
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Janus)
    _Janus.seen = []
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield "http://127.0.0.1:{}/api/v1".format(srv.server_address[1])
    srv.shutdown()


def test_fetch_records_key_in_body_token_in_header(janus):
    recs = tag.fetch_records(janus + "/", "SECRETKEY")
    assert recs == [record()]
    assert _Janus.seen == [("POST", "/api/v1/api_key/token", "key=SECRETKEY"),
                           ("GET", "/api/v1/inference/models", "TOK")]


def test_fetch_records_non_member(janus):
    _Janus.forbid = "not_an_inference_user"
    try:
        with pytest.raises(tag.TagError, match="HTTP 403: not_an_inference_user"):
            tag.fetch_records(janus, "SECRETKEY")
    finally:
        _Janus.forbid = None


def test_fetch_records_bad_key_never_printed(janus):
    with pytest.raises(tag.TagError) as e:
        tag.fetch_records(janus, "WRONGKEY")
    assert "HTTP 401" in str(e.value) and "inference-users" in str(e.value)
    assert "WRONGKEY" not in str(e.value)


# ---- the command ----

def parse(*argv):
    p = argparse.ArgumentParser(prog="model-release")
    tag.add_parser(p.add_subparsers(dest="cmd", required=True))
    return p.parse_args(list(argv))


@pytest.fixture
def repo(tmp_path, monkeypatch):
    d = tmp_path / "repo"
    d.mkdir()
    for c in (["init", "-q"], ["config", "user.email", "t@example.invalid"],
              ["config", "user.name", "t"], ["commit", "-q", "--allow-empty", "-m", "x"]):
        subprocess.run(["git", *c], cwd=d, check=True)
    monkeypatch.chdir(d)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv(tag.KEY_ENV, raising=False)
    recs = tmp_path / "records.json"
    recs.write_text(json.dumps([record()]))
    return {"dir": d, "records": recs, "out": tmp_path / "assets"}


def tags(d):
    return subprocess.run(["git", "tag", "-l"], cwd=d, capture_output=True, text=True).stdout


def test_dry_run_prints_commands_and_tags_nothing(repo, capsys):
    args = parse("tag", "janus0", "0.1.0", "--records-json", str(repo["records"]),
                 "--out", str(repo["out"]))
    assert args.func is tag.run_cli
    assert args.func(args) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out
    assert "git tag -a model-janus0-v0.1.0" in out
    assert "git push origin refs/tags/model-janus0-v0.1.0" in out
    assert "gh release create model-janus0-v0.1.0" in out and "--notes-file" in out
    assert "weights are on janus" in out
    assert tags(repo["dir"]) == ""
    assert sorted(p.name for p in repo["out"].iterdir()) == [
        "janus0-0.1.0.zip.sha256", "model.json", "release-notes.md"]


def test_existing_tag_is_refused(repo, capsys):
    subprocess.run(["git", "tag", "model-janus0-v0.1.0"], cwd=repo["dir"], check=True)
    args = parse("tag", "janus0", "0.1.0", "--records-json", str(repo["records"]))
    assert tag.run_cli(args) == 1
    assert "already exists" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [("Janus0", "0.1.0"), ("janus0", "1.0"), ("janus0", "v0.1.0")])
def test_bad_name_or_version_refused(repo, capsys, argv):
    assert tag.run_cli(parse("tag", *argv, "--records-json", str(repo["records"]))) == 1
    assert "not a" in capsys.readouterr().err


def test_no_key_is_refused(repo, capsys):
    assert tag.run_cli(parse("tag", "janus0", "0.1.0")) == 1
    assert tag.KEY_ENV in capsys.readouterr().err


def test_execute_refused_outside_the_workflow(repo, capsys, monkeypatch):
    args = parse("tag", "janus0", "0.1.0", "--records-json", str(repo["records"]), "--execute")
    assert tag.run_cli(args) == 2
    assert "GITHUB_ACTIONS" in capsys.readouterr().err
    monkeypatch.setenv("GITHUB_ACTIONS", "1")
    assert tag.run_cli(args) == 2
    assert tags(repo["dir"]) == ""


def test_execute_never_reads_a_records_file(repo, capsys, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    args = parse("tag", "janus0", "0.1.0", "--records-json", str(repo["records"]), "--execute")
    assert tag.run_cli(args) == 1
    assert "never --records-json" in capsys.readouterr().err
    assert tags(repo["dir"]) == ""


# ---- the workflow ----

def test_workflow_shape():
    wf = yaml.safe_load(WORKFLOW.read_text())
    on = wf.get("on", wf.get(True))  # PyYAML reads the bare key `on` as True
    assert set(on) == {"workflow_dispatch"}
    assert set(on["workflow_dispatch"]["inputs"]) == {"name", "version"}
    assert wf["permissions"] == {"contents": "write"}
    steps = wf["jobs"]["release"]["steps"]
    runs = [s for s in steps if "run" in s]
    for s in runs:
        assert "${{ inputs." not in s["run"], s.get("name")
        assert "${{ secrets." not in s["run"], s.get("name")
    names = [s.get("name") or s.get("uses") for s in steps]
    assert names.index("Check the inputs") < names.index("actions/checkout@v4")
    last = steps[-1]
    assert 'python -m modelrelease.cli tag "$NAME" "$VERSION" --execute' in last["run"]
    assert last["env"]["MODEL_RELEASE_GIRDER_KEY"] == "${{ secrets.INFERENCE_CHECK_API_KEY }}"
    assert last["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert "refs/heads/main" in last["if"] and "refs/heads/dev" in last["if"]
    assert "refs/heads/main" in steps[0]["if"] and "exit 1" in steps[0]["run"]


def _check_inputs(name, version):
    step = next(s for s in yaml.safe_load(WORKFLOW.read_text())["jobs"]["release"]["steps"]
                if s.get("name") == "Check the inputs")
    return subprocess.run(["bash", "-e", "-c", step["run"]], capture_output=True, text=True,
                          env={"NAME": name, "VERSION": version, "PATH": "/usr/bin:/bin"})


@pytest.mark.parametrize("name,version,ok", [
    ("janus0", "0.1.0", True), ("janus0", "1.2.3-rc.1", True), ("a_b-c", "10.0.0", True),
    ("Janus0", "0.1.0", False), ("janus0", "0.1", False), ("janus0", "01.0.0", False),
    ("janus0;id", "0.1.0", False), ("janus0", "0.1.0+build", False), ("", "0.1.0", False),
    ("janus0", '0.1.0"; touch pwned; "', False),
])
def test_workflow_input_check(name, version, ok):
    r = _check_inputs(name, version)
    assert (r.returncode == 0) == ok, r.stdout + r.stderr


def test_no_dashes_in_the_new_files():
    for p in (ROOT / "src/modelrelease/tag.py", WORKFLOW, Path(__file__)):
        text = p.read_text(encoding="utf-8")
        assert "\u2014" not in text and "\u2013" not in text, p


def test_fetch_records_refuses_plain_http():
    with pytest.raises(tag.TagError, match="not https"):
        tag.fetch_records("http://janus.example.invalid/api/v1", "SECRETKEY")


class _Redirecting(_Janus):
    def do_GET(self):
        self.seen.append(("GET", self.path, self.headers.get("Girder-Token")))
        if self.path == "/api/v1/inference/models":
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self._send(200, [record()])


def test_fetch_records_follows_no_redirect():
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Redirecting)
    _Janus.seen = []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pytest.raises(tag.TagError, match="HTTP 302"):
            tag.fetch_records(f"http://127.0.0.1:{srv.server_address[1]}/api/v1", "SECRETKEY")
    finally:
        srv.shutdown()
    # The token never went to the redirect's target.
    assert [s[1] for s in _Janus.seen] == ["/api/v1/api_key/token", "/api/v1/inference/models"]
