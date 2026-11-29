"""PAD-1668: VIDEO MODES, the operator's say over a card's video modes (0 Off, 1 Short, 2 Normal, 3 Long; Normal to
start with), a setting of the app's own in the game's service menu, offered only when the card carries a video mode.
The app's side (the row, the helper, videomodes.cfg and its way onto the card) is tested directly; the runtime's
pm_video_modes() is lifted verbatim and driven on the host. Desk only."""
import json
import os
import pathlib
import re

import pytest

from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import video_modes_setting as VMS
from tests import test_spike2_mode_roster as R

REPO = pathlib.Path(__file__).resolve().parents[1]
SDK = REPO / "tools" / "spike2_emu" / "modes" / "sdk"
RUNTIME = SDK / "pad_mode_runtime.c"
EMU = REPO / "tools" / "spike2_emu"
ELVES = os.environ.get("PAD_GAME_ELVES", "C:/tmp/PAD-1033/elfs")
GZ_LE = os.path.join(ELVES, "godzilla_le-1_16_0.elf")


def _project(tmp_path):
    project = str(tmp_path / "proj")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw",
                   "input_name": "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"}, f)
    return project


def _video_mode(project, slug):
    from pinball_decryptor.plugins.stern import mode_project as MP
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    folder = os.path.join(MP.modes_dir(project), slug)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, VMB.DOC_FILE), "w", encoding="utf-8") as f:
        json.dump({"name": slug.upper()}, f)


# ---- the row ---------------------------------------------------------------------------------------------------
def test_the_service_menu_row():
    assert MS.SETTINGS[MS.VIDEO_MODES] == (None, "VIDEO MODES", "Video Modes", 16)
    assert MS.caption_of(MS.VIDEO_MODES) == "VIDEO MODES"
    assert VMS.MENU_NAMES == ("Off", "Short", "Normal", "Long") and VMS.NORMAL == 2
    assert VMS.MENU_HELP == "Video modes: 0 = Off, 1 = Short, 2 = Normal, 3 = Long"
    from pinball_decryptor.plugins.stern import engine as E
    logged = []
    job = E._VideoModesMenu(lambda *a, **k: logged.append(a))
    # stored from zero (0..3), the default counted from 1 as menu_settings.plan takes it: 3 = Normal (2)
    assert job.wanted() == ("video_modes", 4, (), {"default": 3, "help_text": VMS.MENU_HELP, "from_zero": True})
    job.fail("no spare setting")
    assert logged and "always play as made (Normal)" in logged[0][0]


@pytest.mark.skipif(not os.path.isfile(GZ_LE), reason="no Godzilla LE 1.16 program here")
def test_the_row_takes_a_spare_setting_on_a_real_program():
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
    t = AdjustmentTable(open(GZ_LE, "rb").read())
    settings, _w, _cat, refused = MS.plan_many(t, [E._VideoModesMenu(lambda *a: None).wanted()])
    assert not refused
    vm = next(s for s in settings if s.key == MS.VIDEO_MODES)
    assert (vm.caption, vm.values, vm.low, vm.default) == ("Video Modes", 4, 0, 2)
    assert vm.help == VMS.MENU_HELP


# ---- which projects get it ----------------------------------------------------------------------------------------
def test_offered_only_with_a_video_mode(tmp_path):
    project = _project(tmp_path)
    from pinball_decryptor.plugins.stern import mode_project as MP
    from pinball_decryptor.plugins.stern import service_menu as SvM
    assert not VMS.project_wants(project)
    assert "video_modes" not in [w[0] for w in SvM.wanted(project, honour_off=False)]
    # a code mode in C is not a video mode
    c_dir = os.path.join(MP.modes_dir(project), "hand_made")
    os.makedirs(c_dir)
    with open(os.path.join(c_dir, "hand_made.c"), "w", encoding="utf-8") as f:
        f.write("void f(void) {}\n")
    assert not VMS.project_wants(project) and not VMS.uses(project, "hand_made")
    _video_mode(project, "kaiju_run")
    assert VMS.project_wants(project) and VMS.uses(project, "kaiju_run")
    spec = type("S", (), {"name": "KAIJU RUN"})()
    assert VMS.wanted(project, [("hand_made", None), ("kaiju_run", spec)]) == ["KAIJU RUN"]
    assert VMS.wanted(project, []) == [] and VMS.wanted(project, None) == []
    assert "video_modes" in [w[0] for w in SvM.wanted(project, honour_off=False)]


def test_the_service_menu_tab_lists_it():
    from pinball_decryptor.webui.tabs import svcmenu as SV
    keys = [k for k, _n, _w in SV.SETTINGS]
    assert "video_modes" in keys
    assert dict((k, n) for k, n, _w in SV.SETTINGS)["video_modes"] == "Video Modes"


