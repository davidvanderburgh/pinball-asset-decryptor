"""PAD-2474: lamps, coils and flippers move like the real thing, and a new event in Machine health slides in.

The page eases what it SHOWS; what the game says is never touched. So what is pinned: every ease lands exactly on what
the game says, a gap (a hidden window, reduced motion) lands at once, and Machine health's rows keep their number even
when their time moves.
"""
import json
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest

from pinball_decryptor.core import machine_health as mh

ROOT = Path(__file__).resolve().parent.parent
PF = ROOT / "tools" / "spike2_emu" / "pfpage"
sys.path.insert(0, str(ROOT / "tools" / "spike2_emu"))
sys.path.insert(0, str(ROOT / "tests"))

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="needs Node.js")


def run(js):
    js = "const p = require(%s); const out = (() => { %s })(); console.log(JSON.stringify(out));" % (
        json.dumps(str(PF / "pf.js")), js)
    r = subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@needs_node
def test_a_bulb_warms_quicker_than_it_cools_and_lands_exactly():
    got = run("""
      const lit = [255, 240, 200, 1, 9], set = p.bulbSet(), all = { a: lit };
      const walk = () => { const v = []; for (let i = 0; i < 200; i++) { const go = set.step(all, 16);
        v.push(set.look("a", all.a)); if (!go) break; } return v; };
      set.set("a", null, lit); const up = walk();
      all.a = null; set.set("a", lit, null); const down = walk();
      return { up, down };""")
    up, down = got["up"], got["down"]
    assert up[-1] == [[255, 240, 200, 1, 9], 0] and down[-1] == [None, 1]      # what the game says, to the digit
    assert 3 < len(up) < len(down) < 60
    levels = [x[0][3] for x in down[:-1]]
    assert levels == sorted(levels, reverse=True)
    warm, cool = down[0][0], down[-2][0]
    assert cool[2] / max(cool[0], 1) < warm[2] / warm[0]                        # orange before it is out


@needs_node
def test_a_lamp_turned_round_half_way_goes_on_from_where_it_is():
    got = run("""
      const lit = [255, 255, 255, 1, 9], set = p.bulbSet(), all = { a: lit };
      set.set("a", null, lit); set.step(all, 30); const before = set.look("a", lit)[0][3];
      all.a = null; set.set("a", lit, null); set.step(all, 1);
      return [before, set.look("a", null)[0][3]];""")
    assert abs(got[0] - got[1]) < 0.05 and 0.2 < got[0] < 0.9


@needs_node
@pytest.mark.parametrize("gap", ["250", "5000", "Infinity"])
def test_a_long_gap_is_not_played_back(gap):
    got = run("""
      const lit = [255, 0, 0, 1, 9], set = p.bulbSet(); set.set("a", null, lit);
      const going = set.step({ a: lit }, %s);
      return [going, set.look("a", lit), p.ramp(0, true, %s, 50, 90), p.ramp(1, false, %s, 50, 90)];""" % ((gap,) * 3))
    assert got == [False, [[255, 0, 0, 1, 9], 0], 1, 0]


@needs_node
def test_a_flipper_swings_along_an_arc_and_stops_where_the_game_has_it():
    got = run("""
      const P = [100, 100], down = [160, 130], up = [160, 70];
      return { ends: [p.batTip(P, down, up, 0), p.batTip(P, down, up, 1)],
               mid: p.batTip(P, down, up, .5), steps: [p.ramp(0, true, 25, 50, 90), p.ramp(.9, true, 25, 50, 90)] };""")
    assert got["ends"] == [[160, 130], [160, 70]]
    x, y = got["mid"]
    assert abs(y - 100) < 1e-6 and x == pytest.approx(100 + (60 ** 2 + 30 ** 2) ** .5)      # full length, not a chord
    assert got["steps"] == [.5, 1]


