"""The Inference Engine updater (#446): ``inference-v`` releases, the
``InferenceEngine-<v>-Slicer-<x.y>.zip`` archive, and the same safety rules as
SegQueue14's updater (never a checkout, validate first, back up then swap,
delete nothing). No network: GitHub is a fake session.
"""

import ast
import json
import os
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
MODULE_DIR = REPO / "slicer" / "InferenceEngine"
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))

from InferenceEngineLib import updater  # noqa: E402

SLICER = "5.8"
PREFIX = "InferenceEngine/lib/Slicer-5.8/qt-scripted-modules/"


def _asset(name, url=True, size=None):
    asset = {"name": name}
    if url:
        asset["browser_download_url"] = updater.DOWNLOAD_URL_PREFIX + "inference-v0/" + name
    if size is not None:
        asset["size"] = size
    return asset


def _release(version, assets=None, tag=None, **extra):
    release = {"tag_name": tag or "inference-v" + version, "name": "Inference Engine " + version,
               "assets": assets if assets is not None else [
                   _asset("InferenceEngine-{}-Slicer-5.8.zip".format(version)),
                   _asset("InferenceEngine-{}-Slicer-5.8-macOS.zip".format(version))]}
    release.update(extra)
    return release


# ------------------------------------------------------------ release logic

def test_versions_parse_with_and_without_the_tag_prefix():
    assert updater.parseVersion("inference-v0.1.0") == ((0, 1, 0), "")
    assert updater.parseVersion("v1.2") == ((1, 2), "")
    assert updater.parseVersion("0.1.0-rc1") == ((0, 1, 0), "-rc1")
    assert updater.parseVersion("segqueue-v0.1.0") is None
    assert updater.parseVersion("") is None
    assert updater.parseVersion(None) is None


def test_newer_is_strict_and_unparseable_is_never_newer():
    assert updater.isNewer("inference-v0.1.1", "0.1.0")
    assert updater.isNewer("0.10.0", "0.9.9")
    assert not updater.isNewer("0.1.0", "0.1")
    assert not updater.isNewer("0.1.0", "0.1.0")
    assert not updater.isNewer("garbage", "0.1.0")
    assert not updater.isNewer("0.2.0", "garbage")


def test_only_inference_tags_are_offered():
    releases = [
        # A newer SegQueue release carrying a (hypothetical) InferenceEngine-named zip.
        _release("9.0.0", tag="segqueue-v9.0.0"),
        _release("8.0.0", tag="janusm-read-v8.0.0"),
        _release("0.2.0"),
    ]
    chosen = updater.checkForUpdate("0.1.0", SLICER, session=_Session(200, releases))
    assert chosen["tag_name"] == "inference-v0.2.0"


def test_the_newest_by_version_not_by_order():
    releases = [_release("0.3.0"), _release("0.10.0"), _release("0.9.0")]
    assert updater.selectLatest(releases, SLICER)["tag_name"] == "inference-v0.10.0"


def test_drafts_prereleases_and_releases_without_an_archive_are_skipped():
    releases = [
        _release("0.5.0", draft=True),
        _release("0.4.0", prerelease=True),
        _release("0.3.0", assets=[_asset("InferenceEngine-0.3.0-Slicer-5.8-macOS.zip")]),
        _release("0.2.5", assets=[_asset("InferenceEngine-0.2.5-Slicer-5.8.zip", url=False)]),
        _release("0.2.0"),
    ]
    assert updater.selectLatest(releases, SLICER)["tag_name"] == "inference-v0.2.0"
    assert updater.selectLatest(releases, SLICER, allowPrerelease=True)["tag_name"] \
        == "inference-v0.4.0"


def test_the_update_button_takes_the_cross_platform_archive_never_the_macos_one():
    release = _release("0.2.0", assets=[
        _asset("InferenceEngine-0.2.0-Slicer-5.8-macOS.zip"),
        _asset("InferenceEngine-0.2.0-Slicer-5.8.zip")])
    assert updater.assetFor(release, SLICER)["name"] == "InferenceEngine-0.2.0-Slicer-5.8.zip"
    assert updater.ASSET_PATTERN.match("InferenceEngine-0.2.0-Slicer-5.8-macOS.zip") is None
    assert updater.MACOS_ASSET_PATTERN.match("InferenceEngine-0.2.0-Slicer-5.8-macOS.zip")
    assert updater.ASSET_PATTERN.match("SegQueue-0.2.0-Slicer-5.8.zip") is None


