"""PAD-2519: the settings page (PAD-2450, Spike 1) on Chicago Gaming's remakes and Pedretti's Arabian Nights.

One page for every maker: tools/padvm/padpage.h draws it and works the two flipper buttons, core/padrules.py writes its
table. plugins/cgc/padrules_page.h is these games' half (their switches, their display, the file beside the program)."""
import os
import shutil
import struct
import subprocess
import sys

import pytest

from pinball_decryptor.core import machine_page as MP
from pinball_decryptor.core import padrules as R
from pinball_decryptor.plugins import title_store as TS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CGC = ("MM", "AFM", "MB", "CC", "CC117")
ALL = "handicap = 1 0 0 -2\ndifficulty = medium\ncoop = on\n"
RUSH = ("name = Rush\ntitle = SHOT RUSH\nstart = %s\nstart_count = 2\nshots = %s\npoints = 250000\nseconds = 20\n"
        "complete = 4\ncomplete_points = 2000000\n")
needs_gcc = pytest.mark.skipif(not (shutil.which("gcc") and sys.platform.startswith("linux")), reason="needs gcc on Linux")
needs_arm = pytest.mark.skipif(not shutil.which("arm-linux-gnueabihf-gcc"), reason="needs the ARM cross compiler")
OPEN = ["L+", "R+", "t5100", "L-", "R-", "t50"]
NEXT, CHANGE, SAVE = ["L+", "t50", "L-", "t50"], ["R+", "t50", "R-", "t50"], ["L+", "R+", "t50", "L-", "R-", "t50"]


def _mk(label):
    return TS.store("cgm" if label in CGC else "pgm").mk()


def _folder(tmp_path, label, title=ALL):
    port = _mk(label).load_port(label)
    d = tmp_path / ("modes_" + label)
    d.mkdir(parents=True, exist_ok=True)
    cab = set(port.get("cabinet_ids") or ())
    sw = [s for s in port["switches"] if port["switch_ids"][s] not in cab]
    (d / "rush.mode").write_text(RUSH % (sw[0], sw[1]), encoding="utf-8")
    (d / "title.cfg").write_text("game = %s\n%s" % (port["game"], title), encoding="utf-8")
    return str(d), port


