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


def test_a_quoted_answer_counts_too():
    evs = _evs((100, 74, False), (400, 79, True))
    rig = _Rig('"ok 3 72,73,74 79"\n')                              # sppctl.py answers in JSON
    kicks = boardreplay.Ejects(rig, evs)
    assert kicks.due([evs[0]])
    rig.answer = '"ok 4 72,73,74 79"\n'
    assert not kicks.due([evs[0]])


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


def test_a_network_boards_eject_counts_too(tmp_path):
    """Bon Jovi's boards are on a network (PAD-2516): its trough coil counts as a serial board's does."""
    import io
    import json
    bof = os.path.join(os.path.dirname(HERE), "tools", "bof_emu")
    sys.path.insert(0, bof)
    try:
        import bofhw
        import bofnet
    finally:
        sys.path.remove(bof)
    with open(os.path.join(bof, "profiles", "bonjovi.json"), encoding="utf-8") as f:
        profile = json.load(f)
    emu = bofhw.Emulator(str(tmp_path), profile, io.StringIO())
    emu.set_replay(True)
    net = bofnet.NetBoards(emu, "127.77.9.")
    before = emu.in_trough
    net.fired(profile["trough_eject_driver"], 0, "fired")
    net.fired(profile["launch_driver"], 0, "fired")
    assert emu.ejects == 1 and emu.in_trough == before      # counted; the record moves the ball


class _Board:
    """A board whose game reads its switches only every so often: here when the test says so."""

    def __init__(self, tells=True):
        self.read, self.tells = True, tells

    def ask(self, line):
        assert line == "read"
        return '{"read": %s}' % str(self.read).lower() if self.tells else "err unknown command\n"


def test_the_next_change_waits_until_the_game_has_read_the_last():
    board = _Board()
    reads = boardreplay.Reads(board)
    assert reads.late(0) == 0                       # nothing fed yet
    reads.fed(1000)
    board.read = False
    assert reads.late(1020) is None and reads.late(1900) is None
    board.read = True
    assert reads.late(1950) == 950                  # the changes after it move by this much
    assert reads.late(1960) == 0
    reads.fed(2000)
    assert reads.late(2000 + boardreplay.READ_MS) == 0      # in time: nothing moves


def test_a_change_the_game_never_reads_is_given_up_on_both_clocks():
    board = _Board()
    reads = boardreplay.Reads(board)
    reads.fed(0)
    board.read = False
    assert reads.late(boardreplay.WAIT_MS + 1) is None       # 4x: the game's four seconds are one real one
    reads.real -= boardreplay.WAIT_MS / 1000.0 + 1
    assert reads.late(boardreplay.WAIT_MS + 1) > 0


def test_a_board_that_cannot_tell_what_was_read_holds_nothing():
    reads = boardreplay.Reads(_Board(tells=False))
    reads.fed(0)
    assert reads.late(5) == 0
