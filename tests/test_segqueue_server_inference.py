"""The Inference Engine plugin (``server/girder_inference``, D66, #445) against a real
Girder and MongoDB.

Marked ``needs_mongo`` and skipped without one, like the other server tests, and run
after ``test_segqueue_server.py`` in one pytest process (Girder binds one scratch
database). Run with::

    SEGQUEUE_TEST_MONGO=mongodb://localhost:27099 pytest tests/test_segqueue_server_inference.py

Covers: who may call what (403 ``not_an_inference_user`` / ``not_an_inference_admin``),
the groups and the admin-only ``Models`` collection, registering a small fake bundle,
a tampered sha256 and a duplicate refused, a download streamed and logged, deprecation
(one-way), the module version settings, and SegQueue14's documents untouched.
"""

import hashlib
import io
import json
import os
import sys
import uuid
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
for extra in (REPO / "src", REPO / "server", REPO / "tests"):
    if str(extra) not in sys.path:
        sys.path.append(str(extra))

import inference_synth as synth  # noqa: E402

pytestmark = pytest.mark.needs_mongo

MONGO_ENV = "SEGQUEUE_TEST_MONGO"


@pytest.fixture(scope="module")
def girder_db(tmp_path_factory):
    uri = os.environ.get(MONGO_ENV)
    if not uri:
        pytest.skip(f"set {MONGO_ENV} to a MongoDB URI to run the server tests")
    try:
        import pymongo

        client = pymongo.MongoClient(uri, serverSelectionTimeoutMS=3000)
        client.server_info()
    except ImportError:
        pytest.skip("pymongo is not installed in this environment")
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"no MongoDB at {uri}: {exc}")
    created = None
    if "girder.models" not in sys.modules:
        created = f"segqueue_test_inference_{uuid.uuid4().hex[:8]}"
        os.environ["GIRDER_MONGO_URI"] = f"{uri.rstrip('/')}/{created}"
    pytest.importorskip("girder")
    try:
        from girder_inference.models import InferenceModel
    except ImportError as exc:
        pytest.skip(f"girder-inference cannot be imported: {exc}")
    bound = InferenceModel().collection.database.name
    if not bound.startswith(("segqueue14_test_", "segqueue_test_")):
        pytest.fail(f"girder is bound to {bound!r}, which is not a scratch test database")
    from girder.models.assetstore import Assetstore

    os.environ.setdefault("GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES", "16")
    if Assetstore().findOne() is None:
        Assetstore().createFilesystemAssetstore(
            name="test", root=str(tmp_path_factory.mktemp("assetstore")))
    yield bound
    if created:
        client.drop_database(created)


def _as(user):
    from girder.api.rest import setCurrentUser

    setCurrentUser(user)


def _refusal(fn, *args, **kwargs):
    from girder.exceptions import RestException

    with pytest.raises(RestException) as info:
        fn(*args, **kwargs)
    return info.value


def _code(exc):
    return (exc.extra or {}).get("code")


def _api():
    from girder_inference.rest import InferenceResource

    return InferenceResource()


def _body(obj):
    return json.dumps(obj)


@pytest.fixture(scope="module")
def world(girder_db):
    from girder.models.collection import Collection
    from girder.models.file import File
    from girder.models.folder import Folder
    from girder.models.group import Group
    from girder.models.item import Item
    from girder.models.setting import Setting
    from girder.models.user import User
    from girder_inference import utils
    from girder_inference.models import InferenceDownload, InferenceModel

    for model in (InferenceModel, InferenceDownload, User, Group, Collection, Folder,
                  Item, File):
        model().collection.delete_many({})
    Setting().collection.delete_many({"key": {"$regex": "^inference\\."}})

    admin = User().createUser("admin", "password1", "A", "Dmin", "admin@example.org",
                              admin=True)
    people = {login: User().createUser(login, "password1", login, "X", f"{login}@example.org")
              for login in ("mona", "otto")}
    made = utils.ensureGroups(admin)
    assert made == ["inference-users"]
    assert utils.ensureGroups(admin) == []           # idempotent
    root = utils.rootCollection(admin)
    assert utils.rootCollection(admin)["_id"] == root["_id"]
    uploads = Folder().createFolder(admin, "uploads", parentType="user", creator=admin,
                                    public=False)

    class World:
        pass

    w = World()
    w.admin, w.people, w.root, w.uploads = admin, people, root, uploads
    return w


