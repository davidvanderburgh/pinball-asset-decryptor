"""PAD-2495: a mode's own code in C on the pinHeck games: linked into the game's program (pinheck.py) and run by the
shipped runtime (padcode.c) on a virtual CPU. tests/data/pad2495_pinheck/kit.o is kit.c built for the game's chip:
python3 tools/spooky_emu/modes/codemodes.py build <a folder with kit.mode and kit.c> --engine pinheck, in Linux."""
import os
import shutil
import struct
import subprocess
import sys

import pytest

from tests import test_spooky_modes_pinheck as TP
from tests.test_spooky_modes_pinheck import _ball, mk, ph, port  # noqa: F401 - the fixtures

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "pad2495_pinheck")
MARK = 0xA0010800


def _obj(name="kit.o"):
    with open(os.path.join(DATA, name), "rb") as f:
        return f.read()


def _mode(ph, port, obj=None, **kw):
    return dict(dict(file="1_kit.mode", name="KIT", shots="switch_10", points="100", seconds="30", code="kit",
                     _obj=obj or _obj(), _blk=ph.code_blk(port)), **kw)


def _game(ph, port, modes):
    """TP's stand-in game with the code section; the clock moves on by itself in a call that never returns."""
    from unicorn import UC_HOOK_CODE
    _rt, head = ph.runtime("JET_V004")
    code = ph.pack_code(modes, "JET_V004", head["data"] + len(ph.pack_data(modes, port)))
    real = ph.pack_blocks
    ph.pack_blocks = lambda m, p: code + real(m, p)
    try:
        g = TP._game(ph, port, modes)
    finally:
        ph.pack_blocks = real
    at = ph.map_symbols("JET_V004", ph.CODE_HAS)["__sanitizer_cov_trace_pc"]
    n = [0]

    def step(mu, a, size, user):
        n[0] += 1
        if n[0] % 64 == 0:
            g.ms += 1
            mu.mem_write(g.t["millis"] & 0x1FFFFFFF, struct.pack("<I", g.ms))
    g.mu.hook_add(UC_HOOK_CODE, step, None, at & 0x1FFFFFFF, at & 0x1FFFFFFF)
    g.mu.hook_add(UC_HOOK_CODE, step, None, at, at)
    return g


def test_the_code_runs_at_its_moments_with_every_kind_of_call(ph, port):  # noqa: F811
    g = _game(ph, port, [_mode(ph, port)])
    _ball(g)
    assert "KIT: its code kit.c is loaded" in g.log and "KIT says: ball start" in g.log
    g.switch(10)
    assert g.score == 0
    g.switch(20)
    said = [x for x in g.log.splitlines() if "KIT says: 42" in x]
    assert len(said) == 1 and "42 30 s " in said[0] and said[0].endswith("one n=8 [  3.14|-7  |  ff|007|Z%|4000000000]"), said
    now = float(said[0].split(" s ")[1].split()[0])
    assert abs(now - g.ms / 1000) < 0.2                     # m->now(), a double made by hand
    assert "KIT: kit.c: no lamp nope on this game" in g.log
    assert g.calls(1) == 1                                  # its sound, whatever its capitals
    g.tick(30)
    assert g.get8(g.t["lamp_ram"] + 5) > 0
    g.switch(10)                                            # shot() leaves it to the form
    assert "KIT says: scored switch_10 1" in g.log and g.score == 100
    g.switch(30)
    assert g.score == 100 + 1234567
    x = 1234667 * 1000000007 // 13 % 1000003                # the compiler's 64-bit helpers
    assert "KIT says: hit 1: 1234667, 4" in g.log and " s, %d\n" % x in g.log.replace("\r", ""), g.log
    g.switch(30)
    g.tick(150)
    assert "KIT says: over (its blocks) %d" % (100 + 3 * 1234567) in g.log
    g.switch(20)
    assert "KIT says: 43 30 s" in g.log and "n=9" in g.log  # its variables and its saved value go on


def test_a_mistake_is_left_and_the_fifth_switches_the_code_off(ph, port):  # noqa: F811
    g = _game(ph, port, [_mode(ph, port), _mode(ph, port, file="2_kit.mode", name="TWO")])
    _ball(g)
    for _ in range(6):
        g.switch(22)
    for name in ("KIT", "TWO"):                             # each has variables of its own
        got = [x.split("idle() ")[1] for x in g.log.replace("\r", "").splitlines() if "%s: kit.c: idle() " % name in x]
        assert got == ["failed: it used a NULL or a bad address", "failed: it divided by 0",
                       "failed: it went past the end of an array"] + [
                       "failed: it ran out of stack (a function that calls itself?)"] * 2, got
        assert g.log.count("%s: its code kit.c is switched off until the next power-up: it failed 5 times" % name) == 1
    g.switch(20)
    assert "started" not in g.log.split("switched off")[-1]


def test_a_call_that_never_returns_is_left_after_half_a_second(ph, port):  # noqa: F811
    g = _game(ph, port, [_mode(ph, port)])
    _ball(g)
    was = g.ms
    g.switch(21, ticks=1)
    assert "KIT: kit.c: idle() did not return" in g.log and "switched off until the next power-up" in g.log
    assert 500 <= g.ms - was < 700
    assert g.get8(MARK + 4) == 0


