#!/usr/bin/env python3
"""s3warm.py <command> SLOT TREE GAME BUILD - start a Spike 3 game from the
state saved after its last boot when the edits allow it (PAD-2381).

s3run.sh calls it. The rule is pinball_decryptor/core/warm_start.py, what a
Spike 3 boot is made of is plugins/stern/warm_start3.py, and this is the rig's
half, as warmstart.py is Spike 2's:

  open          before the game: exit 0 = the saved boot still fits this start;
                it is unpacked in <slot>.load, changed pictures put in. Exit 1 =
                boot (the log line says why).
  loaded PID    the game is back from it, pid PID: when it is still up in a few
                seconds the saved boot is good for the next start as well
  keep PID      beside a boot, s3run.sh being pid PID: save this boot once the
                game is in attract

The saved boot is the save slot `.boot` of the title (slots.sh does not list a
dot folder). record.json beside it is written last and out of the way while it
is being loaded, so a half-made save, or one that does not load, is never used
again. Pictures are always put into the save as it was made, never into one
that was changed before.

Everything here is quiet about its own troubles and ends in a boot.
"""
import contextlib
import fcntl
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time

RIG = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(RIG)))
sys.path.insert(1, RIG)

import s3swap                                                      # noqa: E402
from pinball_decryptor import __version__                          # noqa: E402
from pinball_decryptor.core import warm_start                      # noqa: E402
from pinball_decryptor.plugins.stern import machine_settings       # noqa: E402
from pinball_decryptor.plugins.stern import warm_start3 as stern   # noqa: E402

SLOT = ".boot"
SAVE_TRIES = 3
VERSION = 1
#: The longest a boot takes to reach attract before the save is given up.
ATTRACT_S = 300
#: A save is ~1 GB until it is packed.
FREE_BYTES = 3 << 30
#: How long a loaded game must stay up before its save is trusted again.
STAYS_UP_S = 4

#: What s3run.sh was started with that no boot depends on: names, windows, sound
#: output, places on this PC. Anything not here is a boot when it differs.
IGNORED = {"PAD_" + n for n in """
    LABEL TICKET TITLE HOME ROOT SLOT LOGDIR HIDDEN TABLES CARD HOST_DRIVE
    HDVIDEO_CONF
    WINPYTHON SCREEN_GLSL WARM RIG_LOCK PROGRESS_URL SPIKE3_KEYFILE
    SPIKE3_OTP_KEY SPIKE3_STORE S3_HOME S3_KEEP_SLOT S3_AUTOGUIDE S3_PLAYFIELD
    S3_AUDIO_PLAYER S3_AUDIO_LAG_MS S3_BOX S3_BRIDGE_WAIT S3_SAVES S3_BUILD
    S3_KMOD S3_REAP_GRACE S3_APP_SLOTS S3_STORE_MODE S3_PADLED S3_SWTRACE
    S3_MODE_SO S3_MODE_FILES S3_SOUNDLOG""".split()}
IGNORED_HEADS = ("PAD_AUDIO", "PAD_GL_", "PAD_LOCK", "PAD_S3_PROG_")


def say(msg):
    print("[s3run] " + msg, flush=True)


