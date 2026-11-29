"""PAD-1676 proof: Night Harbour in dots style inside Medieval Madness 3.0 on the CGC emulator rig (tools/cgc_emu).

    python scripts/proof_pad1676_rig.py <runs dir> <lib dir> [--slot N] [--natural]

<runs dir> from scripts/pad1676_runs.py (the recordings, the desk's dots at each chosen step), <lib dir> from
scripts/pad1676_build_lib.py (pad_video_modes.so as the CGC Write builds it). Hidden and muted, as every rig run.

1. The game boots with the library preloaded (run_game.sh CGC_PRELOAD, as the card's launch.sh preloads it).
2. A game is started and the ball plunged. For each of the win and the loss: the recording goes in /tmp/pad_vm, the
   play is started ("start now"), and at each chosen step the engine holds while the LCD is read: every dot's colour
   at the middle of its cell on the frame on the glass, against the desk's dots for that step (exact, after the
   LCD's RGB565). Its END line against the desk's (vmrun) END, and the player's score before and after against what
   the document pays.
3. While a play runs, the game must stand still: no coil pulses in the rig's events, the ball still held.
4. --natural: the game's own way in. F-I-R-E spelt eight times (MM's LANE VIDEO default) lights the game's video
   mode; the ball dropped in the LEFT POPPER starts ours with nothing pressed; it plays to its end by itself (a loss),
   pays, and the game kicks the ball out of the popper afterwards.
Writes <runs>/rig/*.png (the LCD at each step) and <runs>/rig.json.
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
T = "/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-1676/tools/cgc_emu"
BUILD = "/var/tmp/pad_cgc/cache/MedievalMadness300Installer-c0dc3282"
SLUG = "night_harbour"
DMD_X, DMD_Y, PITCH = 0, 150, 10
SCORE, PLAYERS, UP, LIT = 0x16A0, 0x170D, 0x03B2, 0x02CB


def wsl_path(p):
    p = os.path.abspath(p).replace("\\", "/")
    return "/mnt/" + p[0].lower() + p[2:]


class Rig:
    def __init__(self, slot):
        self.slot = slot
        self.rig = "/var/tmp/pad_cgc/rig%d" % slot

    def sh(self, cmd, timeout=600):
        env = dict(os.environ, MSYS_NO_PATHCONV="1")
        full = "export PAD_SLOT=%d PAD_LABEL=PAD-1676; . %s/cgcpath.sh; %s" % (self.slot, T, cmd)
        r = subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "-e", "bash", "-c", full], capture_output=True,
                           text=True, env=env, timeout=timeout)
        return r.stdout

    def sw(self, *args):
        return self.sh("python3 %s/sw.py %s" % (T, " ".join(args)))

    def vmdir(self):
        return self.rig + "/tmp/pad_vm"

    def log(self):
        return self.sh("cat %s/vm.log 2>/dev/null" % self.vmdir())

    def ram(self, lib):
        """The 6809's RAM through ramdump.so (loaded beside the library)."""
        self.sh("rm -f %s/tmp/pad_ram.bin; echo > %s/tmp/pad_ramdump.req; for i in $(seq 1 50); do "
                "[ -f %s/tmp/pad_ram.bin ] && break; sleep 0.1; done; cp %s/tmp/pad_ram.bin %s/ram.bin"
                % (self.rig, self.rig, self.rig, self.rig, wsl_path(lib)))
        with open(os.path.join(lib, "ram.bin"), "rb") as f:
            return f.read()

    def shot(self, path):
        self.sh("bash %s/shot.sh %s >/dev/null 2>&1" % (T, wsl_path(path)))

    def mark(self):
        """Where the log is now: waits look only at what is written after it (vm.log keeps every play's lines)."""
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


def bcd(b):
    return int(b.hex())


