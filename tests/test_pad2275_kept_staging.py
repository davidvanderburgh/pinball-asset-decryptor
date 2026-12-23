"""PAD-2275: what a Write works out from the card and its staged sound bank is kept between builds,
and worked out again whenever the card, the staged bank or the code is another."""
import os
import wave

import numpy as np
import pytest

from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import kept_staging as KS
from pinball_decryptor.plugins.stern import mode_sounds as MS
from pinball_decryptor.plugins.stern.spike2 import sfx_names as SN
from pinball_decryptor.plugins.stern.spike2 import sound_requests as SR
from tests.test_extras_pipeline import setup_pipeline


@pytest.fixture
def cache(tmp_path, monkeypatch):
    d = tmp_path / "params_cache"
    d.mkdir()
    monkeypatch.setattr(E, "_params_cache_dir", lambda: str(d))
    monkeypatch.delenv("PAD_STERN_AUDIO_CACHE", raising=False)
    monkeypatch.setattr(E, "_WHOLE_ONCE", [None, None])
    return d


STOCK = [{"idx": 1, "findkey": b"\x01\xff", "off": 64, "n": 100},
         {"idx": 2, "findkey": b"\x02", "off": 164, "n": 50}]
DERIVED = [dict(STOCK[0], grown=True, n=900), STOCK[1]]
READS = {5, 4096, 1 << 40, 7}


@pytest.fixture
def project(tmp_path, cache, monkeypatch):
    """A project, its card's program and staged bank, and a stand-in derive that counts."""
    class P:
        dir = str(tmp_path / "project")
        gr = str(tmp_path / "game_real")
        img = str(tmp_path / "image.bin")
        derives = 0
        lines = []
        reads = READS

        def build(self, stock=STOCK):
            return E._derive_grown_kept(self.dir, self.gr, self.img, stock,
                                        lambda m, *a: self.lines.append(m))

        def poke(self, path, at, byte=b"\x99"):
            st = os.stat(path)
            with open(path, "r+b") as f:
                f.seek(at)
                f.write(byte)
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))     # the date says nothing
    p = P()
    p.lines = []
    os.makedirs(p.dir)
    with open(p.gr, "wb") as f:
        f.write(b"\x7fELF" + bytes(5000))
    with open(p.img, "wb") as f:
        f.write(bytes(40 << 20))

    def derive(gr, img, stock, log, progress=None):
        p.derives += 1
        return [dict(r) for r in DERIVED], None if p.reads is None else set(p.reads)
    monkeypatch.setattr(E, "_derive_grown", derive)
    monkeypatch.setattr(E, "_DERIVE_GROWN", derive)          # as if it were the app's own
    return p


def test_the_second_build_uses_the_first_ones_derive(project):
    first = project.build()
    second = project.build()
    assert project.derives == 1
    assert second == first == (DERIVED, READS)
    assert isinstance(second[0][0]["findkey"], bytes) and isinstance(second[1], set)
    assert any("used again: 1 sound(s) at a new length; the other 1" in m for m in project.lines)


def test_a_derive_without_its_reads_is_kept_as_such(project):
    project.reads = None
    assert project.build() == project.build() == (DERIVED, None)
    assert project.derives == 1


def test_a_changed_byte_in_the_middle_of_the_bank_derives_again(project):
    project.build()
    project.poke(project.img, 20 << 20)
    project.build()
    assert project.derives == 2


def test_another_card_derives_again(project):
    project.build()
    project.poke(project.gr, 2500)
    project.build()
    assert project.derives == 2


def test_a_longer_bank_or_another_stock_table_derives_again(project):
    project.build()
    with open(project.img, "ab") as f:
        f.write(b"\0")
    project.build()
    assert project.derives == 2
    project.build([dict(STOCK[0], n=101), STOCK[1]])
    assert project.derives == 3


def test_another_app_code_derives_again(project, monkeypatch):
    project.build()
    monkeypatch.setattr(E, "_audio_encoder_fingerprint", lambda: "enc-another")
    project.build()
    assert project.derives == 2
    monkeypatch.setattr(E, "_DERIVE_REV", E._DERIVE_REV + 1)
    project.build()
    assert project.derives == 3


@pytest.mark.parametrize("harm", ["cut", "garbage", "flip", "empty"])
def test_a_damaged_entry_is_derived_again_and_replaced(project, harm):
    project.build()
    path = KS.grown_path(project.dir)
    data = open(path, "rb").read()
    bad = {"cut": data[:-9], "garbage": b"\x80\x04." * 50, "empty": b"",
           "flip": data[:-9] + bytes([data[-9] ^ 1]) + data[-8:]}[harm]
    with open(path, "wb") as f:
        f.write(bad)
    assert project.build() == (DERIVED, READS)
    assert project.derives == 2
    assert project.build() == (DERIVED, READS)
    assert project.derives == 2


def test_the_switch_turns_it_off(project, monkeypatch):
    monkeypatch.setenv("PAD_STERN_AUDIO_CACHE", "0")
    project.build(), project.build()
    assert project.derives == 2 and not os.path.exists(KS.grown_path(project.dir))


