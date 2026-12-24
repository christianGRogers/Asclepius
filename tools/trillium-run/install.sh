#!/bin/bash
# install.sh: set up trillium-run and trillium-login on the lead's computer (macOS or Linux; D65, #439).
# It asks before every change: the config, a Host block in ~/.ssh/config (only if there is none), and two
# symlinks in ~/.local/bin. Read README.md first.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF_DIR="$HOME/.config/trillium-run"
CONF="$CONF_DIR/config.toml"
BIN="$HOME/.local/bin"
SSH_CONF="$HOME/.ssh/config"
CONTROL_PATH="~/.ssh/cm-%C"

ask() { local a; read -r -p "$1 [y/N] " a; [ "$a" = y ] || [ "$a" = Y ]; }

case "$(uname -s)" in
    Darwin|Linux) ;;
    *) echo "OpenSSH for Windows has no ControlMaster, so trillium-run cannot reuse a connection there."
       echo "Install it under WSL instead (Ubuntu): run this script inside WSL. See README.md."; exit 1 ;;
esac
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || { echo "python3 3.9 or newer is needed"; exit 1; }
command -v ssh >/dev/null || { echo "ssh is missing"; exit 1; }

# 1. The config.
if [ -f "$CONF" ] && ! ask "$CONF exists. Replace it?"; then
    echo "Keeping $CONF."
else
    read -r -p "SSH host alias you use for Trillium (e.g. trillium): " HOST
    [[ "$HOST" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "not a host alias: '$HOST'"; exit 1; }
    ssh -G "$HOST" >/dev/null || { echo "ssh -G $HOST fails"; exit 1; }
    echo "ssh -G $HOST resolves to: $(ssh -G "$HOST" | awk '$1 == "hostname" || $1 == "user" {printf "%s=%s ", $1, $2}')"
    ask "Is that Trillium, as you?" || exit 1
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

# 2. A Host block with ControlMaster, only if ~/.ssh/config has none for this alias.
if [ -f "$SSH_CONF" ] && awk -v h="$HOST" 'tolower($1) == "host" { for (i = 2; i <= NF; i++) if ($i == h) f = 1 } END { exit !f }' "$SSH_CONF"; then
    echo "$SSH_CONF already has a Host $HOST block; not changing it. trillium-login and trillium-run"
    echo "pass ControlPath themselves, so it needs no ControlMaster lines."
else
    HOSTNAME_="$(ssh -G "$HOST" | awk '$1 == "hostname" {print $2}')"
    BLOCK="$(printf '\nHost %s\n    HostName %s\n    ControlMaster auto\n    ControlPath %s\n    ControlPersist 8h\n' \
        "$HOST" "$HOSTNAME_" "$CONTROL_PATH")"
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
echo "Done. Next: trillium-login, then approve Duo. README.md has the daily flow."
