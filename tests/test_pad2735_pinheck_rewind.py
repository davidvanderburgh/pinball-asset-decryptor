"""Rewind in a pinHeck game (PAD-2735): a picture puts every model back, and
can be used more than once. The games themselves are not in the repo, so this
runs the picture code over a machine built from the real models."""
import array
import collections
import types

from tools.pinheck_emu import rewind
from tools.pinheck_emu.board import Board
from tools.pinheck_emu.pic32 import Pic32


class Clip:
    def __init__(self, samples):
        self.samples, self.pos = samples, 0


def _machine():
    pic = Pic32(bytes(64), chipkit=False)
    board = Board(pic)
    m = types.SimpleNamespace(pic=pic, link=types.SimpleNamespace(packets=[b"a"]), board=board,
                              balls=None, av=None, sound=types.SimpleNamespace(channels={1: Clip(array.array("h", [1, 2]))}),
                              lamps=None, outputs=None, now=10000)
    m._now = lambda: m.now
    return m


def test_a_picture_puts_everything_back_twice():
    m = _machine()
    m.pic.mu.mem_write(0x100, b"before")
    m.board.set(9, True)
    matrix, samples = m.board.matrix, m.sound.channels[1].samples
    pic = rewind.Picture(m)
    for _ in range(2):
        m.pic.mu.mem_write(0x100, b"after!")
        m.board.set(9, False)
        m.board.set(20, True)
        m.link.packets.append(b"b")
        m.sound.channels[1].pos = 2
        m.pic.sfr[4] = 7
        pic.put_back(m)
        assert bytes(m.pic.mu.mem_read(0x100, 6)) == b"before"
        assert m.board.matrix == {9} and m.board.matrix is matrix      # hooks keep pointing at it
        assert m.link.packets == [b"a"] and m.pic.sfr[4] == 0
        assert m.sound.channels[1].pos == 0 and m.sound.channels[1].samples is samples
        assert isinstance(m.pic.sfr, collections.defaultdict)


def test_back_picks_ten_seconds_and_then_further():
    m = _machine()
    h = rewind.History(m)
    for m.now in range(10000, 31000, 1000):
        h.tick()
    assert [p.ms for p in h.pictures] == [10000, 15000, 20000, 25000, 30000]
    m.now = 31000
    assert h.ready() and h.back() == 11000
    m.now = 20100
    assert h.back() == 10100 and len(h.pictures) == 1
    m.now = 10100
    assert not h.ready() and h.back() == 0
