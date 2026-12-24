"""PAD-2432: Lyman Sheats' Cactus Canyon 1.1.7, as CGC hands it out.

``Lyman_Sheats_1.1.7.img`` was not recognised by name, and renamed it failed
with "isn't a CGC installer card or a CGC game card".  It is an installer from
a new build system: one ext4 partition, the payload in /opt/pinstall, the game
in /opt/pin with no 1998 ROMs, and a stripped game program in ARM code.  The
picture index, the end-of-game music change and the emulator rig all relied on
one of the things that changed.
"""

import importlib.util
import re
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from pinball_decryptor.plugins.cgc import cc_art, cc_usb_audio as U
from pinball_decryptor.plugins.cgc import formats as F
from pinball_decryptor.plugins.cgc import pipeline as P
from pinball_decryptor.plugins.cgc.games import GAME_DB, asset_subtrees

from tests.test_pad2220_cgc_direct_card import _card

RIG = Path(__file__).resolve().parent.parent / "tools" / "cgc_emu"
CC = GAME_DB["cactus_canyon"]


def _load(name):
    spec = importlib.util.spec_from_file_location("p2432_" + name,
                                                  RIG / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- finding the game --------------------------------------------------------

@pytest.mark.parametrize("name", ["Lyman_Sheats_1.1.7.img",
                                  "Lyman Sheats 1.1.7.img",
                                  "Cactus_Canyon_1.1.7.img"])
def test_cgcs_own_file_name_is_cactus_canyon(name, tmp_path, monkeypatch):
    img, _ = _card(tmp_path, monkeypatch, [["/x"]], name=name)
    assert F.detect_game(str(img)) == "cactus_canyon"


def test_the_one_partition_installer_is_an_installer(tmp_path, monkeypatch):
    img, starts = _card(tmp_path, monkeypatch, [
        ["/opt/pinstall/emmc.img", "/opt/pinstall/pinstall", "/etc/fstab"]],
        name="Lyman_Sheats_1.1.7.img")
    lay = P._card_layout(str(img), "cactus_canyon")
    assert lay["kind"] == "installer"
    assert lay["emmc_path"] == "/opt/pinstall/emmc.img"
    assert lay["part"]["start_lba"] == starts[0]
    assert P._part_name(lay) == "P2"


def test_a_card_that_boots_the_new_build_directly(tmp_path, monkeypatch):
    img, _ = _card(tmp_path, monkeypatch,
                   [["/opt/pin/ccdata/usb.so", "/opt/pin/pin"]])
    lay = P._card_layout(str(img), "cactus_canyon")
    assert lay["kind"] == "direct"
    assert lay["game_path"] == "/opt/pin/ccdata"


class _Exec:
    def __init__(self, has):
        self.has, self.calls = has, 0

    def run(self, cmd, timeout=None):
        self.calls += 1
        return "Inode: 77   Type: directory" if self.has and self.has in cmd \
            else "stat: File not found by ext2_lookup"


@pytest.mark.parametrize("root", ["/home/debian/pin", "/opt/pin"])
def test_the_game_folder_is_the_one_the_partition_has(root):
    assert P._game_root(_Exec(root), "/x/p2.img", CC, "Inner image") == root


def test_no_game_folder_names_both_places():
    with pytest.raises(P.PipelineError) as ei:
        P._game_root(_Exec(None), "/x/p2.img", CC, "Inner image")
    assert "/home/debian/pin or /opt/pin" in str(ei.value)


def test_the_other_titles_look_nothing_up():
    ex = _Exec(None)
    info = GAME_DB["pulp_fiction"]
    assert P._game_root(ex, "/x", info, "Inner image") == asset_subtrees(info)[0]
    assert ex.calls == 0


# --- the picture index of a stripped program ---------------------------------

def _entries(n, tag):
    return b"".join(
        struct.pack("<32s7I", b"%s_%04d" % (tag, i), 128, 32, 0, 0, 0, 0, 0)
        for i in range(n))


def test_the_picture_index_is_found_by_its_shape():
    data = b"\xff" * 400 + _entries(40, b"font") + b"\xff" * 120
    at = len(data)
    data += _entries(300, b"pic") + b"\xff" * 200
    assert cc_art._scan_cc_art(data) == at


def test_two_long_runs_are_not_guessed_between():
    data = _entries(300, b"a") + b"\xff" * 120 + _entries(250, b"b")
    assert cc_art._scan_cc_art(data) is None
    assert cc_art._scan_cc_art(_entries(60, b"a")) is None


# --- the end-of-game music in ARM code ---------------------------------------

def _arm_pin(copies=1):
    word = {None: 0xEB001234, "b": 0xEA000040, "music": 0xE1A00001}
    code = b"".join(struct.pack("<I", word.get(w, w)) for w in U._GAME_OVER_ARM)
    return b"\0" * 64 + (code + b"\0" * 32) * copies


def test_the_arm_end_of_game_change_goes_on_and_off(tmp_path):
    pin = tmp_path / "pin"
    stock = _arm_pin()
    pin.write_bytes(stock)
    assert U.game_over_patch_state(stock) == "stock"
    assert U.set_game_over_music(str(pin), True)
    new = pin.read_bytes()
    assert U.game_over_patch_state(new) == "patched"
    at = 64 + U._GAME_OVER_ARM_IMM
    assert struct.unpack_from("<I", new, at)[0] == 0xE3A00000 | U.GAME_OVER_CMD
    assert new[:at] + new[at + 4:] == stock[:at] + stock[at + 4:]
    assert not U.set_game_over_music(str(pin), True)
    assert U.set_game_over_music(str(pin), False)
    assert pin.read_bytes() == stock


def test_the_arm_routine_twice_over_is_left_alone():
    assert U.game_over_patch_state(_arm_pin(2)) == ""


# --- the emulator rig --------------------------------------------------------

def _elf(text_at, text, data_at, data, sizes=None):
    """A small ARM program: .text and .data, both loaded, no symbols."""
    names = b"\0.text\0.data\0.shstrtab\0"
    t_off = 0x34 + 2 * 32
    d_off = t_off + len(text)
    s_off = d_off + len(data)
    sh = s_off + len(names) + (-(s_off + len(names)) % 4)
    tsz, dsz = sizes or (len(text), len(data))
    out = b"\x7fELF\x01\x01\x01".ljust(16, b"\0")
    out += struct.pack("<HHIIIIIHHHHHH", 2, 40, 1, text_at, 0x34, sh,
                       0x5000400, 52, 32, 2, 40, 4, 3)
    out += struct.pack("<8I", 1, t_off, text_at, text_at, len(text), len(text), 5, 4)
    out += struct.pack("<8I", 1, d_off, data_at, data_at, len(data), len(data), 6, 4)
    out += text + data + names
    out += bytes(sh - len(out)) + bytes(40)
    out += struct.pack("<10I", 1, 1, 6, text_at, t_off, tsz, 0, 0, 4, 0)
    out += struct.pack("<10I", 7, 1, 3, data_at, d_off, dsz, 0, 0, 4, 0)
    out += struct.pack("<10I", 13, 3, 0, 0, s_off, len(names), 0, 0, 1, 0)
    return out


def test_a_known_stripped_build_gets_its_names(tmp_path, monkeypatch):
    m = _load("cgcsyms")
    text = struct.pack("<4I", 1, 2, 0xE92D4070, 3)
    build = {"functions": {"z5_main": (0x10008, 0xE92D4070)},
             "objects": {"g_z5io": (0x20000, 8)}}
    monkeypatch.setattr(m, "BUILDS", {((0x10000, 16), (0x20000, 8)): build})
    prog = tmp_path / "pin"
    before = _elf(0x10000, text, 0x20000, bytes(8))
    prog.write_bytes(before)
    assert m.main([str(prog)]) == 0
    after = prog.read_bytes()
    assert after[0x34:len(before) - 160] == before[0x34:-160]
    secs = m.sections(after)
    assert [n for n, _h in secs[:4]] == ["", ".text", ".data", ".shstrtab"]
    tab, strs = secs[4][1], secs[5][1]
    assert tab[6] == 5                              # its strings are the next one
    got = {}
    for at in range(tab[4] + 16, tab[4] + tab[5], 16):
        n, addr, size, info = struct.unpack_from("<IIIB", after, at)
        s = strs[4] + n
        got[after[s:after.index(b"\0", s)].decode()] = (addr, size, info)
    assert got == {"z5_main": (0x10008, 0, 0x12), "g_z5io": (0x20000, 8, 0x11)}
    assert m.main([str(prog)]) == 0                 # a second run changes nothing
    assert prog.read_bytes() == after


def test_an_unknown_or_different_build_is_refused(tmp_path, monkeypatch):
    m = _load("cgcsyms")
    prog = tmp_path / "pin"
    prog.write_bytes(_elf(0x10000, bytes(16), 0x20000, bytes(8)))
    before = prog.read_bytes()
    assert m.main([str(prog)]) == 1
    # the right sections, another program inside them
    monkeypatch.setattr(m, "BUILDS", {((0x10000, 16), (0x20000, 8)): {
        "functions": {"z5_main": (0x10008, 0xE92D4070)}, "objects": {}}})
    assert m.main([str(prog)]) == 1
    assert prog.read_bytes() == before


def test_switch_and_coil_names_come_out_of_the_program():
    m = _load("cgcroms")
    switches = ["INVALID SWITCH", "LEFT COIN SLOT", "CENTER COIN SLOT",
                "RIGHT COIN SLOT", "4TH COIN OPTION", "ESCAPE", "DOWN", "UP",
                "ENTER"] + ["SWITCH %d" % i for i in range(9, 90)]
    coils = ["INVALID COIL", "AUTO PLUNGER", "TROUGH EJECT"] \
        + ["COIL %d" % i for i in range(3, 50)]
    text, ptrs = b"\0" * 4, b""
    for run in (switches, coils):
        for n in run:
            ptrs += struct.pack("<I", 0x10000 + len(text))
            text += n.encode() + b"\0"
        ptrs += bytes(4)
    text += bytes(-len(text) % 4)
    runs = m.program_tables(_elf(0x10000, text, 0x40000, ptrs))
    flat = [n for _at, r in runs for n in r]
    for n in switches[1:] + coils[1:]:
        assert n in flat
    assert not any("TROUGH EJECT" in r and "ENTER" in r for _at, r in runs)


def test_prepare_takes_both_cards_and_names_the_program():
    sh = (RIG / "prepare.sh").read_text(encoding="utf-8")
    for want in ("opt/pinstall/emmc.img", "home/debian opt", "cgcsyms.py",
                 "libgcc_s.so.1"):
        assert want in sh


def test_the_built_shim_has_the_page_flip_and_loads_on_every_title():
    so = (RIG / "cgcshim.so").read_bytes()
    assert b"\0drmModePageFlip\0" in so and b"\0drmHandleEvent\0" in so
    # Medieval Madness, Attack From Mars and Monster Bash have glibc 2.13
    vers = {tuple(int(x) for x in v.split(b"."))
            for v in re.findall(rb"\0GLIBC_([0-9.]+)", so)}
    assert vers and max(vers) <= (2, 13)


def test_cgcsyms_runs_as_a_script(tmp_path):
    r = subprocess.run([sys.executable, str(RIG / "cgcsyms.py")],
                       capture_output=True, text=True)
    assert r.returncode == 2 and "symbol table" in r.stderr
