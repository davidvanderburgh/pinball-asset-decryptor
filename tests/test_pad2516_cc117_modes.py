"""PAD-2516: custom modes on Cactus Canyon 1.1.7, whose program has no names of its own and keeps no ROM file."""

import os
import re
import struct
import sys

import pytest

from pinball_decryptor.plugins import padrules_modes as RM
from pinball_decryptor.plugins.cgc import mods as MODS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
M = RM.maker("cgm")
MK = M.mk()
START = "#!/bin/sh\ncd /opt/pin || exit 1\nchrt -f 99 ./pin &\n\nsleep 2\nalsactl restore\n"


def _program(change=None):
    """A program laid out as 1.1.7's, holding only the first word of each routine PAD calls."""
    (text, data), build = next(iter(MK.cgcsyms().BUILDS.items()))
    t, d = bytearray(text[1]), bytes(data[1])
    for part in (build, build["modes"]):
        for addr, first in part["functions"].values():
            struct.pack_into("<I", t, addr - text[0], first)
    if change:
        struct.pack_into("<I", t, build["modes"]["functions"][change][0] - text[0], 0)
    names = b"\0.text\0.data\0.shstrtab\0"
    off_t, off_d = 52, 52 + len(t)
    off_n = off_d + len(d)
    head = b"\x7fELF\x01\x01\x01" + bytes(9) + struct.pack(
        "<HHIIIIIHHHHHH", 2, 40, 1, text[0], 0, off_n + len(names), 0x5000400, 52, 32, 0, 40, 4, 3)
    sec = b"".join(struct.pack("<10I", *s) for s in (
        (0,) * 10, (1, 1, 6, text[0], off_t, len(t), 0, 0, 4, 0), (7, 1, 3, data[0], off_d, len(d), 0, 0, 4, 0),
        (13, 3, 0, 0, off_n, len(names), 0, 0, 1, 0)))
    return head + bytes(t) + d + names + sec


@pytest.fixture
def project(tmp_path):
    d = tmp_path / "cc117"
    (d / "ccdata").mkdir(parents=True)
    (d / "pin").write_bytes(_program())
    (d / "service.sh").write_text(START, newline="\n")
    return d


def test_the_build_is_told_from_the_program(project, tmp_path):
    assert MK.label_for_extract(str(project)) == "CC117"
    (project / "pin").write_bytes(_program(change="z5_sw_get"))
    assert MK.label_for_extract(str(project)) != "CC117"


def test_the_rig_checks_the_build_the_same_way(project):
    main = MK.cgcsyms().main
    assert main(["--is", "1.1.7", str(project / "pin")]) == 0
    assert main(["--is", "1.1.3", str(project / "pin")]) == 1
    (project / "pin").write_bytes(b"\x7fELF not a real program")
    assert main(["--is", "1.1.7", str(project / "pin")]) == 1


def test_the_ports_of_the_two_versions_are_not_mixed_up(project):
    before = (project / "service.sh").read_bytes()
    with pytest.raises(MK.Refused):
        MK.refresh(str(project), os.path.join(MK.EXAMPLES, "CC") if hasattr(MK, "EXAMPLES") else
                   os.path.join(ROOT, "tools", "cgc_emu", "modes", "examples", "CC"), MK.load_port("CC"))
    assert (project / "service.sh").read_bytes() == before


def test_modes_go_in_and_come_out_again(project):
    port = MK.load_port("CC117")
    assert port["build"] == "1.1.7" and not port["rom"]
    MK.refresh(str(project), os.path.join(ROOT, "tools", "cgc_emu", "modes", "examples", "CC117"), port)
    lines = (project / "service.sh").read_text().splitlines()
    at = next(i for i, x in enumerate(lines) if "pad_rules.so" in x)
    assert lines[at + 1] == "chrt -f 99 ./pin &" and "$PWD/pad_rules.so" in lines[at]
    head = (project / "pad_mods" / "pad_rules.so" / "include" / "cgr_title.h").read_text(encoding="utf-8")
    assert "CGR_FIXED" in head and "0x96aa0" in head.lower()
    MK.refresh(str(project), None, None)
    assert (project / "service.sh").read_text() == START
    assert not (project / "pad_mods" / "pad_rules.so").exists()


