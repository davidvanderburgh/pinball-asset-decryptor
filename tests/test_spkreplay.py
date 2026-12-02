"""PAD-1806: spkreplay.py feeds a Spooky machine's game to a rig; a change the machine's game made itself waits
for the replayed game to make the same choice."""
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools", "spooky_emu"))
import spkreplay  # noqa: E402

RECORD = """[trace] 900 ms game 1 start at 1796217160 - rick_and_morty 2022.09.02, switches 0..255, spooky proc
[swstate] 900 ms closed 55
[sw] 1000 ms +62h
[mode] 1000 ms game event valid_playfield
[sw] 1100 ms -62h
[mode] 1300 ms game event ball_saved
[sw] 1307 ms -55h
[sw] 1700 ms +51h
"""


def test_only_the_games_own_doings_are_waited_for(tmp_path):
    rec = tmp_path / "switches.log"
    rec.write_bytes(RECORD.encode())
    evs, closed = spkreplay.plan(str(rec))
    assert closed == {55}
    why = spkreplay.causes(evs, spkreplay.game_events(str(rec)))
    # valid_playfield answered +62 (same ms): not a cause; the trough opening 7 ms after the ball save is
    assert why == [None, None, ("ball_saved", 1), None]



def test_an_early_coin_still_goes_in(tmp_path):
    """Halloween (not on free play): the coin went in 3 s before Start. Dropped with the old lead-in, the replayed
    game had no credit and sat in attract."""
    rec = tmp_path / "switches.log"
    rec.write_bytes(("[sw] 1000 ms +9h\n[sw] 1100 ms -9h\n[sw] 1200 ms +56h\n[sw] 1400 ms -56h\n"
                     "[sw] 4500 ms +87h\n" + RECORD.replace("900 ms", "5000 ms")).encode())
    table = tmp_path / "switches.json"
    table.write_text('{"switches": [{"name": "coinLeft", "n": 56, "group": "Cabinet"},'
                     ' {"name": "startButton", "n": 87, "group": "Cabinet"}, {"name": "leftFlipper", "n": 9}]}')
    coins, cabinet = spkreplay.table_switches(str(table))
    assert coins == {56} and cabinet == {56, 87}
    evs, _closed = spkreplay.plan(str(rec), coins)
    # the coin goes in 3 s before the lead-in: Halloween takes no Start while a coin counts in
    assert [(t, sw, on) for t, _k, sw, on in evs[:3]] == [(-200, 56, True), (0, 56, False), (4500, 87, True)]
    assert spkreplay.table_switches(str(tmp_path / "none.json")) == (set(), set())
    # Scooby-Doo: a coin pressed just before the lead-in and let go in it moves with its press
    rec.write_bytes(("[sw] 2900 ms +56h\n[sw] 3300 ms -56h\n[sw] 4500 ms +87h\n"
                     + RECORD.replace("900 ms", "5000 ms")).encode())
    evs, _closed = spkreplay.plan(str(rec), coins)
    assert [(t, sw, on) for t, _k, sw, on in evs[:3]] == [(-200, 56, True), (0, 56, False), (4500, 87, True)]


def test_an_answer_logged_just_before_its_switch_is_not_a_cause():
    """Scooby-Doo logs valid_playfield 1 ms before the +0 that set it off: waited on, +0 was held back 4 s a ball,
    and the replayed game could only log it once +0 came."""
    evs = [(50542, "sw", 0, True), (50700, "sw", 0, False)]
    assert spkreplay.causes(evs, [(50541, "valid_playfield", 1)]) == [None, None]
    assert spkreplay.causes(evs, [(50541, "shot_lit", 1)]) == [None, None]
    # Halloween's Unity game logs valid_playfield a frame before the switch's line: still the switch's answer
    assert spkreplay.causes(evs, [(50526, "valid_playfield", 1)]) == [None, None]
    # the ball save's trough opening, 7 ms on, still waits for it
    assert spkreplay.causes(evs, [(50535, "ball_saved", 1)]) == [("ball_saved", 1), ("ball_saved", 1)]


def test_a_button_is_never_the_games_doing(tmp_path):
    """Halloween starts its game as Start is let go: the release, 11 ms after the record's game start, waited for
    the replayed game to start - which it never did, Start held down."""
    evs = [(1000, "sw", 87, True), (1930, "sw", 87, False), (1935, "sw", 18, False)]
    events = [(1920, "ball_start", 1)]
    assert spkreplay.causes(evs, events) == [None, ("ball_start", 1), ("ball_start", 1)]
    assert spkreplay.causes(evs, events, cabinet={87}) == [None, None, ("ball_start", 1)]


