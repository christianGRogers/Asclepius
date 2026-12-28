# trillium-run: agents run a fixed list of Trillium commands (D65)

Issue #439. Agents (PM, engineers, researchers) may run a **fixed list** of Trillium commands through **the lead's
own SSH connection**:

- The lead opens it with `trillium-login` and approves Duo once.
- An SSH `ControlMaster` connection then stays open on the lead's computer, with no idle expiry
  (`ControlPersist yes`) and keepalives every 15 s, until the network, sleep, a WSL shutdown or Trillium ends it.
  It logs its own life and end to `~/.local/state/trillium-run/master.log`.
- Agents reach that computer through Remote Control in the Claude desktop app. The lead approves each attach.
- Agents call only `trillium-run`, never `ssh`. The lead's key never leaves the lead's computer.

Four files, each short enough to read before installing: `trillium-run` (the wrapper), `trillium-login` (opens and
closes the connection), `trillium-askpass` (answers Duo's prompt for `trillium-login --push`), `install.sh`; on Windows, also the shims in `windows/`. (`dev/idle-drop-repro.py` is a local reproduction for #439, not
installed or used.) Python 3.9+, standard library only.

## Windows (WSL)

The lead uses Windows. OpenSSH for Windows has no `ControlMaster`, so `trillium-run` and `trillium-login` run
inside **WSL**, and two small shims let agents call them from Windows.

1. **Install WSL** (once, in PowerShell as administrator): `wsl --install -d Ubuntu`, restart, open *Ubuntu*
   from the Start menu and pick a Linux user name. Then, in that Ubuntu terminal:
   `sudo apt update && sudo apt install -y git python3 openssh-client`.
2. **Clone inside WSL** and run the installer there, in the Ubuntu terminal:
   ```sh
   git clone https://github.com/christianGRogers/Asclepius ~/Asclepius
   ~/Asclepius/tools/trillium-run/install.sh
   ```
   Use a clone inside WSL, not the Windows one under `/mnt/c`: it keeps the installed commands out of the folder
   agents work in (below).
3. **The key.** You log in today with `ssh -i <key in your Windows .ssh folder> <user>@trillium-gpu.scinet.utoronto.ca`.
   ssh in WSL refuses a key on `/mnt/c` (its files look world-readable), so `install.sh` asks for that key's
   path, `/mnt/c/Users/<name>/.ssh/<key>`, and **asks before** copying it into WSL's `~/.ssh` with mode 600. The
   key stays on your computer; it is never copied anywhere else.
4. **The Host block.** With no `~/.ssh/config` entry, `install.sh` asks for `HostName` (default
   `trillium-gpu.scinet.utoronto.ca`), your Trillium `User` and the `IdentityFile` (the copied key), and, after
   showing it, writes them into `~/.ssh/config` in WSL with `ControlMaster auto`, `ControlPath ~/.ssh/cm-%C`
   `ControlPersist yes`, `ServerAliveInterval 15`, `ServerAliveCountMax 8` and `TCPKeepAlive yes`. Your user name and key path go only into that file and the config, never into
   the repository.
5. **Login:** run `trillium-login` in the **Ubuntu (WSL) terminal** and approve Duo there.
6. **Remote Control folder.** In the Claude desktop app (Settings, Claude Code, Remote Control), share a
   **non-hidden Windows folder**, such as your Windows clone of this repository (`C:\Users\<name>\Asclepius`). Not
   your home folder, not a hidden folder, and not the WSL clone.
   Some note names under `vault/` are longer than Windows allows by default, so clone it with long paths on:
   `git clone -c core.longpaths=true https://github.com/christianGRogers/Asclepius` (Git for Windows).
7. **How the shims reach WSL.** Agents' commands on Windows may run in PowerShell, cmd or Git Bash rather than
   WSL, so they call a shim in `tools/trillium-run/windows/` of that Windows clone:
   - `trillium-run.cmd` (cmd, PowerShell) and `trillium-run` (Git Bash). Both run
     `wsl.exe -e trillium-run <the same arguments>`. `wsl.exe -e` starts no shell, and neither shim lets cmd or
     bash read an argument as a command: `&`, `|`, `%`, `^`, quotes and spaces arrive at `trillium-run` as text,
     and its allowlist refuses them (`tests/test_trillium_run.py`; the cmd one runs on a Windows CI runner).
   - `wsl.exe -e` reads no `~/.profile`, so `install.sh` offers (with sudo) to link `trillium-run` and
     `trillium-login` into `/usr/local/bin` in WSL too.
   - For the login: `trillium-login-push.cmd` and `trillium-login-status.cmd` (cmd, PowerShell) take no
     arguments and run `wsl.exe -e trillium-login --push` or `--status`; the Git Bash `trillium-login` accepts
     only `--push` or `--status`. Opening the connection yourself is done in the Ubuntu terminal.
   - `TRILLIUM_RUN_CALLER` is passed into WSL through `WSLENV`.
   - **The distribution.** Every shim runs `wsl.exe -d <distro> -e …`, with `<distro>` from the Windows
     environment variable `TRILLIUM_WSL_DISTRO`, default `Ubuntu`. So Docker Desktop making its own distribution
     WSL's default cannot send the shims there (#439). If your distribution has another name (`wsl --list`
     shows it, e.g. `Ubuntu-24.04`), set it once in PowerShell: `setx TRILLIUM_WSL_DISTRO Ubuntu-24.04`. Only
     letters, digits, `.`, `_` and `-` are accepted; anything else is refused (exit 2) before `wsl.exe` starts.

   ```bat
   set TRILLIUM_RUN_CALLER=swe #439
   tools\trillium-run\windows\trillium-run.cmd janus1l status
   ```
   ```sh
   TRILLIUM_RUN_CALLER="swe #439" tools/trillium-run/windows/trillium-run janus1l status    # Git Bash
   ```
   The log is in WSL: `tail -n 20 ~/.local/state/trillium-run/log.jsonl` in the Ubuntu terminal.

