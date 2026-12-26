#!/usr/bin/env python3
"""proof_early.py - custom modes (PAD-2516) proven in Transformers The Pin's grown program on the Spike 1 emulator rig,
hidden and muted.  Run as root in WSL with nothing else on the Spike 1 rig (stop.sh ends every run):

    S1_WORK=<own work folder> proof_early.py <grown dir: game + padvm/> <out dir> [<card image, first time>]

The grown program holds two modes: Prize (start right_ramp, shots spinner, 250,000 a shot, 3 to complete for 2,000,000,
lamps decepticon_combo, ball_save) and Clock (start left_return_lane, 8 seconds).  It reads the score, the lamps and the ball
from the running game's memory and prints PASS or FAIL a line.
"""
import json
import os
import re
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RIG = os.path.join(os.path.dirname(os.path.dirname(HERE)), "spike1_emu")
sys.path.insert(0, RIG)
from s1elf import _Elf                      # noqa: E402
from s1swmap import Guest, game_pid         # noqa: E402

GROWN, OUT = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
CARD = sys.argv[3:4]
WORK = os.environ["S1_WORK"]
WRITTEN = os.environ.get("S1_WRITTEN") == "1"        # the card itself was written with the modes: nothing laid over it
LOG = os.path.join(WORK, "emu.log") if WRITTEN else os.path.join(WORK, "game", "padvm", "padvm.log")
os.environ.update(PAD_HIDDEN="1", PAD_AUDIO="0", PAD_LABEL=os.environ.get("PAD_LABEL", "PAD-2516"))
fails = []


def check(ok, what):
    print("%s  %s" % ("PASS" if ok else "FAIL", what), flush=True)
    if not ok:
        fails.append(what)
    return ok


def lines():
    try:
        with open(LOG, errors="replace") as f:
            return re.findall(r"padvm: .*", f.read()) if WRITTEN else f.read().splitlines()
    except OSError:
        return []


def wait(pat, secs, since=0):
    end = time.time() + secs
    while time.time() < end:
        for ln in lines()[since:]:
            if re.search(pat, ln):
                return ln
        time.sleep(0.1)
    return ""


