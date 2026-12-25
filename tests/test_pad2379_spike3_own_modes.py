"""PAD-2379: every current Spike 3 title's port lists the game's own modes, and what each needs to start."""
import glob
import os
import re

import pytest

from pinball_decryptor.plugins.stern import spike3_c_modes as M

SDK = os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk")
PORTS = sorted(glob.glob(os.path.join(SDK, "ports", "spike3", "*.port")))
PLAIN_C = ("ac_dc_remastered", "star_wars_elg", "walking_dead_remastered")


def _rows(path):
    with open(path, encoding="utf-8") as f:
        return [ln.split() for ln in f if ln.strip() and not ln.startswith("#")]


@pytest.mark.parametrize("path", PORTS, ids=lambda p: os.path.basename(p)[:-5])
def test_every_port_lists_its_modes(path):
    rows = _rows(path)
    plain = os.path.basename(path).startswith(PLAIN_C)
    assert len([r for r in rows if r[0] == "rule"]) >= 7 or plain
    keys = {r[1] for r in rows if len(r) > 1}
    numbers = sorted(int(k.rsplit("_", 1)[1]) for k in keys if re.match(r"gmode_name_\d+$", k))
    assert bool(numbers) == plain
    assert numbers == list(range(1, len(numbers) + 1))
    for n in numbers:                       # each has a start the runtime can check and a way to tell it runs
        assert "gmode_start_%d" % n in keys
        assert any("gmode_%s_%d" % (k, n) in keys for k in ("flag", "proc", "on", "is")), n


def test_acdc_multiballs_carry_their_count():
    path = [p for p in PORTS if "ac_dc" in p][0]
    rows = {r[1]: r[2:] for r in _rows(path) if len(r) > 2}
    left = {" ".join(rows["gmode_name_" + k.rsplit("_", 1)[1]]) for k in rows if k.startswith("gmode_left_")}
    assert left == {"Album Multiball", "Jam Multiball", "Tour Multiball"}


def test_runtime_clears_the_count():
    with open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8") as f:
        src = f.read()
    body = src[src.index("static int gmode_start("):]
    body = body[:body.index("\n}")]
    assert body.index('gmode_at("left", n, 0)') < body.index("(o ? o : arg")


class _Prog:
    """A program of just the words given, functions at the given places."""

    def __init__(self, words, starts):
        self.words, self.starts = words, sorted(starts)

    def word(self, va):
        return self.words.get(va)

    def next_start(self, va):
        return min([s for s in self.starts if s > va] or [va + 0x100])


GATE = [0xF81F0FFE,                         # str  x30, [sp, #-16]!
        0x94000400,                         # bl   the player up
        0x12001C00,                         # and  w0, w0, #0xff
        0xB0000001,                         # adrp x1, the next page
        0x91156021,                         # add  x1, x1, #0x558
        0x51000400,                         # sub  w0, w0, #1
        0x8B20C020,                         # add  x0, x1, w0, sxtw
        0x39402000,                         # ldrb w0, [x0, #8]
        0x34000080,                         # cbz  w0, on
        0x52800000]                         # mov  w0, #0


def _gated(gate):
    words = {0x10000 + 4 * i: w for i, w in enumerate(gate)}
    words[0x10100] = 0x97FFFFC0             # the start: bl 0x10000
    return _Prog(words, (0x10000, 0x10100))


def test_the_count_is_read_from_the_gate():
    assert M._left(_gated(GATE), 0x10100) == 0x11000 + 0x558 + 8


@pytest.mark.parametrize("at,word", [(7, 0x39002000), (8, 0x35000080), (9, 0x52800020), (5, 0x51000800)])
def test_another_shape_is_no_count(at, word):
    gate = list(GATE)
    gate[at] = word                         # a store, cbnz, an answer of 1, another subtraction
    assert M._left(_gated(gate), 0x10100) is None


def test_port_lines():
    mode = dict(key="ALBUM_MULTIBALL", name="Album Multiball", start=0x1000, proc=52, left=0x2008)
    out = M.port_lines([mode], lambda va: va)
    assert "site  gmode_start_1  0x00001000 0x00001000 0x00001004" in out
    assert "value gmode_proc_1  52" in out and "data  gmode_left_1  0x00002008" in out
    assert out[0] == M.BEGIN and out[-1] == M.END


def test_star_wars_eight_vader_modes_are_told_apart():
    """All eight are built on one constructor, then each stores its own vtable: eight modes, not one eight times."""
    ports = [p for p in PORTS if os.path.basename(p).startswith("star_wars_2025_")]
    assert len(ports) == 4
    for port in ports:
        with open(port, encoding="utf-8") as f:
            rows = [ln.strip().split(None, 3) for ln in f if ln.startswith("rule ")]
        vader = {r[3]: r[2] for r in rows if r[3].startswith("Vader ")}
        assert {"Vader Bounty Hunters", "Vader Lack Of Faith", "Vader Death Star II Plans"} <= set(vader), port
        assert len(set(vader.values())) == len(vader), port


def test_the_class_put_in_after_the_constructor_call_wins():
    from pinball_decryptor.plugins.stern import spike3_rules as R

    class Prog:
        ptrs = {0x20F08: 0x5000}

        def __init__(self, words):
            self.words = words

        def word(self, va):
            return self.words.get(va)
    # bl; adrp x3, +0x10000; ldr x3, [x3, #0xf08]; the next bl
    prog = Prog({0x10000: 0x94000010, 0x10004: 0x90000083, 0x10008: 0xF9478463, 0x1000C: 0x94000010})
    assert R._installed(prog, {0x5010: "cmode_mine"}, 0x10000) == "cmode_mine"
    prog.words[0x10004] = 0x94000010                      # the next call first: nothing was put in
    assert R._installed(prog, {0x5010: "cmode_mine"}, 0x10000) is None


def test_a_start_that_shows_a_moment_later_is_waited_for():
    with open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8") as f:
        src = f.read()
    body = src[src.index("static void on_startm_tick("):]
    body = body[:body.index("\n}\n")]
    assert "startm.pending = startm.called = 1;" in body and "STARTM_SEEN_MS" in body
