"""PAD-2455: the first Extract's sound and music-bank decode at full speed.

A sound's blocks run without Unicorn's instruction limit (a callback on every
instruction).  What the limit protected against is kept another way, and that
is what these tests pin: an entry being tried is still limited, a limit set
after a free run still stops, a free run that never returns is stopped, and the
banks run under the narrow hooks without leaving them behind.
"""
import os
import struct
import threading

import pytest

pytest.importorskip("unicorn")

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM  # noqa: E402
from unicorn.arm_const import UC_ARM_REG_R0  # noqa: E402

from pinball_decryptor.plugins.stern.spike2 import category as C  # noqa: E402
from pinball_decryptor.plugins.stern.spike2 import emulator as EM  # noqa: E402
from pinball_decryptor.plugins.stern.spike2 import parallel as P  # noqa: E402
from pinball_decryptor.plugins.stern.spike2 import window as WN  # noqa: E402

ADD = struct.pack("<I", 0xE2800001)          # add r0, r0, #1
CODE = 0x1000
SPIN = 0x1100                                # add r0, r0, #1 ; b SPIN
END = 0x1800


@pytest.fixture
def mu():
    eng = WN.WindowUc(UC_ARCH_ARM, UC_MODE_ARM)
    eng.mem_map(CODE, 0x1000)
    eng.mem_write(CODE, ADD * 8)
    eng.mem_write(SPIN, ADD + struct.pack("<I", 0xEAFFFFFD))
    yield eng
    eng.close()


@pytest.fixture
def quick_guard(monkeypatch):
    """The guard gives up after two looks, not twenty."""
    monkeypatch.setattr(WN, "STALL_SECONDS", 1)


def _loops(eng):
    return eng.reg_read(UC_ARM_REG_R0)


# ---- the limit and the free run -------------------------------------------
def test_a_free_run_ends_where_it_should(mu):
    mu.reg_write(UC_ARM_REG_R0, 0)
    mu.emu_start(CODE, CODE + 32)
    assert _loops(mu) == 8


def test_a_free_run_that_never_returns_is_stopped(mu, quick_guard):
    with pytest.raises(WN.StalledRun):
        mu.emu_start(SPIN, END)
    # and the engine is good for the next one
    mu.reg_write(UC_ARM_REG_R0, 0)
    mu.emu_start(CODE, CODE + 32)
    assert _loops(mu) == 8


def test_a_limit_still_stops_code_a_free_run_translated(mu, quick_guard):
    """Without dropping the translations the limited run never ended."""
    with pytest.raises(WN.StalledRun):
        mu.emu_start(SPIN, END)
    mu.reg_write(UC_ARM_REG_R0, 0)
    rescue = threading.Timer(20, mu._uc.emu_stop)
    rescue.start()
    try:
        mu.emu_start(SPIN, END, count=2000)
    finally:
        rescue.cancel()
    assert _loops(mu) == 1000


def test_the_guard_leaves_a_later_run_alone(mu):
    """A stop meant for a run that has ended must not reach the next."""
    mu.emu_start(CODE, CODE + 32)
    old = mu._runs
    mu._stop_run(old)
    assert not mu._stalled
    mu.reg_write(UC_ARM_REG_R0, 0)
    mu.emu_start(CODE, CODE + 32)
    assert _loops(mu) == 8


def test_the_guard_counts_looks_at_one_run(monkeypatch):
    """Many short runs are never one long one; only an unchanging run stops."""
    class Eng:
        def __init__(self):
            self._run_id, self.stopped = 1, []

        def _stop_run(self, run):
            self.stopped.append(run)
    busy, stuck = Eng(), Eng()
    looks = [0]

    class Done(Exception):
        pass

    def sleep(_s):
        looks[0] += 1
        busy._run_id += 1
        if looks[0] > 6:
            raise Done
    monkeypatch.setattr(WN, "_GUARDED", [busy, stuck])
    monkeypatch.setattr(WN, "STALL_SECONDS", 3)
    monkeypatch.setattr(WN.time, "sleep", sleep)
    with pytest.raises(Done):
        WN._guard_main()
    assert busy.stopped == [] and set(stuck.stopped) == {1}


# ---- who runs limited ------------------------------------------------------
class _Uc:
    """Records each run's ``until`` and ``count``."""
    def __init__(self, fail=None):
        self.runs, self.fail = [], fail

    def emu_start(self, begin, until, timeout=0, count=0):
        self.runs.append((begin, until, count))
        if self.fail:
            raise self.fail

    def mem_read(self, addr, n):
        return bytes(n)

    def __getattr__(self, name):
        return lambda *a, **k: 0


