"""PAD-2366: Spike 2's newer mode rules on the Pinball Brothers games: the check takes them, padmodes.cfg carries them,
and tools/padvm/pbrules.h plays them by the shared meaning (tools/jjp_emu/MODES.md "Spike 2's rules")."""
import os
import shutil
import struct
import subprocess
import sys

import pytest

from pinball_decryptor.plugins.pb import custom_modes as PM

HERE = os.path.dirname(os.path.abspath(__file__))
PADVM = os.path.join(HERE, "..", "tools", "padvm")
TEN = ("shot_points", "points_ladder", "end_shots", "start_max", "cooldown", "start_also", "start_needs", "sound_at",
       "sound_shot_every", "lamp_pattern")
needs_gcc = pytest.mark.skipif(not (sys.platform.startswith("linux") and shutil.which("gcc")), reason="needs Linux gcc")


def _write(d, port, extra=""):
    sw, lamps = port["switches"], [PM.ms().token(n) for n in port["lamps"]]
    (d / "title.cfg").write_text("game = %s\n" % port.get("game", port["title"]).lower())
    (d / "1_first.mode").write_text("name = First One\nstart = %s\n" % sw[0])
    (d / "beep.wav").write_bytes(b"RIFF\x24\0\0\0WAVEfmt \x10\0\0\0\1\0\1\0\x44\xac\0\0\x88\x58\1\0\2\0\x10\0data\0\0\0\0")
    (d / "2_all.mode").write_text(
        "name = All\nstart = {0}\nshots = {1}\npoints = 1000\nseconds = 30\n"
        "shot_points = {1} {2} 5,000\nshot_points = {3} 9000\npoints_ladder = rising\nend_shots = {4}\n"
        "start_max = 2\ncooldown = 15\nstart_also = {2} 3\nstart_also = {3} {4}\nstart_needs = first one ball\n"
        "sound_at = 10 {5}\nsound_at = 5 beep.wav\nsound_shot_every = 3\nlamps = {6} {7}\nlamp_pattern = chase\n"
        "lamp_blink = 5\nstart_on = last_ball ball_saved extra_ball multiball_end\n{8}".format(
            *sw[1:6], port["sounds"][0], lamps[0], lamps[1], extra))


@pytest.mark.parametrize("label", PM.labels())
def test_the_ten_rules_and_the_events_on_every_game(label, tmp_path):
    mk, port = PM.mk(), PM.load_port(label)
    _write(tmp_path, port)
    modes, problems = mk.check(str(tmp_path), port)
    assert problems == []
    cfg = mk.cfg_text(modes, port).split("\nmode\n")[2].splitlines()
    i = [port["switch_ids"][n] for n in port["switches"][1:6]]
    for want in ("shot_points 5000 %s %s" % (i[1], i[2]), "shot_points 9000 %s" % i[3], "ladder rising",
                 "end_shots %s" % i[4], "start_max 2", "cooldown 15", "also 3 %s" % i[2], "also 1 %s %s" % (i[3], i[4]),
                 "needs 0 ball", "sound_at 10 %d" % port["sound_ids"][port["sounds"][0]],
                 "sound_at_file 5 modes_beep.wav", "shot_every 3", "lamp_pattern chase 5", "start_on 120"):
        assert want in cfg, want
    assert mk.media_files(modes) == ["beep.wav"]
    assert port["start_events"] == mk.START_EVENTS
    # what the runtime reads the events from
    assert all(int(port["addr"][k], 16) for k in ("live_balls", "extra_balls", "game_balls"))


def test_an_old_mode_writes_no_new_line(tmp_path):
    mk, port = PM.mk(), PM.load_port("queen-2.1G")
    _write(tmp_path, port)
    modes, _p = mk.check(str(tmp_path), port)
    first = mk.cfg_text(modes, port).split("\nmode\n")[1]
    for w in ("shot_points", "ladder", "end_shots", "also", "needs", "sound_at", "shot_every", "lamp_pattern"):
        assert "\n%s " % w not in first


@pytest.mark.parametrize("pattern,blink,mode", [("solid", "5", 1), ("blink", "", 4), ("blink", "1", 2), ("", "0", 1),
                                                ("", "2", 3)])
def test_solid_and_blink_are_the_games_own_lamp_modes(pattern, blink, mode):
    assert PM.mk().lamp_mode({"lamp_pattern": pattern, "lamp_blink": blink}) == mode