def test_a_change_waits_for_the_replayed_game(tmp_path, monkeypatch):
    rec = tmp_path / "switches.log"
    rec.write_bytes(RECORD.encode())
    game = tmp_path / "pad_input_trace"
    fed = []

    class Rig:
        def __init__(self, slot):
            pass

        def ask(self, line):
            fed.append((time.monotonic(), line))
            return '{"ok": true}' if not line.startswith("rsw") else '"ok"'
    monkeypatch.setattr(spkreplay, "Rig", Rig)
    t0 = time.monotonic()

    def the_game_saves_the_ball():
        with open(game, "a") as f:
            f.write("[mode] 5 ms game event ball_saved\n")
    # the replayed game saves the ball 1.5 s after its time on the machine (1 s lead + 0.3 s)
    threading.Timer(2.8, the_game_saves_the_ball).start()
    game.write_bytes(b"")
    assert spkreplay.main([str(rec), "--ctl", str(tmp_path / "c"), "--state", str(tmp_path / "s"),
                           "--game-trace", str(game)]) == 0
    at = {line: t - t0 for t, line in fed}
    assert at["rsw 55 0"] >= 2.8                       # not before the replayed game's ball save
    # the record's clock waited with it: +51 still 393 ms after the trough opened
    assert 0.3 <= at["rsw 51 1"] - at["rsw 55 0"] <= 0.7


def test_the_replayed_games_mode_lines_are_copied_as_they_come(tmp_path, monkeypatch):
    """PAD-1807 on a Spooky rig: the card shows both mode logs while the game plays, from mode.live.log beside the
    state and the state's shift (the replayed game's start less the machine's)."""
    import json
    rec = tmp_path / "switches.log"
    rec.write_bytes(RECORD.encode())
    out = tmp_path / "out"
    out.mkdir()
    game = tmp_path / "pad_input_trace"
    game.write_bytes(b"[mode] 40100 ms attract\n[trace] 41000 ms game 1 start at 1 - rick_and_morty x\n"
                     b"[mode] 41100 ms game event valid_playfield\n[mode] 41300 ms game event ball_saved\n")
    seen = []

    class Rig:
        def __init__(self, slot):
            pass

        def ask(self, line):
            if line.startswith("rsw"):
                seen.append(json.load(open(out / "state")))
            return '"ok"'
    monkeypatch.setattr(spkreplay, "Rig", Rig)
    assert spkreplay.main([str(rec), "--ctl", str(out / "ctl"), "--state", str(out / "state"),
                           "--game-trace", str(game)]) == 0
    assert seen[-1]["shift"] == 41000 - 900
    live = (out / "mode.live.log").read_text().splitlines()
    assert [x.split(None, 1) for x in live][1:] == [["41100", "[pad] game event valid_playfield"],
                                                     ["41300", "[pad] game event ball_saved"]]
    # the rig's own folder (no card watching): nothing copied
    assert not (tmp_path / "mode.live.log").exists()


def test_one_moments_changes_go_to_the_board_together(tmp_path, monkeypatch):
    # a ball into Scooby-Doo's trough: four changes in one ms; fed apart, the game saw two frames
    rec = tmp_path / "switches.log"
    rec.write_bytes((RECORD + "[sw] 2000 ms +25h\n[sw] 2000 ms +29h\n[sw] 2000 ms -31h\n[sw] 2100 ms +30h\n").encode())
    fed = []

    class Rig:
        def __init__(self, slot):
            pass

        def ask(self, line):
            fed.append(line)
            return '{"ok": true}'
    monkeypatch.setattr(spkreplay, "Rig", Rig)
    assert spkreplay.main([str(rec), "--ctl", str(tmp_path / "c"), "--state", str(tmp_path / "s")]) == 0
    assert "rsw 25 1 29 1 31 0" in fed and fed[-1] == "rsw 30 1"


def test_no_game_trace_feeds_on_the_records_clock(tmp_path, monkeypatch):
    rec = tmp_path / "switches.log"
    rec.write_bytes(RECORD.encode())
    fed = []

    class Rig:
        def __init__(self, slot):
            pass

        def ask(self, line):
            fed.append((time.monotonic(), line))
            return '"ok"'
    monkeypatch.setattr(spkreplay, "Rig", Rig)
    t0 = time.monotonic()
    assert spkreplay.main([str(rec), "--ctl", str(tmp_path / "c"), "--state", str(tmp_path / "s")]) == 0
    at = {line: t - t0 for t, line in fed}
    assert at["rsw 55 0"] < 2.0
