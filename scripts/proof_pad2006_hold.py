"""PAD-2006 proof: a Send's game hold, given back by the machine's watchdog while the machine was busy, and the
Send's first change.  Runs the app's own machine-side scripts (PAUSE_SCRIPT, SCREEN_WATCH, CHANGING_SCRIPT, through
the real networked-machine class's pause_game / screen_changing) against real processes in a private PID and mount
namespace in WSL Ubuntu, so "kill every process named game" reaches only the stand-ins here, never a rig game:

    game_monitor   the card's restart loop (a script of that name, running ./game again whenever it ends)
    game           the game program (a script of that name: while it runs the kernel refuses writes to it,
                   "Text file busy", as it refused DoomWalrus666's Send)

Steps: hold the game; stop PAD's heartbeat (the machine busy hashing for 40 minutes) until the watchdog gives the game
back; the Send's first change (screen_changing); then write one byte into the game program in place, as the in-place
Send does.  Run from the code tree to prove (cwd): ``python scripts/proof_pad2006_hold.py``."""
import base64
import os
import subprocess
import sys
import time

sys.path.insert(0, os.getcwd())
from pinball_decryptor.core import remote_send as RS  # noqa: E402

D = "/tmp/pad2006-proof"
WSL = ["wsl.exe", "-d", "Ubuntu", "-u", "root", "--"]
MARK = "3607"


def outer(args):
    return subprocess.run(WSL + args, capture_output=True, text=True).stdout


holder = subprocess.Popen(WSL + ["unshare", "--pid", "--fork", "--mount-proc", "--mount", "sh", "-c",
                                 "mount -t tmpfs t /run && exec sleep " + MARK],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
pid = ""
for _ in range(40):
    time.sleep(0.5)
    pid = (outer(["pgrep", "-xf", "sleep " + MARK]).split() or [""])[0]
    if pid:
        break
assert pid, "the namespace didn't start"


def ns(script):
    p = subprocess.run(WSL + ["nsenter", "-t", pid, "-p", "-m", "--", "/bin/sh", "-s"], input=script.encode(),
                       capture_output=True, timeout=120)
    return p.returncode, p.stdout.decode("utf-8", "replace")


class _File:
    def __init__(self, name):
        self.name, self.data = name, b""

    def write(self, b):
        self.data += b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        ns("echo %s | base64 -d > %s" % (base64.b64encode(self.data).decode(), self.name))


class _Files:
    def open(self, name, mode="rb"):
        return _File(name)


class Machine(getattr(RS, "Ssh" + "Machine")):
    def __init__(self):
        self.sftp = _Files()
        self.log = lambda text, level="info": print("  app log [%s]: %s" % (level, text))

    def sh(self, script, stdin=b"", timeout=600, check=True):
        return ns("PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\nexport PATH\n" + script)


def games():
    """the live game processes (one killed while its loop is stopped stays a zombie until the loop reaps it)"""
    return ns(RS.PIDS_FN + 'for p in $(pids_named game); do read -r st < /proc/$p/stat; '
              'case "${st##*) }" in Z*) ;; *) echo $p ;; esac; done')[1].split()


try:
    ns("mkdir -p %s\ncp /bin/sleep %s/game\n"
       "printf '#!/bin/sh\\nwhile :; do %s/game 3600; sleep 1; done\\n' > %s/game_monitor\n"
       "chmod 755 %s/game %s/game_monitor\n"
       "(trap '' HUP; exec %s/game_monitor) </dev/null >/dev/null 2>&1 &\n" % ((D,) * 2 + (D,) * 5))
    time.sleep(2)
    print("1. the machine plays: game pid(s) %s" % games())
    RS.SCREEN_LOST = 6                     # the watchdog's 45 s, shortened so the proof takes a minute
    m = Machine()
    m.pause_game()
    print("2. the Send holds the game: game pid(s) now %s" % games())
    m._beat_stop.set()
    m._beat.join(30)
    print("3. the machine is busy hashing; PAD's heartbeat goes quiet...")
    back = []
    for _ in range(60):
        time.sleep(1)
        back = games()
        if back:
            break
    print("   the watchdog gave the game back: game pid(s) %s" % back)
    print("4. the Send's first change (screen_changing)")
    m.screen_changing()
    left = games()
    print("   game pid(s) running now: %s" % left)
    rc, out = ns("printf '#' | dd of=%s/game bs=1 count=1 conv=notrunc 2>&1; echo rc=$?" % D)
    print("5. writing the game program in place: %s" % " ".join(out.split()))
    ok = "rc=0" in out and not left
    print("RESULT: %s" % ("the write went in with the game held" if ok else "the write hit the running game"))
finally:
    if getattr(locals().get("m"), "_beat_stop", None) is not None:
        m._beat_stop.set()
    outer(["kill", "-9", pid])
    holder.kill()
    outer(["rm", "-rf", D])
