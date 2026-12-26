"""PAD-2493's proof on a pinHeck game, headless and silent, in tools/pinheck_emu.

    python scripts/proof_pad2493_pinheck.py <stock.PRG> <out dir>

A list of two modes opened by a shot, moved with the flippers and picked (the launch button, or its time where the game
has no such button); the mode runs on its clock through a real drain into the next ball, its shot lit; another ends on
the game's own ball save.
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODES = os.path.join(ROOT, "tools", "spooky_emu", "modes")
sys.path[:0] = [ROOT, MODES]
#: per game: two shots no rule of the game needs in the first seconds, and the lamp the scoring one gets
SHOT = {"JET": (20, 21, 40, 5), "DOM": (20, 21, 40, 5), "RZO": (20, 21, 40, 5)}


class Stuck(Exception):
    """Over: the cue that never came, or \"\" when every step is done."""


def main(path, out):
    import mkspkmodes as mk
    from tools.pinheck_emu import run as R
    from tools.pinheck_emu.games import game_of
    ph = mk.ph()
    stem = ph.H.stem_of(path)
    ports = [json.load(open(os.path.join(MODES, "ports", f), encoding="utf-8"))
             for f in sorted(os.listdir(os.path.join(MODES, "ports"))) if f.endswith(".json")]
    port = mk.load_port(next("%s-%s" % (p["game"], p["version"]) for p in ports if p.get("prg") == stem))
    sw, t, game = port["switches"], ph.H.HOOKS[stem], game_of(path)
    a, b, c, lamp = SHOT[stem[:3]]
    d = tempfile.mkdtemp(prefix="pad2493_")
    base = "name = %s\ntitle = %s\nstart = %s\nshots = %s\npoints = 1000\nseconds = %d\n"
    for fn, text in (
            ("title.cfg", "shot_lamp = %s %s\n" % (sw[b], port["lamps"][lamp])),
            ("1_encore.mode", base % ("ENCORE", "ENCORE", sw[a], sw[b], 20) + "starts_on = select\nselect_title = PICK A SHOW\n"),
            ("2_tour.mode", base % ("TOUR", "WORLD TOUR", sw[a], sw[b], 75) + "starts_on = select\nends_on = clock\n"
                                                                              "light_shots = #ff0000 solid\n"),
            ("3_saved.mode", base % ("SAVED", "UNTIL SAVED", sw[c], sw[b], 90) + "ball_save = 60\nends_on = event ball_saved\n")):
        with open(os.path.join(d, fn), "w") as f:
            f.write(text)
    prg = mk.build_prg(path, d, port)
    out_prg = os.path.join(d, stem + ".PRG")
    with open(out_prg, "wb") as f:
        f.write(prg)
    box, st, lines = [], dict(step=0, at=0, was=0, off=[], lamps={}, n=0), []

    def press(n, ms, hold=150):
        box[0].board.set(n, True)
        st["off"].append((ms + hold, n))

    def text():
        return bytes(box[0].board.pic.uart).decode("latin1")

    def plunge(ms):
        if game.get("launch") is not None:
            press("launch", ms, 1200)
        else:
            box[0].balls.plunge()

    pick = t.get("pick_bit") is not None
    # (what must be in the log to go on, then what to do), each do 1.5 s after its cue
    steps = [
        ("", lambda ms: None, 18500),
        ("", plunge, 4000),
        ("", lambda ms: press(a, ms), 4000),
        ("mode list: open, modes 2", lambda ms: press("rflip", ms), 1500),
        ("2_tour: highlighted", lambda ms: press("lflip", ms), 800),
        ("1_encore: highlighted", lambda ms: press("lflip", ms), 800),
        ("", (lambda ms: press("launch", ms)) if pick else (lambda ms: None), 1000),
        ("2_tour: STARTED", lambda ms: press(b, ms), 1500),
        ("", lambda ms: st.update(lit=lamps()), 1000),
        ("", lambda ms: box[0].balls.drain(), 1000),
        ("2_tour: runs on after the ball", lambda ms: st.update(between=lamps()), 300),
        ("", plunge, 9000),
        ("2_tour: goes on in the new ball", lambda ms: st.update(again=lamps()), 1500),
        ("", lambda ms: press(b, ms), 1500),
        ("2_tour: ended (time ran out)", lambda ms: press(c, ms), 1500),
        ("3_saved: STARTED", lambda ms: box[0].balls.drain(), 3000),
        ("3_saved: ended (its end event)", lambda ms: None, 500),
    ]

    def lamps():
        return box[0].board.pic.mu.mem_read((t["lamp_ram"] + lamp) & 0x1FFFFFFF, 1)[0]

    def on_ms(ms):
        if not box:
            return
        for r in [r for r in st["off"] if r[0] <= ms]:
            box[0].board.set(r[1], False), st["off"].remove(r)
        if ms in (14000, 14400, 14800, 15200):
            press("coin", ms)
        if ms == 15800:
            press("start", ms)
        if st["step"] >= len(steps) or ms % 50:
            return
        cue, do, wait = steps[st["step"]]
        if cue and cue not in text():
            if ms - st["was"] > (90000 if "time ran" in cue else 30000):
                raise Stuck(cue)
            saved = text().count("event ball_saved")        # the game's own ball saver caught the drain: another
            if "runs on" in cue and saved and saved != st.get("saved"):
                st.update(saved=saved, again_at=ms + 5000)
            if ms == st.get("again_at"):
                plunge(ms)
            if ms == st.get("again_at", 0) + 9000:
                box[0].balls.drain()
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
    R.boot(prg, 10, lambda pkt: None, None, nv, (), (), game=game)      # a blank EEPROM's first boot asks for a restart
    why = "ran out of time"
    try:
        R.boot(prg, 150, lambda pkt: None, None, nv, (), (), on_ms=[on_ms], link_box=box, game=game)
    except Stuck as e:
        why = "never came: %s" % e
    log = "\n".join(x for x in text().splitlines() if "[pad]" in x)
    ok = st["step"] == len(steps)
    note = "%s: %s (%d of %d steps); the shot's lamp in the mode %s, between the balls %s, in the next ball %s" % (
        stem, "PASS" if ok else "FAIL", st["step"], len(steps), st.get("lit"), st.get("between"), st.get("again"))
    note += "" if ok else "; " + why
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, stem + ".txt"), "w") as f:
        f.write(note + "\n" + "\n".join(lines) + "\n\n" + log + "\n")
    print(note)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