def test_the_older_version_keeps_reading_names_from_the_program():
    assert "CGR_FIXED" not in MK.title_h(MK.load_port("CC"))


def test_both_versions_offer_the_same_parts_but_the_add_on_saloon_kit():
    old, new = MK.load_port("CC"), MK.load_port("CC117")
    assert new["coil_ids"] == old["coil_ids"] and new["lamp_ids"] == old["lamp_ids"]
    # the numbers the add-on took over are the only switches that differ
    odd = {k for k in set(old["switch_ids"].items()) ^ set(new["switch_ids"].items())}
    assert {n for _k, n in odd} <= {11, 12, 23}


def test_the_try_it_folder_names_the_build(tmp_path):
    MODS.write_try(str(tmp_path), "pad_rules.so", ["pad_rules.c"], ["include"], "", "1.1.7")
    assert (tmp_path / "program.txt").read_text().strip() == "1.1.7"
    assert (tmp_path / "rom.txt").read_text().strip() == ""


# --- what a real Write of this card turned up, on every Chicago Gaming title ---

def _pipe(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.cgc import pipeline as P
    said = []

    class Ex:
        def to_exec_path(self, p):
            return p.replace("\\", "/")

        def run(self, cmd, timeout=0):
            said.append(cmd)
            if cmd.startswith(MODS.CROSS_CC):
                open(re.search(r"-o (\S+)", cmd).group(1).strip("'"), "wb").write(b"so")
            return "99999"
    p = P.WritePipeline("a.img", str(tmp_path), "b.img", *[lambda *a: None] * 4)
    p.executor = Ex()
    monkeypatch.setattr(p, "_dump_card_lib", lambda ex, name, dirs, host: os.path.join(host, name))
    return P, p, said


def test_write_gives_the_compiler_the_modes_own_headers(tmp_path, monkeypatch):
    lib = tmp_path / "pad_mods" / "pad_rules.so"
    (lib / "include").mkdir(parents=True)
    (lib / "pad_rules.c").write_text('#include "cgr_title.h"\n')
    _P, p, said = _pipe(tmp_path, monkeypatch)
    out = str(tmp_path / "build" / "pad_rules.so")
    p._build_mods("inner", MODS.mod_sources(str(tmp_path)), {"pad_rules.so": out}, str(tmp_path))
    cc = [c for c in said if c.startswith(MODS.CROSS_CC + " ")][0]
    assert "pad_rules.so/include" in cc.replace("'", "")


def test_a_first_write_with_a_mod_does_not_trip_on_the_library_it_has_yet_to_build(tmp_path, monkeypatch):
    P, p, _said = _pipe(tmp_path, monkeypatch)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(p, "_exec_to_host", lambda s: str(tmp_path))
    host, _drop = p._edit_folder({"pad_rules.so": str(tmp_path / "build" / "not_there.so")})
    assert host == str(tmp_path)


def test_the_rig_loads_a_written_cards_own_modes():
    """Emulate plays the card as it is: custom modes lie beside the program, video modes in pad_mods/."""
    with open(os.path.join(ROOT, "tools", "cgc_emu", "run_game.sh"), encoding="utf-8") as f:
        pattern = re.search(r"grep -oE '([^']+)' \| sort -u", f.read()).group(1)
    line = 'export LD_PRELOAD="${LD_PRELOAD:+$LD_PRELOAD }$PWD/pad_rules.so"'
    assert [m.group(0) for m in re.finditer(pattern, line)] == ["pad_rules.so"]
    line = "export LD_PRELOAD=$HOME_PATH/pad_mods/pad_video_modes.so"
    assert [m.group(0) for m in re.finditer(pattern, line)] == ["pad_mods/pad_video_modes.so"]
