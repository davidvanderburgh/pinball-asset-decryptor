"""PAD-1973: Godfather's hot rails, back panel and inserts are LilyPad lamps.

Every LilyPad unit numbers its pages from 0x80, so the shared block keeps
each unit's pages apart (JJP6), a lamp's channel names its unit, page and
triplet (399 channels a unit), and the playfield page reads the colour from
there.  Godfather sets its lamps' channels a while after its tables can first
be read, so the launcher reads them again and the page takes the new ones.
"""
import importlib.util
import json
import os
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, "tools", "jjp_emu")
sys.path.insert(0, EMU)

import jjpblock as jb          # noqa: E402
import jjpdevices as jd        # noqa: E402


def _frame(page, payload):
    return bytes(payload).ljust(63, b"\0") + bytes([0x80 | page])


def test_each_lilypad_unit_keeps_its_own_pages():
    blk = jb.Block(bytearray(jb.SHM_SIZE))
    blk.out_publish(jb.BOARD_LILY, 0, _frame(7, [1, 2, 3]), 100)
    blk.out_publish(jb.BOARD_LILY, 9, _frame(7, [9, 9, 9]), 200)
    pages = blk.lily_pages()
    assert pages[(0, 0x87)][:3] == bytes([1, 2, 3])
    assert pages[(9, 0x87)][:3] == bytes([9, 9, 9])
    assert len(pages) == 2


def test_a_frame_without_the_page_flag_is_not_a_page():
    blk = jb.Block(bytearray(jb.SHM_SIZE))
    blk.out_publish(jb.BOARD_LILY, 2, bytes(64), 100)
    assert blk.lily_pages() == {}


def test_the_shim_and_its_twin_store_lilypad_pages_alike():
    h = open(os.path.join(EMU, "jjpshm.h"), encoding="utf-8").read()
    assert "#define JJP_SHM_MAGIC   0x4a4a5036u" in h               # "JJP6"
    assert "jjp_lily_page_store(s, unit, buf, n)" in h
    assert jb.OFF_LILY_PAGE_COUNT == jb.OFF_LED_PAGES + jb.BOARD_COUNT * jb.LED_PAGES * jb.FRAME_LEN
    assert jb.SHM_SIZE == jb.OFF_LILY_PAGES + jb.UNIT_MAX * jb.LILY_PAGES * jb.FRAME_LEN


def test_godfather_channels_name_their_unit_page_and_triplet():
    # Channels read live from Godfather 02.03 (lamp symbol: channel).
    cases = {
        1701: (0, 0x80, 0),       # lp_l_rail_01
        1762: (0, 0x82, 19),      # lp_l_rail_62
        1848: (0, 0x87, 0),       # lp_r_rail_01
        5292: (9, 0x80, 0),       # lp_backpanel_01
        5351: (9, 0x82, 17),      # lp_backpanel_60
    }
    for ch, want in cases.items():
        a = jd.lamp_led_address(ch, 71)
        assert a["board"] == "lilypad"
        assert (a["unit"], a["page_id"], a["triplet"]) == want, ch


