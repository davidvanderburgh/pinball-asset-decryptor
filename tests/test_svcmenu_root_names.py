"""Simon (2026-12-03): "Make Special Settings and the other main panels name editable if this is possible".

Special Settings (written over the game's unused Wireless Audio Devices page: 23 characters on Godzilla LE 1.16, the name and its alignment byte) and
Machine Settings (the game's own page, its strings its own: 19 characters, 16 and the alignment bytes) take the owner's names; Adjustments' name
is not in the game's table of page names, so it is not one of them. A card an earlier Write named keeps the room the
game's own name had."""
import json
import os
import struct

import pytest

from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import service_menu as SM
from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable

from tests.test_pad1382_more_settings import LE116, _program


def _project(tmp_path, data):
    p = str(tmp_path)
    os.makedirs(p, exist_ok=True)
    with open(os.path.join(p, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(data, f)
    return p


def test_the_names_live_in_the_sidecar(tmp_path):
    p = _project(tmp_path, {})
    SM.save(p, dict(SM.load(p), roots={"custom": "My Extras", "machine": "Machine Setup", "adjust": "Nope"}))
    assert SM.load(p)["roots"] == {"custom": "My Extras", "machine": "Machine Setup"}     # Adjustments: not one
    SM.save(p, dict(SM.load(p), roots={}))
    assert SM.load(p)["roots"] == {}


def test_the_rooms_on_godzilla_le_116():
    t = AdjustmentTable(_program(LE116))
    mach = MS.page_parent(t, MS.OWN_CATEGORY)
    assert MS.page_name_room(t, MS.OWN_CATEGORY) == 23 and MS.page_name_room(t, mach) == 19
    # the Adjustments list (page 0) has no name of its own in the table of page names
    assert MS.page_name_room(t, MS.page_parent(t, mach)) == 0


def test_a_write_puts_the_names_on_the_card():
    t = AdjustmentTable(_program(LE116))
    mach = MS.page_parent(t, MS.OWN_CATEGORY)
    wanted = [("handicap", 2, (), {"onoff": True, "default": 2, "roots": {"custom": "My Extras",
                                                                         "machine": "Machine Setup"}})]
    settings, writes, _cat, _ref = MS.plan_many(t, wanted)
    assert settings and "My Extras" in settings[0].where and "Machine Setup" in settings[0].where
    data = bytearray(t.data)
    for off, b in writes.items():
        data[off:off + len(b)] = b
    for page, name in ((MS.OWN_CATEGORY, b"My Extras"), (mach, b"Machine Setup")):
        line = MS.category_name_line(t, page)
        for va in set(struct.unpack_from("<5I", t.data, line)):
            o = t._off(va)
            assert bytes(data[o:data.find(b"\x00", o)]) == name
    # a name with no room is left as the game has it
    wanted[0][3]["roots"] = {"machine": "A Very Long Machine Name"}
    settings, writes, _cat, _ref = MS.plan_many(t, wanted)
    assert "Machine Settings" in settings[0].where


def test_a_named_card_keeps_the_room():
    t = AdjustmentTable(_program(LE116))
    line = MS.category_name_line(t, MS.OWN_CATEGORY)
    va = struct.unpack_from("<5I", t.data, line)[0]
    o = t._off(va)
    t.data = bytearray(t.data)
    old = len(t.data[o:t.data.find(b"\x00", o)])
    t.data[o:o + old] = b"Custom Code" + b"\x00" * (old - 11)      # as an earlier Write left it
    assert MS.name_room(t, va) == 23                              # 22 and the alignment byte after
    writes = MS.own_page(t, name="Special Settings")
    assert writes[o].startswith(b"Special Settings\x00")


def test_the_tab_renames_and_refuses_a_long_name(tmp_path):
    from pinball_decryptor.webui.tabs import svcmenu
    p = _project(tmp_path, {})

    class Tab(svcmenu.ServiceMenuTab):
        def __init__(self):
            self.said = []

        def _project(self):
            return p

        def get(self, key, default=None):
            return {"layout": {"root_room": {"custom": 23, "machine": 19}}}.get(key, default)

        def _save(self, project, data, what):
            SM.save(project, data)

        def toast(self, text, level="info"):
            self.said.append((level, text))
    tab = Tab()
    assert tab.set_root_name("custom", "Operator Extras") is True
    assert tab.set_root_name("machine", "A Very Long Machine Name") is False and tab.said[-1][0] == "error"
    assert tab.set_root_name("adjust", "Anything") is False
    assert SM.load(p)["roots"] == {"custom": "Operator Extras"}
    assert tab.set_root_name("custom", "Special Settings") is True          # the game's own name puts it back
    assert SM.load(p)["roots"] == {}


def test_the_map_names_them():
    js = open(os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static", "js", "tabs",
                           "svcmenu.js"), encoding="utf-8").read()
    for bit in ('call("svcmenu.set_root_name", r.id, v || r.name)', "const rootName = (id)",
                "This name is the game's own and can't be changed."):
        assert bit in js
    if not os.path.exists(LE116):
        pytest.skip("no card")
