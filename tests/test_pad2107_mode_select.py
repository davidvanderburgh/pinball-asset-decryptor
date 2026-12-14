"""PAD-2107: Mode Select - the player picks which mode starts, on a game with no selection screen of its own.
A tester: "add a mode select screen (ie: Godzilla battle select) to Iron Maiden ... Is it possible to add a select mode
screen?"
- A form mode's Starts on > the player picking it on Mode Select (``starts_on select``): its trigger is kept, and
  meeting the count opens MODE SELECT (mode_file.c) listing every select mode that shot met; the flippers move,
  Action or Start picks, its time out takes the one highlighted; the ball is held in the scoop where the title can.
- The card build draws the list as a mode menu (mode_menus.py) named PadMode_modeselect_Menu1.
"""
import os
import pathlib
import re
import subprocess

import pytest

from pinball_decryptor.plugins.stern import mode_menus as MN
from pinball_decryptor.plugins.stern import mode_project as MP

ROOT = pathlib.Path(__file__).resolve().parent.parent
SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"
LE, PRO = "iron_maiden_le_1_18", "iron_maiden_pro_1_18"


def _select(key=LE, name="POWERSLAVE", title=""):
    p = MP.profile(key)
    spec = MP.blank_spec(p, name)
    spec.starts_on, spec.select_title = "select", title
    return p, spec


# ---- the mode file --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("key", [LE, PRO])
def test_a_select_mode_keeps_its_trigger_and_says_select(key):
    p, spec = _select(key, title="pick your  battle! é")
    assert MP.validate(spec) == []
    lines = MP.runtime_cfg(spec, "powerslave").splitlines()
    at = next(i for i, line in enumerate(lines) if line.startswith("trigger "))
    assert lines[at + 1:at + 3] == ["starts_on      select", "select_title   PICK YOUR BATTLE!"]


def test_the_title_defaults_and_is_cut_to_the_menu():
    _p, spec = _select()
    assert MP.select_title(spec) == MP.SELECT_TITLE == "CHOOSE A MODE"
    spec.select_title = "x" * 80
    assert MP.select_title(spec) == "X" * MN.TITLE_MAX
    assert "select_title   CHOOSE A MODE" in MP.runtime_cfg(_select()[1], "powerslave")


def test_a_shot_mode_writes_no_select_lines():
    p = MP.profile(LE)
    spec = MP.blank_spec(p, "PLAIN")
    assert "starts_on" not in MP.runtime_cfg(spec, "plain")


def test_it_needs_the_screen_and_a_shot(monkeypatch):
    p, spec = _select()
    spec.start_shot = ""
    assert MP.validate(spec)
    monkeypatch.setattr(type(p), "can", lambda self, part: part != "screen", raising=False)
    _p, spec = _select()
    assert any("Mode Select needs the game's screen" in s for s in MP.validate(spec))
    assert MP._switch_off_what_it_cannot(spec, p).starts_on == "shot"       # a copy to such a title starts on its shot


def test_the_list_of_start_kinds_names_mode_select():
    _p, spec = _select()
    spec.starts_on = "nonsense"
    assert any("Mode Select" in s for s in MP.validate(spec))


# ---- the screen -----------------------------------------------------------------------------------------------------
def test_its_screen_is_the_node_the_runtime_looks_for():
    src = (SDK / "mode_file.c").read_text(encoding="utf-8")
    node = MN.names(MP.SELECT_SLUG, 1)["node"]
    assert '#define SEL_NODE       "%s"' % node in src
    assert '#define SEL_HEAD       "%s"' % MP.SELECT_TITLE in src
    screens = MN.menu_screens(MP.SELECT_SLUG, [{"title": "PICK YOUR BATTLE"}])
    assert screens[0]["name"] == node and screens[0]["words"] == "PICK YOUR BATTLE"


def test_the_build_adds_the_screen_only_for_a_select_mode():
    src = (ROOT / "pinball_decryptor" / "plugins" / "stern" / "mode_assets.py").read_text(encoding="utf-8")
    assert "MP.starts_on_select(spec)" in src and "MN.menu_screens(MP.SELECT_SLUG" in src


def test_the_modes_tab_offers_it():
    js = (ROOT / "pinball_decryptor" / "webui" / "static" / "js" / "tabs" / "modes.js").read_text(encoding="utf-8")
    assert 'value="select" label="the player picking it on Mode Select' in js
    assert 'k="f:select_title"' in js and "maxLength=${32}" in js
    py = (ROOT / "pinball_decryptor" / "webui" / "tabs" / "modes.py").read_text(encoding="utf-8")
    assert '"select" if MP.starts_on_select(spec)' in py and 'spec.starts_on = "select"' in py


