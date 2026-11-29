"""PAD-1695 proof: Night Harbour in dots style inside Attack From Mars, Monster Bash and Cactus Canyon on the CGC
emulator rig (tools/cgc_emu), as PAD-1676 proved it on Medieval Madness.

    python scripts/proof_pad1695_rig.py <runs dir> <lib dir> <afm|mb|cc> [--slot N]

(and mm: Medieval Madness's pay to player 2.)

<runs dir> from scripts/pad1676_runs.py (the recordings, the desk's dots at each chosen step), <lib dir> from
scripts/pad1695_build_lib.py (pad_video_modes.so as the CGC Write builds it for that card). Hidden and muted, as every
rig run.

1. The game boots on a fresh FRAM with the library preloaded (run_game.sh CGC_PRELOAD, as the card's start script
   preloads it), and a probe beside it to read the game (ramdump.so on the 6809 remakes, ccprobe.so on Cactus Canyon).
2. A two-player game is started and the ball plunged. For each of the win and the loss: the recording goes in
   /tmp/pad_vm, the play is started ("start now"), and at each chosen step the engine holds while the LCD is read:
   every dot's colour at the middle of a lamp of its cell on the frame on the glass, against the desk's dots for that
   step (exact, after the LCD's RGB565). Its END line against the desk's (vmrun) END, the player's score before and
   after against what it paid. While a play runs the game must stand still: no coil pulses in the rig's events.
3. The game's own way in, for player 2: player 1's ball is tilted away, player 2 serves; the ball is put in the title's
   hold three times (the game kicks it out the first two); the third starts the video mode with nothing pressed but
   the Action button (Start on Cactus Canyon: it must not add a player); it plays to its loss, pays player 2 (player 1
   unchanged), and the game kicks the ball out of the hold afterwards.
Writes <runs>/rig_<title>/*.png and <runs>/rig_<title>.json.
"""
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
T = "/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-1695/tools/cgc_emu"
SLUG = "night_harbour"
DMD_X, DMD_Y, PITCH = 0, 150, 10
TITLES = {
    # Medieval Madness (PAD-1676's title): its own video mode lights ours; here only its pay to player 2 is proven
    # (PAD-1676 paid players 2-4 five bytes apart, not six)
    "mm": dict(build="MedievalMadness300Installer-c0dc3282", hold=None, coil=3, launch="11", cell=10,
               score=0x16A0, nbytes=5, stride=6, players=0x170D, up=0x03B2),
    # build, hold switch (WPC), its coil, launch switch, cell, score base / players / up (6809 RAM), the probe
    "afm": dict(build="AttackFromMars100Installer-68c56b50", hold="LEFT POPPER", coil=3, launch="11", cell=10,
                score=0x16A0, nbytes=6, stride=7, players=0x1711, up=0x03B5),
    "mb": dict(build="MonsterBash103Installer-3cfed248", hold="RIGHT POPPER", coil=16, launch="11", cell=10,
               score=0x16A0, nbytes=5, stride=6, players=0x1715, up=0x03B2),
    "cc": dict(build="CactusCanyon_cc113_9-2-25_card-09281fc0", hold="SALOON POPPER", coil=8, launch=None, cell=5),
}
STORE = "/var/tmp/pad_cgc/pad1695"


def wsl_path(p):
    p = os.path.abspath(p).replace("\\", "/")
    return "/mnt/" + p[0].lower() + p[2:]


