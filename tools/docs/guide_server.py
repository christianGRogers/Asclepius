"""A local test server for the user guides' screenshots (``docs/guides``).

    python tools/docs/guide_server.py --work <scratch folder> --ct ct.nii.gz \\
        --seed seed.nii.gz [--model-cache <folder>]

Starts ``girder serve`` on http://127.0.0.1:8099 against ``$GIRDER_MONGO_URI`` (a scratch
database: the script refuses any database whose name does not start with ``guides_``),
with the SegQueue14 and Inference Engine plugins, and fills it with test data only:

* the accounts ``admin1``, ``annotator1``, ``annotator2`` and ``reviewer1``, with random
  passwords written to ``<work>/accounts.json`` (never printed, never committed);
* three SegQueue14 cases, all made from one public CT (ImageCAS 0011, ``c0010``) and
  its ImageCAS-X annotation as the vessel seed (``tools/docs/guide_seed.py``); two reads
  each, every read waiting for a reviewer;
* with ``--model-cache``, the demo model ``tools/docs/guide_model.py`` built there (a real
  nnU-Net model trained on that one scan only) released twice, as "Demo model (one scan
  only)" 0.1.0 (deprecated) and 0.2.0, and ``annotator1`` in ``inference-users``.

No project data, no real account, no medical model. Leaves Girder running; its pid is in
``<work>/girder.pid``.
"""

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
for extra in (REPO / "src", REPO / "tools" / "docs"):
    sys.path.insert(0, str(extra))

PORT = 8099
URL = f"http://127.0.0.1:{PORT}/api/v1"
LOGINS = ("admin1", "annotator1", "annotator2", "reviewer1")
CASES = ("Sample__ImageCAS-0011-01", "Sample__ImageCAS-0011-02", "Sample__ImageCAS-0011-03")
MODEL_NAME = "demo"
MODEL_TOML = """
name = "demo"
version = "{version}"
title = "Demo model (one scan only)"
description = "Trained on one public scan only, for the user guide. Not a medical model."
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
"3" = "LCx"
"4" = "RCA"

[colors]
"1" = [242, 64, 51]
"2" = [51, 179, 77]
"3" = [64, 115, 230]
"4" = [242, 191, 38]

[inputs]
modality = "CT"
spacing_note = "Coronary CTA; resampled to 0.8 mm."

[ledger]
splits = "{dataset}/splits_final.json"

[card]
intended_use = "Screenshots for the user guide. Not a medical model."
training_data = "One public coronary CT scan with its public annotation (CC BY 4.0)."
limitations = "Trained and checked on that one scan only: it learned that scan, nothing more."
evaluation = "None beyond the training scan."
"""


#: The model's user-facing text names no dataset (D75); the guides carry the attribution.
assert "ImageCAS" not in MODEL_TOML


class Api:
    def __init__(self, token=None):
        import requests

        self.token, self.http = token, requests.Session()

    def call(self, method, path, **kw):
        headers = kw.pop("headers", {})
        if self.token:
            headers["Girder-Token"] = self.token
        r = self.http.request(method, f"{URL}/{path}", headers=headers, timeout=120, **kw)
        if r.status_code >= 400:
            raise SystemExit(f"{method} {path}: {r.status_code} {r.text[:400]}")
        return r.json()

    def login(self, login, password):
        body = self.call("GET", "user/authentication", auth=(login, password))
        return Api(body["authToken"]["token"])


def start_girder(work):
    uri = os.environ.get("GIRDER_MONGO_URI", "")
    if not uri.rsplit("/", 1)[-1].startswith("guides_"):
        raise SystemExit("set GIRDER_MONGO_URI to a scratch database named guides_...")
    girder = shutil.which("girder", path=os.path.dirname(sys.executable)) or "girder"
    env = dict(os.environ, GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES="16")
    log = open(work / "girder.log", "wb")
    proc = subprocess.Popen([girder, "serve", "--mode", "development", "-H", "127.0.0.1",
                             "-p", str(PORT)], stdout=log, stderr=subprocess.STDOUT,
                            env=env, cwd=str(work))
    (work / "girder.pid").write_text(str(proc.pid))
    api = Api()
    for _ in range(120):
        try:
            api.call("GET", "system/version")
            return
        except Exception:
            if proc.poll() is not None:
                raise SystemExit("girder exited:\n"
                                 + (work / "girder.log").read_text()[-3000:]) from None
            time.sleep(1)
    raise SystemExit("girder did not start")


def accounts(work):
    path = work / "accounts.json"
    if path.is_file():
        return json.loads(path.read_text())
    made = {login: "Guide-" + secrets.token_urlsafe(12) for login in LOGINS}
    path.write_text(json.dumps(made))
    path.chmod(0o600)
    api = Api()
    names = {"admin1": ("Ada", "Admin"), "annotator1": ("Anna", "Tator"),
             "annotator2": ("Ben", "Tator"), "reviewer1": ("Rita", "Viewer")}
    for login in LOGINS:
        first, last = names[login]
        api.call("POST", "user", data={"login": login, "email": f"{login}@example.org",
                                       "firstName": first, "lastName": last,
                                       "password": made[login]})
    return made


