"""The live check of the JJP LED channel -> page/triplet rule (PAD-1927).

A fake game: a writable data segment holding a pointer to a heap block laid
out like LampBuffer's colour buffer (lamp colour at 3*channel, Wonka's byte
order), and LED pages built from it by the rule.  The check must find that
block with no symbol, in the right byte order, and pass the rule while the
off-by-one and wrong-page-size controls fail.
"""

import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "jjp_emu"))

import jjpdevices as jd  # noqa: E402

DATA, DATA_SIZE = 0x600000, 0x100
HEAP, DECOY = 0x2000000, 0x2100000
WONKA_ORDER = (1, 2, 0)


class FakeElf:
    segments = [(0x400000, 0, 0x1000, 0x1000, 5), (DATA, 0, DATA_SIZE, DATA_SIZE, 6)]


class FakeMem:
    def __init__(self, regions):
        self.regions = regions

    def read(self, addr, n):
        for base, buf in self.regions.items():
            if base <= addr and addr + n <= base + len(buf):
                return bytes(buf[addr - base:addr - base + n])
        raise OSError(addr)


def colour(c):
    return bytes(((c * 37) % 251 + 1, (c * 91) % 241 + 1, (c * 13) % 239 + 1))


def render_buffer(channels, dark=()):
    """A colour buffer: the page byte order (R, G, B) stored as Wonka's."""
    buf = bytearray(3 * (max(channels) + 1))
    for c in channels:
        if c in dark:
            continue
        r, g, b = colour(c)
        stored = [0, 0, 0]
        for page_pos, buf_pos in enumerate(WONKA_ORDER):
            stored[buf_pos] = (r, g, b)[page_pos]
        buf[3 * c:3 * c + 3] = bytes(stored)
    return buf


def pages_by_rule(channels, dark=(), board=1):
    pages = {}
    for c in channels:
        page, trip = divmod(c - 1, 21)
        pl = pages.setdefault((board, 0x80 | page), bytearray(63))
        if c not in dark:
            pl[3 * trip:3 * trip + 3] = colour(c)
    return pages


def game(channels, dark=()):
    seg = bytearray(DATA_SIZE)
    struct.pack_into("<QQ", seg, 0x40, DECOY, HEAP)
    decoy = bytearray(b"\x55" * 4096)
    mem = FakeMem({DATA: seg, HEAP: render_buffer(channels, dark), DECOY: decoy})
    ranges = [(DATA, DATA + DATA_SIZE), (HEAP, HEAP + 4096), (DECOY, DECOY + 4096)]
    return mem, ranges


def test_page_triplet_follows_the_rule():
    pages = pages_by_rule(range(1, 217))
    assert jd.page_triplet(pages, 1, 1) == colour(1)          # page 0, triplet 0
    assert jd.page_triplet(pages, 1, 22) == colour(22)        # page 1, triplet 0
    assert jd.page_triplet(pages, 1, 216) == colour(216)      # page 10, triplet 5
    assert jd.page_triplet(pages, 1, 0) is None
    assert jd.page_triplet(pages, 2, 1) is None               # no such board
    assert jd.page_triplet(pages, 1, 1, shift=-1) is None


def test_the_buffer_is_found_without_a_symbol_in_its_byte_order():
    chans = list(range(1, 217))
    mem, ranges = game(chans)
    addr, board, order, (fit, n) = jd.find_colour_buffer(
        FakeElf(), mem, ranges, pages_by_rule(chans), chans)
    assert (addr, board, order) == (HEAP, 1, WONKA_ORDER)
    assert fit == 1.0 and n == 216


def test_too_few_lit_lamps_find_nothing():
    chans = list(range(1, 217))
    dark = set(chans[5:])
    mem, ranges = game(chans, dark)
    assert jd.find_colour_buffer(FakeElf(), mem, ranges,
                                 pages_by_rule(chans, dark), chans) is None


def test_the_rule_passes_and_its_controls_fail():
    chans = list(range(1, 217))
    buf = bytes(render_buffer(chans))
    pages = pages_by_rule(chans)
    totals = {label: jd.score_rule([buf], pages, 1, chans, WONKA_ORDER, shift, per)
              for label, shift, per in jd.RULE_VARIANTS}
    assert totals["rule"]["lit_hit"] == 216 and totals["rule"]["lit_miss"] == 0
    for label in ("slot-1", "slot+1", "20/page", "22/page"):
        assert totals[label]["lit_miss"] > 150, label
    v = jd.rule_verdict(totals)
    assert v["passed"] and v["lit_rate"] == 1.0


def test_a_wrong_rule_fails_the_verdict():
    chans = list(range(1, 217))
    # Pages laid out one slot off (channel c at slot c, not c - 1).
    shifted = {}
    for c in chans:
        page, trip = divmod(c, 21)
        pl = shifted.setdefault((1, 0x80 | page), bytearray(63))
        pl[3 * trip:3 * trip + 3] = colour(c)
    buf = bytes(render_buffer(chans))
    totals = {label: jd.score_rule([buf], shifted, 1, chans, WONKA_ORDER, shift, per)
              for label, shift, per in jd.RULE_VARIANTS}
    assert not jd.rule_verdict(totals)["passed"]


def test_hit_rates_alone_do_not_decide_misses_do():
    # Wonka attract, measured: controls still hit ~53% of lit lamps, but miss
    # ~90x as often as the rule.
    totals = {"rule": {"lit_hit": 465300, "lit_miss": 2493},
              "slot-1": {"lit_hit": 248789, "lit_miss": 217464},
              "slot+1": {"lit_hit": 243780, "lit_miss": 222471},
              "20/page": {"lit_hit": 134246, "lit_miss": 309411},
              "22/page": {"lit_hit": 133499, "lit_miss": 320437}}
    v = jd.rule_verdict(totals)
    assert v["passed"] and v["best_control_rate"] > 0.5
    totals["slot+1"] = {"lit_hit": 465000, "lit_miss": 2800}  # a control as good
    assert not jd.rule_verdict(totals)["passed"]


def test_a_frame_newer_than_the_history_still_counts():
    chans = list(range(1, 30))
    old = bytes(render_buffer(chans, dark=set(chans)))
    new = bytes(render_buffer(chans))
    pages = pages_by_rule(chans)
    assert jd.score_rule([old], pages, 1, chans, WONKA_ORDER)["lit_hit"] == 0
    assert jd.score_rule([old, new], pages, 1, chans, WONKA_ORDER)["lit_hit"] == 29
