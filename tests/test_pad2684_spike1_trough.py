"""PAD-2684: a Spike 1 card whose file is not named like the original (GOT_LE-1_37-modified.iso, what a PAD build is
called) got no curated switch map, and the map read from the running game named no trough coil, so the ball keeper
never put a ball in the lane: "the emulator is not detecting the balls, so no gamestart possible"."""
import json
import os
import re
import struct
import sys
from types import SimpleNamespace

import pytest

_RIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike1_emu")
# first, even when an earlier test module added it: the Spike 2 rig has a
# nodebus.py too, and whichever folder comes first is the one imported
if _RIG in sys.path:
    sys.path.remove(_RIG)
sys.path.insert(0, _RIG)

import s1ball  # noqa: E402
import s1elf  # noqa: E402
import s1swmap  # noqa: E402

CL, DEV, BOARD, COIL, TEXT = 0x1000, 0x2000, 0x3000, 0x4000, 0x5000


class _Tables:
    """An ELF's coil tables in one flat memory: a 'TROUGH UP-KICKER' (coil 1) and an 'AUTO LAUNCH' (coil 2)."""

    def __init__(self, entry, devid_off, coil_off, addr_off, sized=True):
        self.mem = bytearray(0x6000)
        self.syms = {"node_board_device_cl_table_data": CL, "node_board_device_table_data": DEV,
                     "node_board_table_data": BOARD, "coil_table_data": COIL,
                     "NODE_BOARD_DEVICE_CL_TABLE_DATA_ENTRY_COUNT": 0x10, "COIL_TABLE_DATA_ENTRY_COUNT": 0x14}
        self.sizes = {"node_board_device_cl_table_data": entry * 3} if sized else {}
        self.put("<I", 0x10, 3)
        self.put("<I", 0x14, 3)
        self.mem[BOARD + s1elf.BOARD_ENTRY + addr_off] = 8                  # board 1 answers at node 8
        for i, (pos, name) in enumerate(((5, b"TROUGH UP-KICKER"), (4, b"AUTO LAUNCH")), 1):
            self.put("<H", CL + entry * i + devid_off, i)
            self.put("<H", CL + entry * i + coil_off, 0x0100 | i)
            self.put("<H", DEV + s1elf.DEV_ENTRY * i + s1elf._DEV_BOARD_OFF, 1)
            self.put("<H", DEV + s1elf.DEV_ENTRY * i + s1elf._DEV_POS_OFF, pos)
            self.put("<I", COIL + s1elf.COILTAB_ENTRY * i + s1elf._COILTAB_NAME_OFF, TEXT + 0x100 * i)
            self.put("<I", TEXT + 0x100 * i, TEXT + 0x100 * i + 16)
            self.mem[TEXT + 0x100 * i + 16:TEXT + 0x100 * i + 16 + len(name)] = name

    def put(self, fmt, at, v):
        struct.pack_into(fmt, self.mem, at, v)

    def read_u32(self, a):
        return struct.unpack_from("<I", self.mem, a)[0]

    def read_u16(self, a):
        return struct.unpack_from("<H", self.mem, a)[0]

    def read_u8(self, a):
        return self.mem[a]

    def read_cstr(self, a, maxn=48):
        s = bytes(self.mem[a:a + maxn]).split(b"\0")[0]
        return s.decode("latin1") if s and all(9 <= c < 127 for c in s) else None


@pytest.fixture
def elf(monkeypatch, tmp_path):
    path = tmp_path / "game"
    path.write_bytes(b"x")

    def use(*a, **k):
        monkeypatch.setattr(s1elf, "_Elf", lambda data: _Tables(*a, **k))
        return str(path)
    return use


@pytest.mark.parametrize("layout", [
    (56, 32, 50, s1elf._BOARD_ADDR_OFF),                                    # GOT, KISS, Ghostbusters, Whoa Nellie
    (28, 20, 26, 12),                                                       # WWE's older framework
])
def test_the_trough_coil_is_read_in_both_layouts(elf, layout):
    path = elf(*layout)
    assert s1elf.extract_coil_map(path) == {(8, 5): "TROUGH UP-KICKER", (8, 4): "AUTO LAUNCH"}
    assert s1swmap.trough_coils(path) == [[8, 5]]


