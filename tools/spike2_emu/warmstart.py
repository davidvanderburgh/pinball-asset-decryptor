#!/usr/bin/env python3
"""warmstart.py <command> - start the game from the state saved after its last
boot when an edit allows it (PAD-2281).

watch.sh calls it; the rule is pinball_decryptor/core/warm_start.py, what a
Stern boot is made of is plugins/stern/warm_start.py, and this is the rig's
half: the facts, the settings of the running game, the save and the load.

  open              before a cold start's guest: are the machine's settings
                    still the ones the last run stopped with?
  keep <pid> cold   beside a cold start: load the saved boot if it still fits,
                    else save this boot once it reaches attract
  keep <pid> boot   beside a Restart game that boots: only the save
  restart           Restart game, the old game still up, the edits staged:
                    exit 0 = loaded, 1 = boot it
  settings          teardown, the game still up: note its settings
  close             teardown, the game gone: seal them with the machine's memory

The saved boot is the save slot `.boot` of the title (slots.sh does not list a
dot folder). Its record.json is written last and taken away while it is being
loaded, so a half-made save, or one that would not load, is never used again.

Everything here is quiet about its own troubles and ends in a boot.
"""
import glob
import hashlib
import json
import os
import subprocess
import sys
import time

RIG = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(RIG)))
sys.path.insert(1, RIG)

import mechguard                                                 # noqa: E402
import padpath                                                   # noqa: E402
import runrec                                                    # noqa: E402
from pinball_decryptor import __version__                        # noqa: E402
from pinball_decryptor.core import warm_start                    # noqa: E402
from pinball_decryptor.plugins.stern import warm_start as stern  # noqa: E402

SLOT = ".boot"
#: The longest a boot takes to reach attract before the save is given up.
ATTRACT_S = 300

#: What watch.sh was started with that no boot depends on: names, windows,
#: sound output, places on this PC. Anything not here is a boot when it differs.
IGNORED = {"PAD_" + n for n in """
    LABEL TICKET TITLE HOME ROOT SLOT SLOTDIR LOGDIR PATHS_SLOT HIDDEN VISIBLE
    PLAYFIELD SPEED BOARD PACER PACER_SCRIPT HOST_DRIVE WINPYTHON STATE_SUDO
    SCREEN_GLSL RECORD OVERRIDE_DIR OVERRIDE_STAGE CARD CARD_CACHE
    CARD_CACHE_DIR SOUNDLOG_STAGE AUTO_ATTRACT WARM RIG_LOCK
    MENUSHOT_GAME MENUSHOT_WAIT""".split()}
IGNORED_HEADS = ("PAD_AUDIO", "PAD_GL_", "PAD_LOCK")


def say(msg):
    print("[watch] " + msg, flush=True)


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


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(path + ".new", path)


