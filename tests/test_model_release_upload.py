"""``model-release upload`` against a fake Girder 5 on 127.0.0.1 (no network)."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import pickle
import socket
import threading
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from modelrelease import spec, upload

KEY = "Sekr1tAdminKey-7f3a9c0d2e"
TOKEN = "tok-" + "9" * 20
NAME, VERSION = "testmodel", "1.0.0"
BUNDLE = spec.bundle_name(NAME, VERSION)


# ------------------------------------------------------------------ the bundle


def _manifest(files):
    return {
        "name": NAME, "version": VERSION, "title": "Test model", "description": "For tests.",
        "released_at": "2026-12-01T00:00:00Z", "framework": spec.FRAMEWORK,
        "nnunet_version": "2.5.1", "dataset": "Dataset001_Test", "trainer": "nnUNetTrainer",
        "plans": "nnUNetPlans", "configuration": "3d_fullres", "folds": [0],
        "checkpoint": spec.CHECKPOINT, "labels": {"1": "aorta"}, "colors": {"1": [1, 0, 0]},
        "inputs": {"modality": "CT", "spacing_note": "any"}, "decode": "argmax",
        "min_module_version": "0.1.0", "min_vram_gb": 4, "license": "CC-BY-4.0",
        "model_card": spec.MODEL_CARD_NAME, "files": files,
    }


def write_sha256(zpath):
    digest = spec.sha256_file(zpath)
    zpath.with_name(zpath.name + ".sha256").write_text(
        "{}  {}\n".format(digest, zpath.name), encoding="utf-8")
    return digest


def fake_checkpoint(nbytes):
    """A torch-format checkpoint: a zip with a global-free ``archive/data.pkl`` and random tensor
    bytes, so a shared pickle scan passes it. Same ``nbytes``, same size."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("archive/data.pkl", pickle.dumps({"epoch": 1}, protocol=2))
        zf.writestr("archive/data/0", os.urandom(nbytes))
    return buf.getvalue()


def make_bundle(dirpath, checkpoint_bytes=600 * 1024, extra=None):
    """A small valid bundle (random checkpoint, stored uncompressed) and its .sha256."""
    contents = {}
    for p in spec.expected_files(_manifest({})):
        if p.endswith(spec.CHECKPOINT):
            contents[p] = fake_checkpoint(checkpoint_bytes)
        elif p.endswith("/dataset.json"):
            contents[p] = json.dumps({"labels": {"background": 0, "aorta": 1}}).encode()
        else:
            contents[p] = ("content of " + p).encode()
    man = spec.validate_manifest(
        _manifest({p: hashlib.sha256(d).hexdigest() for p, d in sorted(contents.items())}))
    zpath = dirpath / BUNDLE
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr(spec.MANIFEST_NAME, spec.dumps_manifest(man))
        for p, d in sorted(contents.items()):
            zf.writestr(p, d)
        for p, d in (extra or {}).items():
            zf.writestr(p, d)
    write_sha256(zpath)
    return zpath


# ------------------------------------------------------------------ fake Girder 5


