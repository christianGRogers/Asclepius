"""End to end: the Inference Engine's three parts, together (#448, part of #444).

The parts were built in parallel against the #444 contract: the Girder plugin
(``server/girder_inference``, #445), the Slicer module's library
(``slicer/InferenceEngine/InferenceEngineLib``, #446) and the release pipeline
(``src/modelrelease``, #447). Each has its own tests against its own fakes. This file is
the one place they meet, with nothing faked between them:

* a real Girder 5 (``girder serve``, a subprocess, over real HTTP) on a real MongoDB,
  with the ``inference`` plugin loaded the way janus loads it;
* a tiny **real** nnU-Net 2.8.1 model, trained for three short epochs on synthetic
  volumes by nnU-Net's own trainer (``tests/inference_e2e_model.py``, cached);
* ``model-release package`` and ``upload`` as the lead runs them, and the module's own
  ``InferenceClient``, ``ModelCache``, ``Runner`` (a real ``predict_worker.py``
  subprocess running nnU-Net on CPU) and decoder.

What each test proves is in its docstring. They run in order and share one server.

Marked ``needs_mongo``; skipped without ``SEGQUEUE_TEST_MONGO``, ``girder``,
``girder-inference``, ``torch`` or ``nnunetv2``. In CI (the *Inference Engine end to end*
job) a skip is a failure. Run by hand::

    SEGQUEUE_TEST_MONGO=mongodb://localhost:27099 pytest tests/test_inference_e2e.py

``INFERENCE_E2E_MODEL_CACHE`` names a folder to keep the toy model in between runs (CI
caches it); without it the model is trained into a temporary folder (about a minute).
"""

import hashlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import uuid
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
for extra in (REPO / "src", REPO / "tests", REPO / "slicer" / "InferenceEngine"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

pytestmark = [pytest.mark.needs_mongo, pytest.mark.slow]

MONGO_ENV = "SEGQUEUE_TEST_MONGO"
CACHE_ENV = "INFERENCE_E2E_MODEL_CACHE"
NAME, VERSION = "e2etoy", "0.1.0"
PASSWORD = "e2e-password-1"
RUN_TIMEOUT = 600.0

TOML = """
name = "{name}"
version = "{version}"
title = "End-to-end toy model"
description = "A tiny nnU-Net model trained on synthetic volumes, for the #448 test only."
decode = "argmax"
license = "CC-BY-4.0"
min_module_version = "0.1.0"
min_vram_gb = 1

[model]
nnunet_version = "2.8.1"
dataset = "{dataset}"
trainer = "nnUNetTrainer"
plans = "nnUNetPlans"
configuration = "3d_fullres"
folds = [0]

[labels]
"1" = "LM"
"2" = "LAD"

[colors]
"1" = [242, 64, 51]
"2" = [51, 179, 77]

[inputs]
modality = "CT"
spacing_note = "Synthetic 1 mm volumes."

[ledger]
splits = "{dataset}/splits_final.json"

[card]
intended_use = "Testing the Inference Engine chain. Not a medical model."
training_data = "Three synthetic volumes; no patient data."
limitations = "Recognises a bright cube and a dimmer ball, nothing else."
evaluation = "The #448 end-to-end test."
"""


# ------------------------------------------------------------------- helpers


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Api:
    """A thin Girder REST caller for the steps no part of the product owns (making
    accounts, the assetstore, raw refusals)."""

    def __init__(self, url, token=None):
        import requests

        self.url, self.token, self.http = url, token, requests.Session()

    def call(self, method, path, expect=200, **kw):
        headers = kw.pop("headers", {})
        if self.token:
            headers["Girder-Token"] = self.token
        r = self.http.request(method, f"{self.url}/{path}", headers=headers, timeout=60, **kw)
        if expect is not None:
            assert r.status_code == expect, f"{method} {path}: {r.status_code} {r.text[:600]}"
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, r.content

    def login(self, login, password=PASSWORD):
        _, body = self.call("GET", "user/authentication", auth=(login, password))
        return Api(self.url, body["authToken"]["token"])


def _code(body):
    extra = body.get("extra") if isinstance(body, dict) else None
    return (extra or {}).get("code") if isinstance(extra, dict) else None


def _rezip(src, dst, change, rehash):
    """Copy bundle ``src`` to ``dst`` with ``change(name, data) -> data`` applied to each
    member. ``rehash``: rewrite model.json's sha256s so the bundle is self-consistent
    (what an attacker who controls the zip would do)."""
    with zipfile.ZipFile(src) as zin:
        members = {i.filename: zin.read(i) for i in zin.infolist()}
    out = {n: change(n, d) for n, d in members.items() if n != "model.json"}
    manifest = json.loads(members["model.json"])
    if rehash:
        manifest["files"] = {n: hashlib.sha256(d).hexdigest() for n, d in out.items()}
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for n, d in out.items():
            zout.writestr(n, d)
        zout.writestr("model.json", json.dumps(manifest, indent=2))
    return Path(dst)


def _raw_upload(admin_key, url, path, name):
    """Upload a zip with Girder's core API only (model-release's own ``Girder`` client),
    skipping ``model-release upload``'s offline check: what the server must refuse on its
    own."""
    from modelrelease import upload as up

    g = up.Girder(url, admin_key)
    g.login()
    me = g.me()
    folder = g.user_folder(me["_id"], up.UPLOAD_FOLDER)
    data = Path(path).read_bytes()
    upload_id = g.start_upload(folder, name, len(data))
    result, offset = None, 0
    while offset < len(data):
        result = g.send_chunk(upload_id, offset, data[offset:offset + up.CHUNK_BYTES])
        offset += up.CHUNK_BYTES
    return result["_id"]


def _dice(a, b):
    a, b = a.astype(bool), b.astype(bool)
    return 2.0 * (a & b).sum() / max(1, a.sum() + b.sum())


# ------------------------------------------------------------------ fixtures


@pytest.fixture(scope="module")
def mongo_uri():
    uri = os.environ.get(MONGO_ENV)
    if not uri:
        pytest.skip(f"set {MONGO_ENV} to a MongoDB URI to run the end-to-end test")
    pymongo = pytest.importorskip("pymongo")
    try:
        pymongo.MongoClient(uri, serverSelectionTimeoutMS=3000).server_info()
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"no MongoDB at {uri}: {exc}")
    for mod in ("girder", "girder_inference", "torch", "nnunetv2", "SimpleITK", "requests"):
        pytest.importorskip(mod)
    return uri.rstrip("/")