def test_the_shipped_runtime_reads_select():
    src = (SDK / "mode_file.c").read_text(encoding="utf-8")
    assert 'key_is(how, "select")' in src and '"select_title"' in src


# ---- the runtime, on the host -----------------------------------------------------------------------------------------
LEFT, RIGHT, ACTION, START = 1 << 40, 1 << 41, 1 << 42, 1 << 43
SCOOP = 0x4

HARNESS_EXTRA = r"""
uint64_t pm_shot(const char *n)
{
    if (!strcmp(n, "Left flipper button")) return 1ull << 40;
    if (!strcmp(n, "Right flipper button")) return 1ull << 41;
    if (!strcmp(n, "Action button")) return 1ull << 42;
    if (!strcmp(n, "Start button")) return 1ull << 43;
    return 0;
}
int pm_button_hide(uint64_t s) { static uint64_t was = 7; if (s != was) printf("BTNHIDE %llx\n", (unsigned long long)s); was = s; return 1; }
int pm_scoop_hold(unsigned ms) { printf("SCOOPHOLD %u\n", ms); return 1; }
int pm_running(void) { return running_mode; }
"""


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    from tests import test_spike2_mode_roster as R
    cc = R._cc()
    d = tmp_path_factory.mktemp("select")
    text = R.HARNESS.replace("int main(int argc, char **argv)", HARNESS_EXTRA + "\nint main(int argc, char **argv)")
    # the screen, seen: every node exists and says what it is shown and told
    text = text.replace("void *pm_node(const char *s, const char *p) { return 0; }",
                        "void *pm_node(const char *s, const char *p) { return strdup(p); }")
    text = text.replace("void *pm_text(const char *s, const char *p) { return 0; }",
                        "void *pm_text(const char *s, const char *p) { return strdup(p); }")
    text = text.replace("void pm_show(void *n, int on) {}",
                        'void pm_show(void *n, int on) { if (n) printf("SHOW %s %d\\n", (char *)n, on); }')
    text = text.replace("void pm_set_text(void *t, const char *w) {}",
                        'void pm_set_text(void *t, const char *w) { if (t) printf("WORDS %s: %s\\n", (char *)t, w); }')
    # the real pm_begin: the mode already running gets 1 (the pick's start carries the open list's run on)
    text = text.replace("int pm_begin(void) { if (running_mode || c_mode) return 0; running_mode = 1; return 1; }",
                        "int pm_begin(void) { if (c_mode) return 0; running_mode = 1; return 1; }")
    for part in ("strdup(p); }", 'printf("SHOW', 'printf("WORDS', "if (c_mode) return 0; running_mode = 1"):
        assert part in text, part
    (d / "harness.c").write_text(text)
    stubs, _names = R.weak_stubs((SDK / "pad_mode.h").read_text(encoding="utf-8"))
    (d / "weak_stubs.c").write_text(stubs)
    for std in ("-std=gnu2x", "-std=gnu17"):
        r = subprocess.run([cc, std, "-w", "-I", str(SDK), "-c", "-o", str(d / "weak_stubs.o"), str(d / "weak_stubs.c")],
                           capture_output=True, text=True)
        if r.returncode == 0:
            break
    assert r.returncode == 0, r.stderr
    exe = d / "harness"
    r = subprocess.run([cc, "-std=gnu17", "-Wall", "-Wno-unused-parameter", "-I", str(SDK), "-o", str(exe),
                        str(d / "harness.c"), str(SDK / "mode_file.c"), str(d / "weak_stubs.o")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "mode_file.c" not in r.stderr, r.stderr            # no warning of the runtime's own
    return exe


def _mode(name, title=None, trigger=SCOOP):
    return ("name %s\ntrigger 0x%08x 1\nstarts_on select\n%sseconds 30\nshots 0x00000008\naward 1000\n"
            % (name, trigger, "select_title %s\n" % title if title else ""))


def _run(harness, tmp_path, *args, third=None):
    from tests import test_spike2_mode_roster as R
    if third is not None:
        (tmp_path / "mode2.cfg").write_text(third)
    return R._run(harness, tmp_path, _mode("POWERSLAVE", "PICK YOUR BATTLE"), *args, mode1=_mode("ACES HIGH"))


def _picked(out):
    return re.findall(r"mode select: picked (\d+) of (\d+), ([A-Z ]+) \((\w+)", out)


def _mask(v):
    return "0x%x" % v


def test_the_shot_opens_the_list_and_the_flippers_and_action_pick(harness, tmp_path):
    out = _run(harness, tmp_path, "shot", _mask(SCOOP), "tick", "2", "shot", _mask(RIGHT), "tick", "2",
               "shot", _mask(ACTION), "tick", "2")
    assert "NOT VALID" not in out
    head = out.split("mode select: open", 1)[0]
    assert "START (" not in head                                    # the shot does not start either mode
    assert 'mode select: open "PICK YOUR BATTLE", 2 mode(s)' in out
    assert "SCOOPHOLD 10000" in out and "ball held in the scoop" in out   # a second past the list's 9 s
    assert "BTNHIDE %x" % (LEFT | RIGHT | ACTION | START) in out
    assert _picked(out) == [("2", "2", "ACES HIGH", "Action")]
    tail = out.split("mode select: picked", 1)[1]
    assert "ACES HIGH START (picked on mode select)" in tail and "POWERSLAVE START" not in tail
    assert "picked but not started" not in out
    opened = out.split("mode select: open", 1)[1]
    assert "SCOOPHOLD 0" in opened and "BTNHIDE 0" in opened         # the ball and the buttons let go at the pick
    # drawn: the title, both rows, the bar on the second row at the pick
    assert "WORDS PadMode_modeselect_Menu1.PadMode_modeselect_Menu1_Words: PICK YOUR BATTLE" in out
    assert "WORDS PadMode_modeselect_Menu1_R1.PadMode_modeselect_Menu1_R1_Words: POWERSLAVE" in out
    assert "WORDS PadMode_modeselect_Menu1_R2.PadMode_modeselect_Menu1_R2_Words: ACES HIGH" in out
    assert "SHOW PadMode_modeselect_Menu1_R2.PadMode_modeselect_Menu1_R2_Hi 1" in out
    assert "SHOW PadMode_modeselect_Menu1 0" in tail


def test_the_left_flipper_wraps_and_start_picks(harness, tmp_path):
    out = _run(harness, tmp_path, "shot", _mask(SCOOP), "tick", "2", "shot", _mask(LEFT), "tick", "2",
               "shot", _mask(START), "tick", "2")
    assert _picked(out) == [("2", "2", "ACES HIGH", "Start")]


def test_its_time_takes_the_one_highlighted(harness, tmp_path):
    out = _run(harness, tmp_path, "shot", _mask(SCOOP), "tick", "500", "tick", "100")
    assert _picked(out) == [("1", "2", "POWERSLAVE", "its")]
    assert "POWERSLAVE START (picked on mode select)" in out
    ms = int(re.search(r"its time ran out, after (\d+) ms", out).group(1))
    assert 9000 <= ms <= 9100                                       # 9 s while the scoop holds the ball


def test_the_ball_ending_closes_it_with_nothing_started(harness, tmp_path):
    out = _run(harness, tmp_path, "shot", _mask(SCOOP), "tick", "2", "ball_end", "tick", "700")
    assert "mode select: closed with no pick (the ball ended)" in out
    assert not _picked(out) and "START (" not in out


def test_a_mode_on_another_shot_is_not_listed_and_a_plain_mode_still_starts(harness, tmp_path):
    out = _run(harness, tmp_path, "shot", _mask(SCOOP), "tick", "2", "shot", _mask(ACTION), "tick", "2",
               third=_mode("RUN TO THE HILLS", trigger=0x10))
    assert ", 2 mode(s)" in out and "RUN TO THE HILLS START" not in out
    plain = "name WASTED YEARS\ntrigger 0x00000004 1\nseconds 30\nshots 0x00000008\naward 1000\n"
    from tests import test_spike2_mode_roster as R
    alone = R._run(harness, tmp_path, plain, "shot", _mask(SCOOP), "tick", "2", mode1="")
    assert "WASTED YEARS START (trigger shot)" in alone and "mode select: open" not in alone


def test_a_select_mode_without_a_trigger_is_not_valid(harness, tmp_path):
    from tests import test_spike2_mode_roster as R
    out = R._run(harness, tmp_path, "name LONELY\nstarts_on select\nseconds 30\nshots 0x00000008\naward 1000\n",
                 "shot", _mask(SCOOP), "tick", "2", mode1="")
    assert "START (" not in out and "mode select: open" not in out


# --- Barrels of Fun: the runtime's own Mode Select screen (tools/padvm/padvm_select.h): with the frame picture
# and with the plain panel, both in the Plex font ---

_SELP_DRIVER = r"""
#include <stdio.h>
#include <stdlib.h>
#include "padvm_select.h"
static int lit(const uint8_t *fb, int W, int y0, int y1) {   /* pixels with any alpha in rows y0..y1 */
    int n = 0; for (int y = y0; y < y1; y++) for (int x = 0; x < W; x++) n += fb[(y * W + x) * 4 + 3] != 0; return n; }
int main(void) {
    int W = 1280, H = 720; uint8_t *fb = malloc((size_t)W * H * 4);
    static uint8_t pic[64 * 32 * 4];                             /* a stand-in frame picture: opaque grey */
    for (int i = 0; i < 64 * 32; i++) { pic[i * 4] = pic[i * 4 + 1] = pic[i * 4 + 2] = 60; pic[i * 4 + 3] = 255; }
    selp_panel pn = {pic, 64, 32, 3, 3, 61, 29};
    char names[8][64] = {"Night Harbour", "Star Hopper", "Wolf Moon", "Four", "Five", "Six", "Seven", "Eight"};
    for (int hi = 0; hi < 3; hi++) printf("bar3 %d %d\n", hi, selp_paint(fb, W, H, "CHOOSE A MODE", (const char (*)[64])names, 3, hi, 9, "ACTION", NULL));
    for (int hi = 0; hi < 8; hi++) printf("bar8 %d %d\n", hi, selp_paint(fb, W, H, "CHOOSE A MODE", (const char (*)[64])names, 8, hi, 9, "ACTION", &pn));
    printf("none %d\n", selp_paint(fb, W, H, "X", (const char (*)[64])names, 0, 0, 9, "ACTION", NULL));
    selp_paint(fb, W, H, "CHOOSE A MODE", (const char (*)[64])names, 3, 0, 9, "ACTION", &pn);
    printf("lit top %d mid %d corner %d\n", lit(fb, W, 0, H / 4), lit(fb, W, H / 4, 3 * H / 4), fb[3]);
    return 0; }
"""


def _selp_run(tmp_path):
    zig = pytest.importorskip("ziglang")
    del zig
    src = tmp_path / "selp.c"
    src.write_text(_SELP_DRIVER)
    exe = tmp_path / ("selp.exe" if os.name == "nt" else "selp")
    r = subprocess.run([__import__("sys").executable, "-m", "ziglang", "cc", "-O1", "-I", str(ROOT / "tools" / "padvm"),
                        "-o", str(exe), str(src)], capture_output=True, text=True, timeout=300)
    if r.returncode:
        pytest.skip("zig could not build the painter here: " + r.stderr[-300:])
    out = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60).stdout
    vals = {}
    for line in out.splitlines():
        p = line.split()
        if p[0] in ("bar3", "bar8"):
            vals[(p[0], int(p[1]))] = int(p[2])
    return vals, out


def test_bof_select_screen_bar_follows_the_pick_and_scrolls(tmp_path):
    vals, out = _selp_run(tmp_path)
    b3 = [vals[("bar3", h)] for h in range(3)]
    assert b3[0] > 0 and b3[0] < b3[1] < b3[2], out          # three rows: the bar steps down row by row
    b8 = [vals[("bar8", h)] for h in range(8)]
    assert len(set(b8)) == 5, out                              # eight rows: five shown, the bar stays in them
    assert b8[0] < b8[1] < b8[2] and b8[2] == b8[3] == b8[4] == b8[5] < b8[6] < b8[7], out
    assert "none -1" in out                                    # no modes: nothing drawn


def test_bof_select_screen_draws_a_panel_with_text_and_leaves_the_edges_clear(tmp_path):
    _, out = _selp_run(tmp_path)
    m = re.search(r"lit top (\d+) mid (\d+) corner (\d+)", out)
    assert m and int(m.group(2)) > 100000 and int(m.group(3)) == 0, out


def test_bof_select_frame_picture_ships_and_is_written_for_the_runtime(tmp_path):
    import struct
    from pinball_decryptor.plugins.bof import video_modes as V
    path = V.write_select_panel(str(tmp_path))
    assert path and os.path.basename(path) == V.SELECT_PANEL
    data = open(path, "rb").read()
    assert data[:4] == b"PSP1"
    w, h, x0, y0, x1, y1 = struct.unpack("<6i", data[4:28])
    assert len(data) == 28 + w * h * 4 and 0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h
    assert data[28 + 3] == 0                                   # a cut corner is clear
    mid = 28 + ((h // 2) * w + w // 2) * 4
    assert data[mid + 3] == 255                                # the glass in the middle is solid
