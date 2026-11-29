"""PAD-1695: video modes on Attack From Mars, Monster Bash and Cactus Canyon (Chicago Gaming's other remakes).

What the CGC Write builds for each: the title read off the card's own data folder, its addresses (the 6809 remakes) or
its switches by WPC number (Cactus Canyon's own engine), the lighting rule (every third ball in the title's hold: none of
the three has a lit video mode to take over), the start script that preloads the library (Cactus Canyon's
service.sh), and the runtime compiling for both engines. The emulator proof (Night Harbour inside each title, a win and
a loss against the desk, the third ball in the hold starting one for player 2) is scripts/proof_pad1695_rig.py;
docs/plans/pad1695_cgc_video_modes_other_remakes.md has its results.
"""
import os
import shutil
import subprocess
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinball_decryptor.plugins.cgc import mods as M, video_modes as VM  # noqa: E402

START = ("#!/bin/bash\nHOME_PATH=/home/debian/%s/\ncd $HOME_PATH\nBIN_NAME=./%s\n$HOME_PATH/gpio.sh\n"
         "$HOME_PATH/spi.sh\nexport LD_LIBRARY_PATH=./lib:$LD_LIBRARY_PATH\necho IN STARTUP SCRIPT\n"
         "nice -n -20 $BIN_NAME &\n%s\n")
#: title: (data folder, the ROM files the card has there, the start script, the program)
CARDS = {
    "mm": ("appdata", ["mm_10.rom"], "launch.sh", "emumm"),
    "afm": ("afmdata", ["mars1_1.rom"], "launch.sh", "emumm"),
    "mb": ("mbdata", ["mb_106b.bin", "xxMB_G11.rom"], "launch.sh", "emumm"),
    "cc": ("ccdata", ["cc_g11.1_3", "s2.rom", "s3.rom"], "service.sh", "pin"),
}


def _start_text(key):
    _dd, _roms, script, prog = CARDS[key]
    return START % (prog, prog, "sleep 10" if script == "service.sh" else "#sleep 10")


def _project(tmp, key, modes=True, roms=None):
    dd, card_roms, script, _prog = CARDS[key]
    os.makedirs(os.path.join(tmp, dd, "rom"))
    for r in roms or card_roms:
        open(os.path.join(tmp, dd, "rom", r), "wb").close()
    with open(os.path.join(tmp, script), "w", encoding="utf-8", newline="\n") as f:
        f.write(_start_text(key))
    if modes:                                                     # the worked example with its placeholder art
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import vm_demo_art
        md = os.path.join(tmp, "modes", "night_harbour")
        os.makedirs(md)
        vm_demo_art.make_mode(md)
    return tmp


def _data(tmp):
    with open(os.path.join(tmp, *VM.GEN_DIR.split("/"), "include", "vmc_data.h"), encoding="utf-8") as f:
        return f.read()


def test_every_remake_pad_maps_is_named():
    assert VM.mapped_games() == ["Attack From Mars", "Cactus Canyon", "Medieval Madness", "Monster Bash"]


def test_wpc_numbers_are_cactus_canyons_own_input_numbers():
    """pin numbers its inputs by WPC's linear order (tools/cgc_emu/cgcshim.c "Z5"): the saloon popper (42) read 34 on
    the rig, the flipper buttons F2 / F4 are 0x82 / 0x84, Start (13) is 11."""
    assert VM.wpc_linear(42) == 34 and VM.wpc_linear(11) == 9 and VM.wpc_linear(88) == 72
    assert VM.wpc_linear("F2") == 0x82 and VM.wpc_linear("F4") == 0x84 and VM.wpc_linear(13) == 11


@pytest.mark.parametrize("key,want", [
    ("afm", ["VMC_ENGINE_Z5 0", "VMC_LIGHT_EVERY 3", "VMC_RAM_SCORE 0x16A0", "VMC_SCORE_BYTES 6", "VMC_SCORE_STRIDE 7", "VMC_RAM_PLAYERS 0x1711",
             "VMC_RAM_UP 0x03B5", "VMC_RAM_LIT 0x0000", "VMC_HOLD_SW 36", "VMC_HOLD_OPTO 1",
             'VMC_HOLD_NAME "LEFT POPPER"', "VMC_ACTION_SW 11", "VMC_DMD_PITCH 10", "VMC_DMD_CELL 10",
             'VMC_GAME "Attack From Mars"']),
    ("mb", ["VMC_ENGINE_Z5 0", "VMC_LIGHT_EVERY 3", "VMC_RAM_SCORE 0x16A0", "VMC_SCORE_BYTES 5", "VMC_SCORE_STRIDE 6", "VMC_RAM_PLAYERS 0x1715",
            "VMC_RAM_UP 0x03B2", "VMC_HOLD_SW 36", "VMC_HOLD_OPTO 1", 'VMC_HOLD_NAME "RIGHT POPPER"',
            'VMC_GAME "Monster Bash"']),
    ("cc", ["VMC_ENGINE_Z5 1", "VMC_LIGHT_EVERY 3", 'VMC_PROGRAM "pin"', "VMC_HOLD_LINEAR 34",
            "VMC_LEFT_LINEAR 132", "VMC_RIGHT_LINEAR 130", "VMC_ACTION_LINEAR 11", 'VMC_HOLD_NAME "SALOON POPPER"',
            "VMC_DMD_PITCH 10", "VMC_DMD_CELL 5", 'VMC_GAME "Cactus Canyon"']),
    ("mm", ["VMC_ENGINE_Z5 0", "VMC_LIGHT_EVERY 0", "VMC_RAM_LIT 0x02CB", "VMC_LIT_MASK 0x08", "VMC_RAM_UP 0x03B2", "VMC_SCORE_STRIDE 6",
            "VMC_DMD_CELL 10"]),
])
def test_each_remake_gets_its_own_map(key, want):
    with tempfile.TemporaryDirectory() as tmp:
        _project(tmp, key)
        logs = []
        assert VM.refresh(tmp, log=lambda m, *a: logs.append(m)) == "night_harbour"
        data = _data(tmp)
        for w in want:
            assert "#define " + w in data, w
        if key == "cc":
            assert "VMC_RAM_" not in data                         # no 6809: nothing read by address
        said = " ".join(logs)
        if key == "mm":
            assert "own video mode is lit" in said
        else:
            assert "starts on every third ball a player puts in the %s" % VM.title_of(tmp)[1]["hold_name"] in said