def lcd_dots(png):
    from PIL import Image
    im = Image.open(png).convert("RGB")
    px = im.load()
    out = bytearray()
    for r in range(32):
        for c in range(128):
            out += bytes(px[DMD_X + c * PITCH + PITCH // 2, DMD_Y + r * PITCH + PITCH // 2])
    return bytes(out)


def as565(rgb):
    """What an RGB dot reads as on the LCD: RGB565 (the runtime's packing), read back as the shot reads it
    (tools/cgc_emu/cgcshot.py: v * 255 // 31, v * 255 // 63)."""
    out = bytearray()
    for i in range(0, len(rgb), 3):
        r, g, b = rgb[i] >> 3, rgb[i + 1] >> 2, rgb[i + 2] >> 3
        out += bytes((r * 255 // 31, g * 255 // 63, b * 255 // 31))
    return bytes(out)


def play(rig, run, runs, lib, out, steps):
    vd = rig.vmdir()
    rig.sh("mkdir -p %s && chmod 777 %s && cp %s %s/%s.inputs && echo seed > %s/%s.replay && echo '%s' > %s/%s.holds "
           "&& rm -f %s/%s.go && chmod 666 %s/*" % (vd, vd, wsl_path(os.path.join(runs, run + ".inputs")), vd, SLUG, vd,
                                                    SLUG, " ".join(str(s) for s in steps), vd, SLUG, vd, SLUG, vd))
    ram0 = rig.ram(lib)
    up = ram0[UP] if 1 <= ram0[UP] <= max(1, ram0[PLAYERS]) else 1
    before = bcd(ram0[SCORE + 5 * (up - 1):SCORE + 5 * up])
    ev0 = rig.events_lines()
    rig.mark()
    rig.sh("touch %s/start" % vd)
    res = {"steps": {}, "score_before": before, "player": up}
    for s in steps:
        if not rig.wait_log("held at step %d" % s, 120):
            res["error"] = "never held at step %d" % s
            return res
        time.sleep(0.5)
        png = os.path.join(out, "%s_%d.png" % (run, s))
        rig.shot(png)
        got = lcd_dots(png)
        with open(os.path.join(runs, "desk", "%s_%d.rgb" % (run, s)), "rb") as f:
            want = as565(f.read())
        diff = sum(1 for i in range(0, len(got), 3) if got[i:i + 3] != want[i:i + 3])
        lit = sum(1 for i in range(0, len(want), 3) if want[i:i + 3] != b"\0\0\0")
        res["steps"][s] = {"dots_differing": diff, "dots_lit": lit}
        print("  %s step %d: %d of 4096 dots differ from the desk (%d lit)" % (run, s, diff, lit), flush=True)
        rig.sh("touch %s/%s.go" % (vd, SLUG))
    rig.wait_log("END steps", 300)
    end = ([ln for ln in rig.since().splitlines() if "END steps" in ln] or ["(no END)"])[-1]
    res["end_line"] = end
    res["coil_pulses_during"] = sum(1 for ln in rig.events_since(ev0).splitlines() if " sol " in ln)
    time.sleep(1.5)
    ram1 = rig.ram(lib)
    res["score_after"] = bcd(ram1[SCORE + 5 * (up - 1):SCORE + 5 * up])
    return res


def main():
    runs, lib = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    slot = int(sys.argv[sys.argv.index("--slot") + 1]) if "--slot" in sys.argv else 4
    rig = Rig(slot)
    out = os.path.join(runs, "rig")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(runs, "runs.json"), encoding="utf-8") as f:
        rj = json.load(f)
    with open(os.path.join(runs, "dots.json"), encoding="utf-8") as f:
        dj = json.load(f)
    sys.path.insert(0, HERE)
    import pad1676_runs as PR
    rig.sh("mkdir -p /var/tmp/pad_cgc/pad1676 && cp %s/pad_video_modes.so /var/tmp/pad_cgc/pad1676/ && "
           "chmod 755 /var/tmp/pad_cgc/pad1676/pad_video_modes.so" % wsl_path(lib))
    pre = "/var/tmp/pad_cgc/pad1676/pad_video_modes.so:/var/tmp/pad_cgc/pad1676/ramdump.so"
    # a fresh FRAM: the WPC's RAM is its NVRAM, so a video mode left lit by an earlier run would start at once
    print(rig.sh("bash %s/killgame.sh >/dev/null 2>&1; rm -rf %s/tmp/pad_vm; CGC_FRESH=1 CGC_PRELOAD=%s bash %s/run_game.sh "
                 "%s 2>&1 | tail -1" % (T, rig.rig, pre, T, BUILD), timeout=900).strip(), flush=True)
    print(" ", (rig.log().strip().splitlines() or ["(no vm.log)"])[0], flush=True)
    rig.sw("coin", "4"); time.sleep(1)
    for _ in range(8):                         # a fresh ROM ignores Start for a while: press until a game is on
        rig.sw("tap", "start"); time.sleep(5)
        if 1 <= rig.ram(lib)[PLAYERS] <= 4:
            break
    print("  in a game: %d player(s)" % rig.ram(lib)[PLAYERS], flush=True)
    rig.sw("tap", '"launch button"'); time.sleep(4)
    result = {"ready": rig.log().strip().splitlines()[:1]}
    for run in () if "--natural-only" in sys.argv else ("win", "loss"):
        steps = [s for s in PR.dot_steps(rj, run) if s < int(rj[run]["end"]["steps"])]
        print(run, "holds at", steps, flush=True)
        r = play(rig, run, runs, lib, out, steps)
        if "error" in r:
            print("  ", r["error"], flush=True)
            result[run] = r
            break
        r["desk_end"] = rj[run]["end"]
        r["desk_pays"] = int(dj[run]["pays"]["points"])                # vmrun's vm_pays.h, the app player's calculator
        r["paid_as_desk"] = ("paid=%d " % r["desk_pays"]) in r.get("end_line", "") and \
            r.get("score_after", -1) - r.get("score_before", 0) == r["desk_pays"]
        print(" ", r.get("end_line"), "| desk:", rj[run]["end"], "| score", r["score_before"], "->", r["score_after"],
              "| coil pulses while it played:", r["coil_pulses_during"], "| desk pays", r["desk_pays"],
              "paid as the desk:", r["paid_as_desk"], flush=True)
        result[run] = r
        time.sleep(3)
    if "--natural" in sys.argv:
        print("natural: F-I-R-E x8, then the ball in the LEFT POPPER", flush=True)
        rig.sh("rm -f %s/*.replay %s/*.holds" % (rig.vmdir(), rig.vmdir()))
        nat = {"lit_before": None}
        rig.mark()
        for n in range(8):
            for s in (16, 17, 26, 27):
                rig.sw("tap", str(s)); time.sleep(1.2)
            time.sleep(4)
        ram = rig.ram(lib)
        nat["lit_before"] = ram[LIT]
        rig.shot(os.path.join(out, "natural_lit.png"))
        up = ram[UP] if 1 <= ram[UP] <= max(1, ram[PLAYERS]) else 1
        nat["score_before"] = bcd(ram[SCORE + 5 * (up - 1):SCORE + 5 * up])
        ev0 = rig.events_lines()
        nat["started_before_the_hold"] = "START" in rig.since()
        rig.mark()
        rig.sw("hole", "36")
        nat["started"] = rig.wait_log("the game's video mode, the ball in its hold", 20)
        time.sleep(3)
        rig.shot(os.path.join(out, "natural_playing.png"))
        nat["ended"] = rig.wait_log("END steps", 400)
        nat["end_line"] = ([ln for ln in rig.since().splitlines() if "END steps" in ln] or ["(no END)"])[-1]
        ev_play = rig.events_since(ev0)
        time.sleep(6)
        ev_after = rig.events_since(ev0)[len(ev_play):]
        ram = rig.ram(lib)
        nat["lit_after"] = ram[LIT]
        nat["score_after"] = bcd(ram[SCORE + 5 * (up - 1):SCORE + 5 * up])
        nat["coil_pulses_after_end"] = [ln for ln in ev_after.splitlines() if " sol " in ln][:6]
        rig.shot(os.path.join(out, "natural_after.png"))
        print(" ", nat, flush=True)
        result["natural"] = nat
    result["log"] = rig.log().splitlines()
    with open(os.path.join(runs, "rig.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    print(rig.sh("bash %s/killgame.sh 2>&1 | tail -1" % T).strip())


if __name__ == "__main__":
    main()
