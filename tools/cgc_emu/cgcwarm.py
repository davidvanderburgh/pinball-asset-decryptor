#!/usr/bin/env python3
"""cgcwarm.py <command> BUILD TITLE NV SOUND - start a Chicago Gaming game from
the state saved after its last boot when the edits allow it (PAD-2502).

run_game.sh calls it. The rule is pinball_decryptor/core/warm_start.py, what a
Chicago Gaming boot is made of is plugins/cgc/warm_start.py, and this is the
rig's half, as s3warm.py is Spike 3's:

  look     beside a boot: work out what the card holds, so `keep` need not wait
  open     before the game: exit 0 = the saved boot still fits this start; it is
           ready in $CGC_RIG.load, changed sounds put in. Exit 1 = boot (the
           line printed says why).
  loaded   the game is back from it: when it is still up in a few seconds the
           saved boot is good for the next start as well
  keep     the game has just reached attract after a boot: save it

The saved boot is the save slot `.boot` of the title (cgcslots.sh does not list
a dot folder), one for each rig slot. record.json beside it is written last, and
is out of the way while it is being loaded, so a half-made save, or one that does
not load, is never used again. Sounds are always put into a private copy of the
save as it was made. The save keeps hard links to the sounds it was made with
(assets/), so they are there to look for when their build has been cleared away.

Everything here is quiet about its own troubles and ends in a boot.
"""
import contextlib
import fcntl
import glob
import json
import mmap
import os
import re
import shutil
import subprocess
import sys
import time

RIG = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(RIG)))

from pinball_decryptor import __version__                          # noqa: E402
from pinball_decryptor.core import criu_swap, warm_start           # noqa: E402
from pinball_decryptor.plugins.cgc import warm_start as cgc        # noqa: E402

VERSION = 1
SAVE_TRIES = 3
#: A save is ~350 MB, and a load with changed sounds needs a copy of it.
FREE_BYTES = 2 << 30
#: How long a loaded game must stay up before its save is trusted again.
STAYS_UP_S = 4
DIGESTS = ".pad_warm.json"


def say(msg):
    print(msg, flush=True)


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _store(path, what):
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump(what, f)
    os.replace(path + ".new", path)


def _copy(src, dst):
    """A copy of one file, sharing its blocks when the disk can."""
    subprocess.run(["cp", "--reflink=auto", "--sparse=auto", src, dst], check=True)


