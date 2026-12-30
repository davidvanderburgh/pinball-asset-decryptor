"""What every lamp of a Spike 1 game did while its players were asked for their initials (PAD-2700), from a run of
proof_initials.py with PROOF_LAMPS=1: read off the node bus, as the boards themselves were told.

    python3 proof_lamps.py <stock game program> <out dir> <prefix> [effect]

Says WRONG, and ends with 1, when a lamp of ours stood still while the page was up, a flasher or a cabinet button was lit by us, or
the game's lights did not go on as before afterwards. <prefix>_lamps.json gets the page's lamps by name, 20 times a second, for a picture."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path[:0] = [REPO, os.path.join(REPO, "tools", "spike1_emu")]
import nodebus                                                                         # noqa: E402
import s1elf                                                                          # noqa: E402
from pinball_decryptor.plugins.stern import spike1_initials_lights as IL                # noqa: E402

GAME, OUT, PFX = sys.argv[1:4]
EFFECT = sys.argv[4] if len(sys.argv) > 4 else "fire"
bad = 0


def check(ok, what):
    global bad
    bad += not ok
    print(("ok    " if ok else "WRONG ") + what)


def channels(raw):
    """``{light: (number, [(node, channel)] of its LEDs)}`` of every light the program names."""
    elf, tool = s1elf._Elf(raw), IL._modes_tool()
    s, out = elf.syms, {}
    count = elf.read_u32(s["NODE_BOARD_DEVICE_CL_TABLE_DATA_ENTRY_COUNT"])       # an older program keeps a board's number elsewhere
    addr = s1elf._CLDEV_LAYOUTS.get(elf.sizes.get("node_board_device_cl_table_data", 0) // count, (0, 0, None))[2]
    for name, (n, _w, kind) in tool._lights(elf, tool._rev(elf)).items():
        at, got = elf.read_u32(s["light_table_data"] + 8 * n), []
        for k in range(3 if kind == 2 else 1):
            led = elf.read_u16(at + 2 * k)
            dev = elf.read_u16(s["node_board_device_led_table_data"] + s1elf.LEDDEV_ENTRY * led + s1elf._LEDDEV_DEVID_OFF)
            got.append(tuple(s1elf._device_node_pos(elf, s, dev, addr)))
        out[name] = (n, got)
    return out


class Lamps:
    def __init__(self):
        self.now, self.sets = {}, 0

    def lamp_level(self, node, ch, level):
        self.now[node, ch] = level
        self.sets += 1

    def coil_on(self, *a): pass
    def coil_off(self, *a): pass


with open(GAME, "rb") as f:
    raw = f.read()
marks = json.load(open(os.path.join(OUT, PFX + "_bus.json")))
fresh = [i for i in range(1, len(marks)) if marks[0][1] and marks[i][1] < marks[i - 1][1]]
marks = marks[fresh[0]:] if fresh else marks              # what an earlier run left there, before this one's rig came up
bus = open(os.path.join(OUT, PFX + "_bus.raw"), "rb").read()
lights = channels(raw)
ours = {name for _n, name in IL.lamps(raw)}
lamps, parser = Lamps(), nodebus.WireParser()
reader = nodebus.DmdFrames(lamps, led2=nodebus.LED2_SENDER.encode() in raw)
part, at, page, pages = "attract", 0, None, []
parts = {}                                               # name -> [seconds, lamp frames, lamp values, {channel: set of levels}]
last, busiest = marks[0][0], {}
for when, size, word in marks:
    if size < at:                                        # the rig started again
        at, parser = 0, nodebus.WireParser()
    got = parts.setdefault(part, [0.0, 0, 0, {}])
    before = lamps.sets
    for ev in parser.feed(bus[at:size]):
        if ev[0] != "frame":
            continue
        n = lamps.sets
        reader.frame(ev[1] & 0x7F, ev[2])
        got[1] += lamps.sets != n
    at = max(at, size)
    got[0] += when - last
    got[2] += lamps.sets - before
    busiest.setdefault(part, {}).setdefault(int(when), 0)
    busiest[part][int(when)] += lamps.sets - before
    last = when
    for ch, v in lamps.now.items():
        got[3].setdefault(ch, set()).add(v)
    if part.startswith("page"):
        page.append([round(when, 2), {k: [lamps.now.get(c, 0) for c in lights[k][1]] for k in ours}])
    if word == "asking whether":
        part, page = "page %d" % (len(pages) + 1), []
        pages.append(page)
    elif word == "the lamps are the game's again":
        part = "after %d" % len(pages)
    elif word == "a game starts":
        part = "game %d" % (len(pages) + 1)

for name, (secs, n, sets, _seen) in parts.items():
    if secs > 1:
        print("%-10s %6.1f s, %5.0f lamp changes a second, %5d in the busiest" % (name, secs, sets / secs, max(busiest[name].values())))
shown = [k for k in busiest if k.startswith("page")]
check(max(max(busiest[k].values()) for k in shown) <= 760, "no second of the page has more lamp changes than a game's own busy show, about 760")
check(bool(pages) and all(pages), "%d pages seen, %d lights ours, %d the game's" % (len(pages), len(ours), len(lights) - len(ours)))
for i in range(1, len(pages) + 1):
    seen = parts["page %d" % i][3]
    still = [k for k in sorted(ours) if max(len(seen.get(c, ())) for c in lights[k][1]) < (6 if EFFECT != "chase" else 2)]
    check(not still, "page %d: every one of our lights moves%s" % (i, "" if not still else ", but not " + " ".join(still[:12])))
    if EFFECT == "fire":
        rgb = [v for _t, f in pages[i - 1][40:] for v in f.values() if len(v) == 3]
        odd = [v for v in rgb if v[2] or v[1] > v[0]]
        check(len(odd) * 200 <= len(rgb), "page %d: %d of %d colors seen are not a fire's" % (i, len(odd), len(rgb)))
    theirs = {c: k for k in lights if k not in ours for c in lights[k][1]} if ours else {}
    for k in ours:
        for c in lights[k][1]:
            theirs.pop(c, None)
    busy = {k for c, k in theirs.items() if len(seen.get(c, ())) > 8}
    print("      page %d: the game's own lights that changed: %s" % (i, " ".join(sorted(k for c, k in theirs.items() if len(seen.get(c, ())) > 1)) or "none"))
    check(not busy, "page %d: no flasher or cabinet button flickers with ours%s" % (i, "" if not busy else ": " + " ".join(sorted(busy))))
after = {}
for i in range(1, len(pages) + 1):
    for c, v in parts.get("after %d" % i, (0, 0, 0, {}))[3].items():
        after.setdefault(c, set()).update(v)
mine = {c for k in ours for c in lights[k][1]}
moved = {c for c in mine if len(parts["attract"][3].get(c, ())) > 1}
back = {c for c in moved if len(after.get(c, ())) > 1}
check(moved and len(back) >= 0.9 * len(moved), "%d of the %d LEDs of ours that the game's attract moved before the first game move after the pages" % (len(back), len(moved)))
with open(os.path.join(OUT, PFX + "_lamps.json"), "w") as f:
    json.dump(pages, f)
print("LAMPS %s" % ("WRONG" if bad else "OK"))
sys.exit(bool(bad))