@pytest.fixture(scope="module")
def server(mongo_uri, tmp_path_factory):
    """A real Girder with the inference plugin, on a scratch database, over HTTP."""
    import pymongo

    db = f"inference_e2e_{uuid.uuid4().hex[:8]}"
    port = _free_port()
    work = tmp_path_factory.mktemp("girder")
    log_path = work / "girder.log"
    girder = shutil.which("girder", path=os.path.dirname(sys.executable)) or shutil.which(
        "girder")
    if girder is None:
        pytest.skip("the girder command is not installed")
    env = dict(os.environ, GIRDER_MONGO_URI=f"{mongo_uri}/{db}", INFERENCE_STRICT="1",
               GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES="16")
    with open(log_path, "wb") as log:
        proc = subprocess.Popen([girder, "serve", "--mode", "development", "-H", "127.0.0.1",
                                 "-p", str(port)], stdout=log, stderr=subprocess.STDOUT,
                                env=env, cwd=str(work))
    url = f"http://127.0.0.1:{port}/api/v1"
    api = Api(url)
    deadline = time.time() + 90
    try:
        while True:
            try:
                if api.call("GET", "system/version", expect=None)[0] == 200:
                    break
            except Exception:
                pass
            if proc.poll() is not None or time.time() > deadline:
                raise RuntimeError("Girder did not start:\n" + log_path.read_text()[-4000:])
            time.sleep(0.5)

        class Server:
            pass

        s = Server()
        s.url, s.db, s.log, s.assetstore = url, db, log_path, work / "assetstore"
        yield s
    finally:
        proc.terminate()
        try:
            proc.wait(20)
        except subprocess.TimeoutExpired:  # pragma: no cover
            proc.kill()
        if os.environ.get("INFERENCE_E2E_GIRDER_LOG"):
            shutil.copy(log_path, os.environ["INFERENCE_E2E_GIRDER_LOG"])
        pymongo.MongoClient(mongo_uri).drop_database(db)


