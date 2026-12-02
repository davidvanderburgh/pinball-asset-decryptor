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
