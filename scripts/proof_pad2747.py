"""PAD-2747 rig proof: Practice mode with NO custom mode of ours, and every one of the game's own modes played from it.

    proof_pad2747.py <key> [--only id,id] [--end] [--shots id,id]      (as root in PAD-Runtime; proof_pad2747.sh does it)

One rig slot, hidden and muted.  The folder staged holds a title.cfg with "practice = on" and nothing else.  Per mode:
the practice menu (both flippers held), right flipper to the mode, Start, plunge, a playfield switch; the runtime's log
must say the mode is started and RUNS; nobody flips, so the flippers go off; every ball drains; the practice game must
end and the menu come back on the same pick.  --end: the playfield is hit until the mode ENDS by itself instead.
<out>/<key>/result.txt has a line per mode."""
import argparse, json, os, random, re, shutil, signal, subprocess, sys, time
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = "/mnt/c/tmp/PAD-2747/rig"
IM = "/mnt/e/D-drive backup 2026-12-23/Pinball/images/"
WHO = "PAD-2747"
TITLES = {      # key: (kind, port label, the switch that says the ball is on the playfield, update)
    "tank": ("ap", "galactic_tank_force-26.07.27B", "leftInlane", IM + "AP/tank-gamecode_26.07.27B.pkg"),
    "tank25": ("ap", "galactic_tank_force-25.08.28", "leftInlane", IM + "AP/tank-gamecode_25.08.28.pkg"),
    "bbq": ("ap", "bbq-24.07.04", "leftInlane", IM + "AP/bbq-gamecode_24.07.04.pkg"),
    "hot": ("ap", "hot_wheels-21.10.24", "leftInlane", IM + "AP/hotwheels-gamecode_21.10.24.pkg"),
    "houdini": ("ap", "houdini-21.10.25", "leftInlane", IM + "AP/houdini-gamecode_21.10.25.pkg"),
    "lov": ("ap", "legends_of_valhalla-26.08.22", "LeftSlingShot", IM + "AP/lov-gamecode_26.08.22.pkg"),
    "lov25": ("ap", "legends_of_valhalla-25.08.27", "LeftSlingShot", IM + "AP/lov-gamecode_25.08.27.pkg"),
    "okto": ("ap", "oktoberfest-22.09.19", "leftInlane", IM + "AP/okto-gamecode_22.09.19.pkg"),
    "tbl": ("dp", "big_lebowski-1.15", "leftInlane", os.environ.get("DP_BUILD", "TBL_justin_113_v10+TBL-v1.15")),
    "ac": ("rm", "alice_cooper-1.1.0.5", "slingl", IM + "Spooky/ac-gamecode.pkg"),
    "rm": ("rm", "rick_and_morty-2022.09.02", "leftInlane", IM + "Spooky/rm-gamecode-20220902.pkg"),
    "h78": ("spk", "halloween_78-1.18.1", "slingl", IM + "Spooky/code_H78.pkg"),
    "um": ("spk", "ultraman-1.18", "slingl", IM + "Spooky/code_UM.pkg"),
    "tcm": ("spk", "texas_chainsaw-1.00", "left_inlane", IM + "Spooky/tcm-1_00.pkg"),
    "bj": ("spk", "beetlejuice-2026.09.15.11", "left_inlane", IM + "Spooky/v2026.09.15.11.beetlejuice"),
    "ed": ("spk", "evil_dead-2026.07.15", "left_inlane", IM + "Spooky/2026.07.15.ed"),
    "scooby": ("spk", "scooby_doo-2025.12.01.09", "left_inlane", IM + "Spooky/v2025.12.01.09.scooby"),
    "looney": ("spk", "legends_of_tera-2025.10.08", "inlane_left", IM + "Spooky/2025.10.08.looney"),
    "looney0301": ("spk", "legends_of_tera-2025.03.01", "inlane_left", IM + "Spooky/2025.03.01.looney"),
    "bof_labyrinth": ("bof", "labyrinth-2026.01.30", "inlane_left", IM + "BoF/lab.fun"),
    "bof_dune": ("bof", "dune-2026.11.10", "inlane_left", IM + "BoF/dune.fun"),
    "bof_winchester": ("bof", "winchester-2026.04.29", "inlane_left", IM + "BoF/winchester.fun"),
    "bof_bonjovi": ("bof", "bonjovi-2026.10.01", "inlane_left", IM + "BoF/bon-jovi_2026.10.01.fun"),
}
# what the numbered boards (spk, bof) call the switches the sweep needs, first match first
NAMES = {"coin1": ("coin_1", "coinLeft", "coin", "coin_drop", "right_coin"), "startButton": ("start", "startButton", "start_button"),
         "launch": ("launch", "launchbutton", "launch_button"), "tilt": ("tilt",),
         "action": ("action_button", "actionButton", "action"),
         "flipperLwL": ("flipper_button_ll", "leftFlipper", "left_flipper_button"),
         "flipperLwR": ("flipper_button_lr", "rightFlipper", "right_flipper_button")}
