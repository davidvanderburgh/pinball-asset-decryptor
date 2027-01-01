"""PAD-2777: an emulator rig on this computer, in the place of a machine on the network.

The app's own scripts run in the rig's folders through WSL, as they would on the machine.  Nothing listens and nothing
is logged in to, so what this leaves out is the connection itself.  Each command gets a private view: ``/data`` holds
one game's settings, and ``/proc`` shows none of this computer's processes, so holding "the game" can't touch a rig
another session is using.

As a program (``PAD_RIG_MACHINE`` = the rig as JSON) it is the app's server with every house-rules connection going
to that rig."""
import io
import json
import os
import subprocess
import sys
import tempfile

HELPER = r"""#!/bin/bash
# root, settings folder, game, then run <script> | put <file> <path> | rm <path>
R="$1"; NV="$2"; G="$3"; shift 3
D=/var/tmp/pad2777-data
mkdir -p "$D/nv/$G" "$D/games/$G" "$D/dump"; ln -sfn "$G/game" "$D/games/game"
exec unshare -m -p -f bash -c '
  R="$1"; NV="$2"; G="$3"; D="$4"; shift 4
  set -e
  if [ -L "$R/dump" ]; then       # a card shared with other rigs (Spike 3): a throwaway layer over it
    O=/var/tmp/pad2777-over; mkdir -p $O; mount -t tmpfs tmpfs $O; mkdir $O/up $O/work $O/root
    mount -t overlay overlay -o "lowerdir=$R,upperdir=$O/up,workdir=$O/work" $O/root
    R=$O/root; rm "$R/dump"; mkdir "$R/dump"
  fi
  mount -t proc proc "$R/proc"; mount -t tmpfs tmpfs "$R/run"
  mount --bind "$NV" "$D/nv/$G"; mount --rbind "$D" "$R/data"      # NV can be inside $R/data
  mount --bind "$D/games" "$R/games"; mount --bind "$D/dump" "$R/dump"
  set +e
  what="$1"; shift
  case "$what" in
    run) cp "$1" "$R/run/cmd"; chroot "$R" /bin/sh /run/cmd ;;
    put) mkdir -p "$(dirname "$R$2")"; cp "$1" "$R$2" ;;
    rm)  rm -f "$R$1" ;;
  esac' - "$R" "$NV" "$G" "$D" "$@"
"""


def wsl_path(p):
    p = os.path.abspath(p).replace("\\", "/")
    return "/mnt/" + p[0].lower() + p[2:]


def make(spec):
    """A machine for *spec*: ``{"distro", "root", "nv", "game", "host"}``."""
    from pinball_decryptor.core import remote_send

    class Files:
        def __init__(self, machine):
            self.machine = machine

        def open(self, path, _mode="wb"):
            machine = self.machine

            class Up(io.BytesIO):
                def close(self):
                    if not self.closed:
                        machine._with_file(self.getvalue(), lambda p: machine._call("put", p, path))
                    super().close()
            return Up()

        def remove(self, path):
            self.machine._call("rm", path)

    class RigMachine(remote_send.SshMachine):
        def __init__(self):
            self.host, self.port, self.user = spec["host"], 22, "root"
            self.identity = ("rig", "AAAA")
            self._boot = ""
            self.dir = tempfile.mkdtemp(prefix="rig_machine_")
            self.helper = os.path.join(self.dir, "helper.sh")
            with open(self.helper, "w", newline="\n") as f:
                f.write(HELPER)
            self.sftp = Files(self)

        def _call(self, *args, stdin=b"", timeout=600):
            return subprocess.run(["wsl", "-d", spec["distro"], "-u", "root", "-e", "bash", wsl_path(self.helper),
                                   spec["root"], spec["nv"], spec["game"], *args],
                                  input=stdin, capture_output=True, timeout=timeout)

        def _with_file(self, data, then):
            fd, p = tempfile.mkstemp(dir=self.dir)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            try:
                return then(wsl_path(p))
            finally:
                os.remove(p)

        def sh(self, script, stdin=b"", timeout=600, check=True):
            full = "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\nexport PATH\n" + script + "\n"
            r = self._with_file(full.encode("utf-8", "surrogateescape"),
                                lambda p: self._call("run", p, stdin=stdin, timeout=timeout))
            if check and r.returncode:
                raise remote_send.SendError("The machine refused a step: " + r.stderr.decode("utf-8", "replace")[:300])
            return r.returncode, r.stdout.decode("utf-8", "replace")

        def raw(self, command):
            return self._with_file(command.encode() + b"\n", lambda p: self._call("run", p)).stdout

        def close(self):
            import shutil
            shutil.rmtree(self.dir, ignore_errors=True)

    return RigMachine()


if __name__ == "__main__":
    SPEC = json.loads(os.environ["PAD_RIG_MACHINE"])
    sys.path.insert(0, SPEC["repo"])
    from pinball_decryptor.core import machine_scan, phone_firewall
    from pinball_decryptor.webui import host, phone_host, rules_host
    phone_host.PhoneHost.port, phone_host.PhoneHost.bind = 0, "127.0.0.1"
    machine_scan.local_addresses = lambda: ["192.168.1.20"]
    phone_firewall.check = lambda *a: ("", False)
    rules_host.RulesHost._connect = lambda _self, _address: make(SPEC)
    sys.exit(host.main([a for a in sys.argv[1:] if a]))
