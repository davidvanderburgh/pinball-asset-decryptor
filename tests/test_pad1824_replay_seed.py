"""PAD-1824: a replay of a machine game takes the machine's random picks and saved progress.

The first replay of a real game (PAD-1803) parted at Mystery Video's award. The mode plays its videos in turn from a
counter kept in saved progress, under the player's Insider login, and the runtime's random picks were clock-stirred.
Now each game draws one seed, the input trace writes it with the saved progress store and its owners at the game's
start, and replayplan.py hands them to the rig before it boots.
"""

import os
import re
import sys

from pinball_decryptor.core import flight_record as F
from pinball_decryptor.core import machine_replay as mr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "spike2_emu")
sys.path.insert(0, RIG)
import replayplan  # noqa: E402

LOGIN = "u67c866452cb84a1f8e0ad78cc096fbfd"
GAME = [
    "[trace] 77579 ms game 1 start at 1796176494 - godzilla_le 1.16, switches 1..98",
    "[swstate] 77579 ms closed 33,36",
    "[picks] 77579 ms seed 5eed1824 counts 159 0 0 0 clips 10:1",
    "[saved] 77579 ms %s vm_mystery:next 3" % LOGIN,
    "[saved] 77579 ms p2 shared:bay_run_best 1",
    "[owner] 77579 ms 1 %s" % LOGIN,
    "[sw] 80000 ms +63h",
    "[owner] 90579 ms 2 u00000000000000000000000000000002",
    "[picks] 95000 ms seed 0badc0de",
    "[saved] 140000 ms %s vm_mystery:next 4" % LOGIN,       # a later game's store: not the one this began with
    "[trace] 150000 ms game 1 over scores 15960 0 0 0",
]