FORMS = {"ap": "ap_emu/appath.sh", "dp": "dp_emu/dppath.sh", "rm": "spooky_emu/spkpath.sh", "spk": "spooky_emu/spkpath.sh",
         "bof": "bof_emu/bofpath.sh"}
BALL = r"new_game_started|ball_start \(|ball_started \(|ball starting \("


def run(cmd, **k):
    return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **k).stdout.decode("utf8", "replace")


class Rig:
    def __init__(self, key, out):
        self.key, self.out = key, out
        self.kind, self.label, self.hit, self.upd = TITLES[key]
        self.lock = REPO + "/tools/spike2_emu/riglock.sh"
        self.boots, self.slot, self.proc, self.asked = 0, None, None, 0

    def say(self, s):
        s = time.strftime("%H:%M:%S ") + s
        print(s, flush=True)
        with open(self.out + "/result.txt", "a") as f:
            f.write(s + "\n")

    def stage(self):
        for p in (("tools", "proc_modes"), ("tools", "bof_emu", "modes"), ("tools", "spooky_emu", "modes"), ()):
            sys.path.insert(0, os.path.join(REPO, *p))
        mk = __import__({"rm": "mkspkmodes", "spk": "mkspkmodes", "bof": "mkbofmodes"}.get(self.kind, "mkprocmodes"))
        self.port = mk.load_port(self.label)
        md, self.pad = self.out + "/modes", self.out + "/pad"
        shutil.rmtree(md, True), shutil.rmtree(self.pad, True)
        os.makedirs(md)
        with open(md + "/title.cfg", "w", newline="\n") as f:
            f.write("game = %s\npractice = on\n" % self.port.get("game", self.label))
        mk.stage(md, self.pad, self.port)
        import practice_games as PG
        self.games = PG.of(self.port)
        self.say("%s: staged with no custom mode, %d modes of the game's own" % (self.label, len(self.games)))
        self.sws = sorted(self.port["switches"])

    def take(self):
        for _ in range(4000):
            m = re.search(r"^slot=(\S+)", run(["bash", self.lock, "take", "--any", WHO, "practice " + self.key]), re.M)
            if m:
                self.slot = m.group(1)
                break
            time.sleep(4)
        else:
            sys.exit("no free rig")
        self.env = dict(os.environ, PAD_SLOT=self.slot, PAD_LABEL=WHO, PAD_HIDDEN="1", PAD_VISIBLE="0", PAD_AUDIO="0",
                        PADMODES_DIR=self.pad + ("/modes" if self.kind == "dp" else ""), SPK_PAD_OVERLAY=self.pad)
        if self.kind == "bof":
            self.env.update(BOF_TITLE=self.key[4:], BOF_PAD_OVERLAY=self.pad)
        self.paths()
        self.keep = subprocess.Popen(["bash", "-c", 'while sleep 60; do bash "$0" use "$1" "$2" "$3"; done', self.lock, self.slot,
                                      WHO, "practice " + self.key], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def paths(self):
        T = REPO + "/tools/"
        var = {"ap": "AP_RIG", "dp": "DP_RIG", "rm": "SPP_RIG", "spk": "SPK_RIG", "bof": "BOF_RIG"}[self.kind]
        src = '. "%s"' % (T + FORMS[self.kind]) + ('; . "%sspooky_emu/proc/sppath.sh"' % T if self.kind == "rm" else "")
        rig = run(["bash", "-c", src + '; echo "RIG=$%s"' % var], env=self.env).split("RIG=")[-1].strip()
        self.T = T + {"ap": "ap_emu", "dp": "dp_emu", "rm": "spooky_emu", "spk": "spooky_emu", "bof": "bof_emu"}[self.kind]
        self.log = rig + {"bof": "/pad/pad_modes.log", "spk": "/tmp/pad_modes.log" if self.key.startswith("looney") else "/logs/padunity.log", "ap": "/padmodes.log", "dp": "/vm/padmodes.log",
                          "rm": "/game/%s/pad/padmodes.log" % ("RickAndMorty" if self.key == "rm" else "code")}[self.kind]
        self.rig = rig
        self.shotsh = self.T + ("/proc/shot.sh" if self.kind == "rm" else "/shot.sh")

    # ---- the game's log
    def text(self, at=0):
        try:
            with open(self.log, "rb") as f:
                f.seek(at)
                return f.read().decode("utf8", "replace")
        except OSError:
            return ""

    def size(self):
        try:
            return os.path.getsize(self.log)
        except OSError:
            return 0

    def until(self, rx, at, secs, every=None):
        t = time.time()
        while time.time() - t < secs:
            m = re.search(rx, self.text(at))
            if m:
                return m
            every() if every else time.sleep(0.25)
        return None

    # ---- the switches
    def sh(self, *a):
        return run(["bash"] + [str(x) for x in a], env=self.env, cwd=self.T)

    def num(self, n):
        ids = self.port["switch_ids"]
        return next((ids[k] for k in NAMES.get(n, (n,)) if k in ids), None)

    def ctl(self, *a):
        return self.sh(self.T + "/ctl.sh", *a)

    def tap(self, n, ms=150):
        if self.kind in ("spk", "bof"):
            if self.num(n) is not None:
                self.ctl("tap", self.num(n), ms)
        elif self.kind == "rm":
            self.sh(self.T + "/proc/sw.sh", "tap", n, ms)
        else:
            run(["python3", "sw.py", n, "tap", str(ms)], env=self.env, cwd=self.T)

    def flip(self, side, on):
        n = "flipperLwL" if side == "l" else "flipperLwR"
        if self.kind in ("spk", "bof"):
            self.ctl("sw", self.num(n), 1 if on else 0)
        elif self.kind == "rm":
            self.sh(self.T + "/proc/sw.sh", "sw", n, 1 if on else 0)
        else:
            w = ("close", "open") if self.kind == "ap" else ("down", "up")
            run(["python3", "sw.py", n, w[0 if on else 1]], env=self.env, cwd=self.T)

    def click(self, side):
        self.flip(side, 1), time.sleep(0.12), self.flip(side, 0), time.sleep(0.3)

    def coin(self):
        self.tap("credit1" if self.kind == "dp" else "coin1")
        if self.kind in ("ap", "bof"):
            time.sleep(0.4), self.tap("coin1")

    def plunge(self):
        if self.kind in ("spk", "bof"):       # Launch first: Scooby-Doo waits for it at its characters
            self.tap("launch", 200), time.sleep(1)
            for _ in range(7):                # the ball can still be on its way to the lane, or the game at a choice
                self.ctl("plunge"), time.sleep(1.5)
                if re.search(r'"in_play": *[1-9]', self.ctl("state")):
                    break
        elif self.kind == "ap":
            self.sh(self.T + "/ctl.sh", "plunge")
        elif self.kind == "dp":
            self.tap("launchButton", 200), time.sleep(1), self.tap("shooterLaneExit")
        else:
            self.tap("launchBall" if self.key == "rm" else "launchBallButton", 200)

    def home(self):
        """A multiball can leave a ball in the lane at game over; on the machine it is launched and rolls home."""
        if self.kind == "ap":
            self.ctl("reset"), time.sleep(1.5)

    def drain(self, first=True):
        if self.kind in ("spk", "bof"):
            if self.kind == "bof" and first:  # its ball saver serves a drained ball back, so tilt it first
                for _ in range(3):
                    self.tap("tilt", 200), time.sleep(4.5)
            if "ok" not in str(self.ctl("drain")):    # a ball served back waits in the lane: the game launches it itself
                t = time.time()                       # (Hero From The Sky 7.5 s after it is loaded), else send it out
                while time.time() - t < 10 and not re.search(r'"in_play": *[1-9]', str(self.ctl("state"))):
                    time.sleep(0.5)
                if "ok" not in str(self.ctl("drain")):
                    self.ctl("plunge"), time.sleep(1), self.ctl("drain")
        elif self.kind == "ap":               # a ball served into the lane goes out first
            self.ctl("plunge"), time.sleep(0.8)
            log = open(self.rig + "/rig.log", errors="replace").read()
            has = re.findall(r"rest: .*? holds (\d+)", log)
            now = re.findall(r"trough: .*?(\d+) (?:left|in the trough)", log)
            if not (has and now and now[-1] == has[-1]):      # never a ball more than the game owns: Hot Wheels has a 7th place
                self.tap(self.hit)            # a ball that touches nothing for 20 s starts the game's ball search
                self.ctl("drain")
        elif self.kind == "dp":
            for k in range(1, 7):
                self.tap("trough%d" % k, 120)
        else:
            self.sh(self.T + "/proc/sw.sh", "drain")

    def initials(self):
        """Answers the game's own "enter your initials" screen (30 s for each award, and far more on a busy PC): both
        flippers jump to END on Barrels of Fun, launch or action picks the letter.  Start only where it is the one button
        that picks (Legends of Valhalla), one step left of A to "done", once a game: elsewhere it adds a player."""
        if self.kind in ("spk", "bof"):
            self.flip("l", 1), self.flip("r", 1), time.sleep(0.3), self.flip("l", 0), self.flip("r", 0), time.sleep(0.3)
            self.tap("action"), self.tap("launch"), time.sleep(0.6)
            return
        time.sleep(0.5)
        if self.kind == "ap" and self.asked:
            with open(self.rig + "/game.out", errors="replace") as f:
                f.seek(self.asked)
                seen = "  HD_InitialEntryMode " in f.read()
            if seen:
                self.asked = 0                    # answered: a second Start would begin a game
                time.sleep(1.5), self.click("l"), time.sleep(0.7), self.tap("startButton", 200)

    def shot(self, name):
        self.sh(self.shotsh, self.out + "/" + name + ".png")

    # ---- boot, menu, one mode
    def kill(self):
        if self.boots:
            shutil.copy(self.log, "%s/game%d.log" % (self.out, self.boots)) if os.path.exists(self.log) else None
            for n in ("game.out", "rig.log"):
                if os.path.exists(self.rig + "/" + n):
                    shutil.copy(self.rig + "/" + n, "%s/%s%d" % (self.out, n, self.boots))
        self.sh(self.T + "/killgame.sh")
        if self.kind == "rm":
            self.sh(self.T + "/proc/killgame.sh")
        self.sh(self.T + "/stop.sh")
        if self.proc:
            self.proc.poll() is None and self.proc.kill()
        time.sleep(3)

    def boot(self):
        self.kill()
        self.boots += 1
        if os.path.exists(self.log):
            os.remove(self.log)
        run(["find", self.rig, "-name", "pad_settings.cfg", "-delete"])
        cmd = ["bash", self.T + ("/run_game.sh" if self.kind == "dp" else "/watch.sh"), self.upd]
        self.proc = subprocess.Popen(cmd, env=self.env, stdin=subprocess.DEVNULL,
                                     stdout=open("%s/boot%d.out" % (self.out, self.boots), "w"), stderr=subprocess.STDOUT)
        if not self.until(r"PadModes joined|PadRuntime added|joined the game", 0, 1500):
            self.say("BOOT FAILED: " + open("%s/boot%d.out" % (self.out, self.boots)).read()[-400:])
            return False
        self.say("boot %d on rig %s: the runtime joined" % (self.boots, self.slot))
        time.sleep(20)
        return True

    def menu(self):
        """The practice menu up, from attract -> the name it is on."""
        for _ in range(8):
            at = self.size()
            self.flip("l", 1), self.flip("r", 1)
            time.sleep(2.4)
            self.flip("l", 0), self.flip("r", 0)
            m = self.until(r"practice: menu OPEN .*?: ([^:\n]*)\n", at, 4)
            if m:
                return m.group(1).strip()
            time.sleep(8)
        return None

    def go_to(self, name, on):
        for _ in range(60):
            if on == name:
                return True
            at = self.size()
            self.click("r")
            m = self.until(r"practice: ([^\n]*)\n", at, 3)
            if not m or "menu closed" in m.group(1):
                return False
            on = m.group(1).strip()
        return False

    def play(self, i, name, on, a):
        """-> (verdict, the menu's pick afterwards or None)"""
        if on is None:
            on = self.menu()
        if on is None:
            return "NO MENU", None
        if not self.go_to(name, on):
            return "NOT ON THE MENU", None
        i in a.shots and self.shot("menu_" + i)
        at = self.size()
        if self.kind == "ap":
            self.asked = max(1, os.path.getsize(self.rig + "/game.out"))
        for k in range(4):
            self.home() if k == 2 else None
            self.coin(), time.sleep(0.8)
            if "with no press)" in self.text(at):     # the menu timed out: Start would play a normal game
                return "NO GAME", None
            self.tap("startButton", 200)
            if self.until(BALL, at, 7 if k < 2 else 20):
                break
        else:
            return "NO GAME", None
        time.sleep(2.5)
        for _ in range(4):
            self.plunge(), time.sleep(1.5), self.tap(self.hit)
            if self.until(re.escape(name) + r" of the game's own is started", at, 5):
                break
        got = self.until(re.escape(name) + r" of the game's own RUNS|did not start", at, 32)
        runs = bool(got and "RUNS" in got.group(0))
        if i in a.shots:
            for k in range(3):
                time.sleep(2), self.shot("%s_%d" % (i, k))
        if a.end and runs:
            t0, own = time.time(), [s for s in self.sws if not re.search(
                r"(?i)trough|shooter|flip|coin|start|tilt|door|slam|launch|enter|exit|up$|down$|credit|service|action|button|volume|opto.?jam", s)]
            def hits():
                self.click(random.choice("lr"))
                self.tap(random.choice(own), 90)
            self.until(re.escape(name) + r" of the game's own ENDED|flippers are off|flippers off, |ball_ended|ball ending", at, a.secs, hits)
            took = time.time() - t0
        off = self.until(r"the flippers are off|flippers off, the ball drains|practice game is over", at, 80)   # after an intro
        for k in range(14):
            if self.until(r"practice game is over|menu OPEN", at, 0.4):
                break
            self.drain(k == 5)                # a tilt only if it will not end: taps on and on keep the tilt from settling
            if self.until(r"practice game is over|menu OPEN", at, 5 if k < 2 else 8, self.initials if k else None):
                break
        else:
            self.shot("stuck_" + i)
        self.until(r"practice game is over|menu OPEN", at, 150, self.initials)     # initials and a match may come first
        back = self.until(r"practice: menu OPEN .*?: ([^:\n]*)\n", at, 120, self.initials if self.kind == "ap" else None)
        self.home()
        log = self.text(at)
        bad = [x for x in re.findall(r"(?m)^.*(?:Traceback|Error\b|would not start|cannot see).*$", log)]
        v = "ok" if runs and back and not bad else "FAILED"
        end = re.search(r"practice: (.*) - (?:the flippers are off|flippers off, )", log)
        if "s in the lane)" in log and v == "ok" and not i.startswith("song_"):
            v = "FAILED (only started by the 30 s fallback)"
        v += " runs=%d ended=%d off=%s over=%d menu=%s" % (
            runs, "own ENDED" in log, end.group(1) if end else bool(off), "practice game is over" in log,
            back.group(1).strip() if back else None)
        if a.end:
            v += " in %d s" % (took if runs else 0)
        if bad:
            v += " | " + " | ".join(x[:150] for x in bad[:4])
        if self.proc.poll() not in (None, 0):
            v += " | the game's process is gone (rc %s)" % self.proc.poll()
        return v, back.group(1).strip() if back else None

    def close(self):
        try:
            self.kill()
        finally:
            self.keep.kill()
            run(["bash", self.lock, "release", self.slot, WHO])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("key")
    p.add_argument("--only", type=lambda s: s.split(","), default=[])
    p.add_argument("--shots", type=lambda s: s.split(","), default=[])
    p.add_argument("--end", action="store_true")
    p.add_argument("--secs", type=int, default=150)
    a = p.parse_args()
    out = os.path.join(OUT, a.key)
    os.makedirs(out, exist_ok=True)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))      # so a stopped sweep gives its rig back
    r = Rig(a.key, out)
    r.stage()
    r.take()
    try:
        if not r.boot():
            return 3
        on, bad = None, 0
        for i, name in r.games:
            if a.only and i not in a.only:
                continue
            v, on = r.play(i, name, on, a)
            r.say("%-18s %s" % (i, v))
            bad += not v.startswith("ok")
            if on is None and not r.boot():
                return 3
        r.say("DONE %s: %d failed" % (a.key, bad))
        return bool(bad)
    finally:
        r.close()


if __name__ == "__main__":
    sys.exit(main())
