#!/usr/bin/env python3
"""s1warm.py <command> - start a Spike 1 game from the state saved after its
last boot when the edits allow it (PAD-2502).

start.sh calls it. The rule is pinball_decryptor/core/warm_start.py, what a
Spike 1 boot is made of is plugins/stern/warm_start1.py, and this is the rig's
half, as s3warm.py is Spike 3's:

  can      exit 0 = this start can use or make a saved boot at all
  open     before the game: exit 0 = the saved boot still fits this card.
           Exit 1 = boot (the line printed says why).
  load     the devices are up and the loop is parked: put the saved boot in.
           Exit 1 = it would not go in, the loop boots.
  loaded   when the game is still up in a few seconds, the saved boot is good
           for the next start as well
  keep     beside a boot: wait until the game shows its pictures, save it

The saved boot is one for each title, $S1_WORK/saves/.boot/<title> (no save list
shows a dot folder). It is not tied to the card's file name, so a card written
under another name starts from it too. record.json is written last and is out of
the way while it is being loaded, so a half-made save, or one that does not
load, is never used again. dump/ and nv/ are the machine's own files the frozen
game has open or knows: a card just unpacked has none.

Everything here is quiet about its own troubles and ends in a boot.
"""
import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

RIG = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(RIG)))

from pinball_decryptor import __version__                          # noqa: E402
from pinball_decryptor.core import warm_start                      # noqa: E402
from pinball_decryptor.plugins.stern import warm_start1 as spike1  # noqa: E402

VERSION = 1
SAVE_TRIES = 3
FREE_BYTES = 1 << 30
#: How long a loaded game must stay up before its save is trusted again.
STAYS_UP_S = 4
#: How long a boot may take, and how long its pictures must move before a save.
BOOT_S = 240
SETTLE_S = 6
FRAME = 2048
#: The card's system folders. The rest of the root is the rig's or the game's.
SYSTEM = ("bin", "etc", "lib", "sbin", "spk", "usr")
#: Stands for the unpacked card's folder in a kept restore.env.
TREE = "@TREE@"


def say(msg):
    print(msg, flush=True)


