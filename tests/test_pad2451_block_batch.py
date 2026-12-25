"""PAD-2451: the sound-bank encode runs the firmware's codec many blocks to one
emulator run (``spike2/batch.py``).  It may only ever be a faster way to the same
answer: a batch gives what the blocks give one at a time, puts the firmware's words
back, and anything unexpected sends the blocks down the ordinary path."""
import faulthandler
import glob
import os
import struct

import numpy as np
import pytest

unicorn = pytest.importorskip("unicorn")
from unicorn.arm_const import UC_ARM_REG_R3                          # noqa: E402

from pinball_decryptor.plugins.stern.spike2 import batch as B        # noqa: E402
from pinball_decryptor.plugins.stern.spike2 import codec as C        # noqa: E402
from pinball_decryptor.plugins.stern.spike2 import emulator as EM    # noqa: E402

P = {"idx": 1, "chan": 1, "stride": 1, "scale": 0, "length": 200 * 400}


@pytest.fixture(autouse=True)
def _no_faulthandler():
    """Unicorn handles guest faults through the host's, which faulthandler reports
    as access violations on Windows (see test_stern_audio_tail)."""
    was = faulthandler.is_enabled()
    faulthandler.disable()
    yield
    if was:
        faulthandler.enable()


class ToyEmu:
    """The parts of Spike2Emu a batch uses, over a codec of a few words: sample i
    is body word i xor the running key, times three, then the word itself."""

    TEXT = 0x02000000
    PROV = TEXT + 0x800
    LAND = 0x03000000
    VOICE_VA, OBJ_VA, ACC = 0x04000000, 0x04001000, 0x04010000
    STK, STKSZ = 0x05000000, 0x100000
    BB = 0x08000000

    def __init__(self, body, middle=()):
        self.mu = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_ARM)
        for lo, size in ((self.TEXT, 0x1000), (self.LAND, 0x1000),
                         (0x04000000, 0x20000), (self.STK, self.STKSZ),
                         (self.BB - 0x1000, 0x101000)):
            self.mu.mem_map(lo, size)
        self.extra, self.st = {}, {}
        w = [0xE92D41F0, 0xE24DD010, 0xE1A05001, 0xE1A0000D]    # push; sp; acc
        w.append(B.branch(self.TEXT + 4 * len(w), self.PROV) | 1 << 24)
        w += [0xE59D6004, 0xE59D7008, 0xE3A080C8, 0xE3A01003]   # body, key, 200, 3
        w += middle
        top = self.TEXT + 4 * len(w)
        w += [0xE0D630B2, 0xE0233007]                  # ldrh r3,[r6],#2; eor r3,r7
        self.site = self.TEXT + 4 * len(w)
        w += [0xE0020193, 0xE4852004, 0xE4853004, 0xE2877001, 0xE2588001]
        w.append(B.branch(self.TEXT + 4 * len(w), top, 0x1))
        w += [0xE28DD010, 0xE8BD81F0]
        self.code = struct.pack("<%dI" % len(w), *w)
        self.mu.mem_write(self.TEXT, self.code)
        self.mu.mem_write(self.PROV, struct.pack("<I", 0xE12FFF1E))
        self.mu.mem_write(self.BB, np.asarray(body, "<u2").tobytes())
        self.add_hook(self.PROV, "the provider's hook")

    def _build_obj(self, p):
        return bytes(0x80)

    def _voice(self, chan, band):
        return bytes(0x40)

    def _ensure_body(self, n):
        pass

    def ensure_bb_margin(self):
        pass

    def add_hook(self, addr, fn):
        self.extra[addr] = fn

    def del_hook(self, addr):
        self.extra.pop(addr, None)

    def as_shipped(self):
        return (bytes(self.mu.mem_read(self.TEXT, len(self.code))) == self.code
                and bytes(self.mu.mem_read(self.PROV, 4)) == b"\x1e\xff\x2f\xe1"
                and self.extra == {self.PROV: "the provider's hook"})


def _body(blocks):
    return np.random.default_rng(1).integers(0, 1 << 16, 200 * blocks)


