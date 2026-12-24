# trillium-run: agents run a fixed list of Trillium commands (D65)

Issue #439. Agents (PM, engineers, researchers) may run a **fixed list** of Trillium commands through **the lead's
own SSH connection**:

- The lead opens it with `trillium-login` and approves Duo once.
- An SSH `ControlMaster` connection then stays open on the lead's computer, with no idle expiry
  (`ControlPersist yes`) and keepalives, until the network, sleep, a WSL shutdown or Trillium ends it.
- Agents reach that computer through Remote Control in the Claude desktop app. The lead approves each attach.
- Agents call only `trillium-run`, never `ssh`. The lead's key never leaves the lead's computer.

Four files, each short enough to read before installing: `trillium-run` (the wrapper), `trillium-login` (opens and
closes the connection), `trillium-askpass` (answers Duo's prompt for `trillium-login --push`), `install.sh`; on Windows, also the two shims in `windows/`. Python 3.9+, standard library only.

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
   `ControlPersist yes`, `ServerAliveInterval 60`, `ServerAliveCountMax 10` and `TCPKeepAlive yes`. Your user name and key path go only into that file and the config, never into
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
| `trillium-run janus1f status\|check\|prep\|train a1\|train a2\|predict a1\|predict a2` | `J1F_RUN=<run> ./janus1f <mode>` in `trillium/janus1f` (#438), with the config's `[janus1f]` env. `check` is saved to `check.txt` in the config's `J1F_WORK` when it sets one, else `$SCRATCH/janus1f`, where janus1f itself works |
| `trillium-run log j1l/<file>` or `log janus1f/<file>` | the last 200 lines of a file in `$SCRATCH/j1l/logs/` or janus1f's `logs/` (under `J1F_WORK` when set, as every `janus1f/...` path here) |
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
4. If the connection has dropped, `trillium-run` exits 3. Then either you run `trillium-login` again, or the PM
   starts it with a Duo Push (next section) after telling you first.

## An agent starts the login: `trillium-login --push`

**The order is fixed.**
1. A `trillium-run` call for an allowed command returns **exit 3** (no connection).
2. The PM session **first** sends the lead a Claude notification: "Claude is asking for a Trillium Duo login for
   <what>: approve the push if you expect it."
3. Only then does the session attached to the lead's computer run
   `TRILLIUM_RUN_CALLER="pm #<issue>" trillium-login --push` (on Windows:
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
- It is **allowed** only within 5 minutes after a `trillium-run` call returned 3, and at most **once per 10 minutes**
  (exit 2 otherwise, `not allowed` or `rate-limited`). The limit is kept in
  `~/.local/state/trillium-run/last-push`, written before ssh starts, so a refused or timed-out push counts too.
  If the connection is already open, it sends no push.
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
  it, or `trillium-login --stop`. Keepalives (`ServerAliveInterval 60`, `ServerAliveCountMax 10`,
  `TCPKeepAlive yes`) ride out about 10 minutes of network trouble. Both are in the written Host block and in
  `trillium-login`'s own `-o` options, for an existing block that lacks them.
- **`trillium-login --status`** prints `Up since <time> (<age>)` or `Down`. Each `trillium-run` log line has
  `master_age_s`, the master's age when the call ran, so the log shows how long SciNet actually lets it live.
- **It does not depend on your terminal.** `ssh -f` forks the master into its own session after Duo, so closing
  the terminal you ran `trillium-login` in does not close it.
- **What drops it:** Windows sleep or hibernate, a reboot, `wsl --shutdown`, or the network changing for longer
  than the keepalives allow. On days the agents need Trillium, set Windows *Sleep: Never* while plugged in
  (Settings, System, Power).
- **WSL may stop on its own.** When its last terminal closes, WSL can stop the Ubuntu instance after a few
  seconds, and the master with it. Microsoft documents that a running process keeps the instance up and that
  `.wslconfig`'s `vmIdleTimeout` only applies once every instance has stopped, but bug reports for some WSL
  versions (2.5.x) say the instance stops ~15 s after the terminal closes regardless. **This is not tested
  yet.** Check it on your computer once: `trillium-login`, close every Ubuntu window, wait a minute, then in
  PowerShell `wsl --list --running` and `tools\trillium-run\windows\trillium-login-status.cmd`. If it says `Down`, keep one Ubuntu
  window open (minimised) while agents work, or add to `%UserProfile%\.wslconfig`:
  ```ini
  [general]
  instanceIdleTimeout=-1
  ```
  then `wsl --shutdown` once to apply it. Report the result on #439.
- **SciNet's own limits.** SciNet may end long-lived sessions on its login nodes under its own policy, whatever
  the settings here. The log's `master_age_s` will show the real lifetime; a new connection always needs Duo.
- There is no automatic reconnect: after a drop, it is exit 3, then the notification, then `--push` (or you).

## The log, and revoking

Every call (time, `TRILLIUM_RUN_CALLER`, argv, the remote command, exit code, the first 4 KB of output) is
appended to `~/.local/state/trillium-run/log.jsonl`, refusals included:

```sh
tail -n 20 ~/.local/state/trillium-run/log.jsonl
```

To revoke: `trillium-login --stop` closes the connection at once, so nothing more can run. Remove the folder from
Remote Control in the desktop app to stop agents attaching at all.

Not in scope: an MCP server, Fir (Fir and SciNet stay lead-only), or any change to the launchers' own checks.