class Rig:
    def __init__(self):
        self.root = padpath.root()
        self.game = os.environ["PAD_GAME"]
        self.watch = int(os.environ.get("PAD_WARM_WATCH") or 0)      # none from killgame.sh
        self.saves = os.path.join(self.root, "saves", self.game)
        self.record = os.path.join(self.saves, SLOT, "record.json")
        self.seal = os.path.join(self.saves, SLOT + ".seal.json")
        self.now = os.path.join(self.saves, SLOT + ".settings.json")
        self.noted = os.path.join(self.saves, SLOT + ".stopping.json")
        self.log = os.path.join(self.root, "dump", "game.out")
        self.stage = os.path.join(os.environ.get("PAD_SLOTDIR") or os.environ["PAD_HOME"],
                                  "override")

    # -- what this boot is made of ------------------------------------------
    def _env(self):
        """The PAD_* settings watch.sh was STARTED with: its own exports come
        and go as it runs, these cannot change."""
        with open("/proc/%d/environ" % self.watch, "rb") as f:
            env = dict(x.split("=", 1) for x in f.read().decode("utf-8", "replace").split("\0")
                       if x.startswith("PAD_") and "=" in x)
        return {k: v for k, v in env.items()
                if v and k not in IGNORED and not k.startswith(IGNORED_HEADS)}

    def _modes(self, env):
        paths = [p for v in env.values() if v.startswith("/") for p in v.split(":")
                 if os.path.isfile(p)]
        # PAD-2078: the port and the modes' picture packs too, which the runtime reads once as it boots
        for kind in ("*.cfg", "game.port", "*.assets", "*.padgfx"):
            paths += glob.glob(os.path.join(self.root, "dump", kind))
        paths.append(os.path.join(self.root, "lib", "pad_mode.so"))
        # PAD-2704: the modes changed while the game ran, which a restarted game loads as it boots
        paths += glob.glob(os.path.join(self.root, "dump", "live_*.swap"))
        paths += glob.glob(os.path.join(self.root, "lib", "pad_live_*.so"))
        return {p: _sha1(p) for p in sorted(paths)}

    def _libs(self, paths):
        """By content: every Start puts the same pad_mode.so in again, with a
        new stamp (about 15 MB in all, off the rig's own disk)."""
        return {p: _sha1(self.root + p) for p in paths}

    def facts(self, libs):
        env = self._env()
        card = os.environ.get("PAD_CARD") or ""
        st = os.stat(card) if os.path.isfile(card) else None
        return {
            "card": [[card, st and st.st_size, st and st.st_mtime], "another card"],
            "env": [env, "another way to start the game was picked"],
            "app": [__version__, "the app was updated"],
            "libs": [self._libs(libs), "the emulator itself changed"],
            "modes": [self._modes(env), "a mode changed"],
        }

    def files(self):
        return stern.files(self.stage, self.game)

    def nvram(self):
        """A digest of all the machine remembers (settings, scores, audits)."""
        h = hashlib.sha1()
        paths = [p for _r, p in runrec.nvram_items(self.root, self.game)]
        paths.append(os.path.join(self.root, "data", "padkeep-%s.json" % self.game))
        for top in paths:
            inside = [top] if os.path.isfile(top) else sorted(
                os.path.join(d, n) for d, _s, names in os.walk(top) for n in names)
            for p in inside:
                h.update(("%s %s\n" % (p, _sha1(p))).encode())
        return h.hexdigest()

    # -- the running game ---------------------------------------------------
    def settings(self, pid):
        """The running game's operator settings, or {}. The ones the rig
        itself holds (mechguard.py) are left out."""
        try:
            elf = mechguard.game_elf(pid)
            ids, hold, (table, elem) = mechguard.cached(elf, self.game)
            live = mechguard.Live(pid, table, elem, mechguard.game_base(pid))
            skip, out = set(map(int, ids)) | ({hold[0]} if hold else set()), {}
            bad = 0                     # entry 0 is not a setting; the end is a run of them
            for i in range(4096):
                try:
                    v, ck = live.get(i)
                except Exception:                              # noqa: BLE001
                    break
                if ck != ~sum(v.to_bytes(4, "little", signed=True)) & 0xff:
                    bad += 1
                    if bad == 3:
                        break
                    continue
                bad = 0
                if i not in skip:
                    out[str(i)] = v
            return out if len(out) >= 20 else {}
        except Exception:                                      # noqa: BLE001
            return {}

    def mapped(self, pid):
        """The rig's and the card's libraries the game has mapped."""
        with open("/proc/%d/maps" % pid) as f:
            paths = {x.split(None, 5)[5].strip() for x in f if len(x.split(None, 5)) == 6}
        return sorted(p for p in paths if p.startswith(("/lib/", "/usr/")) and ".so" in p
                      and not p.startswith("/lib/pad_live_"))       # a changed mode: _modes has it

    def guest(self):
        out = subprocess.run(["bash", "-c", '. "$1/padslot.sh"; pad_pids -x game | head -1',
                              "_", RIG], stdout=subprocess.PIPE).stdout.split()
        return int(out[0]) if out else None

    # -- the choice, the load, the save -------------------------------------
    def decide(self, settings):
        rec = _load(self.record)
        return warm_start.decide(rec, self.facts((rec or {}).get("libs") or []),
                                 self.files(), settings)

    def load(self, reason):
        say("Starting from the saved boot: %s." % reason)
        aside = self.record + ".loading"
        os.replace(self.record, aside)
        env = dict(os.environ, PAD_LOAD_ELSE_BOOT="1")
        r = subprocess.run(["bash", RIG + "/loadgame.sh", self.game + "/" + SLOT], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if r.returncode == 0:
            # "changed" is from here on: what this game runs with now
            rec = _load(aside)
            rec["files"] = {k: list(v) for k, v in self.files().items()}
            _write(self.record, rec)
            os.remove(aside)
            return True
        for line in r.stdout.decode("utf-8", "replace").splitlines()[-6:]:
            say("  " + line)
        say("Booting: the saved boot would not load.")
        return False

    def save(self, pid):
        """Wait for attract, save, and record what this boot was made of."""
        facts_files = self.files()
        t0 = time.time()
        while not self.at_attract():
            if time.time() - t0 > ATTRACT_S or not os.path.exists("/proc/%d" % pid):
                return
            time.sleep(0.25)
        if self.logged(b"could not start the video pipeline"):
            # the video decoder was not up in time (a PC that stalled): every
            # start from this boot would come back with no video
            say("a video did not start this time, so this boot is not saved.")
            return
        settings, libs = self.settings(pid), self.mapped(pid)
        if not settings:
            say("this game's settings cannot be read, so its boot is not saved.")
            return
        r = subprocess.run(["bash", RIG + "/savegame.sh", SLOT], env=dict(os.environ, PAD_SAVE_LOG="1"),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if r.returncode:
            return
        rec = warm_start.make_record(self.facts(libs), facts_files, settings)
        rec["libs"] = libs
        _write(self.record, rec)
        say("saved this boot: the next start after a video or sound edit skips it.")

    def logged(self, words):
        try:
            with open(self.log, "rb") as f:
                return words in f.read()
        except OSError:
            return False

    def at_attract(self):
        return self.logged(b"[led] light show running")


def main(argv):
    rig, cmd = Rig(), argv[1]
    if cmd == "open":
        seal = _load(rig.seal) or {}
        for p in (rig.seal, rig.now, rig.noted):
            if os.path.exists(p):
                os.remove(p)
        if seal and seal.get("nvram") == rig.nvram():
            _write(rig.now, seal["settings"])
    elif cmd == "keep":
        root, t0, pid = int(argv[2]), time.time(), None
        while not pid or mechguard.game_base(pid) is None:
            if time.time() - t0 > 180 or not os.path.exists("/proc/%d" % root):
                return 0
            time.sleep(0.1)
            pid = mechguard.find_game(root)
        if argv[3] == "cold":
            d = rig.decide(_load(rig.now) or {})
            if d.load:
                if rig.load(d.reason):
                    return 0
                # refused with this boot still going: save it. Gone: loadgame.sh
                # has asked watch.sh for a new boot, which saves itself.
            else:
                say("Booting: %s." % d.reason)
        rig.save(pid)
    elif cmd == "restart":
        pid = rig.guest()
        d = rig.decide(rig.settings(pid) if pid else {})
        if d.load and not d.changed:
            say("Booting: no edit has changed since the last boot.")
            return 1
        if not d.load:
            say("Booting: %s." % d.reason)
            return 1
        return 0 if rig.load(d.reason) else 1
    elif cmd == "settings":
        pid = rig.guest()
        # the app's Stop (killgame.sh) noted them before it ended the game
        settings = (rig.settings(pid) if pid else {}) or _load(rig.noted)
        if settings:
            _write(rig.now, settings)
        elif os.path.exists(rig.now):
            os.remove(rig.now)
    elif cmd == "stopping":
        if os.path.exists(rig.noted):
            os.remove(rig.noted)
        pid = rig.guest() if os.path.exists(rig.record) else None
        settings = rig.settings(pid) if pid else {}
        if settings:
            _write(rig.noted, settings)
    elif cmd == "close":
        settings = _load(rig.now)
        if settings:
            _write(rig.seal, {"nvram": rig.nvram(), "settings": settings})
            os.remove(rig.now)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