@pytest.mark.parametrize("layout", [(56, 32, 50, s1elf._BOARD_ADDR_OFF), (28, 20, 26, 12)])
def test_the_lamps_sit_on_their_own_board_in_both_layouts(monkeypatch, tmp_path, layout):
    """PAD-2700: WWE's 102 lamps read as 40 on board 0, one on top of another."""
    tables = _Tables(*layout)
    led, gi = 0x5800, 0x5F00
    tables.syms.update({"node_board_device_led_table_data": led, "NODE_BOARD_DEVICE_LED_TABLE_DATA_ENTRY_COUNT": 0x18,
                        "lamp_table_data": 0x5C00, "LAMP_TABLE_DATA_ENTRY_COUNT": 0x1C, "subtable_index_lt_left_gi": gi})
    tables.put("<I", 0x18, 3)
    tables.put("<I", 0x1C, 1)
    for i in (1, 2):
        tables.put("<H", led + s1elf.LEDDEV_ENTRY * i + s1elf._LEDDEV_DEVID_OFF, i)
    tables.put("<H", gi, 2)
    monkeypatch.setattr(s1elf, "_Elf", lambda data: tables)
    path = tmp_path / "game"
    path.write_bytes(b"x")
    assert s1elf.extract_led_map(str(path)) == {(8, 5): "", (8, 4): ""}
    assert s1elf.extract_gi_leds(str(path)) == {"left_gi": [(8, 4)]}


def test_a_table_with_no_size_is_read_the_usual_way(elf):
    assert s1swmap.trough_coils(elf(56, 32, 50, s1elf._BOARD_ADDR_OFF, sized=False)) == [[8, 5]]


def test_a_walked_map_makes_the_keeper_serve(monkeypatch, tmp_path):
    walked = {"8,%d" % i: "TROUGH #%d" % i for i in range(1, 7)}
    walked.update({"8,10": "SHOOTER LANE", "1,11": "START BUTTON"})
    monkeypatch.setattr(s1swmap, "elf_symbols", lambda p: (None, {}))
    monkeypatch.setattr(s1swmap, "registry_literal", lambda e, s: 0)
    monkeypatch.setattr(s1swmap, "game_pid", lambda w: 1)
    monkeypatch.setattr(s1swmap, "Guest", lambda pid: SimpleNamespace())
    monkeypatch.setattr(s1swmap, "find_registry", lambda g, lit: (0, 1))
    monkeypatch.setattr(s1swmap, "walk", lambda *a: dict(walked))
    monkeypatch.setattr(s1swmap, "trough_coils", lambda p: [[9, 2]])
    out = tmp_path / "s1switches.json"
    s1swmap.write_map(s1swmap.build_map(str(tmp_path)), str(out))
    assert json.loads(out.read_text())["_trough_coils"] == [[9, 2]]
    trough, shooter, start, _coin, coils, curated, mapped = s1ball.load_title_map(str(tmp_path))
    assert (len(trough), shooter, start, coils, curated, mapped) == (6, (8, 10), (1, 11), {(9, 2)}, True, True)


def test_the_curated_map_is_picked_by_the_games_own_name():
    with open(os.path.join(_RIG, "start.sh"), encoding="utf-8") as f:
        text = f.read()
    pick = re.search(r'_title=\$\(cat "\$S1_WORK/game/\.game_name"[^\n]*\)\n(.*?)\n\s*S1_SWMAP_LIVE=0', text, re.S)
    assert pick and 'if [ -z "$_title" ]' in pick.group(1)                  # the file's name only without it
    assert 'switchmaps/$_title.json' in text[pick.end():]


@pytest.mark.parametrize("title, coil", [("KISS_LE", [8, 5]), ("GOT_LE", [9, 2]), ("WWE_LE", [8, 5])])
def test_a_shipped_map_serves_on_the_trough_coil_alone(title, coil):
    """KISS shipped with Game of Thrones' coils (pressing Start fires (8, 5) over and over), and all three listed
    (1, 2), the coin meter: a coin put in just after Start was taken for a ball kicked into the lane."""
    with open(os.path.join(_RIG, "switchmaps", title + ".json"), encoding="utf-8") as f:
        assert json.load(f)["_trough_coils"] == [coil]