def test_archives_for_another_slicer_are_not_offered():
    release = _release("0.2.0", assets=[_asset("InferenceEngine-0.2.0-Slicer-5.10.zip")])
    assert updater.assetFor(release, SLICER) is None
    assert updater.assetFor(release, "5.10") is not None


def test_no_update_when_current():
    assert updater.updateAvailable([_release("0.1.0")], "0.1.0", SLICER) is None
    assert updater.updateAvailable([], "0.1.0", SLICER) is None


def test_describe_has_no_em_dash():
    text = updater.describe(_release("0.2.0"))
    assert text == "0.2.0 - Inference Engine 0.2.0"
    assert "\u2014" not in text


# ---------------------------------------------------------------- discovery

class _Response:
    def __init__(self, status, payload=None, chunks=None, badJson=False):
        self.status_code = status
        self._payload = payload
        self._chunks = chunks or []
        self._badJson = badJson

    def json(self):
        if self._badJson:
            raise ValueError("no")
        return self._payload

    def iter_content(self, chunk_size=None):
        for chunk in self._chunks:
            if isinstance(chunk, Exception):
                raise chunk
            yield chunk


class _Session:
    def __init__(self, status=200, payload=None, chunks=None, badJson=False, raises=None):
        self.response = _Response(status, payload, chunks, badJson)
        self.raises = raises
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.raises is not None:
            raise self.raises
        return self.response


def test_check_asks_the_repository_releases_with_a_short_timeout():
    session = _Session(200, [])
    assert updater.checkForUpdate("0.1.0", SLICER, session=session) is None
    url, kwargs = session.calls[0]
    assert url == "https://api.github.com/repos/christianGRogers/Asclepius/releases"
    assert kwargs["timeout"] == updater.CHECK_TIMEOUT
    assert kwargs["params"]["per_page"] >= 20


@pytest.mark.parametrize("session, text", [
    (_Session(403), "rate-limiting"),
    (_Session(500), "HTTP 500"),
    (_Session(200, badJson=True), "not JSON"),
    (_Session(200, {"message": "x"}), "not a release list"),
    (_Session(raises=OSError("offline")), "Could not reach GitHub"),
])
def test_check_failures_are_update_errors(session, text):
    with pytest.raises(updater.UpdateError, match=text):
        updater.checkForUpdate("0.1.0", SLICER, session=session)


# ----------------------------------------------------------------- download

def test_download_writes_through_part_and_reports_progress(tmp_path):
    seen = []
    dest = tmp_path / "u.zip"
    count = updater.downloadAsset(_asset("x.zip", size=6), str(dest),
                                  session=_Session(200, chunks=[b"abc", b"", b"def"]),
                                  progress=lambda done, total: seen.append((done, total)))
    assert count == 6 and dest.read_bytes() == b"abcdef"
    assert seen == [(3, 6), (6, 6)]
    assert not (tmp_path / "u.zip.part").exists()


def test_a_short_download_is_discarded(tmp_path):
    dest = tmp_path / "u.zip"
    with pytest.raises(updater.UpdateError, match="stopped early"):
        updater.downloadAsset(_asset("x.zip", size=10), str(dest),
                              session=_Session(200, chunks=[b"abc"]))
    assert not dest.exists() and not (tmp_path / "u.zip.part").exists()


def test_a_broken_connection_leaves_nothing(tmp_path):
    dest = tmp_path / "u.zip"
    with pytest.raises(updater.UpdateError, match="failed"):
        updater.downloadAsset(_asset("x.zip"), str(dest),
                              session=_Session(200, chunks=[b"abc", OSError("reset")]))
    assert not dest.exists() and not (tmp_path / "u.zip.part").exists()


