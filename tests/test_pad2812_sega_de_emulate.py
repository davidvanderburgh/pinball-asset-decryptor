"""PAD-2812: the Emulate tab on Sega and Data East - the ROM zips, the switch names read from each
display, the two kinds of ball trough, an early Start, the buttons, and the tab."""

import struct
import types
import zipfile

import pytest

from pinball_decryptor.core import gamepad
from pinball_decryptor.plugins.pinmame_classic import data_east as D
from pinball_decryptor.plugins.pinmame_classic import de_switches as S
from pinball_decryptor.plugins.pinmame_classic import sam_play as P
from pinball_decryptor.plugins.pinmame_classic import sound_chips, sound_pipeline
from pinball_decryptor.plugins.pinmame_classic import whitestar as W
from pinball_decryptor.plugins.pinmame_classic import whitestar_play_log as L
from pinball_decryptor.plugins.pinmame_classic import whitestar_switches as WS
from pinball_decryptor.plugins.pinmame_classic.sam_switches import BallPath, SwitchMap
from pinball_decryptor.webui import emulate_sam_core as C
from pinball_decryptor.webui import emulate_tabs
from pinball_decryptor.webui.gamepad_inapp import SamGame
from tests import test_pad2512_sam_emulate as T
from tests.webui_harness import web_app

CABINET = {1: "PLUMB BOB TILT", 2: "4TH COIN", 3: "CREDIT BUTTON", 4: "RIGHT COIN", 5: "CENTER COIN", 6: "LEFT COIN",
           7: "SLAM TILT"}
THREE = {**CABINET, 10: "OUTHOLE", 11: "TROUGH #1 (LEFT)", 12: "TROUGH #2", 13: "TROUGH #3 (RIGHT)",
                         14: "SHOOTER LANE", 30: "LEFT FLIPPER E.O.S.", 31: "RIGHT FLIPPER E.O.S."}
SIX = {**CABINET, **{n: "TROUGH #%d" % (n - 8) for n in range(9, 16)}}
SIX.update({16: "SHOOTER LANE", 17: "RAMP", 63: "LEFT END OF STROKE", 64: "RIGHT END OF STROKE"})
COILS = {1: "LOCK OUT", 2: "BALL EJECT", 9: "KICKBACK", 12: "AUTOBALL LAUNCH"}


def program(rows, names, coils=None, bank=1):
    """A made-up display program: the texts and the pointers to them, as the CPU of a
    display with *rows* rows of dots has them."""
    fmt, far = {16: ("<H", False), 32: (">H", False), 64: (">I", True)}[rows]
    data, base, where = bytearray(0x10000), bank * S.BANK, {}
    shift = 0 if far else S.BANK - base
    at = base + 0x200

    def table(texts, prefix=""):
        nonlocal at
        for t in dict.fromkeys(texts):
            if t not in where:
                where[t] = at + shift
                raw = (prefix + t).encode() + b"\0"
                data[at:at + len(raw)] = raw
                at += len(raw)
        at += at % 2
        for t in texts:
            data[at:at + struct.calcsize(fmt)] = struct.pack(fmt, where[t])
            at += struct.calcsize(fmt)

    table(["NONE"] + [names.get(n, "%d NOT USED" % n if n % 2 else "NOT USED") for n in range(1, 65)])
    if coils is not None:
        texts = ["ROW %d" % k for k in range(max(S.COIL_ROWS) + 1)]
        for k, n in S.COIL_ROWS.items():
            texts[k] = coils.get(n, "COIL %d" % n)
        texts[S.KNOCKER_ROW] = "KNOCKER"
        table(texts, "COIL: ")
    return bytes(data)


def de_zip(path, romset="stwr_104", names=SIX, coils=COILS, without=()):
    """A zip with *romset*'s chips by name, none of them the real thing."""
    _title, _year, _parent, files, rows, own = D.ROMSETS[romset]
    data = program(rows, names, coils)
    with zipfile.ZipFile(path, "w") as z:
        for i in files:
            name = D.ROMS[i][0]
            if name in without:
                continue
            if rows == 64 and i in own:
                chip = data[1::2] if i == own[0] else data[0::2]
            else:
                chip = data if i == own[0] else b"\1" * 64
            z.writestr(name, chip)
    return str(path)


# -- the zip ---------------------------------------------------------------------
@pytest.mark.parametrize("romset, rows", [("tmnt_104", 16), ("stwr_104", 32), ("batmanf", 64)])
def test_a_changed_zip_is_known_and_its_switches_are_read(tmp_path, romset, rows):
    f = de_zip(tmp_path / "my own.zip", romset, THREE if rows == 16 else SIX)
    assert W.identify(f) is None
    game = P.open_game(f)
    assert isinstance(game, P.DataEastGame) and game.match.romset == romset and not game.match.exact
    assert D.display(f, game.match)[0] == rows and C.supported_file(f)
    m = game.stage(str(tmp_path / "roms"))
    assert m.read and m.names[1] == "PLUMB BOB TILT"
    if rows == 16:
        assert (m.trough, m.lane) == ((13, 12, 11), 14)
        assert m.path == BallPath(2, 12, outhole=10, outhole_kick=1, game_on=23)
        assert game.flippers == {30: 84, 31: 82}
    else:
        assert (m.trough, m.lane) == ((14, 13, 12, 11, 10, 9), 16)
        assert m.path == BallPath(2, 12, lock_out=1, release=15, game_on=23)


