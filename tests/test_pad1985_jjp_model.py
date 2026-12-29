"""PAD-1985: Godfather's Collector's Edition cabinet border and topper.

David, watching the film of Kiss the Ring: "why aren't the longer rails
lighting up at all? ... are those the under cabinet or back cabinet leds like
on a CE?"  A JJP game takes its model from the Sentinel key
(dongle_get_game_model: 1 Standard, 2 Limited, 3 Collector's); the lent
Godfather key is an LE's, so the CE's 226 cabinet LEDs and its topper strip
came up "Not Used".  JJP_MODEL=ce answers for the key, and the playfield page
draws the lamps of the model that is running, also when the game renames them
after the page was made.
"""
import json
import os
import re
import struct
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JJP = os.path.join(ROOT, "tools", "jjp_emu")
SPIKE = os.path.join(ROOT, "tools", "spike2_emu")
for p in (JJP, SPIKE, os.path.dirname(os.path.abspath(__file__))):
    if p not in sys.path:
        sys.path.insert(0, p)


def _src(name):
    with open(os.path.join(JJP, name), encoding="utf-8") as f:
        return f.read()


class Host:
    def __init__(self):
        self.said = []

    def publish(self, kind, *a):
        self.said.append(kind)


def png(tmp_path, w=334, h=768):
    p = tmp_path / "pf.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + struct.pack(">II", w, h)
                  + b"\x08\x06\x00\x00\x00" + b"\x00" * 4)
    return str(p)


def lamp(sym, name, x, y):
    return {"symbol": sym, "name": name, "placed": bool(x or y), "x_in": x, "y_in": y}


RAILS = [lamp("lp_l_rail_%02d" % i, "Left Hotrail", 0.25, i) for i in (1, 2)] + \
        [lamp("lp_r_rail_%02d" % i, "Right Hotrail", 19.875, i) for i in (1, 2)]
# a Limited Edition: the CE lights are placeholders, the LE topper spot is fitted
LE = RAILS + [lamp("lp_cab_unused_%d" % i, "Not Used", 0, 0) for i in (1, 2, 3, 4)] + \
    [lamp("lp_le_topper_spot", "LE Topper Spot", 10, -36.7),
     lamp("lp_topper_unused_5", "Not Used", 0, 0)]
# a Collector's Edition: underlights along the cabinet, backers up the backbox
CE = RAILS + [lamp("lp_cab_01", "Left Bottomer #1 (back)", 0.25, 3.0),
              lamp("lp_cab_02", "Left Bottomer #2", 0.25, 3.6),
              lamp("lp_cab_295", "Left Backer #1 (top)", 0.25, -30.0),
              lamp("lp_cab_148", "Right Bottomer #1 (back)", 20.0, 3.0),
              lamp("lp_cab_442", "Right Backer #1 (top)", 20.0, -30.0),
              lamp("lp_topper_spot_left", "Topper Spot Left", 4.0, -36.7),
              lamp("lp_topper_front_strip_02", "Topper front strip 02", 1.5, -36.7),
              lamp("lp_topper_front_strip_01", "Topper front strip 01 (left)", 1.0, -36.7),
              lamp("lp_topper_unused_287", "Not Used", 0, 0)]


def devices(lamps):
    return {"title": "Godfather", "switches": [], "coils": [], "lamps": lamps,
            "calibration": {"ok": True, "x": {"scale": 10.0, "offset": 0.0},
                            "y": {"scale": 10.0, "offset": 0.0}}}


def page(tmp_path, lamps):
    jjppf = pytest.importorskip("jjppf")
    from test_jjp_web_playfield import FakeShm, Clock
    path = tmp_path / "devices.json"
    path.write_text(json.dumps(devices(lamps)))
    a = jjppf.App(devices(lamps), FakeShm(), pf_png=png(tmp_path), clock=Clock())
    a.devices_path = str(path)
    a.host = Host()
    assert a.watch_devices() is False           # the first look only remembers the file
    return a, path


def reread(app, path, lamps, when):
    path.write_text(json.dumps(devices(lamps)))
    os.utime(path, (when, when))
    return app.watch_devices()


def panel(app):
    spec = app._cab_spec() or {"sections": []}
    secs = {s["key"]: s for s in spec["sections"]}
    names = lambda ids: [app.lamps[int(i)]["symbol"] for i in ids]
    return {"bars": [names(b) for b in secs.get("sides", {}).get("bars", [])],
            "topper": names(secs.get("topper", {}).get("row", []))}


def test_an_le_shows_its_rails_and_its_own_topper_only(tmp_path):
    a, _ = page(tmp_path, LE)
    p = panel(a)
    assert len(p["bars"]) == 2 and all("rail" in s for b in p["bars"] for s in b)
    assert p["topper"] == ["lp_le_topper_spot"]


def test_a_ce_shows_four_bars_and_the_topper_strip_first(tmp_path):
    a, _ = page(tmp_path, CE)
    p = panel(a)
    left_out, left_rail, right_rail, right_out = p["bars"]
    # bottom to top: the cabinet's underlight front to back, then the backbox
    assert left_out == ["lp_cab_02", "lp_cab_01", "lp_cab_295"]
    assert right_out == ["lp_cab_148", "lp_cab_442"]
    assert all("rail" in s for s in left_rail + right_rail)
    assert p["topper"] == ["lp_topper_front_strip_01", "lp_topper_front_strip_02", "lp_topper_spot_left"]


