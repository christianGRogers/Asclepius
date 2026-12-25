# Deploying SegQueue14 beside the live SegQueue

> **Since D36 (2026-10-25, issue #124) SegQueue14 is the only queue on janus.** The old
> 4-class plugin (`girder-segqueue`) is uninstalled, its groups are deleted, and
> SegQueue14 writes into the `SegQueue` collection (the old queue's `gold`, `incoming`
> and `submissions` are in `SegQueue/_archive-4class/`). The old queue's Mongo
> collections (`segqueue_case`, ...) are kept, unused. `CCTA-Pool` (D22's archive) and
> `ImageCAS-X` are unchanged. See
> [D36 on janus](#d36-on-janus-one-of-each) below; the rest of this page describes the
> two-plugin setup it started from.

SegQueue14 is a second Girder plugin. It runs in the **same** Girder as the live
SegQueue, on the same database, and shares nothing writable with it:

| | live SegQueue | SegQueue14 |
|---|---|---|
| Python distribution | `girder-segqueue` (`server/`) | `girder-segqueue14` (`server/girder_segqueue14/`) |
| Girder plugin name | `segqueue` | `segqueue14` |
| REST prefix | `/api/v1/segqueue` | `/api/v1/segqueue14` |
| Girder collection | `SegQueue` | `SegQueue` since D36 (`prelabels/`, `submissions/`, `incoming/`); was `SegQueue14` |
| Mongo collections | `segqueue_case`, `segqueue_assignment`, ... | `segqueue14_case`, `segqueue14_assignment`, ... |
| Settings | `segqueue.policy`, `segqueue.project` | `segqueue14.policy`, `segqueue14.project`, `segqueue14.reference` |
| Groups | `segqueue-annotators`, `segqueue-reviewers` | `segqueue14-annotators`, `segqueue14-reviewers` |
| User quota field | `segqueueQuota` | `segqueue14Quota` |
| Worker | `segqueue-score` | `segqueue14-score` |
| Slicer module | SegQueue | SegQueue14 |

What SegQueue14 **reads**, and never writes, moves or deletes: the files in the
`SegQueue` collection -- the pooled CT volumes in `SegQueue/cases` and their seeds in
`SegQueue/seeds-totalseg` (D22, D23). SegQueue14 cases store those file ids; no CT is
copied. (The ImageCAS mode of `segqueue14-populate` would also read the live
`segqueue_case` documents; the D23 plan does not use it.)

A SegQueue14 load failure is logged, not raised, so a broken SegQueue14 install cannot
stop Girder (and with it SegQueue) from starting.

The commands below are for janus.bradensbay.com, which runs natively
(`~/Asclepius/.venv`, systemd units from `deploy/systemd/`, `GIRDER_MONGO_URI` =
`mongodb://127.0.0.1:27017/girder`). Every command is run on the server as the user
that owns the checkout.

---

## Quick path: `deploy/segqueue14-deploy.sh`

Steps 0, 1, 3 and 5 below as one script. **From GitHub:** Actions -> *SegQueue14 on
janus* -> *Run workflow*, pick the step; it SSHes in with the `SSH_*` secrets (through
the gateway server, see *Reaching janus* below), updates `~/Asclepius-sq14` to `main`
and runs the step as root for the deploy user (output in the run summary). **On the server by hand**, from any directory:

```sh
git clone -q --branch main "$(git -C ~/Asclepius remote get-url origin)" ~/Asclepius-sq14
D=~/Asclepius-sq14/deploy/segqueue14-deploy.sh
bash $D install            # backup, install, restart Girder, check both plugins
bash $D populate           # dry run of the pool
bash $D populate --apply   # create the pool cases that have a seed
bash $D worker             # SegQueue14 scoring worker
bash $D status             # counts; `off` is the rollback switch
bash $D branding           # dry run: Girder's brand name and banner colour (Bradensbay)
bash $D upload-chunks      # dry run: Girder's minimum upload chunk size -> 0 (run once)
```

**Reaching janus.** Janus's SSH port is closed to the outside (since 2026-11-20), so
both deploy workflows (*SegQueue14 on janus*, *Server over SSH*) log in to the gateway
server first and jump from there to janus's LAN address (`deploy/janus-ssh.sh`, an
`ssh -W` ProxyCommand with password auth on both hops). Both host keys are checked
strictly; a failure names the hop (`gateway hop: ...` or `main-server hop: ...`).
Repository secrets (Settings -> Secrets and variables -> Actions):

| Secret | Needed | What |
|---|---|---|
| `SSH_HOST` | yes | The public host. The gateway is reached here unless `GATEWAY_HOST` is set. |
| `SSH_USERNAME`, `SSH_PASSWORD` | yes | The login, the same on the gateway and on janus. |
| `GATEWAY_PORT` | yes | The gateway's SSH port. |
| `MAIN_SERVER_LAN` | yes | Janus's LAN address as seen from the gateway. |
| `SSH_PORT` | optional | Janus's sshd port **on that LAN address** (default 22). |
| `GATEWAY_HOST` | optional | The gateway's host, if it is not `SSH_HOST`. |
| `SSH_KNOWN_HOSTS` | optional | Janus's `known_hosts` lines, under any host name (the old public entry still works: same keys). Without it janus's key is taken as offered through the already-verified gateway. |
| `SSH_KNOWN_HOSTS_GATEWAY` | optional | The gateway's `known_hosts` lines. Without it the gateway's key is taken from `ssh-keyscan` on first contact. |

Assumed, and changed in `deploy/janus-ssh.sh` if wrong: the gateway is `SSH_HOST` (or
`GATEWAY_HOST`) on `GATEWAY_PORT`, it allows TCP forwarding for the login, and janus's
sshd listens on `SSH_PORT` (default 22) at `MAIN_SERVER_LAN`.

It never checks anything out in `~/Asclepius` and never reinstalls the live plugin:
`main` is cloned into `~/Asclepius-sq14`, and only the repository root (the shared
`segqueue`/`segqueue14` packages, `--no-deps`) and `girder-segqueue14` are installed
into the live venv. The steps below are what it does, for doing it by hand.

## 0. Before anything: a backup

```sh
mongodump --uri mongodb://127.0.0.1:27017/girder --archive=$HOME/segqueue-data/pre-sq14.archive.gz --gzip
```

(Or `deploy/backup.sh` if restic is set up.) SegQueue14 does not touch live data, but
this is the one moment where a restore point costs nothing.

## 1. Install the code

From a separate clone of `main`, so the live checkout and the live plugin stay as they
are (reinstalling `./server` is the live plugin's own release step, not this one's):

```sh
git clone --branch main "$(git -C ~/Asclepius remote get-url origin)" ~/Asclepius-sq14
~/Asclepius/.venv/bin/python -m pip install --no-deps ~/Asclepius-sq14                       # segqueue + segqueue14 (src/)
~/Asclepius/.venv/bin/python -m pip install "$HOME/Asclepius-sq14/server/girder_segqueue14[scoring]" # the new plugin
~/Asclepius/.venv/bin/python -c "import girder_segqueue14, segqueue14; print('segqueue14 protocol', segqueue14.PROTOCOL_VERSION)"
```

Girder 5 loads every installed plugin; there is no enable step. To install now but
keep `/segqueue14` switched off until you are ready, add
`Environment=SEGQUEUE14_DISABLE=1` to the girder unit
(`sudo systemctl edit segqueue-girder`) before restarting.

Restart Girder and check both plugins loaded:

```sh
sudo systemctl restart segqueue-girder          # or: bash ~/segqueue-data/segqueue.sh restart
journalctl -u segqueue-girder --since -2min | grep 'Loaded plugin'
#   Loaded plugin "segqueue"
#   Loaded plugin "segqueue14"
curl -s -o /dev/null -w '%{http_code}\n' localhost:8080/api/v1/segqueue14/project   # 401 (needs login), not 404
curl -s -o /dev/null -w '%{http_code}\n' localhost:8080/api/v1/segqueue/project     # 401, as before
```

## 2. Groups and people

The two groups are created when the plugin loads (an admin account must exist, which
it does). Check in the Girder web UI under **Groups**: `segqueue14-annotators`,
`segqueue14-reviewers`. Being in the live groups grants nothing here.

* Existing accounts: **Groups → segqueue14-annotators → Add member** (and
  `segqueue14-reviewers` for reviewers), or as an admin:
  `PATCH /api/v1/segqueue14/users/{userId}?annotator=true&reviewer=true`.
* New accounts: `POST /api/v1/segqueue14/users` (login, email, names, password,
  optional `reviewer`, `quota`), which creates the user and adds them to the group.
* Start with **one test account** in both groups for VALIDATION.md, nobody else.

## 3. Populate the cases: the 675 pooled volumes (D23)

The queue is **only** the 2026-10 pool: the 675 new volumes in `SegQueue/cases` listed
in `configs/segqueue14/pool-2026-10.txt` (QC "annotatable" first, then "limited", then
the three sets with suspect header spacing). None of the ImageCAS cases are queued --
the 800 ImageCAS-X cases are already labelled and live in their own `ImageCAS-X`
collection (D22). Each case ships its binary TotalSegmentator vessel mask from
`SegQueue/seeds-totalseg` as a guide the annotator divides into the four classes (D25); it is
a helper segment and is never submitted. Two reads per case (D11, unlabelled).

```sh
export GIRDER_MONGO_URI=mongodb://127.0.0.1:27017/girder
cd ~/Asclepius
.venv/bin/segqueue14-populate --pool-list ~/Asclepius-sq14/configs/segqueue14/pool-2026-10.txt --require-seed --dry-run
```

It should say `pool: 675 listed, ... items in cases, N seeds in seeds-totalseg`, then
`would create N` with `not found 0` and one line per dataset. `--require-seed` leaves
out the volumes whose seed is not uploaded yet (the CPU batch is still producing them,
in the same order as the list), so nobody is served a case without one. Then for real
(it hashes each CT once, so it takes a while):

```sh
.venv/bin/segqueue14-populate --pool-list ~/Asclepius-sq14/configs/segqueue14/pool-2026-10.txt --require-seed
```

**Re-run the same command** whenever more seeds have landed (e.g. daily until the batch
is done): it adds the newly seeded volumes in their list positions and changes nothing
else. Without `--require-seed` every volume is created at once and a seed that appears
later is attached by the next run.

Options: `--pool-replicas 1` (one read instead of two; `--update` applies it to existing
cases), `--priority-new 200`, `--pool-folder <id>` / `--seed-folder <id>` if the
folders are not `SegQueue/cases` and `SegQueue/seeds-totalseg`, `--no-hash`.

## 4. Prelabels (later, optional)

Not needed to start: the pool cases begin from the seed. When the 4-class model
(`trillium/icx4`) has predicted the pool volumes, attach its predictions as prelabels --
files named `<Source>__<Case>.nii.gz`, uint8 (0-4) on each CT's grid:

```sh
.venv/bin/segqueue14-prelabels attach --dir ~/segqueue-data/prelabels/icx4-v1 \
    --model-version icx4-v1 --verify-grid --dry-run
```

A case with a prelabel opens with it in the four classes and the seed still shown beside
it. Only cases nobody has submitted or has open are given one (see the rules in
`segqueue14-prelabels --help`).

## 5. Start the SegQueue14 worker

```sh
sudo cp server/girder_segqueue14/segqueue14-worker.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now segqueue14-worker
journalctl -u segqueue14-worker -f
```

Without systemd: `setsid nohup .venv/bin/segqueue14-score --poll 30 --sweep 3600 >>
~/segqueue-data/logs/worker14.log 2>&1 < /dev/null &`. (`segqueue.sh`'s
`pkill -f segqueue-score` does not match `segqueue14-score`, and vice versa.)

The worker scores every two-read pair against each other (Dice, HD95 and presence for
each of the four classes) -- pool cases have no ImageCAS-X reference -- and sends a read
to review when it falls below `segqueue14.reference`:

```json
{"mean_dice_flag": 0.60, "required_dice_flag": 0.70, "class_dice_flags": {}, "duplicate_mean_dice_flag": 0.60}
```

Change it as an admin with
`PUT /api/v1/system/setting?key=segqueue14.reference&value=<json>`
(the same way for `segqueue14.policy`: review sampling, lease, concurrency).

## 6. The Slicer module

```sh
python slicer/build-extension14.py      # -> dist/SegQueue-0.14.0-Slicer-5.8.zip
```

From 0.14.0 the module is published as the SegQueue release (D24): SegQueue 0.13's
*Check for updates* -> **Update and restart** installs it, or Extensions Manager ->
Install from file -> restart. The module is **Segmentation -> SegQueue14**; opening
"SegQueue" forwards there.

Now follow `VALIDATION.md`. Nobody else is added to `segqueue14-annotators` until it
passes.

## Adding another dataset (D17)

Upload the new CTs into a Girder folder (one item per volume, NIfTI/NRRD; oblique
volumes should be geometry-corrected first, as `segqueue-ingest` does for the live
project, or Slicer cannot open them), then:

```sh
.venv/bin/segqueue14-populate --skip-imagecas --extra-folder <folderId> --dataset <tag> --dry-run
.venv/bin/segqueue14-populate --skip-imagecas --extra-folder <folderId> --dataset <tag>
```

Each item becomes `<tag>_<item>`, two reads, priority 200 (after the 200 unlabelled
ImageCAS cases, before the held-out test cases), its CT referenced in place and hashed
once. Prelabels for them are attached with `segqueue14-prelabels`, named
`<tag>_<item>.nii.gz`.

---

## D36 on janus: one of each

Run through *SegQueue14 on janus*, in this order, with `status` before and after each
step. Every destructive step is a dry run unless it says `--apply`, and refuses on its
preconditions.

| Step | What it does | Refuses when |
|---|---|---|
| `backup` | `status` (item counts per collection, for the before/after check), then `mongodump` of `girder` (`~/segqueue-data/pre-d36-<time>.archive.gz`, or `.tar.gz` from the pymongo fallback) | the dump fails |
| `retire-live` | stops `segqueue-score`, uninstalls `girder-segqueue`, restarts Girder; checks `/segqueue/stats` is 404 and `/segqueue14/project` 401 | no `pre-d36` backup from the last 24 h |
| `restore-live` | rollback of `retire-live`: reinstalls `~/Asclepius/server`, restarts | |
| `retire-groups [--apply]` | deletes `segqueue-annotators` and `segqueue-reviewers` (Girder removes them from users and access lists) | the old plugin is installed (its `ensureGroups()` would recreate them) |
| `consolidate [--apply]` | moves `SegQueue/{gold,incoming,submissions}` into `SegQueue/_archive-4class/`, installs `main` (SegQueue14 now writes into `SegQueue`), removes the empty `SegQueue14` collection | the old plugin is installed; SegQueue14 has any submission or prelabel; `SegQueue14` holds any item; `main` does not have the new `COLLECTION_NAME` |
No step writes to `CCTA-Pool` or `ImageCAS-X`; compare their item counts in
`status` before and after.

**Rollback.** `restore-live` brings the old plugin back (and with it its two groups,
recreated empty); the archived folders can be moved back in the Girder web UI. For
anything else, restore the `pre-d36` dump (`mongorestore --drop --gzip --archive=...`);
no step deletes assetstore files except the removal of the empty `SegQueue14`
collection.

## D42 on janus: hourly backup to the backup server

Every hour, the Girder database and every submission and reviewer revision file
go to a restic repository on the lead's backup server (same LAN as janus), over
SFTP. CT volumes are **not** backed up: they are kept in CCTA-Pool. Code:
`deploy/backup/` and `deploy/systemd/segqueue-backup*`. Issue #283.

**Every snapshot is kept, forever** (D61, issue #422). Nothing forgets or prunes:
the job's restic wrapper refuses both commands. **An hour in which nothing changed
adds no snapshot**: each run fingerprints what it would back up (a SHA-256 over the
dumped database's bytes and the path, size and SHA-256 of every file; not
`manifest.json`, whose run time changes every hour). Each snapshot carries its
fingerprint as a `content-<sha256>` tag. If the newest snapshot's tag matches, the
run logs `unchanged, no snapshot` and records the run as successful. Any changed
document, any added file and any file whose bytes changed gives a new snapshot.
File hashes are cached in `/var/lib/segqueue-backup/hash-cache.json` and recomputed
only when a file's size, mtime or inode changes.

**The repository is not encrypted and has no password** (the lead's decision on
#283: the data is not sensitive and is to be published). restic runs with
`--insecure-no-password`, which needs restic 0.17 or newer. Access to the backups is
the backup server's SFTP login and nothing else.

**What is in each snapshot**

* The whole `girder` database, as uncompressed BSON in mongodump's layout. Each
  collection is written in `_id` order, so restic stores only what changed.
* Every assetstore file a `segqueue14_submission` row points at, found through the
  database (`fileId` -> `file` -> assetstore root + path). That covers annotators'
  submissions and reviewers' revisions. Old-queue `segqueue_submission` files are
  included too.
* Seeds, prelabels (current and earlier) and reference labels up to 50 MB each
  (`BACKUP_MAX_EXTRA_MB`).
* Never included: a case's `fileId` or `regionFileId` (the CT), even when something
  else points at it, or anything filed under `CCTA-Pool` or `ImageCAS-X`.
* `manifest.json` lists every file, its kind and checksum, plus any file the
  database names that was not found on disk.

**How it stays out of the annotators' way**

* It only reads: no Girder or Mongo restart, no fsync lock, no write.
* The unit runs at `Nice=19` with `IOSchedulingClass=idle` (ionice -c3), and restic
  is capped at 20 MiB/s.
* A `flock` stops overlaps: a run that would overlap is skipped and logged.
* It refuses to start if `/var/lib/segqueue-backup` or `~/segqueue-data` has less
  than 5 GB free (`BACKUP_MIN_FREE_MB`).
* The local dump is written to a temp name, renamed when complete, and deleted once
  the snapshot is saved.
* No retention: every snapshot is kept (D61). A daily timer (03:40) runs
  `restic check --read-data-subset=1%`, which reads and deletes nothing.

**Steps** (Actions -> *SegQueue14 on janus*; all idempotent):

| Step | What it does |
|---|---|
| `backup-install` | On janus: installs the pinned restic 0.17.3 at `/usr/local/bin/restic` (the official release, its SHA-256 checked; the distro's restic is not used) and creates an SSH key at `/etc/segqueue-backup/id_ed25519` (once). On the backup server: authorises that key, limited to `sftp-server` where the binary is found, `restrict` in any case. Back on janus: tries each route to the backup server, pins its host key, opens or creates the (unencrypted) repository, installs and starts the timers, and takes the first backup. It refuses an existing repository that is encrypted. |
| `backup-status` | Read-only. Shows the timers, the last run's result, the snapshot count, the newest snapshot's age and size, the repository size and the last log lines. **Fails if the last successful hourly run is older than 2 hours** (recorded in `/var/lib/segqueue-backup/last-run.json`, whether it took a snapshot or found nothing changed). The newest snapshot's age is for information only: a quiet night adds none. |
| `backup-list` | Read-only. Prints the snapshot count, the first and last snapshot time, and every gap longer than 1 hour between consecutive snapshots (an hour with no change, or janus or the job down). |
| `backup-restore-test` | Restores the newest snapshot into `/var/lib/segqueue-backup/restore-test`. Loads the database into a scratch `mongod` on 127.0.0.1:27199 (it refuses the live server). Checks every submission's file is present and its SHA-256 matches the one Girder recorded, then deletes the scratch copy. Live data is not touched. Run it once before calling the job live, then monthly. |
| `backup-off` | Stops and disables both timers. Keeps the repository, every snapshot and the key. `backup-install` turns it back on. |

**Secrets** (repository settings -> Secrets and variables -> Actions):

| Secret | Needed for | What |
|---|---|---|
| `GATEWAY_PORT`, `MAIN_SERVER_LAN` | every backup step | As for every step: the runner reaches janus through the gateway (*Reaching janus* above). Only that leg changed; what janus does to reach the backup server did not. |
| `SSH_PORT_SFTP_SERVER` | every backup step | The backup server's SSH port. Its host and login are the same as janus's (`SSH_HOST`, `SSH_USERNAME`, `SSH_PASSWORD`). The runner reaches it directly on `SSH_HOST`. |
| `BACKUP_SFTP_LAN_ADDRESS` | optional | `host:port` of the backup server **as seen from janus**. It is tried first if set. Otherwise janus tries `SSH_HOST:SSH_PORT_SFTP_SERVER`. Install says which route worked, or what to set if none did. |
| `SSH_KNOWN_HOSTS_SFTP_SERVER` | optional | The backup server's `known_hosts` lines. Without it the runner trusts the key offered on first contact. Janus pins only a key matching what the runner saw. |

The SSH password is used only by the runner. It is never stored on janus: janus
reaches the backup server with its own key.

**Restoring for real** (the lead's call; the drill above does not need this):

```sh
# Anywhere with restic >= 0.17 and SFTP access to the backup server; on janus:
sudo -i
set -a; . /etc/segqueue-backup/backup.env; set +a
R=(restic --insecure-no-password -o "sftp.command=$BACKUP_SFTP_COMMAND")
# Elsewhere: R=(restic --insecure-no-password -r sftp:<user>@<backup server>:segqueue-backup)
"${R[@]}" snapshots --tag segqueue14          # pick one; or use `latest`
"${R[@]}" restore <id> --target /var/tmp/sq-restore
# The database (mongodump layout; mongorestore from the MongoDB database tools):
mongorestore --drop --nsInclude 'girder.*' /var/tmp/sq-restore/var/lib/segqueue-backup/dump
# The files are under the target at their original absolute paths. Put back only what is missing:
rsync -a --ignore-existing /var/tmp/sq-restore/home/christian/segqueue-data/ /home/christian/segqueue-data/
```

Stop Girder and the workers before a database restore. The CT volumes are not in
the backup: re-import them from CCTA-Pool if the assetstore itself was lost.

**Logs:** `journalctl -u segqueue-backup` (hourly) and `journalctl -u segqueue-backup-check` (daily).

## D43 on janus: the annotator benchmark

One ImageCAS-X case, drawn once and then fixed, is every annotator's next case
(except the logins you exclude), named `annotator_benchmark_<ImageCAS id>`. It is
seeded like the pool cases, scored on its own against ImageCAS-X (Dice per class
and mean, collapsed to the four classes), and every submission goes to the
reviewer tab. It is never paired, never counted as a pool read or against a
quota, and never exported or trained on. Issue #286; code:
`server/girder_segqueue14/benchmark.py`, `src/segqueue14/benchmark.py`.

**Which case.** ImageCAS-X train/val cases, minus the test split, every list in
`trillium/sealed_test.json` and everything the JA12 guard (`janusm.guard`)
refuses for an ImageCAS-X id (the A14 sealed 100, test, val 80, the Janus-M seal
and decision cases). That leaves 400 train cases. They are ranked by
`sha256("asclepius-annotator-benchmark-d43:" + case)` and the first one whose CT
and reference are in Girder is taken: **ImageCAS 855 (`c0854`, train),
`annotator_benchmark_0855`**, with today's lists. The project has no list of
ImageCAS cases that may be in TotalSegmentator's training data (the twin list
`configs/janusm/ts-twins-r1.json` is about TotalSegmentator subjects), so no
twin is excluded; `--twins-file` applies one if it ever exists. The pick, its
reasons, the salt and the guard's pins are stored on the case. Once the case
exists nothing is drawn again, whatever the lists say later.

**The lead's choice (D43 amended, #293).** The lead chose **ImageCAS case 1
(`c0000`, train), `annotator_benchmark_0001`**, in place of the draw.
`benchmark-create` with `--imagecas-id=1` takes it. It goes through every check
the draw applies (ImageCAS-X train/val with its CT and reference in Girder; not
test, sealed, excluded or refused by the guard; not a twin, if a list is given),
and refuses otherwise. The case records `method: "lead's choice"` and says so in
its `why`. `c0000` is a declared development case (Atlas, Bridge, Crucible, Delta),
which is fine for the benchmark: it is not held out. `--replace` swaps an existing
benchmark case (janus has `annotator_benchmark_0855`) for the chosen one, but only
if nobody has been given it: no assignment, submission, review or note, and no
invitation pending or on record. Otherwise it refuses and nothing changes. Only
the old case's record is removed, and the new case keeps a copy of it under
`benchmarkReplaced`. The CT, the ImageCAS-X files and any seed file are never
touched, and there is never more than one benchmark case.

**Steps** (Actions -> *SegQueue14 on janus*; dry runs without `--apply`; all
idempotent). The code must be on `main` and installed first (`install`).

| Step | What it does |
|---|---|
| `benchmark-status` | Read-only. The case, its seed and reference, who is invited, and every attempt: login, attempt, state, submitted date, mean Dice and per-class Dice (LM, LAD, LCx, RCA). |
| `benchmark-create [--apply]` | Draws the case (or shows the one there is) and creates it: the CT `ImageCAS-X/cases/ImageCAS__NNNN.nii.gz` and the reference `ImageCAS-X/labels/**/ImageCAS-X__NNNN__labels14.nii.gz`, both referenced in place (nothing copied, nothing written to `ImageCAS-X`). Attaches the seed if it is already in `SegQueue/seeds-totalseg`. |
| `benchmark-seed [--apply]` | Makes the seed the way the pool seeds were made (`tools/ccta/totalseg_cpu.py`): TotalSegmentator **2.18.0** `coronary_arteries`, CPU, the same command (`-ta coronary_arteries --ml -d cpu -nr 4 -ns 4`, then the low-memory retry), the mask made binary (uint8 0/1) on the CT's grid. Uploads `SegQueue/seeds-totalseg/ImageCAS__NNNN__totalseg-coronary.nii.gz` and attaches it. With `--apply` it first installs TotalSegmentator 2.18.0 (CPU-only torch, ~3 GB) into `~/segqueue-data/totalseg-venv`, never into Girder's venv; the weights go to `~/segqueue-data/totalseg-home`. It runs at `nice 19` / `ionice -c3`; one ImageCAS CT takes minutes. It refuses with less than 10 GB free or 8 GB of memory available. |
| `benchmark-create [--apply]`, args `--imagecas-id=<N> [--replace]` | The lead's choice of case in place of the draw (see above). If the benchmark case is already that one, it shows it and changes nothing. If it is another one, it refuses unless `--replace` is given. The dry run shows what would be removed and what created. |
| `benchmark-seed [--apply]`, args `--from-girder=<folder> [--from-girder-file=<name>]` | Takes the seed from a file in Girder instead of running TotalSegmentator (#293), e.g. `--from-girder=user/christian/Public`. It looks through that folder and its subfolders for `.nii.gz`, `.nii`, `.nrrd` or `.nhdr` files and takes the one whose name carries the case's ImageCAS id as a number of its own (for case 1: `ImageCAS__0001…`, `imagecas_0001…`, `case1…`, `case_1…`, `1.nii.gz`; not `10`, `1001` or a version such as `2.18.0`), or, if no name does, the only one. With none or several it refuses and lists them with their sizes; `--from-girder-file=<name>` then picks one. The mask must be on the CT's grid (shape, spacing, origin and direction, as for `--seed-file`) and not empty; anything above 0 is vessel. The step prints the voxel count and the grid. With `--apply` it copies the file into `SegQueue/seeds-totalseg/ImageCAS__NNNN__totalseg-coronary.nii.gz` and attaches it; the original is only read, never changed, moved or deleted. `seedSource` names the file it came from and the TotalSegmentator version, when the file's header or item metadata (`totalsegmentator_version`) records one, else "unknown". It does not install TotalSegmentator. A case the lead chose is never given a seed from `seeds-totalseg` automatically. If that folder already holds a file of the seed's name, the step attaches it only if it is the same mask, and otherwise refuses without overwriting it. Re-running changes nothing. Args may hold only letters, digits, `/ . _ -` and these two options. |
| `benchmark-assign [--apply]`, args `--exclude=<login,...>` | Makes it the next case for every member of `segqueue14-annotators` except the excluded logins (required: the logins D43 leaves out). An annotator holding a case gets it right after. Skips anyone who has submitted it already. `--login=<login,...>` limits it to those annotators; `--retest` gives a fresh attempt to annotators who have done it. Excluding a login that was invited withdraws the invitation. An unknown login in `--exclude` stops the step. Once served, the benchmark stays with the annotator until they submit it: they cannot release it (403, "The benchmark case can't be released; please annotate and submit it.") and the lease sweep never expires it (plugin 0.5.2). |

Run in this order: `benchmark-create`, `benchmark-create --apply`,
`benchmark-seed`, `benchmark-seed --apply`, `benchmark-status`,
`benchmark-assign` with `--exclude=<login>,<login>` (check the list it prints),
then `benchmark-assign --apply` with the same args. The case is never served
without its seed.

**Retest.** `benchmark-assign --apply` with `--exclude=<login>,<login> --retest`
(everyone) or `--login=<login> --retest` (one annotator). Each attempt is its own
assignment and submission with its own score; `benchmark-status` lists them all.

**Reading results.** `benchmark-status`, or the reviewer tab: the row is named
`annotator_benchmark_NNNN`, its reasons start with "annotator benchmark (D43)",
and its Dice is the annotator's own against ImageCAS-X. Approve it as any other
read once looked at; approving it trains nothing.

**Case 1 with the lead's seed** (#293), in order, each dry run checked before its `--apply`:

1. `benchmark-create`, args `--imagecas-id=1 --replace`. Check that it removes only `annotator_benchmark_0855` and creates `annotator_benchmark_0001`.
2. `benchmark-create --apply`, same args.
3. `benchmark-seed`, args `--from-girder=user/christian/Public`. Check the file it picked, the grid and the voxel count. If it lists candidates, add `--from-girder-file=<name>`.
4. `benchmark-seed --apply`, same args.
5. `benchmark-status`.
6. `benchmark-assign`, then `benchmark-assign --apply`, as below.

**If TotalSegmentator cannot run on janus** (no network to PyPI,
download.pytorch.org or GitHub for the weights, or not enough memory): the lead
makes the seed elsewhere with TotalSegmentator 2.18.0 on the CT
(`ImageCAS-X/cases/ImageCAS__0855.nii.gz` in Girder):

```sh
TotalSegmentator -i ImageCAS__0855.nii.gz -o seed.nii.gz -ta coronary_arteries --ml -d cpu -nr 4 -ns 4
```

then copies `seed.nii.gz` to janus and, on janus as the deploy user:

```sh
export GIRDER_MONGO_URI=mongodb://127.0.0.1:27017/girder
~/Asclepius/.venv/bin/segqueue14-benchmark seed --seed-file seed.nii.gz          # dry run: grid and size
~/Asclepius/.venv/bin/segqueue14-benchmark seed --seed-file seed.nii.gz --apply
```

It refuses a mask that is not on the CT's grid or is empty.

**What else it touches.** The training export (`segqueue14-export`) always
leaves benchmark reads out and says how many; `segtrain convert` skips any
`annotator_benchmark_*` read and the trainer's guard refuses one. The hourly
backup includes its submissions and its seed like any other.

## Annotation quality report (#296)

The *SegQueue14 on janus* step `quality-report` runs `segqueue14-report quality`.
It is **read-only**: plain `find` queries on SegQueue14's collections (no model
is instantiated for the pool figures, so no index is created either) and reads of
the stored files from the assetstore, linked rather than copied; it writes nothing
to Mongo or the assetstore. It runs at nice 19 / ionice idle. The only argument is
`--limit=<N>` (default 100): how many of the newest reads have their files opened
for the seed and overlap figures (`0` opens none). Everything else is from the
database, over every pool read.

Per annotator (pool reads; the benchmark is left out and shown at the end as
`benchmark-status` prints it): reads submitted, approved, sent back, under review,
revised by a reviewer, median time; pair agreement from the stored pair scores
(mean, median, range, per class, pairs below the `duplicate_mean_dice_flag`);
flags by reason; the mean fraction of the seed each class keeps, reads with two or
more near-copies of the seed and reads likely submitted untrimmed (two or more
classes keep > 90% of the seed, D39); overlap between classes; empty classes.
Then assignments by state (overall and per login), a check that each pool case's
`approvedCount` equals its number of approved assignments (mismatches counted,
a few named), the project totals (cases with 0, 1, 2+ reads; pairs scored) and a short
list of reads worth a reviewer's eye, by case name and login only.

The step needs the plugin installed from a `main` that has it (the `install`
step): `segqueue14-report` is a new entry point. On janus by hand, as the deploy
user: `nice -n 19 ionice -c 3 ~/Asclepius/.venv/bin/segqueue14-report quality [--limit N] [--json]`.

## Readers report (#334)

The *SegQueue14 on janus* step `readers-report` runs `segqueue14-report readers`, at
nice 19 / ionice idle; `args` is nothing or `--min=<1 or 2 digits>` (default 3). It is
read-only: plain `find` queries, nothing written to Mongo or the assetstore.

It lists every case, pool or benchmark, with at least `--min` distinct annotator
logins across its assignments: the case's `replicasWanted`, `activeCount`,
`approvedCount`, whether it is the benchmark, and one row per assignment (oldest
first: login, state, claimed / submitted / decided in US Eastern time,
`releaseReason`, whether a read exists and whether it was reopened, #315). Each case
gets one **cause**, the mechanism that freed the slot each extra annotator (past
`replicasWanted`) came in through: `return-to-pool` (the assignment has a
`reviewerId`), `expired` (the sweep's `releaseReason`), `release` (any other
release), `reopen` (a reopened read later released or expired), `benchmark` (D43,
on purpose), or `other/unexplained` (no slot freed before the extra was claimed:
counter drift, a race or the D36 consolidation). Then totals per cause, the cases
with 3+ submitted annotator reads, the unexplained cases in full, and every case
whose `activeCount` is not its number of open assignments (`segqueue.states`
`ACTIVE_STATES`). Case names and logins only.

After the merge to `main`: `install`, then `readers-report`.

## Reopening an annotator's own reads (#315)

The *SegQueue14 on janus* step `reopen` runs `segqueue14-reopen`; `args` is exactly
`--login=<one login> --submitted-before=YYYY-MM-DD`. Run `reopen` first (a dry run:
it lists each matching case, its state, when it was submitted and whether a
reviewer holds it), then `reopen --apply`.

It takes that login's pool assignments still `submitted` or `under_review` whose
latest submission was made before midnight US Eastern on that day; never an
approved one, the benchmark (D43), or anyone else's. Each goes back to the
annotator's queue (`assigned`, a fresh lease, attempt + 1) and is served before any
new case, outside the quota. Any reviewer claim ends, and a reviewer can no longer
act on the old read. The old submission is kept, marked `reopenedAt`, and left out
of the quality report, pair scoring and the export until the resubmission replaces
it. The case thread gets a note (no login named: the pair partner can read it).
Running `--apply` again changes nothing.

The annotator needs SegQueue14 **0.19.0** (protocol 19): it opens the case from
their submitted read, every class whole (D39). An older module is told to update
when it opens or submits such a case; nothing else changes for it. The step needs
the plugin installed from a `main` that has it (the `install` step):
`segqueue14-reopen` is a new entry point.

## Annotators revising their own reads: "My submissions" (plugin 0.6.0)

No step to run: the self-service form of the reopen above. SegQueue14 **0.22.0**
(protocol 20) has a folded *My submissions* line in the Case section listing the
annotator's own reads that are `submitted` or `under_review` (never approved ones),
newest first, each with one *Revise* (`GET /segqueue14/mine/submissions`,
`POST /segqueue14/assignment/:id/recall`, `recall.py`). Revise reopens the read
through the same `reopenOne` as `segqueue14-reopen`: the old submission is marked
`reopenedAt` and leaves the export, quality report and pair scoring until the
resubmission, the lease is fresh with no heartbeat (#341), the case's `activeCount`
does not move, and the case thread gets a note naming no login.

Refused (and shown disabled, with the reason, in the list): someone else's
assignment, an approved read, the benchmark (D43), a read a reviewer has claimed
("A reviewer is looking at this case now."), and while the annotator holds another
open case ("Finish or release your current case first."). A reviewer's claim and a
recall at the same moment are settled by the guarded state update: one wins, the
other is refused. A recall never costs the read: *Release* on a recalled case that
was not resubmitted puts the submitted read back exactly as it was (state, review
flags, `reopenedAt` cleared), and the sweep does the same if the fresh lease runs
out. Deploy the server before the module reaches `main`: a 0.22.0 module on an older
server hides the section; modules 0.17-0.21 never call the new routes.

## Defect cases and the case search (plugin 0.7.0, protocol 21)

No step to run beyond `install`. A reviewer or admin can mark a case **defect** from
the reviewer's case list in SegQueue14 **0.23.0** (`POST /segqueue14/review/case/:id/defect`
with an optional `reason`; `DELETE` the same path unmarks). A defect case:

* is never served by `/next` nor hand-assigned: `Case14.SERVABLE_QUERY` leaves out
  `defect: true`, so `claimNext`, `claim` and the reviewer's *Assign* all skip it,
  even when it is the only servable case. Unmarking makes it servable again under the
  normal rules;
* keeps everything: assignments, submissions, scores, notes, files, `activeCount` and
  `approvedCount` are untouched. Whoever holds it when it is marked keeps it and can
  finish; their own read can still be recalled ("My submissions") or reopened
  (`segqueue14-reopen`), and reviewers approve it as usual;
* records who and when on the case (`defectBy`, `defectAt`, `defectReason`; every
  mark and unmark in `defectHistory`), and the case thread gets a note naming no
  login;
* is refused for the annotator benchmark (D43), with a message saying so.

`GET /segqueue14/review/cases` takes `name` (a case-insensitive substring, matched
literally) and `defect=true`, both in the query, so they cover every page; each row
says `defect`, `defectReason`, `defectBy` (a login), `defectAt` and `holders`.
`/segqueue14/stats` and `segqueue14-report quality` count defect cases.
`segqueue14-export` exports them exactly as before and writes `defect` /
`defectReason` into `<case>/read.json` and the manifest's `defect_cases`, so research
can choose.

Deploy the server before the module reaches `main`: a 0.23.0 module on an older server
hides *Defect only* and *Mark defect* (the search box works on any server); modules
0.17-0.22 (protocols 17-20) keep working and never see the route.

## Reviewers read the case thread (plugin 0.7.1, protocol 21)

No step to run beyond `install`. `GET /segqueue14/case/:id/note` now lets a reviewer
or an admin read a case's note thread without being in the annotator group; until
0.7.1 a reviewer-only account got 403 `not_an_annotator`. Annotators keep the old
rule (only cases they have worked on), and `POST` (adding a note) still requires an
annotator. Module **0.24.1** shows the thread under *Case notes* while a submission
is open for review; against a 0.7.0 server it works for reviewers who are also
annotators and shows an empty thread, quietly, for reviewer-only accounts. Older
modules never call the route as a reviewer.

## A quiet client keeps its case (plugin 0.7.3, D59)

No step to run beyond `install`. Until 0.7.3 the hourly sweep also took back an open
assignment after `stale_heartbeat_hours` (72 h) with no heartbeat from its client,
inside the 7-day lease: an annotator who closed Slicer for three days lost the case,
and the local draft went when they opened their next one. Now the lease is the only
automatic return. `lastHeartbeat` is still recorded, for the reports, and
`stale_heartbeat_hours` in the stored `segqueue.policy` setting is ignored whatever
its value; there is no need to change it. Old `no heartbeat for ...` releases still
read as expired in the readers report. The Slicer module is unchanged.

## Extended reads scored before D47: `rescore-extended`

`segqueue14-score --rescore-extended` (#326) scores again every extended read scored
before PDA, PLB and SN went to the vessel they leave (D47); it replaces the stored
score only (no review or approval changes). The *SegQueue14 on janus* step
`rescore-extended` (#334) is its dry run (`--dry-run`: lists, changes nothing);
`rescore-extended --apply` rescores. Both run at nice 19 / ionice idle and take no
other arguments. After the merge to `main`: `install`, `rescore-extended`, and if the
count reads right, `rescore-extended --apply`.

## Restoring reopened reads the sweep expired (D48)

Before 0.5.1 a reopened read (#315) kept its first attempt's heartbeat, and the next
hourly sweep expired it and re-pooled the case. The *SegQueue14 on janus* step
`restore-reopened` runs `segqueue14-restore-reopened`; `args` is exactly
`--login=<one login>`. Run `restore-reopened` first (a dry run: each case, when the
read was submitted, reopened and expired, and the sweep's reason), then
`restore-reopened --apply` -- only on the lead's word.

It takes that login's assignments reopened and then expired by the sweep, with no
read resubmitted since; never one the annotator released, one a reviewer returned to
the pool, or anybody else's. For each, the original read counts again (its
`reopenedAt` is cleared: export, quality report, pair scoring), the assignment is
`submitted` again and in the reviewers' queue, the case's `activeCount` goes up by one
(the case keeps the reads made since: three, which D48 accepts), and the case thread
gets a note naming no login. The annotator is not sent the case again. Running
`--apply` again changes nothing. A new entry point: `install` from a `main` that has
it first.

## Bradensbay branding of Girder's web UI: `branding`

The Girder web UI on janus (janus.bradensbay.com) carries the Bradensbay name and
colour through **Girder's own settings**; Girder's web client is not forked or
patched. The *SegQueue14 on janus* step `branding` runs
`python -m girder_segqueue14.branding` from `~/Asclepius-sq14` (no install, no
restart); it takes no `args`. Run `branding` first (a dry run), then
`branding --apply` on the lead's word.

| Setting | New value | Girder 5 default | Where Girder shows it |
|---|---|---|---|
| `core.brand_name` | `Bradensbay` | `Girder` | header, front page, browser tab title, API docs, e-mails |
| `core.banner_color` | `#0A2540` | `#3F3B3B` | header background (Girder picks white text on it) |

The values come from the repository: the name as every logo file spells it
(`aria-label="Bradensbay"` in `slicer/SegQueue/Resources/Logo/bradensbay-*.svg`) and
the Bradensbay navy, the dark fill of those marks and wordmarks (the teal `#16BFB2` is
the accent). `tests/test_segqueue_server14_branding.py` checks both against the files.

Checked against Girder 5.0.0 to 5.0.23 (the plugin pins `girder>=5,<6`); the step
prints the installed version first and refuses any other major. Girder 5 has **no
logo, favicon or header-image setting** (its favicon and mark are static files of the
web client), so the Bradensbay mark and wordmark are not used. `core.contact_email_address`
and `core.privacy_notice` are left at what they are: the repository names no contact
address or privacy page for Bradensbay.

- **Dry run** (`branding`): for each setting, the value Girder answers now (and whether
  it is stored or Girder's default) and the new value; then the old stored values.
  Nothing is written.
- **`branding --apply`**: checks both values with Girder's own validators, then writes
  only the ones that differ through Girder's `Setting` model, and prints the old
  values and the command that puts them back. Running it again prints
  `already Bradensbay-branded; nothing to change` and writes nothing. No other setting,
  user, group or file is touched.
- Both end with what the running Girder serves at `/api/v1/system/public_settings`.
  Girder 5 caches no settings unless `core.cache.enabled` is on, so a browser reload
  shows the change. If the line still shows the old values, a
  `GIRDER_SETTING_CORE_BRAND_NAME` / `GIRDER_SETTING_CORE_BANNER_COLOR` environment
  variable in Girder's service overrides the database, or the cache is on; restart
  Girder only then, by hand.

**Undo.** `--apply` prints, e.g. for a database that held neither:

```text
[branding] to put the old values back: python -m girder_segqueue14.branding --restore='{"core.banner_color": null, "core.brand_name": null}'
```

`null` means "not stored": the key is unset and Girder's default comes back. Run it on
janus as the deploy user, from the same checkout:

```sh
cd ~/Asclepius-sq14 && PYTHONPATH=server ~/Asclepius/.venv/bin/python -m girder_segqueue14.branding \
    --restore='{"core.banner_color": null, "core.brand_name": null}'
```

`--restore` accepts only these two keys. An admin can also set both back in Girder's
*Admin console -> Server configuration* (Brand Name, Banner Color).

## Girder's minimum upload chunk size: `upload-chunks` (run once)

**Symptom.** Annotators submitting a read over 768 KiB (extended 21-class reads, as a
rule) get *Chunk is smaller than the minimum size. (HTTP 400)*; from module 0.25.3
on, *The server refused the upload's chunk size (a server setting)...*. Their work is
kept locally.

**Cause.** janus's nginx keeps `client_max_body_size` at 1 MiB, so since 0.23.1 the
module uploads in 768 KiB chunks, halved on HTTP 413 down to 64 KiB. Girder 5 refuses
every chunk but the last that is under `core.upload_minimum_chunk_size`, 5 MiB by
default (`checkUploadSize` in `girder/utility/abstract_assetstore_adapter.py`). With
1 MiB in front and 5 MiB behind, no chunk size works for a file over 1 MiB. That
minimum is S3's floor for multipart parts; janus's **filesystem** assetstore appends
each chunk to a temporary file and needs none.

**Fix.** The *SegQueue14 on janus* step `upload-chunks` runs
`python -m girder_segqueue14.upload_chunks` from `~/Asclepius-sq14` (no install, no
restart); it takes no `args`. **`install` does not run it**: run it once, `upload-chunks`
(a dry run) and then `upload-chunks --apply`, on the lead's word. Girder 5 reads the
setting from the database on every chunk (no cache unless `core.cache.enabled`), so
the running Girder uses it at once; annotators just submit again.

| Setting | New value | Girder 5 default |
|---|---|---|
| `core.upload_minimum_chunk_size` | `0` | `5242880` (5 MiB) |

- **Refuses** (exit 2, nothing written) unless **every** assetstore is a filesystem
  assetstore (Girder type 0), naming any that is not: on S3 the minimum must stay.
  Also refuses a Girder that is not 5.x, or one without this setting.
- **Dry run** (`upload-chunks`): the assetstores, the value Girder answers now (and
  whether it is stored or Girder's default) and the new value. Nothing is written.
- **`upload-chunks --apply`**: checks the value with Girder's own validator, writes it
  only if it differs, and prints the old value and the command that puts it back.
  Running it again prints `already 0; nothing to change` and writes nothing. No other
  setting is touched.
- If annotators still get the 400 after `--apply`, a
  `GIRDER_SETTING_CORE_UPLOAD_MINIMUM_CHUNK_SIZE` environment variable in Girder's
  service overrides the database, or `core.cache.enabled` is on; remove the variable
  or restart Girder, by hand, only then.
- **nginx stays at 1 MiB.** With the minimum at 0 every chunk the module sends (768
  KiB, or 384/192/96/64 KiB after a 413) is accepted, so the proxy limit need not
  change. Raising `client_max_body_size` instead would not help alone: Girder would
  still refuse any non-final chunk under 5 MiB.

**Undo.** `--apply` prints, for a database that held no value:

```text
[upload-chunks] to put the old value back: python -m girder_segqueue14.upload_chunks --restore='{"core.upload_minimum_chunk_size": null}'
```

Run it on janus as the deploy user, from the same checkout (`null` unsets the key and
Girder's 5 MiB default comes back, and with it the HTTP 400 above):

```sh
cd ~/Asclepius-sq14 && PYTHONPATH=server ~/Asclepius/.venv/bin/python -m girder_segqueue14.upload_chunks \
    --restore='{"core.upload_minimum_chunk_size": null}'
```

Girder's *Admin console -> Server configuration* shows the value (*Upload minimum
chunk size*) but does not let it be edited; use this step. CI checks both sides against a real Girder with its
default minimum (*The real client against a real server*, `tests/segqueue14_upload_chunks_e2e.py`):
the module's real `uploadFile` fails with exactly this 400, and after this step's
`--apply` succeeds with the stored file's checksum matching, also behind a proxy that
forces the chunk down to the 64 KiB floor.

## Exports before #331: was a reviewer's correction left out?

Before #331, `segqueue14-export` wrote the *annotator's* read of an approved
assignment even when a reviewer had corrected it (`review/:id/revise`): the
correction never reached training. From #331 on it writes the newest reviewer
revision, and `read.json` / the manifest's `exported_reads` say which
(`exportedRole: reviewer|annotator`); the run prints how many were revisions.

Which approved assignments have a revision -- read-only: the *SegQueue14 on janus*
step `revisions-check` (#334) runs `segqueue14-report revisions` at nice 19 / ionice
idle and prints the same count and case names. By hand on janus, the same query:

```sh
mongosh --quiet girder --eval '
  const ids = db.segqueue14_submission.distinct("assignmentId",
    {authorRole: "reviewer", reopenedAt: null});
  const rows = db.segqueue14_assignment.find(
    {_id: {$in: ids}, state: "approved"}, {caseId: 1}).toArray();
  print(rows.length + " approved assignment(s) with a reviewer revision");
  db.segqueue14_case.find({_id: {$in: rows.map(r => r.caseId)}}, {name: 1})
    .forEach(c => print(c.name));'
```

`0` means no export was affected. Otherwise, a case named there that is in an
earlier export's `manifest.json` (and whose `read.json` has no `exportedRole`) was
exported from the annotator's read; export again and replace it.

## Annotator activity for reviewers (plugin 0.8.0, protocol 22, D63)

No step to run beyond `install`; **the deploy waits for the lead** (D63). What it adds:

* Three new Mongo collections, created on first use: `segqueue14_activity`
  (append-only login, heartbeat and case-open events), `segqueue14_session` (one
  document per session) and `segqueue14_draft` (the latest draft per open
  assignment). No password, token or key is stored: logins, times, counts, case ids
  and the module version.
* A new admin-only folder, `SegQueue/drafts/`, created on the first draft upload.
  It holds at most one draft per open assignment; a draft is deleted when its
  assignment is submitted, released or expires (and when a recalled read is put
  back).
* New routes: `POST session`, `POST session/heartbeat`, `POST assignment/{id}/open`,
  `POST assignment/{id}/draft` (annotators), and `GET activity/annotators`,
  `GET activity/annotator/{login}`, `GET activity/draft/{id}` and `.../download`
  (reviewer group or admin; anyone else gets 403).

Existing routes answer exactly as before. `assignment/{id}/heartbeat` takes an
optional `activeSeconds` and now also counts as time online, from any module. A
protocol-21 module (0.25.x) never calls the new routes; a protocol-22 module
(0.26.0) records nothing and hides the reviewer section against a 0.7.x plugin.

To remove the data: `db.segqueue14_activity.drop(); db.segqueue14_session.drop();
db.segqueue14_draft.drop()` and delete `SegQueue/drafts/` in the Girder web UI.

## The Inference Engine plugin (D66)

The Inference Engine (issue #445) is a separate Girder plugin, `girder-inference`
(`server/girder_inference/`, REST prefix `/api/v1/inference`), in the same Girder.
The `install` step installs it after the repository root and `girder-segqueue14`, and
checks it only once SegQueue14 answers: if it does not load, the step stops saying
SegQueue14 is fine. Its load failures are logged, never raised, so it cannot take
SegQueue14 down. **The janus deploy waits for the lead's word (D66)**, so do not run
`install` on janus once it is on `main` until then. Rollback: `INFERENCE_DISABLE=1`
in Girder's environment, or the `inference-off` step (uninstalls it, restarts Girder,
keeps its data). Users, model registration, the version settings and what is logged:
[server/girder_inference/DEPLOY.md](../girder_inference/DEPLOY.md).

## Rollback

Nothing below touches the live SegQueue: SegQueue14 never wrote to `segqueue_*`, the
`SegQueue` collection, the live groups or `segqueue.*` settings.

**Switch it off (seconds, reversible):**

```sh
sudo systemctl stop segqueue14-worker
sudo systemctl edit segqueue-girder     # add: [Service]  Environment=SEGQUEUE14_DISABLE=1
sudo systemctl restart segqueue-girder
```

`/segqueue14` returns 404; all SegQueue14 data stays where it is.

**Uninstall:**

```sh
sudo systemctl disable --now segqueue14-worker && sudo rm /etc/systemd/system/segqueue14-worker.service
~/Asclepius/.venv/bin/python -m pip uninstall -y girder-segqueue14
sudo systemctl daemon-reload && sudo systemctl restart segqueue-girder
journalctl -u segqueue-girder --since -2min | grep 'Loaded plugin'   # only "segqueue"
```

The `segqueue14` package left inside the root install is inert (nothing imports it);
reinstall the root package from the previous commit to remove it too.

**Purge the data (irreversible, optional):** only after an uninstall, and only if the
project lead decides SegQueue14's reads are not wanted. The CT volumes are in the
`SegQueue` collection and are **not** affected -- never delete that collection.

```sh
mongosh mongodb://127.0.0.1:27017/girder --eval '
  ["segqueue14_case","segqueue14_assignment","segqueue14_submission","segqueue14_review","segqueue14_note",
   "segqueue14_activity","segqueue14_session","segqueue14_draft"]
    .forEach(c => db.getCollection(c).drop());
  db.setting.deleteMany({key: /^segqueue14\./});
  db.user.updateMany({}, {$unset: {segqueue14Quota: ""}});'
```

then delete the `SegQueue14` collection and the two `segqueue14-*` groups in the
Girder web UI (Collections / Groups). That removes prelabels and SegQueue14
submissions from the assetstore; nothing else.

## Things to know

* **janus runs Girder from `~/segqueue-data/segqueue.sh`, not systemd** (2026-10-17).
  `segqueue-girder.service` / `segqueue-mongod.service` are installed but must stay
  stopped: started beside the launcher they crash-loop on the occupied port and
  dbpath (one did for ~20 min on 2026-10-16). The deploy script detects which one
  serves and restarts that way. The launcher does not start `segqueue14-score`;
  after a reboot run the `worker` step.

* **`segqueue14-export` leaves the D27 sealed pool cases out** (150 patients + 20
  ImageCHD report-only, `configs/segqueue14/sealed-pool-2026-10.json`) and prints how
  many. It needs the seal file: run it from the `~/Asclepius-sq14` checkout, or pass
  `--seal-file ~/Asclepius-sq14/configs/segqueue14/sealed-pool-2026-10.json` (or set
  `SEGTRAIN_POOL_SEAL`). A missing or altered file stops the export. `--acceptance-scoring`
  includes them, for acceptance scoring only. Annotators see no difference.
* If a live CT is ever deleted or re-ingested under a new file id, the SegQueue14 case
  that points at it fails to download (`case_file_missing`). Re-run
  `segqueue14-populate --update` after a live re-ingest.
* Packaged (Docker) deployments: the stock image installs only `./server[scoring]`.
  Going live there means adding `&& pip install "./server/girder_segqueue14[scoring]"`
  to `deploy/Dockerfile` and a `worker14` service running `segqueue14-score`; neither
  is done yet, so the live image is unchanged.
