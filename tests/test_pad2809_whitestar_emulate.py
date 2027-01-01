"""PAD-2809: the Emulate tab on Stern Whitestar - the ROM zip, the switch names, the buttons, the
display, the sounds the game asks for, and the tab."""

import ctypes
import struct
import types
import zipfile

import pytest

from pinball_decryptor.plugins.pinmame_classic import sam_play as P
from pinball_decryptor.plugins.pinmame_classic import sound_chips, sound_pipeline
from pinball_decryptor.plugins.pinmame_classic import whitestar as W
from pinball_decryptor.plugins.pinmame_classic import whitestar_play_log as L
from pinball_decryptor.plugins.pinmame_classic import whitestar_switches as S
from pinball_decryptor.webui import emulate_sam_core as C
from pinball_decryptor.webui import emulate_tabs
from pinball_decryptor.webui.gamepad_inapp import SamGame
from tests import test_pad2512_sam_emulate as T
from tests.webui_harness import web_app

NAMES = {5: "CENTER COIN SLOT/DBA", 7: "5TH COIN SLOT", 11: "4-BALL TROUGH #1 (LEFT)", 12: "4-BALL TROUGH #2",
         13: "4-BALL TROUGH #3", 14: "4-BALL TROUGH VUK OPTO", 15: "4-BALL STACKING OPTO", 16: "SHOOTER LANE",
         53: "TOURNAMENT START", 54: "START BUTTON", 55: "GUN TRIGGER", 56: "PLUMB BOB TILT"}


def display_chip(names=NAMES, bank=1):
    """A made-up display chip: the switch texts and their pointers in one 16 KB bank."""
    data, where = bytearray(0x10000), {}
    at = bank * S.BANK + 0x200
    texts = ["NONE"] + [names.get(n, "NOT USED") for n in range(1, 65)]
    for t in dict.fromkeys(texts):
        where[t] = at - bank * S.BANK + S.BANK
        data[at:at + len(t) + 1] = t.encode() + b"\0"
        at += len(t) + 1
    struct.pack_into(">65H", data, at + 16, *[where[t] for t in texts])
    return bytes(data)


def rom_zip(path, romset="lotr", without=()):
    """A zip with *romset*'s chips by name, none of them the real thing."""
    with zipfile.ZipFile(path, "w") as z:
        for n, i in enumerate(W.ROMSETS[romset][3]):
            name = W.ROMS[i][0]
            if name not in without:
                z.writestr(name, display_chip() if n == 1 else b"\1" * 64)
    return str(path)


def test_a_changed_zip_is_known_by_its_chips_names(tmp_path):
    f = rom_zip(tmp_path / "my own.zip")
    m = W.identify(f)
    assert m.title.startswith("The Lord of the Rings") and m.runnable and not m.exact
    staged = W.stage(f, m, str(tmp_path / "roms"))
    with zipfile.ZipFile(staged) as z:
        assert sorted(z.namelist()) == sorted(W.ROMS[i][0] for i in W.ROMSETS[m.romset][3])


def test_a_zip_with_a_chip_missing_says_which(tmp_path):
    gone = W.ROMS[W.ROMSETS["lotr"][3][-1]][0]
    game = P.open_game(rom_zip(tmp_path / "lotr.zip", without=(gone,)))
    assert gone in game.why and not C.supported_file(str(tmp_path / "lotr.zip"))


def test_other_files_are_not_a_game(tmp_path):
    (tmp_path / "a.zip").write_bytes(b"no zip")
    with zipfile.ZipFile(tmp_path / "b.zip", "w") as z:
        z.writestr("readme.txt", "hello")
    for name in ("a.zip", "b.zip"):
        assert P.open_game(str(tmp_path / name)) is None and not C.supported_file(str(tmp_path / name))


def test_the_games_switches_and_trough(tmp_path):
    game = P.open_game(rom_zip(tmp_path / "lotr.zip"))
    m = game.stage(str(tmp_path / "roms"))
    assert m.read and m.trough == (14, 13, 12, 11) and m.lane == 16
    assert m.names[55] == "GUN TRIGGER" and 7 not in m.names        # PinMAME holds 7 open
    usual = S.read(b"\0" * 0x8000)
    assert (usual.read, usual.trough, usual.lane) == (False, S.USUAL_TROUGH, S.USUAL_LANE)


def test_each_board_has_its_own_buttons():
    """PinMAME's own key numbers: src/wpc/se.h and src/wpc/sam.c read other keys for the same button."""
    for keymap, tilt, slam in ((P.KEYS, 75, 77), (P.WHITESTAR_KEYS, 77, 75)):
        g = P.Game(T.Lib(), types.SimpleNamespace(names={}, trough=(14,), lane=16, read=True),
                   [].append, P.Sound(muted=True), T.Clock(), keymap=keymap)
        for name, code in (("start", 27), ("tilt", tilt), ("slam", slam)):
            g.command({"do": "key", "key": name, "down": True})
            assert code in g.keys
    assert "door" not in P.WHITESTAR_KEYS and "back" not in P.WHITESTAR_KEYS
    assert set(P.WHITESTAR_BUTTONS.values()) <= set(P.WHITESTAR_KEYS)


def test_four_shades_are_spread_over_the_sixteen_the_app_draws():
    assert bytes(range(4)).translate(P.SHADES) == bytes((0, 5, 10, 15))


# -- the sounds --------------------------------------------------------------
def entry(commands, stem, song=False):
    return types.SimpleNamespace(commands=commands, stem=stem, is_song=song)


