#!/usr/bin/env python3
"""Reproduce #439's dying master locally: a real sshd behind a path that drops idle flows.

Not used by trillium-run or the tests. Run it on Linux with OpenSSH (ssh, sshd, ssh-keygen):

    python3 tools/trillium-run/dev/idle-drop-repro.py [--idle 5]

It starts a throwaway sshd on 127.0.0.1 (temporary host and user keys, a temporary authorized_keys
via AuthorizedKeysFile, no PAM; runs as you), and a proxy in front of it that, like a NAT with an
idle timeout, silently drops a flow (no FIN, no RST) once it has carried nothing for --idle seconds.
Then, for two keepalive settings, it opens a master through the proxy with `ssh -fNM -v -E`, runs a
long silent command through it (like `janus1f check`), and reports how long the master lived and
ssh's last line:

    slow: ServerAliveInterval 2 x idle, 3 tries -> dies: 'Timeout, server ... not responding.'
    fast: ServerAliveInterval idle / 2.5, 3 tries -> lives; the long command finishes

which is #439 scaled down: 60 s keepalives on a path that drops flows idle for under 60 s die
60 + 10 x 60 s = 11 minutes after the last traffic.
"""

import argparse
import getpass
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def idle_proxy(listen, target, idle, events):
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", listen))
    srv.listen()

    def handle(c):
        s = socket.create_connection(("127.0.0.1", target))
        st = {"last": time.monotonic(), "dead": False}

        def pump(a, b):
            while True:
                try:
                    d = a.recv(65536)
                except OSError:
                    return
                if not d:
                    return
                now = time.monotonic()
                if not st["dead"] and now - st["last"] > idle:
                    st["dead"] = True
                    events.append(f"proxy: flow idle {now - st['last']:.1f} s > {idle} s, dropped")
                if st["dead"]:
                    continue
                st["last"] = now
                b.sendall(d)
        for a, b in ((c, s), (s, c)):
            threading.Thread(target=pump, args=(a, b), daemon=True).start()

    def serve():
        while True:
            c, _ = srv.accept()
            handle(c)
    threading.Thread(target=serve, daemon=True).start()


def trial(name, tmp, port, interval, tries, wait):
    cp, log = tmp / f"cm-{name}", tmp / f"{name}.master.log"
    base = ["ssh", "-F", str(tmp / "ssh_config"), "-o", f"Port={port}", "-o", f"ControlPath={cp}"]
    t0 = time.monotonic()
    subprocess.run(base + ["-fNM", "-v", "-E", str(log), "-o", "ControlMaster=yes",
                           "-o", "ControlPersist=yes", "-o", f"ServerAliveInterval={interval}",
                           "-o", f"ServerAliveCountMax={tries}", "repro"], check=True)
    long = subprocess.Popen(base + ["-o", "ControlMaster=no", "-o", "BatchMode=yes", "repro",
                                    "--", f"sleep {int(wait * 0.8)}; echo long-command-done"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    lived = None
    while time.monotonic() - t0 < wait:
        if subprocess.run(base + ["-O", "check", "repro"], capture_output=True).returncode:
            lived = time.monotonic() - t0
            break
        time.sleep(0.5)
    out, _ = long.communicate()
    subprocess.run(base + ["-O", "exit", "repro"], capture_output=True)
    said = [x for x in log.read_text().splitlines()
            if x and not x.startswith(("debug", "OpenSSH_"))]
    print(f"{name}: ServerAliveInterval {interval}, ServerAliveCountMax {tries}: "
          + (f"master died at +{lived:.0f} s" if lived else f"master alive after {wait:.0f} s")
          + f"; long command exit {long.returncode}"
          + (" (finished)" if "long-command-done" in out else "")
          + f"; ssh's last line: {said[-1] if said else None!r}")
    return lived


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--idle", type=float, default=5.0, help="the path's idle timeout, seconds")
    args = ap.parse_args()
    sshd = shutil.which("sshd") or "/usr/sbin/sshd"
    if not (shutil.which("ssh") and Path(sshd).exists()):
        sys.exit("needs OpenSSH: ssh and sshd")
    tmp = Path(tempfile.mkdtemp(prefix="idle-drop-"))
    for k in ("host", "user"):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(tmp / k)],
                       check=True)
    sport, pport = free_port(), free_port()
    (tmp / "sshd_config").write_text(
        f"Port {sport}\nListenAddress 127.0.0.1\nHostKey {tmp / 'host'}\nPidFile {tmp / 'pid'}\n"
        f"AuthorizedKeysFile {tmp / 'user.pub'}\nPasswordAuthentication no\n"
        "KbdInteractiveAuthentication no\nUsePAM no\nStrictModes no\n")
    (tmp / "ssh_config").write_text(
        f"Host repro\n  HostName 127.0.0.1\n  User {getpass.getuser()}\n"
        f"  IdentityFile {tmp / 'user'}\n  StrictHostKeyChecking no\n"
        "  UserKnownHostsFile /dev/null\n  LogLevel ERROR\n")
    os.makedirs("/run/sshd", exist_ok=True) if os.geteuid() == 0 else None
    subprocess.run([sshd, "-f", str(tmp / "sshd_config"), "-E", str(tmp / "sshd.log")], check=True)
    events = []
    idle_proxy(pport, sport, args.idle, events)
    try:
        wait = args.idle * 2 + 3 * args.idle * 2 + 10
        slow = trial("slow", tmp, pport, int(args.idle * 2), 3, wait)
        fast = trial("fast", tmp, pport, max(1, int(args.idle / 2.5)), 3, wait)
    finally:
        with open(tmp / "pid") as f:
            os.kill(int(f.read()), 15)
    for e in events:
        print(e)
    print(f"(logs in {tmp})")
    sys.exit(0 if slow and not fast else 1)


if __name__ == "__main__":
    main()
