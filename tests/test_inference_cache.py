"""Inference Engine (#446): the local model cache (``modelcache.py``) against the
fake server: resumable download, sha256 checks of the zip and of every file, and
the refusals that keep a bad or hostile bundle off disk."""

import json
import os
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
_MODULE = REPO / "slicer" / "InferenceEngine"
if str(_MODULE) not in sys.path:
    sys.path.insert(0, str(_MODULE))
_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))

from inference_fake import (  # noqa: E402
    FakeBundle,
    FakeInferenceServer,
    buildModelBundle,
    bundleBytes,
    sha256Bytes,
)
from InferenceEngineLib import manifest as mf  # noqa: E402
from InferenceEngineLib import modelcache  # noqa: E402
from InferenceEngineLib.client import InferenceClient, InferenceError  # noqa: E402
from InferenceEngineLib.modelcache import CacheError, ModelCache  # noqa: E402


@pytest.fixture
def server():
    with FakeInferenceServer() as srv:
        yield srv


@pytest.fixture
def client(server):
    c = InferenceClient(server.url)
    c.login("alice", "alice-pw")
    return c


def _entry(bundle):
    return mf.parseListEntry(bundle.listEntry())


def test_ensure_downloads_checks_and_unpacks(server, client, tmp_path):
    bundle = server.addModel(buildModelBundle(str(tmp_path / "b"), folds=[0, 1]))
    cache = ModelCache(str(tmp_path / "cache"))
    stages = []
    cached = cache.ensure(client, _entry(bundle), stage=stages.append)
    assert stages == ["Downloading", "Checking"]
    assert cache.isReady("tinymodel", "1.0.0")
    assert cached.path == cache.pathFor("tinymodel", "1.0.0")
    assert cached.modelFolder.endswith(os.path.join(
        "nnunet_results", "Dataset900_Tiny", "nnUNetTrainer__nnUNetPlans__3d_fullres"))
    for fold in ("fold_0", "fold_1"):
        assert os.path.isfile(os.path.join(cached.modelFolder, fold, "checkpoint_final.pth"))
    assert cached.sha256 == bundle.sha256
    assert cached.sizeBytes > 0
    # The zip is gone once unpacked; nothing is left in staging.
    assert not os.path.exists(cache.downloadPathFor("tinymodel", "1.0.0"))
    assert not [n for n in os.listdir(cache.root) if n.startswith(".staging")]


def test_folds_all_needs_fold_all(server, client, tmp_path):
    bundle = server.addModel(buildModelBundle(str(tmp_path / "b"), folds=["all"]))
    cached = ModelCache(str(tmp_path / "cache")).ensure(client, _entry(bundle))
    assert cached.manifest.folds == "all"
    assert os.path.isfile(os.path.join(cached.modelFolder, "fold_all", "checkpoint_final.pth"))


def test_a_ready_model_is_not_downloaded_again(server, client, tmp_path):
    bundle = server.addModel(buildModelBundle(str(tmp_path / "b")))
    cache = ModelCache(str(tmp_path / "cache"))
    cache.ensure(client, _entry(bundle))
    count = len(server.downloads)
    again = cache.ensure(None, _entry(bundle))  # no client needed
    assert again.key == "tinymodel@1.0.0"
    assert len(server.downloads) == count


def test_a_different_bundle_under_the_same_version_is_fetched_again(server, client,
                                                                     tmp_path):
    bundle = server.addModel(buildModelBundle(str(tmp_path / "b")))
    cache = ModelCache(str(tmp_path / "cache"))
    cache.ensure(client, _entry(bundle))
    row = bundle.listEntry()
    row["sha256"] = "f" * 64
    with pytest.raises(CacheError, match="checksum"):
        cache.ensure(client, mf.parseListEntry(row))
    assert not cache.isReady("tinymodel", "1.0.0")


