"""PAD-2516: Bon Jovi in the emulator - its update opened, its network boards answered, its modes checked."""
import importlib.util
import json
import pathlib
import subprocess
import sys
import zipfile

import pytest

from pinball_decryptor.plugins.bof import custom_modes as CM
from pinball_decryptor.plugins.bof import video_modes as VM
from pinball_decryptor.plugins.spooky import video_modes as SV
from pinball_decryptor.webui import emulate_bof_core as core

REPO = pathlib.Path(__file__).resolve().parents[1]
RIG = REPO / "tools" / "bof_emu"
LABEL = "bonjovi-2026.10.01"
PROFILE = json.loads((RIG / "profiles" / "bonjovi.json").read_text(encoding="utf-8"))


def load(name):
    spec = importlib.util.spec_from_file_location("pad2516_" + name, RIG / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Emu:
    """What bofnet.py asks of bofhw.py's Emulator; a timer goes off at once."""

    def __init__(self):
        self.profile = PROFILE
        self.switches, self.drivers, self.leds, self.driver_log = {}, {}, {}, []
        self.status = {"watchdog": 0}
        self.numbers = {PROFILE["trough_eject_driver"]: "eject", PROFILE["launch_driver"]: "launch"}
        self.did, self.seen = [], []

    def log(self, *_a):
        pass

    def after(self, _secs, fn, *args):
        fn(*args)

    def notify(self, *a):
        self.seen.append(a)

    def trough_eject(self):
        self.did.append("eject")

    def plunge(self):
        self.did.append("plunge")


@pytest.fixture
def boards():
    b = load("bofnet").NetBoards(Emu(), "127.77.9.")
    b.said = []
    b.say = lambda board, text: b.said.append((board, text))
    return b


def test_each_board_says_who_it_is(boards):
    for n, name in enumerate(("backbox", "playfield", "cabinet", "motion")):
        boards.on_command(n, "*IDN?")
        assert boards.said[-1] == (n, "*IDN? Barrel_of_Interactive_Control_Systems_%s,PAD,EMULATED,9.9.9" % name)


def test_a_switch_is_told_as_its_contact(boards):
    tilt = PROFILE["keys"]["tilt"]                       # 3016: the cabinet board, channel 16
    boards.emu.switches[tilt] = True
    boards.switch_changed(tilt)
    boards.emu.switches[tilt] = False
    boards.switch_changed(tilt)
    assert [t for _b, t in boards.said] == ["-S 16", "/S 16"]
    door = PROFILE["keys"]["coin_door"]                  # an opto: closed while nothing is in it
    assert door in boards.opto
    boards.emu.switches[door] = True
    boards.switch_changed(door)
    assert boards.said[-1] == (0, "/S 0")
    boards.on_command(2, "SWITCH?")
    levels = boards.said[-1][1].split()[1]
    assert len(levels) == boards.count[2] and set(levels) <= {"0", "1"}


def test_a_coil_is_the_one_the_game_names_on_that_channel(boards):
    named = {c["n"] for c in PROFILE["coils"]}
    assert set(PROFILE["net_coils"].values()) <= named
    where = {n: k for k, n in PROFILE["net_coils"].items()}
    board, channel = where[PROFILE["trough_eject_driver"]].split(".")
    boards.on_command(int(board), "FIRE:COIL %s,0,0" % channel)
    assert boards.emu.did == ["eject"]


def test_an_armed_coil_fires_itself_and_can_be_let_go(boards):
    key, coil = next(iter(PROFILE["net_coils"].items()))
    board, channel = key.split(".")
    switch = int(board) * 1000 + 1000 + 1
    on = 1 if switch in boards.opto else 0
    boards.on_command(int(board), "ARM:COIL %s,0,1,%d,0,1" % (channel, on))
    for hit in (True, False, True):
        boards.emu.switches[switch] = hit
        boards.switch_changed(switch)
    assert boards.emu.driver_log == ["%d,0 armed" % coil]            # once was asked
    boards.on_command(int(board), "ARM:COIL %s,0,1,%d,0,-1" % (channel, on))
    boards.on_command(int(board), "ARM:CLEAR")
    assert boards.armed == {}


def test_ready_only_when_the_attract_screens_take_over(boards):
    st = boards.emu.status
    boards.on_command(1, "STOP:COIL 3")
    assert "hardware_connected" not in st                # the motors are not home
    for b, c in PROFILE["net_motors"]:
        boards.on_command(b, "MOTOR:HOME? %d" % c)
        assert boards.said[-1] == (b, "MOTOR:HOME? %d,HOMED" % c)
    assert "hardware_connected" not in st                # the opening film still runs
    boards.on_command(1, "STOP:COIL 3")
    assert st["hardware_connected"] is True


def test_lamps_are_read_in_each_boards_order(boards):
    rgb = load("bofnet").lamp_rgb
    assert rgb(0, "10ff20") == (255, 16, 32)             # backbox: G R B
    assert rgb(1, "10ff2004") == (255, 20, 36)           # the others: G R B and white on top
    boards.on_lamps(1, "LED:FRAME 0,2,3,10ff200400000000")
    assert boards.emu.leds[("1.0", 2)] == (255, 20, 36) and boards.emu.leds[("1.0", 3)] == (0, 0, 0)


def test_the_update_is_opened_to_the_games_own_program(tmp_path):
    from tests.test_bof_ddi import _nested_fun
    ddi = load("bofddi")
    fun = tmp_path / "bon-jovi_2099.01.01.fun"
    fun.write_bytes(_nested_fun({"BonJovi.x86_64": b"GODOT" * 3000, "small.x86_64": b"X" * 50}))
    assert ddi.main(["is", str(fun)]) == 0
    (tmp_path / "other.fun").write_bytes(b"\x85\x02" * 600)
    assert ddi.main(["is", str(tmp_path / "other.fun")]) == 1
    if sys.platform.startswith("linux") and importlib.util.find_spec("zstandard"):      # it runs in the rig
        out = tmp_path / "out"
        out.mkdir()
        subprocess.run([sys.executable, str(RIG / "bofddi.py"), "unwrap", str(fun), str(out)], check=True)
        assert (out / "BonJovi.x86_64").read_bytes() == b"GODOT" * 3000


def test_a_missing_unpacker_is_said_with_what_to_do(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "zstandard", None)
    assert load("bofddi").main(["unwrap", "x.fun", str(tmp_path)]) == 7
    assert "python3-zstandard" in core.EXIT_TEXT[7]


def test_the_examples_pass_and_a_video_mode_is_named():
    port = CM.load_port(LABEL)
    modes, problems = CM.mk().check(str(RIG / "modes" / "examples" / LABEL), port)
    assert problems == [] and len(modes) == 2
    assert "video_mode" in port["keys_not_here"]
    assert not SV.can_play(LABEL)[0] and "bonjovi" not in VM.titles()
    # only its boards lack the hold: every other title keeps its video modes
    assert all(SV.can_play(x)[0] for x in CM.labels() if x != LABEL)


def test_the_two_spooky_games_with_no_reachable_program_say_why(tmp_path):
    from pinball_decryptor.plugins.spooky import custom_modes as SM
    assert "locked with a key" in SM.NO_MODES["total_nuclear"]
    pkg = tmp_path / "tna-gamecode.pkg"
    pkg.write_bytes(b"\x00" * 64)
    assert SM.no_modes_why(str(pkg)) == SM.NO_MODES["total_nuclear"] and SM.label_for_card(str(pkg)) == ""
    amh = tmp_path / "AMH_SD_V023.zip"
    with zipfile.ZipFile(amh, "w") as z:
        z.writestr("DMD/a.dmd", b"x")
        z.writestr("SFX/a.wav", b"x")
        z.writestr("PROP_023.BIN", b"x")
    assert "inside the machine's board" in SM.no_modes_why(str(amh))
    assert SM.no_modes_why("") == "" and not set(SM.NO_MODES) & {t["label"].rsplit("-", 1)[0] for t in SM.titles()}


def test_build_says_why_and_the_emulator_takes_it(tmp_path):
    why = CM.build_why(LABEL)
    assert "signed by Barrels of Fun" in why and "Try it" in why
    from pinball_decryptor.webui import emulate_tabs as ET
    fun = tmp_path / "bon-jovi_2026.10.01.fun"
    fun.write_bytes(b"x")
    assert ET.place("bof", "", str(fun)) == ("emulate_bof", "")