class FakeGirder:
    def __init__(self):
        self.lock = threading.Lock()
        self.user_id = self.new_id()
        self.folders = {}   # id -> (parentType, parentId, name)
        self.private_id = self.new_id()
        self.folders[self.private_id] = ("user", self.user_id, "Private")
        self.folders[self.new_id()] = ("user", self.user_id, "Public")
        self.items = {}     # id -> {"name", "folderId"}
        self.files = {}     # id -> {"itemId", "name", "size", "data"}
        self.uploads = {}   # id -> {"folderId", "name", "size", "buf"}
        self.registry = {}  # (name, version) -> record
        self.requests = []  # (method, route, query)
        self.chunk_sizes = []  # sizes of chunks stored
        self.saw_413 = 0
        self.chunk_min = 0
        self.max_body = None
        #: Chunk requests to answer before every later one is stored and its connection dropped.
        self.drop_after = None
        self.chunk_requests = 0
        self.register_status = None  # (status, body) to force
        self.conflict_has_existing = True  # whether a 409 carries ``existing``
        #: Leave the registry out of the next this-many ``GET inference/models`` (a release
        #: registered between upload's check and its register, so the 409 path is reached).
        self.hide_from_list = 0
        #: ``admin`` in ``GET user/me``; None leaves the field out.
        self.me_admin = None
        #: Where register moves an item (Models/<name>/<version>/ on the real server).
        self.models_folder = self.new_id()
        #: Whether janus has ``GET inference/files/<id>/sha256`` (girder_inference 0.2.0, #482).
        self.hash_route = True
        #: Close the connection mid-body on the next error answer (#482's IncompleteRead).
        self.truncate_error_body = False

    @staticmethod
    def new_id():
        return uuid.uuid4().hex[:24]

    def put_item(self, folder_id, name, data):
        item_id, file_id = self.new_id(), self.new_id()
        self.items[item_id] = {"_id": item_id, "name": name, "folderId": folder_id,
                               "uploadedTo": folder_id}
        self.files[file_id] = {"_id": file_id, "itemId": item_id, "name": name,
                               "size": len(data), "data": bytes(data)}
        return file_id

    def file_doc(self, file_id):
        f = self.files[file_id]
        return {"_id": f["_id"], "_modelType": "file", "itemId": f["itemId"],
                "name": f["name"], "size": f["size"]}

    def record(self, man, file_id, sha):
        return {"name": man["name"], "version": man["version"], "file_id": file_id,
                "sha256": sha, "size": self.files[file_id]["size"],
                "released_at": man["released_at"], "registered_at": "2026-12-25T00:00:00Z",
                "notes": ""}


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

        def _err(self, status, message, **extra):
            body = {"message": message, "type": "rest"}
            body.update(extra)
            if fake.truncate_error_body:
                fake.truncate_error_body = False
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw) + 100))
                self.end_headers()
                self.wfile.write(raw[:5])
                self.wfile.flush()
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_RDWR)
                return None
            self._send(status, body)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if n else b""

        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

        def do_DELETE(self):
            self._route("DELETE")

        def _route(self, method):
            u = urlsplit(self.path)
            assert u.path.startswith("/api/v1/")
            route = u.path[len("/api/v1/"):]
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            body = self._body() if method == "POST" else b""
            with fake.lock:
                fake.requests.append((method, route, q))
                if route == "api_key/token" and method == "POST":
                    form = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                    if "key" in q or form.get("key") != KEY:  # body only, never the URL
                        return self._err(401, "Invalid API key.")
                    return self._send(200, {"authToken": {"token": TOKEN}})
                if self.headers.get("Girder-Token") != TOKEN:
                    return self._err(401, "You must be logged in.")
                return self._authed(method, route, q, body)

        def _authed(self, method, route, q, body):
            if route == "user/me":
                me = {"_id": fake.user_id, "login": "admin"}
                if fake.me_admin is not None:
                    me["admin"] = fake.me_admin
                return self._send(200, me)
            if route == "folder" and method == "GET":
                want = (q["parentType"], q["parentId"], q.get("name"))
                return self._send(200, [{"_id": fid, "name": v[2]}
                                        for fid, v in fake.folders.items()
                                        if v[:2] == want[:2] and want[2] in (None, v[2])])
            if route == "item" and method == "GET":
                return self._send(200, [i for i in fake.items.values()
                                        if i["folderId"] == q["folderId"]])
            if route.startswith("item/") and route.endswith("/files"):
                item_id = route.split("/")[1]
                return self._send(200, [fake.file_doc(f) for f, v in fake.files.items()
                                        if v["itemId"] == item_id])
            if route == "file" and method == "POST":
                assert q["mimeType"] == "application/zip"
                uid = fake.new_id()
                fake.uploads[uid] = {"folderId": q["parentId"], "name": q["name"],
                                     "size": int(q["size"]), "buf": bytearray()}
                return self._send(200, {"_id": uid, "_modelType": "upload", "received": 0})
            if route == "file/offset":
                up = fake.uploads.get(q["uploadId"])
                if up is None:
                    return self._err(400, "No such upload")
                return self._send(200, {"offset": len(up["buf"])})
            if route == "file/chunk" and method == "POST":
                return self._chunk(q, body)
            if route == "inference/models" and method == "GET":
                if fake.hide_from_list:
                    fake.hide_from_list -= 1
                    return self._send(200, [])
                return self._send(200, list(fake.registry.values()))
            if route == "inference/models" and method == "POST":
                return self._register(json.loads(body.decode()))
            parts = route.split("/")
            if (fake.hash_route and method == "GET" and len(parts) == 4
                    and parts[:2] == ["inference", "files"] and parts[3] == "sha256"):
                f = fake.files.get(parts[2])
                if f is None:
                    return self._err(404, "No file", code="no_such_file")
                return self._send(200, {"file_id": parts[2], "size": f["size"],
                                        "sha256": hashlib.sha256(f["data"]).hexdigest()})
            if method == "GET" and len(parts) == 3 and parts[0] == "file" \
                    and parts[2] == "download":
                f = fake.files[parts[1]]
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(f["size"]))
                self.end_headers()
                self.wfile.write(f["data"])
                return None
            if method == "DELETE" and len(parts) == 2 and parts[0] == "item":
                fake.items.pop(parts[1])
                for fid in [k for k, v in fake.files.items() if v["itemId"] == parts[1]]:
                    del fake.files[fid]
                return self._send(200, {"message": "Deleted item"})
            # Girder's own answer for an unknown route: 400, no code.
            return self._err(400, 'No matching route for "{} {}"'.format(method, route))

        def _chunk(self, q, data):
            assert self.headers.get("Content-Type") == "application/octet-stream"
            fake.chunk_requests += 1
            if fake.max_body is not None and len(data) > fake.max_body:
                fake.saw_413 += 1
                raw = b"<html><body>413 Request Entity Too Large</body></html>"
                self.send_response(413)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return None
            up = fake.uploads.get(q["uploadId"])
            if up is None:
                return self._err(400, "No such upload")
            offset = int(q["offset"])
            if offset != len(up["buf"]):
                return self._err(400, "Server has received {} bytes, but client sent offset "
                                      "{}.".format(len(up["buf"]), offset))
            if len(data) < fake.chunk_min and offset + len(data) < up["size"]:
                return self._err(400, "Chunk is smaller than the minimum size.")
            up["buf"] += data
            fake.chunk_sizes.append(len(data))
            if fake.drop_after is not None and fake.chunk_requests > fake.drop_after:
                # Stored, but the client never hears back.
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_RDWR)
                return None
            if len(up["buf"]) >= up["size"]:
                del fake.uploads[q["uploadId"]]
                fid = fake.put_item(up["folderId"], up["name"], up["buf"])
                return self._send(200, fake.file_doc(fid))
            return self._send(200, {"_id": q["uploadId"], "_modelType": "upload",
                                    "received": len(up["buf"])})

        def _register(self, body):
            if fake.register_status:
                return self._send(*fake.register_status)
            f = fake.files.get(body.get("file_id"))
            if f is None:
                return self._send(400, {"code": "bad_file", "message": "no such file"})
            sha = hashlib.sha256(f["data"]).hexdigest()
            with zipfile.ZipFile(io.BytesIO(f["data"])) as zf:
                man = json.loads(zf.read("model.json"))
                spec.validate_manifest(man)
                for p, h in man["files"].items():
                    assert hashlib.sha256(zf.read(p)).hexdigest() == h
            if (man["name"], man["version"]) != (body["name"], body["version"]):
                return self._send(400, {"code": "invalid_bundle", "message": "bad bundle",
                                        "errors": ["name/version do not match model.json"]})
            key = (body["name"], body["version"])
            if key in fake.registry:
                conflict = {"code": "duplicate_release", "message": "already registered"}
                if fake.conflict_has_existing:
                    conflict["existing"] = fake.registry[key]
                return self._send(409, conflict)
            rec = fake.record(man, body["file_id"], sha)
            fake.registry[key] = rec
            # #445: the plugin moves the registered item into Models/<name>/<version>/.
            fake.items[f["itemId"]]["folderId"] = fake.models_folder
            return self._send(200, rec)

    return H