def _upload(world, data, name="janus0-1.0.0.zip"):
    from girder.models.upload import Upload

    return Upload().uploadFromFile(io.BytesIO(data), size=len(data), name=name,
                                   parentType="folder", parent=world.uploads,
                                   user=world.admin)


def _reload(user):
    from girder.models.user import User

    return User().load(user["_id"], force=True)


def test_models_collection_is_admin_only(world):
    from girder.constants import AccessType
    from girder.models.collection import Collection

    root = Collection().load(world.root["_id"], force=True)
    assert root["public"] is False
    assert root["access"]["groups"] == []
    assert not Collection().hasAccess(root, world.people["mona"], AccessType.READ)


def test_outsiders_are_refused_on_every_route(world):
    api = _api()
    _as(world.people["otto"])
    for fn, kwargs in (
        (api.getProject, {}),
        (api.listModels, {}),
        (api.download, {"name": "janus0", "version": "1.0.0"}),
        (api.register, {"body": _body({"name": "a", "version": "1.0.0", "file_id": "x"})}),
        (api.update, {"name": "a", "version": "1.0.0", "body": _body({"notes": "x"})}),
        (api.setUser, {"body": _body({"login": "otto"})}),
    ):
        exc = _refusal(fn, **kwargs)
        assert exc.code == 403, fn
        assert _code(exc) == "not_an_inference_user", fn


def test_admin_adds_a_model_user_who_cannot_administer(world):
    api = _api()
    _as(world.admin)
    got = api.setUser(body=_body({"login": "mona", "member": True}))
    assert got["member"] is True and got["group"] == "inference-users"
    assert _code(_refusal(api.setUser, body=_body({"login": "nobody"}))) == "no_such_user"
    mona = _reload(world.people["mona"])
    _as(mona)
    assert api.getProject()["protocol"] == 1
    assert api.listModels() == []
    exc = _refusal(api.setUser, body=_body({"login": "otto"}))
    assert exc.code == 403 and _code(exc) == "not_an_inference_admin"
    exc = _refusal(api.register, body=_body({"name": "a", "version": "1.0.0",
                                              "file_id": "x"}))
    assert _code(exc) == "not_an_inference_admin"


def test_project_reports_the_module_version_settings(world):
    from girder.exceptions import ValidationException
    from girder.models.setting import Setting

    api = _api()
    _as(world.admin)
    project = api.getProject()
    assert project["module"] == {"min_version": None, "latest_version": None}
    assert project["server_version"]
    Setting().set("inference.module_min_version", "0.1.0")
    Setting().set("inference.module_latest_version", "0.2.0")
    assert api.getProject()["module"] == {"min_version": "0.1.0", "latest_version": "0.2.0"}
    with pytest.raises(ValidationException):
        Setting().set("inference.module_latest_version", "latest")


def test_tampered_bundle_is_refused_and_nothing_is_stored(world):
    from girder_inference.models import InferenceModel

    api = _api()
    _as(world.admin)
    f = _upload(world, synth.bundle(tamper="MODEL_CARD.md"), "tampered.zip")
    exc = _refusal(api.register, body=_body({"name": "janus0", "version": "1.0.0",
                                              "file_id": str(f["_id"])}))
    assert exc.code == 400 and _code(exc) == "invalid_bundle"
    assert any("sha256" in e for e in exc.extra["detail"]["errors"])
    assert InferenceModel().find_release("janus0", "1.0.0") is None

    code = _upload(world, synth.bundle(extra={"run.py": b"print(1)"}), "code.zip")
    exc = _refusal(api.register, body=_body({"name": "janus0", "version": "1.0.0",
                                              "file_id": str(code["_id"])}))
    assert _code(exc) == "invalid_bundle"

    wrong = _upload(world, synth.bundle(), "wrong.zip")
    exc = _refusal(api.register, body=_body({"name": "janus0", "version": "9.9.9",
                                              "file_id": str(wrong["_id"])}))
    assert _code(exc) == "invalid_bundle"
    assert InferenceModel().collection.count_documents({}) == 0