@pytest.fixture(scope="module")
def sw():
    pytest.importorskip("tkinter")
    spec = importlib.util.spec_from_file_location("jjpsw_pad1973", os.path.join(EMU, "jjpsw.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_rail_lamp_reads_its_own_unit_page(sw):
    # A swdump record carries the channel only; the colour comes from its
    # unit's page, not from another unit's page of the same id.
    lamp = {"symbol": "lp_r_rail_02", "channel": 1849, "lamp_kind": 71, "board": None}
    pl = bytearray(63)
    pl[3:6] = bytes([0x40, 0x80, 0x00])          # triplet 1: red, half blue (the board's order: B, R, G)
    other = bytes([0x80] * 63)
    ui = types.SimpleNamespace(lamps=[lamp], _led_pages={},
                               _lily_pages={(0, 0x87): bytes(pl), (9, 0x87): other})
    r, g, b = sw.MatrixUI.led_rgb(ui, 0, b"")
    assert r > 200 and g == 0 and 100 < b < 160
    assert lamp["unit"] == 0 and lamp["page_id"] == 0x87 and lamp["triplet"] == 1


def test_a_lilypad_lamp_with_no_page_yet_is_dark(sw):
    lamp = {"symbol": "lp_l_rail_01", "channel": 1701, "lamp_kind": 71, "board": None}
    ui = types.SimpleNamespace(lamps=[lamp], _led_pages={}, _lily_pages={})
    assert sw.MatrixUI.led_rgb(ui, 0, b"") == (0, 0, 0)


def test_the_page_takes_new_channels_when_the_tables_are_read_again(tmp_path):
    pytest.importorskip("tkinter")
    import jjppf
    path = tmp_path / "devices.json"
    old = {"lamps": [{"symbol": "lp_l_rail_01", "channel": 0, "lamp_kind": 71}]}
    path.write_text(json.dumps(old))
    app = types.SimpleNamespace(devices_path=str(path), lock=jjppf.threading.RLock(),
                                lamps=[dict(old["lamps"][0], board=None)])
    app.refresh_channels = types.MethodType(jjppf.App.refresh_channels, app)
    app.ADDRESS_KEYS = jjppf.App.ADDRESS_KEYS
    assert jjppf.App.watch_devices(app) is False             # first look: remembered
    new = {"lamps": [{"symbol": "lp_l_rail_01", "channel": 1701, "lamp_kind": 71}]}
    path.write_text(json.dumps(new))
    os.utime(path, (1e9, 2e9))
    assert jjppf.App.watch_devices(app) is True
    assert app.lamps[0]["channel"] == 1701 and "board" not in app.lamps[0]


def test_the_page_ticks_at_least_30_times_a_second():
    pytest.importorskip("tkinter")
    import jjppf
    assert jjppf.TICK_S <= 1.0 / 30
    assert jjppf.LED_POLL_S <= 1.0 / 30


def test_the_launcher_reads_the_tables_again_until_lamps_have_channels():
    sh = open(os.path.join(EMU, "jjpsw_launch.sh"), encoding="utf-8").read()
    assert "lamps_unwired \"$DUMP\" && rewire_lamps_later" in sh
    body = sh[sh.index("rewire_lamps() {"):]
    assert "! lamps_unwired \"$tmp\"" in body and 'mv -f "$tmp" "$DUMP"' in body
    # Its own session: the WSL call that booted the game ends at once.
    assert 'setsid bash "$HERE/jjpsw_launch.sh" --rewire-lamps' in sh


def test_the_preview_maps_a_strip_s_pattern_by_its_start(tmp_path):
    """jjppreview swaps a strip's pattern ("lp_l_rail_%02d") for another game's lamps by the start of their
    names, and still calls a pattern with no such lamps a name it has no stand-in for."""
    import jjppreview
    modes, ext, out = tmp_path / "modes", tmp_path / "ext", tmp_path / "out"
    modes.mkdir()
    ext.mkdir()
    (modes / "m.mode").write_text("name = M\ncode = m\n")
    (modes / "m.cpp").write_text('jm_strip(0, "lp_l_rail_%02d", 1, 62); jm_strip(1, "lp_r_rail_%02d", 1, 62);\n')
    (tmp_path / "x.map").write_text("lp_l_rail_ = lp_cab_\nlp_r_rail_ = lp_nothing_\n")
    port = {"game": "Other", "switches": [], "lamps": ["lp_cab_01", "lp_cab_02"], "lamp_groups": [], "fonts": [],
            "sounds": [], "coils": []}
    (tmp_path / "port.json").write_text(json.dumps(port))
    rc = jjppreview.main(["--modes", str(modes), "--only", "m", "--map", str(tmp_path / "x.map"), "--port",
                          str(tmp_path / "port.json"), "--extract", str(ext), "--out", str(out)])
    assert rc == 1                                     # lp_nothing_: no lamp starts so
    assert '"lp_cab_%02d", 1, 62' in (out / "m.cpp").read_text()


def test_godfather_s_unused_cabinet_lamps_stay_off_the_page():
    pytest.importorskip("tkinter")
    import jjppf
    for name in ("lp_cab_unused_1", "lp_cab_unused_226", "lp_unused_7"):
        assert jjppf.UNUSED_LAMP.search(name), name
    for name in ("lp_cab_01", "lp_l_rail_01", "lp_backpanel_12"):
        assert not jjppf.UNUSED_LAMP.search(name), name