def _src(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8", errors="replace") as f:
        return f.read()


# ---------------------------------------------------------------- what a build writes
@pytest.mark.parametrize("label", CGC + ("TOTAN",))
def test_every_title_knows_its_buttons_and_its_display(label):
    port = _mk(label).load_port(label)
    left, right = port["flippers"]
    assert left != right
    assert MP.until_card("cgc" if label in CGC else "pedretti") == (label in CGC)


@pytest.mark.parametrize("label", CGC)
def test_a_chicago_build_carries_the_page(tmp_path, label):
    mk = _mk(label)
    d, port = _folder(tmp_path, label)
    out = tmp_path / "lib"
    mk.write_lib(d, port, str(out))
    inc = out / "include"
    for name in ("padrules_page.h", "padpage.h", "vm_total.h", "vm_words.h"):
        assert (inc / name).is_file(), name
    title = (inc / "cgr_title.h").read_text(encoding="utf-8")
    assert "#define CGR_DMD_PITCH %d\n" % port["dmd"][2] in title
    data = (inc / "padrules_data.h").read_text(encoding="utf-8")
    assert "PR_PAGE" in data and "PR_PAGE" in mk.rules().page_h([], port)
    # the dots of the page fill the game's own place and stay on the LCD
    x, y, pitch, cell = port["dmd"]
    assert x + 128 * pitch <= 1280 and y + 32 * pitch <= 800 and pitch % cell == 0


def test_pedrettis_data_file_carries_the_page(tmp_path):
    """The Pedretti library is built once: the page rides in the data file it reads."""
    mk = _mk("TOTAN")
    d, port = _folder(tmp_path, "TOTAN")
    modes, problems = mk.check_modes(d, port)
    assert not problems
    blob = R.data_blob(modes, port)
    assert blob[:4] == b"PRB2"
    size, at, places, body = struct.unpack_from("<4I", blob, 12)
    assert size == 28                                    # PAD-2496: the seven levels' percentages after it
    assert list(blob[body + at + 20:body + at + 27]) == [70, 80, 90, 100, 110, 120, 130]
    page = struct.unpack_from("<H9bx2hI", blob, body + at)
    assert page == (7, 1, 0, 0, -2, 2, 1, 0, 0, 0, *port["flippers"], 1)


def test_the_page_is_packed_the_way_the_header_has_it():
    """PAD-2736: the header's first field grew to 16 bits and the size stayed 28, so nothing noticed that every
    setting was read one place off.  The packing is held against the header's own fields."""
    import ctypes as C
    import re
    text = re.sub(r"/\*.*?\*/", "", _src("tools", "padvm", "padrules.h"), flags=re.S)
    keys = int(re.search(r"#define PR_PAGE_KEYS (\d+)", text).group(1))
    fields = []
    for kind, names in re.findall(r"(u?int\d+_t) ([^;]+);", re.search(r"struct pr_page \{(.*?)\};", text, re.S).group(1)):
        for name in names.split(","):
            name, n = re.fullmatch(r"\s*(\w+)(?:\[(\w+)\])?\s*", name).groups()
            one = getattr(C, "c_" + kind[:-2])
            fields.append((name, one * (keys if n == "PR_PAGE_KEYS" else int(n)) if n else one))
    page = type("Page", (C.LittleEndianStructure,), {"_fields_": fields})
    packed = re.search(r'page = struct.pack\("([^"]+)"', _src("pinball_decryptor", "core", "padrules.py")).group(1)
    assert struct.calcsize(packed) == C.sizeof(page)
    values = [7, *range(-3, keys - 3), -20, 21, 0x12345, *range(70, 77)]
    got = page.from_buffer_copy(struct.pack(packed, *values))
    assert [got.rows, *got.start, got.left, got.right, got.takes, *got.share] == values


def test_a_title_without_known_buttons_is_refused(tmp_path):
    _d, port = _folder(tmp_path, "MM")
    port = {k: v for k, v in port.items() if k != "flippers"}
    with pytest.raises(R.RulesError, match="flipper buttons"):
        R.page_h([{"_title": {"coop": "on"}}], port)


def test_the_machines_file_is_kept_like_its_scores():
    from pinball_decryptor.plugins.cgc import warm_start
    assert "pad_settings.cfg" in warm_start.MACHINE_FILES
    for f in ("run_game.sh", "cgcsavestate.sh", "mkcgcmulti.py", "cgcwarm.py"):
        assert "pad_settings.cfg" in _src("tools", "cgc_emu", f), f
    assert "pad_settings.cfg" in _src("pinball_decryptor", "plugins", "cgc", "pipeline.py")


# ---------------------------------------------------------------- the page on the machine
class Rig:
    def __init__(self, tmp_path, label="MM", title=ALL):
        mk = _mk(label)
        d, port = _folder(tmp_path, label, title)
        inc = tmp_path / "inc"
        mk.write_lib(d, port, str(inc))
        self.port, self.exe, self.log = port, str(tmp_path / "harness"), ""
        self.saved = tmp_path / "pad_settings.cfg"
        r = subprocess.run(["gcc", "-O1", "-Wall", "-Wno-unused-function", "-I", str(inc / "include"), "-o", self.exe,
                            os.path.join(ROOT, "tests", "cgc_page_harness.c"), "-ldl", "-lpthread"],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-3000:]
        assert "page.h" not in r.stderr, r.stderr[-3000:]            # no warnings from our page

    def __call__(self, *words):
        flat = [w for x in words for w in (x if isinstance(x, list) else [x])]
        r = subprocess.run([self.exe] + flat, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        self.log = r.stderr
        return r.stdout.splitlines()


@needs_gcc
def test_the_rows_are_the_previews_rows(tmp_path):
    rig = Rig(tmp_path)
    page = MP.page(TS.checker(), "cgc", {"handicap": "1 0 0 -2", "difficulty": "medium", "coop": "on"})
    want = ["OPEN %s = %s" % (r["heading"], r["values"][r["at"]]) for r in page["rows"]]
    words = [OPEN, "show"]
    for _ in range(len(want) - 1):
        words += [NEXT, "show"]
    assert rig(*words) == want
    assert rig(*words, NEXT, "show")[-1] == want[0]


def test_the_pause_and_the_colours_get_their_rows(tmp_path):
    """PAD-2513's two options are rows here too. A remake's inserts light in one color each: no color row there."""
    title = ALL + "idle_pause = on\ncolour_blind = blue_yellow\n"
    for label, rows, start in (("MM", 15, [1, 0]), ("TOTAN", 31, [1, 2])):
        d, port = _folder(tmp_path, label, title)
        got = R.page_table([{}], port, R.mk()._title_of(d))
        assert got[0] == rows and got[1] == [1, 0, 0, -2, 2, 1] + start + [0], label
    for engine, last in (("cgc", ["Inactivity Pause"]), ("pedretti", ["Inactivity Pause", "Color Blind"])):
        page = MP.page(TS.checker(), engine, {"handicap": "1 0 0 -2", "idle_pause": "on", "colour_blind": "blue_yellow"})
        assert [r["heading"].split("  ")[0] for r in page["rows"]][4:] == [x.upper() for x in last]


@needs_gcc
def test_the_pause_changes_as_the_page_closes(tmp_path):
    rig = Rig(tmp_path, title="idle_pause = on\n")
    assert rig("idle", OPEN, "show", CHANGE, "idle", SAVE, "idle") == [
        "idle 1 cvd 0", "OPEN INACTIVITY PAUSE  1/1 = ON", "idle 1 cvd 0", "idle 0 cvd 0"]
    assert rig.saved.read_text() == "idle_pause = 0\n"
    assert rig("idle") == ["idle 0 cvd 0"]                                   # after a restart


@needs_gcc
def test_pedrettis_colours_change_and_come_back(tmp_path):
    """The color row recolors the game's lamp table from the game's own colors every time, and Off puts them back."""
    body = _src("pinball_decryptor", "plugins", "cgc", "padrules_z5.c").split("static void cgr_recolour(void)", 1)[1]
    core = _src("tools", "padvm", "padrules.h")
    at = core.index("static uint32_t pr_cvd(")
    (tmp_path / "t.c").write_text("""#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define Z5_LAMP_LEDS 3
static struct { int cvd; } PG;
static struct { uint8_t col, mask; float rgb[3]; } z5_lamp_leds[3] = {{0, 1, {0.5f, 0, 0}}, {0, 2, {0, 1, 0}}, {0, 4, {0, 0, 0}}};
static int8_t cgr_lamp_own[90];
static uint32_t cgr_lamp_rgb[90];
""" + _src("tools", "padvm", "lamp_map.h") + """
static uint32_t pr_lamp_map(int id, uint32_t rgb) { (void)id; return lc_remap(rgb); }
static void pr_lamp_kept(int id, uint32_t rgb) { (void)id; (void)rgb; }
""" + "".join(ln + "\n" for ln in core.splitlines() if ln.startswith("#define PR_CVD")) + core[at:core.index("\n}", at) + 3]
        + "static void cgr_recolour(void)" + body.split("\n}", 1)[0] + """\n}
int main(void) {
    int seq[] = {0, 1, 2, 1, 0, 0, 1, 0, 0}, s, i;                /* the 6th on: with the project's own lamp colors */
    for (s = 0; s < 9; s++) {
        PG.cvd = seq[s];
        lc_parse(s > 4 && s < 8 ? "red 00ff00, green 4080c0" : "");
        cgr_recolour(); cgr_recolour();
        for (i = 0; i < 3; i++) printf("%.3f,%.3f,%.3f ", z5_lamp_leds[i].rgb[0], z5_lamp_leds[i].rgb[1], z5_lamp_leds[i].rgb[2]);
        puts("");
    }
    return 0;
}
""", encoding="utf-8")
    r = subprocess.run(["gcc", "-Wall", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    off, one, two, again, back, own, preset, own2, last = subprocess.run([str(tmp_path / "t")], capture_output=True, text=True).stdout.splitlines()
    assert off == back == "0.500,0.000,0.000 0.000,1.000,0.000 0.000,0.000,0.000 "
    assert one == again == preset and len({off, one, two, own}) == 4 and last == off
    assert own == own2 == "0.000,0.500,0.000 0.251,0.502,0.753 0.000,0.000,0.000 "          # PAD-2635


@needs_gcc
def test_a_change_is_saved_beside_the_program_and_a_game_plays_with_it(tmp_path):
    rig = Rig(tmp_path)
    was = rig("game", "lv")
    assert rig(OPEN, CHANGE, SAVE, "show", "game", "lv")[0] == "closed"
    assert "hcap1 = 2" in rig.saved.read_text() and not (tmp_path / "pad_settings.cfg.new").exists()
    now = rig("game", "lv")                                                  # after a restart
    assert now != was
    assert rig(OPEN, "show")[0].endswith("= +2")
    rig(OPEN, CHANGE, "t19000", "t1200")                                     # left alone, it saves by itself
    assert "hcap1 = 3" in rig.saved.read_text()


@needs_gcc
def test_an_empty_file_is_the_builds_own_values(tmp_path):
    """The rig makes the file before the game starts, so a build put on again keeps it."""
    rig = Rig(tmp_path)
    rig.saved.write_text("")
    assert rig(OPEN, "show")[0].endswith("= +1")


@needs_gcc
def test_it_stays_out_of_a_game_and_of_the_games_own_menu(tmp_path):
    rig = Rig(tmp_path)
    assert rig("game", OPEN, "show") == ["closed"]
    assert rig("menu", OPEN, "show", "nomenu", "show") == ["closed", "closed"]
    # the menu comes up over the page: it closes, and what was changed is kept
    assert rig(OPEN, CHANGE, "menu", "show") == ["closed"]
    assert "hcap1 = 2" in rig.saved.read_text()
    # held since before the menu closed: five new seconds
    assert rig("L+", "R+", "menu", "t6000", "nomenu", "t3000", "show", "t2200", "show")[0] == "closed"


@needs_gcc
def test_a_build_with_no_rows_has_no_page(tmp_path):
    rig = Rig(tmp_path, title="")
    assert rig(OPEN, "show", "game", "lv") == ["closed", "lv as written", "coop 0"]
    assert not rig.saved.exists()


@needs_gcc
@pytest.mark.parametrize("label", CGC)
def test_the_page_covers_the_games_dots_and_nothing_else(tmp_path, label):
    rig = Rig(tmp_path, label)
    rig(OPEN, "paint=" + str(tmp_path / "lcd"))
    lcd = (tmp_path / "lcd").read_bytes()
    x, y, pitch, _cell = rig.port["dmd"]
    grey = struct.pack("<H", 0x8410)
    inside = [lcd[(r * 1280 + x) * 2:(r * 1280 + x + 128 * pitch) * 2] for r in range(y, y + 32 * pitch)]
    assert not any(row[i:i + 2] == grey for row in inside for i in range(0, len(row), 2 * pitch))
    assert max(max(row) for row in inside) > 0                               # lit lamps
    assert lcd[:y * 2560] == grey * (y * 1280) and lcd[(y + 32 * pitch) * 2560:] == grey * ((800 - y - 32 * pitch) * 1280)


@needs_gcc
def test_the_page_is_shown_in_a_picture_of_its_own(tmp_path):
    """The games draw into the picture already on the screen, so the page is never painted into theirs."""
    rig = Rig(tmp_path)
    out = rig("frame", OPEN, *["frame"] * 26, SAVE, "show", "frame")
    assert out[0] == "shown 7 part"                                   # closed: the game's
    assert out[1:25] == ["shown 7 part"] * 24                         # 800 rows, 32 a frame
    assert out[25:27] == ["shown 99 whole"] * 2
    assert out[27] == "closed" and out[28].startswith("shown 7")


@needs_gcc
def test_a_screen_with_no_room_leaves_the_page_off(tmp_path):
    rig = Rig(tmp_path)
    assert rig("noroom", OPEN, "frame", "show", "L-", "R-", "t500", OPEN, "show") == ["shown 7 part", "closed", "closed"]


@needs_arm
@pytest.mark.parametrize("label", CGC)
def test_the_library_compiles_for_the_machine(tmp_path, label):
    from pinball_decryptor.plugins.cgc import mods as M
    mk = _mk(label)
    d, port = _folder(tmp_path, label)
    out = tmp_path / "lib"
    mk.write_lib(d, port, str(out))
    r = subprocess.run([M.CROSS_CC, *[f for f in M.CFLAGS if f != "-shared"], "-Wall", "-Wno-unused-function",
                        "-Werror=implicit-function-declaration", "-c", "-o", str(tmp_path / "pad_rules.o"),
                        "-I", str(out / "include"), str(out / "pad_rules.c")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-3000:]
    assert "page.h" not in r.stderr, r.stderr[-3000:]
