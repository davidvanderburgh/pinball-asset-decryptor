"""PAD-2745 emulator proof: Practice Mode on James Bond 1.06 and Star Wars ELG 1.10, whose modes are plain C (the port's `gmode_*` rows).

    python scripts/proof_pad2745_rig.py <out> --slot N --title james_bond_le|james_bond_pro|star_wars_elg [--step-to "Aston Martin"]

The app's own Try it (proof_pad2004_rig.py's run) puts the card on the rig; coins, Start, and a mode is picked on the
BALL line as ball 1 waits, then launched: mode.log must say the game's own start ran, and later that the mode ended and
the ball with it. Then, in the game that goes on, every mode the port names is started once (`startmode.go`, the runtime's
own request file), and asked for again a while later: "it is running already" there is a mode whose end was not seen.
Saved in <out>: result.json, mode.log, frames.
"""
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad2004_rig as M  # noqa: E402

P, say = M.P, M.say
IMAGES = r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike2"
TITLE = sys.argv[sys.argv.index("--title") + 1]
#: title -> its card in IMAGES, version, name, and the shot the drive makes
CARDS = {
    "james_bond_le": ("james_bond_le-1_06_0.Release.16G.sdcard.raw", "1.06", "James Bond LE 1.06", "Right ramp"),
    "james_bond_pro": ("james_bond_pro-1_06_0.Release.16G.sdcard.raw", "1.06", "James Bond Pro 1.06", "Right ramp"),
    "star_wars_le": ("star_wars_le-1_31_0.Release.8G.sdcard.raw", "1.31", "Star Wars LE 1.31", "Left ramp"),
    "star_wars_elg": ("star_wars_elg-1_10_0_spike2.Release.8G.sdcard.raw", "1.10", "Star Wars ELG 1.10", "Left luke orbit"),
}
CARD, M.VER, M.LABEL, M.SHOT = CARDS[TITLE]
M.CARD, M.BALL = os.path.join(IMAGES, CARD), True
M.PORT = os.path.join(M.REPO, "tools", "spike2_emu", "modes", "sdk", "ports", "%s-%s.port" % (TITLE, M.VER))
M.LOCK, M.ARM_WAIT = "PAD-2745", 1200
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-2004", "PAD-2745")
the_pick = M.ball_way
TAPS = (97, 66, 98, 67)                      # Bond: the pop bumpers and the slingshots


def ask(rig, out, keep, n):
    """The runtime's answer to a start of the game's mode *n*."""
    path = os.path.join(out, "startmode.txt")
    with open(path, "w", newline="\n") as f:
        f.write("gmode %d\n" % n)
    rig.put(path, "startmode.go")
    ln, _m = P.wait_line(rig, r"start a mode: .+(started|not started|running already|not )", 40, keep)
    return (ln or "NO ANSWER").split("start a mode: ")[-1].strip()


def ball_way(rig, result, keep, stock, want):
    rc = the_pick(rig, result, keep, stock, want)
    if rc:
        return rc
    ln, _m = P.wait_line(rig, r"practice mode: .+(is over|ended|ends)", 150, keep)
    result["mode_over"] = ln
    say("over:", ln)
    rig.shot("5_over.png")
    if "--walk" not in sys.argv:
        if ln is None:                       # no timer of its own and nobody shooting: end it as its own end does
            say("practice.end:", rig("endmode").strip()[-60:])
            for _turn in range(6):
                time.sleep(6)
                say("drain", rig("drain").strip()[-80:])
                ln, _m = P.wait_line(rig, r"practice mode: (every player has played|the menu shows).+", 15, keep)
                if ln:
                    break
            result["back"] = ln
            say("back:", ln)
            time.sleep(6)
            rig.shot("6_back.png")
        return 0 if ln else 1
    with open(M.PORT, encoding="utf-8") as f:
        names = {int(n): t for n, t in re.findall(r"^text\s+gmode_name_(\d+)\s+(.+)$", f.read(), re.M)}
    rows = result["walk"] = {}
    for turn in ("first", "again"):
        for n, name in sorted(names.items()):
            log = rig("modelog")
            if log.count("practice mode") and "in a game 0" in log[-200:]:
                rig("game")
            got = ask(rig, rig.out, keep, n)
            rows.setdefault(name, {})[turn] = got
            say("%s %2d %s: %s" % (turn, n, name, got[:140]))
            if turn == "first" and n % 4 == 0:
                rig.shot("walk_%02d.png" % n)
        if turn == "first":                      # bumpers and slings kept busy: the game holds its timers for an idle ball
            t0, k = time.time(), 0
            while time.time() - t0 < 150:
                rig("press", TAPS[k % len(TAPS)], 40)
                k += 1
            say("tapped", k, "times")
    return 0


M.ball_way = ball_way
if __name__ == "__main__":
    sys.exit(M.main())
