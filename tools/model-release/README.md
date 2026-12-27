# model-release: package, upload, register and tag a trained model (#447, D66)

This tool releases a trained nnU-Net model to the **Inference Engine** (#444). It runs in three steps, and each one refuses rather than guesses.

| Step | Who runs it | Where | Writes |
|---|---|---|---|
| `model-release package <name>` | agents (via `trillium-run`) or the lead | where the weights are: Trillium | the bundle zip, its `.sha256`, `model.json`, a package log |
| `model-release upload <bundle.zip>` | **the lead**, or on the lead's word | Trillium if its login nodes reach janus over HTTPS, else the lead's computer | `Models/<name>/<version>/<name>-<version>.zip` on janus, registered with `POST inference/models` |
| `model-release tag <name> <version>` | **the lead** dispatches the *Model release* workflow | GitHub Actions | the `model-<name>-v<version>` tag and a GitHub release with `model.json` and the sha256, **never weights** |
| `model-release deprecate <name> <version>` | **the PM** via `trillium-run`, on the lead's word (#495) | Trillium | the release's `status` on janus: `deprecated`, for good |

**Every release is on the lead's word** (#444). Writing a `models/<name>.toml` releases nothing.

Run it from a checkout with `tools/model-release/model-release …`, which needs no install, or with `model-release …` after `pip install -e .`. The tool uses only the standard library, plus numpy for the repository's case-name helpers. It needs Python 3.9 or later, and Python 3.9 or 3.10 also need `tomli`.

## `models/<name>.toml`

One file per model holds every decision about a release:
- name and version (semver);
- title and description;
- labels and colours (`[r, g, b]`, integers 0 to 255, #445's validator);
- `decode`, which must be a decoder built into the module: `argmax`, or `fg_threshold` (D69,
  Janus 1-L) with its threshold in `[decode_params]` (`t = 0.35`) and `min_module_version` at
  least `0.2.0`. `decode_params` goes into model.json only when the toml has it;
- the license, `min_module_version` and `min_vram_gb`;
- the `[model]` fields: nnU-Net version, dataset, trainer, plans, configuration and folds, and
  for a model trained with a custom trainer `network_trainer = "nnUNetTrainer"` (#494, below);
- the `[ledger]` training splits, and for Janus 0 and its fine-tunes the JA6 exception (`ja6_exception`, `fine_tuned_from`; D71, below);
- the model card text, under `[card]`.

Unknown keys are refused. See `models/janus0.toml` and `models/janus1l.toml`.

**No dataset names in user-facing text (D75).** The title, description, license, `[card]` and
`[labels]` must not name ImageCAS or ImageCAS-X: say "a public coronary CTA dataset" instead.
TOML comments and the `[model]`/`[ledger]` fields may. `tests/test_model_user_text.py` enforces it,
on the TOMLs and on the card and release notes rendered from them.

**A new release means bumping `version` in a PR.** A version that already has its tag, or a bundle already in `--out`, is refused.

## `package`

```sh
export nnUNet_results=$SCRATCH/janus0/nnunet_results          # the results root
export nnUNet_preprocessed=$SCRATCH/icx4/nnUNet_preprocessed  # where [ledger] splits lives
tools/model-release/model-release package janus0 --out $SCRATCH/model-release
```

It reads `nnunet_results/<dataset>/<trainer>__<plans>__<configuration>/`. It refuses if any of these is missing:
- `plans.json`, `dataset.json` or `dataset_fingerprint.json`;
- any `fold_N/checkpoint_final.pth` listed in `folds`.

Next it checks the **training ledger** (below). Then every `fold_N/checkpoint_final.pth` goes through the shared **pickle scan**, `inference_bundle.scan_checkpoint` from #450 (D66 decision 2 on #444). A `.pth` is a pickle, and the scan refuses any global reference outside an allowlist without loading anything. The file set the bundle must hold (`required_files`) and the path rules (no `:`, no code) also come from `inference_bundle`, the module the server checks with at registration. **The TOML's `labels` must equal the model's own `dataset.json`** (D68): every non-zero label value, with its name, and nothing else (`ignore` is left out). Two labels swapped or one left out is a refusal, from `inference_bundle.label_mismatch`, the same check the server runs at registration and the module runs on its cache. Then it writes the zip. Each file is read once and hashed as it's written. The zip goes to a `.partial` file, is re-read and verified against `model.json`, and only then is renamed. Packaging is reproducible: the same inputs and `--released-at` give the same sha256.

**`network_trainer` (#494).** The module's nnunetv2 is stock and a bundle holds no code, so a
checkpoint that names a custom trainer (`nnUNetTrainerICX4`, `nnUNetTrainer_janus1l`) cannot be
loaded as it is. With `[model] network_trainer = "nnUNetTrainer"`, `package` builds the network
with the trainer's `build_network_architecture` and with nnU-Net's stock `nnUNetTrainer`, for this
model's plans and configuration, as nnU-Net's predictor does, and refuses unless both give the same
network class and the same `state_dict` keys and shapes. Only then does `network_trainer` go into
model.json, and the module (0.5.0 or newer, so `min_module_version` must be at least `0.5.0`)
builds the network with the stock class. The check needs torch and nnU-Net (the icx14 venv as
`MODEL_RELEASE_PYTHON`). The trainer is found as for training: nnU-Net's own package (Janus 0's
`nnUNetTrainerICX4` is in the icx4 venv's, copied by `./icx4`), then `$nnUNet_extTrainer`, which
defaults to this checkout's `src/segtrain/nnunet_ext` (Janus 1-L, 1-F). What was compared goes in
the package log under `network_trainer`.

The bundle (the #444 contract):

```
model.json                       the manifest, with files: {path: sha256} for every other entry
MODEL_CARD.md                    from src/modelrelease/MODEL_CARD.md.tmpl and [card]
nnunet_results/<dataset>/<trainer>__<plans>__<configuration>/
    plans.json  dataset.json  dataset_fingerprint.json  fold_N/checkpoint_final.pth
```

It holds no code: a path that looks executable (`.py`, `.so`, `.pkl`, ...) fails the schema. `files` must be exactly the set above, the same set the shared `inference_bundle` requires, and no path may hold `:` (D66 decisions 1 and 3).

Beside the bundle, `--out` gets `<name>-<version>.zip.sha256`, `<name>-<version>.model.json` (a copy of the manifest, named per model so two models can share one `--out`) and `<name>-<version>.package.json`.

If origin can't be reached to look for an existing tag, `package` logs "unable to check origin" and checks the local tags only. janus still refuses a duplicate release.

### The release guard (`src/modelrelease/guard.py`)

**Never package a model trained on sealed or quality-0 labels, or on TotalSegmentator twins** (#444). The guard reads every train and val identifier in the model's nnU-Net `splits_final.json` (`[ledger] splits`, relative to `$nnUNet_preprocessed`, or `--splits`). It checks each one against the lists the repository already pins, through `janusm.guard` and `segtrain`.

It refuses:
- the A14 sealed 100;
- quality-0 cases;
- the D27 coronary pool seal, its A34 reserve and the D35 draws;
- the JA6 Janus-M seal and decision sets;
- held-out TotalSegmentator patients and their twins;
- PLOS-Peng2016 and the annotator benchmark;
- any name that maps to no case.

**The JA6 exception (D71).** The lead ruled Janus 0 and its fine-tunes releasable (D67, D69), though all 160 JA6 cases are in Janus 0's ledger. A model's TOML may name the exception with its decision number:

```toml
[ledger]
ja6_exception = "D67"          # one of D67, D69, D71
fine_tuned_from = "janus0"     # only for a model fine-tuned from Janus 0 (janus1l)
```

The guard accepts it only for `janus0` and for a model whose `fine_tuned_from` is `janus0`. Any other model naming it is refused, as is a decision number outside D67, D69 and D71. It lets through JA6 cases and nothing else: a case also in the A14 sealed 100 or quality-0 stays refused, and so do D27, TotalSegmentator twins, PLOS and the benchmark, for every model. The exception and every JA6 case it let through are listed under `ja6_exception` in `<name>-<version>.package.json`.

It doesn't refuse the ImageCAS-X val 80 or the open test cases. **The ledger must be this model's:** it must sit in a folder named `[model] dataset`, and it must name exactly `numTraining` cases (from the trainer folder's `dataset.json`). So a pass on some other model's ledger can't let a sealed case through. A missing or empty ledger is a refusal, and every refusal names the case and the reason. The pins it checked go into `<name>-<version>.package.json`. The open question on #447 is the full quality-0 list.

### On Trillium, through `trillium-run`

Agents package with `trillium-run model-release package <name>` (`tools/trillium-run/README.md`). It runs the command above in `$SCRATCH/asclepius/repo`, with the `[model_release]` env from the lead's trillium-run config:
- `nnUNet_results`;
- `nnUNet_preprocessed`;
- `MODEL_RELEASE_OUT`;
- `MODEL_RELEASE_PYTHON`, a Python with numpy, e.g. the icx14 venv's.

Agents then post the printed sha256 on the issue. `tag` is refused there (the workflow tags), and `upload`
and `deprecate` run there for the PM only, with the lead's key file (D72, #472, #495; `tools/trillium-run/README.md`).

Where the weights are:
- Janus 0: `$SCRATCH/janus0`;
- 1-L: `$SCRATCH/j1l`;
- 1-F: `$SCRATCH/janus1f`.

## `upload`

```sh
tools/model-release/model-release upload $SCRATCH/model-release/janus0-0.1.0.zip \
    --api-key-file ~/.config/model-release/janus-admin.key
```

1. It re-verifies the bundle against its `.sha256` and `model.json`, before any network call.
2. It asks `GET inference/models` whether `name@version` is registered (D68). With this bundle's sha256, it prints the record and stops: nothing is uploaded, so nothing is left in `Private`. With another sha256, it refuses before uploading.
3. With an **admin** API key and the core Girder API, it uploads `<name>-<version>.zip` into the admin's own `Private` folder (or `--folder-id`), in 768 KiB chunks. A chunk is halved on HTTP 413, down to 64 KiB, because nginx on janus caps a request at 1 MiB.
4. It registers the file with `POST inference/models`, which moves it into `Models/<name>/<version>/` (#445), and prints the registered record.

**The key** comes from `--api-key-file` or `$MODEL_RELEASE_GIRDER_KEY`, exactly one of the two. It is never printed, logged or written down, and never goes in the repository. Create it in Girder as an admin, and keep the file at mode 600.

**One uploader at a time** (#482). The whole run holds an exclusive, non-blocking `flock` on `<bundle>.upload.lock`
beside the bundle. A second run of the same bundle while one holds it exits 2 with "an upload of this bundle is
still running on <host>, pid N, since T" and touches nothing. The lock goes with the process, so a killed run
leaves none behind; the file itself stays (empty when no one holds it). Two uploaders at once interleave their
chunks into one file on janus, which is how the Janus 1-L upload of 2026-12-26 was corrupted. On Trillium,
`trillium-run` also runs the upload detached, so a dropped connection no longer leaves one running unseen
(`tools/trillium-run/README.md`).

**Resumable.** The upload id is kept in `<bundle>.upload.json` beside the bundle; it holds no key. Run the same command again after a dropped connection and it continues from Girder's offset. A multi-GB bundle at 768 KiB is a few thousand chunks.

**Only a proven file is reused.** Once the last chunk is in, `<bundle>.upload.json` holds the finished `file_id` next to the bundle's sha256. It is removed only after registering succeeds, so `--no-register` or a failed register can be followed by the same command. A file already in the upload folder is reused only when that state file names it with this sha256. Any other item with the bundle's name is refused ("remove it in Girder first"), even one of the same size: two packagings of one version differ only in `released_at`, so their sizes match, and a registration is permanent.

**The state file alone is never trusted** (#482). Before reusing the file the state names, `upload` asks janus
for its own sha256 of the stored bytes, `GET inference/files/<file id>/sha256` (admin only, girder_inference
0.2.0). On a server without that route it downloads the file and hashes it here instead (the same size again,
over the network). Only if that equals the bundle's sha256 is the file registered. If it differs, it refuses
(exit 2) with both hashes and the recovery below; nothing is registered. After a fresh upload it checks the
same way when janus has the route, and otherwise says so and relies on registering, which re-checks every
member of the zip against `model.json` (that is what caught the corrupt Janus 1-L file).

**An error answer cut short** (a chunk's 400 whose body the server closes early) is reported with its HTTP
status, never as an `IncompleteRead` traceback.

#### Recovering a bad upload

When `upload` says janus's copy "has sha256 …, not this bundle's …", the file in the admin's `Private` folder is
not the bundle and must go before the bundle is uploaded again. Two ways:

1. **`--discard-upload`** (the PM, through `trillium-run model-release upload <name> <version> --discard-upload`;
   or whoever runs `upload` directly). It deletes only the item whose one file `<bundle>.upload.json` names,
   only after it hashes that file on janus again and finds it is not the bundle, then removes the state file.
   A good copy is never deleted ("it is good, so nothing was deleted"), and neither is any item the state file
   does not name. Then run the plain `upload` again: it uploads afresh.
2. **By hand (the lead).** In Girder, as the admin whose key uploads: open your `Private` folder, find the item
   `<name>-<version>.zip` (its file id is the one in the message), and delete it. Then remove the state file
   beside the bundle, `$MODEL_RELEASE_OUT/<name>-<version>.zip.upload.json` on Trillium (agents never delete
   files there). Then the PM re-runs `trillium-run model-release upload <name> <version>`.

Neither touches a registered release: a release is never edited or deleted.

**Girder's chunk minimum.** If janus still has Girder's default `core.upload_minimum_chunk_size` of 5 MiB, every chunk is refused. The tool then says so and stops. The fix is the lead's one-time `deploy/segqueue14-deploy.sh upload-chunks --apply` (`server/girder_segqueue14/DEPLOY.md`).

**Re-running after a timeout** is safe:
- a release already registered with this sha256 is found in step 2, and nothing is uploaded;
- a 409 `duplicate_release` whose sha256 equals the bundle's counts as already registered;
- any other duplicate is refused.

A release is never edited or deleted.

**Where to upload from.** Try Trillium first. If a login node can't reach `https://janus.bradensbay.com` (outbound HTTPS from login nodes is the cluster's policy, not ours), copy the bundle, its `.sha256` and `<name>-<version>.model.json` to the lead's computer and upload from there. On the lead's computer, check `sha256sum -c <bundle>.sha256` first.

## `deprecate`

```sh
tools/model-release/model-release deprecate janus0 0.1.0 \
    --api-key-file ~/.config/model-release/janus-admin.key
```

It hides an old version in the Inference Engine module: janus's admin-only `PUT inference/models/<name>/<version>`
with `{"status": "deprecated"}`. The module then lists that version only when "Show older models" is ticked.
**It cannot be undone**: janus never makes a deprecated release current again. Deprecating is on the lead's word;
the PM runs it with `trillium-run model-release deprecate <name> <version>` (`tools/trillium-run/README.md`), which
uses the lead's key file on Trillium, so the PM never handles the key.

The key is read as for `upload` (`--api-key-file` or `$MODEL_RELEASE_GIRDER_KEY`), never printed or logged, and it
goes to janus over https only. Before changing anything it refuses (exit 2):
- a name that is not a model of this checkout (no `models/<name>.toml`, or one naming another model), or a version
  that is not semver;
- a version janus has not registered (it lists the registered ones);
- **the newest version of the model that is not deprecated** (by semver), so a model always keeps a version shown.
  Register a newer version first.

A version already deprecated exits 0 with "already deprecated" and sends nothing. Otherwise it prints the status
before, sends the change, reads `GET inference/models` again and prints the status after with janus's record. If
janus reports anything but `deprecated` after the change, it exits 1. A non-admin key exits 1 before any change.

The GitHub release of a deprecated version stays until the lead deletes it in the GitHub UI; the tag stays.

## `tag` and the *Model release* workflow

The tag is a public record that the model was registered on janus. The lead dispatches **Actions → Model release** with `name` and `version`, from `dev` or `main`. The workflow (`.github/workflows/model-release.yml`):
1. reads `GET inference/models` with the `INFERENCE_CHECK_API_KEY` repository secret, an API key of an `inference-users` member that the lead creates;
2. checks that `<name>@<version>` is registered and current;
3. rebuilds `model.json` from the registered record;
4. creates the annotated tag `model-<name>-v<version>` and a GitHub release holding only `model.json` and `<name>-<version>.zip.sha256`.

Locally, `model-release tag <name> <version>` is a dry run. It prints what the workflow would do, and with `--records-json` it reads a saved listing instead of janus. `--execute` is refused outside GitHub Actions.

## Tests

`pytest tests/test_model_release_package.py tests/test_model_release_upload.py tests/test_model_release_tag.py tests/test_model_release_deprecate.py tests/test_trillium_run.py` covers:
- packaging a tiny fake model;
- the sha256 checks and every refusal;
- the upload against a fake Girder, including resume, 413 halving and the chunk-minimum message;
- the lock, the server-side hash check (and its download fallback), `--discard-upload`, and an error body cut
  short (#482);
- registering;
- the tag dry run;
- `deprecate` against a fake janus: each refusal, success, a read-back that disagrees, and the key never in output,
  argv or a URL (#495).

`tests/test_inference_custom_trainer.py` (CI's end-to-end job: torch, nnU-Net 2.8.1, the toy model)
checks `network_trainer` against real nnU-Net: a matching trainer is packaged, a trainer with a wider
network is refused, the Janus 0, 1-L and 1-F trainers build the stock network, and a bundle whose
checkpoint names a trainer nobody has runs through the module's runner.
