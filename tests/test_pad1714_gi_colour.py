"""PAD-1714 (Mike St P): Rush's VPX GI "doesn't appear to be controlled by Stern code".

Rush LE's playfield GI is three strings top and bottom - GI-RED, GI-WHT and
GI-BLU (led_io.txt, nodes 8 and 9, LEDs 0-2) - and the map put every GI bulb
on the WHITE string alone: when the game turned its GI red or blue the table's
GI went dark or stayed white. Guardians LE (RED, WHITE and BLUE GI), Sword of
Rage LE and Foo Fighters Pro (GI-WHT and GI-RED) had the same gap: GotG's bulbs
followed the three strings on and off but kept their own colour.

A light's `rgb` may now name each LED's colour ("WRB": white, red, blue): the
controller mixes the lit strings into one colour (a white string adds to all
three channels) and the table's bulbs take it, the way an RGB insert does.
White - every string lit, the game's usual GI (the emulator: all six strings on
in attract and play, all off at a tilt), or the white string alone - reports
plain on, so the bulbs keep the table's own warm white, and a patched table
puts a tinted bulb's own colours back then. The first LED of each entry is
unchanged, so the lamp numbers stay; the restore is new script, so the four
tables are asked to patch again.
"""
import re
import shutil
import subprocess
import json
import os
import sys

import pytest

EMU = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu")
VPX = os.path.join(EMU, "vpx")
for p in (EMU, VPX):
    if p not in sys.path:
        sys.path.insert(0, p)

import padcontroller as pc  # noqa: E402
import vpxlamps  # noqa: E402

WHITE, RED, BLUE = 0xFFFFFF, 0x0000FF, 0xFF0000     # VBScript RGB(): red in the low byte


def test_a_gi_mix_names_each_strings_colour_and_is_not_an_rgb_order():
    assert pc.rgb_mix("WRB", 3) and pc.rgb_mix("wr", 2) and pc.rgb_mix("RWB", 3)
    assert not pc.rgb_mix("BGR", 3) and not pc.rgb_mix("RGB", 3)       # an RGB insert's order, as before
    assert not pc.rgb_mix(True, 3) and not pc.rgb_mix("WR", 3) and not pc.rgb_mix("W", 1)
    assert not pc.rgb_mix("WXB", 3)


@pytest.mark.parametrize("levels, want", [
    ((255, 0, 0), 1),                           # white string alone: on, the table's own white
    ((255, 255, 255), 1),                       # every string: on (the emulator's usual GI)
    ((0, 255, 0), RED),                         # red alone: red (it used to read OFF)
    ((0, 0, 255), BLUE),
    ((0, 200, 200), 0xFF00FF),                  # red and blue: purple
    ((255, 255, 0), 255 | 127 << 8 | 127 << 16),  # white and red: pink, not white
])
def test_the_lit_strings_mix_into_one_colour(levels, want):
    assert pc.rgb_lamp_value(list(levels), "WRB") == want
    assert vpxlamps.lamp_value(dict(zip([(9, 1), (9, 0), (9, 2)], levels)), [(9, 1), (9, 0), (9, 2)], "WRB") == want


def test_the_rgb_orders_read_as_before():
    assert pc.rgb_levels([1, 2, 3], True) == [1, 2, 3]
    assert pc.rgb_levels([3, 2, 1], "BGR") == [1, 2, 3]


#: map -> {first LED: (its LEDs, the mix)}
MAPS = {
    "rush_le.shadow.json": {(9, 1): ([(9, 1), (9, 0), (9, 2)], "WRB"), (8, 1): ([(8, 1), (8, 0), (8, 2)], "WRB")},
    "guardians_le.shadow.json": {(9, 0): ([(9, 0), (9, 1), (9, 2)], "RWB"), (8, 0): ([(8, 0), (8, 1), (8, 2)], "RWB")},
    "sword_of_rage_le.shadow.json": {(9, 1): ([(9, 1), (9, 0)], "WR"), (8, 1): ([(8, 1), (8, 0)], "WR")},
    "foo_fighters_pro.shadow.json": {(9, 0): ([(9, 0), (9, 1)], "WR"), (8, 0): ([(8, 0), (8, 1)], "WR")},
    "foo_fighters_le.shadow.json": {(9, 0): ([(9, 0), (9, 1)], "WR"), (8, 0): ([(8, 0), (8, 1)], "WR")},
}


@pytest.mark.parametrize("f", sorted(MAPS))
def test_every_gi_bulb_takes_the_machines_gi_colour(f):
    path = os.path.join(VPX, f)
    m = json.load(open(path, encoding="utf-8"))
    gi = {k: v for sect in ("lamps", "lamp_calls") for k, v in m.get(sect, {}).items()
          if k != "_" and isinstance(v, dict) and tuple(v["leds"][0]) in MAPS[f]}
    assert len(gi) >= 10, f
    for k, v in gi.items():
        leds, mix = MAPS[f][tuple(v["leds"][0])]
        assert [tuple(x) for x in v["leds"]] == leds and v["rgb"] == mix, (f, k)
    vm = pc.VpxMap(None)
    vm.load(path)
    for first, (leds, mix) in MAPS[f].items():
        n = pc.lamp_number(*first)
        assert vm.lamp_groups[n] == leds and n in vm.rgb_groups and vm.rgb_order[n] == mix


def test_the_bridge_hands_rushs_red_gi_to_the_table_as_red():
    vm = pc.VpxMap(None)
    vm.load(os.path.join(VPX, "rush_le.shadow.json"))
    b = pc.Bridge.__new__(pc.Bridge)
    b.map, b.lamp_state, b.lamp_pending = vm, {}, set()
    data = bytearray(20 + 16 * 96)
    data[20 + 9 * 96 + 0] = 255                 # TOP GI-RED only
    data[20 + 8 * 96 + 1] = 255                 # BOTTOM GI-WHT only
    b._poll_lamps(bytes(data))
    assert b.lamp_state[1900 + 1] == RED and b.lamp_state[1800 + 1] == 1
    data[20 + 9 * 96 + 0] = 0
    b._poll_lamps(bytes(data))
    assert b.lamp_state[1901] == 0              # all three dark: the bulbs go off