# ---- videomodes.cfg and its way onto the card --------------------------------------------------------------------
def test_videomodes_cfg():
    assert VMS.cfg_text(0x63f7a8).splitlines() == [
        "# PAD-1668: the service menu's VIDEO MODES (pad_mode_runtime.c \"VIDEO MODES\")", "setting 0x63f7a8"]
    assert "setting 0xfade000c" in VMS.cfg_text(MS.SHARED_BASE + 12)       # a shared MORE SETTINGS row's word


def test_video_modes_into_and_the_card(tmp_path):
    from pinball_decryptor.plugins.stern import mode_write as MW
    res = type("Res", (), {})()
    res.lines, res.videomodes_file = [], ""
    MW.video_modes_into(res, str(tmp_path), 0x1234)
    text = (tmp_path / "videomodes.cfg").read_text(encoding="utf-8")
    assert "setting 0x1234" in text and res.videomodes_file == str(tmp_path / "videomodes.cfg")
    assert any(l.startswith("video modes: ") for l in res.lines)
    assert MW.ModePlan.__dataclass_fields__["videomodes_file"].default == ""
    import importlib.util
    spec = importlib.util.spec_from_file_location("mode_install", EMU / "mode_install.py")
    mi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mi)
    assert ("videomodes.cfg", 0o100644) in mi.EXTRA_FILES and "videomodes.cfg" not in mi.STANDALONE_FILES
    tryit = (EMU / "modes" / "tryit.sh").read_text(encoding="utf-8")
    assert 'put "$S/videomodes.cfg" "$DUMP/videomodes.cfg"' in tryit and tryit.count('"$DUMP"/videomodes.cfg') == 2
    card = (EMU / "modes" / "cardmodes.sh").read_text(encoding="utf-8")
    assert card.count("videomodes.cfg") == 2


# ---- the runtime ---------------------------------------------------------------------------------------------------
MAIN = r"""
#define _GNU_SOURCE
#include <stdio.h>
#include <sys/mman.h>
#ifndef MAP_32BIT
#define MAP_32BIT 0
#endif
#define VIDEO_NORMAL 2u
#define VIDEO_LONG   3u
static int vmset_read, loads;
static pm_addr vmset_at;
static pm_addr row_at;
static void vmset_load(void) { vmset_read = 1; loads++; vmset_at = row_at; }
@FNS@
int main(void)
{
    printf("none %d\n", pm_video_modes());
    printf("none again %d loads %d\n", pm_video_modes(), loads);
    /* the row's word where a 32-bit pm_addr (the Spike 2 build's) reaches it, as on the machine */
    unsigned *row = mmap((void *)0x20000000ul, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_32BIT,
                         -1, 0);
    if (row == MAP_FAILED || (unsigned long)row > 0xfffff000ul) { printf("no low page\n"); return 1; }
    vmset_read = 0;
    row_at = (pm_addr)(unsigned long)row;
    for (*row = 0; *row < 6; (*row)++) printf("row %u -> %d\n", *row, pm_video_modes());
    printf("loads %d\n", loads);
    return 0;
}
"""
FNS = ("static int vmset_clamp(unsigned v)", "int pm_video_modes(void)")


def test_pm_video_modes_answers_normal_without_a_row_and_clamps(tmp_path):
    src = RUNTIME.read_text(encoding="utf-8")
    code = MAIN.replace("@FNS@", "\n".join(R._lift(src, sig + "\n{") for sig in FNS))
    out = R._host_run(tmp_path, code).splitlines()
    assert out == ["none 2", "none again 2 loads 1",
                   "row 0 -> 0", "row 1 -> 1", "row 2 -> 2", "row 3 -> 3", "row 4 -> 3", "row 5 -> 3",
                   "loads 2"]


def test_the_runtime_reads_its_cfg_and_the_header_declares_it():
    src = RUNTIME.read_text(encoding="utf-8")
    assert '"/usr/local/padmode/videomodes.cfg", "/dump/videomodes.cfg"' in src
    assert '"/games/pad/padmode/videomodes.cfg", "/dump/videomodes.cfg"' in src       # Spike 3's card
    load = R._lift(src, "static void vmset_load(void)\n{")
    assert 'str_starts(s, "setting ")' in load and "setting_addr(a)" in load and "maps_has(vmset_at, 4, MAP_R)" in load
    hdr = (SDK / "pad_mode.h").read_text(encoding="utf-8")
    assert re.search(r"\bint pm_video_modes\(void\);", hdr)
    assert "PAD-1668" in hdr and "2 when the card has no such setting" in hdr
    _stubs, names = R.weak_stubs(hdr)
    assert "pm_video_modes" in names
    doc = (SDK / "MODE_PARAMETERS.md").read_text(encoding="utf-8")
    assert "`pm_video_modes()`" in doc
