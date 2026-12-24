#!/bin/bash
# install.sh: set up trillium-run and trillium-login on the lead's computer (macOS, Linux, or WSL on Windows;
# D65, #439). It asks before every change: (WSL) copying your key from the Windows .ssh folder, the config,
# a Host block in ~/.ssh/config (only if there is none), and the links that put both commands on PATH.
# Read README.md first.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF_DIR="$HOME/.config/trillium-run"
CONF="$CONF_DIR/config.toml"
BIN="$HOME/.local/bin"
SSH_CONF="$HOME/.ssh/config"
CONTROL_PATH="~/.ssh/cm-%C"
DEFAULT_HOSTNAME="trillium-gpu.scinet.utoronto.ca"

ask() { local a; read -r -p "$1 [y/N] " a; [ "$a" = y ] || [ "$a" = Y ]; }
# Whether ~/.ssh/config has a Host line naming this alias.
has_block() {
    [ -f "$SSH_CONF" ] && awk -v h="$1" 'tolower($1) == "host" { for (i = 2; i <= NF; i++) if ($i == h) f = 1 }
        END { exit !f }' "$SSH_CONF"
}

case "$(uname -s)" in
    Darwin|Linux) ;;
    *) echo "OpenSSH for Windows has no ControlMaster, so trillium-run cannot reuse a connection there."
       echo "Run this script inside WSL (Ubuntu), not Git Bash or PowerShell. See README.md, \"Windows (WSL)\"."
       exit 1 ;;
esac
WSL=""
if [ -n "${WSL_DISTRO_NAME:-}" ] || grep -qi microsoft /proc/version 2>/dev/null; then WSL=1; fi
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || { echo "python3 3.9 or newer is needed"; exit 1; }
command -v ssh >/dev/null || { echo "ssh is missing"; exit 1; }

# 0. WSL: your key is in the Windows .ssh folder; ssh in WSL needs its own copy, mode 600 (it refuses a key on
#    /mnt/c, whose files all look world-readable).
KEY=""
if [ -n "$WSL" ]; then
    echo "WSL: ssh here cannot use a key on /mnt/c. It can copy yours into $HOME/.ssh with mode 600."
    read -r -p "Your key in the Windows .ssh folder (e.g. /mnt/c/Users/<name>/.ssh/id_ed25519; empty to skip): " WINKEY
    if [ -n "$WINKEY" ]; then
        [[ "$WINKEY" =~ ^/[A-Za-z0-9._/\ -]+$ ]] || { echo "not a path: '$WINKEY'"; exit 1; }
        [ -f "$WINKEY" ] && [ ! -L "$WINKEY" ] || { echo "no such file: $WINKEY"; exit 1; }
        case "$WINKEY" in *.pub) echo "That is the public key; give the private one (no .pub)."; exit 1 ;; esac
        DEST="$HOME/.ssh/$(basename "$WINKEY")"
        [[ "$DEST" =~ ^[A-Za-z0-9._/-]+$ ]] || { echo "a key name with spaces is not supported: '$DEST'"; exit 1; }
        if [ -e "$DEST" ] && cmp -s "$WINKEY" "$DEST"; then
            echo "$DEST is already a copy of it."; chmod 600 "$DEST"; KEY="$DEST"
        elif [ -e "$DEST" ] && ! ask "$DEST exists and differs. Replace it?"; then
            echo "Keeping $DEST."; KEY="$DEST"
        elif ask "Copy $WINKEY to $DEST (mode 600)?"; then
            mkdir -p "$HOME/.ssh"; chmod 700 "$HOME/.ssh"
            install -m 600 "$WINKEY" "$DEST"; echo "Copied."; KEY="$DEST"
        fi
    fi
fi

# 1. The config.
if [ -f "$CONF" ] && ! ask "$CONF exists. Replace it?"; then
    echo "Keeping $CONF."