def test_download_refuses_oversize_and_missing_urls(tmp_path):
    with pytest.raises(updater.UpdateError, match="implausibly large"):
        updater.downloadAsset(_asset("x.zip", size=updater.MAX_ARCHIVE_BYTES + 1),
                              str(tmp_path / "u.zip"), session=_Session(200))
    with pytest.raises(updater.UpdateError, match="no downloadable"):
        updater.downloadAsset(_asset("x.zip", url=False), str(tmp_path / "u.zip"))
    with pytest.raises(updater.UpdateError, match="HTTP 404"):
        updater.downloadAsset(_asset("x.zip"), str(tmp_path / "u.zip"), session=_Session(404))


# ------------------------------------------------------------------ install

def _zip(path, files):
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return str(path)


def _goodZip(path, version="0.2.0"):
    return _zip(path, {
        PREFIX + "InferenceEngine.py": '__version__ = "{}"\n'.format(version),
        PREFIX + "InferenceEngineLib/__init__.py": "",
        PREFIX + "InferenceEngineLib/updater.py": "# new\n",
        "InferenceEngine/share/Slicer-5.8/InferenceEngine.s4ext": "scm git\n",
    })


@pytest.fixture
def installed(tmp_path):
    """An installed module: <Extensions-33241>/InferenceEngine/lib/Slicer-5.8/qt-scripted-..."""
    scripted = tmp_path / "Extensions-33241" / PREFIX.rstrip("/")
    (scripted / "InferenceEngineLib").mkdir(parents=True)
    (scripted / "InferenceEngine.py").write_text('__version__ = "0.1.0"\n')
    (scripted / "InferenceEngineLib" / "updater.py").write_text("# old\n")
    (scripted / "InferenceEngineLib" / "retired.py").write_text("# only in 0.1.0\n")
    return scripted


def test_layout_helpers(installed, tmp_path):
    scripted, root = updater.moduleRoots(str(installed))
    assert root == str(tmp_path / "Extensions-33241" / "InferenceEngine")
    assert updater.packagedSlicerVersion(str(installed)) == "5.8"
    assert updater.moduleRoots(str(tmp_path))[1] is None
    assert updater.packagedSlicerVersion(str(tmp_path)) is None


def test_can_install_into_an_installed_module(installed):
    assert updater.canInstall(str(installed)) == (True, "")


def test_never_installs_over_a_checkout():
    ok, reason = updater.canInstall(str(MODULE_DIR))
    assert not ok and "git pull" in reason


def test_refuses_a_folder_that_is_not_an_install(tmp_path):
    ok, reason = updater.canInstall(str(tmp_path / "loose"))
    assert not ok and "InferenceEngine/lib/Slicer-5.8/qt-scripted-modules" in reason


def test_inspect_accepts_a_release_archive(tmp_path):
    members = updater.inspectArchive(_goodZip(tmp_path / "a.zip"), SLICER)
    assert PREFIX + "InferenceEngine.py" in members
    assert all(m.startswith(PREFIX) for m in members)


@pytest.mark.parametrize("files, text", [
    # A SegQueue archive is not this module.
    ({"SegQueue/lib/Slicer-5.8/qt-scripted-modules/SegQueue14.py": "x"},
     "does not contain the Inference Engine module"),
    # The macOS layout is for Install from file, not for the update button.
    ({"InferenceEngine/Slicer.app/Contents/Extensions-33241/" + PREFIX + "InferenceEngine.py": "x"},
     "does not contain"),
    ({PREFIX + "InferenceEngine.py": "x", PREFIX + "../../../../evil.py": "x"}, "unsafe path"),
    ({"/abs/InferenceEngine.py": "x"}, "unsafe path"),
])
def test_inspect_refuses_what_is_not_this_module(tmp_path, files, text):
    with pytest.raises(updater.UpdateError, match=text):
        updater.inspectArchive(_zip(tmp_path / "bad.zip", files), SLICER)


def test_inspect_refuses_a_non_zip(tmp_path):
    path = tmp_path / "x.zip"
    path.write_bytes(b"not a zip")
    with pytest.raises(updater.UpdateError, match="not a valid archive"):
        updater.inspectArchive(str(path), SLICER)