def test_a_zip_with_a_chip_missing_says_which(tmp_path):
    gone = D.ROMS[D.ROMSETS["stwr_104"][3][-1]][0]
    game = P.open_game(de_zip(tmp_path / "s.zip", without=(gone,)))
    assert gone in game.why and not C.supported_file(str(tmp_path / "s.zip"))


def test_a_program_that_cant_be_read_has_the_usual_switches():
    assert S.read(b"\0" * 0x8000, 16) == S.THREE and S.read(b"\0" * 0x8000, 32) == S.SIX
    m = S.read(program(32, SIX), 32)                    # the switches, and no table of coils
    assert m.read and m.path == S.SIX.path


def test_a_game_with_no_launcher_coil_has_a_plunger():
    assert S.read(program(32, SIX, {1: "LOCK OUT"}), 32).path.launch == 0


def test_the_two_boards_tables_share_no_program():
    """A zip is known by the names of its chips, so no name may mean two boards."""
    def own(table):
        return {table.roms[i][0] for r in table.romsets for i in table.own(r)}
    assert not own(W.TABLE) & own(D.TABLE)
    sega = {t.split(" (")[0] for t, *_ in W.ROMSETS.values()}
    assert {"The X-Files", "South Park", "Twister"} <= sega


def test_a_sega_game_with_five_switches_and_a_vuk():
    """South Park names its trough's last switch with the coil behind it."""
    from tests.test_pad2809_whitestar_emulate import display_chip
    names = {n: "5-BALL TROUGH #%d" % (n - 9) for n in range(10, 14)}
    names.update({14: "5-BALL TROUGH #5 VUK OPTO", 15: "5-BALL STACKING OPTO", 16: "SHOOTER LANE", 54: "START BUTTON",
                  56: "PLUMB BOB TILT"})
    m = WS.read(display_chip(names))
    assert m.read and m.trough == (14, 13, 12, 11, 10) and m.lane == 16


# -- the balls --------------------------------------------------------------------
def balls(m):
    now, closed = T.Clock(), set()
    b = P.Balls(m.trough, m.lane, lambda n, on: (closed.add if on else closed.discard)(n), now,
                release=m.path.release, outhole=m.path.outhole)
    b.fill()

    def after(seconds=0.25):
        now.t += seconds
        b.tick()
        return sorted(closed)
    return b, after


def test_six_balls_go_through_the_release_switch():
    b, after = balls(S.SIX)
    assert after() == [9, 10, 11, 12, 13, 14]
    assert not b.kick()                                 # nothing waits for the kicker yet
    assert b.lock_out() and not b.lock_out()
    assert after() == [10, 11, 12, 13, 14, 15]                       # the rest roll down
    assert b.kick() and b.launch() is False
    assert 16 in after() and 15 not in after()
    assert b.launch() and b.in_play == 1 and 16 not in after()
    assert b.drain() and after() == [9, 10, 11, 12, 13, 14]


def test_three_balls_drain_through_the_outhole():
    b, after = balls(S.THREE)
    assert after() == [11, 12, 13] and b.kick() and len(after()) == 3 and b.in_lane
    b.launch()
    assert b.drain() and 10 in after()
    assert len(after()) == 3                            # it stays there until the coil fires
    assert b.outhole_kick() and not b.outhole_kick()
    assert after() == [11, 12, 13]


# -- Start -----------------------------------------------------------------------
def game(path, keymap=P.DE_KEYS, flippers=None):
    now = T.Clock()
    g = P.Game(T.Lib(), SwitchMap(SIX, S.SIX.trough, 16, True, path), [].append, P.Sound(muted=True), now,
               keymap=keymap, path=path, flippers=flippers)
    pressed, was = [], [set()]

    def run(seconds):
        for _ in range(int(seconds * 20)):
            now.t += 0.05
            g.step()
            pressed.extend((round(now.t - g.began, 1), k) for k in sorted(g.keys - was[0]))
            was[0] = set(g.keys)
        return pressed
    return g, run


def press(g, run, key):
    g.command({"do": "key", "key": key, "down": True})
    run(0.2)
    g.command({"do": "key", "key": key, "down": False})
    run(0.2)


def starts(pressed):
    return [t for t, k in pressed if k == P.DE_KEYS["start"]]


def test_an_early_start_is_pressed_again_with_its_coin():
    g, run = game(S.SIX.path)
    run(1)
    press(g, run, "coin")
    press(g, run, "start")
    pressed = run(8.5)
    again = [k for t, k in pressed if t > 5]
    assert again == [P.DE_KEYS["coin"], P.DE_KEYS["start"]]
    g.coils.append(23)                                  # the flippers' relay: the game has begun
    assert len(starts(run(40))) == 2