def _want(body, first, n):
    out = np.empty((n, 200, 2), np.int64)
    for j in range(n):
        lo = 200 * (first + j)
        v = body[lo:lo + 200] ^ (400 * (first + j) + np.arange(200))
        out[j, :, 0], out[j, :, 1] = v * 3, v
    return out


def test_a_batch_decodes_what_the_codec_makes_of_every_block():
    body = _body(300)
    emu = ToyEmu(body)
    with B.BlockBatch(emu, P, emu.TEXT) as b:
        assert np.array_equal(b.decode(0, 256), _want(body, 0, 256))
        assert np.array_equal(b.decode(256, 44), _want(body, 256, 44))
        assert not emu.as_shipped()
    assert emu.as_shipped()


def test_a_program_that_fills_the_low_memory_lends_a_gap_of_its_own():
    """Led Zeppelin, Foo Fighters, Rush and Metallica 1.05 end above the reach of a
    branch: the stubs go in the gap after a segment."""
    body = _body(20)
    emu = ToyEmu(body)
    emu.mu.mem_map(0x8000, emu.TEXT - 0x8000)
    with B.BlockBatch(emu, P, emu.TEXT) as b:
        assert np.array_equal(b.decode(0, 20), _want(body, 0, 20))
        assert emu.TEXT + 0x1000 <= b.code < emu.TEXT + 0x3000
    assert emu.as_shipped()


def test_a_recovery_batch_keeps_what_each_mul_was_given():
    emu = ToyEmu(_body(40))
    with B.BlockBatch(emu, P, emu.TEXT, [(emu.site, UC_ARM_REG_R3)]) as b:
        for first, probe in ((0, 0), (3, 1)):
            got = b.capture(first, 30, (probe,))
            assert len(got) == 30
            for j, (words,) in enumerate(got):
                assert np.array_equal(
                    words, probe ^ (400 * (first + j) + np.arange(200)))
    assert emu.as_shipped()


@pytest.mark.parametrize("middle", [
    pytest.param((0xEAFFFFFE,), id="never comes back"),               # b .
    pytest.param((0xE2850A02, 0xE5801000), id="writes past the block"),  # acc+0x2000
    pytest.param((0xE3A00001, 0xE5900000), id="reads nothing's memory"),
])
def test_a_codec_that_strays_is_an_error_and_leaves_no_stub(middle):
    emu = ToyEmu(_body(40), middle)
    with pytest.raises(B.BatchError):
        with B.BlockBatch(emu, P, emu.TEXT) as b:
            b.decode(0, 20)
    assert emu.as_shipped()


def _mono(monkeypatch, caps):
    """A GenRecover whose block recovery is arithmetic, over batches giving *caps*."""
    r = C.GenRecover.__new__(C.GenRecover)
    r.emu = None
    asked = []

    def recover(p, cursor, n=200):
        asked.append(cursor)
        return (np.arange(n) + cursor).astype(np.int64), np.full(n, 3, np.int64)
    r.recover_block = recover
    r._calibrate = lambda p: (0x1000, 0, None)
    r.encode_block = lambda seg, K, rb: (np.asarray(seg) + K * 5 + rb, None)
    monkeypatch.setattr(C, "_batched_captures", lambda *a: caps(a[4]))
    return r, asked


def _jobs(n=20):
    return [(k, 200 + 200 * k, np.arange(200, dtype=np.int64) * k, None)
            for k in range(n)]


def _good(jobs):
    return {k: [[(np.arange(200) + cur).astype("<u2")],
                [(np.arange(200) + cur).astype("<u2") ^ (1 << 13)]]
            for k, cur, _s, _n in jobs}


def _bad_first(jobs):
    got = _good(jobs)
    got[0][0][0] = got[0][0][0] ^ 2
    return got


def _one_missing(jobs):
    got = _good(jobs)
    del got[7]
    return got


@pytest.mark.parametrize("caps, one_by_one", [
    (_good, 1), (_one_missing, 2), (_bad_first, 21), (lambda jobs: {}, 21)])
