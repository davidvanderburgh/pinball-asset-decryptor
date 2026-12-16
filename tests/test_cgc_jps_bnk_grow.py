"""Pulp Fiction sound banks: a replacement keeps its own length (PAD-2161).

The banks are built here the way the stock ones are laid out: a sound list
with one 68-byte record per buffer (PCM length and position, both through
the bank's length cipher), and zlib buffers whose 44-byte header carries the
PCM length and the source WAV's length the same way.
"""
import os
import struct
import wave
import zlib

from pinball_decryptor.plugins.cgc import jps_bnk as J

E = J._len_encode
D = J._len_decode
EXTRA = 176           # source WAV length over the PCM, as in the stock banks
FIRST = 0x8000        # where the first buffer starts


def _pcm(frames, seed=1):
    import random
    r = random.Random(seed)
    return bytes(r.getrandbits(8) for _ in range(frames * 4))


def _zlib_buffer(pcm):
    header = struct.pack(
        "<11I", 0x0E6F07BB, E(len(pcm) + EXTRA), 0x1385CA6D, 0xDB8E52BF,
        0xCBA86BDF, 0x3C4B88A6, 0x31933080, 0x3855CD0A, 0x9AC705CB,
        0xD16487E2, E(len(pcm)))
    return zlib.compress(header + pcm, 6), len(header) + len(pcm)


def _riff(pcm):
    fmt = struct.pack("<HHIIHH", 1, 2, 48000, 48000 * 4, 4, 16)
    body = (b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt
            + b"data" + struct.pack("<I", len(pcm)) + pcm)
    # The compiler overshoots the RIFF size; the repack keeps the overshoot.
    return b"RIFF" + struct.pack("<I", len(body) + 100) + body


def _bank(path, pcms, riff=False):
    out = bytearray(FIRST)
    out[0:12] = b"pfsndtest.txt"[:12]
    pos = 0
    payloads = []
    for j, pcm in enumerate(pcms):
        if riff:
            payload = _riff(pcm)
            dec = len(payload)
        else:
            payload, dec = _zlib_buffer(pcm)
        struct.pack_into("<I", out, J.JPS_TABLE_PCM_AT + 68 * j, E(len(pcm)))
        struct.pack_into("<I", out, J.JPS_TABLE_POS_AT + 68 * j, E(pos))
        pos += dec
        payloads.append(payload)
    for j, payload in enumerate(payloads):
        if not riff:
            if j:
                out += b"\x00" * 4
            out[-4:] = J._encode_length_prefix(len(payload))
        out += payload
    with open(path, "wb") as f:
        f.write(out)
    return str(path)


def _wav(path, pcm):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(pcm)
    return str(path)


def _table(data, bnk):
    """(pcm_len, position) per buffer, decoded from the sound list."""
    return [(D(struct.unpack_from("<I", data, J.JPS_TABLE_PCM_AT + 68 * b.index)[0]),
             D(struct.unpack_from("<I", data, J.JPS_TABLE_POS_AT + 68 * b.index)[0]))
            for b in bnk.buffers]


def _check_consistent(path, riff=False):
    """The rebuilt bank reads back the way the stock ones do."""
    data = open(path, "rb").read()
    bnk = J.parse_bnk(path)
    pos = 0
    for b, (plen, at) in zip(bnk.buffers, _table(data, bnk)):
        assert at == pos
        payload = data[b.bnk_offset:b.bnk_offset + b.compressed_size]
        if riff:
            assert plen == J._riff_data_span(payload)[1]
        else:
            assert plen == b.decompressed_size - 44
            assert D(b.hash2) == plen
            assert D(b.hash1) == plen + EXTRA
            prefix = struct.unpack_from("<I", data, b.bnk_offset - 4)[0]
            assert D(prefix) == b.compressed_size
        pos += b.decompressed_size
    return bnk, data


def _decoded_pcm(path, index):
    data = open(path, "rb").read()
    b = J.parse_bnk(path).buffers[index]
    payload = data[b.bnk_offset:b.bnk_offset + b.compressed_size]
    return J._stock_pcm(b, payload)


def test_longer_zlib_sound_keeps_its_length(tmp_path):
    pcms = [_pcm(1000, 1), _pcm(2000, 2), _pcm(1500, 3)]
    src = _bank(tmp_path / "pfsndtest.bnk", pcms)
    longer = _pcm(5000, 9)
    _wav(tmp_path / "w" / "pfsndtest_sound_001.wav", longer)
    out = str(tmp_path / "out.bnk")
    s = J.repack_bnk(src, str(tmp_path / "w"), out, grow=lambda p: True)
    assert s["grown"] == [1]
    assert not s.get("clamp_notes")
    _check_consistent(out)
    assert _decoded_pcm(out, 1) == longer
    assert _decoded_pcm(out, 0) == pcms[0]
    assert _decoded_pcm(out, 2) == pcms[2]


