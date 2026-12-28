"""PAD-2598: a long sound's blocks decode side by side in numpy (``spike2/lanes.py``).
It may only ever be a faster way to the same answer: every instruction it knows does
what the emulator's does, it refuses the rest, and a sound it cannot run, or runs
differently, is the emulator's.  And an emulator no longer reads its whole game
program word by word in Python, once a music bank."""
import faulthandler
import struct

import numpy as np
import pytest

unicorn = pytest.importorskip("unicorn")
from unicorn import arm_const as A                                   # noqa: E402

from pinball_decryptor.plugins.stern.spike2 import batch as B        # noqa: E402
from pinball_decryptor.plugins.stern.spike2 import emulator as EM    # noqa: E402
from pinball_decryptor.plugins.stern.spike2 import lanes as L        # noqa: E402
from tests.test_pad2451_block_batch import ToyEmu, _body, _want      # noqa: E402

BLOCKS = 1700
P = {"idx": 1, "chan": 1, "stride": 1, "scale": 0, "length": 200 * BLOCKS + 7,
     "body_off": 0x80}
REGS = [getattr(A, "UC_ARM_REG_R%d" % i) for i in range(13)] + [
    A.UC_ARM_REG_SP, A.UC_ARM_REG_LR, A.UC_ARM_REG_PC]


@pytest.fixture(autouse=True)
def _no_faulthandler():
    """Unicorn handles guest faults through the host's (test_stern_audio_tail)."""
    was = faulthandler.is_enabled()
    faulthandler.disable()
    yield
    if was:
        faulthandler.enable()


class Toy(ToyEmu):
    """The toy codec with what a whole decode uses besides."""

    BBSZ = 0x100000

    def __init__(self, blocks=BLOCKS + 1, middle=()):
        self.body = _body(blocks)
        super().__init__(self.body, middle)
        self.mm = bytes(0x80) + np.asarray(self.body, "<u2").tobytes() + bytes(0x8000)
        self.drives = 0
        self.mu.hook_add(unicorn.UC_HOOK_CODE, self._provider, begin=self.PROV,
                         end=self.PROV)

    def _provider(self, mu, addr, size, user):
        if self.PROV in self.extra:             # not while a batch has its stub in
            self.drives += 1
            mu.mem_write(mu.reg_read(A.UC_ARM_REG_R0), struct.pack(
                "<III", mu.reg_read(A.UC_ARM_REG_R2), self.BB + self.st["R"],
                self.st["k"]))

    def setup_decode(self):
        pass

    def decode(self, **kw):
        return EM.Spike2Emu._decode_with_entry(self, P, self.TEXT, **kw)


# ---- the instructions -------------------------------------------------------

N = 48
_EDGES = [0, 1, 2, 31, 32, 33, 0x7f, 0x80, 0xff, 0x7fff, 0x8000, 0xffff, 0x10000,
          0x7fffffff, 0x80000000, 0xffffffff]
_DP = {name: op << 21 for op, name in enumerate(
    "and eor sub rsb add adc sbc rsc tst teq cmp cmn orr mov bic mvn".split())}
#: r0 = r1 op r2, with every way the last operand comes
KNOWN = {}
for _name, _op in _DP.items():
    if _name in ("adc", "sbc", "rsc"):
        continue
    for _s in ((1,) if _name in ("tst", "teq", "cmp", "cmn") else (0, 1)):
        _w = 0xE0000000 | _op | _s << 20 | (_name not in ("mov", "mvn")) << 16
        for _how, _bits in {
                "r2": 2, "#0x3fc00": 1 << 25 | 0xbff, "#5": 1 << 25 | 5,
                "r2 lsl 7": 7 << 7 | 2, "r2 lsr 3": 3 << 7 | 0x22,
                "r2 lsr 32": 0x22, "r2 asr 9": 9 << 7 | 0x42, "r2 asr 32": 0x42,
                "r2 ror 11": 11 << 7 | 0x62, "r2 lsl r3": 0x312, "r2 lsr r3": 0x332,
                "r2 asr r3": 0x352, "r2 ror r3": 0x372}.items():
            KNOWN["%s%s %s" % (_name, "s" * _s, _how)] = _w | _bits