def test_register_list_download_and_deprecate(world):
    from girder.models.folder import Folder
    from girder.models.item import Item
    from girder_inference.models import InferenceDownload, InferenceModel

    api = _api()
    _as(world.admin)
    data = synth.bundle()
    f = _upload(world, data)
    got = api.register(body=_body({"name": "janus0", "version": "1.0.0",
                                   "file_id": str(f["_id"])}))
    assert got["status"] == "current"
    assert got["sha256"] == hashlib.sha256(data).hexdigest()
    assert got["size_bytes"] == len(data)
    assert got["file_id"] == str(f["_id"])
    assert got["labels"] == {"1": "LM", "2": "LAD"}

    # Stored at Models/janus0/1.0.0/<bundle>.zip.
    item = Item().load(f["itemId"], force=True)
    version = Folder().load(item["folderId"], force=True)
    model = Folder().load(version["parentId"], force=True)
    assert (version["name"], model["name"]) == ("1.0.0", "janus0")
    assert model["parentCollection"] == "collection" and model["parentId"] == world.root["_id"]
    assert item["baseParentId"] == world.root["_id"]

    # A duplicate name@version is refused, from another upload of the same bundle too.
    again = _upload(world, data, "again.zip")
    exc = _refusal(api.register, body=_body({"name": "janus0", "version": "1.0.0",
                                              "file_id": str(again["_id"])}))
    assert exc.code == 409 and _code(exc) == "duplicate_release"
    assert exc.extra["detail"]["existing"]["sha256"] == hashlib.sha256(data).hexdigest()

    # A second, newer release lists first.
    m2 = synth.manifest(version="1.1.0", released_at="2026-12-24")
    f2 = _upload(world, synth.bundle(m2), "janus0-1.1.0.zip")
    api.register(body=_body({"name": "janus0", "version": "1.1.0",
                             "file_id": str(f2["_id"])}))

    mona = _reload(world.people["mona"])
    _as(mona)
    listed = api.listModels()
    assert [(m["name"], m["version"]) for m in listed] == [("janus0", "1.1.0"),
                                                          ("janus0", "1.0.0")]
    assert all(m["status"] == "current" for m in listed)

    # Download: the bundle's bytes, and one log row with no IP.
    stream = api.download(name="janus0", version="1.0.0")
    assert b"".join(stream()) == data
    rows = list(InferenceDownload().find({}))
    assert len(rows) == 1
    row = rows[0]
    assert (row["user"], row["model"], row["version"]) == (mona["_id"], "janus0", "1.0.0")
    assert row["at"] is not None
    assert (row["offset"], row["end"]) == (0, len(data))
    # #444 (PM decision 4): exactly these, nothing else (no login, no IP).
    assert set(row) == {"_id", "user", "model", "version", "at", "offset", "end"}
    assert _code(_refusal(api.download, name="janus0", version="7.0.0")) == "no_such_model"

    # A resumed download (Range: bytes=N-) gets the rest, a 206 range, and a second row
    # with its offset: every request is logged (#450 blocking item 2).
    import cherrypy

    def ranged(header):
        cherrypy.request.headers["Range"] = header
        try:
            body = b"".join(api.download(name="janus0", version="1.0.0")())
            return body, cherrypy.response.headers.get("Content-Range")
        finally:
            del cherrypy.request.headers["Range"]
            cherrypy.response.headers.pop("Content-Range", None)

    tail, content_range = ranged("bytes=100-")
    assert content_range == f"bytes 100-{len(data) - 1}/{len(data)}"
    assert tail == data[100:]
    assert InferenceDownload().collection.count_documents({}) == 2
    last = InferenceDownload().findOne({}, sort=[("_id", -1)])
    assert (last["offset"], last["end"]) == (100, len(data))

    # bytes=1- (everything but the zip's first byte) is logged too, as is a closed range.
    assert ranged("bytes=1-")[0] == data[1:]
    assert ranged("bytes=10-19")[0] == data[10:20]
    rows = list(InferenceDownload().find({}, sort=[("_id", 1)]))
    assert [(r["offset"], r["end"]) for r in rows] == [
        (0, len(data)), (100, len(data)), (1, len(data)), (10, 20)]
    assert all(r["user"] == mona["_id"] for r in rows)

    # Deprecate: notes allowed, status one way, nothing else changes.
    _as(world.admin)
    got = api.update(name="janus0", version="1.0.0",
                     body=_body({"status": "deprecated", "notes": "superseded by 1.1.0"}))
    assert got["status"] == "deprecated" and got["notes"] == "superseded by 1.1.0"
    exc = _refusal(api.update, name="janus0", version="1.0.0",
                   body=_body({"status": "current"}))
    assert exc.code == 409 and _code(exc) == "release_immutable"
    exc = _refusal(api.update, name="janus0", version="1.0.0",
                   body=_body({"sha256": "0" * 64}))
    assert _code(exc) == "release_immutable"
    got = api.update(name="janus0", version="1.0.0", body=_body({"notes": "use 1.1.0"}))
    assert got["status"] == "deprecated" and got["notes"] == "use 1.1.0"
    doc = InferenceModel().find_release("janus0", "1.0.0")
    assert doc["sha256"] == hashlib.sha256(data).hexdigest()

    _as(mona)
    statuses = {m["version"]: m["status"] for m in api.listModels()}
    assert statuses == {"1.1.0": "current", "1.0.0": "deprecated"}
    # A deprecated release can still be downloaded (reproducing an old result).
    assert b"".join(api.download(name="janus0", version="1.0.0")()) == data
    assert InferenceDownload().collection.count_documents({}) == 5