class Rig:
    def __init__(self, slot, key):
        self.slot, self.key, self.t = slot, key, TITLES[key]
        self.rig = "/var/tmp/pad_cgc/rig%d" % slot

    def sh(self, cmd, timeout=600):
        env = dict(os.environ, MSYS_NO_PATHCONV="1")
        full = "export PAD_SLOT=%d PAD_LABEL=PAD-1695; . %s/cgcpath.sh; %s" % (self.slot, T, cmd)
        r = subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "-e", "bash", "-c", full], capture_output=True,
                           text=True, env=env, timeout=timeout)
        return r.stdout

    def sw(self, *args):
        return self.sh("python3 %s/sw.py %s" % (T, " ".join(args)))

    def vmdir(self):
        return self.rig + "/tmp/pad_vm"

    def log(self):
        return self.sh("cat %s/vm.log 2>/dev/null" % self.vmdir())

    def game(self):
        """{"players", "up", "scores": [4]} read off the game by the probe."""
        if self.key == "cc":
            txt = self.sh("rm -f {r}/tmp/pad_cc.txt; touch {r}/tmp/pad_ccprobe.req; for i in $(seq 1 60); do "
                          "[ -f {r}/tmp/pad_cc.txt ] && break; sleep 0.1; done; cat {r}/tmp/pad_cc.txt".format(r=self.rig))
            m = re.search(r"players (\d+) up (\d+) tilt (\d+) over (\d+)", txt)
            scores = [int(x) for x in re.findall(r"score\d (-?\d+)", txt)]
            if not m:
                return {"players": -1, "up": -1, "scores": scores, "raw": txt[:200]}
            return {"players": int(m.group(1)), "up": int(m.group(2)), "tilt": int(m.group(3)),
                    "over": int(m.group(4)), "scores": scores}
        self.sh("rm -f {r}/tmp/pad_ram.bin; echo > {r}/tmp/pad_ramdump.req; for i in $(seq 1 50); do "
                "[ -f {r}/tmp/pad_ram.bin ] && break; sleep 0.1; done; sleep 0.2; cp {r}/tmp/pad_ram.bin {s}/ram{n}.bin"
                .format(r=self.rig, s=STORE, n=self.slot))
        ram = bytes.fromhex(self.sh("xxd -p -c 99999 %s/ram%d.bin | head -c 16384" % (STORE, self.slot)).strip() or "00")
        t = self.t
        def bcd(b):
            return int(b.hex()) if b.hex().isdigit() else -1
        at = [t["score"] + t["stride"] * i for i in range(4)]
        return {"players": ram[t["players"]], "up": ram[t["up"]],
                "scores": [bcd(ram[a:a + t["nbytes"]]) for a in at]}

    def shot(self, path):
        self.sh("bash %s/shot.sh %s >/dev/null 2>&1" % (T, wsl_path(path)))

    def mark(self):
        self.base = len(self.log())

    def since(self):
        return self.log()[getattr(self, "base", 0):]

    def wait_log(self, needle, secs):
        end = time.time() + secs
        while time.time() < end:
            if needle in self.since():
                return True
            time.sleep(0.5)
        return False

    def events_lines(self):
        return int((self.sh("wc -l < %s/events 2>/dev/null" % self.rig) or "0").strip() or 0)

    def events_since(self, n):
        return self.sh("tail -n +%d %s/events" % (n + 1, self.rig))

    def serve(self):
        if self.t["launch"]:
            self.sw("tap", self.t["launch"])
        time.sleep(2)
        self.sw("plunge")
        time.sleep(3)


