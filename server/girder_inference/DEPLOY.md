# Deploying the Inference Engine plugin (D66)

> **Not deployed on janus until the lead says so (D66).** The `install` step of
> `deploy/segqueue14-deploy.sh` installs this plugin together with SegQueue14, so once
> this code is on `main`, the next `install` on janus deploys it too: do not run
> `install` there before the lead's word. These notes say what the deploy is, so it can
> be reviewed beforehand.

The Inference Engine is its own Girder plugin, beside SegQueue14 in the same Girder
(issue #445). It shares nothing writable with SegQueue14:

| | SegQueue14 | Inference Engine |
|---|---|---|
| Python distribution | `girder-segqueue14` | `girder-inference` (`server/girder_inference/`) |
| Girder plugin name | `segqueue14` | `inference` |
| REST prefix | `/api/v1/segqueue14` | `/api/v1/inference` |
| Shared package (repository root) | `segqueue`, `segqueue14` | `inference_bundle` (`src/inference_bundle/`) |
| Girder collection | `SegQueue` | `Models` (private, admins only) |
| Mongo collections | `segqueue14_*` | `inference_model`, `inference_download` (append-only) |
| Settings | `segqueue14.*` | `inference.module_min_version`, `inference.module_latest_version` |
| Groups | `segqueue14-annotators`, `segqueue14-reviewers` | `inference-users` |
| Switch off | `SEGQUEUE14_DISABLE=1` | `INFERENCE_DISABLE=1` |

A load failure is logged, never raised, so a broken Inference Engine install cannot
stop Girder (and with it SegQueue14) from starting. `INFERENCE_STRICT=1` in Girder's
environment re-raises it instead (for debugging only, never on janus).

---

## Before the first install (pre-check)

Any logged-in Girder user can create a group, and becomes its admin. If a non-admin
created `inference-users` (or `Models`) before this plugin is first installed, they
would control who gets the models. So the plugin **trusts these two only if a site admin
created them**:
* the group: no one but site admins may manage it (moderator or group admin);
* the collection: it is private, and no non-admin user and no group has any access.

Otherwise it logs an error and **fails closed**:
* only site admins are model users;
* `POST inference/users` answers 503 `inference_group_untrusted`;
* register and download answer 503 `models_collection_untrusted`.

Before the first `install` on a server, with an admin's token (or in `mongosh`):

```sh
curl -s -H "Girder-Token: $TOKEN" "$G/group?text=inference-users"     # must be []
curl -s -H "Girder-Token: $TOKEN" "$G/collection?text=Models"         # must be []
# or: mongosh .../girder --eval 'db.group.findOne({name: "inference-users"}); db.collection.findOne({name: "Models"})'   # both null
```

Both must be empty (`[]`, or `null` in `mongosh`); the plugin then creates both on load,
owned by a site admin. If either already exists and a non-admin created it, a site
admin deletes or renames it in the Girder web UI before the install. After the install,
`status` prints `inference trust: ... ok` for both, or `NOT TRUSTED`.

## Install

**With the deploy script (the usual way).** The `install` step (Actions -> *SegQueue14
on janus* -> *Run workflow* -> `install`, or `bash segqueue14-deploy.sh install` on the
server) installs both plugins from the `main` checkout, in this order:

1. the repository root (`--no-deps`): provides `segqueue`, `segqueue14` and
   `inference_bundle`;
2. `server/girder_segqueue14[scoring]`;
3. `server/girder_inference`.

It checks `import girder_inference, inference_bundle`, restarts Girder, and then:

* `/segqueue14/project` must answer 401. If not, it stops with "SegQueue14 did not
  load", as before this plugin existed.
* Only then `/inference/project` must answer 401 (404 means not mounted). If not, it
  prints the diagnostics (`diagnose` covers both plugins) and stops with a message
  saying SegQueue14 is fine and how to turn the Inference Engine off. If Girder was
  started with `INFERENCE_DISABLE` set, the 404 is expected and the step does not fail.

There is no separate step: `install` needs no option for this plugin.

**By hand**, from a `main` checkout, root first (the plugin imports `inference_bundle`
from the root distribution, which is not declared as a dependency, the same way
`girder-segqueue14` needs `segqueue`):

```sh
pip install --no-deps /path/to/Asclepius                 # provides inference_bundle
pip install /path/to/Asclepius/server/girder_inference
```

then restart Girder. `GET /api/v1/inference/project` answers 401 to an anonymous
request; SegQueue14 is unchanged.

`status` shows whether `girder-inference` is installed, what `/inference/project`
answers, the `inference-users` group and the model and download counts.

## What it creates on load

Each time Girder loads it, idempotently (nothing is changed if it already exists):

* the group `inference-users`: who may use the Inference Engine;
* the collection `Models`: private, admins only; registered bundles live in
  `Models/<name>/<version>/`.

An existing group or collection with either name is used only if it passes the trust
check above; it is never adopted otherwise.

On first use, in Mongo: `inference_model` (one document per registered model version)
and `inference_download` (one document per download, append-only: never updated or
deleted by the plugin).

The two settings are not created on load; an admin sets them (below).

## Adding a user

Admins only. `POST /api/v1/inference/users` with a JSON body holding either `login` or
`userId`, and `"member": true` (add to `inference-users`, the default) or
`"member": false` (remove). It never creates an account: make the account in Girder first. For example, with
an admin's Girder token in `$TOKEN` and `G` set to the server's API root
(`https://<girder host>/api/v1`):

```sh
curl -s -X POST -H "Girder-Token: $TOKEN" -H "Content-Type: application/json" \
    -d '{"login": "<login>", "member": true}' "$G/inference/users"
curl -s -X POST -H "Girder-Token: $TOKEN" -H "Content-Type: application/json" \
    -d '{"login": "<login>", "member": false}' "$G/inference/users"
```

The same call is in Girder's API page (`/api/v1`, section *inference*). Adding the user
to `inference-users` on Girder's group page does the same thing, as a plain member.
Never make a non-admin a moderator or admin of the group: the plugin then stops trusting
it, and only site admins keep access until that is undone. Being a SegQueue14 annotator
does not give anyone access.

## Module version settings

Two settings hold the module versions: the oldest one still allowed
(`inference.module_min_version`) and the newest one (`inference.module_latest_version`).
An admin sets them with Girder's stock `PUT /api/v1/system/setting`:

```sh
curl -s -X PUT -H "Girder-Token: $TOKEN" \
    "$G/system/setting?key=inference.module_min_version&value=0.1.0"
curl -s -X PUT -H "Girder-Token: $TOKEN" \
    "$G/system/setting?key=inference.module_latest_version&value=0.2.0"
```

Or both at once with Girder's `list` parameter:

```sh
curl -s -X PUT -H "Girder-Token: $TOKEN" --data-urlencode \
    'list=[{"key": "inference.module_min_version", "value": "0.1.0"}, {"key": "inference.module_latest_version", "value": "0.2.0"}]' \
    "$G/system/setting"
```

Read them back with `GET $G/system/setting?key=inference.module_min_version`.

## Registering a model

1. Upload the bundle zip anywhere an admin can write in Girder (for example the
   admin's own `Private` folder), and note its file id (the file's page in the web UI,
   or `GET $G/item/<item id>/files`).
2. Register it:

   ```sh
   curl -s -X POST -H "Girder-Token: $TOKEN" -H "Content-Type: application/json" \
       -d '{"name": "<name>", "version": "<version>", "file_id": "<file id>"}' \
       "$G/inference/models"
   ```

   The plugin moves the item to `Models/<name>/<version>/` and records the model
   version in `inference_model`. A `name` and `version` pair is registered once.

A refused bundle answers 400 `invalid_bundle` with every problem in `detail.errors`; a
repeated `name@version` answers 409 `duplicate_release`. The check
(`inference_bundle.check_bundle`) refuses, among other things:
* any file beyond exactly the contract's set;
* a `:` in any path;
* a checkpoint whose pickle names anything outside the allowlist in
  `inference_bundle/pickle_scan.py`. That list is what nnU-Net 2.8.1 writes; nothing is
  loaded to check it.

Registering takes the file with any `file_id`, whoever uploaded it, and moves its item
out of its folder into `Models`: that is an admin's power, so check the id.

`GET $G/inference/files/<file id>/sha256` (admins, 0.2.0, #482) answers `{file_id, size, sha256}`, hashed
from the assetstore. `model-release upload` calls it before reusing a file it uploaded earlier, so a corrupt
upload is caught before registering. It reads the whole file and changes nothing.

To deprecate a version or change its notes, `PUT $G/inference/models/<name>/<version>`
with a JSON body `{"status": "deprecated", "notes": "..."}` (either key alone is fine).
Deprecation is one-way, and nothing else about a release changes. Nothing is deleted.

## What is logged on download

Every download request adds one document to `inference_download`, resumed requests
included: the user, the model, its version, the time, and the byte range served
(`offset`, the first byte, and `end`, one past the last). A whole download has
`offset: 0` and `end` equal to the bundle's size. To count downloads rather than
requests, count the rows with `offset: 0`, or fold each resume into the row it
continues (same user, model and version, shortly before). No IP address is stored, and
no password, token or key. The route takes `Girder-Token` only, not the browser cookie,
so another web page cannot make a download in a user's name.

## Rollback

Nothing below touches SegQueue14.

**Switch it off, keep it installed:** set `INFERENCE_DISABLE=1` in Girder's
environment and restart Girder. Under systemd, the way `off` does it for SegQueue14:

```sh
sudo systemctl edit segqueue-girder     # add: [Service]  Environment=INFERENCE_DISABLE=1
sudo systemctl restart segqueue-girder
```

On janus (launcher, not systemd) use the uninstall below instead.

**Uninstall: the `inference-off` step** (Actions -> *SegQueue14 on janus* ->
`inference-off`, or `bash segqueue14-deploy.sh inference-off`). It runs
`pip uninstall girder-inference`, restarts Girder the way it runs on that box, and
checks `/inference/project` answers 404 and `/segqueue14/project` still answers 401.
Back on: the `install` step.

Either way `/inference` answers 404 and all its data stays: the `Models` collection
and its files, `inference_model`, `inference_download`, the `inference-users` group
and the `inference.*` settings. The `inference_bundle` package left inside the root
install is inert (only the plugin imports it).

**Purge the data (irreversible, optional):** only after an uninstall, and only if the
project lead decides so.

```sh
mongosh mongodb://127.0.0.1:27017/girder --eval '
  ["inference_model", "inference_download"].forEach(c => db.getCollection(c).drop());
  db.setting.deleteMany({key: /^inference\./});'
```

then delete the `Models` collection and the `inference-users` group in the Girder web
UI (Collections / Groups). That removes the model bundles from the assetstore; nothing
else.
