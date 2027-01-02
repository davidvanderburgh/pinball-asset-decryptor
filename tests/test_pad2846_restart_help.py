"""PAD-2846: THEMES and IMAGE SET say a restart is needed, in their help line on the machine ("Restart required to apply
theme change"), beside the themes' names: all of them where they fit whole, else the one the row is on, which the runtime
writes there as the value changes."""
import os
import re
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import scene_variants as SV
from pinball_decryptor.plugins.stern import service_menu as SvM
from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
from tests.test_pad1382_more_settings import LE116, PRO116, RUNTIME, _program, _wanted
from tests.test_pad2550_theme_dates import _function

NOTE = "Restart required to apply theme change"
NAMES = ("Standard", "Dark Kaiju", "Mechagodzilla", "Christmas at the Harbour")
SLOTS = {"fopen64": 0x7090A4, "eglSwapBuffers": 0x709564}


def _text(names, room=63, key=MS.THEMES, **kw):
    return MS._help_text(names, len(names), kw.get("help_text"), room, kw.get("owner"), key)


def _live(names, room=63, key=MS.THEMES, **kw):
    return MS.live_help(key, names, len(names), kw.get("help_text"), room, kw.get("owner"))


def test_names_that_fit_stand_beside_the_note():
    assert _text(("Standard", "Dark")) == "1 = Standard, 2 = Dark. " + NOTE
    assert _live(("Standard", "Dark")) == ()


def test_else_each_value_names_its_own():
    assert _text(NAMES) == NOTE
    lines = _live(NAMES)
    assert lines[1] == "2 = Dark Kaiju. " + NOTE
    assert len(lines) == 4 and all(len(x) <= 63 and x.endswith(". " + NOTE) for x in lines)
    assert lines[3].startswith("4 = Christmas at the")


def test_image_set_says_its_own():
    assert _text(NAMES, key=MS.IMAGE_SET) == "Restart required to apply image set change"
    assert all(len(x) <= 63 for x in _live(NAMES, key=MS.IMAGE_SET))


@pytest.mark.parametrize("room", range(12, 80))
@pytest.mark.parametrize("key", [MS.THEMES, MS.IMAGE_SET])
def test_no_line_is_longer_than_the_room(room, key):
    for names in (NAMES, NAMES[:2], ("",) * 8, ("Ünïcode", "b"), ("A name of a great many letters and words",) * 8):
        lines = (_text(names, room, key),) + _live(names, room, key)
        assert all(0 < len(x) <= room for x in lines)
        assert "Restart" not in lines[0] or all(x.isascii() for x in lines)        # scenes.cfg is ASCII
        assert "Restart" not in lines[0] or re.search(r"Restart required( to apply (theme|image set) change)?$", lines[0])


def test_the_owners_line_and_other_rows_are_left_alone():
    assert _text(NAMES, owner="Pick a look") == "Pick a look" and _live(NAMES, owner="Pick a look") == ()
    assert _text(NAMES, help_text="not set up yet") == "not set up yet" and _live(NAMES, help_text="x") == ()
    assert "Restart" not in _text(NAMES, key=MS.MUSIC_MODE) and _live(NAMES, key=MS.MUSIC_MODE) == ()


@pytest.mark.parametrize("card", [PRO116, LE116], ids=["pro116", "le116"])
@pytest.mark.parametrize("how", ["own", "shared", "pages"])
def test_every_way_a_row_goes_on_carries_them(card, how, monkeypatch):
    if how != "pages":
        monkeypatch.setattr(MS, "SUB_PAGES", False)
    row = (MS.THEMES, 4, NAMES, {"default": 2})
    t = AdjustmentTable(_program(card))
    settings, writes, _c, refused = MS.plan_many(t, ([] if how == "own" else _wanted(music=True)) + [row])
    assert refused == {}
    s = next(x for x in settings if x.key == MS.THEMES)
    assert bool(s.shared) == (how != "own")
    assert s.help == NOTE and s.shown_help == s.live_help[1] == "2 = Dark Kaiju. " + NOTE
    cfg = SV.cfg_text(SLOTS, 0, 4, [], theme=s.live, helps=[None, s])
    if how == "own":
        va, room = s.help_at
        assert writes[t._off(va)].startswith(NOTE.encode() + b"\0") and len(writes[t._off(va)]) == room + 1
        assert "helpat\ttheme\t0x%08x\t%d\n" % (va, room) in cfg
    else:
        assert re.search(r"^helpat\ttheme\t0x00000000\t0$", cfg, re.M)        # the row's room is MORE SETTINGS' to know
    assert "help\ttheme\t3\t3 = Mechagodzilla. %s\n" % NOTE in cfg
    assert SvM._our_row(s, {})["value_helps"] == list(s.live_help)