KNOWN.update({
    "movw": 0xE3010234, "movt": 0xE3410234, "clz": 0xE16F0F12, "mul": 0xE0000192,
    "mla": 0xE0203192, "smlabb": 0xE1003281, "smlatb": 0xE10032A1,
    "smlabt": 0xE10032C1, "smlatt": 0xE10032E1, "smulbb": 0xE1600281,
    "smulbt": 0xE16002C1, "smultb": 0xE16002A1, "smultt": 0xE16002E1,
    "sxtb": 0xE6AF0072, "sxth": 0xE6BF0072, "uxtb": 0xE6EF0072, "uxth": 0xE6FF0072,
    "sxth ror 16": 0xE6BF0872, "uxtb ror 8": 0xE6EF0472, "sxtab": 0xE6A10072,
    "sxtah": 0xE6B10072, "uxtah": 0xE6F10072, "uxtab ror 24": 0xE6E10C72,
    "sbfx": 0xE7A80252, "ubfx": 0xE7E80252, "ubfx whole": 0xE7FF0052,
    # r5 is a table every lane reads somewhere else in, r4 in {0, 4, .. 252}
    "ldr": 0xE7950004, "ldr lsl": 0xE7950084, "ldrb": 0xE7D50004,
    "ldrh": 0xE19500B4, "ldrsb": 0xE19500D4, "ldrsh": 0xE19500F4,
    "ldr down": 0xE7170004, "ldr !": 0xE7B50004, "ldr post": 0xE6950004,
    "ldrh imm !": 0xE1F702B6, "ldrh post": 0xE0D702B6, "ldrb imm": 0xE5570003})


def _asm_emu(words):
    toy = Toy(2)
    at = toy.TEXT + 0x10000
    toy.mu.mem_map(at, 0x1000)
    toy.mu.mem_write(at, struct.pack("<%dI" % len(words), *words))
    toy.mu.mem_write(toy.TEXT + 0xA00, np.random.default_rng(7).integers(
        0, 256, 0x600, np.uint8).tobytes())
    return toy, at


def _lanes(toy):
    """Lanes whose registers are set as a run has them, no body."""
    lanes = L.Lanes(toy, P, toy.TEXT)
    lanes._body = np.zeros(0, np.uint8)
    return lanes


def _values(toy):
    rng = np.random.default_rng(3)
    v = rng.integers(0, 1 << 32, (8, N), np.uint32)
    k = len(_EDGES)
    v[1, :k], v[2, k:2 * k] = _EDGES, _EDGES
    v[2, :8] = v[1, :8]                                 # equal operands too
    v[3] = rng.integers(0, 70, N)                       # shifts, past 32 as well
    v[3, :4] = 0, 32, 256, 0x1ff
    v[4] = 4 * rng.integers(0, 64, N)
    v[5] = toy.TEXT + 0xA00
    v[7] = toy.TEXT + 0xC00 + 4 * rng.integers(0, 64, N)
    return v