def test_install_backs_up_overwrites_and_deletes_nothing(installed, tmp_path):
    backup = updater.installArchive(_goodZip(tmp_path / "a.zip"), str(installed), SLICER,
                                    backupRoot=str(tmp_path / "backup"))
    assert (installed / "InferenceEngine.py").read_text() == '__version__ = "0.2.0"\n'
    assert (installed / "InferenceEngineLib" / "updater.py").read_text() == "# new\n"
    assert (installed / "InferenceEngineLib" / "retired.py").exists()
    assert Path(backup, "InferenceEngine.py").read_text() == '__version__ = "0.1.0"\n'
    assert Path(backup, "InferenceEngineLib", "updater.py").read_text() == "# old\n"


def test_install_validates_before_touching_anything(installed, tmp_path):
    bad = _zip(tmp_path / "bad.zip", {PREFIX + "Other.py": "x"})
    with pytest.raises(updater.UpdateError):
        updater.installArchive(bad, str(installed), SLICER, backupRoot=str(tmp_path / "b"))
    assert (installed / "InferenceEngine.py").read_text() == '__version__ = "0.1.0"\n'
    assert not (tmp_path / "b").exists()


def test_a_failed_swap_puts_the_old_version_back(installed, tmp_path, monkeypatch):
    real = updater._copyOver
    calls = []

    def flaky(source, target):
        calls.append(target)
        if len(calls) == 2:
            # Half the new version lands, then the disk fails.
            Path(target, "InferenceEngine.py").write_text("half\n")
            raise OSError("disk full")
        return real(source, target)

    monkeypatch.setattr(updater, "_copyOver", flaky)
    with pytest.raises(updater.UpdateError, match="put back"):
        updater.installArchive(_goodZip(tmp_path / "a.zip"), str(installed), SLICER,
                               backupRoot=str(tmp_path / "backup"))
    assert (installed / "InferenceEngine.py").read_text() == '__version__ = "0.1.0"\n'


# -------------------------------------------------------------------- cache

def test_cache_parsing_and_freshness():
    assert updater.readCache(None) == {}
    assert updater.readCache("not json") == {}
    assert updater.readCache("[1]") == {}
    cache = updater.readCache(json.dumps({"checkedAt": 1000.0, "version": "0.2.0"}))
    assert cache["version"] == "0.2.0"
    assert updater.cacheIsFresh(cache, 3600, now=1000.0 + 60)
    assert not updater.cacheIsFresh(cache, 3600, now=1000.0 + 7200)
    assert not updater.cacheIsFresh(cache, 3600, now=1000.0 - 60)  # clock went back
    assert not updater.cacheIsFresh({}, 3600, now=1000.0)
    assert not updater.cacheIsFresh({"checkedAt": "x"}, 3600, now=1000.0)


# ------------------------------------------------------------- portability

def test_updater_is_python39_clean_and_has_no_em_dash():
    path = MODULE_DIR / "InferenceEngineLib" / "updater.py"
    text = path.read_text(encoding="utf-8")
    ast.parse(text, feature_version=(3, 9))
    assert "\u2014" not in text and "\u2013" not in text


def test_updater_imports_without_requests_until_it_needs_it():
    import subprocess

    # By path, so the package's __init__ (which may import the client) stays out of it.
    path = str(MODULE_DIR / "InferenceEngineLib" / "updater.py")
    code = ("import sys, importlib.util as u; sys.modules['requests'] = None; "
            "s = u.spec_from_file_location('upd', %r); m = u.module_from_spec(s); "
            "s.loader.exec_module(m); print(m.TAG_PREFIX)" % path)
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "inference-v"


def test_download_refuses_a_url_outside_this_repositorys_releases(tmp_path):
    for url in ("https://github.com/someone/else/releases/download/x/x.zip",
                "https://example.invalid/x.zip",
                "http://github.com/christianGRogers/Asclepius/releases/download/x/x.zip"):
        asset = {"name": "x.zip", "browser_download_url": url}
        with pytest.raises(updater.UpdateError, match="not one of this project"):
            updater.downloadAsset(asset, str(tmp_path / "u.zip"), session=_Session(200))
        assert not (tmp_path / "u.zip.part").exists()