def fill(work, ct, seed):
    """Everything that goes through Girder's models rather than its REST API: the case
    pool (as ``segqueue14-populate --pool-list`` makes it), the groups and the policy."""
    from girder.models.assetstore import Assetstore
    from girder.models.collection import Collection
    from girder.models.folder import Folder
    from girder.models.group import Group
    from girder.models.setting import Setting
    from girder.models.upload import Upload
    from girder.models.user import User
    from girder_segqueue14 import (
        populate,
        settings,  # noqa: F401  (registers segqueue14.*)
    )
    from girder_segqueue14.utils import ensureGroups

    from segqueue14 import plan as sqplan

    admin = User().findOne({"login": "admin1"})
    if Assetstore().findOne() is None:
        root = work / "assetstore"
        root.mkdir(exist_ok=True)
        Assetstore().createFilesystemAssetstore(name="store", root=str(root))
    Setting().set("core.upload_minimum_chunk_size", 0)
    live = (Collection().findOne({"name": "SegQueue"})
            or Collection().createCollection("SegQueue", creator=admin, public=False))
    cases = Folder().createFolder(live, "cases", parentType="collection", creator=admin,
                                  reuseExisting=True)
    seeds = Folder().createFolder(live, "seeds-totalseg", parentType="collection",
                                  creator=admin, reuseExisting=True)

    def upload(path, folder, name):
        if any(i["name"] == name for i in Folder().childItems(folder)):
            return
        with open(path, "rb") as handle:
            Upload().uploadFromFile(handle, size=os.path.getsize(path), name=name,
                                    parentType="folder", parent=folder, user=admin)

    for name in CASES:
        upload(ct, cases, name + ".nii.gz")
        upload(seed, seeds, sqplan.seed_name_for(name + ".nii.gz"))
    populate.populatePool(admin, [n + ".nii.gz" for n in CASES], out=print)

    ensureGroups(admin)
    annotators = Group().findOne({"name": "segqueue14-annotators"})
    reviewers = Group().findOne({"name": "segqueue14-reviewers"})
    for login in ("annotator1", "annotator2", "reviewer1"):
        Group().addUser(annotators, User().findOne({"login": login}))
    Group().addUser(reviewers, User().findOne({"login": "reviewer1"}))
    # Every read waits for a reviewer (none is approved by the sampling roll).
    Setting().set("segqueue14.policy", {"training_gate_cases": 0, "base_review_rate": 1.0,
                                        "trusted_review_rate": 1.0, "gold_rate": 0.0,
                                        "duplicate_rate": 0.0})


def release_models(work, cache, admin_api):
    import guide_model

    from modelrelease import package as pk
    from modelrelease import upload as up

    built = guide_model.paths(cache)
    if not built["ready"].is_file():
        raise SystemExit(f"no demo model in {cache}: run tools/docs/guide_model.py first")
    key = admin_api.call("POST", "api_key", params={"name": "guides", "active": "true"})
    for version, released in (("0.1.0", "2026-11-01T12:00:00Z"),
                              ("0.2.0", "2026-12-20T12:00:00Z")):
        out = work / f"release-{version}"
        toml = out / "models" / f"{MODEL_NAME}.toml"
        toml.parent.mkdir(parents=True, exist_ok=True)
        toml.write_text(MODEL_TOML.format(version=version, dataset=guide_model.DATASET))
        record = pk.package(MODEL_NAME, results=built["results"], out=out / "bundle",
                            splits=built["splits"], released_at=released, check_tags=False,
                            toml=toml, log=lambda *a: None)
        if up.run(record["bundle"], URL, key["key"], out=sys.stdout, err=sys.stderr) != 0:
            raise SystemExit(f"upload of {version} failed")
    admin_api.call("PUT", f"inference/models/{MODEL_NAME}/0.1.0",
                   json={"status": "deprecated", "notes": "Replaced by 0.2.0."})
    admin_api.call("POST", "inference/users", json={"login": "annotator1", "member": True})


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--work", required=True, type=Path)
    ap.add_argument("--ct", required=True, type=Path)
    ap.add_argument("--seed", required=True, type=Path)
    ap.add_argument("--model-cache", type=Path)
    args = ap.parse_args(argv)
    args.work.mkdir(parents=True, exist_ok=True)
    start_girder(args.work)
    passwords = accounts(args.work)
    fill(args.work, args.ct, args.seed)
    admin = Api().login("admin1", passwords["admin1"])
    if args.model_cache:
        release_models(args.work, args.model_cache, admin)
    print(f"ready: {URL.rsplit('/api/v1', 1)[0]}; accounts in {args.work / 'accounts.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
