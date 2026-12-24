# trillium-run: agents run a fixed list of Trillium commands (D65)

Issue #439. Agents (PM, engineers, researchers) may run a **fixed list** of Trillium commands through **the lead's
own SSH connection**:

- The lead opens it with `trillium-login` and approves Duo once.
- An SSH `ControlMaster` connection then stays open on the lead's computer (`ControlPersist 8h`).
- Agents reach that computer through Remote Control in the Claude desktop app. The lead approves each attach.
- Agents call only `trillium-run`, never `ssh`. The lead's key never leaves the lead's computer.

Three files, each short enough to read before installing: `trillium-run` (the wrapper), `trillium-login` (opens and
closes the connection), `install.sh`. Python 3.9+, standard library only.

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

## Setup (once, on the lead's computer)

```sh
git clone https://github.com/christianGRogers/Asclepius ~/Asclepius      # or use your existing clone
~/Asclepius/tools/trillium-run/install.sh
```

`install.sh` asks for your SSH host alias for Trillium and checks `ssh -G <alias>`, asks for your Trillium
`$SCRATCH` and `JANUS0_COMPILE`, and writes `~/.config/trillium-run/config.toml`. It adds a `Host` block with
`ControlMaster auto`, `ControlPath ~/.ssh/cm-%C` and `ControlPersist 8h` to `~/.ssh/config` **only if there is no
block for that alias**, after showing it and asking. It links both commands into `~/.local/bin`. Read the config
it wrote: the `[janus1l]` and `[janus1f]` tables are the env each launcher gets; only the names listed in
`ENV_NAMES` are accepted. `J1F_FIR_LOOKS = "0"` is left commented: it is your statement to make (#438).

**Remote Control folder.** In the Claude desktop app (Settings, Claude Code, Remote Control), share a folder that
is **not** your home folder and **not** a hidden folder. A clone of this repository works, e.g. `~/Asclepius`.

**Windows.** OpenSSH for Windows has no `ControlMaster`. Use WSL (Ubuntu): clone the repository inside WSL, run
`install.sh` there, run `trillium-login` in a WSL terminal, and share the WSL clone as the Remote Control folder.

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