@pytest.mark.parametrize("some", [False, True], ids=["lanes", "ints"])
def test_every_instruction_does_what_the_emulators_does(some):
    """In lanes, and as the ints of a value all lanes share."""
    toy, at = _asm_emu(list(KNOWN.values()))
    values = _values(toy)
    mu = toy.mu
    wrong = []
    for i, name in enumerate(KNOWN):
        lanes = _lanes(toy)
        runs = [[int(x) for x in values[:, j]] for j in range(0, N, 5)] if some else [values]
        got = []
        for vals in runs:
            lanes.R[:8] = [np.array(v) if isinstance(v, np.ndarray) else v for v in vals]
            lanes.flags[:] = [0, 0, 0, 0]
            assert lanes._decode(at + 4 * i)() is None
            got.append([np.broadcast_to(np.asarray(v, np.int64), 1 if some else N).copy()
                        if v is not None else None for v in lanes.R[:8] + lanes.flags])
        for j in range(0, N, 5) if some else range(N):
            for r in range(8):
                mu.reg_write(REGS[r], int(values[r, j]))
            mu.reg_write(A.UC_ARM_REG_CPSR, mu.reg_read(A.UC_ARM_REG_CPSR) & 0x0fffffff)
            mu.emu_start(at + 4 * i, at + 4 * i + 4)
            cpsr = mu.reg_read(A.UC_ARM_REG_CPSR)
            want = [mu.reg_read(REGS[r]) for r in range(8)] + [
                cpsr >> 31 & 1, cpsr >> 30 & 1, cpsr >> 29 & 1, cpsr >> 28 & 1]
            mine = [None if v is None else int(v[0 if some else j])
                    for v in got[j // 5 if some else 0]]
            if any(a is not None and a != b for a, b in zip(mine, want)) \
                    or None in mine[:10] + mine[11:]:   # only C may be unknown
                wrong.append((name, j, mine, want))
    assert not wrong, wrong[:3]


@pytest.mark.parametrize("cond", range(14))
def test_every_condition_goes_the_emulators_way(cond):
    """`cmp r1, r2; mov<cond> r0, #1`, an operand pair at a time."""
    toy, at = _asm_emu([0xE1510002, cond << 28 | 0x03A00001])
    for a in (0, 1, 5, 0x7fffffff, 0x80000000, 0xffffffff):
        for b in (0, 1, 5, 0x7fffffff, 0x80000000, 0xffffffff):
            lanes = _lanes(toy)
            lanes.R[:3] = 0, np.full(4, a, np.uint32), b
            for k in (0, 4):
                lanes._decode(at + k)()
            for r, v in enumerate((0, a, b)):
                toy.mu.reg_write(REGS[r], v)
            toy.mu.emu_start(at, at + 8)
            assert lanes.R[0] == toy.mu.reg_read(REGS[0]), (a, b)


@pytest.mark.parametrize("word", [
    0xE0810392, 0xE0C10392, 0xE0A10002, 0xE0D10002, 0xE0E10002,      # umull smull adc sbcs rsc
    0xE0100192, 0xE1200281, 0xE1400281, 0xE1A00062, 0xE1C000D0,      # muls smlaw smlal rrx ldrd
    0xE1C000F0, 0xE10F0000, 0xE129F000, 0xE7500110, 0xE1910F9F,      # strd mrs msr smmul ldrex
    0xEE000A10, 0xEF000000, 0xF57FF05F, 0xE8D50003, 0xE1B0F00E,      # vmov svc dmb ldm^ movs pc
    0xE6810F12, 0xE7C80212, 0xE0400090])                             # sadd bfi umaal
def test_what_it_does_not_know_it_refuses(word):
    toy, at = _asm_emu([word])
    lanes = _lanes(toy)
    lanes.R[:] = [0] * 16
    with pytest.raises(L.LanesError):
        lanes._decode(at)()


def test_it_refuses_what_the_lanes_do_not_agree_on():
    v = np.arange(4, dtype=np.uint32)
    toy, at = _asm_emu([0x03A00001, 0xE5801000, 0xE12FFF10, 0x23A00001, 0xE5901000])
    for k, regs, flags in ((0, [], [0, v, 0, 0]), (4, [v * 4 + toy.ACC, 0], [0] * 4),
                           (8, [v], [0] * 4), (12, [], [0, 0, None, 0]),
                           (4, [toy.BB, 0], [0] * 4), (16, [v * 4 + toy.ACC], [0] * 4),
                           (16, [toy.TEXT + 0xFF0 + v * 0x10000], [0] * 4),
                           (16, [toy.TEXT + 0xA00 + v], [0] * 4),
                           (16, [0x70000000], [0] * 4)):
        lanes = _lanes(toy)
        lanes.R[:len(regs)] = regs
        lanes.flags[:] = flags
        with pytest.raises(L.LanesError):
            lanes._decode(at + k)()


def test_a_division_is_answered_at_once():
    toy, at = _asm_emu(struct.unpack("<7I", L._UIDIV))
    lanes = _lanes(toy)
    v = np.array([0, 6, 7, 8, 0x80000000, 0xffffffff], np.uint32)
    lanes.R[0], lanes.R[1], lanes.R[14] = v, 7, 0x1234
    assert lanes._decode(at)() == 0x1234
    assert lanes.R[0].tolist() == [int(x) // 7 for x in v]
    assert lanes.R[1] is None
    for by in (0, v):
        lanes.R[0], lanes.R[1] = v, by
        with pytest.raises(L.LanesError):
            lanes._decode(at)()


# ---- whole sounds -----------------------------------------------------------

def test_lanes_decode_what_the_codec_makes_of_every_block():
    toy = Toy()
    lanes = L.Lanes(toy, P, toy.TEXT)
    for first, n in ((0, 40), (300, 1000), (BLOCKS - 1, 1)):
        assert np.array_equal(lanes.run(first, n), _want(toy.body, first, n))
    with pytest.raises(L.LanesError):
        lanes.run(BLOCKS + 5000, 8)                     # past the card's end


def _spy(monkeypatch):
    tried = []
    real = EM.decode_blocks

    def spy(*a):
        tried.append("asked")
        got = real(*a)
        tried.append("done")
        return got
    monkeypatch.setattr(EM, "decode_blocks", spy)
    return tried


def test_a_long_sound_decodes_side_by_side_and_the_same(monkeypatch):
    monkeypatch.setattr(L, "LANES", 512)
    tried = _spy(monkeypatch)
    toy, seen = Toy(), []
    left, right, stereo = toy.decode(progress=lambda at, of: seen.append((at, of)))
    assert tried == ["asked", "done"] and toy.drives == 1 and not stereo
    want = _want(toy.body, 0, BLOCKS).reshape(-1, 2)[:EM.emitted_length(P["length"])]
    assert np.array_equal(left, want[:, 0]) and np.array_equal(right, want[:, 1])
    assert left.dtype == np.int64
    assert [s[0] for s in seen] == sorted(s[0] for s in seen) and seen[-1][0] <= P["length"]
    assert toy.as_shipped()




def _broken(self, first, n):
    raise L.LanesError("no")


def _last_differs(self, first, n, _run=L.Lanes.run):
    out = _run(self, first, n)
    out[-1, 199, 0] ^= 1
    return out


def _first_differs(self, first, n, _run=L.Lanes.run):
    out = _run(self, first, n)
    out[0, 0, 0] ^= 1
    return out


@pytest.mark.parametrize("run", [_broken, _last_differs, _first_differs])
def test_a_sound_the_lanes_get_wrong_is_the_emulators(monkeypatch, run):
    monkeypatch.setattr(L.Lanes, "run", run)
    tried = _spy(monkeypatch)
    toy = Toy()
    left, right, _stereo = toy.decode()
    assert tried == ["asked"]
    want = _want(toy.body, 0, BLOCKS).reshape(-1, 2)[:len(left)]
    assert len(left) == EM.emitted_length(P["length"])
    assert np.array_equal(left, want[:, 0]) and np.array_equal(right, want[:, 1])
    assert toy.as_shipped()


def test_a_codec_whose_blocks_part_is_the_emulators(monkeypatch):
    """A branch on the running key's bit 9, and an instruction nobody knows."""
    for middle in ([0xE3170C02, 0x13A08064], [0xE0810392]):
        tried = _spy(monkeypatch)
        a = Toy(middle=middle).decode()
        monkeypatch.setattr(EM, "LANES_MIN", 1 << 40)
        b = Toy(middle=middle).decode()
        monkeypatch.undo()
        assert tried == ["asked"]
        assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1])


def test_a_short_or_capped_sound_stays_in_the_emulator(monkeypatch):
    tried = _spy(monkeypatch)
    toy = Toy()
    assert len(toy.decode(max_secs=0.05)[0]) >= 2000
    monkeypatch.setattr(EM, "LANES_MIN", BLOCKS + 1)
    toy.decode()
    assert not tried


def test_cancel_ends_a_side_by_side_decode(monkeypatch):
    monkeypatch.setattr(L, "LANES", 512)
    tried, asked = _spy(monkeypatch), []

    def cancel():
        asked.append(1)
        return len(asked) > 3
    toy = Toy()
    assert toy.decode(cancel=cancel) is None
    assert tried == ["asked", "done"] and len(asked) == 4
    assert toy.as_shipped()


# ---- the scan of a game program ---------------------------------------------

def test_the_programs_words_are_found_as_one_at_a_time():
    rng = np.random.default_rng(5)
    w = rng.integers(0, 1 << 32, (1 << 18) + 5000, np.uint32)
    spots = rng.choice(len(w), 4000, replace=False)
    w[spots[:3000]] = (rng.integers(0, 1 << 32, 3000, np.uint32) & 0x007FFF0F) | 0xE1800090
    w[spots[3000:]] = 0xE5BCF000 | rng.integers(0, 4096, 1000, np.uint32)
    w[[0, (1 << 18) - 1, 1 << 18, len(w) - 1]] = 0xE1901F9F, 0xE5BCF123, 0xE1801F90, 0xE5BCF004
    raw = b"abc" + w.tobytes() + b"\xe1"
    size = 4 * len(w)
    want = ([4 * i for i, x in enumerate(w.tolist()) if EM._atomic_kind(x)],
            [4 * i for i, x in enumerate(w.tolist()) if x & 0xFFFFF000 == 0xE5BCF000])
    assert EM._scan_words(raw, 3, size) == want
    assert len(want[0]) >= 3000 and len(want[1]) >= 1000
    assert EM._scan_words(raw, 3, 0) == ([], [])


def test_every_atomic_form_is_one_mask():
    kinds = {k for k in range(0, 1 << 28, 1 << 20) for lo in (0x90,)
             if EM._atomic_kind(0xE0000000 | k | lo)}
    assert kinds == {k for k in range(0, 1 << 28, 1 << 20)
                     if (0xE0000090 | k) & 0xFF8000F0 == 0xE1800090}


def test_another_process_starts_with_what_this_one_worked_out(monkeypatch):
    import pickle
    monkeypatch.setattr(EM, "_STATIC", {})
    st = EM._Static(True, {"A": 1}, True, frozenset({4}), {8: 12})
    EM.share_static({b"program": st})
    there = pickle.loads(pickle.dumps(EM.kept_static()))
    monkeypatch.setattr(EM, "_STATIC", {})
    EM.share_static(there)
    got = EM._STATIC[b"program"]
    assert (got.generic, got.addrs, got.audio_supported, got.atomic_pcs, got.plt_entry) \
        == (True, {"A": 1}, True, frozenset({4}), {8: 12})