def test_penalty_stays_refused(tmp_path):
    mk, port = PM.mk(), PM.load_port("predator-1.0.1")
    _write(tmp_path, port, "penalty = %s 500\n" % port["switches"][0])
    _m, problems = mk.check(str(tmp_path), port)
    assert any("penalty is not on Predator: a mode can only add points" in p for p in problems)


def test_the_form_offers_the_rules_but_not_penalty():
    shown = [k for _g, ks in PM.FORM_GROUPS for k in ks]
    assert set(TEN) <= set(shown) and "penalty" not in shown
    assert not set(TEN) & set(PM.ms().keys_not_here(PM.load_port("alien-4.1.2")))


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    exe = str(tmp_path_factory.mktemp("rules") / "h")
    subprocess.run(["gcc", "-std=gnu11", "-Wall", "-Werror", "-fsanitize=address,undefined", "-I", PADVM, "-o", exe,
                    os.path.join(HERE, "pb_rules_harness.c")], check=True)
    return exe


@needs_gcc
def test_the_rules_play_by_their_meaning(harness):
    assert subprocess.run([harness], capture_output=True, text=True).stdout.strip() == "ok"


LIVE, BASE = 0x5000, 0x1000


def _save(at, absolute=False, je=7, sub=True):
    """The game's ballsave_launch, at file offset *at*."""
    c = b"\x80\x3c\x25" + struct.pack("<I", LIVE) + b"\0" if absolute \
        else b"\x80\x3d" + struct.pack("<i", LIVE - (BASE + at + 7)) + b"\0"
    c += b"\x74" + bytes([je]) + b"\x90" * je + (b"\x48\x83\xec\x08" if sub else b"")
    call = BASE + at + len(c)
    return c + b"\xe8\1\2\3\4" + b"\xbf\x64\0\0\0\xe8\1\2\3\4" * 2, call


def _elf(*parts):
    body = bytearray(b"\xcc" * 0x800)
    for at, code in parts:
        body[at:at + len(code)] = code
    eh = b"\x7fELF\2\1\1" + b"\0" * 9 + struct.pack("<HHIQQQIHHHHHH", 2, 62, 1, 0, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    ph = struct.pack("<IIQQQQQQ", 1, 5, 0x100, BASE, BASE, len(body), len(body), 0x1000)
    return (eh + ph).ljust(0x100, b"\0") + bytes(body)


@needs_gcc
@pytest.mark.parametrize("absolute", (False, True))
def test_the_ball_save_call_is_found_once_or_left_alone(harness, tmp_path, absolute):
    def find(data):
        (tmp_path / "p").write_bytes(data)
        return subprocess.run([harness, str(tmp_path / "p"), "%x" % LIVE], capture_output=True, text=True,
                              check=True).stdout.split()
    good, call = _save(0x80, absolute)
    assert find(_elf((0x80, good))) == ["1", "%x" % call]
    assert find(_elf((0x80, _save(0x80, absolute, sub=False)[0])))[0] == "1"
    far = _save(0x200, absolute, je=0x24)[0]                    # Alien's look-alike: its jump is further on
    assert find(_elf((0x80, good), (0x200, far))) == ["1", "%x" % call]
    assert find(_elf((0x200, far)))[0] == "0"
    assert find(_elf((0x80, good), (0x300, _save(0x300, absolute)[0])))[0] == "2"      # the runtime then hooks nothing
    assert find(b"\x7fELF")[0] == "0" and find(_elf((0x80, good))[:0x180])[0] == "0"


def test_a_chase_paints_its_dark_lamps_black():
    """The game lights a lamp in mode 0 whose own on/off bit is set, so an off lamp could stay lit (seen on Predator)."""
    with open(os.path.join(PADVM, "pbmodes.h"), encoding="utf-8") as f:
        src = f.read()
    paint = src[src.index("static void pm_lamp_paint("):]
    paint = paint[:paint.index("\n}")]
    assert "PMR_CHASE && !mode && PM.lamp_colors) { mode = 1; rgb = 0; }" in paint
    with open(os.path.join(PADVM, "pbselect.h"), encoding="utf-8") as f:
        assert "pat == PMR_CHASE) && PM.lamp_colors) ac_put(0, l, m->saved_rgb[k])" in f.read()      # given back