def test_a_failed_derive_keeps_nothing(project, monkeypatch):
    def fail(*a, **k):
        raise RuntimeError("the grown sound table moved")
    monkeypatch.setattr(E, "_derive_grown", fail)
    monkeypatch.setattr(E, "_DERIVE_GROWN", fail)
    with pytest.raises(RuntimeError):
        project.build()
    assert not os.path.exists(KS.grown_path(project.dir))


def test_no_project_folder_derives_each_time(project):
    project.dir = None
    project.build(), project.build()
    assert project.derives == 2


def test_the_derive_wrapper_does_not_change_the_encoders_key():
    """A change to the kept answers must not make every project encode every sound again."""
    reached = set()
    E._code_closure_digest(E, E._AUDIO_ENCODER_ROOTS, reached=reached)
    assert not reached & {"kept_staging", "_derive_grown_kept", "_whole_descriptors_kept", "_audio_decodes"}


# ---- the entries -------------------------------------------------------------------------
def test_a_value_that_would_not_read_back_is_not_kept(tmp_path):
    p = str(tmp_path / "e.bin")
    assert KS.store(p, "k", [(1, b"x", None, 2.5, {3: "y"})])
    assert KS.load(p, "k") == ([(1, b"x", None, 2.5, {3: "y"})], [])
    assert KS.load(p, "other") is None
    q = str(tmp_path / "q.bin")
    assert not KS.store(q, "k", [object()])
    assert os.listdir(tmp_path) == ["e.bin"]


def test_file_digest_reads_every_byte(tmp_path):
    p = str(tmp_path / "f")
    seen = set()
    for size in (0, 1, KS._CHUNK - 1, KS._CHUNK, KS._CHUNK + 1, 2 * KS._CHUNK + 5):
        with open(p, "wb") as f:
            f.write(bytes(size))
        seen.add(KS.file_digest(p))
        if size:
            with open(p, "r+b") as f:
                f.seek(size - 1)
                f.write(b"\1")
            seen.add(KS.file_digest(p))
    assert len(seen) == 11


def test_only_the_answers_used_last_stay(cache, monkeypatch):
    monkeypatch.setattr(KS, "SHARED_MAX", 3)
    for i in range(6):
        KS.shared(lambda: KS.key_of(i), lambda: [i])
        for n, e in enumerate(sorted(os.scandir(cache), key=lambda e: e.stat().st_mtime_ns)):
            os.utime(e.path, (1000 + n, 1000 + n))
    assert len(os.listdir(cache)) == 3
    calls = []
    assert KS.shared(lambda: KS.key_of(5), lambda: calls.append(1) or [9]) == [5] and not calls


def test_the_stale_sweep_knows_the_entries(cache):
    KS.shared(lambda: KS.key_of(1), lambda: [1])
    name, = os.listdir(cache)
    assert sum(1 for _s, rx in E._CACHE_KINDS if rx.match(name)) == 1


# ---- the card-only answers ---------------------------------------------------------------
def test_the_descriptors_are_read_once_for_the_same_bank(cache, tmp_path, monkeypatch):
    gr, img = tmp_path / "game_real", tmp_path / "image.bin"
    gr.write_bytes(b"g" * 100), img.write_bytes(b"i" * 100)
    calls = []

    def read(g, i):
        calls.append(i)
        return [(3, 64, b"\x01\x02")]
    monkeypatch.setattr(E, "_whole_descriptors", read)
    # a stand-in is always asked, and never kept
    E._whole_descriptors_kept(str(gr), str(img))
    assert not os.listdir(cache)
    monkeypatch.setattr(E, "_WHOLE_DESCRIPTORS", read)

    def later():                                             # another run of the app
        E._WHOLE_ONCE[:] = [None, None]
        return E._whole_descriptors_kept(str(gr), str(img))
    del calls[:]
    assert later() == later() == [(3, 64, b"\x01\x02")]
    assert len(calls) == 1
    # the plain reader the sound banks use finds it in this run's memory
    assert E._whole_descriptors_once(str(gr), str(img)) == [(3, 64, b"\x01\x02")] and len(calls) == 1
    img.write_bytes(b"i" * 50 + b"X" + b"i" * 49)
    later()
    assert len(calls) == 2
    monkeypatch.setattr(SN, "sid_ceiling", lambda img: 7)
    later()
    assert len(calls) == 3


def test_a_yes_from_the_codec_check_is_kept_and_a_no_is_not(cache, tmp_path):
    gr = tmp_path / "game_real"
    gr.write_bytes(b"g" * 100)
    calls, answer = [], [False]

    def audio_decode_supported(path):
        calls.append(path)
        return answer[0]
    ask = lambda: E._audio_decodes(str(gr), audio_decode_supported)          # noqa: E731
    ask(), ask()
    assert len(calls) == 2 and not os.listdir(cache)          # a stand-in
    audio_decode_supported.__module__ = E.__package__ + ".spike2.emulator"
    assert ask() is False and ask() is False and len(calls) == 4
    answer[0] = True
    assert ask() is True and ask() is True and len(calls) == 5
    gr.write_bytes(b"h" * 100)
    ask()
    assert len(calls) == 6