@pytest.fixture
def fake():
    state = FakeGirder()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(state))
    server.daemon_threads = True
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    state.url = "http://127.0.0.1:{}/api/v1".format(server.server_address[1])
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv(upload.ENV_KEY, KEY)
    monkeypatch.setattr(upload, "RETRY_DELAYS", (0, 0, 0))


@pytest.fixture
def bundle(tmp_path):
    return make_bundle(tmp_path)


def cli(*argv):
    parser = argparse.ArgumentParser(prog="model-release")
    upload.add_parser(parser.add_subparsers(dest="cmd", required=True))
    args = parser.parse_args(["upload", *argv])
    return args.func(args)


def run_upload(fake, bundle, capsys, *extra):
    code = cli(str(bundle), "--api-url", fake.url, *extra)
    out, err = capsys.readouterr()
    assert KEY not in out and KEY not in err
    assert TOKEN not in out and TOKEN not in err
    return code, out, err


def uploaded_file(fake):
    assert len(fake.files) == 1
    f = next(iter(fake.files.values()))
    return fake.items[f["itemId"]]["uploadedTo"], f


# ------------------------------------------------------------------ tests


def test_happy_path_uploads_and_registers(fake, bundle, capsys):
    code, out, err = run_upload(fake, bundle, capsys, "--chunk-size", str(128 * 1024))
    assert code == 0, err
    folder, f = uploaded_file(fake)
    assert folder == fake.private_id
    assert f["name"] == BUNDLE and f["data"] == bundle.read_bytes()
    assert len(fake.chunk_sizes) > 1 and max(fake.chunk_sizes) == 128 * 1024
    rec = json.loads(out)
    assert rec["sha256"] == spec.sha256_file(bundle) and rec["file_id"] == f["_id"]
    assert rec["released_at"] == "2026-12-01T00:00:00Z" and "registered_at" in rec
    assert not bundle.with_name(BUNDLE + upload.STATE_SUFFIX).exists()
    assert "100%" in err


def test_default_chunk_is_768_kib(fake, tmp_path, capsys):
    b = make_bundle(tmp_path, checkpoint_bytes=2 * 1024 * 1024)
    code, _, err = run_upload(fake, b, capsys)
    assert code == 0, err
    assert fake.chunk_sizes[0] == 768 * 1024