def test_code_that_was_running_when_the_game_reset_stays_off(ph, port):  # noqa: F811
    g = _game(ph, port, [_mode(ph, port), _mode(ph, port, file="2_kit.mode", name="TWO")])
    g.mu.mem_write(MARK & 0x1FFFFFFF, struct.pack("<4I", 0x4B52414D, 2, 0, 0))
    _ball(g)
    assert "TWO: its code kit.c is switched off until the next power-up: it was running when the game stopped" in g.log
    assert "KIT: its code kit.c is loaded" in g.log
    g.switch(20)
    assert "KIT says: 42" in g.log and "TWO says:" not in g.log


def test_the_linker_refuses_what_the_game_does_not_have(ph, port):  # noqa: F811
    link = lambda has, obj=None: ph.link_code(obj or _obj(), 0x9D040000, 0xA0010900, has, "kit.c")  # noqa: E731
    has = ph.map_symbols("JET_V004", ph.CODE_HAS)
    flash, calls, (first, ndata), nbss = link(has)
    assert set(calls) == {"idle", "start", "shot", "scored", "tick", "end", "ball"}
    assert ndata and nbss and flash[first - 0x9D040000:][:ndata].count(struct.pack("<I", 41)) == 1
    with pytest.raises(ph.Refused, match="uses __moddi3, which"):
        link({k: v for k, v in has.items() if k != "__moddi3"})
    with pytest.raises(ph.Refused, match="Use whole numbers"):
        link(has, _obj().replace(b"__moddi3\0", b"__muldf3\0"))
    for junk in (b"", b"junk" * 40, _obj()[:700]):
        with pytest.raises(ph.Refused, match="build it again"):
            link(has, junk or b"x")
    with pytest.raises(ph.Refused, match="make its arrays smaller"):
        ph.CODE_RAM, was = (0xA0010900, 0xA0010908), ph.CODE_RAM
        try:
            ph.pack_code([_mode(ph, port)], "JET_V004", 0x9D040000)
        finally:
            ph.CODE_RAM = was


@pytest.mark.parametrize("stem", ["JET_V004", "DOM_V006", "RZO_V026"])
def test_every_runtime_has_what_the_compiler_calls(ph, stem):  # noqa: F811
    assert set(ph.map_symbols(stem, ph.CODE_HAS)) == set(ph.CODE_HAS)


def test_check_says_what_the_game_cannot_do(mk, port, tmp_path):  # noqa: F811
    (tmp_path / "a.mode").write_text("name = A\nseconds = 20\ncode = a\n")
    (tmp_path / "a.o").write_bytes(_obj())
    src = ('#include "pad_mode.h"\nvoid idle(pad_mode *m, const char *sw)\n{\n    if (is(sw, "switch_20")) m->start();\n'
           '    // m->flippers(0);\n    %s\n}\n')
    (tmp_path / "a.c").write_text(src % 'm->lamp("lamp_5", 0xFFFFFF, 0); m->sound("C01"); m->coil("KNOCKER", 0);')
    os.utime(str(tmp_path / "a.o"))
    assert mk.check_modes(str(tmp_path), port)[1] == []
    (tmp_path / "a.c").write_text(src % 'm->hold_ball(1); m->music("a.ogg"); m->sound("QQQ");')
    os.utime(str(tmp_path / "a.o"))
    bad = " ".join(mk.check_modes(str(tmp_path), port)[1])
    assert "cannot do hold_ball()" in bad and "cannot do music()" in bad and "QQQ is not a sound" in bad
    assert "flippers" not in bad


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("mipsel-linux-gnu-gcc"),
                    reason="needs Linux's mipsel-linux-gnu-gcc")
def test_the_kit_builds_here_and_plays(ph, port, tmp_path):  # noqa: F811
    shutil.copy(os.path.join(DATA, "kit.c"), str(tmp_path / "kit.c"))
    (tmp_path / "kit.mode").write_text("name = KIT\ncode = kit\n")
    tool = os.path.join(TP.MODES, "codemodes.py")
    r = subprocess.run([sys.executable, tool, "build", str(tmp_path), "--engine", "pinheck"], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    assert r.returncode == 0 and "kit.c: built" in r.stdout, r.stdout
    g = _game(ph, port, [_mode(ph, port, (tmp_path / "kit.o").read_bytes())])
    _ball(g)
    g.switch(20)
    g.switch(30)
    assert "KIT says: hit 1: 1234567" in g.log
    (tmp_path / "kit.c").write_text('#include "pad_mode.h"\nvoid start(pad_mode *m) { m->scroe(5); }\n')
    os.utime(str(tmp_path / "kit.c"), (2e9, 2e9))
    r = subprocess.run([sys.executable, tool, "build", str(tmp_path), "--engine", "pinheck"], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    assert r.returncode == 1 and "kit.c:2:" in r.stdout and not (tmp_path / "kit.o").exists()