def test_the_request_table_is_kept_for_a_whole_program(cache, monkeypatch):
    calls = []

    def scan(fw, fragments):
        calls.append(fragments)
        return (12, 4096) if fragments > 5 else (None, None)
    monkeypatch.setattr(SR, "_locate_sound_requests", scan)
    monkeypatch.setattr(SR, "_SCAN", scan)

    def later(fw, n):
        SR._FOUND.clear()
        return SR.locate_sound_requests(fw, n)
    big = bytes(2 << 20)
    try:
        assert later(big, 9) == later(big, 9) == (12, 4096) and len(calls) == 1
        later(big[:-1] + b"\1", 9), later(big, 10)
        assert len(calls) == 3
        assert later(big, 2) == later(big, 2) == (None, None) and len(calls) == 5
    finally:
        SR._FOUND.clear()


# ---- the mode music loops ----------------------------------------------------------------
def _loop_as_before(a, min_frames, xfade_ms, edge_ms):
    """loop_wav's arithmetic before PAD-2275, for a 44.1 kHz source."""
    a = a.astype(np.float64)
    n = len(a)
    x = int(round(xfade_ms * 44.1))
    if n % MS.LOOP_STEP == 0 and MS._seam_ok(a / 32768.0):
        body = a
    else:
        head, best, best_l = a[:x].ravel(), -2.0, None
        hi = (n - x) // MS.LOOP_STEP * MS.LOOP_STEP
        for cut in range(hi, max(MS.LOOP_STEP, hi - 200 * MS.LOOP_STEP) - 1, -MS.LOOP_STEP):
            tail = a[cut:cut + x].ravel()
            den = float(np.linalg.norm(head) * np.linalg.norm(tail))
            score = float(np.dot(head, tail)) / den if den > 0 else 0.0
            if score > best + 1e-9:
                best, best_l = score, cut
        body = a[:best_l].copy()
        w = np.linspace(0.0, 1.0, x)[:, None]
        body[:x] = a[:x] * np.sqrt(w) + a[best_l:best_l + x] * np.sqrt(1.0 - w)
    pcm = np.clip(np.round(body), -32768, 32767).astype("<i2").tobytes()
    b = np.frombuffer(pcm * max(1, -(-min_frames // len(body))), "<i2").reshape(-1, a.shape[1])
    b = b.astype(np.float64)
    k = min(len(b) // 2, int(round(edge_ms * 44.1)))
    if k > 1:
        ramp = (0.5 - 0.5 * np.cos(np.linspace(0.0, np.pi, k)))[:, None]
        b[:k] *= ramp
        b[len(b) - k:] *= ramp[::-1]
    return np.clip(np.round(b), -32768, 32767).astype("<i2").tobytes()


@pytest.mark.parametrize("ch", [1, 2])
@pytest.mark.parametrize("edge_ms", [0.0, 12.0])
@pytest.mark.parametrize("frames", [100_003, MS.LOOP_STEP * 60])
def test_the_faster_loop_gives_the_same_sound(tmp_path, ch, edge_ms, frames):
    t = np.arange(frames)[:, None]
    noise = np.random.default_rng(5).normal(0, 9000, (frames, ch))
    a = np.clip(22000 * np.sin(t * 0.031 + np.arange(ch)) + noise, -32768, 32767).astype("<i2")
    src, dst = str(tmp_path / "s.wav"), str(tmp_path / "d.wav")
    with wave.open(src, "wb") as w:
        w.setnchannels(ch), w.setsampwidth(2), w.setframerate(44100)
        w.writeframes(a.tobytes())
    MS.loop_wav(src, dst, 250_000, edge_ms=edge_ms)
    with wave.open(dst, "rb") as w:
        got = w.readframes(w.getnframes())
    assert got == _loop_as_before(a, 250_000, MS.LOOP_XFADE_MS, edge_ms)


# ---- a canceled build --------------------------------------------------------------------
def test_a_build_canceled_in_the_engine_leaves_no_marker(tmp_path, monkeypatch):
    """The engine returns normally from a cancel, its card deleted.  The build went on to Remote
    access, left the "incomplete" marker beside no card, and the next build had to be a whole one."""
    from pinball_decryptor.core import ssh_card
    from pinball_decryptor.plugins.stern import pipeline as P
    pipe, events, out = setup_pipeline(tmp_path, monkeypatch)
    monkeypatch.setattr(ssh_card, "apply_to_build", lambda *a, **k: events.append("ssh"))

    def canceled(*a, **k):
        pipe.cancel()
        return (0, 0, 0, 0), "", ""
    monkeypatch.setattr(P.engine, "write_image", canceled)
    pipe.run()
    assert "ssh" not in events
    assert events[-1][0] is False and "ancel" in events[-1][1]
    assert not os.path.exists(str(ssh_card.pending_marker(str(out))))
