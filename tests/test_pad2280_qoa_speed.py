"""PAD-2280: the fast QOA decode gives the very samples the slow one gives."""
import random
import struct

import pytest

from pinball_decryptor.plugins.bof import qoa_codec as Q


def _pcm(samples, channels, seed):
    rng, v, out = random.Random(seed), 0, []
    for _ in range(samples * channels):
        v = max(-32768, min(32767, v + rng.randint(-9000, 9000)))
        out.append(v)
    return struct.pack("<%dh" % len(out), *out)


@pytest.mark.parametrize("samples,channels", [
    (1, 1), (20, 2), (5120, 1), (5121, 2), (12345, 2), (10240, 1)])
def test_same_samples_as_one_by_one(samples, channels):
    qoa = Q.encode(_pcm(samples, channels, samples), channels, 44100)
    fast = Q._decode_frames_at_once(qoa)
    assert fast is not None
    assert fast == Q._decode_one_by_one(qoa) == Q.decode(qoa)
    assert len(fast[0]) == samples * channels * 2
    assert abs(Q.length(qoa[:16]) - samples / 44100) < 1e-6


def test_a_cut_off_file_still_goes_the_slow_way():
    qoa = Q.encode(_pcm(9000, 2, 3), 2, 48000)[:-100]
    assert Q._decode_frames_at_once(qoa) is None
    assert Q.decode(qoa) == Q._decode_one_by_one(qoa)


def test_random_codes_that_clip():
    rng = random.Random(5)
    frame = 8 + 16 + 256 * 8
    body = b"".join(struct.pack(">BBBBHH", 1, 0, 0xAC, 0x44, 5120, frame)
                    + rng.randbytes(16 + 256 * 8) for _ in range(3))
    qoa = b"qoaf" + struct.pack(">I", 5120 * 3) + body
    assert Q._decode_frames_at_once(qoa) == Q._decode_one_by_one(qoa)