def _text(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf8", newline="") as f:
        return f.read()


def test_the_plan_carries_the_seeds_owners_and_the_store_as_the_game_began():
    p = replayplan.plan(GAME)
    assert p["plan"] == ("seed 0x5eed1824 counts 159 0 0 0 clips 10:1\n"
                         "seed 0x0badc0de\n"
                         "owner 0 1 %s\n"
                         "owner 13000 2 u00000000000000000000000000000002\n" % LOGIN)
    assert p["store"] == "%s vm_mystery:next 3\np2 shared:bay_run_best 1\n" % LOGIN
    assert (p["seeds"], p["owners"], p["saved"]) == (2, 2, 2)


def test_an_older_trace_hands_nothing_and_takes_a_stale_plan_away(tmp_path):
    rec, dump = tmp_path / "rec", tmp_path / "dump"
    rec.mkdir()
    dump.mkdir()
    (rec / "switches.log").write_text("\n".join(l for l in GAME if not mr.START_STATE.match(l)) + "\n")
    (dump / "pad_replay_plan").write_text("seed 0x1\n")
    (dump / "pad_replay_plan.used").write_text("seed 0x2\n")
    (dump / "pad_saved_progress").write_text("p1 a:b 1\n")
    said = replayplan.write(str(rec), str(dump))
    assert "has no seed" in said
    assert sorted(os.listdir(dump)) == ["pad_saved_progress"]       # the rig's own store is left alone


def test_a_recorded_game_hands_the_rig_its_plan_and_store(tmp_path):
    rec, dump = tmp_path / "rec", tmp_path / "dump"
    rec.mkdir()
    dump.mkdir()
    (rec / "switches.log").write_text("\n".join(GAME) + "\n")
    (dump / "pad_replay_plan.used").write_text("seed 0x2\n")
    said = replayplan.write(str(rec), str(dump))
    assert said == ("the machine's random picks (2 seeds) and saved progress as the game began (2 lines, 2 owner "
                    "changes) handed to the rig")
    assert (dump / "pad_replay_plan").read_text().startswith("seed 0x5eed1824 ")
    assert (dump / "pad_saved_progress").read_text() == replayplan.plan(GAME)["store"]
    assert not (dump / "pad_replay_plan.used").exists()


def test_the_rig_scripts_hand_the_plan_over_before_the_game_boots():
    for script in (("tools", "spike2_emu", "replayrun.sh"), ("tools", "spike3_emu", "s3replay.sh")):
        assert "replayplan.py" in _text(*script), script


def test_the_flight_record_carries_the_seed():
    """The seed is mark 15: 12 to 14 are pad-rec.so's crash and hang marks."""
    assert F.MARK_SEED == 15 and F.MARKS[14] == "hang over" and F.MARKS[15] == "seed"
    assert "MARK_HANG_OVER 14" in _text("pinball_decryptor", "resources", "remote", "pad-rec.c")
    assert "rec_mark(15 /* the game's seed" in _text("tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
    from tests.test_flight_record import flight_game
    s = F.parse(flight_game())[0]
    s.events.append(F.Event(1000, F.MARK, F.MARK_SEED, 0x5eed1824, 1, 0))     # the game's start, 6000 ms on mode.log
    lines = F.trace_text(s).splitlines()
    assert lines[:2] == ['[trace] 6000 ms game 1 start at 1796176100 - godzilla_le 1.16, switches 1..41',
                         '[swstate] 6000 ms closed 26']
    assert '[picks] 6000 ms seed 5eed1824' in lines


def test_a_flight_game_takes_the_traces_start_state():
    G = mr.Game if hasattr(mr, "Game") else None
    trace = mr.games_in("\n".join(GAME) + "\n")[0]
    flight = trace._replace(lines=[l for l in trace.lines if not mr.START_STATE.match(l)][:2]
                            + ["[picks] 77579 ms seed 5eed1824"] + [l for l in trace.lines
                                                                   if not mr.START_STATE.match(l)][2:])
    assert G is None or isinstance(trace, G)
    got = mr._with_start_state(flight, trace).lines
    assert got[:2] == GAME[:2]
    state = [l for l in GAME if mr.START_STATE.match(l)]         # all of them, each at its own time
    assert got[2:2 + len(state)] == state
    assert sum(1 for l in got if l.startswith("[picks] ")) == 2
    assert mr._with_start_state(flight, None) is flight
    assert mr.has_start_state(trace) and mr.has_start_state(flight)
    assert not mr.has_start_state(flight._replace(lines=[l for l in flight.lines if not l.startswith("[picks]")]))
    assert not mr.has_start_state(None)


def test_a_different_pick_after_a_recorded_seed_says_the_game_had_gone_another_way(tmp_path):
    from tests.test_pad1803_replay_rig_faults import _machine_game
    _mr, g, mine = _machine_game(tmp_path)
    seeded = g._replace(lines=g.lines[:2] + ["[picks] %d ms seed 5eed1824" % g.start_ms] + g.lines[2:])
    at = g.start_ms + 64477
    pick = "MYSTERY VIDEO: a mystery award plays %s"
    d = mr.divergence(mine + [(at, "MYSTERY VIDEO", pick % "gz_bay_run")], seeded,
                      mine + [(at, "MYSTERY VIDEO", pick % "gz_tokyo_twilight")], seeded)
    assert d["random"]["recorded"] is True
    assert ("gz_bay_run on the machine, gz_tokyo_twilight on the replay. The machine's trace carried its random "
            "picks and saved progress, so the game had already gone another way before it.") in mr.summary(d)


def test_the_replays_own_word_on_its_plan_is_not_compared():
    for line in ("replay: the game's random picks come from the machine's seed 5eed1824",
                 "replay: /dump/pad_replay_plan: 1 seed(s), 1 owner(s)",
                 "saved progress: SAVED PROGRESS reads Clear, but this is a replay of a machine game: the machine's "
                 "saved progress it was handed is kept"):
        assert mr._NOISE.search(line), line


def test_the_runtime_plays_the_handed_plan():
    src = _text("tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
    assert '#define RPLAN_FILE "/dump/pad_replay_plan"' in src
    assert "const char *o = rplan_owner(p);" in src                  # the machine's login owns the replay's store
    gate = src.index("if (v == SAVED_CLEAR) {")
    assert "if (rplan_n_seeds) {" in src[gate:gate + 400]           # a Clear row does not wipe the handed store
    # each picker draws from a stream of its own, from the game's seed
    for stream in ("RAND_CLIPS", "RAND_SOUNDS", "RAND_JUKE"):
        assert re.search(r"#define %s\s+0x?[0-9a-f]*" % stream, src), stream
    assert '"[picks] %u ms seed %08x%s"' in src


def test_the_sdk_guide_says_what_the_trace_carries():
    doc = _text("tools", "spike2_emu", "modes", "sdk", "MODE_SDK.md")
    assert "**Random picks and saved progress (PAD-1824).**" in doc
    assert "pad_replay_plan.used" in doc
