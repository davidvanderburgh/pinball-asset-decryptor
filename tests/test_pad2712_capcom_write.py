"""PAD-2712: Capcom Write, on made-up chips with real (encoded) MPEG frames."""
import wave

import numpy as np
import pytest

from pinball_decryptor.core.audio import find_ffmpeg
from pinball_decryptor.plugins.pinmame_classic import capcom_sound as cap, capcom_write as W

pytestmark = pytest.mark.skipif(not find_ffmpeg(), reason="needs ffmpeg")
HEAD = bytes.fromhex("fffd18c0")


def chip(banks=2):
    d = bytearray(np.random.default_rng(3).integers(0, 256, banks * 0x8000, dtype=np.uint8).tobytes())
    d[0x41] = banks
    d[0x57:0x5A] = W.chip_sum(d).to_bytes(3, "big")
    return bytes(d)


def sounds():
    """Two sounds of five frames in chip 1."""
    out = {}
    for n in range(2):
        frames = [(1, 0x400 + (n * 5 + i) * 147) for i in range(5)]
        out[1, n] = cap.CapcomSound(chip=1, number=n, flag=1, frames=frames)
    return out


def test_sum_reads_every_201st_byte_of_every_bank():
    d = bytearray(2 * 0x8000)
    d[0x41] = 2
    d[0x5A] = 1
    d[0x5A + 201] = 2
    d[0x5B] = 100                                   # not one it reads
    steps = -(-(0x8000 - 0x5A) // 201)
    d[0x8000 + 0x5A + steps * 201 - 0x8000] = 4     # the second bank goes on from there
    assert W.chip_sum(d) == 7


def test_put_changes_the_frames_and_the_sum_only():
    chips, all_ = {1: chip(), 2: chip()}, sounds()
    new = W.encode(find_ffmpeg(), np.sin(np.arange(5 * 1152) * .1) * 9000, [HEAD] * 5)
    out = W.put(chips, all_, {(1, 1): new})
    assert set(out) == {1}
    may = set(range(0x57, 0x5A)) | {a + i for _c, a in all_[1, 1].frames for i in range(144)}
    assert {i for i, (a, b) in enumerate(zip(chips[1], out[1])) if a != b} <= may
    assert int.from_bytes(out[1][0x57:0x5A], "big") == W.chip_sum(out[1])
    assert W.frames_of(out, all_[1, 1]) == new


def test_nothing_changed_changes_no_chip():
    assert W.put({1: chip()}, sounds(), {}) == {}


def test_encoded_frames_keep_headers_and_timing():
    x = np.zeros(8 * 1152)
    x[2000:6000] = np.sin(np.arange(4000) * .2) * 9000
    frames = W.encode(find_ffmpeg(), x, [HEAD] * 8)
    assert all(len(f) == cap.FRAME_BYTES and f[:4] == HEAD for f in frames)
    y = W.original_pcm(find_ffmpeg(), frames).astype(float)
    lag = np.correlate(y, x[1900:6100], "valid").argmax() - 1900
    assert abs(lag) <= 1


def test_fit_keeps_the_length(tmp_path):
    path = tmp_path / "long.wav"
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, 44100, 0, "NONE", ""))
        w.writeframes((np.sin(np.arange(44100) * .05) * 9000).astype("<i2").tobytes())
    old = W.encode(find_ffmpeg(), np.sin(np.arange(5 * 1152) * .1) * 9000, [HEAD] * 5)
    new, seconds = W.fit(find_ffmpeg(), old, str(path), 0.0, 0.0, "loudness")
    assert len(new) == 5 and seconds == pytest.approx(1.0) and new != old


def test_a_frame_two_sounds_play_is_found():
    all_ = sounds()
    all_[1, 1].frames[0] = all_[1, 0].frames[0]
    assert W.shared(all_.values()) == {(1, 0), (1, 1)}
    assert W.shared(sounds().values()) == set()


def test_names():
    assert W.key_of("audio/u29_035.wav") == (2, 35)
    assert W.key_of("audio/other.wav") is None