def test_resume_after_dropped_connection(fake, bundle, capsys):
    state_path = bundle.with_name(BUNDLE + upload.STATE_SUFFIX)
    fake.drop_after = 2
    code, out, err = run_upload(fake, bundle, capsys, "--chunk-size", str(64 * 1024),
                                "--no-register")
    assert code == 1
    assert "resume" in err
    raw = state_path.read_text()
    assert KEY not in raw and TOKEN not in raw
    state = json.loads(raw)
    assert set(state) == {"api_url", "folder_id", "upload_id", "size", "sha256"}
    assert state["upload_id"] in fake.uploads
    stored_before = len(fake.uploads[state["upload_id"]]["buf"])
    assert stored_before > 2 * 64 * 1024  # the dropped chunks were stored server-side

    fake.drop_after = None
    code, out, err = run_upload(fake, bundle, capsys, "--chunk-size", str(64 * 1024))
    assert code == 0, err
    assert "resuming" in err
    assert sum(1 for m, r, _ in fake.requests if (m, r) == ("POST", "file")) == 1
    _, f = uploaded_file(fake)
    assert f["data"] == bundle.read_bytes()
    assert not state_path.exists()
    assert json.loads(out)["sha256"] == spec.sha256_file(bundle)


def test_stale_upload_id_starts_a_new_upload(fake, bundle, capsys):
    fake.drop_after = 1
    assert run_upload(fake, bundle, capsys, "--chunk-size", str(64 * 1024))[0] == 1
    fake.uploads.clear()  # e.g. Girder cleaned up the partial upload
    fake.drop_after = None
    code, _, err = run_upload(fake, bundle, capsys, "--chunk-size", str(64 * 1024))
    assert code == 0, err
    assert sum(1 for m, r, _ in fake.requests if (m, r) == ("POST", "file")) == 2
    assert uploaded_file(fake)[1]["data"] == bundle.read_bytes()


def test_413_halves_the_chunk(fake, bundle, capsys):
    fake.max_body = 100 * 1024
    code, _, err = run_upload(fake, bundle, capsys, "--chunk-size", str(256 * 1024))
    assert code == 0, err
    assert fake.saw_413 == 2  # 256 KiB, then 128 KiB, then 64 KiB passes
    assert max(fake.chunk_sizes) == 64 * 1024
    assert uploaded_file(fake)[1]["data"] == bundle.read_bytes()


def test_413_at_the_floor_fails(fake, bundle, capsys):
    fake.max_body = 32 * 1024
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 1
    assert "413" in err and "64 KiB" in err
    assert fake.chunk_sizes == []


def test_chunk_minimum_names_the_server_setting(fake, bundle, capsys):
    fake.chunk_min = 5 * 1024 * 1024
    code, _, err = run_upload(fake, bundle, capsys, "--chunk-size", str(128 * 1024))
    assert code == 1
    assert "Chunk is smaller than the minimum size" in err
    assert "server setting" in err and "upload-chunks" in err
    assert fake.chunk_requests == 1  # not retried