@pytest.fixture(scope="module")
def world(server):
    """An admin (Girder's first account), a model user ``mona`` and an outsider ``otto``,
    an assetstore, and Girder's chunk minimum set to 0 as janus has it (deploy step
    ``upload-chunks``): model-release sends 768 KiB chunks."""
    api = Api(server.url)
    for login in ("admin", "mona", "otto"):
        api.call("POST", "user", data={"login": login, "email": f"{login}@example.org",
                                       "firstName": login, "lastName": "E2E",
                                       "password": PASSWORD})
    admin = api.login("admin")
    _, me = admin.call("GET", "user/me")
    assert me["admin"] is True
    server.assetstore.mkdir()
    admin.call("POST", "assetstore", data={"type": 0, "name": "e2e",
                                           "root": str(server.assetstore)})
    admin.call("PUT", "system/setting", data={"key": "core.upload_minimum_chunk_size",
                                              "value": "0"})
    _, key = admin.call("POST", "api_key", params={"name": "model-release e2e",
                                                    "active": "true"})

    class World:
        pass

    w = World()
    w.url, w.admin, w.admin_key = server.url, admin, key["key"]
    w.mona, w.otto = api.login("mona"), api.login("otto")
    w.anonymous = api
    return w


@pytest.fixture(scope="module")
def toy(tmp_path_factory):
    import inference_e2e_model as m

    cache = os.environ.get(CACHE_ENV) or str(tmp_path_factory.mktemp("toy-model"))
    return m.build(cache, log=lambda *a: print(*a, file=sys.stderr))


@pytest.fixture(scope="module")
def bundle(toy, tmp_path_factory):
    """``model-release package`` of the toy model, as the lead runs it."""
    import inference_e2e_model as m

    from modelrelease import package as pk

    work = tmp_path_factory.mktemp("release")
    toml = work / "models" / f"{NAME}.toml"
    toml.parent.mkdir()
    toml.write_text(TOML.format(name=NAME, version=VERSION, dataset=m.DATASET))
    return pk.package(NAME, results=toy["results"], out=work / "out", splits=toy["splits"],
                      released_at="2026-12-25T12:00:00Z", check_tags=False, toml=toml,
                      log=lambda *a: None)


@pytest.fixture(scope="module")
def cache(tmp_path_factory):
    from InferenceEngineLib.modelcache import ModelCache

    return ModelCache(str(tmp_path_factory.mktemp("module-cache")))


def _client(world, login):
    from InferenceEngineLib.client import InferenceClient

    c = InferenceClient(world.url.rsplit("/api/v1", 1)[0])
    c.login(login, PASSWORD)
    return c


# --------------------------------------------------------------------- tests


def test_1_package_writes_a_bundle_all_three_parts_accept(bundle, toy):
    """**Step 1.** ``model-release package`` (C) turns nnU-Net's real results folder into
    a bundle that the shared ``inference_bundle.check_bundle`` (A's register check) and the
    module's manifest parser (B) both accept, with the exact file set of #444 decision 1,
    and whose real nnU-Net 2.8.1 checkpoint passes the pickle allowlist scan."""
    from InferenceEngineLib import manifest as mf

    from inference_bundle import check_bundle, scan_checkpoint

    manifest, errors = check_bundle(str(bundle["bundle"]))
    assert errors == []
    assert (manifest["name"], manifest["version"]) == (NAME, VERSION)
    parsed = mf.parseManifest(manifest)
    assert sorted(parsed.requiredFiles) == sorted(manifest["files"])
    mf.checkUsable(parsed, "0.1.0", ["argmax"])
    assert scan_checkpoint(str(toy["trainer_dir"] / "fold_0" / "checkpoint_final.pth")) == []
    # The labels the manifest names are the ones nnU-Net trained (dataset.json).
    dj = json.loads((toy["trainer_dir"] / "dataset.json").read_text())
    assert {str(v): k for k, v in dj["labels"].items() if v} == manifest["labels"]