def test_a_line_that_says_it_all_adds_nothing_to_the_card():
    s = MS.MenuSetting(MS.THEMES, 1, "Themes (*)", "x", 2, 0x1000, 1)
    assert "help" not in SV.cfg_text(SLOTS, 0, 2, [], theme=0x1000, helps=[s])


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("gcc"), reason="needs gcc")
def test_the_runtime_rewrites_the_line(tmp_path):
    with open(RUNTIME, encoding="utf-8") as f:
        src = f.read()
    opts = re.search(r"^static struct scnv_help \{.*?;$", src, re.M).group(0)
    c = ["#include <stdio.h>", "#include <string.h>", "typedef unsigned long pm_addr;", "#define SCNV_SETS 16",
         '#define PMA "lx"', "#define MAP_R 1", "#define say(...) ((void)0)", "#define mprotect(a, b, c) ((void)0)",
         "#define maps_has(a, b, c) 1", "static struct { char help[176]; } mset_opt[4];",
         "static struct { pm_addr help; unsigned help_room, k; } msub_slot[2];",
         "static unsigned msub_slots = 2, mset_n = 3, mset_cur, mset_help_room, scnv_sets = 3;",
         "static volatile unsigned mset_word[4]; static pm_addr mset_val, mset_help, scnv_live, scnv_tlive;",
         "static int scnv_on = 1;", opts, _function(src, "mset_copy"), _function(src, "mset_text"),
         _function(src, "scnv_help_due"), _function(src, "scnv_help_own"), _function(src, "scnv_help_shared"),
         "int main(void) { static char own[32], page[32], other[32] = \"other\"; static unsigned v;",
         ' scnv_help[0].at = (pm_addr)own; scnv_help[0].room = 20; scnv_help[0].line[1] = "one"; '
         ' scnv_help[0].line[2] = "two and twenty letters in it"; scnv_live = (pm_addr)&v; strcpy(own, "note");',
         ' scnv_help_own(); puts(own); v = 2; scnv_help_own(); puts(own); v = 9; scnv_help_own(); puts(own);',
         ' v = 1; scnv_help_own(); puts(own);',
         ' scnv_help[1].line[1] = "A"; scnv_help[1].line[3] = "C";'
         ' scnv_tlive = (pm_addr)&mset_word[2]; msub_slot[0].k = 1; msub_slot[0].help = (pm_addr)other;'
         ' msub_slot[0].help_room = msub_slot[1].help_room = 20; msub_slot[1].k = 2; msub_slot[1].help = (pm_addr)page;',
         ' mset_word[2] = 3; scnv_help_own(); scnv_help_shared(); puts(page); puts(mset_opt[2].help); puts(other);',
         ' msub_slot[1].k = 0; mset_word[2] = 1; scnv_help_shared(); puts(page); puts(mset_opt[2].help); return 0; }']
    (tmp_path / "t.c").write_text("\n".join(c), encoding="utf-8")
    exe = str(tmp_path / "t")
    subprocess.run(["gcc", "-Wall", "-o", exe, str(tmp_path / "t.c")], check=True)
    got = subprocess.run([exe], check=True, capture_output=True, text=True).stdout.splitlines()
    assert got == ["note", "two and twenty lette", "two and twenty lette", "one", "C", "C", "other", "C", "A"]