def test_list_verify_and_delete(server, client, tmp_path):
    a = server.addModel(buildModelBundle(str(tmp_path / "a"), version="1.0.0"))
    b = server.addModel(buildModelBundle(str(tmp_path / "b"), version="1.1.0"))
    cache = ModelCache(str(tmp_path / "cache"))
    cache.ensure(client, _entry(a))
    cache.ensure(client, _entry(b))
    assert [c.key for c in cache.listCached()] == ["tinymodel@1.0.0", "tinymodel@1.1.0"]
    assert cache.verify("tinymodel", "1.0.0").key == "tinymodel@1.0.0"
    card = Path(cache.pathFor("tinymodel", "1.0.0")) / "MODEL_CARD.md"
    card.write_text("changed on disk")
    with pytest.raises(CacheError, match="MODEL_CARD.md"):
        cache.verify("tinymodel", "1.0.0")
    cache.delete("tinymodel", "1.0.0")
    assert [c.key for c in cache.listCached()] == ["tinymodel@1.1.0"]
    cache.delete("tinymodel", "1.1.0")
    assert cache.listCached() == []
    assert not os.path.exists(os.path.join(cache.root, "tinymodel"))


def test_an_interrupted_download_resumes(server, client, tmp_path):
    bundle = server.addModel(buildModelBundle(
        str(tmp_path / "b"), checkpointPadding=500 * 1024))
    cache = ModelCache(str(tmp_path / "cache"))
    server.cutNextDownloadAfter(300 * 1024)
    with pytest.raises(InferenceError):
        cache.ensure(client, _entry(bundle))
    assert cache.partialBytes("tinymodel", "1.0.0") > 0
    assert not cache.isReady("tinymodel", "1.0.0")
    cache.ensure(client, _entry(bundle))
    assert cache.isReady("tinymodel", "1.0.0")
    assert server.downloads[-1]["status"] == 206


def test_a_cancel_keeps_the_part(server, client, tmp_path):
    bundle = server.addModel(buildModelBundle(str(tmp_path / "b")))
    cache = ModelCache(str(tmp_path / "cache"))
    with pytest.raises(InferenceError) as info:
        cache.ensure(client, _entry(bundle), cancelled=lambda: True)
    assert info.value.code == "cancelled"
    assert not cache.isReady("tinymodel", "1.0.0")


def test_a_zip_that_differs_from_the_listed_sha256_is_refused_and_deleted(server, client,
                                                                          tmp_path):
    bundle = server.addModel(buildModelBundle(str(tmp_path / "b")))
    row = bundle.listEntry()
    row["sha256"] = "0" * 64
    cache = ModelCache(str(tmp_path / "cache"))
    with pytest.raises(CacheError, match="checksum"):
        cache.ensure(client, mf.parseListEntry(row))
    assert not os.path.exists(cache.downloadPathFor("tinymodel", "1.0.0"))
    assert not cache.isReady("tinymodel", "1.0.0")


def test_a_wrong_size_is_refused(server, client, tmp_path):
    bundle = server.addModel(buildModelBundle(str(tmp_path / "b")))
    row = bundle.listEntry()
    row["size_bytes"] = bundle.size + 1
    cache = ModelCache(str(tmp_path / "cache"))
    with pytest.raises(CacheError, match="bytes"):
        cache.ensure(client, mf.parseListEntry(row))


@pytest.mark.parametrize("kwargs,match", [
    ({"corruptFile": "MODEL_CARD.md"}, "does not match its checksum"),
    ({"omitFromZip": "MODEL_CARD.md"}, "missing"),
    ({"extraFiles": {"notes.txt": b"x"}, "listExtraFiles": False}, "does not list"),
    ({"extraFiles": {"run.py": b"import os"}, "listExtraFiles": False}, "program or script"),
    ({"extraFiles": {"lib/evil.so": b"\x7fELF"}, "listExtraFiles": False},
     "program or script"),
    ({"extraFiles": {"setup.sh": b"rm -rf /"}, "listExtraFiles": False}, "program or script"),
    ({"unsafeCheckpoint": True}, "could run code when loaded"),
])
def test_bad_bundles_are_refused(server, client, tmp_path, kwargs, match):
    bundle = server.addModel(buildModelBundle(str(tmp_path / "b"), **kwargs))
    cache = ModelCache(str(tmp_path / "cache"))
    with pytest.raises(CacheError, match=match):
        cache.ensure(client, _entry(bundle))
    assert not cache.isReady("tinymodel", "1.0.0")
    assert not [n for n in os.listdir(cache.root) if n.startswith(".staging")]


