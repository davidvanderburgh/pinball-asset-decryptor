"""PAD-2384: custom modes on Cactus Canyon.

Its game program ``pin`` is not a ROM in an emulator, so it has a rules host of its own (plugins/cgc/padrules_z5.c)
and a port read from the program's own tables.  How it plays was proven on the emulator; this covers the port, what
the check allows there, the files a Write puts in the project, and the versions it refuses."""

import os
import shutil
import types

import pytest

from pinball_decryptor.plugins import padrules_modes as RM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES = os.path.join(ROOT, "tools", "cgc_emu", "modes", "examples", "CC")
CGC = os.path.join(ROOT, "pinball_decryptor", "plugins", "cgc")
M = RM.maker("cgm")
MK = M.mk()
START = "HOME_PATH=/home/debian/pin/\nBIN_NAME=./pin\nnice -n -20 $BIN_NAME &\n"


def _read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def port():
    p = dict(MK.load_port("CC"))
    p.pop("rom_sha256", None)                       # the fake project's ROM is not the real one
    return p


@pytest.fixture
def project(tmp_path):
    d = tmp_path / "cc"
    (d / "ccdata" / "rom").mkdir(parents=True)
    (d / "ccdata" / "rom" / "cc_g11.1_3").write_bytes(b"not the real rom")
    (d / "pin").write_bytes(b"\x7fELF not a real program")
    (d / "service.sh").write_text(START, newline="\n")
    return d


@pytest.fixture
def right_program(monkeypatch):
    monkeypatch.setattr(MK, "_z5_program", lambda path: types.SimpleNamespace(syms={}))


def _mode(tmp_path, text):
    d = tmp_path / "modes"
    shutil.copytree(EXAMPLES, d)
    (d / "mine.mode").write_text("name = Mine\ntitle = MINE\nstart = r_ramp_make\nstart_count = 1\n"
                                 "shots = l_ramp_make\npoints = 1000\nseconds = 10\n" + text)
    return str(d)


# ---------------------------------------------------------------------------- the port
def test_cactus_canyon_is_a_title_of_the_tab(project):
    assert "CC" in [t["label"] for t in M.titles()]
    assert M.label_for_extract(str(project)) == "CC"


def test_the_port_uses_the_games_own_names_and_wpc_switch_numbers(port):
    assert MK.is_z5(port) and port["title"] == "Cactus Canyon" and port["program"] == "pin"
    sw = port["switch_ids"]
    assert (sw["r_return"], sw["l_return"], sw["r_ramp_make"], sw["c_ramp_make"]) == (17, 26, 65, 84)
    assert all(11 <= n <= 88 and 1 <= n % 10 <= 8 for n in sw.values())
    assert {"l_ramp_combo", "r_ramp_combo", "c_ramp_combo"} <= set(port["lamp_ids"])
    assert port["sound_ids"]["sound_259"] == 259


def test_a_mode_can_only_reach_coils_the_host_drives(port):
    assert port["coil_ids"] and all(1 <= n <= MK.Z5_SOLENOIDS for n in port["coil_ids"].values())


def test_the_williams_remakes_keep_their_own_host():
    for label in ("MB", "MM", "AFM"):
        p = MK.load_port(label)
        assert not MK.is_z5(p)
        assert MK.runtime_files(p)[1].endswith("padrules_cgc.c") and MK.launch_script(p) == "launch.sh"


# ---------------------------------------------------------------------------- the check
def test_the_starters_pass_the_check(port):
    modes, problems = MK.check(EXAMPLES, port)
    assert problems == [] and len(modes) == 2


def test_a_mode_can_start_with_the_ball_here(port, tmp_path):
    assert "start_on" not in MK.keys_not_here(port)
    assert "start_on" in MK.keys_not_here(MK.load_port("MB"))
    assert MK.check(_mode(tmp_path, "start_on = ball_start\n"), port)[1] == []


@pytest.mark.parametrize("line", ["ball_save = 10\n", "panel = on\n"])
def test_what_the_game_cannot_do_is_refused(port, tmp_path, line):
    assert MK.check(_mode(tmp_path, line), port)[1]


# ---------------------------------------------------------------------------- the project's files
def test_a_write_puts_the_z5_host_and_its_start_line_in(project, port, right_program):
    assert MK.refresh(str(project), EXAMPLES, port)
    gen = project / "pad_mods" / "pad_rules.so"
    assert "z5_lamp_override" in (gen / "pad_rules.c").read_text(encoding="utf-8")
    assert '"pin"' in (gen / "include" / "cgr_title.h").read_text(encoding="utf-8")
    text = (project / "service.sh").read_text()
    assert text.index("pad_rules.so") < text.index("nice -n -20")          # loaded before the game starts
    assert not (project / "launch.sh").exists()


def test_taking_the_modes_out_leaves_the_start_script_as_it_was(project, port, right_program):
    MK.refresh(str(project), EXAMPLES, port)
    MK.refresh(str(project), None, None)
    assert (project / "service.sh").read_bytes() == START.encode()
    assert not (project / "pad_mods" / "pad_rules.so").exists()


def test_another_version_is_refused_and_nothing_is_written(project, port, monkeypatch):
    stripped = types.SimpleNamespace(_Elf=lambda *a, **k: types.SimpleNamespace(syms={}))      # 1.1.7 has no names
    monkeypatch.setattr(MK, "s1elf", lambda: stripped)
    with pytest.raises(MK.Refused, match="1.1.3"):
        MK.refresh(str(project), EXAMPLES, port)
    assert not (project / "pad_mods").exists() and (project / "service.sh").read_text() == START


def test_a_program_that_cannot_be_read_is_refused(project, port):
    with pytest.raises(MK.Refused, match="no Cactus Canyon game program"):
        MK.refresh(str(project), EXAMPLES, port)


# ---------------------------------------------------------------------------- custom modes beside a video mode
def test_the_rules_wait_while_a_video_mode_plays():
    host, video = _read(CGC, "padrules_z5.c"), _read(CGC, "vm_cgc_runtime.h")
    assert '"pad_vm_playing"' in host and "volatile int pad_vm_playing" in video


def test_every_program_symbol_the_host_takes_is_checked_before_a_write():
    import re
    src = _read(CGC, "padrules_z5.c")
    # the first half of the list is Arabian Nights' program, which its own builder knows by a sum of its code
    half = src[src.index("ok = CGR_TAKE(", src.index("ok = CGR_TAKE(") + 1):]
    taken = set(re.findall(r'CGR_TAKE\([^"]*"(\w+)"\)', half))
    assert len(taken) > 9 and taken <= set(MK.Z5_NEEDS) | set(MK.Z5_BUILD_NEEDS), taken - set(MK.Z5_NEEDS)