def test_an_rgb_insert_lit_white_is_still_a_colour():
    assert pc.rgb_lamp_value([200, 200, 200], True) == WHITE and pc.rgb_lamp_value([0, 0, 9], "BGR") == RED


@pytest.mark.parametrize("f", sorted(MAPS))
def test_a_table_patched_before_is_told_to_patch_again(f):
    m = json.load(open(os.path.join(VPX, f), encoding="utf-8"))
    marks = [r for r in m.get("repatch", []) if "PAD-1714" in r.get("since", "")]
    assert len(marks) == 1 and marks[0]["absent"] == "PadLampHome.Exists(o.Name)", f


def _lamp_set_vbs():
    import vpxshadow
    src = open(vpxshadow.__file__, encoding="utf-8").read()
    i = src.index('"Sub PadLampSet(o, v)')
    lines = re.findall(r'^\s*"(.*)",?\s*$', src[i:src.index('"Function PadDim', i)], re.M)
    return "\n".join(x.replace("\\t", "\t").replace('\\"', '"') for x in lines)


@pytest.mark.skipif(not (sys.platform == "win32" and shutil.which("cscript")), reason="runs VBScript under cscript")
def test_a_tinted_bulb_gets_its_own_colours_back_when_the_gi_is_white_again(tmp_path):
    script = "\n".join([
        "Class L : Public Name, Color, ColorFull, State : End Class",
        "Dim PadLampHome : Set PadLampHome = CreateObject(\"Scripting.Dictionary\")",
        "Function PadDim(v) : PadDim = 7 : End Function",
        _lamp_set_vbs(),
        "Dim o : Set o = New L : o.Name = \"gi13\" : o.Color = &H8FC5FF& : o.ColorFull = &HE0FCFF& : o.State = 1",
        "PadLampSet o, 255",                    # red
        "WScript.Echo o.ColorFull & \" \" & o.Color & \" \" & o.State",
        "PadLampSet o, &HFF0000&",              # blue: the home colours are still the table's
        "PadLampSet o, 0",
        "WScript.Echo o.State",
        "PadLampSet o, 1",                      # white again
        "WScript.Echo o.ColorFull & \" \" & o.Color & \" \" & o.State & \" \" & PadLampHome.Count"])
    (tmp_path / "t.vbs").write_text(script, encoding="latin-1")
    r = subprocess.run(["cscript", "//nologo", str(tmp_path / "t.vbs")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and not r.stderr, r.stdout + r.stderr
    assert r.stdout.split() == ["255", "7", "1", "0", str(0xE0FCFF), str(0x8FC5FF), "1", "0"], r.stdout


# ---- the real case: Rush LE 1.19's own show #258, recorded on the emulator ----

def _show258_rows():
    import re as _re
    p = os.path.join(os.path.dirname(__file__), "data", "pad1714_rush_show258_gi.txt")
    rows = []
    for line in open(p, encoding="utf-8"):
        if line.strip() and not line.startswith("#"):
            rows.append({k: int(v) for k, v in _re.findall(r"(\S+)=(\d+)", line)})
    return rows


def _replay(map_path, rows):
    import padcontroller as pc
    vm = pc.VpxMap(None)
    vm.load(map_path)
    b = pc.Bridge.__new__(pc.Bridge)
    b.map, b.lamp_state, b.lamp_pending = vm, {}, set()
    names = {"BOT-RED": (8, 0), "BOT-WHT": (8, 1), "BOT-BLU": (8, 2),
             "TOP-RED": (9, 0), "TOP-WHT": (9, 1), "TOP-BLU": (9, 2)}
    out = []
    for lv in rows:
        data = bytearray(20 + 16 * 96)
        for nm, (n, ix) in names.items():
            data[20 + n * 96 + ix] = lv[nm]
        b._poll_lamps(bytes(data))
        out.append((b.lamp_state.get(1901, 0), b.lamp_state.get(1801, 0)))
    return out


def test_rush_show258_gi_takes_the_strings_colours(tmp_path):
    rows = _show258_rows()
    assert len(rows) >= 15
    path = os.path.join(VPX, "rush_le.shadow.json")
    new = _replay(path, rows)
    # the map before PAD-1714: each GI bulb on the white string alone
    m = json.load(open(path, encoding="utf-8"))
    for v in m["lamps"].values():
        if isinstance(v, dict) and v.get("rgb") == "WRB":
            v["leds"] = v["leds"][:1]
            del v["rgb"]
    old_path = tmp_path / "rush_le.before.json"
    old_path.write_text(json.dumps(m), encoding="utf-8")
    old = _replay(str(old_path), rows)
    seen = set()
    for lv, (ot, ob), (nt, nb) in zip(rows, old, new):
        for (r, w, bl), o, n in (((lv["TOP-RED"], lv["TOP-WHT"], lv["TOP-BLU"]), ot, nt),
                                 ((lv["BOT-RED"], lv["BOT-WHT"], lv["BOT-BLU"]), ob, nb)):
            if not (r or w or bl):
                assert o == 0 and n == 0
            elif w and not (r or bl) or (r and w and bl):
                assert n == 1                       # the table's own white
            else:
                assert n > 1                        # a colour now
                if not w:
                    assert o == 0                   # was dark before the fix
                    seen.add(n)
    assert 0x0000FF in seen and 0xFF0000 in seen    # red and blue spells of the show