def test_tampered_zip_refused_before_any_request(fake, bundle, capsys):
    data = bytearray(bundle.read_bytes())
    data[len(data) // 2] ^= 0xFF
    bundle.write_bytes(bytes(data))
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 2
    assert "sha256" in err
    assert fake.requests == []


def test_tampered_member_refused_even_with_matching_sha256_file(fake, tmp_path, capsys):
    b = make_bundle(tmp_path)
    # Rewrite the zip with one member changed, and a .sha256 that matches the new zip.
    with zipfile.ZipFile(b) as zf:
        members = {n: zf.read(n) for n in zf.namelist()}
    victim = next(n for n in members if n.endswith("plans.json"))
    members[victim] = b"changed"
    with zipfile.ZipFile(b, "w") as zf:
        for n, d in members.items():
            zf.writestr(n, d)
    write_sha256(b)
    code, _, err = run_upload(fake, b, capsys)
    assert code == 2 and victim in err
    assert fake.requests == []


def test_extra_member_refused(fake, tmp_path, capsys):
    b = make_bundle(tmp_path, extra={"notes.txt": b"hi"})
    code, _, err = run_upload(fake, b, capsys)
    assert code == 2 and "notes.txt" in err
    assert fake.requests == []


def test_bundle_name_must_match_manifest(fake, bundle, capsys):
    other = bundle.with_name(spec.bundle_name(NAME, "2.0.0"))
    bundle.rename(other)
    write_sha256(other)
    code, _, err = run_upload(fake, other, capsys)
    assert code == 2 and BUNDLE in err
    assert fake.requests == []


def test_key_from_file(fake, bundle, capsys, monkeypatch, tmp_path):
    monkeypatch.delenv(upload.ENV_KEY)
    kf = tmp_path / "key"
    kf.write_text("  " + KEY + "\n")
    code, _, err = run_upload(fake, bundle, capsys, "--api-key-file", str(kf))
    assert code == 0, err


def test_key_from_both_sources_refused(fake, bundle, capsys, tmp_path):
    kf = tmp_path / "key"
    kf.write_text(KEY)
    code, _, err = run_upload(fake, bundle, capsys, "--api-key-file", str(kf))
    assert code == 2 and "exactly one" in err
    assert fake.requests == []


def test_no_key_refused(fake, bundle, capsys, monkeypatch):
    monkeypatch.delenv(upload.ENV_KEY)
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 2 and "no API key" in err
    assert fake.requests == []


def test_empty_key_file_refused(fake, bundle, capsys, monkeypatch, tmp_path):
    monkeypatch.delenv(upload.ENV_KEY)
    kf = tmp_path / "key"
    kf.write_text("\n")
    code, _, err = run_upload(fake, bundle, capsys, "--api-key-file", str(kf))
    assert code == 2 and "empty" in err


def test_wrong_key_message_does_not_echo_it(fake, bundle, capsys, monkeypatch):
    monkeypatch.setenv(upload.ENV_KEY, "not-the-key-123")
    code, out, err = run_upload(fake, bundle, capsys)
    assert code == 1 and "refused" in err
    assert "not-the-key-123" not in out + err


def test_non_https_url_refused(bundle, capsys):
    code = cli(str(bundle), "--api-url", "http://janus.example.org/api/v1")
    _, err = capsys.readouterr()
    assert code == 2 and "https" in err


def test_already_registered_same_sha_succeeds(fake, bundle, capsys):
    assert run_upload(fake, bundle, capsys)[0] == 0
    code, out, err = run_upload(fake, bundle, capsys)
    assert code == 0, err
    assert "already registered" in err
    assert json.loads(out)["sha256"] == spec.sha256_file(bundle)
    assert not bundle.with_name(BUNDLE + upload.STATE_SUFFIX).exists()


def test_no_register_then_register_reuses_the_proven_file(fake, bundle, capsys):
    state_path = bundle.with_name(BUNDLE + upload.STATE_SUFFIX)
    assert run_upload(fake, bundle, capsys, "--no-register")[0] == 0
    state = json.loads(state_path.read_text())
    assert set(state) == {"api_url", "folder_id", "file_id", "size", "sha256"}
    assert state["sha256"] == spec.sha256_file(bundle)
    assert state["file_id"] == uploaded_file(fake)[1]["_id"]
    code, out, err = run_upload(fake, bundle, capsys)
    assert code == 0, err
    assert "already uploaded" in err
    assert sum(1 for m, r, _ in fake.requests if (m, r) == ("POST", "file")) == 1
    assert json.loads(out)["file_id"] == state["file_id"]
    assert not state_path.exists()


def test_failed_register_keeps_the_state(fake, bundle, capsys):
    state_path = bundle.with_name(BUNDLE + upload.STATE_SUFFIX)
    fake.register_status = (403, {"code": "not_an_inference_admin", "message": "no"})
    assert run_upload(fake, bundle, capsys)[0] == 1
    assert json.loads(state_path.read_text())["file_id"] == uploaded_file(fake)[1]["_id"]
    fake.register_status = None
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 0, err
    assert sum(1 for m, r, _ in fake.requests if (m, r) == ("POST", "file")) == 1
    assert not state_path.exists()


def test_same_size_different_sha256_is_never_registered(fake, tmp_path, capsys):
    """#449 review blocker: a stale upload of the same name and size must not be released."""
    first_dir, second_dir = tmp_path / "first", tmp_path / "second"
    first_dir.mkdir()
    second_dir.mkdir()
    first, second = make_bundle(first_dir), make_bundle(second_dir)
    assert first.stat().st_size == second.stat().st_size
    assert spec.sha256_file(first) != spec.sha256_file(second)

    assert run_upload(fake, first, capsys, "--no-register")[0] == 0
    stale_id = uploaded_file(fake)[1]["_id"]
    # The second packaging has no state file of its own (its --out was recreated).
    code, out, err = run_upload(fake, second, capsys)
    assert code == 2, err
    assert "cannot prove" in err and "remove it" in err.lower()
    assert fake.registry == {}
    assert not any((m, r) == ("POST", "inference/models") for m, r, _ in fake.requests)
    assert out == ""

    # A state file that names the stale file with another sha256 proves nothing either.
    second.with_name(BUNDLE + upload.STATE_SUFFIX).write_text(
        first.with_name(BUNDLE + upload.STATE_SUFFIX).read_text())
    code, _, err = run_upload(fake, second, capsys)
    assert code == 2 and "cannot prove" in err
    assert fake.registry == {}

    # Once the stale item is removed in Girder, the second bundle uploads and registers.
    del fake.items[fake.files.pop(stale_id)["itemId"]]
    code, out, err = run_upload(fake, second, capsys)
    assert code == 0, err
    assert json.loads(out)["sha256"] == spec.sha256_file(second)
    assert fake.registry[(NAME, VERSION)]["sha256"] == spec.sha256_file(second)


def _posts(fake, route):
    return sum(1 for m, r, _ in fake.requests if (m, r) == ("POST", route))


def test_rerun_after_success_uploads_nothing_and_leaves_no_copy(fake, bundle, capsys):
    """D68 part 3 (#461): a re-run of a successful upload asks the server first, sends no
    byte, registers nothing, and leaves no second copy in the admin's Private folder."""
    assert run_upload(fake, bundle, capsys)[0] == 0
    files_before = dict(fake.files)
    requests_before = len(fake.requests)
    code, out, err = run_upload(fake, bundle, capsys)
    assert code == 0, err
    assert "already registered with this sha256; nothing uploaded" in err
    assert json.loads(out)["sha256"] == spec.sha256_file(bundle)
    new = fake.requests[requests_before:]
    assert ("GET", "inference/models", {}) in new
    assert new == [("POST", "api_key/token", {}), ("GET", "user/me", {}),
                   ("GET", "inference/models", {})], new
    assert fake.files == files_before
    assert not any(it["folderId"] == fake.private_id for it in fake.items.values())
    assert not bundle.with_name(BUNDLE + upload.STATE_SUFFIX).exists()


def test_already_registered_with_no_register_uploads_nothing(fake, bundle, capsys):
    assert run_upload(fake, bundle, capsys)[0] == 0
    code, out, err = run_upload(fake, bundle, capsys, "--no-register")
    assert code == 0, err
    assert _posts(fake, "file") == 1 and "nothing uploaded" in err


def test_registered_with_another_sha_is_refused_before_uploading(fake, bundle, capsys):
    fake.registry[(NAME, VERSION)] = {"name": NAME, "version": VERSION, "file_id": "x",
                                      "sha256": "0" * 64}
    code, out, err = run_upload(fake, bundle, capsys)
    assert code == 1 and "0" * 64 in err and "new version" in err
    assert out == "" and fake.files == {} and _posts(fake, "file") == 0


def test_rerun_names_a_leftover_file_from_an_earlier_upload(fake, bundle, capsys):
    state_path = bundle.with_name(BUNDLE + upload.STATE_SUFFIX)
    assert run_upload(fake, bundle, capsys, "--no-register")[0] == 0
    left = json.loads(state_path.read_text())["file_id"]
    sha = spec.sha256_file(bundle)
    fake.registry[(NAME, VERSION)] = {"name": NAME, "version": VERSION, "file_id": "other",
                                      "sha256": sha}
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 0, err
    assert left in err and "delete it in Girder" in err
    assert not state_path.exists() and _posts(fake, "file") == 1


def test_a_non_admin_key_is_refused_before_anything_else(fake, bundle, capsys):
    """A model user's key: refused up front, not told "already registered" by the list (open
    to model users) and not left to upload everything before register refuses it."""
    fake.me_admin = False
    code, out, err = run_upload(fake, bundle, capsys)
    assert code == 1 and "not_an_inference_admin" in err and "nothing was uploaded" in err
    assert out == "" and fake.files == {}
    assert not any(r == "inference/models" for _m, r, _q in fake.requests)


def test_409_from_a_race_still_counts_as_registered(fake, bundle, capsys):
    """Registered by someone else between the check and register: the 409 path still holds,
    and its message goes to the stream ``run`` was given."""
    assert run_upload(fake, bundle, capsys)[0] == 0
    fake.hide_from_list = 1
    del fake.items[fake.files.pop(fake.registry[(NAME, VERSION)]["file_id"])["itemId"]]
    out, err = io.StringIO(), io.StringIO()
    code = upload.run(bundle, fake.url, KEY, out=out, err=err)
    assert code == 0
    assert "already registered with this sha256" in err.getvalue()
    assert json.loads(out.getvalue())["sha256"] == spec.sha256_file(bundle)


def test_409_without_existing_looks_the_release_up(fake, bundle, capsys):
    fake.conflict_has_existing = False
    assert run_upload(fake, bundle, capsys)[0] == 0
    fake.hide_from_list = 1
    code, out, err = run_upload(fake, bundle, capsys)
    assert code == 0, err
    assert "already registered" in err
    assert ("GET", "inference/models", {}) in fake.requests
    assert json.loads(out)["sha256"] == spec.sha256_file(bundle)


def test_409_without_existing_different_sha_fails(fake, bundle, capsys):
    fake.conflict_has_existing = False
    fake.registry[(NAME, VERSION)] = {"name": NAME, "version": VERSION, "file_id": "x",
                                      "sha256": "0" * 64}
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 1 and "0" * 64 in err


def test_409_different_sha_fails(fake, bundle, capsys):
    fake.registry[(NAME, VERSION)] = {"name": NAME, "version": VERSION, "file_id": "x",
                                      "sha256": "0" * 64}
    code, out, err = run_upload(fake, bundle, capsys)
    assert code == 1
    assert "0" * 64 in err and "new version" in err
    assert out == ""


@pytest.mark.parametrize("code_", ["not_an_inference_admin", "not_an_inference_user"])
def test_register_403_prints_code_and_message(fake, bundle, capsys, code_):
    fake.register_status = (403, {"code": code_, "message": "no rights here"})
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 1
    assert code_ in err and "no rights here" in err


def test_register_400_prints_every_error(fake, bundle, capsys):
    fake.register_status = (400, {"code": "invalid_bundle", "message": "bundle refused",
                                  "errors": ["first problem", "second problem"]})
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 1
    assert "invalid_bundle" in err and "first problem" in err and "second problem" in err


def test_register_sha_mismatch_fails(fake, bundle, capsys):
    fake.register_status = (200, {"name": NAME, "version": VERSION, "sha256": "1" * 64})
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 1 and "1" * 64 in err


def test_other_items_in_private_are_left_alone(fake, bundle, capsys):
    fake.put_item(fake.private_id, "holiday.jpg", b"x")
    code, _, err = run_upload(fake, bundle, capsys, "--no-register")
    assert code == 0, err
    assert len(fake.files) == 2


def test_same_name_same_size_without_state_refused(fake, bundle, capsys):
    fake.put_item(fake.private_id, BUNDLE, b"x" * bundle.stat().st_size)
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 2 and "cannot prove" in err
    assert fake.registry == {}
    assert not any(r == "file" for _, r, _ in fake.requests)


def test_same_name_different_size_refused(fake, bundle, capsys):
    fake.put_item(fake.private_id, BUNDLE, b"an older, different zip")
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 2 and "remove it" in err.lower()
    assert not any(r == "file" for _, r, _ in fake.requests)


def test_folder_id_override(fake, bundle, capsys):
    other = FakeGirder.new_id()
    fake.folders[other] = ("user", fake.user_id, "Staging")
    code, _, err = run_upload(fake, bundle, capsys, "--folder-id", other)
    assert code == 0, err
    assert uploaded_file(fake)[0] == other
    # user/me only for the admin check, not to find a Private folder.
    assert sum(1 for _, r, _ in fake.requests if r == "user/me") == 1
    assert not any(r == "folder" for _, r, _ in fake.requests)


def test_shared_validator_errors_refuse(fake, bundle, capsys, monkeypatch):
    seen = []

    def check_bundle(zf):
        seen.append(zf.namelist())
        return {}, ["labels: bad", "colors: bad"]

    monkeypatch.setattr(upload, "_shared_check_bundle", check_bundle)
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 2 and "labels: bad" in err and "colors: bad" in err
    assert seen and fake.requests == []


def test_shared_validator_clean_passes(fake, bundle, capsys, monkeypatch):
    monkeypatch.setattr(upload, "_shared_check_bundle", lambda zf: ({}, []))
    assert run_upload(fake, bundle, capsys, "--no-register")[0] == 0


def test_no_register_prints_file(fake, bundle, capsys):
    code, out, err = run_upload(fake, bundle, capsys, "--no-register")
    assert code == 0, err
    assert fake.registry == {}
    assert json.loads(out)["file_id"] == uploaded_file(fake)[1]["_id"]


def test_register_reads_450s_girder_error_body(fake, bundle, capsys):
    fake.register_status = (400, {"message": "bundle refused", "type": "rest", "extra": {
        "protocol": "inference", "protocolVersion": 1, "code": "invalid_bundle",
        "message": "bundle refused", "detail": {"errors": ["first problem", "second"]}}})
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 1
    assert "invalid_bundle" in err and "first problem" in err and "second" in err


def test_409_in_450s_shape_with_same_sha_counts_as_registered(fake, bundle, capsys):
    sha = spec.sha256_file(bundle)
    existing = {"name": NAME, "version": VERSION, "sha256": sha, "file_id": "y"}
    fake.register_status = (409, {"message": "already registered", "type": "rest", "extra": {
        "code": "duplicate_release", "message": "already registered",
        "detail": {"existing": existing}}})
    code, out, err = run_upload(fake, bundle, capsys)
    assert code == 0, err
    assert "already registered" in err and json.loads(out)["sha256"] == sha


# ------------------------------------------------------------ #482: one uploader, proven bytes


def _corrupt_uploaded(fake):
    """The interleaved bytes of #482: same size, different content."""
    f = uploaded_file(fake)[1]
    data = bytearray(f["data"])
    data[len(data) // 2] ^= 0xFF
    f["data"] = bytes(data)
    return f


def _uploaded_but_corrupt(fake, bundle, capsys):
    assert run_upload(fake, bundle, capsys, "--no-register")[0] == 0
    return _corrupt_uploaded(fake)


def test_a_second_upload_while_one_runs_exits_2_and_names_the_holder(fake, bundle, capsys):
    with upload.UploadLock(bundle):
        code, _, err = run_upload(fake, bundle, capsys)
    assert code == 2
    assert "an upload of this bundle is still running on " + socket.gethostname() in err
    assert f"pid {os.getpid()}, since " in err
    assert fake.requests == []          # nothing touched janus
    # Released when the first run ends: the next run goes ahead.
    assert run_upload(fake, bundle, capsys)[0] == 0
    assert bundle.with_name(BUNDLE + upload.LOCK_SUFFIX).read_text() == ""


def test_the_lock_is_held_for_the_whole_run(fake, bundle, capsys, monkeypatch):
    seen = []
    real = upload.Girder.send_chunk

    def chunk(self, *a, **kw):
        with pytest.raises(upload.UploadError) as info:
            with upload.UploadLock(bundle):
                pass
        seen.append(info.value.exit_code)
        return real(self, *a, **kw)

    monkeypatch.setattr(upload.Girder, "send_chunk", chunk)
    assert run_upload(fake, bundle, capsys)[0] == 0
    assert seen and set(seen) == {2}


def test_a_state_file_naming_a_corrupt_copy_is_refused(fake, bundle, capsys):
    _uploaded_but_corrupt(fake, bundle, capsys)
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 2
    assert "not this bundle's " + spec.sha256_file(bundle) in err
    assert "--discard-upload" in err and "Recovering a bad upload" in err
    assert fake.registry == {}
    assert _posts(fake, "inference/models") == 0
    assert bundle.with_name(BUNDLE + upload.STATE_SUFFIX).exists()   # kept for discard


def test_discard_upload_deletes_only_the_bad_item_then_a_rerun_uploads(fake, bundle, capsys):
    bad = _uploaded_but_corrupt(fake, bundle, capsys)
    other = fake.put_item(fake.private_id, "unrelated.zip", b"x" * 10)
    code, _, err = run_upload(fake, bundle, capsys, "--discard-upload")
    assert code == 0, err
    assert "deleted item " + bad["itemId"] in err
    assert bad["_id"] not in fake.files and bad["itemId"] not in fake.items
    assert other in fake.files
    assert not bundle.with_name(BUNDLE + upload.STATE_SUFFIX).exists()
    assert fake.registry == {}
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 0, err
    assert fake.registry[(NAME, VERSION)]["sha256"] == spec.sha256_file(bundle)


def test_discard_upload_keeps_a_good_copy(fake, bundle, capsys):
    assert run_upload(fake, bundle, capsys, "--no-register")[0] == 0
    files = dict(fake.files)
    code, _, err = run_upload(fake, bundle, capsys, "--discard-upload")
    assert code == 2 and "nothing was deleted" in err
    assert fake.files == files
    assert not any(m == "DELETE" for m, _, _ in fake.requests)


def test_discard_upload_without_a_state_file_deletes_nothing(fake, bundle, capsys):
    code, _, err = run_upload(fake, bundle, capsys, "--discard-upload")
    assert code == 2 and "nothing was deleted" in err
    assert not any(m == "DELETE" for m, _, _ in fake.requests)


def test_discard_upload_never_touches_an_item_it_cannot_prove(fake, bundle, capsys):
    fake.put_item(fake.private_id, BUNDLE, b"y" * bundle.stat().st_size)
    code, _, err = run_upload(fake, bundle, capsys, "--discard-upload")
    assert code == 2 and "Remove it in Girder first" in err
    assert not any(m == "DELETE" for m, _, _ in fake.requests)


def test_without_the_hash_route_a_reuse_downloads_and_hashes(fake, bundle, capsys):
    fake.hash_route = False
    _uploaded_but_corrupt(fake, bundle, capsys)
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 2 and "not this bundle's" in err
    assert "downloading the file to hash it" in err
    assert fake.registry == {}


def test_without_the_hash_route_a_good_reuse_registers(fake, bundle, capsys):
    fake.hash_route = False
    assert run_upload(fake, bundle, capsys, "--no-register")[0] == 0
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 0, err
    assert any(r.endswith("/download") for _, r, _ in fake.requests)
    assert (NAME, VERSION) in fake.registry


def test_a_fresh_upload_is_hashed_on_janus_before_registering(fake, bundle, capsys,
                                                              monkeypatch):
    real = fake.put_item

    def put_corrupt(folder_id, name, data):
        data = bytearray(data)
        data[0] ^= 0xFF
        return real(folder_id, name, data)

    monkeypatch.setattr(fake, "put_item", put_corrupt)
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 2 and "not this bundle's" in err
    assert _posts(fake, "inference/models") == 0


def test_a_fresh_upload_without_the_hash_route_still_registers(fake, bundle, capsys):
    fake.hash_route = False
    code, _, err = run_upload(fake, bundle, capsys)
    assert code == 0, err
    assert "janus cannot hash the file yet" in err
    assert not any(r.endswith("/download") for _, r, _ in fake.requests)


def test_a_truncated_error_body_reports_the_http_status(fake):
    g = upload.Girder(fake.url, KEY)
    g.login()
    fake.truncate_error_body = True
    with pytest.raises(upload.HTTPFailure) as info:
        g.call("GET", "no/such/route")
    assert info.value.status == 400
    assert "(HTTP 400)" in str(info.value)


def test_a_truncated_error_body_on_a_chunk_does_not_crash_the_upload(fake, bundle, capsys,
                                                                     monkeypatch):
    real = upload.Girder.send_chunk
    calls = []

    def chunk(self, upload_id, offset, data):
        calls.append(offset)
        if len(calls) == 2:
            fake.truncate_error_body = True
            return real(self, upload_id, offset + 1, data)   # a 400 from the fake
        return real(self, upload_id, offset, data)

    monkeypatch.setattr(upload.Girder, "send_chunk", chunk)
    code, _, err = run_upload(fake, bundle, capsys, "--chunk-size", str(128 * 1024))
    assert "IncompleteRead" not in err and "Traceback" not in err
    assert code == 1 and "(HTTP 400)" in err
