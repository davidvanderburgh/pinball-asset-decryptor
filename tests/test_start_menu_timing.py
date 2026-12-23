"""Simon (2026-12-14): the start menu's countdown - "Set the menu countdown 10-60 seconds, no OFF". The Play options
page's Start menu setting (plugins/stern/start_menu.py), the service menu's MENU COUNTDOWN row, startmenu.cfg, and the
runtime's START MENU COUNTDOWN section. (The caption swap and the ends of a list were dropped: Simon, 2026-12-14,
"Sub menu items should always cycle ... Sub menu items should never autocycle".)"""
import os
import re
import shutil
import subprocess

import pytest

from pinball_decryptor.core import staged_changes
from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import service_menu as SM
from pinball_decryptor.plugins.stern import start_menu as SMn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
RUNTIME = os.path.join(SDK, "pad_mode_runtime.c")
PORT = os.path.join(SDK, "ports", "godzilla_le-1.16.port")
CC = shutil.which("gcc") or shutil.which("cc")
needs_cc = pytest.mark.skipif(not CC or os.name == "nt", reason="needs a C compiler (WSL or Linux)")


def _rt():
    with open(RUNTIME, encoding="utf-8") as f:
        return f.read()


def _lift(src, signature):
    i = src.index(signature)
    while src.find(";", i) < src.find("{", i):
        i = src.index(signature, i + 1)
    depth = 0
    for k in range(src.index("{", i), len(src)):
        depth += {"{": 1, "}": -1}.get(src[k], 0)
        if depth == 0:
            return src[i:k + 1]
    raise AssertionError("unbalanced braces after " + signature)


# ---------------------------------------------------------------- the project's setting
def test_a_fresh_project_keeps_the_games_own_countdown(tmp_path):
    got = SMn.load(str(tmp_path))
    assert got == {"count": None, "menus": True}         # Simon (2026-12-17): the custom start menus on by default
    assert not SMn.wants(str(tmp_path))
    assert SMn.cfg_text(got) == ""


def test_the_countdown_is_saved_and_checked(tmp_path):
    p = str(tmp_path)
    assert SMn.save(p, 30) == {"count": 30, "menus": True}
    assert SMn.wants(p)
    for bad in (5, 65):
        with pytest.raises(ValueError):
            SMn.save(p, bad)
    SMn.save(p, None)
    assert not SMn.wants(p)
    assert SMn.STAGED_KEY not in staged_changes.load(p)


def test_the_card_file_says_it():
    assert SMn.cfg_text({"count": 45}, 0x7a4e58, only=True) == "count 45\ncount_row 0x007a4e58\nonly\n"


def test_the_row_starts_at_the_projects_value(tmp_path):
    p = str(tmp_path)
    assert SMn.count_row_default(p) == 1                 # the game's own 10 s
    SMn.save(p, 25)
    assert SMn.count_row_default(p) == 4                 # 10, 15, 20, 25


def test_the_help_line_fits_the_machine():
    assert len(SMn.COUNT_HELP) <= 63


# ---------------------------------------------------------------- the row
def test_menu_countdown_starts_at_ten_and_steps_by_five():
    assert MS.STEPS[MS.MENU_COUNTDOWN] == 5 and MS.LOWS[MS.MENU_COUNTDOWN] == 10
    assert MS.low_of({"from_zero": True, "low": 10}, 11) == 10
    assert MS.low_of({"from_zero": True}, 11) == 0
    assert SMn.COUNT_VALUES == 11
    # the Write refused it at first: "a setting of ours offers 2 to 9 values, not 11"
    assert MS.ceiling_of(MS.MENU_COUNTDOWN, {}) >= SMn.COUNT_VALUES
    assert MS.SETTINGS[MS.MENU_COUNTDOWN][1] == "MENU COUNTDOWN"
    assert "caption_swap" not in MS.SETTINGS