def _sha1(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha1(f.read()).hexdigest()
    except OSError:
        return ""


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _alive(pid):
    return os.path.isdir("/proc/%d" % pid)


class Presses:
    """Whether Start or the service Select button was pressed since this was
    made. On a busy PC the save can come long after attract, and a boot kept
    with a game in play would open every later start in that game."""

    NAMES = ("START BUTTON", "SERVICE SELECT")

    def __init__(self, sd):
        self.sd = sd
        try:
            with open(os.path.join(sd, "switches.json"), encoding="utf-8") as f:
                table = json.load(f)
            self.at = [tuple(table[n]) for n in self.NAMES if n in table]
        except (OSError, ValueError):
            self.at = []
        self.pressed = self.closed()
        threading.Thread(target=self._watch, daemon=True).start()

    def closed(self):
        """A CPU board switch is a low bit of spi.in, a node's a set bit of nodesw."""
        for node, bit in self.at:
            try:
                with open(os.path.join(self.sd, "nodesw" if node else "spi.in"), "rb") as f:
                    f.seek(8 * node + bit // 8 if node else (bit - 8) // 8)
                    b = f.read(1)
            except OSError:
                continue
            if b and bool(b[0] >> (bit % 8) & 1) == bool(node):
                return True
        return False

    def _watch(self):
        while not self.pressed:
            time.sleep(0.02)
            self.pressed = self.pressed or self.closed()

    def seen(self):
        return self.pressed or self.closed()


class Rig:
    def __init__(self, slot, tree, game, build):
        self.slot, self.tree, self.build = slot, tree, build
        self.sd = "/var/tmp/pad-s3/slot" + slot
        self.title = os.path.basename(os.path.dirname(game))
        self.edits = os.path.join(self.sd, "games.up")
        self.stock = os.path.join(tree, "games")
        self.unpacked = self.sd + ".load"
        self.saves = os.path.join(os.environ.get("PAD_S3_SAVES") or os.path.join(
            os.environ.get("PAD_S3_HOME") or "/var/lib/pad-s3", "saves"), self.title)
        self.record = os.path.join(self.saves, SLOT, "record.json")
        self.aside = os.path.join(self.saves, SLOT, "record.loading")

    @contextlib.contextmanager
    def lock(self):
        """One start at a time looks at or replaces a title's saved boot."""
        os.makedirs(self.saves, exist_ok=True)
        with open(os.path.join(self.saves, ".boot.lock"), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    # -- what this boot is made of ------------------------------------------
    def _modes(self):
        """The mode library and the files put beside the game for it. The /games
        files among them (games.patch) are in the edits already."""
        out, so = {}, os.environ.get("PAD_S3_MODE_SO")
        top = os.environ.get("PAD_S3_MODE_FILES")
        if so:
            out["mode.so"] = _sha1(so)
        for folder, dirs, names in os.walk(top or "/nonexistent"):
            if folder == top and "games.patch" in dirs:
                dirs.remove("games.patch")
            for n in names:
                p = os.path.join(folder, n)
                out[os.path.relpath(p, top)] = _sha1(p)
        log = os.environ.get("PAD_S3_SOUNDLOG")          # PAD-2754: the sound log is in the saved game or it is not
        if log and os.path.isdir(log):
            out["soundlog"] = [_sha1(os.path.join(log, n)) for n in ("pad_mode.so", "game.port")
                               if os.path.isfile(os.path.join(log, n))]
        return out

    def facts(self):
        env = {k: v for k, v in os.environ.items() if k.startswith("PAD_") and v
               and k not in IGNORED and not k.startswith(IGNORED_HEADS)}
        env.setdefault("PAD_S3_AUDIO", "0")         # s3run.sh's own default, not set yet at `open`
        try:
            with open(os.path.join(self.build, ".srcsum")) as f:
                build = f.read().strip()
        except OSError:
            build = ""
        return {
            "card": [self.tree, "another card"],
            "env": [env, "another way to start the game was picked"],
            "app": [[__version__, VERSION], "the app was updated"],
            "libs": [build, "the emulator itself changed"],
            "modes": [self._modes(), "a mode changed"],
        }

    def edited(self):
        out = []
        for folder, _dirs, names in os.walk(self.edits):
            out += [os.path.relpath(os.path.join(folder, n), self.edits) for n in names]
        return [r for r in out if os.path.isfile(os.path.join(self.edits, r))]

    def file(self, rel, held=(), stock=False):
        """The core File of a game file as this start has it (the edit, else
        the card's own; *stock*: the card's own), or None."""
        path = os.path.join(self.edits, rel)
        if not stock and os.path.isfile(path):
            return stern.describe(path, rel, held, os.stat(path).st_mtime_ns)
        path = os.path.join(self.stock, rel)
        return stern.describe(path, rel, held, "card") if os.path.isfile(path) else None

    def files(self, rels, held=(), stock=False):
        got = ((rel, self.file(rel, held, stock)) for rel in sorted(rels))
        return {rel: f for rel, f in got if f}

    def settings(self):
        """The machine's settings as the slot has them stored: {id: value}.
        {} before the game has stored any; None = there, but not readable."""
        d = os.path.join(self.sd, "data.up") + machine_settings.STORE_DIR[len("/data"):] % self.title
        try:
            name = machine_settings.newest_generation(os.listdir(d))
        except OSError:
            return {}
        if not name:
            return {}
        try:
            with open(os.path.join(d, name), "rb") as f:
                rows = machine_settings.parse_store(f.read())
        except (OSError, ValueError):
            return None
        return {k.hex() if isinstance(k, bytes) else str(k): r["live"] for k, r in rows.items()}

    # -- a start -------------------------------------------------------------
    def open(self):
        with self.lock():
            rec = _load(self.record)
            if not rec:
                return 1
            held = rec.get("held") or []
            then = {rel: warm_start.File(*f) for rel, f in rec["files"].items()}
            now_rels = set(self.edited())
            # a file edited on one side only is the card's own on the other
            now = self.files(now_rels | set(then), held)
            then.update(self.files(now_rels - set(then), held, stock=True))
            rec["files"] = {rel: list(f) for rel, f in then.items()}
            settings = self.settings()
            if settings is None:
                say("Booting: this game's settings cannot be read.")
                return 1
            if not settings and rec.get("fresh"):
                settings = rec["settings"]         # both starts are a machine's first
            got = warm_start.decide(rec, self.facts(), now, settings)
            if not got.load:
                say("Booting: %s." % got.reason)
                return 1
            os.replace(self.record, self.aside)
            ok = subprocess.run(["bash", os.path.join(RIG, "s3state.sh"), "unpack",
                                 "%s/%s" % (self.title, SLOT), self.unpacked],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
            if not ok:
                shutil.rmtree(self.unpacked, ignore_errors=True)
                say("Booting: the saved boot would not load.")
                return 1
            try:
                self.put_pictures(got.swap, rec.get("index") or {})
            except s3swap.Refused as e:
                shutil.rmtree(self.unpacked, ignore_errors=True)
                os.replace(self.aside, self.record)
                say("Booting: %s." % e)
                return 1
        say("Starting from the saved boot: %s." % got.reason)
        return 0

    def put_pictures(self, rels, index):
        swaps = []
        for rel in rels:
            old = os.path.join(self.unpacked, "up", "games", rel)
            new = os.path.join(self.edits, rel)
            stock = os.path.join(self.stock, rel)
            swaps += stern.swaps(old if os.path.isfile(old) else stock,
                                 new if os.path.isfile(new) else stock, rel)
        if swaps:
            s3swap.put(self.unpacked, swaps, lambda old, n: index.get(stern.key(old), 0) > n,
                       lambda data: stern.key(data) in index)

    def loaded(self, pid):
        end = time.time() + STAYS_UP_S
        while time.time() < end:
            if not _alive(pid):
                return 1
            time.sleep(0.5)
        with self.lock():
            if os.path.exists(self.aside) and not os.path.exists(self.record):
                os.replace(self.aside, self.record)
        return 0

    # -- a boot --------------------------------------------------------------
    def keep(self, pid):
        os.nice(10)
        facts, rels, fresh = self.facts(), self.edited(), self.settings()
        before = self.files(rels)
        if not self.attract(pid):
            return 1
        presses = Presses(self.sd)
        time.sleep(1.5)
        settings = self.settings()
        if fresh is None or settings is None:
            say("this game's settings cannot be read, so its boot is not saved.")
            return 1
        with self.lock():
            for p in glob.glob(os.path.join(glob.escape(self.saves), "..", ".stage.%s.*" % SLOT)):
                if not _alive(int(p.split(".")[-1]) if p.split(".")[-1].isdigit() else 0):
                    shutil.rmtree(p, ignore_errors=True)
            if shutil.disk_usage(self.saves).free < FREE_BYTES:
                say("there is not enough disk space to save this boot.")
                return 1
            if not _alive(pid) or os.path.exists(os.path.join(self.sd, "load.result")):
                return 1
            for again in range(SAVE_TRIES):
                if again:
                    time.sleep(1)
                if presses.seen():
                    say("a game was started before this boot could be saved: the next start boots again.")
                    return 1
                # criu can meet a thread or a socket at a bad moment on a busy PC; the next try gets past it
                got = subprocess.run(["bash", os.path.join(RIG, "s3state.sh"), "save", self.slot, SLOT],
                                     env=dict(os.environ, PAD_S3_SAVE_SKIP_BANK="1"),
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                if not got.returncode or not _alive(pid):
                    break
            if got.returncode:
                for line in (got.stdout or b"").decode("utf-8", "replace").splitlines()[-6:]:
                    say("  " + line)
                say("this boot could not be saved: the next start boots again.")
                return 1
            if presses.seen():
                shutil.rmtree(os.path.dirname(self.record), ignore_errors=True)
                say("a game was started while this boot was being saved: the next start boots again.")
                return 1
            try:
                with open(os.path.join(self.sd, "s3held")) as f:
                    held = f.read().split("\n")
            except OSError:
                return 1
            held = sorted(r for r in held if r)
            files = {rel: f for rel, f in before.items() if rel not in held}
            files.update(self.files([r for r in before if r in held], held))
            rec = warm_start.make_record(facts, files, settings)
            rec.update(fresh=fresh == {}, held=held, index=stern.picture_index(self.stock, self.edits))
            with open(self.record + ".new", "w", encoding="utf-8") as f:
                json.dump(rec, f)
            os.replace(self.record + ".new", self.record)
        say("Saved this boot: the next start after a sound, picture or video edit skips it.")
        return 0

    def attract(self, pid):
        """Wait for the game to reach attract (s3prog.py's last line)."""
        end = time.time() + ATTRACT_S
        path = os.path.join(self.sd, "dump", "s3boot")
        while time.time() < end and _alive(pid):
            try:
                with open(path) as f:
                    if f.read().startswith("run 100"):
                        return True
            except OSError:
                pass
            time.sleep(0.5)
        return False


def main():
    cmd, args = sys.argv[1], sys.argv[2:]
    rig = Rig(*args[:4])
    try:
        return getattr(rig, {"open": "open", "loaded": "loaded", "keep": "keep"}[cmd])(*map(int, args[4:]))
    except Exception as e:                                         # noqa: BLE001
        if cmd != "loaded":
            say("the saved boot was skipped (%s: %s)" % (type(e).__name__, e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