@needs_node
def test_a_coil_s_ring_spreads_fades_and_is_gone():
    got = run("return [-1, 0, 100, 219, 220, Infinity].map(p.coilPulse);")
    assert got[0] is None and got[4] is None and got[5] is None
    assert got[1] == {"out": 0, "a": 1}
    assert got[1]["out"] < got[2]["out"] < got[3]["out"] <= 1 and got[2]["a"] > got[3]["a"]


# ---- the LEDs / Bulbs pick, kept once for every maker's window ----------------------------------------------------

class App:
    def __init__(self, game):
        self.game = game

    def state(self, page):
        return {"game": self.game, "view": {}}

    def api(self, m, a):
        raise AssertionError("the pick is the window's own, not the game server's: %s" % m)


def test_the_pick_is_kept_per_game_and_starts_as_the_maker_s(tmp_path, monkeypatch):
    import pfweb
    monkeypatch.setattr(pfweb, "LAMP_LOOK_FILE", str(tmp_path / "looks.json"))
    static = tmp_path / "static"
    static.mkdir()
    app = App("godzilla_le")
    h = pfweb.WebHost(str(static), app, title="t")
    h.start()
    try:
        base = "http://127.0.0.1:%d" % h.port

        def look():
            with urllib.request.urlopen(base + "/state?t=" + h.token, timeout=10) as r:
                return json.load(r)["lamp_look"]

        def pick(k):
            req = urllib.request.Request(base + "/api?t=" + h.token, json.dumps({"m": "lamp_look", "a": [k]}).encode())
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.load(r)

        assert look() == "led"
        app.lamp_default = "bulb"
        assert look() == "bulb"
        assert pick("led") == {"ok": True, "r": "led"} and look() == "led"      # a pick beats the maker's start
        app.game = "other"
        assert look() == "bulb"
        pick("nonsense")
        assert look() == "led"
    finally:
        h.stop()


def test_a_broken_pick_file_is_as_none(tmp_path, monkeypatch):
    import pfweb
    f = tmp_path / "looks.json"
    monkeypatch.setattr(pfweb, "LAMP_LOOK_FILE", str(f))
    for bad in ("{", "[]", '{"g": "candle"}'):
        f.write_text(bad, encoding="utf-8")
        assert pfweb.lamp_look("g") == "led"


def test_cgc_remakes_start_as_bulbs_and_pulp_fiction_does_not():
    src = (ROOT / "tools" / "cgc_emu" / "cgcpf.py").read_text(encoding="utf-8")
    assert re.search(r'if rig_name == "cgc":\n\s+app\.lamp_default = "bulb"', src)


# ---- Machine health -----------------------------------------------------------------------------------------------

def test_an_event_keeps_its_number_when_its_time_moves():
    from test_machine_health import Clock, hello, rec, state
    from pinball_decryptor.core import flight_record as fr
    c = Clock(1000.0)
    s = state(c)
    s.records(hello(5000))
    s.records(rec(6000, fr.SWITCH, 8, 7, 0))
    one = s.snapshot()["events"][-1]
    c.t = 1000.5                                    # this one arrives with less delay: every earlier time moves
    s.records(rec(8000, fr.SWITCH, 8, 20, 0))
    evs = s.snapshot()["events"]
    again = next(e for e in evs if e["n"] == one["n"])
    assert again["t"] != one["t"] and {**again, "t": 0} == {**one, "t": 0}
    ns = [e["n"] for e in evs]
    assert ns == sorted(set(ns))


def test_the_page_s_rows_go_by_that_number():
    js = (ROOT / "pinball_decryptor/webui/static/js/tabs/machine_health.js").read_text(encoding="utf-8")
    assert "key=${e.n}" in js and "key=${l.n}" in js


# ---- stillness ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("css", ["tools/spike2_emu/pfpage/pf.css", "tools/bof_emu/bofpage/bof.css",
                                 "tools/dp_emu/dppage/dp.css", "tools/pinheck_emu/page/pin.css"])
def test_every_playfield_page_stands_still_under_reduced_motion(css):
    t = (ROOT / css).read_text(encoding="utf-8")
    still = t[t.index("prefers-reduced-motion"):]
    assert "transition-duration" in still and "animation-duration" in still