def ball(*a):
    subprocess.run([sys.executable, os.path.join(RIG, "s1ball.py"), *map(str, a), "--work", WORK], cwd=RIG,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def tap(name, secs=0.15):
    ball("press", "%s" % SLOT[name], secs)
    time.sleep(secs + 0.6)


def stop():
    subprocess.run(["bash", os.path.join(RIG, "stop.sh")], cwd=RIG, stdout=subprocess.DEVNULL)


try:                                    # the last run's switch map
    os.remove(os.path.join(WORK, "s1switches.json"))
except OSError:
    pass
with open(os.path.join(OUT, "start.log"), "w") as f:
    subprocess.run(["bash", os.path.join(RIG, "start.sh"), *CARD], cwd=RIG, stdout=f, stderr=subprocess.STDOUT,
                   env=dict(os.environ, **({} if WRITTEN else {"S1_PAD_OVERLAY": GROWN})))
try:
    if not check(bool(wait("ready in the game program", 90)), "the grown program starts: %s" % (lines()[-1:] or "")):
        raise SystemExit(1)
    with open(os.path.join(GROWN, "game"), "rb") as f:
        S = _Elf(f.read()).syms
    names = os.path.join(WORK, "s1switches.json")
    for _ in range(60):
        if os.path.exists(names):
            break
        time.sleep(1)
    SLOT = {re.sub("^SWITCH_", "", v).replace(" ", "_"): k.replace(",", ":") for k, v in json.load(open(names)).items()
            if isinstance(v, str) and "," in k}
    g = Guest(game_pid(WORK))
    score = lambda p=0: g.u32(S["g_scores"] + 4 * (13 * p + 6))         # noqa: E731
    level = lambda n: g.u8(S["lampCurLevel"] + n)                       # noqa: E731
    # the sixteen sound channels: 80 bytes each, the flags (1 = playing) at 12, the wave number at 28
    playing = lambda: {g.u32(0xE37D0 + 80 * c + 28) for c in range(16)      # noqa: E731
                       if g.u32(0xE37D0 + 80 * c + 12) & 1}
    with open(os.path.join(os.path.dirname(HERE), "s1", "ports", "transformers_pin-1_0_18.json")) as f:
        SOUND = json.load(f)["sound_ids"]
    time.sleep(12)

    def new_game(players=1):
        at = len(lines())
        for _ in range(4):
            ball("start")
            if wait("rules: ball 1", 12, at):
                break
        for _ in range(players - 1):
            ball("start")
            time.sleep(1.5)
        check(bool(wait("rules: ball 1", 1, at)), "a game starts")
        time.sleep(8)               # the machine launches its own ball

    def mode(sw, name):
        at = len(lines())
        for _ in range(3):              # the rig can miss a short press
            tap(sw)
            ln = wait(r"%s started" % name, 2, at)
            if ln:
                break
        return at, ln

    def spin():
        was, n = [score(p) for p in (0, 1)], 0
        while [score(p) for p in (0, 1)] == was and n < 4:
            tap("SPINNER")
            n += 1

    u64 = lambda a: g.u32(a) | g.u32(a + 4) << 32                       # noqa: E731
    save_left = lambda: (u64(S["g_tBallSaveExpires"]) - u64(S["g_systimem"])) / 1000  # noqa: E731

    def drain():
        """The ball out of play for good: the game's own ball saver starts at a ball's first hit (the
        spinner is not one), so hit a slingshot, wait it out, drain."""
        for _ in range(4):
            tap("SLINGSHOTS")
            if save_left() > 0:
                break
        time.sleep(max(0, save_left()) + 1)
        ball("drain")

    new_game()
    s0 = score()
    spin(), spin()
    each = (score() - s0) // 2
    at, ln = mode("RIGHT_RAMP", "Prize")
    check(bool(ln), "Prize starts: %s" % ln)
    seen, heard = set(), set()
    for _ in range(60):
        seen.add(level(0))
        heard |= playing()
        time.sleep(0.03)
    check(255 in seen, "its lamp is driven (levels seen %s)" % sorted(seen))
    want = SOUND["vofx_op_051f_autobots_transform_and_roll_out"]
    check(want in heard, "its start sound plays: wave %s of %s" % (want, sorted(heard)))
    left = save_left()
    check(g.u8(S["g_bBallSaveEnable"]) == 1 and 5 < left <= 12, "the game's ball save is on: %.1f s left" % left)
    s1 = score()
    for _ in range(3):
        spin()
    got = score() - s1
    check(got == 3 * 250000 + 2000000 + 3 * each,
          "exact points: %d = 3 x 250,000 + 2,000,000 + the game's own 3 x %d" % (got, each))
    check(bool(wait("Prize complete", 2, at)), "Prize completes")
    at, ln = mode("LEFT_RETURN_LANE", "Clock")
    t = time.time()
    end = wait("Clock ended", 14, at)
    check(bool(ln) and "time" in end and 6 < time.time() - t < 10, "Clock runs out: %s (%.1f s)" % (end, time.time() - t))
    time.sleep(6)
    for how in ("ball", "tilt"):
        at, ln = mode("LEFT_RETURN_LANE", "Clock")
        if how == "tilt":
            for _ in range(4):
                tap("TILT")
        else:
            ball("drain")
        end = wait("Clock ended", 7, at)
        check(bool(ln) and how in end, "a %s ends the mode: %s" % ("tilt" if how == "tilt" else "drain", end))
        if how == "tilt":
            ball("drain")
        ln = wait("rules: ball", 40, at)
        check(bool(ln), "the next ball: %s" % ln)
        time.sleep(8)               # the machine launches its own ball
    at = len(lines())
    drain()
    for _ in range(30):             # it then waits for the high-score initials, before it says GAME OVER
        if g.u32(S["g_curTurn"]) == 3:
            break
        time.sleep(1)
    check(g.u32(S["g_curTurn"]) == 3 and not wait("rules: ball", 1, at), "the game ends after ball 3")
    new_game(2)
    check(g.u32(S["g_nPlayers"]) == 2, "two players")
    at = len(lines())
    drain()
    check("player 2" in wait("rules: ball", 40, at), "player 2's ball")
    time.sleep(8)               # the machine launches its own ball
    s = score(0), score(1)
    at, ln = mode("RIGHT_RAMP", "Prize")
    spin()
    check(bool(ln) and score(1) - s[1] >= 250000 and score(0) == s[0], "player 2 is paid, player 1 is not")
    check(subprocess.run(["pgrep", "-f", "qemu-arm-pad|padqemu|gamer$"], stdout=subprocess.DEVNULL).returncode == 0,
          "the game still runs")
finally:
    with open(os.path.join(OUT, "padvm.log"), "w") as f:
        f.write("\n".join(lines()) + "\n")
    stop()
    subprocess.run(["bash", "-c", 'e="$S1_WORK/game/$(cat "$S1_WORK/game/.game_exe")"; [ -f "$e.stock" ] && '
                                  'mv "$e.stock" "$e"; rm -rf "$S1_WORK/game/padvm"'])
print("%d failed" % len(fails))
sys.exit(bool(fails))