def test_no_route_takes_a_browser_cookie_source():
    """#444 PM decision 4, without Girder: no route in the plugin opts in to cookie auth
    (``cookie=True`` on an access decorator, or ``cookieAuth`` set by hand)."""
    import ast

    for path in sorted((REPO / "server" / "girder_inference").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg == "cookie":
                pytest.fail(f"{path.name}:{node.value.lineno}: cookie= on a route")
            if isinstance(node, (ast.Name, ast.Attribute, ast.Constant)):
                name = getattr(node, "id", None) or getattr(node, "attr", None) or (
                    node.value if isinstance(getattr(node, "value", None), str) else None)
                assert name != "cookieAuth", f"{path.name}:{node.lineno}: cookieAuth"


def test_download_takes_no_browser_cookie(girder_db):
    """#444 PM decision 4: a third-party page cannot make a logged download in a user's
    name with their Girder cookie."""
    from girder_inference.rest import InferenceResource

    assert InferenceResource.download.accessLevel == "user"
    assert not getattr(InferenceResource.download, "cookieAuth", False)


def test_removed_user_loses_access(world):
    api = _api()
    _as(world.admin)
    got = api.setUser(body=_body({"userId": str(world.people["mona"]["_id"]),
                                  "member": False}))
    assert got["member"] is False
    _as(_reload(world.people["mona"]))
    assert _code(_refusal(api.listModels)) == "not_an_inference_user"


def _squat_group(world, creator):
    """Replace inference-users with one ``creator`` made, as an annotator could before
    the first install."""
    from girder.models.group import Group

    old = Group().findOne({"name": "inference-users"})
    if old is not None:
        Group().remove(old)
    return Group().createGroup("inference-users", creator=creator, public=False)


def test_a_group_a_non_admin_made_first_is_never_trusted(world):
    """#450 blocking item 1: otto (not an admin) creates inference-users before the
    plugin is installed and adds mona. Neither is a model user; the plugin does not
    adopt the group or make another, and refuses to manage its members. Site admins keep
    access. Then the admin's group is made again and works."""
    from girder.models.group import Group
    from girder_inference import utils

    api = _api()
    otto, mona = world.people["otto"], world.people["mona"]
    squatted = _squat_group(world, otto)
    Group().addUser(squatted, mona)
    otto, mona = _reload(otto), _reload(mona)
    assert squatted["_id"] in mona["groups"] and squatted["_id"] in otto["groups"]
    try:
        for who in (otto, mona):
            _as(who)
            for fn, kwargs in ((api.getProject, {}), (api.listModels, {}),
                               (api.download, {"name": "janus0", "version": "1.0.0"})):
                exc = _refusal(fn, **kwargs)
                assert exc.code == 403 and _code(exc) == "not_an_inference_user", fn
        assert utils.groupProblem(squatted) == "it was not created by a Girder site admin"
        assert utils.trustedUserGroup() is None
        assert utils.ensureGroups(world.admin) == []      # not adopted, none made
        assert Group().collection.count_documents({"name": "inference-users"}) == 1
        _as(world.admin)
        assert api.getProject()["protocol"] == 1           # admins still work
        exc = _refusal(api.setUser, body=_body({"login": "otto", "member": True}))
        assert exc.code == 503 and _code(exc) == "inference_group_untrusted"
    finally:
        Group().remove(Group().load(squatted["_id"], force=True))
    assert utils.ensureGroups(world.admin) == ["inference-users"]
    _as(world.admin)
    api.setUser(body=_body({"login": "mona", "member": True}))
    _as(_reload(world.people["mona"]))
    assert api.getProject()["protocol"] == 1


def test_a_non_admin_moderator_makes_the_group_untrusted(world):
    """An admin-made group that a non-admin can manage (moderator or group admin) fails
    closed too, until a site admin demotes them."""
    from girder.constants import AccessType
    from girder.models.group import Group
    from girder_inference import utils

    api = _api()
    group = utils.trustedUserGroup()
    assert group is not None
    otto = world.people["otto"]
    for level in (AccessType.WRITE, AccessType.ADMIN):
        Group().addUser(group, otto, level=level)
        group = Group().load(group["_id"], force=True)
        assert "is not a site admin" in utils.groupProblem(group)
        _as(_reload(world.people["mona"]))
        assert _code(_refusal(api.listModels)) == "not_an_inference_user"
        Group().removeUser(group, _reload(otto))
        group = Group().load(group["_id"], force=True)
        assert utils.groupProblem(group) is None
    _as(_reload(world.people["mona"]))
    assert api.listModels()


def test_an_untrusted_models_collection_is_not_used(world):
    """``Models`` shared with a non-admin, or made by one, is refused for registering
    and downloading; it fails closed with 503 models_collection_untrusted."""
    from girder.constants import AccessType
    from girder.models.collection import Collection
    from girder_inference import utils

    api = _api()
    root = Collection().load(world.root["_id"], force=True)
    assert utils.collectionProblem(root) is None
    assert utils.collectionProblem(dict(root, creatorId=world.people["otto"]["_id"])) == (
        "it was not created by a Girder site admin")
    assert utils.collectionProblem(dict(root, public=True)) == "it is public"
    Collection().setUserAccess(root, world.people["otto"], AccessType.READ, save=True)
    try:
        assert utils.rootCollection(world.admin) is None
        _as(_reload(world.people["mona"]))
        exc = _refusal(api.download, name="janus0", version="1.1.0")
        assert exc.code == 503 and _code(exc) == "models_collection_untrusted"
        _as(world.admin)
        f = _upload(world, synth.bundle(synth.manifest(version="2.0.0")), "j2.zip")
        exc = _refusal(api.register, body=_body({"name": "janus0", "version": "2.0.0",
                                                  "file_id": str(f["_id"])}))
        assert _code(exc) == "models_collection_untrusted"
    finally:
        root = Collection().load(world.root["_id"], force=True)
        Collection().setUserAccess(root, world.people["otto"], None, save=True)
    assert utils.rootCollection(world.admin)["_id"] == world.root["_id"]


def test_plugin_mounts_beside_segqueue14_names(world):
    """The plugin writes none of SegQueue14's names."""
    from girder_inference import constants as C

    names = {C.USER_GROUP, C.COLLECTION_NAME, C.MODEL_COLLECTION, C.DOWNLOAD_COLLECTION}
    assert not any(n.startswith(("segqueue", "janusm")) for n in names)
    assert C.COLLECTION_NAME != "SegQueue"


def test_file_sha256_is_admin_only_and_hashes_the_stored_bytes(world):
    """#482: ``model-release upload`` checks the bytes janus holds before reusing a file."""
    api = _api()
    data = synth.bundle()
    _as(world.admin)
    f = _upload(world, data, "hashme.zip")
    got = api.fileSha256(id=str(f["_id"]))
    assert got == {"file_id": str(f["_id"]), "size": len(data),
                   "sha256": hashlib.sha256(data).hexdigest()}
    assert _code(_refusal(api.fileSha256, id="0" * 24)) == "no_such_file"
    _as(_reload(world.people["mona"]))
    exc = _refusal(api.fileSha256, id=str(f["_id"]))
    assert exc.code == 403 and _code(exc) == "not_an_inference_admin"