def _handMade(tmp_path, manifest, contents, name="hand.zip"):
    path = tmp_path / name
    path.write_bytes(bundleBytes(manifest, contents))
    return str(path)


def test_zip_slip_is_refused(tmp_path):
    manifest = dict(buildModelBundle(str(tmp_path / "b")).manifest)
    path = _handMade(tmp_path, manifest, {"../escape.txt": b"x"})
    with pytest.raises(CacheError, match="unsafe"):
        ModelCache(str(tmp_path / "cache")).installZip(path)
    assert not (tmp_path / "escape.txt").exists()


def test_the_unpack_limit_follows_the_zips_size():
    """#451 security review: a bomb is capped at a few times its zip's size, not 64 GiB."""
    limit = modelcache.unpackLimit
    assert limit(None) == modelcache.MAX_UNPACKED_BYTES
    assert limit(1000) == modelcache.MIN_UNPACK_ALLOWANCE
    assert limit(1024 ** 3) == 4 * 1024 ** 3
    assert limit(100 * 1024 ** 3) == modelcache.MAX_UNPACKED_BYTES


def test_a_bundle_that_unpacks_far_past_its_zip_size_is_refused(tmp_path, monkeypatch):
    bundle = buildModelBundle(str(tmp_path / "b"))
    monkeypatch.setattr(modelcache, "MIN_UNPACK_ALLOWANCE", 1)
    monkeypatch.setattr(modelcache, "MAX_UNPACK_RATIO", 0.5)
    with pytest.raises(CacheError, match="too large"):
        ModelCache(str(tmp_path / "cache")).installZip(bundle.zipPath)
    monkeypatch.undo()
    assert ModelCache(str(tmp_path / "cache2")).installZip(bundle.zipPath).verified


def test_a_symlink_entry_is_refused(tmp_path):
    bundle = buildModelBundle(str(tmp_path / "b"))
    with zipfile.ZipFile(bundle.zipPath, "a") as zf:
        info = zipfile.ZipInfo("link")
        info.external_attr = (0o120777 << 16)
        zf.writestr(info, "/etc/passwd")
    with pytest.raises(CacheError, match="link"):
        ModelCache(str(tmp_path / "cache")).installZip(bundle.zipPath)


def test_a_bundle_without_a_checkpoint_for_a_listed_fold_is_refused(tmp_path):
    bundle = buildModelBundle(str(tmp_path / "b"), folds=[0])
    manifest = dict(bundle.manifest)
    manifest["folds"] = [0, 1]
    with zipfile.ZipFile(bundle.zipPath) as zf:
        contents = {n: zf.read(n) for n in zf.namelist() if n != "model.json"}
    path = _handMade(tmp_path, manifest, contents)
    with pytest.raises(CacheError, match="fold_1"):
        ModelCache(str(tmp_path / "cache")).installZip(path)


def test_a_bundle_whose_manifest_names_another_model_is_refused(server, client, tmp_path):
    real = buildModelBundle(str(tmp_path / "b"), name="othermodel")
    fake = FakeBundle(real.zipPath, dict(real.manifest, name="tinymodel"))
    server.addModel(fake)
    with pytest.raises(CacheError, match="othermodel"):
        ModelCache(str(tmp_path / "cache")).ensure(client, _entry(fake))


def test_not_a_zip_and_no_manifest(tmp_path):
    junk = tmp_path / "junk.zip"
    junk.write_bytes(b"not a zip")
    cache = ModelCache(str(tmp_path / "cache"))
    with pytest.raises(CacheError, match="not a valid zip"):
        cache.installZip(str(junk))
    empty = tmp_path / "empty.zip"
    with zipfile.ZipFile(str(empty), "w") as zf:
        zf.writestr("MODEL_CARD.md", "x")
    with pytest.raises(CacheError, match="model.json"):
        cache.installZip(str(empty))