def test_2_admin_uploads_and_registers(world, bundle, server, capsys):
    """**Step 2.** ``model-release upload`` (C) with an admin API key uploads the bundle in
    768 KiB chunks to the admin's Private folder and registers it with
    ``POST inference/models`` (A). The plugin moves it to ``Models/<name>/<version>/``,
    and the record's sha256 is the packaged one. A second run is a no-op (the 409
    ``duplicate_release`` with the same sha256 counts as done)."""
    from modelrelease import upload as up

    out, err = io.StringIO(), io.StringIO()
    assert up.run(bundle["bundle"], world.url, world.admin_key, out=out, err=err) == 0, \
        err.getvalue()
    record = json.loads(out.getvalue())
    assert record["sha256"] == bundle["sha256"]
    assert record["size_bytes"] == bundle["size_bytes"]
    assert record["status"] == "current"

    _, item = world.admin.call("GET", f"file/{record['file_id']}")
    _, path = world.admin.call("GET", f"item/{item['itemId']}/rootpath")
    assert [p["object"]["name"] for p in path] == ["Models", NAME, VERSION]
    _, collection = world.admin.call("GET", f"collection/{path[0]['object']['_id']}")
    assert collection["public"] is False

    out2, err2 = io.StringIO(), io.StringIO()
    assert up.run(bundle["bundle"], world.url, world.admin_key, out=out2, err=err2) == 0
    # (register() writes this line to sys.stderr, not to the err it was given.)
    assert "already registered with this sha256" in err2.getvalue() + capsys.readouterr().err
    assert json.loads(out2.getvalue())["sha256"] == bundle["sha256"]