# -------------------------------------------- the coil learned from the game --

@pytest.fixture
def keeper(monkeypatch, tmp_path):
    """A keeper with a map that names the wrong trough coil (Whoa Nellie's own tables do), and a clock to turn."""
    monkeypatch.delenv("S1_ERA", raising=False)
    names = {"8,%d" % i: "TROUGH #%d" % i for i in range(1, 7)}
    names.update({"8,10": "SHOOTER LANE", "_trough_coils": [[9, 1]]})
    (tmp_path / "s1switches.json").write_text(json.dumps(names))
    clock = [100.0]
    monkeypatch.setattr(s1ball.time, "monotonic", lambda: clock[0])
    k = s1ball.Keeper(str(tmp_path))
    k.clock = clock
    return k


def _fire(k, coil, times, every=0.8):
    for _ in range(times):
        k.clock[0] += every
        k.on_coil(coil[0], coil[1], 255)


def test_the_coil_a_game_keeps_firing_for_its_ball_serves(keeper):
    keeper.arm("start")
    _fire(keeper, (8, 4), 1)                                # the flippers twitch once at a game's start
    _fire(keeper, (8, 5), s1ball.ASK_FIRES - 1)
    assert not keeper.in_shooter
    _fire(keeper, (8, 5), 1)
    assert keeper.in_shooter and keeper.balls == 5 and keeper.trough_coils == {(8, 5)}


def test_the_maps_coil_stays_once_it_has_served(keeper):
    """PAD-2745: KISS's end-of-game show fired a coil often enough to be taken for the trough's between two games."""
    keeper.arm("start")
    _fire(keeper, (9, 1), 1)
    assert keeper.in_shooter
    keeper.in_shooter, keeper.balls = False, 6              # played, and home again
    keeper.arm("drain")
    _fire(keeper, (9, 3), 10)
    assert keeper.trough_coils == {(9, 1)} and not keeper.in_shooter


def test_a_coil_is_not_learned_without_a_game_asking(keeper):
    _fire(keeper, (8, 5), 10)                               # nobody pressed Start
    assert keeper.trough_coils == {(9, 1)}
    keeper.arm("start")
    _fire(keeper, (8, 5), 10, every=0.05)                   # one long buzz, not one kick after another
    assert not keeper.in_shooter
    _fire(keeper, (9, 1), 1)                                # the coil the map names still serves at once
    assert keeper.in_shooter
    keeper.in_shooter = False                               # that ball is in play: a slingshot is no trough
    _fire(keeper, (9, 3), 10)
    assert keeper.trough_coils == {(9, 1)} and keeper.balls == 5


def test_start_in_the_boot_menu_serves_no_ball(keeper, tmp_path):
    """PAD-2794: START there picks a version; the coil test of the version that boots must find every ball home"""
    log = tmp_path / "emu.log"
    log.write_bytes(b"pad_boot: the menu is up\n")
    keeper.poll_menu()
    keeper.trough_coils = {(9, 1)}
    keeper.arm("start command")
    _fire(keeper, (9, 1), 1)
    full = keeper.nballs
    assert keeper.in_shooter and keeper.balls == full - 1
    log.write_bytes(log.read_bytes() + b"pad_boot: starting /games/GOT_LE/ga")
    keeper.poll_menu()
    assert keeper.in_shooter                                  # half a line is not read yet
    log.write_bytes(log.read_bytes() + b"me\n")
    keeper.poll_menu()
    assert not keeper.in_shooter and keeper.balls == full and not keeper.armed_until
    _fire(keeper, (9, 1), 4)
    assert keeper.balls == full                               # the boot's coil test serves nothing
    keeper.arm("start command")
    keeper.poll_menu()
    _fire(keeper, (9, 1), 1)
    assert keeper.in_shooter                                  # and START in the game still does
