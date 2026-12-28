"""PAD-2496's proof on a pinHeck game (Domino's, whose balls drain in the emulator), headless and silent, in tools/pinheck_emu.

    python scripts/proof_pad2496_pinheck.py <update.zip> <out dir>

A two-player co-op game of one ball each: each player picks a character with the flippers while the ball waits, plays one mode
at a handicap of their own (own ball save too), and the co-op result is followed by the award cards.  <out>/<stem>.txt is the
log, <out>/pick_*.png and cards_*.png the display ten times a second.
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODES = os.path.join(ROOT, "tools", "spooky_emu", "modes")
sys.path[:0] = [ROOT, MODES, os.path.dirname(os.path.abspath(__file__))]
from proof_pad2493_pinheck import SHOT, Stuck       # noqa: E402

CFG = """coop = on
handicap = 2 -2
handicap_levels = 60 75 90 110 150 175
handicap_ball_save = -6 -4 -2 4 10 15
awards = points, mode_points, modes_won: MODE MASTER, modes_started, longest_ball
characters = on
character1 = THE CLOCK | more_time | Modes last longer
character2 = LUCKY | fewer_shots | Modes need fewer shots
character3 = THE STAR | double_points | Modes score double
character4 = THE GUARD | ball_save | Longer ball save
"""


def main(path, out):
    import mkspkmodes as mk
    from tools.pinheck_emu import run as R
    from tools.pinheck_emu.games import game_of
    from tools.pinheck_emu.machine import unpack
    ph = mk.ph()
    os.makedirs(out, exist_ok=True)
    path, card = unpack(path, os.path.join(out, "card"))
    stem = ph.H.stem_of(path)
    ports = [json.load(open(os.path.join(MODES, "ports", f), encoding="utf-8"))
             for f in sorted(os.listdir(os.path.join(MODES, "ports"))) if f.endswith(".json")]
    port = mk.load_port(next("%s-%s" % (p["game"], p["version"]) for p in ports if p.get("prg") == stem))
    sw, t, game = port["switches"], ph.H.HOOKS[stem], game_of(path)
    a, b = SHOT[stem[:3]][:2]
    d = tempfile.mkdtemp(prefix="pad2496_")
    with open(os.path.join(d, "title.cfg"), "w") as f:
        f.write(CFG)
    with open(os.path.join(d, "1_alpha.mode"), "w") as f:
        f.write("name = ALPHA\ntitle = ALPHA\nstart = %s\nshots = %s\npoints = 1000\nseconds = 40\ncomplete = 4\n"
                "complete_points = 5000\n" % (sw[a], sw[b]))
    prg = mk.build_prg(path, d, port)
    box, st, lines = [], dict(step=0, at=0, was=0, off=[], film=""), []

    def press(n, ms, hold=150):
        box[0].board.set(n, True)
        st["off"].append((ms + hold, n))

    def text():
        return bytes(box[0].board.pic.uart).decode("latin1")

    def film(name):
        return lambda ms: st.update(film=name)

    def one_ball(ms):
        box[0].board.pic.mu.mem_write(t["ball_limit"] & 0x1FFFFFFF, b"\2")      # one past the last ball

    def plunge(ms):
        press("launch", ms, 1200) if game.get("launch") is not None else box[0].balls.plunge()

    def shot(n):
        return lambda ms: press(n, ms)

    def drain(ms):
        box[0].balls.drain()

    # (what must be in the log to go on, what to do, ms after the cue); a drain is repeated until the next cue comes
    steps = [("", film("pick"), 17000), ("the list is up for player 1", shot("rflip"), 3500), ("", one_ball, 3500),
             ("", plunge, 100), ("player 1 is LUCKY", film(""), 1000), ("", shot(a), 3000)]
    steps += [("", shot(b), 900)] * 4 + [("1_alpha: COMPLETED", drain, 12000)]
    steps += [("the list is up for player 2", film("pick2"), 10), ("", plunge, 4000), ("player 2 is", film(""), 1000),
              ("", shot(a), 3000)] + [("", shot(b), 900)] * 3 + [("", drain, 16000)]
    steps += [("co-op: game over", film("cards"), 10), ("awards off the display", film(""), 500)]

    def on_ms(ms):
        if not box:
            return
        for r in [r for r in st["off"] if r[0] <= ms]:
            box[0].board.set(r[1], False), st["off"].remove(r)
        if ms in (14000, 14400, 14800, 15200):
            press("coin", ms)
        if ms in (15800, 16600):
            press("start", ms)
        if st["film"] and ms % 100 == 0 and box[0].av:
            img = box[0].av.frame(ms)
            img.resize((img.width * 4, img.height * 4)).save(os.path.join(out, "%s_%07d.png" % (st["film"], ms)))
        if st["step"] >= len(steps) or ms % 50:
            return
        cue, do, wait = steps[st["step"]]
        if cue and cue not in text():
            gone = ms - st["was"]
            if gone > 60000:
                raise Stuck(cue)
            if steps[st["step"] - 1][1] is drain and gone:      # the ball saver gave it back: up the lane and down again
                if gone % 12000 == 6000:
                    plunge(ms)
                elif gone % 12000 == 0:
                    drain(ms)
            return
        if not st["at"]:
            st["at"] = ms + wait if st["step"] else wait
        if ms >= st["at"]:
            do(ms)
            lines.append("%7d step %d done%s" % (ms, st["step"], (", cue: " + cue) if cue else ""))
            st.update(step=st["step"] + 1, at=0, was=ms)
            if st["step"] == len(steps):
                raise Stuck("")

    nv = os.path.join(d, "nv")
    R.boot(prg, 20, lambda pkt: None, card, nv, (), (), game=game)      # a blank EEPROM's first boot asks for a restart
    why = "ran out of time"
    try:
        R.boot(prg, 200, lambda pkt: None, card, nv, (), (), on_ms=[on_ms], link_box=box, game=game)
    except Stuck as e:
        why = "never came: %s" % e
    ok = st["step"] == len(steps)
    note = "%s: %s (%d of %d steps)%s" % (stem, "PASS" if ok else "FAIL", st["step"], len(steps), "" if ok else "; " + why)
    log = "\n".join(x for x in text().splitlines() if "[pad]" in x)
    with open(os.path.join(out, stem + ".txt"), "w") as f:
        f.write(note + "\n" + "\n".join(lines) + "\n\n" + log + "\n")
    print(note)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
