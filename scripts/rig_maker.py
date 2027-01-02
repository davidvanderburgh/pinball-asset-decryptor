"""PAD-2815: another maker's emulator rig on this computer, in the place of that machine on the network.

Like rig_machine.py (a Stern): the app's own scripts run through WSL in a private view of the disk, with the rig's folders
where the machine has them, so nothing of this computer or of another rig can be changed.  Holding the game stops the rig's
game and giving it back starts it again, by the commands in the spec::

    distro, host        the WSL distribution, and the address the app is told
    root                the machine's own system ("dir:dir", uppermost first), or "" for this distribution's tools
    binds               [[rig folder, its place on the machine], ...]
    files               {place on the machine: text}: what a machine of this maker is known by
    user, uid           who the app logs in as
    stop, start         shell in the distribution
    house               Chicago Gaming only: the folder (one of the binds) the rig's library talks in, in place of /dev
"""
import json
import os
import subprocess

from rig_machine import make as _make, wsl_path

HELPER = r"""#!/bin/bash
# spec.sh <what> ...: run <script> | put <file> <path> | rm <path>
exec unshare -m -p -f --propagation private bash -c '
  . "$1"; shift
  O=$(mktemp -d /tmp/PAD-2815-view.XXXX); mount -t tmpfs tmpfs $O; mkdir $O/up $O/work $O/root; R=$O/root
  mount -t overlay overlay -o "lowerdir=${ROOT:-/},upperdir=$O/up,workdir=$O/work" $R || exit 99
  mkdir -p $R/proc $R/dev $R/run $R/tmp; mount -t proc proc $R/proc; mount --bind /dev $R/dev
  mount -t tmpfs tmpfs $R/run; if [ -z "$ROOT" ]; then mkdir -p $R/home $R/game; for d in home game; do mount -t tmpfs tmpfs $R/$d; done; fi
  binds; files
  what="$1"; shift
  case "$what" in
    run) cp "$1" $R/run/cmd; chmod 755 $R/run/cmd; chroot --userspec="$OWNER:$OWNER" $R /bin/sh /run/cmd; e=$? ;;
    put) cp "$1" "$R$2"; e=$?; chown $OWNER "$R$2" ;;
    rm)  rm -f "$R$1"; e=$? ;;
  esac
  umount -l $O; rmdir $O; exit $e' - "$@"
"""


def make(spec):
    from pinball_decryptor.core import maker_machines
    machine = _make(dict(distro=spec["distro"], root="", nv="", game="", host=spec["host"]))
    user, kept = spec.get("user", "root"), spec["keep"]
    quote = lambda t: "'" + t.replace("'", "'\\''") + "'"                                       # noqa: E731
    text = "ROOT=%s\nOWNER=%s\n" % (quote(spec.get("root", "")), spec.get("uid", 0))
    binds = spec["binds"] + [[kept, maker_machines.user_path("/var/lib/pad", user)]]
    text += "binds() {\n" + "".join('mkdir -p "$R%s"; mount --bind %s "$R%s"\n' % (b, quote(a), b) for a, b in binds) + "}\n"
    text += "files() {\n" + "".join('mkdir -p "$R%s"; printf %%s %s > "$R%s"\n' % (os.path.dirname(p), quote(t), p)
                                    for p, t in spec["files"].items()) + "}\n"
    for name, body in (("helper.sh", HELPER), ("spec.sh", text)):
        with open(os.path.join(machine.dir, name), "w", newline="\n") as f:
            f.write(body)
    machine.user, machine.did = user, []

    def call(*args, stdin=b"", timeout=600):
        args = [maker_machines.user_path(a, user) for a in args]                # as the real connection's file part does
        return subprocess.run(["wsl", "-d", spec["distro"], "-u", "root", "-e", "bash", wsl_path(machine.helper),
                               wsl_path(os.path.join(machine.dir, "spec.sh")), *args], input=stdin, capture_output=True,
                              timeout=timeout)

    def on_rig(script, word):
        got = subprocess.run(["wsl", "-d", spec["distro"], "-u", "root", "-e", "bash", "-c", script], capture_output=True,
                             text=True)
        machine.did.append(word)
        print("   ", word, "|", (got.stdout.strip().splitlines() or [got.stderr.strip()[-200:]])[-1])
    machine._call = call
    machine.pause_game = lambda *a, **k: on_rig(spec["stop"], "game held")
    machine.resume_game = lambda *a, **k: on_rig(spec["start"], "game started")
    machine.remount = lambda path, writable: machine.did.append("disk %s" % ("writable" if writable else "read-only"))
    return machine


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)