def test_3_member_lists_downloads_verifies_and_runs(world, bundle, cache, toy, tmp_path):
    """**Step 3.** An ``inference-users`` member, through the module's own code (B):
    logs in, reads ``inference/project`` and the list, downloads the bundle (resuming a
    cut download with ``Range``), checks the zip's sha256 against the list and every file
    against the manifest, scans the checkpoint, and runs nnU-Net on CPU in the module's
    ``predict_worker.py`` subprocess, loading the checkpoint ``weights_only``. The labels
    it writes are the manifest's, on the input's geometry, and they segment the synthetic
    structures (Dice against the ground truth)."""
    import inference_e2e_model as m
    import numpy as np
    import SimpleITK as sitk
    from InferenceEngineLib import manifest as mf
    from InferenceEngineLib import runner

    world.admin.call("POST", "inference/users", json={"login": "mona", "member": True})
    client = _client(world, "mona")
    project = client.project()
    assert project["protocol"] == 1

    entries, problems = mf.parseList(client.models())
    assert problems == []
    entry = next(e for e in mf.visibleEntries(entries) if e.key == f"{NAME}@{VERSION}" or (
        e.name, e.version) == (NAME, VERSION))
    assert entry.sha256 == bundle["sha256"]
    assert entry.size_bytes == bundle["size_bytes"]

    # A cut download resumes: half the zip is already in the .part file.
    zip_path = cache.downloadPathFor(NAME, VERSION)
    os.makedirs(os.path.dirname(zip_path), exist_ok=True)
    data = Path(bundle["bundle"]).read_bytes()
    Path(zip_path + ".part").write_bytes(data[:len(data) // 2])
    assert cache.partialBytes(NAME, VERSION) == len(data) // 2

    cached = cache.ensure(client, entry)
    assert cached.verified and cached.sha256 == bundle["sha256"]
    cached = cache.verify(NAME, VERSION)

    probe = tmp_path / "case_0000.nii.gz"
    img, truth = m.synthetic_case(7)
    m.write_nifti(img, probe, spacing=(0.9, 0.9, 1.1))
    request = runner.requestFor(str(probe), str(tmp_path / "out"), cached, "cpu",
                                pythonExe=sys.executable)
    job = runner.Runner()
    job.start(request)
    status = job.wait(RUN_TIMEOUT)
    assert status.state == "done", f"{status.message}\n{status.log}"
    label_path = runner.decodeOutputs(job.result(), cached.manifest)

    out = sitk.ReadImage(label_path)
    ref = sitk.ReadImage(str(probe))
    assert out.GetSize() == ref.GetSize()
    assert np.allclose(out.GetSpacing(), ref.GetSpacing())
    labels = sitk.GetArrayFromImage(out)
    found = {int(v) for v in np.unique(labels)}
    assert found <= {0} | {int(k) for k in cached.manifest.labels}, found
    for value in cached.manifest.labels:
        assert _dice(labels == int(value), truth == int(value)) > 0.8, value


def test_4_download_is_logged_per_request(world, server, bundle):
    """**Step 3, server side.** Every download request (A, #444 decision 4) left a row
    ``{user, model, version, at, offset, end}``: the resumed one from half the zip."""
    import pymongo

    rows = list(pymongo.MongoClient(os.environ[MONGO_ENV])[server.db]["inference_download"]
                .find({}, {"_id": 0}))
    assert rows, "no download was logged"
    size = bundle["size_bytes"]
    assert {(r["model"], r["version"], r["offset"], r["end"]) for r in rows} == {
        (NAME, VERSION, size // 2, size)}
    assert all(set(r) == {"user", "model", "version", "at", "offset", "end"} for r in rows)


def test_5_outsiders_get_403_at_every_step(world, bundle, tmp_path):
    """**Step 4.** ``otto`` (logged in, not in ``inference-users``) is refused with 403
    ``not_an_inference_user`` at each step, through the module's client and on every
    route; a model user is refused the admin routes with ``not_an_inference_admin``,
    including ``model-release upload`` with their key; anonymous requests get 401."""
    from InferenceEngineLib.client import InferenceError

    from modelrelease import upload as up

    client = _client(world, "otto")
    for step in (client.project, client.models,
                 lambda: client.downloadModel(NAME, VERSION, str(tmp_path / "x.zip"))):
        with pytest.raises(InferenceError) as info:
            step()
        assert info.value.status == 403 and info.value.noAccess
    assert not (tmp_path / "x.zip").exists() and not (tmp_path / "x.zip.part").exists()

    routes = [("GET", "inference/project", {}), ("GET", "inference/models", {}),
              ("GET", f"inference/models/{NAME}/{VERSION}/download", {}),
              ("POST", "inference/models", {"json": {"name": NAME, "version": "9.9.9",
                                                    "file_id": "0" * 24}}),
              ("PUT", f"inference/models/{NAME}/{VERSION}", {"json": {"notes": "x"}}),
              ("POST", "inference/users", {"json": {"login": "otto", "member": True}})]
    for method, path, kw in routes:
        status, body = world.otto.call(method, path, expect=None, **kw)
        assert (status, _code(body)) == (403, "not_an_inference_user"), (method, path, body)
        status, _ = world.anonymous.call(method, path, expect=None, **kw)
        assert status == 401, (method, path, status)
    for method, path, kw in routes[3:]:
        status, body = world.mona.call(method, path, expect=None, **kw)
        assert (status, _code(body)) == (403, "not_an_inference_admin"), (method, path, body)

    _, key = world.mona.call("POST", "api_key", params={"name": "e2e", "active": "true"})
    other = Path(bundle["bundle"])
    with pytest.raises(up.UploadError, match="not_an_inference_admin|admin"):
        up.run(other, world.url, key["key"], out=io.StringIO(), err=io.StringIO())


def test_6_tampered_bundles_are_refused_by_server_and_module(world, bundle, cache, tmp_path):
    """**Step 5.** A bundle changed after packaging is refused three times over:
    ``model-release upload`` refuses it offline; uploaded anyway with Girder's core API,
    ``POST inference/models`` refuses it (400 ``invalid_bundle``), and nothing is
    registered; the module's cache refuses it, whether the server lists the true sha256
    (zip mismatch) or the tampered zip's own (file mismatch). A self-consistent bundle
    whose checkpoint pickle calls ``os.system`` is refused by the server's scan and by
    the module's. And a cached model changed on disk is refused before the next run."""
    from inference_fake import fakeCheckpoint
    from InferenceEngineLib import manifest as mf
    from InferenceEngineLib.modelcache import CacheError

    from modelrelease import upload as up

    src = Path(bundle["bundle"])
    ckpt = next(n for n in json.loads(zipfile.ZipFile(src).read("model.json"))["files"]
                if n.endswith("checkpoint_final.pth"))

    def flip(name, data):
        return data[:-100] + bytes([data[-100] ^ 1]) + data[-99:] if name == ckpt else data

    tampered = _rezip(src, tmp_path / src.name, flip, rehash=False)
    shutil.copy(str(src) + ".sha256", str(tampered) + ".sha256")
    with pytest.raises(up.UploadError, match="sha256"):
        up.run(tampered, world.url, world.admin_key, out=io.StringIO(), err=io.StringIO())

    unsafe = _rezip(src, tmp_path / "unsafe.zip",
                    lambda n, d: fakeCheckpoint("0", unsafe=True) if n == ckpt else d,
                    rehash=True)
    for path, why in ((tampered, "sha256"), (unsafe, "system")):
        file_id = _raw_upload(world.admin_key, world.url, path, path.name)
        status, body = world.admin.call("POST", "inference/models", expect=None, json={
            "name": NAME, "version": VERSION, "file_id": file_id})
        # NAME@VERSION is registered already: a duplicate is refused before the bundle is
        # opened. Register the same zip as a fresh version to reach the bundle check.
        assert (status, _code(body)) == (409, "duplicate_release")
        errors = _register_as_new_version(world, path, tmp_path)
        assert any(why in e for e in errors), errors

    _, listed = world.mona.call("GET", "inference/models")
    assert [(r["name"], r["version"]) for r in listed] == [(NAME, VERSION)]

    # The module's cache, with a server listing (a) the true sha256, (b) the bad zip's own.
    _, rows = world.mona.call("GET", "inference/models")
    entry = mf.parseListEntry(rows[0])
    for zip_path, listed_sha, why in ((tampered, entry.sha256, "checksum|server listed"),
                                      (tampered, None, "checksum"),
                                      (unsafe, None, "system")):
        row = dict(rows[0])
        if listed_sha is None:
            row["sha256"] = hashlib.sha256(zip_path.read_bytes()).hexdigest()
            row["size_bytes"] = zip_path.stat().st_size
            if zip_path == unsafe:
                row["files"] = json.loads(zipfile.ZipFile(unsafe).read("model.json"))["files"]
        work = tmp_path / f"try-{uuid.uuid4().hex[:6]}.zip"
        shutil.copy(zip_path, work)
        before = sorted(os.listdir(cache.root))
        with pytest.raises(CacheError, match=why):
            cache.installZip(str(work), mf.parseListEntry(row))
        assert sorted(os.listdir(cache.root)) == before   # nothing of it kept

    # The cached copy, changed on disk after it was checked, is refused before a run.
    on_disk = Path(cache.pathFor(NAME, VERSION), *ckpt.split("/"))
    original = on_disk.read_bytes()
    on_disk.write_bytes(flip(ckpt, original))
    try:
        with pytest.raises(CacheError, match="checksum"):
            cache.verify(NAME, VERSION)
    finally:
        on_disk.write_bytes(original)
    assert cache.verify(NAME, VERSION).verified


def _register_as_new_version(world, path, tmp_path):
    """Re-version ``path`` (model.json only; its files untouched) and register it; returns
    the server's ``invalid_bundle`` errors (and fails if it was accepted)."""
    new = _rezip(path, tmp_path / f"v-{uuid.uuid4().hex[:6]}.zip", lambda n, d: d,
                 rehash=False)
    with zipfile.ZipFile(new) as z:
        members = {i.filename: z.read(i) for i in z.infolist()}
    manifest = json.loads(members["model.json"])
    manifest["version"] = "0.1.1"
    members["model.json"] = json.dumps(manifest).encode()
    with zipfile.ZipFile(new, "w") as z:
        for n, d in members.items():
            z.writestr(n, d)
    file_id = _raw_upload(world.admin_key, world.url, new, new.name)
    status, body = world.admin.call("POST", "inference/models", expect=None, json={
        "name": NAME, "version": "0.1.1", "file_id": file_id})
    assert (status, _code(body)) == (400, "invalid_bundle"), body
    return body["extra"]["detail"]["errors"]


def test_7_deprecation_hides_the_model(world, bundle, cache):
    """**Step 6.** An admin deprecates the release (``PUT inference/models/...``, A). The
    module's list (B) no longer shows it unless "Show older models" is ticked; it is still
    downloadable for reproducing an old result, and it cannot be made current again."""
    from InferenceEngineLib import manifest as mf

    _, got = world.admin.call("PUT", f"inference/models/{NAME}/{VERSION}",
                              json={"status": "deprecated", "notes": "e2e: superseded"})
    assert got["status"] == "deprecated"
    client = _client(world, "mona")
    entries, _ = mf.parseList(client.models())
    assert [e.key for e in entries if e.deprecated] == [f"{NAME}@{VERSION}"]
    assert mf.visibleEntries(entries) == []
    assert [e.version for e in mf.visibleEntries(entries, showOlder=True)] == [VERSION]
    status, body = world.admin.call("PUT", f"inference/models/{NAME}/{VERSION}",
                                    expect=None, json={"status": "current"})
    assert (status, _code(body)) == (409, "release_immutable")
    status, _ = world.mona.call("GET", f"inference/models/{NAME}/{VERSION}/download",
                                expect=None, headers={"Range": "bytes=0-9"})
    assert status == 206