def test_the_blocks_a_batch_does_not_answer_go_the_ordinary_way(
        monkeypatch, caps, one_by_one):
    r, asked = _mono(monkeypatch, caps)
    jobs = _jobs()
    got = r.encode_run(P, jobs)
    assert len(asked) == one_by_one
    for (k, m, words), (jk, cur, seg, _n) in zip(got, jobs):
        assert (k, m) == (jk, 200)
        assert np.array_equal(words, seg + (np.arange(200) + cur) * 5 + 3)


def test_a_batch_that_fails_answers_nothing(monkeypatch):
    class Broken:
        def __init__(self, *a):
            raise B.BatchError("no")
    monkeypatch.setattr(C, "BlockBatch", Broken)
    monkeypatch.setattr(C, "drop_captures", lambda emu: None)
    emu = type("E", (), {"recover_entry": lambda self, p: 0})()
    assert C._batched_captures(emu, P, [], ((0,),), _jobs()) == {}


def test_rb_by_table_is_the_bit_by_bit_one():
    d = np.r_[0, 1 << np.arange(16), 0x8001, 0x1234, -1, 0x12345]
    want = [(16 - (max(0, (int(x) & 0xffff).bit_length() - 1))) & 0xf for x in d]
    assert C._onehot_rb(d).tolist() == want


# ---- on a stock card, where one is on hand (PAD_SPIKE2_IMG_DIR) -------------

CARDS = [c for c in ("led_zeppelin_pro-1_22_0*.raw", "foo_fighters_pro-1_0*.raw")
         if glob.glob(os.path.join(os.environ.get("PAD_SPIKE2_IMG_DIR") or "-", c))]


@pytest.mark.parametrize("card", CARDS or [pytest.param("", marks=pytest.mark.skip(
    reason="needs a stock card (PAD_SPIKE2_IMG_DIR)"))])
def test_batched_and_ordinary_agree_on_a_card(card, tmp_path, monkeypatch):
    """Mono, stereo and multi-band sounds: the same encode and the same decode."""
    from pinball_decryptor.plugins.stern import engine as E
    raw = glob.glob(os.path.join(os.environ["PAD_SPIKE2_IMG_DIR"], card))[0]
    with open(raw, "rb") as f:
        E._extract_inputs(f, E._linux_partitions(raw), str(tmp_path) + os.sep,
                          lambda *a, **k: None)
    emu = EM.Spike2Emu(str(tmp_path / "game_real"), str(tmp_path / "image.bin"))
    try:
        emu.boot()
        rows = emu.derive_params()
        assert EM.RET_SENTINEL not in emu.extra
        emu.warm_slots_for_grown(rows)
        picks = {}
        for p in sorted(rows, key=lambda q: -q["length"]):
            if p["length"] >= 200 * 40:
                picks.setdefault((p["chan"], EM.bands_of(p) > 1), p)
        assert any(many for _chan, many in picks)
        runs = []
        real = B.BlockBatch

        class Spy(real):
            def _run(self, first, n):
                runs.append(n)
                return real._run(self, first, n)

        class Off:
            def __init__(self, *a):
                raise B.BatchError("off")
        for (chan, many), p in picks.items():
            q = EM.band_params(p, 1) if many else p
            q = dict(q, length=min(q["length"], 200 * 60 + 33))
            x = (np.random.default_rng(p["idx"]).normal(0, 3000, 200 * 40)
                 .astype(np.int64))
            jobs = [(k, 200 + 200 * k, x[200 * k:200 * k + 200],
                     -x[200 * k:200 * k + 200] if chan == 2 else None)
                    for k in range(36)]
            got = []
            for cls in (Off, Spy):
                monkeypatch.setattr(C, "BlockBatch", cls)
                monkeypatch.setattr(EM, "BlockBatch", cls)
                rec = (C.StereoRecover if chan == 2 else C.GenRecover)(emu)
                rec._calibrate(q)
                got.append((rec.encode_run(q, jobs), emu.decode(q)))
            (enc0, dec0), (enc1, dec1) = got
            assert [e[:2] for e in enc0] == [e[:2] for e in enc1]
            assert all(np.array_equal(a[2], b[2]) for a, b in zip(enc0, enc1))
            assert np.array_equal(dec0[0], dec1[0]) and np.array_equal(dec0[1], dec1[1])
        assert max(runs) >= 36
    finally:
        emu.close()