@pytest.mark.parametrize("key", ["afm", "mb", "cc"])
def test_the_start_script_preloads_the_library_and_puts_it_back_out(key):
    script = CARDS[key][2]
    with tempfile.TemporaryDirectory() as tmp:
        _project(tmp, key)
        VM.refresh(tmp)
        with open(os.path.join(tmp, script), encoding="utf-8") as f:
            lines = f.read().splitlines()
        i = next(k for k, ln in enumerate(lines) if "PAD: video modes" in ln)
        assert "LD_PRELOAD" in lines[i] and lines[i + 1].startswith("nice -n -20 $BIN_NAME")
        shutil.rmtree(os.path.join(tmp, "modes"))
        assert VM.refresh(tmp) == ""
        with open(os.path.join(tmp, script), encoding="utf-8") as f:
            assert f.read() == _start_text(key)


def test_monster_bash_is_the_rom_its_program_loads():
    """The card carries two ROM files; the program loads mb_106b.bin (its own string), which is the one mapped."""
    with tempfile.TemporaryDirectory() as tmp:
        _project(tmp, "mb", modes=False)
        assert VM.title_of(tmp) == ("mb_106b.bin", VM.TITLES["mb_106b.bin"])


def test_another_version_of_a_remake_is_refused_naming_every_mapped_title():
    with tempfile.TemporaryDirectory() as tmp:
        _project(tmp, "afm", roms=["afm_113b.rom"])
        with pytest.raises(VM.CGCVideoModeError) as e:
            VM.refresh(tmp)
        msg = str(e.value)
        assert "afm_113b.rom" in msg and "not mapped yet" in msg
        assert "Attack From Mars, Cactus Canyon, Medieval Madness and Monster Bash" in msg


@pytest.mark.skipif(not shutil.which("arm-linux-gnueabihf-gcc"), reason="needs the ARM cross compiler")
@pytest.mark.parametrize("key", ["mm", "afm", "mb", "cc"])
def test_the_runtime_compiles_for_both_engines(key):
    with tempfile.TemporaryDirectory() as tmp:
        _project(tmp, key)
        VM.refresh(tmp)
        gen = os.path.join(tmp, *VM.GEN_DIR.split("/"))
        flags = [f for f in M.CFLAGS if f not in ("-shared",)]
        r = subprocess.run([M.CROSS_CC, *flags, "-Wall", "-Werror", "-Wno-unused-function",
                            "-Werror=implicit-function-declaration", "-fsyntax-only", "-I", gen,
                            os.path.join(gen, "pad_video_modes.c")], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-2000:]


def test_cactus_canyons_pause_feeds_its_watchdog_and_drops_presses():
    """pin's 1 ms IRQ counts sys+0x112 up every 8 ms and calls fatal(ER_EXEC_LOCKUP_DETECTED_BY_IRQ) at 128; only
    sys_exec (the task loop a play holds still) zeroes it. Found on the rig: without this every play over a second
    left the game to die after it (the proof's tilt to player 2 found it gone)."""
    src = open(os.path.join(os.path.dirname(VM.__file__), "vm_cgc_runtime.h"), encoding="utf-8").read()
    assert "#define VMC_Z5_EXEC_ALIVE 0x112" in src
    hook = src[src.index("static void vmc_z5_post_sleep"):]
    hook = hook[:hook.index("\n}\n")]
    assert "vmc_sysv[VMC_Z5_EXEC_ALIVE] = 0" in hook
    # Start is its Action button: the IRQ's switch edges (sw_1_hit, sw_valid_hit, sw_return) are dropped while a play
    # runs, or the game adds a player for every press when it resumes (found on the rig: 2 players became 3)
    assert "memset(vmc_sw_edges[i], 0, VMC_Z5_SW_BYTES)" in hook
    for name in ("sw_1_hit", "sw_valid_hit", "sw_return"):
        assert 'vmc_sym("%s")' % name in src