def _decoder(uc):
    emu = EM.Spike2Emu.__new__(EM.Spike2Emu)
    emu.mu = uc
    emu.mm = bytes(0x10000)
    emu.setup_decode = lambda: None
    emu._build_obj = lambda p: b""
    emu._voice = lambda chan, band: b""
    emu._ensure_body = emu._ensure_range = lambda *a: None
    emu.ensure_bb_margin = lambda: None
    emu.st = {}
    for i, name in enumerate(("ACC", "BB", "OBJ_VA", "VOICE_VA", "STK", "STKSZ",
                              "LAND")):
        setattr(emu, name, 0x100000 * (i + 1))
    return emu


SOUND = {"chan": 1, "length": 1000, "body_off": 0, "scale": 1}


def test_a_decode_runs_free_and_a_try_runs_limited():
    emu = _decoder(_Uc())
    assert emu._decode_with_entry(dict(SOUND), 0x4000) is not None
    assert {c for _b, _u, c in emu.mu.runs} == {0}
    emu.mu.runs.clear()
    emu._slot_metrics(dict(SOUND), 0x4000, 0.6)
    assert {c for _b, _u, c in emu.mu.runs} == {20_000_000}


def test_a_stalled_block_fails_the_sound():
    emu = _decoder(_Uc(fail=WN.StalledRun("stuck")))
    assert emu._decode_with_entry(dict(SOUND), 0x4000) is None
    assert len(emu.mu.runs) == 1


def test_the_last_record_stops_where_it_returns():
    emu = _decoder(_Uc())
    emu._generic, emu.FIND_BL, emu.BANDLOOP, emu.BANDOBJ = False, None, 0x100, 0x104
    emu.OBJREG, emu._md_range, emu.extra = 4, (0, 0), EM._ExtraHooks()
    cur = {"sp": 0x9000, "frame": b"", "regs": [0] * 15}
    emu._drive_step(cur, b"\0" * 24)
    assert emu.mu.runs == [(0x100, EM.RET_SENTINEL, 4_000_000)]


# ---- the banks' hooks ------------------------------------------------------
def _bank_emu(mu, generic=True):
    emu = C.CatEmu.__new__(C.CatEmu)
    emu.mu = mu
    emu.imports, emu.PLT, emu._extra_handles = {}, {}, {}
    emu._atomic_pcs = set()
    emu.extra = EM._ExtraHooks()
    emu._watchdog, emu._generic, emu._narrow = None, generic, False
    emu._global_hook = mu.hook_add(UC_HOOK_CODE, emu._global_code)
    return emu


@pytest.mark.parametrize("boom", [False, True])
def test_a_bank_method_runs_narrow_and_puts_the_hooks_back(mu, boom):
    emu, seen = _bank_emu(mu), []

    @C._under_narrow_hooks
    def method(self, a, b=2):
        seen.append((a, b, self._narrow, self._global_hook))
        if boom:
            raise ValueError("no")
        return "rows"
    if boom:
        with pytest.raises(ValueError):
            method(emu, 1)
    else:
        assert method(emu, 1, b=3) == "rows"
    assert seen == [(1, 2 if boom else 3, True, None)]
    assert emu._narrow is False and emu._global_hook is not None
    assert emu.extra.watch is None


def test_the_old_builds_keep_the_global_hook(mu, monkeypatch):
    @C._under_narrow_hooks
    def method(self):
        return self._narrow
    assert method(_bank_emu(mu, generic=False)) is False
    monkeypatch.setenv(EM.DERIVE_HOOKS_ENV, "global")
    assert method(_bank_emu(mu)) is False


def test_every_method_that_drives_a_stub_is_wrapped():
    """A stub picked under narrow hooks spins under the global one, and the
    bank's song names were lost without a word."""
    for name in ("_derive_cat", "register_bank"):
        assert hasattr(getattr(C.CatEmu, name), "__wrapped__"), name


# ---- how many processes ----------------------------------------------------
@pytest.mark.parametrize("cores, want", [(None, 1), (1, 1), (4, 2), (12, 10),
                                         (16, 14), (18, 16), (64, 16)])
def test_decode_cores(monkeypatch, cores, want):
    monkeypatch.setattr(os, "cpu_count", lambda: cores)
    assert P.decode_cores() == want
