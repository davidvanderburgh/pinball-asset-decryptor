"""PAD-2368's proof on a pinHeck game, headless and silent, in tools/pinheck_emu.

    python tools/spooky_emu/modes/pinheck/proof_pad2368.py <stock.PRG> <card dir or -> [seed] [seconds]

Every mode of the port gets a .stock file with points_x = 2 (its own mode-less build), a game is played with random
shots, and for each award: which mode's call it came through, what the game gave, what reached AddScore, the clip the game
last asked for, and whether the player's score rose by just that.
"""
import collections
import json
import os
import random
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..", "..")))
sys.path.insert(0, os.path.join(HERE, ".."))


def main(path, card, seed=1, seconds=200):
    import mkspkmodes as mk
    from tools.pinheck_emu import run as R
    from tools.pinheck_emu.games import game_of
    from unicorn import UC_HOOK_CODE
    from unicorn.mips_const import UC_MIPS_REG_4, UC_MIPS_REG_31
    ph = mk.ph()
    stem = ph.H.stem_of(path)
    port = next(p for p in (json.load(open(os.path.join(HERE, "..", "ports", f), encoding="utf-8"))
                            for f in sorted(os.listdir(os.path.join(HERE, "..", "ports"))) if f.endswith(".json"))
                if p.get("prg") == stem)
    t, stock = ph.H.HOOKS[stem], open(path, "rb").read()
    d = tempfile.mkdtemp(prefix="pad2368_")
    for m in port["stock"]["modes"]:
        with open(os.path.join(d, m + ".stock"), "w") as f:
            f.write("mode = %s\npoints_x = 2\n" % m)
    prg = mk.build_prg(path, d, port)
    assert ph.stock_of(prg) == stock, "stock_of does not give the stock program back"
    stubs = {}
    for m, s in ph.S.SITES[stem].items():
        stubs[0x9C000000 & 0xF0000000 | (struct.unpack_from("<I", prg, s[0])[0] & 0x3FFFFFF) << 2] = m
    out = os.path.join(d, stem + ".PRG")
    with open(out, "wb") as f:
        f.write(prg)
    rnd, box, st = random.Random(seed), [], dict(clip="", came=None, want=0, score=0, off=[])
    awards, wrong, plain = [], [], collections.Counter()
    game = game_of(out)
    shut = set(game["trough"]) | {game["shooter"], t["lane"]}
    sws = [n for n in range(8, 64) if n not in shut]
    if seed > 3:                        # a few shots over and over: what starts a mode
        sws = rnd.sample(sws, 7)
    phys = lambda a: a & 0x1FFFFFFF

    def score(mu):
        p = mu.mem_read(phys(t["player"]), 1)[0]
        return p, struct.unpack("<I", mu.mem_read(phys(t["score_array"] + 4 * (p or 1)), 4))[0]

    def at_stub(mu, a, size, user):
        st["came"] = (stubs[a], mu.reg_read(UC_MIPS_REG_4) & 0xFFFFFFFF, (mu.reg_read(UC_MIPS_REG_31) & 0xFFFFFFFF) - 8)

    def at_add(mu, a, size, user):
        got = mu.reg_read(UC_MIPS_REG_4) & 0xFFFFFFFF
        st["want"] += got // 10 * 10 if port.get("points_round") else got
        if st["came"]:
            mode, was, ra = st["came"]
            ok = got == (was * 2 // 10 * 10 or (10 if was else 0))
            awards.append((mode, "%X" % ra, was, got, st["clip"]))
            if not ok:
                wrong.append(awards[-1])
        else:
            plain[got] += 1
        st["came"] = None

    def on_ms(ms):
        if not box:
            return
        link, pic = box[0], box[0].board.pic
        if "hooked" not in st:
            st["hooked"] = 1
            for a in stubs:
                pic.mu.hook_add(UC_HOOK_CODE, at_stub, None, a, a)
            pic.mu.hook_add(UC_HOOK_CODE, at_add, None, t["add_score"], t["add_score"])
        if ms in (14000, 14400, 14800, 15200):
            link.board.set("coin", True), st["off"].append((ms + 150, "coin"))
        if ms in (15800, 17000):
            link.board.set("start", True), st["off"].append((ms + 150, "start"))
        if ms > 20000 and ms % 4000 == 0:
            if game.get("launch") is not None:
                link.board.set("launch", True), st["off"].append((ms + 1200, "launch"))
            else:
                link.balls.plunge()
        if ms > 23000 and ms % 250 == 0:
            n = rnd.choice(sws)
            link.board.set(n, True), st["off"].append((ms + 100, n))
        if ms > 60000 and ms % 45000 == 0:
            link.balls.drain()
        for r in [r for r in st["off"] if r[0] <= ms]:
            link.board.set(r[1], False), st["off"].remove(r)
        now = score(pic.mu)
        if now != st["score"]:
            if st["score"] and now[0] == st["score"][0] and st["want"] and now[1] - st["score"][1] != st["want"]:
                st.setdefault("sums", []).append((ms, now[1] - st["score"][1], st["want"]))
            st["score"], st["want"] = now, 0

    def log(pkt):
        s = "".join(chr(b) for b in pkt[0:4] if 48 <= b < 91)
        if pkt[15] in (0x02, 0x0A, 0x05) and len(s) >= 3:
            st["clip"] = s[:3]

    card = None if card == "-" else card
    nv = os.path.join(d, "nv")
    R.boot(prg, 10, lambda pkt: None, card, nv, (), (), game=game)  # a blank EEPROM's first boot asks for a restart
    pic, _link = R.boot(prg, seconds, log, card, nv, (), (), on_ms=[on_ms], link_box=box, game=game)
    by = collections.defaultdict(list)
    for a in awards:
        by[a[0]].append(a[1:])
    print("%s seed %d: ran %d ms, %d awards through changed modes, %d others unchanged, score %d" % (
        stem, seed, pic.millis, len(awards), sum(plain.values()), score(pic.mu)[1]))
    for m, l in sorted(by.items()):
        seen = sorted({x[0] for x in l})
        print("  %s: %d awards at %s; %s -> %s; clips %s" % (m, len(l), " ".join(seen), l[0][1], l[0][2],
                                                       " ".join(k for k, _n in collections.Counter(x[3] for x in l).most_common(4))))
    print("  not double:", wrong[:5], " score off by:", st.get("sums", [])[:5], len(st.get("sums", [])))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2], int((sys.argv[3:] or ["1"])[0]), float((sys.argv[4:] or ["200"])[0])))
