"""PAD-2371: the Start Menu tab on Spike 3: the 64-bit runtime gets the menu laid out and its countdown, the tab, the
Write tab and the build log say what a game's port leaves out, and the attract preview plays for the other makers."""
import glob
import json
import os
import shutil
import struct
import subprocess

import pytest

from pinball_decryptor.plugins.stern import service_menu as SvM
from pinball_decryptor.plugins.stern import spike3_menu, spike3_modes
from pinball_decryptor.plugins.stern import start_menu as SMn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
PORTS = os.path.join(SDK, "ports", "spike3")
RUNTIME = os.path.join(SDK, "pad_mode_runtime.c")


def _port(name):
    with open(os.path.join(PORTS, name + ".port"), encoding="utf-8") as f:
        return f.read()


def _project(folder, sidecar=None):
    os.makedirs(str(folder), exist_ok=True)
    with open(os.path.join(str(folder), ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(sidecar or {}, f)
    return str(folder)


# ---- what each port can carry ----------------------------------------------------------------------------------

@pytest.mark.parametrize("name, menu, countdown, modes", [
    ("pokemon_le-0.87", True, True, True), ("pokemon_pro-0.88", True, True, True),
    ("fallout_le-0.83", True, True, True), ("star_wars_2025_le-0.98", True, True, True),
    ("star_wars_2025_pro-0.98", True, True, True), ("transformers_mtmte_le-1.00", True, True, True),
    ("ac_dc_remastered-0.87", True, True, True), ("star_wars_elg-1.10", False, True, True),
    ("walking_dead_remastered_le-0.95", False, True, True),
    ("star_wars_2025_pro-0.84", False, False, True), ("transformers_mtmte_le-0.96", False, False, True)])
def test_what_each_port_can_carry(name, menu, countdown, modes):
    assert SMn.port_can(_port(name)) == {"menu": menu, "countdown": countdown, "modes": modes}


def test_no_port_can_carry_nothing():
    assert SMn.port_can("") == SMn.port_can(None) == {"menu": False, "countdown": False, "modes": False}


def test_a_port_has_all_of_the_countdown_or_none_of_it():
    for path in glob.glob(os.path.join(PORTS, "*.port")):
        text = _port(os.path.basename(path)[:-5])
        have = [s for s in SMn.PORT_SITES if "\nsite  %s " % s in text or "\nsite %s " % s in text]
        assert len(have) in (0, len(SMn.PORT_SITES)), path
        assert ("start_menu_secs_at" in text) == bool(have), path


# ---- the lines that say what is left out -----------------------------------------------------------------------

def _spike3(monkeypatch, on=(), changed=False):
    from pinball_decryptor.plugins.stern import accessibility, coop_play, engine
    monkeypatch.setattr(coop_play, "project_title", lambda p: object())
    monkeypatch.setattr(accessibility, "is_spike3", lambda prof: True)
    monkeypatch.setattr(SvM, "on_keys", lambda p: set(on))
    monkeypatch.setattr(engine, "_own_menu_changed", lambda p: changed)


def test_left_out_says_only_what_was_asked_for(monkeypatch, tmp_path):
    p, elg = _project(tmp_path), _port("star_wars_elg-1.10")
    _spike3(monkeypatch)
    assert SMn.left_out(p, elg) == []
    assert SMn.left_out(p, elg, every=True) == [SMn.MENU_LEFT]
    _spike3(monkeypatch, on=[SMn.COUNT_KEY], changed=True)
    assert SMn.left_out(p, elg) == [SMn.MENU_LEFT]                     # its countdown goes on
    assert SMn.left_out(p, "") == [SMn.MENU_LEFT, SMn.COUNT_LEFT]
    assert SMn.left_out(p, _port("pokemon_le-0.87"), every=True) == []


def test_left_out_says_when_the_modes_cannot_start(monkeypatch, tmp_path):
    _spike3(monkeypatch, on=[SvM.MSEL_KEY])
    p = _project(tmp_path)
    no_modes = "\n".join(ln for ln in _port("fallout_le-0.83").splitlines() if not ln.startswith("rule "))
    assert SMn.left_out(p, no_modes) == [SMn.MODES_LEFT]
    assert SMn.left_out(p, _port("fallout_le-0.83")) == []
    assert SMn.left_out(p, _port("pokemon_le-0.87")) == []


def test_left_out_is_quiet_with_no_spike3_card(monkeypatch, tmp_path):
    from pinball_decryptor.plugins.stern import accessibility, coop_play
    _spike3(monkeypatch, changed=True)
    monkeypatch.setattr(accessibility, "is_spike3", lambda prof: False)
    assert SMn.left_out(str(tmp_path), "", every=True) == []
    monkeypatch.setattr(coop_play, "project_title", lambda p: None)
    assert SMn.left_out(str(tmp_path), "", every=True) == []


# ---- the operator menu rows ------------------------------------------------------------------------------------

def test_the_rows_ride_when_ticked(monkeypatch, tmp_path):
    p = _project(tmp_path)
    monkeypatch.setattr(SvM, "on_keys", lambda _p: {SMn.COUNT_KEY, SMn.MENUS_KEY})
    rows = {r[0]: r for r in spike3_menu.start_rows(p)}
    assert set(rows) == {SMn.COUNT_KEY, SMn.MENUS_KEY}
    assert rows[SMn.COUNT_KEY][3]["low"] == SMn.COUNT_MIN and rows[SMn.MENUS_KEY][3]["onoff"]
    monkeypatch.setattr(spike3_menu, "_port_text", lambda *_a: _port("star_wars_elg-1.10"))
    assert [r[0] for r in spike3_menu.start_rows(p, b"x")] == [SMn.COUNT_KEY]   # no menu of PAD's to switch off there
    monkeypatch.setattr(spike3_menu, "_port_text", lambda *_a: "")
    assert spike3_menu.start_rows(p, b"x") == []
    monkeypatch.setattr(SvM, "on_keys", lambda _p: set())
    assert spike3_menu.start_rows(p) == []


def test_each_row_says_why_and_what_it_does():
    for key in SMn.ROW_KEYS:
        assert "%s" in spike3_menu._LEFT[key] and key in spike3_menu._DOES


# ---- the two files of the card ---------------------------------------------------------------------------------

def _due(p, port, practice=None, rows=None):
    said = []
    return spike3_modes._start_menu_due(p, _port(port), practice, rows, False,
                                        lambda m, l="info": said.append(m)), said


def test_a_start_menu_alone_is_written(monkeypatch, tmp_path):
    p = _project(tmp_path)
    _spike3(monkeypatch, changed=True)
    assert _due(p, "pokemon_le-0.87") == (True, [])
    due, said = _due(p, "star_wars_elg-1.10")
    assert not due and len(said) == 1 and SMn.MENU_LEFT in said[0]
    _spike3(monkeypatch)
    assert _due(p, "pokemon_le-0.87") == (False, [])
    assert _due(p, "star_wars_elg-1.10", rows={SMn.COUNT_KEY: 0x100})[0]


def test_startmenu_cfg_goes_on_with_its_rows(monkeypatch, tmp_path):
    p = _project(tmp_path / "p")
    port = os.path.join(PORTS, "star_wars_elg-1.10.port")
    msel, start = spike3_modes._start_menu_files(p, str(tmp_path / "w"), {}, {SMn.COUNT_KEY: 0x1234}, port, b"",
                                                 True, False, lambda *a: None)
    assert msel == ""
    text = open(start, encoding="utf-8").read()
    assert "count_row 0x00001234" in text.replace("\t", " ") and "only" in text.split()


# ---- the runtime -----------------------------------------------------------------------------------------------

def _lift(src, signature):
    at = src.index(signature)
    return src[at:src.index("\n}\n", at) + 3]


def test_the_runtime_on_both_programs(tmp_path):
    cc = shutil.which("gcc") or shutil.which("cc")
    if not cc:
        pytest.skip("no C compiler here")
    src = open(RUNTIME, encoding="utf-8").read()
    c = tmp_path / "t.c"
    c.write_text("""#include <stdio.h>
#include <string.h>
static const char *CFG;
static const char *MSEL_CFGS[] = { "x" };
static int str_starts(const char *s, const char *p) { return !strncmp(s, p, strlen(p)); }
static long pm_read_file(const char *path, char *b, unsigned long n)
{ (void)path; if (!CFG) return -1; strncpy(b, CFG, n); return (long)strlen(CFG); }
""" + _lift(src, "static unsigned smc_word_of(") + _lift(src, "static int msel_wanted(void)") + """
int main(void)
{
    static const char *t[] = { "left 1\\nmode\\trule 1\\tA\\n", "left 1\\ntakeover\\n", "coopgame 2\\n",
                               "left 1\\nsave_adj 4\\n", 0 };
    unsigned i;
    printf("%08x %08x %08x", smc_word_of(0xd2800120u, 20, 1), smc_word_of(0xd2800120u, 300, 1),
           smc_word_of(0xe3a03009u, 20, 0));
    for (i = 0; i < 5; i++) { CFG = t[i]; printf(" %d", msel_wanted()); }
    return 0;
}
""", encoding="utf-8")
    exe = str(tmp_path / "t.exe")
    subprocess.run([cc, "-o", exe, str(c)], check=True, capture_output=True)
    out = subprocess.run([exe], check=True, capture_output=True, text=True).stdout.split()
    assert out[:3] == ["d2800260", "d2802560", "e3a03013"]              # movz x0, #19; #299; mov r3, #19
    assert out[3:] == ["1", "1", "1", "0", "0"]


# ---- the finder that made the port lines -----------------------------------------------------------------------

def _finder(monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(ROOT, "tools", "spike3_emu"))
    import s3menu
    return s3menu


BASE, OPEN, MENU = 0x400000, 0x100, 0x2000


def _elf(words):
    code = bytearray(0x4000)
    for at, w in words.items():
        struct.pack_into("<I", code, at, w & 0xFFFFFFFF)
    head = bytearray(0x1000)
    head[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<Q", head, 32, 64)
    struct.pack_into("<H", head, 56, 1)
    struct.pack_into("<IIQQQQQQ", head, 64, 1, 5, 0x1000, BASE, BASE, len(code), len(code), 0x1000)
    return bytes(head + code)


def _bl(at, to):
    return 0x94000000 | ((to - at) >> 2 & 0x3FFFFFF)


def _menu_program(s3):
    """A start menu of the shape the Spike 3 games have: its two `movz x1, #9`, and a loop that reads the buttons."""
    words = {}
    for put in (OPEN, OPEN + s3.APART):
        words[put], words[put + 4] = 0xD2800121, 0xF9005801             # movz x1, #9; str x1, [x0, #0xb0]
    words[MENU] = 0xD10803FF                                            # sub sp, sp, #0x200
    words[MENU + 8] = 0x910203E0                                        # add x0, sp, #0x80
    words[MENU + 12] = _bl(MENU + 12, OPEN)
    head = MENU + 0x40
    words[head] = 0xF94003E0 | 4 << 10                                  # ldr x0, [sp, #0x20]
    words[head + 4] = _bl(head + 4, 0x3000)
    words[head + 8] = 0x37380000 | 0x10 << 5 | 20                       # tbnz w20, #7
    words[head + 12] = 0x36080000 | 0x10 << 5 | 20                      # tbz w20, #1
    words[head + 16] = _bl(head + 16, OPEN + s3.APART)
    words[head + 20] = 0x14000000 | (-5 & 0x3FFFFFF)                    # b head
    return _elf(words), head


def test_the_finder_reads_the_menu(monkeypatch):
    s3 = _finder(monkeypatch)
    data, head = _menu_program(s3)
    prog = s3.Program(data)
    got = s3.find(prog)
    assert got == {"open": BASE + MENU, "count": BASE + OPEN, "count_press": BASE + OPEN + s3.APART,
                   "secs_at": 0x80 + 0xB0, "head": BASE + head, "buttons": 20}
    text = "\n".join(s3.lines(prog, got))
    assert all(s in text for s in SMn.PORT_SITES) and "0xd2800121" in text
    assert s3.find(s3.Program(_elf({0: 0xD503201F}))) is None
    with pytest.raises(ValueError):
        s3.Program(b"\x7fELF\x01" + bytes(100))


def test_the_finder_writes_the_same_port_twice(monkeypatch):
    s3 = _finder(monkeypatch)
    data, head = _menu_program(s3)
    prog = s3.Program(data)
    got = s3.find(prog)
    old = "name x\nsite challenge_menu_frame 0x00000010 0x1 0x2\nsite comp_menu_frame 0x00000010 0x1 0x2\n"
    once = s3.port_text(old, prog, got)
    assert "site challenge_menu_frame 0x%08x " % (BASE + head) in once and "start_menu_open" in once
    assert s3.port_text(once, prog, got) == once


# ---- the attract preview of the other makers -------------------------------------------------------------------

def _item(kind, file="", text="", seconds=0, problem=""):
    return {"kind": kind, "file": file, "text": text, "seconds": seconds, "problem": problem}


def _maker(tmp_path, items, every=45):
    from pinball_decryptor.plugins.jjp import maker_attract_play as MP
    folder, out = tmp_path / "modes", tmp_path / "out"
    folder.mkdir()
    out.mkdir()
    pv = MP.Preview(str(folder), str(out))
    pv.take({"items": items, "every": every})
    return pv, folder, MP


def test_a_makers_attract_plays_through(monkeypatch, tmp_path):
    from PIL import Image
    pv, folder, MP = _maker(tmp_path, [
        _item("picture", "a.png", seconds=5), _item("text", text="HELLO\nTHERE", seconds=4),
        _item("clip", "c.mp4", seconds=30), _item("clip", "gone.mp4", seconds=7),
        _item("picture", "bad.png", seconds=5, problem="not a picture")])
    Image.new("RGB", (640, 200), "red").save(str(folder / "a.png"))
    (folder / "c.mp4").write_bytes(b"x")
    monkeypatch.setattr(MP, "_length", lambda p: 12.0)
    steps = pv.steps()
    assert [(s["key"], s["kind"], s["seconds"]) for s in steps] == [
        ("a0", "slide", 4.0), ("i0", "own", 5.0), ("i1", "own", 4.0), ("i2", "film", 12.0), ("i3", "own", 7.0)]
    assert steps[0]["real"] == 45 and steps[3]["films"] == [["c.mp4"]]
    assert pv.rounds()
    for key in ("a0", "i0", "i1"):
        with Image.open(pv.picture(key)) as im:
            assert im.size == MP.SHOWN
    assert pv.picture("i3") == pv.picture("i9") == ""
    assert pv.clip("c.mp4") == str(folder / "c.mp4")
    assert not pv.clip("gone.mp4") and not pv.clip("../../secret.mp4")


def test_a_makers_attract_with_nothing_has_no_preview(tmp_path):
    pv, _folder, _MP = _maker(tmp_path, [_item("text", text="X", problem="too long")])
    assert pv.steps() == [] and pv.rounds() == []


# ---- the pages -------------------------------------------------------------------------------------------------

def _src(*parts):
    return open(os.path.join(ROOT, "pinball_decryptor", *parts), encoding="utf-8").read()


def test_the_pages_say_what_is_left_out():
    assert "left_out" in _src("webui", "tabs", "attractmenu.py")
    assert "left_out" in _src("webui", "static", "js", "tabs", "attractmenu.js")
    assert "SMn.left_out(assets)" in _src("webui", "tabs", "write.py")
    for line in (SMn.MENU_LEFT, SMn.COUNT_LEFT, SMn.MODES_LEFT):
        assert "left out" in line or "can't" in line