def lcd_dots(png, cell):
    from PIL import Image
    im = Image.open(png).convert("RGB")
    px = im.load()
    out = bytearray()
    for r in range(32):
        for c in range(128):
            out += bytes(px[DMD_X + c * PITCH + cell // 2, DMD_Y + r * PITCH + cell // 2])
    return bytes(out)


def as565(rgb):
    out = bytearray()
    for i in range(0, len(rgb), 3):
        r, g, b = rgb[i] >> 3, rgb[i + 1] >> 2, rgb[i + 2] >> 3
        out += bytes((r * 255 // 31, g * 255 // 63, b * 255 // 31))
    return bytes(out)


def play(rig, run, runs, out, steps):
    vd = rig.vmdir()
    rig.sh("mkdir -p %s && chmod 777 %s && cp %s %s/%s.inputs && echo seed > %s/%s.replay && echo '%s' > %s/%s.holds "
           "&& rm -f %s/%s.go && chmod 666 %s/*" % (vd, vd, wsl_path(os.path.join(runs, run + ".inputs")), vd, SLUG, vd,
                                                    SLUG, " ".join(str(s) for s in steps), vd, SLUG, vd, SLUG, vd))
    g0 = rig.game()
    up = g0["up"] if 1 <= g0["up"] <= 4 else 1
    ev0 = rig.events_lines()
    rig.mark()
    rig.sh("touch %s/start" % vd)
    res = {"steps": {}, "score_before": g0["scores"][up - 1], "player": up}
    for s in steps:
        if not rig.wait_log("held at step %d" % s, 120):
            res["error"] = "never held at step %d: %s" % (s, rig.since()[-400:])
            return res
        time.sleep(0.5)
        png = os.path.join(out, "%s_%d.png" % (run, s))
        rig.shot(png)
        got = lcd_dots(png, rig.t["cell"])
        with open(os.path.join(runs, "desk", "%s_%d.rgb" % (run, s)), "rb") as f:
            want = as565(f.read())
        diff = sum(1 for i in range(0, len(got), 3) if got[i:i + 3] != want[i:i + 3])
        lit = sum(1 for i in range(0, len(want), 3) if want[i:i + 3] != b"\0\0\0")
        res["steps"][s] = {"dots_differing": diff, "dots_lit": lit}
        print("  %s step %d: %d of 4096 dots differ from the desk (%d lit)" % (run, s, diff, lit), flush=True)
        rig.sh("touch %s/%s.go" % (vd, SLUG))
    rig.wait_log("END steps", 300)
    res["end_line"] = ([ln for ln in rig.since().splitlines() if "END steps" in ln] or ["(no END)"])[-1]
    sols = [ln.split()[-1] for ln in rig.events_since(ev0).splitlines() if " sol " in ln]
    res["coil_pulses_during"] = len(sols)
    res["coils_during"] = sorted(set(sols), key=int)
    time.sleep(1.5)
    res["score_after"] = rig.game()["scores"][up - 1]
    return res


def paid(end_line):
    m = re.search(r"paid=(\d+)", end_line or "")
    return int(m.group(1)) if m else None


def main():
    runs, lib, key = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    slot = int(sys.argv[sys.argv.index("--slot") + 1]) if "--slot" in sys.argv else 1
    rig = Rig(slot, key)
    t = rig.t
    out = os.path.join(runs, "rig_" + key)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(runs, "runs.json"), encoding="utf-8") as f:
        rj = json.load(f)
    sys.path.insert(0, HERE)
    import pad1676_runs as PR
    probe = "%s/ccprobe.so" % STORE if key == "cc" else "/var/tmp/pad_cgc/pad1676/ramdump.so"
    rig.sh("mkdir -p %s && cp %s/pad_video_modes.so %s/vm_%s.so && chmod 755 %s/vm_%s.so" % (
        STORE, wsl_path(lib), STORE, key, STORE, key))
    pre = "%s/vm_%s.so:%s" % (STORE, key, probe)
    print(rig.sh("bash %s/killgame.sh >/dev/null 2>&1; rm -rf %s/tmp/pad_vm; CGC_FRESH=1 CGC_PRELOAD=%s bash %s/run_game.sh "
                 "/var/tmp/pad_cgc/cache/%s 2>&1 | tail -1" % (T, rig.rig, pre, T, t["build"]), timeout=900).strip(), flush=True)
    result = {"title": key, "ready": (rig.log().strip().splitlines() or ["(no vm.log)"])[:1]}
    print(" ", result["ready"], flush=True)
    rig.sw("coin", "4"); time.sleep(1)
    for _ in range(12):                        # a fresh ROM ignores Start for a while: press until a game is on
        rig.sw("tap", "start", "300"); time.sleep(4)
        if rig.game()["players"] >= 1:
            break
    rig.sw("tap", "start", "300"); time.sleep(3)  # player 2
    g = rig.game()
    print("  in a game: %s" % g, flush=True)
    result["game"] = g
    rig.serve()
    for run in ("win", "loss"):
        steps = [s for s in PR.dot_steps(rj, run) if s < int(rj[run]["end"]["steps"])]
        print(run, "holds at", steps, flush=True)
        r = play(rig, run, runs, out, steps)
        r["desk_end"] = rj[run]["end"]
        print(" ", r.get("error") or r.get("end_line"), "| desk:", rj[run]["end"], "| score", r["score_before"], "->",
              r.get("score_after"), "| coil pulses while it played:", r.get("coil_pulses_during"), flush=True)
        result[run] = r
        if "error" in r:
            break
        time.sleep(3)

    print("natural: player 1's ball tilted away, then player 2: %s" % (
        "the ball in the %s three times" % t["hold"] if t["hold"] else "a play started now"), flush=True)
    rig.sh("rm -f %s/*.replay %s/*.holds" % (rig.vmdir(), rig.vmdir()))
    nat = {}
    for i in range(4):
        rig.sw("tap", "14", "120"); time.sleep(2.5)
    time.sleep(2); rig.sw("drain"); time.sleep(14)
    rig.serve()
    g = rig.game()
    nat["before"] = g
    print("  after the tilt:", g, flush=True)
    rig.mark()
    for n in range(1, 4 if t["hold"] else 1):
        ev0 = rig.events_lines()
        rig.sw("hole", '"%s"' % t["hold"])
        if n < 3:
            time.sleep(5)
            kicks = [ln for ln in rig.events_since(ev0).splitlines() if ln.endswith(" sol %d" % t["coil"])]
            nat["kicked_%d" % n] = bool(kicks)
            print("  ball %d in the hold: kicked out by coil %d: %s | %s" % (n, t["coil"], bool(kicks),
                  [ln for ln in rig.since().splitlines() if "ball" in ln][-1:]), flush=True)
            time.sleep(1)
    if not t["hold"]:
        rig.sh("touch %s/start" % rig.vmdir())
    nat["started"] = rig.wait_log("its ball in the hold, the lit one" if t["hold"] else "START (start now)", 20)
    ev0 = rig.events_lines()
    time.sleep(3)
    rig.shot(os.path.join(out, "natural_playing.png"))
    action = "start" if key == "cc" else t["launch"]
    for i in range(3):                         # the Action button while it plays (Start on Cactus Canyon)
        rig.sw("tap", action, "200"); time.sleep(1.5)
    nat["ended"] = rig.wait_log("END steps", 400)
    nat["end_line"] = ([ln for ln in rig.since().splitlines() if "END steps" in ln] or ["(no END)"])[-1]
    ev_play = rig.events_since(ev0)
    sols = [ln.split()[-1] for ln in ev_play.splitlines() if " sol " in ln]
    nat["coil_pulses_during"] = len(sols)
    nat["coils_during"] = sorted(set(sols), key=int)
    nat["kicked_after"], t_end = [], time.time()
    while t["hold"] and time.time() - t_end < 40 and not nat["kicked_after"]:   # the game's own kickout, its own time
        time.sleep(1)
        ev_after = rig.events_since(ev0)[len(ev_play):]
        nat["kicked_after"] = [ln for ln in ev_after.splitlines() if ln.endswith(" sol %d" % t["coil"])][:2]
    nat["kicked_after_s"] = round(time.time() - t_end) if nat["kicked_after"] else None
    print("  after the play: %s" % ("kicked out of the %s after %d s" % (t["hold"], nat["kicked_after_s"])
                                    if nat["kicked_after"] else "no kick out of the hold in 40 s"), flush=True)
    time.sleep(2)
    g = rig.game()
    nat["after"] = g
    rig.shot(os.path.join(out, "natural_after.png"))
    nat["paid"] = paid(nat["end_line"])
    print(" ", json.dumps(nat), flush=True)
    result["natural"] = nat
    result["log"] = rig.log().splitlines()
    with open(os.path.join(runs, "rig_%s.json" % key), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    print(rig.sh("bash %s/killgame.sh 2>&1 | tail -1" % T).strip())


if __name__ == "__main__":
    main()