## What agents can run

| Command | Runs on Trillium |
|---|---|
| `trillium-run squeue` | `squeue -u $USER` with a fixed format |
| `trillium-run queue-info` | Why our jobs wait (#502), any caller, no arguments, read-only, `$USER` only: `squeue -u $USER --start` (Slurm's expected start and planned nodes; `N/A` while the backfill scheduler has no estimate yet), `sprio -u $USER` (each pending job's priority by factor), `sshare -U -u $USER` (raw and effective usage, fair-share factor) and `sinfo -p compute -o '%P %a %D %T'` (compute nodes per state). One that fails or is missing prints its error and the rest still run; the exit code is the first failure's |
| `trillium-run sacct [--since YYYY-MM-DD] [--job N]` | `sacct -X` with a fixed column list |
| `trillium-run janus1l status\|check\|prepare\|transfer\|predict\|train a1\|train a2` | `./janus1l <mode>` in `$SCRATCH/asclepius/repo/trillium/janus1l`, with the config's `[janus1l]` env. `check` runs **detached** (below), writing `$SCRATCH/j1l/check.txt` |
| `trillium-run janus1f status\|layout\|check\|prep\|train a1\|train a2\|predict a1\|predict a2` | `J1F_RUN=<run> ./janus1f <mode>` in `trillium/janus1f` (#438), with the config's `[janus1f]` env. `layout` (#303) writes 1-F's `layout.json` (the 620 + locked 100 CT paths, from `$SCRATCH/asclepius/cases` or `J1F_CASES`) in janus1f's work folder; it tests that 720 files exist and opens none. `check` runs **detached** (below), writing `check.txt` in the config's `J1F_WORK` when it sets one, else `$SCRATCH/janus1f`, where janus1f itself works |
| `trillium-run check-status janus1l` or `check-status janus1f` | whether that detached check runs, finished (and its exit code) or was lost, then the last 20 lines of its `check.txt` |
| `trillium-run janus1l collect <rule_t sha256>` | **The PM only** (D65 amended, 2026-12-25, #455): `JANUS1L_RULE_T_SHA256=<sha256> ./janus1l collect`, with the config's `[janus1l]` env. The argument must be 64 lowercase hex digits. Foreground: the launcher checks two hashes and the ledger, then submits the Slurm job and returns |
| `trillium-run janus1f collect` | **The PM only** (as above): `./janus1f collect` with the config's `[janus1f]` env. Runs **detached** like `check`, since it runs `sha256sum` over Janus 0 and the 100 Fir predictions on the login node before it submits; it writes `collect.txt`, `collect.exit` and `collect.pid` next to `check.txt` |
| `trillium-run collect-status janus1f` | the detached 1-F collect, as `check-status` does for the check: running, done (exit code) or lost, then the last 20 lines of `collect.txt` |
| `trillium-run log j1l/<file>` or `log janus1f/<file>` | the last 200 lines of a file in `$SCRATCH/j1l/logs/` or janus1f's `logs/` (under `J1F_WORK` when set, as every `janus1f/...` path here) |
| `trillium-run result <name>` | one small result file from the list in `RESULTS` (`j1l/rule_t.sha256`, `janus1f/check.txt`, `janus1f/check.exit`, `janus1f/collect.txt`, `janus1f/collect.exit`, `janus1f/fitcheck-a1.json`, ...) |
| `trillium-run git-pull` | `git pull --ff-only` of `$SCRATCH/asclepius/repo`, only on `dev`; prints the new HEAD |
| `trillium-run model-release package <name>` | `python3 tools/model-release/model-release package <name>` in `$SCRATCH/asclepius/repo` (#447), with the config's `[model_release]` env, in the foreground (below) |
| `trillium-run model-release upload <name> <version> [--discard-upload]` | **The PM only** (D72, #472): `model-release upload $MODEL_RELEASE_OUT/<name>-<version>.zip --api-key-file <MODEL_RELEASE_KEY_FILE> [--api-url <MODEL_RELEASE_API_URL>]` in `$SCRATCH/asclepius/repo`, after checking the key file and the zip on Trillium (below), **started detached** (#482). The key never passes through trillium-run |
| `trillium-run upload-status <name> <version>` | the detached upload, as `check-status` does for the check: running, done (exit code), lost or none, then the last 20 lines of `<name>-<version>.upload.txt` (#482) |
| `trillium-run model-release deprecate <name> <version>` | **The PM only** (#495): `model-release deprecate <name> <version> --api-key-file <MODEL_RELEASE_KEY_FILE> [--api-url <MODEL_RELEASE_API_URL>]` in `$SCRATCH/asclepius/repo`, after the same key-file checks as `upload`, in the foreground. **Cannot be undone** (below) |

**Always refused** (exit 2): anything else; any argument naming a data folder (`icx4`, `janus0`, the sealed lists,
`labels`, `imagesTr`, `nnUNet_raw`, `nnUNet_preprocessed`, `pred_fir`), except the model name of
`model-release package`, `upload`, `deprecate` and `upload-status` (below); `model-release tag` (the *Model release*
workflow tags); `model-release upload` and `deprecate` unless `TRILLIUM_RUN_CALLER` starts with `pm ` (D72); `s-train`,
`s-look`, the 1-F identity check and every other one-time look (the lead runs those by hand); `collect` unless
`TRILLIUM_RUN_CALLER` starts with `pm ` (D65 amended), and a 1-L `collect` without a well-formed sha256 or
a 1-F `collect` with any argument; a log or result that is a symlink,
or resolves outside its folder. Arguments are never a shell string: no pipes, globs, `;`, `&&` or redirection.

### `check` runs detached

`janus1f check` re-counts 620 labels on the login node and takes more than 10 minutes. In the foreground of the
ssh session it died with the connection (#439). So `trillium-run janus1f check` and `janus1l check` now start
the check on Trillium in its own session (`setsid nohup bash -c …`, stdin, stdout and stderr detached from ssh),
and return at once (exit 0, "check started detached on <node>, pid N"):

- its output goes to `check.txt`, and its exit code to `check.exit`, written last; `check.pid` holds the login
  node, pid and start time;
- `trillium-run check-status janus1f` prints `running`, `done` (`finished, exit N`), `lost` (the pid is gone
  but there is no `check.exit`: it was killed), `elsewhere` (started on another login node, which cannot be
  checked from this one) or `none`, then the last 20 lines of `check.txt`. It **exits** with the check's own
  code once it finished, **75** while it runs (or runs elsewhere), **1** for none or lost;
- `trillium-run result janus1f/check.txt` and `result janus1f/check.exit` read the two files;
- a second `check` while one runs is refused (exit 2).

Agents poll `check-status` every few minutes and post `check.txt` on the issue once it is `done`, as before.

### `model-release package`

`trillium-run model-release package <name>` packages a trained model as a #444 bundle (#447) on Trillium, where
the results are: in `$SCRATCH/asclepius/repo` it runs `python3 tools/model-release/model-release package <name>`,
in the foreground (packaging is a few minutes of hashing, well inside the connection's life).

- `<name>` is a model name (`[a-z][a-z0-9_-]`, at most 64 characters), the stem of `models/<name>.toml`. It is the
  one argument not checked for data-folder words, because a model may be named like one: `janus0` is the first.
  `model-release` and `package` themselves are still checked, and nothing else is accepted after the name.
- The env comes from the config's `[model_release]` table, the one table for both `package` and `upload`. It
  accepts only `nnUNet_results`, `nnUNet_preprocessed`, `MODEL_RELEASE_OUT` and `MODEL_RELEASE_PYTHON` (used by
  `package`), and `MODEL_RELEASE_KEY_FILE` and `MODEL_RELEASE_API_URL` (used only by `upload`, the PM's, D72,
  below). `MODEL_RELEASE_PYTHON`, if set, is the interpreter used instead of `python3` and must be an absolute
  path:

  ```toml
  [model_release]
  nnUNet_results = "/scratch/<user>/janus0/nnunet_results"
  nnUNet_preprocessed = "/scratch/<user>/janus0_ledger"
  MODEL_RELEASE_OUT = "/scratch/<user>/model-release"
  MODEL_RELEASE_PYTHON = "/scratch/<user>/venv/bin/python"
  MODEL_RELEASE_KEY_FILE = "/home/<user>/.config/asclepius/janus-admin.key"   # upload only
  # MODEL_RELEASE_API_URL = "https://janus.bradensbay.com/api/v1"           # upload only; the default
  ```
- **Janus 0 (D71, #469).** Its `package` values in that table on Trillium (the key file lines are as above):

  ```toml
  [model_release]
  nnUNet_results = "/scratch/croger/janus0/nnunet_results"        # what janus1l reads as $J0/nnunet_results
  nnUNet_preprocessed = "/scratch/croger/janus0_ledger"           # holds Dataset715_ICX4/splits_final.json
  MODEL_RELEASE_OUT = "/scratch/croger/model-release"
  ```

  `[ledger] splits` in `models/janus0.toml` is `Dataset715_ICX4/splits_final.json`, read relative to
  `nnUNet_preprocessed`. `package` takes no `--splits` through `trillium-run`, so the ledger must be at
  `$nnUNet_preprocessed/Dataset715_ICX4/splits_final.json`. The folder must be named `Dataset715_ICX4` (the
  ledger-is-this-model's check), and the file must name exactly `numTraining` cases from Janus 0's own
  `dataset.json` in the trainer folder (640: ImageCAS-X train 560 + val 80).

  `$SCRATCH/janus0` is Step T's copy: `nnunet_results` and the files its `SHA256SUMS` lists. It holds no
  `nnunet_preprocessed`. The icx4 run's `prepare.py` wrote the ledger as
  `<workdir>/nnunet_preprocessed/Dataset715_ICX4/splits_final.json`. If that file still exists on Trillium,
  copy it into the folder above. Whichever file you use, its sha256 must be
  `6b40dc23adc4296bc9ec4c94317aeaf15b5669fc0b611747d04583a72c6895c8`.

  If there is no copy, write the file the way `trillium/icx4/lib/prepare.py` does: one fold, the sorted
  ImageCAS-X train and val. Write it from `trillium-results/icx14/results/splits.json`, which is in the
  repository. `trillium-run` writes no files, so the lead runs this by hand on Trillium:

  ```sh
  mkdir -p /scratch/croger/janus0_ledger/Dataset715_ICX4
  cd $SCRATCH/asclepius/repo && python3 -c "import json; d = json.load(open('trillium-results/icx14/results/splits.json')); \
    json.dump([{'train': sorted(d['train']), 'val': sorted(d['val'])}], \
    open('/scratch/croger/janus0_ledger/Dataset715_ICX4/splits_final.json', 'w'))"
  sha256sum /scratch/croger/janus0_ledger/Dataset715_ICX4/splits_final.json   # 6b40dc23...6895c8
  grep numTraining /scratch/croger/janus0/nnunet_results/Dataset715_ICX4/nnUNetTrainerICX4__nnUNetResEncUNetPlans_60G_iso05__3d_fullres/dataset.json   # 640
  ```

  `package` checks the count itself: 640 names against `numTraining`, and it refuses any other count. In this
  repository, the release guard on that ledger refuses 160 of the 640 (the JA6 cases) without the exception.
  With `ja6_exception = "D67"` all 640 pass, and the 160 are listed under `ja6_exception` in
  `janus0-<version>.package.json`.

- **Janus 1-L (D69, D73, #475).** Its `package` values in the same table are 1-L's Dataset 718 folders, from
  `trillium/janus1l`'s config: the launcher works in `JANUS1L_WORK` (default `$SCRATCH/j1l`) and sets
  `nnUNet_results` and `nnUNet_preprocessed` to `nnunet_results` and `nnunet_preprocessed` there
  (`janus1l.prepare.paths`). With the default work folder:

  ```toml
  [model_release]
  nnUNet_results = "/scratch/croger/j1l/nnunet_results"           # Dataset718_Janus1L/nnUNetTrainer_janus1l__...
  nnUNet_preprocessed = "/scratch/croger/j1l/nnunet_preprocessed" # holds Dataset718_Janus1L/splits_final.json
  MODEL_RELEASE_OUT = "/scratch/croger/model-release"
  ```

  The table holds one model's folders at a time: switch these two lines between Janus 0 and Janus 1-L before
  each `package`. Its ledger is `Dataset718_Janus1L/splits_final.json`, written by `janus1l prepare` (two
  identical entries: the 620 of D45, val the 10 lowest-id tuning cases), so no copy is needed.
  `models/janus1l.toml` names `fine_tuned_from = "janus0"` and `ja6_exception = "D69"` (D71); any JA6 case
  the guard lets through is listed in `janus1l-<version>.package.json`.
  Dataset 718's `dataset.json` says `numTraining = 720` (the 620 plus the locked 100, predict only): the
  TOML's `predict_only = "locked100"` makes `package` accept 620 + 100, refuse a ledger holding any locked
  case, and record the list (count, ids sha256) in the package log (#480).
- `model-release tag` is **always refused**: tagging runs in the *Model release* workflow. `model-release
  upload` is the PM's only (D72), below.

### `model-release upload` (the PM only, D72)

`trillium-run model-release upload <name> <version>` uploads a bundle that `package` wrote, for a model the lead
has ruled releasable (D67, D69). It runs only when `TRILLIUM_RUN_CALLER` starts with `pm ` (as `collect`); for
anyone else it is refused before ssh. The PM then dispatches the *Model release* workflow to tag it.

- `<name>` is a model name (as for `package`) and `<version>` a semver version (`MAJOR.MINOR.PATCH[-pre]`,
  no `+build`), the contract's patterns. The one flag accepted is `--discard-upload` (below).
- The bundle is `$MODEL_RELEASE_OUT/<name>-<version>.zip` (`MODEL_RELEASE_OUT` unset: `model-release-out` in the
  repository, as `package`): it must be a plain file, no symlink, that resolves inside that folder.
- The key file is the config's `MODEL_RELEASE_KEY_FILE` (an absolute path on Trillium, no `..`). Before running,
  trillium-run checks **on Trillium** that it is a regular file, not a symlink, owned by the user, and mode `600`
  or `400`. Otherwise it refuses (exit 2) and nothing is uploaded.
- `MODEL_RELEASE_API_URL`, if set, is passed as `--api-url` and must be `https://` (no login, query or fragment);
  unset, `upload` uses its own default (janus).
- **The key never appears anywhere.** trillium-run never reads the file: only its path is in the command, passed
  as `--api-key-file`. `$MODEL_RELEASE_GIRDER_KEY` is unset before `upload` runs, so the key is in neither argv
  nor the environment, and `log.jsonl` records the command, with the path, never the key. `upload`'s own
  messages never contain it. The tests check this with a fake key.

#### It runs detached, one at a time (#482)

On 2026-12-26 the connection dropped at 55% of the Janus 1-L upload. trillium-run returned 3, but the upload
kept running on Trillium; a second run after the new login uploaded into the same file at the same time, and
the bytes on janus ended up interleaved from the two. So `upload` now runs like `check`:

- after the checks above (in the foreground: a refusal still exits 2 at once), it starts `model-release upload`
  in its own session (`setsid nohup`) and returns at once, exit 0: "<name>-<version>.upload started detached on
  <node>, pid N". A dropped connection no longer touches it;
- its output goes to `$MODEL_RELEASE_OUT/<name>-<version>.upload.txt`, its exit code to `<name>-<version>.upload.exit`
  (written last), and `<name>-<version>.upload.pid` holds the node, pid and start time;
- `trillium-run upload-status <name> <version>` prints `running`, `done` (`finished, exit N`), `lost`,
  `elsewhere` or `none`, then the last 20 lines of the output. It exits with the upload's own code once it
  finished, 75 while it runs (or runs on another login node), 1 for none or lost. Anyone may run it; it shows
  progress and messages, never the key;
- a second `upload` of the same bundle while one runs is refused (exit 2), here from the `.upload.pid` file, and
  by `model-release upload` itself, which holds a lock on `<bundle>.upload.lock` for its whole run (exit 2: "an
  upload of this bundle is still running on <host>, pid N, since T").

The PM polls `upload-status` every few minutes and posts the output on the issue once it is `done`.

#### A bad upload: `--discard-upload`

If `upload-status` shows `model-release upload` refusing because janus's copy has another sha256 than the
bundle (`tools/model-release/README.md`, "Recovering a bad upload"), the PM runs
`trillium-run model-release upload <name> <version> --discard-upload` (detached too). It deletes only the item
whose file the bundle's `.upload.json` names, and only after janus's sha256 of it is again found not to be the
bundle's; a good copy, or an item the state file does not name, is never deleted. Then the PM runs the plain
`upload` again, which uploads afresh.

### `model-release deprecate` (the PM only, #495)

`trillium-run model-release deprecate <name> <version>` hides an old version of a model in the Inference Engine
module, on the lead's word (D75: Janus 0 0.1.0 and Janus 1-L 0.1.0). It is janus's admin-only
`PUT inference/models/<name>/<version>` with `{"status": "deprecated"}`, and **it cannot be undone**. The module then
shows that version only when "Show older models" is ticked.

- It runs only when `TRILLIUM_RUN_CALLER` starts with `pm ` (as `upload`); for anyone else it is refused before ssh.
- Exactly two arguments, a model name and a semver version; no flag is accepted.
- The key file is checked on Trillium exactly as for `upload` (regular file, no symlink, owned by the user, mode
  `600` or `400`), and only its path goes into the command; `$MODEL_RELEASE_GIRDER_KEY` is unset first.
  `MODEL_RELEASE_API_URL`, if set, is passed as `--api-url`.
- It runs in the foreground (a few requests) and exits with `model-release deprecate`'s own code. That command
  refuses (exit 2) a model with no `models/<name>.toml`, a version janus has not registered, and the newest
  version of the model that is not deprecated, so a model always keeps one version shown. A version already
  deprecated exits 0 ("already deprecated"). It prints the status janus reports before and after.

The PM posts the output on the issue, then checks the module's model list.

#### The lead creates the key file on Trillium (once)

The key is a Girder **admin** API key from janus (in Girder: your account, *API keys*, create one). Only the lead
writes the file, and the PM never sees, holds or asks for the key. Keep it out of every shell history: read it
with `read -rs` (nothing echoed, nothing in the history) and write it with `printf`, a shell builtin, so it never
appears in a process list either. In a Trillium login shell:

```sh
umask 077
mkdir -p ~/.config/asclepius
read -rs -p "Girder admin API key: " K; echo
printf '%s\n' "$K" > ~/.config/asclepius/janus-admin.key
unset K
chmod 600 ~/.config/asclepius/janus-admin.key
ls -l ~/.config/asclepius/janus-admin.key      # -rw------- <you>; never cat it
```

Then set `MODEL_RELEASE_KEY_FILE` to that path in the `[model_release]` table of the config on the lead's
computer. To revoke, delete the API key in Girder and remove the file (`rm`); a replaced key is written the same
way.

### Exit codes

The remote command's own when it ran; **2** refused; **3** no open connection
("No open Trillium connection: run `trillium-login` and approve Duo"). `trillium-run` never prompts and never
logs in.

**3 also when the connection dies during a call.** When the master drops under a running command, ssh exits
255 ("mux_client_request_session: read from master failed: Broken pipe", or the master no longer answers) and
then tries a direct login, which `BatchMode=yes` stops at Duo at once: it cannot hang and cannot ask anyone
anything. `trillium-run` then prints "master died", logs the call with `"exit": 3, "ssh_exit": 255,
"master_died": true`, notes it in `master.log`, and **exits 3**, so the usual flow applies: notify the lead,
then `trillium-login --push`. A 255 with the master still answering and no such message is the remote
command's own exit code, and is passed through.

## Setup on macOS or Linux (once, on the lead's computer)

```sh
git clone https://github.com/christianGRogers/Asclepius ~/Asclepius      # or use your existing clone
~/Asclepius/tools/trillium-run/install.sh
```

`install.sh` asks for your SSH host alias for Trillium (if `~/.ssh/config` has a block for it, it checks
`ssh -G <alias>` with you), asks for your Trillium `$SCRATCH` and `JANUS0_COMPILE`, and writes
`~/.config/trillium-run/config.toml`. **Only if there is no block for that alias**, it asks for `HostName`
(default `trillium-gpu.scinet.utoronto.ca`), `User` and `IdentityFile`, and adds a `Host` block with those and
`ControlMaster auto`, `ControlPath ~/.ssh/cm-%C`, `ControlPersist yes` and the keepalives (`ServerAliveInterval 60`,
`ServerAliveCountMax 10`, `TCPKeepAlive yes`) to `~/.ssh/config`, after showing it
and asking. It links both commands into `~/.local/bin`. Read the config
it wrote: the `[janus1l]` and `[janus1f]` tables are the env each launcher gets; only the names listed in
`ENV_NAMES` are accepted. `J1F_FIR_LOOKS = "0"` is left commented: it is your statement to make (#438).

**Remote Control folder.** In the Claude desktop app (Settings, Claude Code, Remote Control), share a folder that
is **not** your home folder and **not** a hidden folder. A clone of this repository works, e.g. `~/Asclepius`.

**Windows:** see "Windows (WSL)" above.

## The daily flow

1. You: `trillium-login`, approve Duo. The connection then stays up with no idle expiry (below).
2. An agent asks to attach to your computer; you approve the attach.
3. The agent runs `TRILLIUM_RUN_CALLER="swe #439" trillium-run janus1l status` (and so on), and posts each job
   step's output on its issue, as you do today.
4. If the connection has dropped, `trillium-run` exits 3. Then either you run `trillium-login` again, or the agent
   starts it with a Duo Push (next section) after telling you first.

## An agent starts the login: `trillium-login --push`

**The order is fixed.**
1. A `trillium-run` call for an allowed command returns **exit 3** (no connection).
2. The agent's session **first** sends the lead a Claude notification: "Claude is asking for a Trillium Duo login for
   <what>: approve the push if you expect it."
3. Only then does the session attached to the lead's computer run
   `TRILLIUM_RUN_CALLER="<role> #<issue>" trillium-login --push` (on Windows:
   `tools\trillium-run\windows\trillium-login-push.cmd`, or `tools/trillium-run/windows/trillium-login --push`
   in Git Bash).

A push you did not expect after a notification like that: **deny it** in Duo, and say so on the issue.

What `--push` does:
- It runs `ssh -fNM` (the same options as `trillium-login`, plus `PasswordAuthentication=no`,
  `StrictHostKeyChecking=yes` and `NumberOfPasswordPrompts=1`) in its own session with no terminal, and with
  `SSH_ASKPASS=trillium-askpass` and `SSH_ASKPASS_REQUIRE=force` (OpenSSH 8.4 or newer). So ssh can ask only
  through `trillium-askpass`.
- `trillium-askpass` answers **only** Duo's passcode-or-option prompt, choosing Duo Push. For any other prompt
  (a password, the key's passphrase, a new host key, anything else) it **exits 1 without answering**, and the
  login fails. So the key must load without a passphrase prompt: use `ssh-agent`, or log in yourself.
- It waits **at most 90 s** for your approval, then ends with one of: `connected` (exit 0), `refused` (exit 1:
  Duo denied, or ssh asked something else), `timed out` (exit 4; ssh is stopped). It **never retries**.
- It is **allowed** only within 5 minutes after a `trillium-run` call returned 3, and **once per such call**: a push
  that was sent (`connected`, `refused` or `timed out`) uses up that exit 3, so another push needs another
  `trillium-run` call that returns 3 (exit 2 otherwise, `not allowed`). There is **no wait between pushes**
  (D65 amended 2026-12-25). Only one push runs at a time: `--push` holds
  `~/.local/state/trillium-run/push.lock` until it ends, and a second `--push` meanwhile exits 2, `busy`, without
  sending anything. If the connection is already open, it sends no push.
- Every call is logged in `log.jsonl`, with `"login": "push"`, its caller and outcome.

`trillium-run` itself still never logs in.

### Duo's prompt, and adjusting it after your first login

`trillium-askpass` answers only when **all** of these hold:
- ssh did not set `SSH_ASKPASS_PROMPT` (it does for yes/no confirmations);
- the prompt is under 4 KB and contains neither "passw" nor "passphrase";
- its **last non-empty line** matches, in full, `PROMPT = Passcode or option \(1-[1-9]\): ?`.

It answers with the number of the one menu line matching `PUSH_LINE = \s*([1-9])\. Duo Push to .{0,64}`
(e.g. ` 1. Duo Push to XXX-XXX-1234`), or with `push` (which Duo also accepts) when the prompt shows no menu.
Two Duo Push lines: no answer.

These are Duo Unix's usual texts. **Check them against SciNet's real prompt** at your first manual `trillium-login`:
look at the last line before you type your answer. If it differs, write `~/.config/trillium-run/duo.conf`
(no need to edit the repository):

```
# what SciNet showed on <date>
prompt = Passcode or option \(1-[1-9]\): ?
push_line = \s*([1-9])\. Duo Push to .{0,64}
answer = push
```

Any line can be left out. `prompt` and `push_line` are Python regular expressions matched in full; keep them as
narrow as the real text. `answer` is `push` or one digit. To test it without logging in:
`tools/trillium-run/trillium-askpass "Passcode or option (1-3): "` prints the answer, or exits 1.

## How long the connection lives

- **No idle expiry.** `ControlPersist yes`: the master stays until the network, the computer or Trillium ends
  it, or `trillium-login --stop`.
- **Keepalives every 15 s, given up after 8 missed** (`ServerAliveInterval 15`, `ServerAliveCountMax 8`, plus
  `TCPKeepAlive yes`), in `trillium-login`'s own `-o` options (they win over any Host block) and in the block
  `install.sh` writes. Until #439 they were 60 s and 10: see "Why it died after 10–12 minutes" below.
- **`trillium-login --status`** prints `Up since <time> (<age>)` or `Down`. Each `trillium-run` log line has
  `master_age_s`, the master's age when the call ran.
- **A dead master's socket is cleared before each open** (#492): `trillium-login` and `--push` remove the control socket only if its master does not answer (`ssh -O check` fails and a connect is refused), stop an orphan `ssh -fNM` they started that holds no socket, and note both in `master.log`; `--status` shows such a socket as `Down (stale socket from <time>)`. A manual `trillium-login` waits out an agent's push in progress (exit 2).
- **It does not depend on your terminal.** `ssh -f` forks the master into its own session after Duo, so closing
  the terminal you ran `trillium-login` in does not close it.
- **What drops it:** Windows sleep or hibernate, a reboot, `wsl --shutdown`, or the network failing for longer
  than 2 minutes. On days the agents need Trillium, set Windows *Sleep: Never* while plugged in.
- **WSL idle shutdown:** with `instanceIdleTimeout=-1` and `vmIdleTimeout=-1` in `%UserProfile%\.wslconfig`
  (under `[general]` and `[wsl2]`), WSL does not stop the instance under the master. The lead has set both, and WSL's
  uptime spanned both drops in #439, so this was not the cause.
- **SciNet's own limits.** SciNet may end long-lived sessions on its login nodes under its own policy.
  `master.log` shows it if it does (below).
- There is no automatic reconnect: after a drop, it is exit 3, then the notification, then `--push` (or you).

### `master.log`: the master's own account of its life

Both `trillium-login` and `trillium-login --push` start the master with `ssh -v -E
~/.local/state/trillium-run/master.log`, so its debug log, including the line that says why it ended, goes there.
`trillium-login` adds timestamped lines of its own:

```
2026-12-24T22:24:14-05:00 trillium-login: opening (--push (caller pm #439))
2026-12-24T22:24:20-05:00 trillium-login: master open (--push, launcher ssh), pid 31991, sid 31991, cgroup 0::/…
2026-12-24T22:35:26-05:00 trillium-login: (the ssh lines above were written by now; master pid 31991 up)
Timeout, server trillium-gpu.scinet.utoronto.ca not responding.
2026-12-24T22:35:28-05:00 trillium-login: master pid 31991 is gone, after 0h 11m (668 s); ssh's last line: 'Timeout, server … not responding.'
```

- After each open, a small watcher (`trillium-login --watch <pid>`, its own session) looks at the master every
  10 s. Under each batch of new ssh lines it writes the time, and when the master is gone it writes when, after
  how long, and **ssh's last line**. The same goes to `log.jsonl` as `"login": "master-ended"`.
- `trillium-run` notes each "master died" call there too, and `--stop` notes itself.
- On a failed open, `trillium-login` prints ssh's last lines from it; `--push`'s refusal detail includes them.
- It moves to `master.log.1` at the next open once it is past 1 MB.

**Reading the end of a master:**

| ssh's last line | What ended it | What to do |
|---|---|---|
| `Timeout, server … not responding.` | No reply to 8 keepalives: the path to Trillium stopped carrying this flow | see below; try `networkingMode=mirrored` |
| `Connection closed by …`, `Received disconnect from …`, `Connection reset by …` | Trillium (or something on the way) closed it | report the line on #439: SciNet policy or a firewall |
| `Exit request sent.` / "closed by trillium-login --stop" | `--stop` | nothing |
| none ("killed from outside ssh") | a signal from outside: a process or cgroup kill (WSL, a Windows-side job, the OOM killer) | set `master_launcher = "systemd-run"` (below) |
| no "is gone" line at all, and `--status` says Down | the watcher died with the master: everything `trillium-login` started was killed together | as the previous row |

### Why it died after 10–12 minutes (#439), and the fix

Two `--push` masters died about 10–12 minutes after opening. That is the old keepalive budget exactly: after 60 s
without traffic ssh sends a keepalive, and after 10 unanswered ones (another 10 × 60 s) it gives up with
"Timeout, server not responding": 11 minutes after the last traffic. A master that dies on that schedule had
its replies stop arriving within its first quiet minute. In other words, something between WSL and Trillium silently
drops a flow that has been idle for **less than 60 s**. WSL 2's default NAT networking is the first suspect; a
Windows or network firewall would act the same.

**Reproduced locally** (`tools/trillium-run/dev/idle-drop-repro.py`): a real `sshd`, and between it and the
master a proxy that silently drops (no FIN, no RST) every flow idle for more than 5 s, as such a NAT does.
Scaled down, with keepalives every 10 s and 3 tries, the master died at +40 s (10 s quiet + 3 × 10 s) with
"Timeout, server 127.0.0.1 not responding.", and a long silent command running through it (like `janus1f
check`) ended with exit 255. With keepalives every 2 s the same path kept the master up for the whole run, and the
long command finished. Through `trillium-login` itself (15 s keepalives):
- a path that drops flows idle for more than 20 s kept the master up for over a minute;
- a `kill -9` of the master was logged as "killed from outside ssh";
- on a path that drops flows after 5 s, the master died at +136 s (15 s + 8 × 15 s), and `master.log` ended with
  "master pid … is gone, after 0h 2m (136 s); ssh's last line: 'Timeout, server 127.0.0.1 not responding.'".

**The fix:** keepalives every **15 s**, given up after **8** (2 minutes). Traffic every 15 s keeps any flow
whose idle limit is over 15 s alive. And a really dead path is found in 2 minutes instead of 10, so a
`trillium-run` call does not hang on it. Plus the detached `check` and the exit-3 handling above.

The other two suspects, and what was done about them:
- **Killed with the `wsl.exe -e` client.** `ssh -f` already puts the master in its own session (setsid) and
  reparents it to init, so it does not die with the terminal or `wsl.exe`'s process group. It does stay in the
  **cgroup** of whatever started it (checked here: same cgroup as the invoking shell); `setsid` and `nohup` do
  not change that. A kill of that cgroup would take it, but would not come 10–12 minutes after opening every
  time. If `master.log` ever shows "killed from outside ssh", put `master_launcher = "systemd-run"` in
  `~/.config/trillium-run/config.toml`. `trillium-login` then starts the master with `systemd-run --user
  --scope`, in a cgroup of its own under your systemd user manager. That needs systemd in WSL (`systemd=true` in
  `/etc/wsl.conf`) and, so the user manager outlives your last terminal, `loginctl enable-linger $USER` once.
- **SciNet ending non-interactive sessions.** Would show as "Connection closed by" or "Received disconnect" in
  `master.log`: report the line on #439.

### Confirm on your computer (lead)

1. `git -C ~/Asclepius pull` in WSL (the installed commands are links into that clone). Also on Windows, pull
   your Windows clone, for the shims.
2. In the Ubuntu terminal: `trillium-login`, approve Duo. Leave it idle for **20 minutes**, then
   `trillium-login --status`. It should say `Up since … (0h 20m)`.
3. Either way, `grep -v '^debug' ~/.local/state/trillium-run/master.log | tail -n 20`, and post it on #439 (it has
   no secrets: host name, pids, ssh's messages).
4. If it still died with "Timeout, server … not responding", the path drops flows idle for under 15 s. Try WSL's
   mirrored networking, which bypasses its NAT: in `%UserProfile%\.wslconfig` add
   ```ini
   [wsl2]
   networkingMode=mirrored
   ```
   then `wsl --shutdown` in PowerShell, open Ubuntu, and repeat step 2.

## The log, and revoking

Every call (time, `TRILLIUM_RUN_CALLER`, argv, the remote command, exit code, the first 4 KB of output) is
appended to `~/.local/state/trillium-run/log.jsonl`, refusals included:

```sh
tail -n 20 ~/.local/state/trillium-run/log.jsonl
```

To revoke: `trillium-login --stop` closes the connection at once, so nothing more can run. Remove the folder from
Remote Control in the desktop app to stop agents attaching at all.

Not in scope: an MCP server, Fir (Fir and SciNet stay lead-only), or any change to the launchers' own checks.
