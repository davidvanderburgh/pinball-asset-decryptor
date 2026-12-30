"""PAD-2743: the emulator proof of the ball save block and what goes with it, on every game that has Mode Blocks and is
not Stern's or JJP's.

    python proof_pad2743.py <port label> <out dir>      -> <out>/pad (the rig's overlay) and SWITCHES
    python proof_pad2743.py --check <log>               -> exit 0 when every line of EXPECT is there

One mode, SAV, with nothing but idle blocks. Shot A: a save of 8 s that flashes its last 3 s, with 2 s of grace. Shot B:
at most one ball, launched by the player where the game can wait. Shot C: 20 s, and one that keeps a running save. Shot
D stops it.
"""
import io
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
EXPECT = ("SAV: ball save 8 s, flashing its last 3000 ms, grace 2000 ms, light ", "ball save: the light is on",
          "ball save: the light blinks", "ball save: the light is out", "ball save of SAV: ball 1 saved",
          "SAV says: a ball was saved", "ball save of SAV over (its limit is reached): 1 saved",
          "SAV: ball save: one is running with ", "SAV: ball save stopped: ", "ball save of SAV over (its time is up)")


def log(t):
    return {"op": "log", "text": t}


def save(opts, **kw):
    b = dict(op="ball_save", seconds=8, flash_ms=3000, grace_ms=2000, launch="auto", again="restart", max_saves=0, insert="")
    b.update(kw)
    if "launch" not in opts:
        b["launch"] = "auto"
    return b


def program(a, b, c, d, opts=()):
    def shot(s, *do):
        return {"hat": {"kind": "shot", "shot": s, "when": "idle"}, "do": list(do)}
    return {"vars": [], "timers": [], "scripts": [
        shot(a, save(opts)),
        shot(b, save(opts, max_saves=1, launch="manual")),
        shot(c, save(opts, seconds=20), save(opts, seconds=5, again="keep")),
        shot(d, {"op": "ball_save_stop"}),
        {"hat": {"kind": "ball_saved", "when": "any"}, "do": [
            log("a ball was saved"),
            {"op": "if", "cond": {"k": "ball_save_on"}, "then": [log("its light is on")], "else": [log("its light is out")]}]}]}


def write(md, prog, game="rick_and_morty"):
    if os.path.isdir(md):
        shutil.rmtree(md)
    os.makedirs(md)
    for fn, text in (("title.cfg", u"game = %s\n" % game),
                     ("1_sav.mode", u"name = SAV\npoints = 100000\nseconds = 30\nstart_on = extra_ball\ncomplete = 0\ncomplete_points = 0\n"),
                     ("1_sav.blocks.json", u"%s" % json.dumps(prog, indent=1))):
        with io.open(os.path.join(md, fn), "w", newline="") as f:
            f.write(text)


def main(label, out):
    sys.path.insert(0, HERE)
    import proof_spkblocks as PS
    mk = PS._mk()
    port = mk.load_port(label)
    sp = PS.spots(port)
    md, pad = os.path.join(out, "modes"), os.path.join(out, "pad")
    opts = mk.spk().SAVE_OPTS.get(port.get("engine") or "proc", ())
    write(md, program(sp["A"], sp["B"], sp["C"], sp["D"], opts), port.get("game") or "rick_and_morty")
    problems = mk.check_modes(md, port)[1]
    for p in problems:
        print("PROBLEM %s" % p)
    if problems:
        return 1
    if os.path.isdir(pad):
        shutil.rmtree(pad)
    if port.get("engine") == "pinheck":
        stock = PS.pinheck_stock(port)
        print("PRG=%s" % mk.stage(md, pad, port, stock))
        print("STOCK=%s" % stock)
    else:
        mk.stage(md, pad, port)
    print("SWITCHES='%s'" % " ".join(sp[k] for k in "ABCD"))
    return 0


def check(path):
    with io.open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    missing = [e for e in EXPECT if e not in text]
    for e in missing:
        print("MISSING %s" % e)
    print("%d of %d expected lines there" % (len(EXPECT) - len(missing), len(EXPECT)))
    return 1 if missing else 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(check(sys.argv[2]) if sys.argv[1] == "--check" else main(*sys.argv[1:]))