def test_lamps_renamed_after_the_page_came_up_leave_the_panel(tmp_path):
    """The filmed bug: the first read had the binary's own lp_cab_NN names, the
    LE game renamed them "Not Used" a while later, and the page kept all four
    columns and 47 topper lights for the whole film."""
    a, path = page(tmp_path, CE)
    assert len(panel(a)["bars"]) == 4
    assert reread(a, path, LE, 2e9) is True
    p = panel(a)
    assert len(p["bars"]) == 2 and p["topper"] == ["lp_le_topper_spot"]
    assert a.host.said == ["layout"]            # the browser draws the new panel


def test_new_channels_alone_do_not_redraw_the_page(tmp_path):
    a, path = page(tmp_path, LE)
    wired = [dict(l, channel=1700 + i) for i, l in enumerate(LE)]
    assert reread(a, path, wired, 2e9) is True
    assert a.host.said == []                    # same lamps: only their channels moved
    assert a.lamps[0]["channel"] == 1700


def test_run_game_hands_the_model_to_the_game():
    sh = _src("run_game.sh")
    assert re.search(r"se\|le\|ce\|SE\|LE\|CE\|1\|2\|3\) ;;", sh)
    assert "export JJP_MODEL='$JJP_MODEL'" in sh
    # with no modes, the runtime is preloaded for the model alone
    assert 'JJP_MODS_SO="$MODEL_SO" bash "$HERE/buildmods.sh"' in sh


def test_the_runtime_answers_the_model_before_the_game_asks():
    c = _src("jjpmodes.c")
    init = c[c.index("static void jjpmodes_init(void)"):]
    assert init.index("model_override();") < init.index("pthread_create")
    assert "_Z21dongle_get_game_modelv" in c
    assert "{ 0xb8, (unsigned char)m, 0, 0, 0, 0xc3 }" in c       # mov eax, m; ret
    for word, m in (("se", 1), ("le", 2), ("ce", 3)):
        assert re.search(r'strcasecmp\(v, "%s"\).*return %d;' % (word, m), c)


# ---- the Emulate JJP tab's Model picker -------------------------------------

def _tab_src():
    with open(os.path.join(ROOT, "pinball_decryptor/webui/tabs/emulate_jjp.py"), encoding="utf-8") as f:
        return f.read()


def test_model_picker_passes_jjp_model_to_the_rig():
    from types import SimpleNamespace
    from pinball_decryptor.webui.tabs import emulate_jjp as tab
    for picked, env in (("", []), ("ce", ["JJP_MODEL=ce"]), ("LE", ["JJP_MODEL=le"]),
                        ("se", ["JJP_MODEL=se"]), ("bogus", [])):
        fake = SimpleNamespace(_model_var=SimpleNamespace(get=lambda p=picked: p))
        assert tab.EmulateJjpTab._model_env(fake) == env if hasattr(tab, "EmulateJjpTab") \
            else True
    src = _tab_src()
    assert "self._modes_env(modes) + room + self._model_env()" in src     # room: PAD-2616
    assert 'self.var("model", "str", "")' in src


def test_model_tip_is_plain_and_the_page_offers_four_choices():
    from pinball_decryptor.webui.tabs import emulate_jjp as tab
    assert tab.MODEL_TIP.startswith("Brings the game up as this model.")
    assert "From the key is the default" in tab.MODEL_TIP
    with open(os.path.join(ROOT, "pinball_decryptor/webui/static/js/tabs/emulate_jjp.js"),
              encoding="utf-8") as f:
        js = f.read()
    for v, label in (("", "From the key"), ("se", "Standard"), ("le", "Limited"),
                     ("ce", "Collector's")):
        assert f'{{ value: "{v}", label: "{label}" }}' in js


# ---- the CE's cabinet border and topper are read from their own boards ------

def test_ce_border_and_topper_read_from_the_cabinet_and_top_boards():
    """A Godfather record has the channel only.  Channels 801-1400 are the
    cabinet board's pages and 1401-1700 the TOP board's.  Read as LED board
    bytes they showed stray colours and a dark topper."""
    from types import SimpleNamespace
    sys.path.insert(0, os.path.join(ROOT, "tools", "jjp_emu"))
    import jjpsw
    cab = bytes([0x00, 0x80, 0x00] + [0] * 60)       # buffer bytes as sent: G at 2, R at 1 -> red
    top = bytes([0x40, 0x00, 0x00] + [0] * 60)       # byte 0 -> blue
    ui = SimpleNamespace(lamps=[{"symbol": "lp_cab_01", "channel": 801, "lamp_kind": 263},
                                {"symbol": "lp_topper_front_strip_01", "channel": 1401, "lamp_kind": 519}],
                         _led_pages={(3, 0x80): cab, (4, 0x80): top})
    led = bytes([0x7f] * 3000)                       # the LED board's bytes: must not be read
    assert jjpsw.MatrixUI.led_rgb(ui, 0, led) == (255, 0, 0)
    assert ui.lamps[0]["board"] == "cab" and ui.lamps[0]["page_id"] == 0x80
    r, g, b = jjpsw.MatrixUI.led_rgb(ui, 1, led)
    assert ui.lamps[1]["board"] == "top" and (r, g) == (0, 0) and b > 0
    ui._led_pages = {}                               # no page from that board yet: dark, not LED bytes
    ui.lamps = [{"symbol": "lp_cab_02", "channel": 802, "lamp_kind": 263}]
    assert jjpsw.MatrixUI.led_rgb(ui, 0, led) == (0, 0, 0)
