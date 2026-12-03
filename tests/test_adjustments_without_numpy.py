"""The adjustment table's name hunt without numpy (PAD-1869).

The Multi-boot tab builds a card of editions with PAD-Runtime's python3, and a
runtime image cut before it carried python3-numpy has none: the hunt falls
back to a plain loop, which must find exactly the run numpy finds.
"""
import random
import struct
import sys

import pytest

from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable


def _table(wide, segments, rng):
    """A table over random words, with runs of name pointers planted in each
    segment: the longest, ties between segments, and runs broken by one word."""
    ptr, code = (8, "<Q") if wide else (4, "<I")
    names = sorted(rng.sample(range(0x10000, 0x10000 + 4000 * ptr, ptr), 600))
    data, loads = bytearray(), []
    for _ in range(segments):
        po = len(data) + rng.choice((0, 1, 3))          # an unaligned segment start, as _words allows
        data += b"\0" * (po - len(data))
        n = rng.randint(300, 3000)
        words = [rng.choice((rng.randrange(1 << (8 * ptr)), rng.randrange(0x10000, 0x10000 + 4000 * ptr)))
                 for _ in range(n)]
        for _ in range(rng.randint(1, 6)):
            at, ln = rng.randrange(n), rng.randint(1, 40)
            for i in range(at, min(n, at + ln)):
                words[i] = rng.choice(names)
        base = (po + ptr - 1) & ~(ptr - 1)
        data += b"\0" * (base - po)
        data += b"".join(struct.pack(code, w) for w in words)
        loads.append((po, 0x400000 + po * 2, len(data) - po))
    t = AdjustmentTable.__new__(AdjustmentTable)
    t.data, t.wide, t.ptr, t._loads = bytes(data), wide, ptr, loads
    return t, set(names)


@pytest.mark.parametrize("wide", (False, True))
def test_the_plain_loop_finds_the_run_numpy_finds(wide):
    pytest.importorskip("numpy")
    for seed in range(60):
        rng = random.Random(seed)
        t, va_set = _table(wide, rng.randint(1, 4), rng)
        assert t._longest_name_run_pure(va_set) == t._longest_name_run(va_set), seed


def test_a_python_without_numpy_takes_the_plain_loop(monkeypatch):
    rng = random.Random(7)
    t, va_set = _table(False, 3, rng)
    want = t._longest_name_run_pure(va_set)
    monkeypatch.setitem(sys.modules, "numpy", None)    # `import numpy` raises ImportError
    assert want and t._longest_name_run(va_set) == want
    assert t._longest_name_run_pure(set()) == []