def test_a_start_the_game_took_is_not_pressed_again():
    """A game kicks its ball up to 5 s after Start; another press would add a player."""
    g, run = game(S.SIX.path)
    run(12)
    press(g, run, "start")
    run(5)
    g.coils.append(2)
    assert len(starts(run(40))) == 1


def test_a_late_start_waits_longer():
    """Jurassic Park takes 12 s to serve its ball."""
    g, run = game(S.SIX.path)
    run(25)
    press(g, run, "start")
    assert len(starts(run(12))) == 1
    assert len(starts(run(3))) == 2


def test_the_other_boards_repeat_start_without_coins():
    g, run = game(BallPath(), keymap=P.WHITESTAR_KEYS)
    run(1)
    press(g, run, "coin")
    press(g, run, "start")
    keys = [k for t, k in run(4.2) if t > 3]
    assert keys == [P.WHITESTAR_KEYS["start"]]


# -- the buttons and the sounds ----------------------------------------------------
def test_each_button_has_a_key_and_the_flippers_are_pinmames():
    assert set(P.DE_BUTTONS.values()) <= set(P.DE_KEYS)
    assert not {"door", "back", "minus"} & set(P.DE_KEYS)
    g, run = game(S.SIX.path, flippers={63: 84, 64: 82})
    g.command({"do": "switch", "n": 63, "down": True})
    assert g.wanted.get(84) and 63 not in g.wanted


def test_the_board_has_one_table_of_sounds(monkeypatch):
    """No byte chooses a table, so a high number is a sound like any other."""
    e = types.SimpleNamespace(commands=[(0, 0xFD)], stem="x", is_song=False)
    rec = types.SimpleNamespace(seconds=1, entries=(e,))
    monkeypatch.setattr(sound_chips, "read_board", lambda p: types.SimpleNamespace(entries={0: e}))
    monkeypatch.setattr(sound_pipeline, "_names", lambda board: {"audio/sounds/u17_000000.wav": rec})
    assert [d["f"] for d in L.Heard("x.zip", one_table=True).feed([0xFD])] == ["u17_000000"]
    assert L.Heard("x.zip").feed([0xFD]) == []


READY = {"title": "Example (1.00)", "board": "de", "trough": [14, 13, 12, 11, 10, 9, 15], "lane": 16, "kicks": [2, 12],
         "buttons": {str(n): k for n, k in P.DE_BUTTONS.items()}, "names": {str(n): t for n, t in SIX.items()}}


def test_a_controller_presses_what_the_board_has():
    roles = SamGame.of(READY)["roles"]
    assert {"start", "coin", "select", "plus", "left", "right"} <= set(roles)
    assert not {"back", "minus"} & set(roles)


# -- the tab ---------------------------------------------------------------------
@pytest.mark.parametrize("maker, word, board", [("sega", "Sega", "whitestar"), ("data_east", "Data East", "de")])
def test_the_tab_plays_the_makers_game(tmp_path, monkeypatch, maker, word, board):
    from pinball_decryptor.core.registry import get_manufacturer
    assert emulate_tabs.TABS[(maker, "")][0] == "emulate_sam" and gamepad.supports(get_manufacturer(maker))
    ready = dict(READY, board=board)
    monkeypatch.setattr(C, "Player", T.FakePlayer)
    monkeypatch.setattr(C, "has_pinmame", lambda: True)
    monkeypatch.setattr(T.FakePlayer, "info", ready, raising=False)
    f, ns = tmp_path / "game.zip", "emulate_sam"
    f.write_bytes(b"x")
    with web_app(tmp_path, mfr=maker) as w:
        monkeypatch.setenv("PAD_UI_NO_RIG", "0")
        assert w.window.tab_visible("Emulate SAM") and not w.window.tab_visible("Emulate")
        s = w.state(ns)
        assert s["file_label"] == "ROM zip" and word in s["intro"] and "Stern" not in s["intro"]
        w.run(w.window.sam_emulate_file_var.set, str(f))
        w.call(ns + ".toggle")
        p = T.FakePlayer.last
        p.event(p, "ready", ready)
        w.drain()
        assert w.state(ns)["board"] == board
        assert not w.call(ns + ".key_down", "c") and not w.state(ns)["door"]       # no door switch
        del p.sent[:]
        assert w.call(ns + ".switch", 3, True) and w.call(ns + ".switch", 17, True)
        assert not w.call(ns + ".switch", 15, True)                                 # the balls' own
        assert p.sent == [{"do": "key", "key": "start", "down": True}, {"do": "switch", "n": 17, "down": True}]
        w.call(ns + ".toggle")
        for _ in range(100):
            w.drain()
            if not w.state(ns)["go_busy"]:
                break


def test_capcom_has_no_emulate_tab():
    from pinball_decryptor.core.registry import get_manufacturer
    assert not get_manufacturer("capcom").capabilities.emulate_sam