@pytest.fixture
def heard(monkeypatch):
    one, song = entry([(0, 5)], "x"), entry([(1, 2)], "song_102", song=True)
    two, many = entry([(1, 5)], "x"), entry([(0, 9)], "x")
    rec = lambda secs, *e: types.SimpleNamespace(seconds=secs, entries=e)           # noqa: E731
    recs = {"audio/sounds/u17_000000.wav": rec(1, one, two), "audio/sounds/u17_001000.wav": rec(2, two)}
    recs.update({"audio/sounds/u21_00%d000.wav" % i: rec(i, many) for i in range(1, 6)})
    monkeypatch.setattr(sound_chips, "read_board",
                        lambda p: types.SimpleNamespace(entries=dict(enumerate((one, song, two, many)))))
    monkeypatch.setattr(sound_pipeline, "_names", lambda board: recs)
    return L.Heard("x.zip")


def names(lines):
    return [(d["k"], d["f"]) for d in lines]


def test_a_command_is_looked_up_in_the_table_chosen_last(heard):
    assert names(heard.feed([5])) == [("sound", "u17_000000")]
    assert names(heard.feed([0xFE])) == []
    assert names(heard.feed([2])) == [("music", "song_102")]        # the choice outlives a look
    assert names(heard.feed([5])) == [("sound", "u17_000000"), ("sound", "u17_001000")]
    for first in (0xFD, 0xFC):
        assert names(heard.feed([0xFE, first, 5])) == [("sound", "u17_000000")]
    assert heard.feed([0xFD, 77]) == []                             # a volume or a stop: nothing to name


def test_a_little_score_is_named_once_by_its_longest_recording(heard):
    assert names(heard.feed([9])) == [("sound", "u21_005000")]


def test_the_bytes_come_from_pinmame():
    def new(buf):
        at = ctypes.cast(buf, ctypes.POINTER(ctypes.c_int))
        at[0], at[1] = 0xFE, 0x102
        return left.pop()
    left = [2, -1][::-1]
    fn = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p)(new)
    c = L.Commands(types.SimpleNamespace(PinmameGetMaxSoundCommands=lambda: 16, PinmameGetNewSoundCommands=fn))
    assert c.read() == [0xFE, 0x02] and c.read() == []              # -1: the game has stopped


def test_the_log_finds_the_projects_file(tmp_path):
    from pinball_decryptor.plugins.stern.play_names_sam import Names
    for rel in ("sounds/u17_0a0000_cmd12.wav", "songs/song_002.wav"):
        f = tmp_path / "audio" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"")
    n = Names(str(tmp_path))
    assert n.resolve("sound", {"f": "u17_0a0000_cmd12"})["rel"].endswith("u17_0a0000_cmd12.wav")
    assert n.resolve("music", {"f": "song_002"})["rel"].endswith("song_002.wav")
    assert n.resolve("sound", {"f": "u21_0a0000"}) == {"name": "u21_0a0000", "rel": ""}


# -- the controller ------------------------------------------------------------
READY = {"title": "Example (4.00)", "board": "whitestar", "trough": [14, 13], "lane": 16,
         "buttons": {str(n): k for n, k in P.WHITESTAR_BUTTONS.items()},
         "names": {"13": "4-BALL TROUGH #3", "14": "4-BALL TROUGH #4", "16": "SHOOTER LANE", "30": "BUMPER",
                   "53": "TOURNAMENT START", "54": "START BUTTON", "55": "GUN TRIGGER"}}


def test_a_controller_presses_what_the_board_has():
    sent = []
    table = SamGame.of(READY)
    assert table["roles"]["action"] == [55] and "back" not in table["roles"]
    player = types.SimpleNamespace(info=READY, fired=[], send=lambda **d: sent.append(d) or True)
    g = SamGame(player, table)
    g.send(55, True)                            # PinMAME reads it as a button
    g.send(30, True)
    g.send(table["roles"]["select"][0], True)
    assert sent == [{"do": "key", "key": "slam", "down": True}, {"do": "switch", "n": 30, "down": True},
                    {"do": "key", "key": "select", "down": True}]


# -- the tab ---------------------------------------------------------------------
def test_the_tab_plays_a_whitestar_game(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "Player", T.FakePlayer)
    monkeypatch.setattr(C, "has_pinmame", lambda: True)
    monkeypatch.setattr(T.FakePlayer, "info", READY, raising=False)
    f, ns = tmp_path / "game.zip", "emulate_sam"
    f.write_bytes(b"x")
    with web_app(tmp_path, mfr="stern", era="whitestar") as w:
        monkeypatch.setenv("PAD_UI_NO_RIG", "0")
        assert w.window.tab_visible("Emulate SAM") and not w.window.tab_visible("Emulate")
        s = w.state(ns)
        assert s["file_label"] == "ROM zip" and "Whitestar" in s["intro"] and ".bin" not in s["file_tip"]
        w.run(w.window.sam_emulate_file_var.set, str(f))
        w.call(ns + ".toggle")
        p = T.FakePlayer.last
        p.event(p, "ready", READY)
        w.drain()
        assert w.state(ns)["board"] == "whitestar"
        assert not w.call(ns + ".key_down", "c") and not w.state(ns)["door"]       # no door switch
        del p.sent[:]
        for n in (53, 54, 55):
            assert w.call(ns + ".switch", n, True)
        assert p.sent == [{"do": "switch", "n": 53, "down": True}, {"do": "key", "key": "start", "down": True},
                          {"do": "key", "key": "slam", "down": True}]
        w.call(ns + ".toggle")
        for _ in range(100):
            w.drain()
            if not w.state(ns)["go_busy"]:
                break


def test_the_showcase_can_start_one():
    assert emulate_tabs.TABS[("stern", "whitestar")][0] == "emulate_sam"