def test_the_row_is_ticked_on_the_service_menu_tab():
    assert SM.SMENU_KEYS == ("menu_countdown", "custom_menus")   # Simon (2026-12-17): CUSTOM START MENUS too
    assert "menu_countdown" in SM.TICK_KEYS and "menu_countdown" in SM.ENGINE_ORDER
    assert "menu_countdown" in {k for _n, keys, subs in SM.DEFAULT_FOLDERS for k in keys}
    assert "menu_countdown" in {k for pg in SM.EXAMPLE_LAYOUT["pages"] for k in pg["keys"]}


def test_the_tab_shows_the_rows_values(tmp_path):
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.webui.tabs import svcmenu
    p = str(tmp_path)
    SMn.save(p, 20)
    labels, first = svcmenu._values_of("menu_countdown", E._StartMenuRowMenu("menu_countdown", p, None).wanted())
    assert labels == [str(s) for s in range(10, 65, 5)] and labels[first - 1] == "20"


# ---------------------------------------------------------------- the card
def test_the_write_and_the_emulator_carry_the_file():
    with open(os.path.join(ROOT, "tools", "spike2_emu", "mode_install.py"), encoding="utf-8") as f:
        mi = f.read()
    assert '("startmenu.cfg", 0o100644)' in mi and '"settings.cfg", "startmenu.cfg", "icnotice.cfg")' in mi
    for name in ("cardmodes.sh", "tryit.sh"):
        with open(os.path.join(ROOT, "tools", "spike2_emu", "modes", name), encoding="utf-8") as f:
            assert "startmenu.cfg" in f.read()
    with open(os.path.join(ROOT, "pinball_decryptor", "plugins", "stern", "engine.py"), encoding="utf-8") as f:
        eng = f.read()
    assert "mode_plan.startmenu_file = smenu_cfg" in eng
    assert "smenu_cfg = _start_menu_cfg(assets_dir, smenu_menus, grow_work, only=False)" in eng
    from pinball_decryptor.core import project_bundle as PB
    assert "start_menu" in PB.SETTINGS_CARRY


def test_the_godzilla_port_names_the_countdown():
    with open(PORT, encoding="utf-8") as f:
        port = f.read()
    assert re.search(r"^site\s+start_menu_open\s+0x0005f930 0xe92d4ff0 0xed2d8b02$", port, re.M)
    assert re.search(r"^site\s+start_menu_count\s+0x004231f8 0xe3a01009 0xe3a02001$", port, re.M)
    assert re.search(r"^site\s+start_menu_count_press\s+0x004238b0 0xe3a02009 0xe58430a8$", port, re.M)


def test_the_runtime_reads_and_arms_it_and_leaves_the_chooser_alone():
    src = _rt()
    assert '"/usr/local/padmode/startmenu.cfg", "/dump/startmenu.cfg"' in src
    assert "smc_arm();" in src and "|| smc_cfg_only() || icn_cfg_only())" in src
    # Simon: "coop mode for the time being is left with its autocycle" - the chooser's lines as they were
    letter = _lift(src, "static void sty_menu_letter(")
    assert "int phase = (int)((pm_ms() - smn.walk_ms) / COOP_PICK_FLIP_MS), say_it;" in letter
    assert "smc_" not in _lift(src, "static void sty_menu_walk(")


@needs_cc
def test_the_countdown_from_the_row(tmp_path):
    src = _rt()
    code = ("#include <stdio.h>\n#define SMC_COUNT_MIN 10u\n#define SMC_COUNT_MAX 60u\n"
            + _lift(src, "static unsigned smc_count_of(") + r"""
int main(void)
{
    printf("%u %u %u %u %u\n", smc_count_of(0, 0, 0), smc_count_of(0, 0, 30), smc_count_of(1, 45, 30),
           smc_count_of(1, 3, 30), smc_count_of(1, 99, 30));
    return 0;
}
""")
    c = tmp_path / "t.c"
    c.write_text(code)
    subprocess.check_call([CC, "-O0", "-o", str(tmp_path / "t"), str(c)])
    out = subprocess.check_output([str(tmp_path / "t")], text=True).split("\n")
    assert out[0] == "0 30 45 10 60"