def _bytes(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return b""


def tree_digest(top, folders=("",)):
    """A digest of every file (its name, link or bytes) under *top*."""
    h = hashlib.sha1()
    for sub in folders:
        for folder, dirs, names in os.walk(os.path.join(top, sub)):
            dirs.sort()
            for n in sorted(names + [d for d in dirs if os.path.islink(os.path.join(folder, d))]):
                path = os.path.join(folder, n)
                h.update(os.path.relpath(path, top).encode("utf-8", "replace") + b"\0")
                if os.path.islink(path):
                    h.update(os.readlink(path).encode("utf-8", "replace"))
                elif os.path.isfile(path):
                    h.update(spike1.sha1(path).encode())
                h.update(b"\0")
    return h.hexdigest()


class Rig:
    def __init__(self):
        self.work = os.environ.get("S1_WORK", "/home/david/s1emu")
        self.game = os.path.realpath(os.path.join(self.work, "game"))
        self.tree = os.path.dirname(self.game)
        self.root = os.path.realpath(os.path.join(self.work, "rootfs"))
        self.title = "".join(_bytes(os.path.join(self.game, ".game_name")).decode("ascii", "ignore").split())
        self.boot = os.path.join(self.work, "saves", ".boot", self.title)
        self.record = os.path.join(self.boot, "record.json")
        self.aside = os.path.join(self.boot, "record.loading")
        self.nv = os.path.join(self.root, "data", "nv")
        self.fresh = os.path.join(self.work, ".s1warm.fresh")
        # the digest of the settings this unpacked card's first boot made
        self.first = os.path.join(self.tree, ".nv_first")

    def has_settings(self):
        with contextlib.suppress(OSError):
            return bool(os.listdir(self.nv))
        return False

    def guest(self):
        got = subprocess.run(["bash", os.path.join(RIG, "s1own.sh"), "game"], stdout=subprocess.PIPE)
        pids = got.stdout.split()
        return int(pids[0]) if pids else 0

    # -- what this boot is made of -------------------------------------------
    def can(self):
        criu = os.environ.get("CRIU", "/var/tmp/criubuild/criu/criu/criu")
        ok = (os.geteuid() == 0 and os.environ.get("S1_PIVOT") == "1" and os.access(criu, os.X_OK)
              and self.title and "/" not in self.title
              and os.path.isfile(os.path.join(self.game, "image.bin"))
              # the 2012 machines, modes tried without a write, multi-boot cards
              and not os.path.exists(os.path.join(self.game, ".game_exe"))
              and not os.environ.get("S1_PAD_OVERLAY")
              and not os.path.isdir(os.path.join(self.tree, "pad_boot")))
        return 0 if ok else 1

    def facts(self, nv):
        emu = [os.environ.get("S1_QEMU", ""),
               os.path.join(os.environ.get("S1_SHIM_DIR", ""), "s1hwshim"),
               os.path.join(RIG, "cpuinfo"), os.path.join(RIG, "s1criu.c"), os.path.join(RIG, "nodebus.py")]
        return {
            "title": [self.title, "another game"],
            "app": [[__version__, VERSION], "the app was updated"],
            "emulator": [[spike1.sha1(p) for p in emu], "the emulator itself changed"],
            "system": [tree_digest(self.root, SYSTEM), "a system file changed"],
            "nv": [nv, "the game's settings or scores changed"],
            "page": [self.page(), "the settings page's values changed"],
        }

    def page(self):
        """The settings page's file (tools/padvm/s1/s1_page.h): the frozen game read it as it started."""
        try:
            return spike1.sha1(os.path.join(self.root, "data", "pad_settings.cfg"))
        except OSError:
            return ""

    # -- a start -------------------------------------------------------------
    def open(self):
        with contextlib.suppress(OSError):
            os.unlink(self.fresh)
        if not self.has_settings():             # for `keep`: the game makes it at once
            with open(self.fresh, "w"):
                pass
        try:
            with open(self.record, encoding="utf-8") as f:
                rec = json.load(f)
        except (OSError, ValueError):
            return 1
        # A card just unpacked has no settings of its own yet: it would make the
        # ones the saved boot has, if that was a machine's first boot too.
        if self.has_settings():
            nv = tree_digest(self.nv)
        else:
            nv = rec["facts"]["nv"][0] if rec.get("fresh") else ""
        got = warm_start.decide(rec, self.facts(nv), spike1.describe(self.game, rec["cut"]), {"read": 1})
        if not got.load:
            say("Booting: %s." % got.reason)
            return 1
        with open(os.path.join(self.boot, "restore.kept"), encoding="utf-8") as f:
            env = f.read()
        with open(os.path.join(self.boot, "restore.env"), "w", encoding="utf-8") as f:
            f.write(env.replace(TREE, self.tree))
        os.replace(self.record, self.aside)
        say("Starting from the saved boot: %s." % (spike1.LATE_WORDS if got.changed else got.reason))
        return 0

    def load(self):
        end = time.time() + 15
        while not os.path.exists(os.path.join(self.work, "holdoff.parked")):
            if time.time() > end:
                break
            time.sleep(0.1)
        subprocess.run(["cp", "-a", os.path.join(self.boot, "dump", "."),
                        os.path.join(self.root, "dump")], check=True)
        if not self.has_settings():
            subprocess.run(["cp", "-aT", os.path.join(self.boot, "nv"), self.nv], check=True)
            with open(self.first, "w") as f:
                f.write(tree_digest(self.nv))
        got = subprocess.run(["bash", os.path.join(RIG, "s1restorestate.sh"), "boot"],
                             env=dict(os.environ, S1_SLOT_DIR=self.boot),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if got.returncode:
            for line in got.stdout.decode("utf-8", "replace").splitlines()[-6:]:
                say("  " + line)
            say("Booting: the saved boot did not load.")
            return 1
        return 0

    def loaded(self):
        pid = self.guest()
        end = time.time() + STAYS_UP_S
        while time.time() < end:
            if not pid or not os.path.isdir("/proc/%d" % pid):
                return 1
            time.sleep(0.25)
        if os.path.exists(self.aside) and not os.path.exists(self.record):
            os.replace(self.aside, self.record)
        return 0

    # -- a boot --------------------------------------------------------------
    def touched(self):
        """What a coin, a button or a ball in play changes. A boot kept with a
        game in play would open every later start in that game."""
        try:
            ball = json.loads(_bytes(os.path.join(self.work, "s1ball.state")) or b"{}")
        except ValueError:
            ball = {}
        sw = _bytes(os.path.join(self.work, "s1sw.input"))
        return (sw if any(sw) else b"", _bytes(os.path.join(self.root, "data", "s1cpusw.input")),
                bool(_bytes(os.path.join(self.work, "s1ball.cmd"))),
                ball.get("balls") == ball.get("nballs") and not ball.get("in_shooter"))

    def wait(self):
        """``(pid, touched)`` once the game has shown moving pictures for a
        while, all of it one run of the game. ``(0, ...)``: it never did."""
        end, pid, since, at, seen = time.time() + BOOT_S, 0, 0, 0, set()
        cap = os.path.join(self.work, "spi0.cap")
        while time.time() < end:
            time.sleep(0.3)
            now = self.guest()
            if not now:
                pid = 0
                continue
            try:
                size = os.path.getsize(cap)
            except OSError:
                size = 0
            if now != pid:
                pid, since, at, seen = now, 0, size - size % FRAME, set()
            with contextlib.suppress(OSError), open(cap, "rb") as f:
                last = size - size % FRAME - FRAME
                if last >= at:
                    f.seek(last)
                    frame = f.read(FRAME)
                    if any(frame) and len(seen) < 8:
                        seen.add(frame)
            if len(seen) >= 2:
                since = since or time.time()
                if time.time() - since >= SETTLE_S:
                    return pid, self.touched()
        return 0, None

    def keep(self):
        os.nice(10)
        fresh = os.path.exists(self.fresh)
        # the card as this boot reads it, before anyone can write it again
        cut = spike1.cut(os.path.join(self.game, "image.bin"), os.path.join(self.game, "game"))
        files = spike1.describe(self.game, cut)
        pid, before = self.wait()
        if not pid:
            say("The game never got going, so this boot was not saved.")
            return 1
        if any(before[0]) or before[2] or not before[3]:
            say("A game was started before this boot could be saved: the next start boots again.")
            return 1
        if shutil.disk_usage(self.work).free < FREE_BYTES:
            say("There is not enough disk space to save this boot.")
            return 1
        os.makedirs(os.path.dirname(self.boot), exist_ok=True)
        for _ in range(SAVE_TRIES):
            nv = tree_digest(self.nv)
            got = subprocess.run(["bash", os.path.join(RIG, "s1savestate.sh"), "boot"],
                                 env=dict(os.environ, S1_SLOT_DIR=self.boot, S1_SAVE_NOPACK="1"),
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if got.returncode == 0 and tree_digest(self.nv) == nv:
                break
            time.sleep(1)
        else:
            for line in got.stdout.decode("utf-8", "replace").splitlines()[-6:]:
                say("  " + line)
            shutil.rmtree(self.boot, ignore_errors=True)
            say("This boot could not be saved: the next start boots again.")
            return 1
        if self.touched() != before or self.guest() != pid:
            shutil.rmtree(self.boot, ignore_errors=True)
            say("A game was started while this boot was being saved: the next start boots again.")
            return 1
        subprocess.run(["cp", "-a", os.path.join(self.root, "dump"), os.path.join(self.boot, "dump")], check=True)
        subprocess.run(["cp", "-a", self.nv, os.path.join(self.boot, "nv")], check=True)
        env = os.path.join(self.boot, "restore.env")
        with open(env, encoding="utf-8") as f:
            kept = f.read().replace(self.tree + "/", TREE + "/")
        with open(os.path.join(self.boot, "restore.kept"), "w", encoding="utf-8") as f:
            # no "game" line: that one names the card's file, and any card that
            # passes `open` will do
            f.write("".join(ln for ln in kept.splitlines(True) if not ln.startswith("game ")))
        rec = warm_start.make_record(self.facts(nv), files, {"read": 1})
        if fresh:
            with open(self.first, "w") as f:
                f.write(nv)
        rec.update(cut=cut, fresh=_bytes(self.first).decode("ascii", "ignore") == nv)
        with open(self.record + ".new", "w", encoding="utf-8") as f:
            json.dump(rec, f)
        os.replace(self.record + ".new", self.record)
        say("Saved this boot: the next start after a picture or sound edit skips it.")
        return 0


def main():
    cmd = sys.argv[1]
    try:
        return getattr(Rig(), {"can": "can", "open": "open", "load": "load",
                               "loaded": "loaded", "keep": "keep"}[cmd])()
    except Exception as e:                                         # noqa: BLE001
        if cmd not in ("can", "loaded"):
            say("The saved boot was skipped (%s: %s)." % (type(e).__name__, e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
