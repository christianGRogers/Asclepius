# trillium-run: agents run a fixed list of Trillium commands (D65)

Issue #439. Agents (PM, engineers, researchers) may run a **fixed list** of Trillium commands through **the lead's
own SSH connection**:

- The lead opens it with `trillium-login` and approves Duo once.
- An SSH `ControlMaster` connection then stays open on the lead's computer (`ControlPersist 8h`).
- Agents reach that computer through Remote Control in the Claude desktop app. The lead approves each attach.
- Agents call only `trillium-run`, never `ssh`. The lead's key never leaves the lead's computer.

Three files, each short enough to read before installing: `trillium-run` (the wrapper), `trillium-login` (opens and
closes the connection), `install.sh`; on Windows, also the two shims in `windows/`. Python 3.9+, standard library only.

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
   and `ControlPersist 8h`. Your user name and key path go only into that file and the config, never into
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
   - `wsl.exe -e` reads no `~/.profile`, so `install.sh` offers (with sudo) to link `trillium-run` into
     `/usr/local/bin` in WSL too.
   - `TRILLIUM_RUN_CALLER` is passed into WSL through `WSLENV`.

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
| `trillium-run sacct [--since YYYY-MM-DD] [--job N]` | `sacct -X` with a fixed column list |
| `trillium-run janus1l status\|check\|prepare\|transfer\|predict\|train a1\|train a2` | `./janus1l <mode>` in `$SCRATCH/asclepius/repo/trillium/janus1l`, with the config's `[janus1l]` env |
| `trillium-run janus1f status\|check\|prep\|train a1\|train a2\|predict a1\|predict a2` | `J1F_RUN=<run> ./janus1f <mode>` in `trillium/janus1f` (#438), with the config's `[janus1f]` env |
| `trillium-run log j1l/<file>` or `log janus1f/<file>` | the last 200 lines of a file in `$SCRATCH/j1l/logs/` or `$SCRATCH/janus1f/logs/` |
| `trillium-run result <name>` | one small result file from the list in `RESULTS` (`j1l/rule_t.sha256`, `janus1f/check.txt`, `janus1f/fitcheck-a1.json`, ...) |
| `trillium-run git-pull` | `git pull --ff-only` of `$SCRATCH/asclepius/repo`, only on `dev`; prints the new HEAD |

**Always refused** (exit 2): anything else; any argument naming a data folder (`icx4`, `janus0`, the sealed lists,
`labels`, `imagesTr`, `nnUNet_raw`, `nnUNet_preprocessed`, `pred_fir`); `collect`, `s-train`, `s-look`, the 1-F
identity check and every other one-time look (the lead runs those by hand); a log or result that is a symlink,
or resolves outside its folder. Arguments are never a shell string: no pipes, globs, `;`, `&&` or redirection.

Exit codes: the remote command's own when it ran; **2** refused; **3** no open connection
("No open Trillium connection: run `trillium-login` and approve Duo"). `trillium-run` never prompts and never
logs in.

If the master connection drops between `trillium-run`'s `-O check` and the command itself, ssh would try a
direct login. `BatchMode=yes` forbids every prompt, so that attempt fails at Duo (or the key's passphrase) at
once, with ssh's own error and exit 255: it cannot hang and cannot ask anyone anything. Run `trillium-login`
again.

## Setup on macOS or Linux (once, on the lead's computer)

```sh
git clone https://github.com/christianGRogers/Asclepius ~/Asclepius      # or use your existing clone
~/Asclepius/tools/trillium-run/install.sh
```

`install.sh` asks for your SSH host alias for Trillium (if `~/.ssh/config` has a block for it, it checks
`ssh -G <alias>` with you), asks for your Trillium `$SCRATCH` and `JANUS0_COMPILE`, and writes
`~/.config/trillium-run/config.toml`. **Only if there is no block for that alias**, it asks for `HostName`
(default `trillium-gpu.scinet.utoronto.ca`), `User` and `IdentityFile`, and adds a `Host` block with those and
`ControlMaster auto`, `ControlPath ~/.ssh/cm-%C` and `ControlPersist 8h` to `~/.ssh/config`, after showing it
and asking. It links both commands into `~/.local/bin`. Read the config
it wrote: the `[janus1l]` and `[janus1f]` tables are the env each launcher gets; only the names listed in
`ENV_NAMES` are accepted. `J1F_FIR_LOOKS = "0"` is left commented: it is your statement to make (#438).

**Remote Control folder.** In the Claude desktop app (Settings, Claude Code, Remote Control), share a folder that
is **not** your home folder and **not** a hidden folder. A clone of this repository works, e.g. `~/Asclepius`.

**Windows:** see "Windows (WSL)" above.

## The daily flow

1. You: `trillium-login`, approve Duo. It prints when the connection expires if unused.
2. An agent asks to attach to your computer; you approve the attach.
3. The agent runs `TRILLIUM_RUN_CALLER="swe #439" trillium-run janus1l status` (and so on), and posts each job
   step's output on its issue, as you do today.

## The log, and revoking

Every call (time, `TRILLIUM_RUN_CALLER`, argv, the remote command, exit code, the first 4 KB of output) is
appended to `~/.local/state/trillium-run/log.jsonl`, refusals included:

```sh
tail -n 20 ~/.local/state/trillium-run/log.jsonl
```

To revoke: `trillium-login --stop` closes the connection at once, so nothing more can run. Remove the folder from
Remote Control in the desktop app to stop agents attaching at all.

Not in scope: an MCP server, Fir (Fir and SciNet stay lead-only), or any change to the launchers' own checks.
