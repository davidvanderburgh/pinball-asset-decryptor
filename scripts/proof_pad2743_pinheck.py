"""PAD-2743's proof on the pinHeck games, headless and silent (tools/pinheck_emu): the real game program with the modes in it.

    python scripts/proof_pad2743_pinheck.py [JET|DOM|RZO ...]

Finds the lamps the game lights for its own ball save, then plays proof_pad2743.py's mode: a save that runs its time, a
drain in it, one that ends at one ball, one kept and stopped, and a drain nothing saves. The light is read off the lamp table.
"""
import json
import os
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPK = os.path.join(ROOT, "tools", "spooky_emu", "modes")
for p in (os.path.join(SPK, "proc"), SPK, ROOT):
    sys.path.insert(0, p)
IMAGES = os.environ.get("PAD_SPOOKY_IMAGES", r"E:\D-drive backup 2026-12-23\Pinball\images\Spooky")
TITLES = {"JET": ("jetsons-V004", "Jetsons_Code.zip"), "DOM": ("dominos-V006", "DOM_v6.zip"),
          "RZO": ("rob_zombie-V026", "rzupdate_V26.zip")}


def play(key):
    import mkspkmodes as mk
    import proof_pad2743 as PV
    import proof_spkblocks as PS
    from tools.pinheck_emu import run as R
    from tools.pinheck_emu.games import game_of
    from tools.pinheck_emu.machine import unpack
    label, zipname = TITLES[key]
    port, d = mk.load_port(label), tempfile.mkdtemp(prefix="pad2743_%s_" % key)
    path, card = unpack(os.path.join(IMAGES, zipname), os.path.join(d, "card"))
    sp, md = PS.spots(port), os.path.join(d, "modes")
    prog = PV.program(sp["A"], sp["B"], sp["C"], sp["D"], mk.spk().SAVE_OPTS["pinheck"])
    own = port.get("save_lamps") or ["lamp_63"]
    for s in prog["scripts"]:
        for b in s["do"]:
            if b["op"] == "ball_save" and not port.get("save_lamps"):
                b["insert"] = own[0]
    PV.write(md, prog, port.get("game") or label)
    bad = mk.check_modes(md, port)[1]
    if bad:
        return key, ["PROBLEM %s" % b for b in bad]
    prg, t = mk.build_prg(path, md, port), mk.ph().H.HOOKS[mk.ph().H.stem_of(path)]
    out = os.path.join(d, os.path.basename(path))
    with open(out, "wb") as f:
        f.write(prg)
    game, box, said, log = game_of(out), [], [], []
    sw = {k: int(sp[k].split("_")[1]) for k in "ABCD"}
    st = {"uart": 0, "off": [], "ms": 0, "lamps": []}

    def link():
        return box[0]

    def ram(a, n):
        return bytes(link().board.pic.mu.mem_read(t[a] & 0x1FFFFFFF, n))

    def press(what, ms=100):
        link().board.set(what, True)
        st["off"].append((st["ms"] + ms, what))

    def ok(good, what):
        said.append("  %s %7.2f %s" % ("ok:   " if good else "WRONG:", st["ms"] / 1000, what))

    def wait(ms):
        end = st["ms"] + ms
        while st["ms"] < end:
            yield

    def until(ms, text, k=0):
        end = st["ms"] + ms
        while st["ms"] < end and sum(text in x for x in log) <= k:
            yield
        ok(sum(text in x for x in log) > k, text)

    def n(text):
        return sum(text in x for x in log)

    def serve():
        if game.get("launch") is not None:
            press("launch", 1200)
        else:
            link().balls.plunge()

    def lit(ms):
        """The mode's lamps for *ms*, from the game's own table: the share of the time lit, and how often it changed."""
        num, on, turns, was = int(own[0].split("_")[1]), 0, 0, None
        for _ in range(ms // 10):
            yield from wait(10)
            v = ram("lamp_ram", 64)[num] > 0
            on, turns, was = on + v, turns + (was is not None and v != was), v
        st["lit"] = on * 10 / ms, turns

    def story():
        yield from wait(14000)
        for _ in range(4):
            press("coin", 150)
            yield from wait(400)
        press("start", 150)
        yield from wait(6000)
        serve()
        yield from wait(3000)
        for _ in range(8):
            press(sw["D"])
            yield from wait(1200)
        serve()
        if key == "RZO":                                       # its save waits for a shot, not a sling
            press(16)
        for _ in range(60):                                    # the game's own save runs out
            if int.from_bytes(ram("save_timer", 4), "little") == 0:
                break
            press(sw["D"])
            yield from wait(1000)
        said.append("== the game's own lamp for its save")
        always, never = set(range(64)), set(range(64))
        for _ in range(4):
            link().board.pic.mu.mem_write(t["save_timer"] & 0x1FFFFFFF, (2500).to_bytes(4, "little"))
            seen = set()
            for _k in range(120):
                yield from wait(20)
                seen |= {i for i, v in enumerate(ram("lamp_ram", 64)) if v}
            always &= seen
            yield from wait(600)
            for _k in range(60):
                yield from wait(20)
                never -= {i for i, v in enumerate(ram("lamp_ram", 64)) if v}
        said.append("  lit only while it runs: %s" % sorted(always & never))
        said.append("== a save runs its time")
        press(sw["A"])
        yield from until(500, "ball save 8 s, flashing its last 3000 ms, grace 2000 ms")
        yield from wait(500)
        yield from lit(3500)
        ok(st["lit"][0] >= .97, "its lamp is lit all the time (%.2f, %d changes)" % st["lit"])
        yield from until(2500, "the light blinks")
        yield from lit(2500)
        ok(.35 < st["lit"][0] < .65 and st["lit"][1] > 25, "its lamp blinks (%.2f, %d changes)" % st["lit"])
        yield from until(2000, "the light is out")
        yield from lit(1500)
        ok(st["lit"][0] == 0, "its lamp is out in the grace (%.2f)" % st["lit"][0])
        ok(int.from_bytes(ram("save_timer", 4), "little") > 0, "the game still saves in the grace")
        yield from until(2000, "its time is up")
        yield from wait(300)
        ok(int.from_bytes(ram("save_timer", 4), "little") == 0, "the game's save is over with it")
        for title, key_, at in (("a drain in the light", "A", 800), ("a drain in the grace", "A", 8400)):
            said.append("== " + title)
            k, e = n("ball 1 saved"), n("its time is up")
            press(sw[key_])
            yield from wait(at)
            if at > 5000:
                link().balls.drain()
            else:
                link().balls.drain()
            yield from until(6000, "ball save of SAV: ball 1 saved", k)
            yield from until(500, "SAV says: a ball was saved")
            yield from wait(2500)
            serve()
            if at < 5000:
                yield from until(12000, "its time is up", e)
            yield from wait(4000)
            press(sw["D"])
            yield from wait(1000)
        said.append("== at most one")
        k = n("ball 1 saved")
        press(sw["B"])
        yield from wait(800)
        link().balls.drain()
        yield from until(6000, "ball save of SAV: ball 1 saved", k)
        yield from until(500, "over (its limit is reached): 1 saved")
        ok(int.from_bytes(ram("save_timer", 4), "little") <= 1, "the game's save ended with the limit")
        yield from wait(3000)
        serve()
        yield from wait(5000)
        press(sw["D"])
        yield from wait(1000)
        said.append("== kept, stopped")
        press(sw["C"])
        yield from until(500, "ms left, kept as it is")
        yield from wait(1000)
        k, e = n("the light blinks"), n("its time is up")
        press(sw["D"])
        yield from until(500, "ball save stopped: 3000 ms of its light left, then 2000 ms of grace")
        yield from until(500, "the light blinks", k)
        yield from until(6000, "its time is up", e)
        said.append("== a drain nothing saves")
        yield from wait(1500)
        k, e = n("event ball_saved"), sum(" started" in x and x.startswith("ball") for x in log)
        for _ in range(3):
            link().balls.drain()
            for _k in range(20):
                yield from wait(1000)
                if sum(" started" in x and x.startswith("ball") for x in log) > e:
                    break
            if sum(" started" in x and x.startswith("ball") for x in log) > e:
                break
        ok(n("event ball_saved") == k and sum(" started" in x and x.startswith("ball") for x in log) > e, "the ball ended and the next one is up")
        st["done"] = 1

    s = story()

    def on_ms(ms):
        if not box:
            return
        st["ms"] = ms
        for r in [r for r in st["off"] if r[0] <= ms]:
            link().board.set(r[1], False)
            st["off"].remove(r)
        u = link().board.pic.uart
        if len(u) > st["uart"]:
            text = bytes(u[st["uart"]:]).decode("latin1")
            if "\n" in text:
                done = text.rpartition("\n")[0]
                new = [x.strip("\r")[6:] for x in done.split("\n") if x.startswith("[pad]")]
                log.extend(new)
                st["uart"] += len(done) + 1
        if "done" in st:
            raise StoryOver
        next(s, None)

    nv = os.path.join(d, "nv")
    R.boot(prg, 10, lambda pkt: None, card, nv, (), (), game=game)     # a blank EEPROM's first boot asks for a restart
    try:
        R.boot(prg, 190, lambda pkt: None, card, nv, (), (), on_ms=[on_ms], link_box=box, game=game)
    except StoryOver:
        pass
    if "done" not in st:
        said.append("  WRONG: the story did not end")
    with open(os.path.join(d, "pad.log"), "w") as f:
        f.write("\n".join(log))
    return key, said + ["  log: %s" % os.path.join(d, "pad.log")]


class StoryOver(Exception):
    """The story is told: no need to play on."""


if __name__ == "__main__":
    wrong = 0
    want = sys.argv[1:] or list(TITLES)
    with ProcessPoolExecutor(len(want)) as pool:
        for key, said in pool.map(play, want):
            print("#### %s" % TITLES[key][0])
            print("\n".join(said))
            wrong += sum("WRONG" in x or "PROBLEM" in x for x in said)
    print("PROOF OVER: %d wrong" % wrong)
    sys.exit(1 if wrong else 0)