def test_shorter_zlib_sound_keeps_its_length(tmp_path):
    pcms = [_pcm(1000, 1), _pcm(2000, 2), _pcm(1500, 3)]
    src = _bank(tmp_path / "pfsndtest.bnk", pcms)
    _wav(tmp_path / "w" / "pfsndtest_sound_000.wav", pcms[0][:400 * 4])
    out = str(tmp_path / "out.bnk")
    s = J.repack_bnk(src, str(tmp_path / "w"), out, grow=lambda p: True)
    assert s["grown"] == [0]
    _check_consistent(out)
    assert _decoded_pcm(out, 0) == pcms[0][:400 * 4]


def test_longer_music_stream_keeps_its_length(tmp_path):
    pcms = [_pcm(3000, 1), _pcm(2000, 2), _pcm(1000, 3)]
    src = _bank(tmp_path / "pfmusic.bnk", pcms, riff=True)
    longer = _pcm(6000, 9)
    _wav(tmp_path / "w" / "pfmusic_sound_001.wav", longer)
    out = str(tmp_path / "out.bnk")
    s = J.repack_bnk(src, str(tmp_path / "w"), out, grow=lambda p: True)
    assert s["grown"] == [1]
    bnk, data = _check_consistent(out, riff=True)
    assert len(bnk.buffers) == 3
    assert _decoded_pcm(out, 1) == longer
    b = bnk.buffers[1]
    riff_size = struct.unpack_from("<I", data, b.bnk_offset + 4)[0]
    assert riff_size == b.decompressed_size - 8 + 100   # overshoot kept


def test_cut_box_fits_to_the_stock_length(tmp_path):
    pcms = [_pcm(1000, 1), _pcm(2000, 2)]
    src = _bank(tmp_path / "pfsndtest.bnk", pcms)
    _wav(tmp_path / "w" / "pfsndtest_sound_001.wav", _pcm(5000, 9))
    out = str(tmp_path / "out.bnk")
    s = J.repack_bnk(src, str(tmp_path / "w"), out, grow=lambda p: False)
    assert not s.get("grown")
    assert any("cut to the original's" in n for n in s["clamp_notes"])
    assert len(_decoded_pcm(out, 1)) == len(pcms[1])
    assert os.path.getsize(out) - os.path.getsize(src) < 2000  # recompress only


def test_unreadable_sound_list_falls_back_to_the_fit(tmp_path):
    pcms = [_pcm(1000, 1), _pcm(2000, 2)]
    src = _bank(tmp_path / "pfsndtest.bnk", pcms)
    data = bytearray(open(src, "rb").read())
    struct.pack_into("<I", data, J.JPS_TABLE_POS_AT + 68, 12345)
    open(src, "wb").write(data)
    _wav(tmp_path / "w" / "pfsndtest_sound_001.wav", _pcm(5000, 9))
    out = str(tmp_path / "out.bnk")
    s = J.repack_bnk(src, str(tmp_path / "w"), out, grow=lambda p: True)
    assert not s.get("grown")
    assert any("kept at the original's length" in n for n in s["clamp_notes"])
    assert len(_decoded_pcm(out, 1)) == len(pcms[1])


def test_every_length_below_the_modulus_comes_back():
    # The modulus is the product of two distinct primes, so even multiples
    # of them (the case that would break a non-square-free one) round-trip:
    # no clip ever needs padding to be recorded.
    for n in (61967 * 4, 62989 * 8, 61967 * 62989 - 1, 1, 0):
        assert D(E(n)) == n


def test_without_grow_nothing_changes_length(tmp_path):
    pcms = [_pcm(1000, 1), _pcm(2000, 2)]
    src = _bank(tmp_path / "pfsndtest.bnk", pcms)
    _wav(tmp_path / "w" / "pfsndtest_sound_000.wav", _pcm(300, 9))
    out = str(tmp_path / "out.bnk")
    s = J.repack_bnk(src, str(tmp_path / "w"), out)
    assert any("padded with silence" in n for n in s["clamp_notes"])
    assert len(_decoded_pcm(out, 0)) == len(pcms[0])
    data = open(out, "rb").read()
    assert data[:FIRST - 4] == open(src, "rb").read()[:FIRST - 4]