class Rig:
    def __init__(self, build, title, nv, sound):
        self.build, self.title, self.nv, self.sound = build, title, nv, sound
        self.rig = os.environ["CGC_RIG"]
        self.slot = os.environ.get("CGC_SLOT") or "0"
        with open(os.path.join(build, ".pad_program")) as f:
            self.prog = f.read().strip()
        self.game = os.path.realpath(os.path.join(build, self.prog))
        self.saves = os.path.join(os.environ["CGC_SAVES"], title)
        self.name = ".boot" + ("" if self.slot == "0" else self.slot)
        self.boot = os.path.join(self.saves, self.name)
        self.record = os.path.join(self.boot, "record.json")
        self.aside = os.path.join(self.boot, "record.loading")
        self.load = self.rig + ".load"

    @contextlib.contextmanager
    def lock(self):
        """One start at a time looks at or replaces a title's saved boot."""
        os.makedirs(self.saves, exist_ok=True)
        with open(os.path.join(self.saves, ".boot.lock"), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    # -- what this boot is made of ------------------------------------------
    def files(self):
        """``{rel: File}`` of the game's folder and the card's system files.
        Taking a sound bank apart takes seconds, so the answers stay in the
        build, each good for as long as its file is the same one."""
        cache = os.path.join(self.build, DIGESTS)
        old = _load(cache) or {}
        old = old.get("files", {}) if old.get("version") == VERSION else {}
        new, out = {}, {}
        # how many sounds share the same samples: of two that do, only one
        # changed cannot be told apart in the saved boot
        self.index = {}
        for top, head in ((self.game, ""), (os.path.join(self.build, "sysroot"), "sysroot/")):
            for folder, _dirs, names in os.walk(top):
                for n in names:
                    path = os.path.join(folder, n)
                    rel = head + os.path.relpath(path, top)
                    if n in cgc.MACHINE_FILES and not head:
                        continue
                    if os.path.islink(path):
                        out[rel] = warm_start.File(warm_start.FROZEN, 0, os.readlink(path), "system file", None)
                        continue
                    if not os.path.isfile(path):
                        continue
                    st = os.stat(path)
                    was = old.get(rel)
                    if was and was[0] == [st.st_size, st.st_mtime_ns, st.st_ino]:
                        f, keys = warm_start.File(*was[1]), was[2]
                    else:
                        f, keys = cgc.look(path, rel)
                        if head:
                            f = f._replace(what="system file")
                    new[rel] = [[st.st_size, st.st_mtime_ns, st.st_ino], list(f), keys]
                    out[rel] = f
                    for k in keys:
                        self.index[k] = self.index.get(k, 0) + 1
        if new != old:
            with contextlib.suppress(OSError):
                _store(cache, {"version": VERSION, "files": new})
        return out

    def facts(self):
        qemu = os.environ.get("CGC_QEMU", "")
        st = os.stat(qemu)
        return {
            "title": [[self.title, self.prog], "another game"],
            "app": [[__version__, VERSION], "the app was updated"],
            "emulator": [[qemu, st.st_size, int(st.st_mtime), cgc.key(_read(os.environ["CGC_SHIM"])),
                          cgc.key(_read(os.path.join(RIG, "..", "replay", "padspeed_arm.so"))),
                          os.environ.get("CGC_USER", "")], "the emulator itself changed"],
            "sound": [self.sound, "the sound output changed"],
            "playlog": [os.path.isdir(os.path.join(self.rig, "playlog")), "the sound and video log was switched"],
            "balls": [_read(os.path.join(self.rig, "balls")).decode("utf-8", "replace"),
                      "the emulator itself changed"],
        }

    def settings(self, nv):
        """The machine's settings that a boot reads once.  The scores and the
        ROM's own settings are fram.bin's (:meth:`fram`)."""
        def digest(name):
            try:
                return cgc.key(_read(os.path.join(nv, name)))
            except OSError:
                return "none"
        try:                            # one byte for each visit to the service menu
            visits = os.path.getsize(os.path.join(nv, "service"))
        except OSError:
            visits = 0
        return {"adjustments": digest("samadj.bin"), "clock": digest("host_clock_offset.bin"),
                "page": digest("pad_settings.cfg"),
                "service": visits}

    # -- a start -------------------------------------------------------------
    def open(self):
        shutil.rmtree(self.load, ignore_errors=True)
        with self.lock():
            rec = _load(self.record)
            if not rec:
                return 1
            got = warm_start.decide(rec, self.facts(), self.files(), self.settings(self.nv))
            if not got.load:
                say("Booting: %s." % got.reason)
                return 1
            try:
                was = _read(os.path.join(self.boot, "nv", "fram.bin"))
                now = _read(os.path.join(self.nv, "fram.bin"))
            except OSError:
                say("Booting: the game's settings could not be read.")
                return 1
            why, spans = cgc.fram_changes(self.prog, was, now)
            if why:
                say("Booting: %s." % why)
                return 1
            try:
                self.unpack(bool(got.swap or spans))
                if spans:
                    self.put_scores(was, now, spans)
                if got.swap:
                    self.put_sounds(got.swap, rec.get("index") or {})
            except criu_swap.Refused as e:
                shutil.rmtree(self.load, ignore_errors=True)
                say("Booting: %s." % e)
                return 1
            except Exception:
                shutil.rmtree(self.load, ignore_errors=True)
                raise
            os.replace(self.record, self.aside)
        say("Starting from the saved boot: %s." % got.reason)
        return 0

    def unpack(self, changed):
        """The save in a folder of its own.  What will be written to is a copy,
        the rest the same files under a second name."""
        os.makedirs(os.path.join(self.load, "nv"))
        for path in glob.glob(os.path.join(glob.escape(self.boot), "*")):
            name = os.path.basename(path)
            if not os.path.isfile(path) or name.startswith("record."):
                continue
            to = os.path.join(self.load, name)
            if changed and re.match(r"pages-\d+\.img$", name):
                _copy(path, to)
            else:
                os.link(path, to)
        for name in os.listdir(os.path.join(self.boot, "nv")):
            os.link(os.path.join(self.boot, "nv", name), os.path.join(self.load, "nv", name))

    def put_scores(self, was, now, spans):
        """The scores and credits as they are now, in every copy of them the
        frozen game has."""
        lo, hi = cgc.SCORES[self.prog]
        old, size, put = was[lo:hi], hi - lo, 0
        probes = sorted({old[i:i + 32]: i for i in range(0, size - 32, 32)}.items(),
                        key=lambda kv: -len(set(kv[0])))[:4]
        for path in glob.glob(os.path.join(glob.escape(self.load), "pages-*.img")):
            if not os.path.getsize(path):
                continue
            with open(path, "r+b") as f, mmap.mmap(f.fileno(), 0) as m:
                starts = set()
                for want, off in probes:
                    i = m.find(want)
                    while i >= 0:
                        starts.add(i - off)
                        i = m.find(want, i + 1)
                for s in starts:
                    if s < 0 or s + size > len(m):
                        continue
                    here = m[s:s + size]
                    if sum(a != b for a, b in zip(here, old)) > cgc.SCORES_DRIFT:
                        continue
                    for at, n in spans:
                        m[s + at - lo:s + at - lo + n] = now[at:at + n]
                    put += 1
        if not put:
            raise criu_swap.Refused("the scores or credits changed")

    def put_sounds(self, rels, index):
        swaps = []
        for rel in rels:
            swaps += cgc.swaps(os.path.join(self.boot, "assets", rel), os.path.join(self.game, rel), rel)
        if swaps:
            criu_swap.put(self.load, swaps, lambda old, n: index.get(cgc.key(old), 0) > n,
                          lambda data: cgc.key(data) in index, what="sound", word=4, late=False)

    def loaded(self):
        try:
            pid = int(_read(os.path.join(self.rig, "game.pid")))
        except (OSError, ValueError):
            return 1
        end = time.time() + STAYS_UP_S
        while time.time() < end:
            if not os.path.isdir("/proc/%d" % pid):
                return 1
            time.sleep(0.25)
        with self.lock():
            if os.path.exists(self.aside) and not os.path.exists(self.record):
                os.replace(self.aside, self.record)
        return 0

    # -- a boot --------------------------------------------------------------
    def look(self):
        os.nice(10)
        self.files()
        return 0

    def pressed(self):
        """Was Start, a coin switch or a service button (D1 to D8) pressed in
        this run? A boot kept with a game in play would open every later start
        in that game."""
        names = (_load(os.path.join(self.rig, "names.json")) or {}).get("switches") or {}
        ids = {"D%d" % n for n in range(1, 9)}
        ids.update(str(k) for k, v in names.items() if re.search(r"\bstart\b", str(v), re.I))
        try:
            with open(os.path.join(self.rig, "events")) as f:
                return any(p[1:2] == ["sw"] and p[2] in ids and p[3] == "on"
                           for p in map(str.split, f) if len(p) > 3)
        except OSError:
            return False

    def keep(self):
        if self.pressed():
            say("A game was started before this boot could be saved: the next start boots again.")
            return 1
        with self.lock():
            for p in glob.glob(os.path.join(glob.escape(self.saves), ".new.%s.*" % glob.escape(self.name))):
                pid = p.rsplit(".", 1)[-1]
                if not (pid.isdigit() and os.path.isdir("/proc/" + pid)):
                    shutil.rmtree(p, ignore_errors=True)
            if shutil.disk_usage(self.saves).free < FREE_BYTES:
                say("There is not enough disk space to save this boot.")
                return 1
            facts, files = self.facts(), self.files()
            for again in range(SAVE_TRIES):
                if again:
                    time.sleep(1)
                got = subprocess.run(["bash", os.path.join(RIG, "cgcsavestate.sh"), self.name],
                                     env=dict(os.environ, CGC_SAVE_RAW="1"),
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                if got.returncode in (0, 2, 3):
                    break
            if got.returncode:
                for line in got.stdout.decode("utf-8", "replace").splitlines()[-6:]:
                    say("  " + line)
                say("This boot could not be saved: the next start boots again.")
                return 1
            if self.pressed():
                shutil.rmtree(self.boot, ignore_errors=True)
                say("A game was started while this boot was being saved: the next start boots again.")
                return 1
            swapped = [rel for rel, f in files.items() if f.kind == warm_start.SWAP]
            for rel in swapped:
                to = os.path.join(self.boot, "assets", rel)
                os.makedirs(os.path.dirname(to), exist_ok=True)
                try:
                    os.link(os.path.join(self.game, rel), to)
                except OSError:
                    shutil.copy2(os.path.join(self.game, rel), to)
            settings = self.settings(os.path.join(self.boot, "nv"))
            rec = warm_start.make_record(facts, files, settings)
            rec["index"] = self.index
            _store(self.record, rec)
        say("Saved this boot: the next start after a sound edit skips it.")
        return 0


def main():
    cmd, args = sys.argv[1], sys.argv[2:6]
    try:
        return getattr(Rig(*args), {"look": "look", "open": "open", "loaded": "loaded", "keep": "keep"}[cmd])()
    except Exception as e:                                         # noqa: BLE001
        if cmd != "loaded":
            say("The saved boot was skipped (%s: %s)." % (type(e).__name__, e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