else
    read -r -p "SSH host alias you use for Trillium (e.g. trillium): " HOST
    [[ "$HOST" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "not a host alias: '$HOST'"; exit 1; }
    if has_block "$HOST"; then
        ssh -G "$HOST" >/dev/null || { echo "ssh -G $HOST fails"; exit 1; }
        echo "ssh -G $HOST resolves to: $(ssh -G "$HOST" | awk '$1 == "hostname" || $1 == "user" {printf "%s=%s ", $1, $2}')"
        ask "Is that Trillium, as you?" || exit 1
    else
        echo "$SSH_CONF has no Host $HOST block yet; the next step asks for its HostName, User and key."
    fi
    read -r -p "Your \$SCRATCH on Trillium (absolute path; 'echo \$SCRATCH' there): " SCRATCH
    [[ "$SCRATCH" =~ ^/[A-Za-z0-9._/-]+$ ]] || { echo "not an absolute path: '$SCRATCH'"; exit 1; }
    read -r -p "JANUS0_COMPILE (C1's value, t or f) [f]: " COMPILE; COMPILE="${COMPILE:-f}"
    [[ "$COMPILE" =~ ^[tf]$ ]] || { echo "JANUS0_COMPILE must be t or f"; exit 1; }
    mkdir -p "$CONF_DIR"; chmod 700 "$CONF_DIR"
    cat > "$CONF" <<EOF
# trillium-run config (D65). Only key = "value" lines and [tables].
host = "$HOST"
control_path = "$CONTROL_PATH"
scratch = "$SCRATCH"

# The env janus1l runs with (trillium/janus1l/README.md).
[janus1l]
JANUS0_COMPILE = "$COMPILE"
JANUS1L_SELECT_SHA256 = "73d6717b0994808aa976cf54c18d4a13ea0a277d7966609f726e6ecf2f85462f"
JANUS1L_ICX = "$SCRATCH/icx4/icx"

# The env janus1f runs with on Trillium (#438, D64).
[janus1f]
J1F_CLUSTER = "trillium"
JANUS0_COMPILE = "$COMPILE"
J1F_SCORER_SHA256 = "5221032f3dc086d686b63fa946149a215ac00738a87fd9669d7faa15962b2e5b"
J1F_GATES_SHA256 = "198b3b158098d846358971ad8a85f22eda7f9a76c00f0e1ee798e15171191406"
# Your own statement that no Fir ledger shows a look (#438). Uncomment it yourself, or leave it out.
# J1F_FIR_LOOKS = "0"
EOF
    chmod 600 "$CONF"
    echo "Wrote $CONF:"; sed 's/^/    /' "$CONF"
fi
HOST="$(awk -F'"' '$1 ~ /^host *= */ {print $2; exit}' "$CONF")"

# 2. A Host block with ControlMaster, only if ~/.ssh/config has none for this alias. With no block, ssh -G
#    would resolve the alias to itself, so the HostName, User and key are asked for here.
if has_block "$HOST"; then
    echo "$SSH_CONF already has a Host $HOST block; not changing it. trillium-login and trillium-run"
    echo "pass ControlPath, ControlPersist yes and the keepalives themselves, so it needs none of those lines."
else
    read -r -p "HostName [$DEFAULT_HOSTNAME]: " HN; HN="${HN:-$DEFAULT_HOSTNAME}"
    [[ "$HN" =~ ^[A-Za-z0-9.-]+$ ]] || { echo "not a host name: '$HN'"; exit 1; }
    read -r -p "Your Trillium user name (as in ssh <user>@$HN): " USER_
    [[ "$USER_" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "not a user name: '$USER_'"; exit 1; }
    DEFKEY="$KEY"
    if [ -z "$DEFKEY" ]; then
        for k in id_ed25519 id_ecdsa id_rsa; do [ -f "$HOME/.ssh/$k" ] && { DEFKEY="$HOME/.ssh/$k"; break; }; done
    fi
    read -r -p "IdentityFile, the key you pass to ssh -i [${DEFKEY:-none}]: " IDF; IDF="${IDF:-$DEFKEY}"
    [[ "$IDF" =~ ^[A-Za-z0-9._/~-]+$ ]] || { echo "not a key path (no spaces): '$IDF'"; exit 1; }
    [ -f "${IDF/#\~/$HOME}" ] || { echo "no such file: $IDF"; exit 1; }
    BLOCK="$(printf '\nHost %s\n    HostName %s\n    User %s\n    IdentityFile %s\n    ControlMaster auto\n    ControlPath %s\n    ControlPersist yes\n    ServerAliveInterval 60\n    ServerAliveCountMax 10\n    TCPKeepAlive yes\n' \
        "$HOST" "$HN" "$USER_" "$IDF" "$CONTROL_PATH")"
    echo "This would be appended to $SSH_CONF:"; printf '%s\n' "$BLOCK" | sed 's/^/+ /'
    if ask "Append it?"; then
        mkdir -p "$HOME/.ssh"; chmod 700 "$HOME/.ssh"
        printf '%s\n' "$BLOCK" >> "$SSH_CONF"; chmod 600 "$SSH_CONF"; echo "Appended."
    fi
fi

# 3. Both commands on PATH.
if ask "Link trillium-run and trillium-login into $BIN?"; then
    mkdir -p "$BIN"
    ln -sfn "$HERE/trillium-run" "$BIN/trillium-run"
    ln -sfn "$HERE/trillium-login" "$BIN/trillium-login"
    case ":$PATH:" in *":$BIN:"*) ;; *) echo "Add $BIN to your PATH (e.g. in ~/.zshrc or ~/.bashrc)." ;; esac
fi
# WSL: the Windows shims run `wsl.exe -e trillium-run`, which reads no ~/.profile, so ~/.local/bin is not on
# its PATH. /usr/local/bin is.
if [ -n "$WSL" ] && ask "WSL: also link trillium-run and trillium-login into /usr/local/bin for the Windows shims (uses sudo)?"; then
    sudo ln -sfn "$HERE/trillium-run" /usr/local/bin/trillium-run
    sudo ln -sfn "$HERE/trillium-login" /usr/local/bin/trillium-login
fi
echo "Done. Next: trillium-login${WSL:+ (in this WSL terminal)}, then approve Duo. README.md has the daily flow."
