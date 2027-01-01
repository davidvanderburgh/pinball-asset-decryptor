#!/usr/bin/env python3
"""s3live.py - a changed Blocks mode handed to the game a Spike 3 rig runs (PAD-2746).

    s3live.py SLOT live SO NAME SERIAL   the mode built by itself (sdk/build_mode.sh -a a64 -s) into the running game
    s3live.py SLOT livesaid NAME SERIAL  what the game said of that change
    s3live.py SLOT liveready             can a change go in yet?

What tools/spike2_emu/modes/tryit.sh does for Spike 2, with its answers: "@@live ok", "@@live wait" (the mode is running:
it goes in when its run is over), "@@live no <why>", "@@live quiet" (nothing said yet), and "@@busy" with exit 4 while the
game is still starting. The files go in through the running game's own view of its disk (/proc/<pid>/root): the slot's
folders are the upper half of a mounted overlay, and a file put in there is not one the game is sure to see.
"""
import os
import re
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import s3keys  # noqa: E402

NAME = re.compile(r"[a-z0-9_][a-z0-9_-]*\Z")
LIB = "usr/lib/pad"
DUMP = "connectivity/dump"


def die(why, code=1):
    print("[s3live] " + why)
    sys.exit(code)


def saving(slot):
    """Is this run's boot still being kept (s3warm.py keep)? A game saved with a change in it would be another's boot."""
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open("/proc/%s/cmdline" % d, "rb") as f:
                    argv = f.read().decode("utf-8", "replace").split("\0")
            except OSError:
                continue
            at = next((i for i, a in enumerate(argv) if a.endswith("s3warm.py")), None)
            if at is not None and argv[at + 1:at + 3] == ["keep", str(slot)]:
                return True
    return False


def armed(dump):
    try:
        with open(os.path.join(dump, "mode.log"), "rb") as f:
            return b"armed:" in f.read()
    except OSError:
        return False


def ready(slot):
    """The running game's root folder, once a change can go into it."""
    pids = s3keys.game_pids(slot)
    root = "/proc/%d/root" % pids[0] if pids else ""
    if not root or saving(slot) or not armed(os.path.join(root, DUMP)):
        print("@@busy")
        sys.exit(4)
    return root


def put(src, dst, mode):
    """A copy under another name, then renamed: the game never reads half a file."""
    tmp = "%s.%d.tmp" % (dst, os.getpid())
    try:
        shutil.copyfile(src, tmp)
        os.chmod(tmp, mode)
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def said(dump, name, serial):
    """What the game said of change *serial*, None while it said nothing."""
    try:
        with open(os.path.join(dump, "live_%s.done" % name), encoding="utf-8", errors="replace") as f:
            got, _, what = f.readline().strip().partition(" ")
    except OSError:
        return None
    return what if got == serial else None


def live(slot, so, name, serial):
    if not os.path.isfile(so):
        die("no changed mode at %s" % so)
    root = ready(slot)
    dump = os.path.join(root, DUMP)
    lib = "pad_live_%s_%s.so" % (name, serial)
    swap = os.path.join(dump, "live_%s.swap" % name)
    try:
        put(so, os.path.join(root, LIB, lib), 0o755)
        if os.path.exists(swap[:-5] + ".done"):
            os.remove(swap[:-5] + ".done")
        with open(swap + ".new", "w", encoding="ascii", newline="\n") as f:
            f.write("%s /%s/%s\n" % (serial, LIB, lib))
        os.chmod(swap + ".new", 0o666)
        os.replace(swap + ".new", swap)
    except OSError as e:
        die("the changed mode could not be copied into the running game: %s" % e)
    end = time.monotonic() + 8
    while time.monotonic() < end:
        what = said(dump, name, serial)
        if what:
            print("@@live " + what)
            return
        time.sleep(0.05)
    print("@@live quiet")


def main():
    if len(sys.argv) < 3 or not sys.argv[1].isdigit():
        die(__doc__, 2)
    slot, act, rest = int(sys.argv[1]), sys.argv[2], sys.argv[3:]
    if act == "liveready" and not rest:
        ready(slot)
        return
    if len(rest) != {"live": 3, "livesaid": 2}.get(act):
        die(__doc__, 2)
    name, serial = rest[-2:]
    if not NAME.match(name) or not serial.isascii() or not serial.isdigit():
        die("not a mode's name and a change's number: %s %s" % (name, serial), 2)
    if act == "live":
        live(slot, rest[0], name, serial)
    else:
        print("@@live " + (said(os.path.join(s3keys.BASE % slot, "connectivity.up", "dump"), name, serial) or "quiet"))


if __name__ == "__main__":
    main()
