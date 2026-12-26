"""A replayed ball leaves the trough only once the replayed game has kicked it out (PAD-2376)."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools", "replay"))
import boardreplay  # noqa: E402

TROUGH, LANE = {72, 73, 74}, 79


def _evs(*rows):
    return [(t, "sw", n, on) for t, n, on in rows]


class _Rig:
    def __init__(self, answer="ok 3 72,73,74 79\n"):
        self.answer = answer

    def ask(self, line):
        assert line == "ejects"
        return self.answer


def test_the_trough_change_before_each_ball_in_the_lane_is_an_eject():
    evs = _evs((100, 74, False), (150, 73, False), (400, 79, True), (900, 79, False),
               (9000, 74, True),                                    # the drain
               (20000, 74, False), (20300, 79, True))
    assert boardreplay.ejects(evs, TROUGH, LANE) == {100, 20000}


def test_a_trough_that_opened_long_before_is_another_ball():
    evs = _evs((100, 74, False), (5000, 79, True))
    assert boardreplay.ejects(evs, TROUGH, LANE) == {5000}


def test_the_change_waits_for_the_games_own_eject():
    evs = _evs((100, 74, False), (400, 79, True), (9000, 73, False), (9300, 79, True))
    rig = _Rig()
    kicks = boardreplay.Ejects(rig, evs)
    assert kicks.due([evs[0]])
    rig.answer = "ok 4 72,73,74 79\n"
    assert not kicks.due([evs[0]])
    kicks.fed([evs[0]])
    assert not kicks.due([evs[1]])
    kicks.fed([evs[1]])
    assert kicks.due([evs[2]])                                      # the second ball needs its own
    rig.answer = "ok 5 72,73,74 79\n"
    assert not kicks.due([evs[2]])


def test_a_board_that_counts_no_ejects_holds_nothing():
    evs = _evs((100, 74, False), (400, 79, True))
    for answer in ("err ejects?\n", "", None, "ok 0 72,73 None\n"):
        assert not boardreplay.Ejects(_Rig(answer), evs).due([evs[0]])


def test_both_boards_count_the_games_ejects():
    root = os.path.dirname(HERE)
    for rel in ("bof_emu/bofhw.py", "pb_emu/pbfast.py"):
        with open(os.path.join(root, "tools", rel), encoding="utf-8") as f:
            text = f.read()
        assert "self.ejects += 1" in text and 'words[0] == "ejects"' in text, rel
