"""PAD-2323: a Send that replaces a program still running on the machine.

DoomWalrus666's Godzilla on 1.16 was sent a 1.17 image: "open /games/godzilla_pro/conagent: text file busy", twice.
Holding the game doesn't stop Stern's Insider Connected agent (its own loop starts it again within a second), and the
kernel refuses to open a running program for writing.  A program on the game partition changes in a copy renamed
over it, as system files do; everything else there still changes in place.  scripts/proof_pad2323_busy.py runs the
same Send code against a real kernel."""
import pytest

from pinball_decryptor.core import remote_send as R
from tests.test_remote_send import (NEW_ROOT, NEW_VERSION, SSH_ROOT, STOCK_GAMES, FakeTarget, FullMachine, as_machine,
                                    build_games, make_plan, patched)
from tests.test_send_pieces import PieceMachine, rnd

AGENT = "/games/kingkong/conagent"
OLD_AGENT = R.ELF + rnd(70000, 1)
NEW_AGENT = patched(OLD_AGENT, 66000, b"version 1.17") + b"longer"
OLD_GAME, NEW_GAME = R.ELF + rnd(3000, 2), R.ELF + rnd(3100, 3)


def with_programs(games, agent, game):
    return dict(games, **{"kingkong/conagent": ("file", agent, {"mode": 0o755, "block": 700}),
                          "kingkong/game": ("file", game, {"mode": 0o755, "block": 800})})


OLD = with_programs(STOCK_GAMES, OLD_AGENT, OLD_GAME)
NEW = with_programs(NEW_VERSION, NEW_AGENT, NEW_GAME)


class _Kernel:
    """ETXTBSY: a running program can't be opened for writing; renaming a new file over it is fine."""

    running = (AGENT,)
    seen = True             # False: caught between two starts, so the scan of running programs misses it

    def _running(self, path):
        if path in self.running:
            raise OSError("open %s: text file busy" % path)

    def in_use(self):
        return set(self.running) if self.seen else set()

    def copy_pieces(self, copies):
        for c in copies:
            self._running(c[2])
        return super().copy_pieces(copies)


class Delta(_Kernel, FullMachine):
    pass


class Pieces(_Kernel, PieceMachine):
    pass


@pytest.mark.parametrize("seen", [True, False])
@pytest.mark.parametrize("kind", [Delta, Pieces])
def test_a_full_send_replaces_a_program_that_is_running(kind, seen):
    m = kind(games=OLD, root=SSH_ROOT)
    m.seen = seen
    R.sync(FakeTarget(NEW, NEW_ROOT), m)
    assert m.view(R.GAMES) == as_machine(NEW)
    assert m.fs[AGENT][2] == 0o755
    assert ("copy", AGENT) in m.events and ("mv", AGENT) in m.events
    assert ("copy", "/games/kingkong/image.bin") not in m.events       # data still changes in place
    assert not any(p.endswith(R.TMP_TAG) for p in m.fs)
    assert m.rebooted


def _used(games):
    return sum(len(e[1]) for e in games.values() if e[0] == "file")


def test_the_running_programs_copy_is_in_the_room_checked_before_anything_changes():
    m = Pieces(games=OLD, root=SSH_ROOT, free=_used(OLD) + R.SPARE + 1000)
    before = m.view(R.GAMES)
    with pytest.raises(R.NoGameRoom, match="Nothing was changed"):
        R.sync(FakeTarget(NEW, NEW_ROOT), m)
    assert m.view(R.GAMES) == before


def test_a_program_that_does_not_run_still_goes_in_place_without_room_for_a_copy():
    m = Pieces(games=OLD, root=SSH_ROOT, free=_used(OLD) + R.SPARE + 1000)
    m.running = ()
    R.sync(FakeTarget(NEW, NEW_ROOT), m)
    assert m.view(R.GAMES) == as_machine(NEW)
    assert ("copy", AGENT) not in m.events


def test_a_running_program_the_scan_missed_and_no_room_says_so_plainly():
    m = Pieces(games=OLD, root=SSH_ROOT, free=_used(OLD) + R.SPARE + 1000)
    m.seen = False
    with pytest.raises(R.SendError, match="conagent is running on the machine and there isn't room"):
        R.sync(FakeTarget(NEW, NEW_ROOT), m)


def _quick():
    video = {"kingkong/video.mp4": ("file", b"v" * (9 << 20), {"block": 300, "mtime": 9})}
    return OLD, with_programs(dict(build_games(), **video), NEW_AGENT, OLD_GAME)


@pytest.mark.parametrize("kind", [Delta, Pieces])
def test_a_quick_send_short_of_room_replaces_a_running_program_too(kind):
    src, out = _quick()
    m = kind(games=src, free=_used(src) + R.SPARE + (1 << 20))
    m.fs["/games/kingkong/video.mp4"] = ("file", b"w" * (9 << 20), 0o644)
    m._free += 9 << 20
    R.send(make_plan(dict(src, **{"kingkong/video.mp4": ("file", b"w" * (9 << 20), {"block": 80})}), out,
                     {"/games/kingkong/image.bin": [(0x100, 4)]}), m)
    assert m.view(R.GAMES) == as_machine(out)
    assert ("mv", AGENT) in m.events and ("copy", "/games/kingkong/video.mp4") not in m.events


def test_a_script_put_over_a_running_program_is_seen_by_what_the_machine_has():
    new = with_programs(NEW_VERSION, b"#!/bin/sh\nexec true\n", OLD_GAME)
    m = Pieces(games=OLD, root=SSH_ROOT)
    R.sync(FakeTarget(new, NEW_ROOT), m)
    assert m.view(R.GAMES) == as_machine(new)