def test_a_damaged_cache_entry_is_skipped_by_the_list(server, client, tmp_path):
    bundle = server.addModel(buildModelBundle(str(tmp_path / "b")))
    cache = ModelCache(str(tmp_path / "cache"))
    cache.ensure(client, _entry(bundle))
    Path(cache.pathFor("tinymodel", "1.0.0"), "model.json").write_text("{")
    assert cache.listCached() == []
    with pytest.raises(CacheError, match="damaged"):
        cache.load("tinymodel", "1.0.0")


def test_unsafe_names_never_become_paths(tmp_path):
    cache = ModelCache(str(tmp_path / "cache"))
    for name, version in (("../x", "1.0.0"), ("ok", "../1"), ("ok", "1/2"), ("", "1")):
        with pytest.raises(CacheError):
            cache.pathFor(name, version)


def test_without_a_client_nothing_is_downloaded(tmp_path):
    bundle = buildModelBundle(str(tmp_path / "b"))
    with pytest.raises(CacheError, match="Log in"):
        ModelCache(str(tmp_path / "cache")).ensure(None, _entry(bundle))


def test_the_ready_marker_records_what_was_checked(server, client, tmp_path):
    bundle = server.addModel(buildModelBundle(str(tmp_path / "b")))
    cache = ModelCache(str(tmp_path / "cache"))
    cached = cache.ensure(client, _entry(bundle))
    marker = json.loads(Path(cached.path, modelcache.READY_MARKER).read_text())
    assert marker["sha256"] == bundle.sha256
    assert marker["files"] == len(bundle.manifest["files"])


def test_default_root():
    assert modelcache.defaultRoot("/c").replace("\\", "/") == "/c/InferenceEngine/models"
    assert modelcache.defaultRoot().endswith(os.path.join("InferenceEngine", "models"))


def test_the_fake_bundle_hashes_are_right(tmp_path):
    bundle = buildModelBundle(str(tmp_path / "b"))
    with zipfile.ZipFile(bundle.zipPath) as zf:
        for path, digest in bundle.manifest["files"].items():
            assert sha256Bytes(zf.read(path)) == digest
        assert set(zf.namelist()) == set(bundle.manifest["files"]) | {"model.json"}
    # The settled #444 shapes: colours [r, g, b] 0..255, folds a list.
    assert all(isinstance(c, list) and all(isinstance(v, int) for v in c)
               for c in bundle.manifest["colors"].values())
    assert bundle.manifest["folds"] == [0]


def test_a_zip_the_server_lists_no_sha256_for_is_refused(server, client, tmp_path):
    bundle = server.addModel(buildModelBundle(str(tmp_path / "b")))
    row = bundle.listEntry()
    row["sha256"] = ""
    cache = ModelCache(str(tmp_path / "cache"))
    with pytest.raises(CacheError, match="did not list a checksum"):
        cache.ensure(client, mf.parseListEntry(row))
    assert not cache.isReady("tinymodel", "1.0.0")


def test_verify_finds_one_changed_byte_in_a_cached_checkpoint(server, client, tmp_path):
    """Blocker 1 on #451: the hashes are checked again on every run, not only at unpack."""
    bundle = server.addModel(buildModelBundle(str(tmp_path / "b")))
    cache = ModelCache(str(tmp_path / "cache"))
    cached = cache.ensure(client, _entry(bundle))
    assert cache.verify("tinymodel", "1.0.0").path == cached.path
    rel = cached.manifest.checkpointRelPaths[0]
    path = os.path.join(cached.path, *rel.split("/"))
    data = bytearray(open(path, "rb").read())
    data[len(data) // 2] ^= 0x01
    open(path, "wb").write(bytes(data))
    with pytest.raises(CacheError, match="does not match its checksum"):
        cache.verify("tinymodel", "1.0.0")


def test_verify_refuses_a_file_added_to_the_model_folder(server, client, tmp_path):
    bundle = server.addModel(buildModelBundle(str(tmp_path / "b")))
    cache = ModelCache(str(tmp_path / "cache"))
    cached = cache.ensure(client, _entry(bundle))
    open(os.path.join(cached.modelFolder, "fold_0", "extra.pth"), "wb").write(b"x")
    with pytest.raises(CacheError, match="does not list"):
        cache.verify("tinymodel", "1.0.0")
