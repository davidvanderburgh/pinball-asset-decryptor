"""ETC2 texture decoding (PAD-2090), numpy only.

Pokemon 0.88's Godot pack keeps nearly every picture as an ETC2 texture
(Godot ``Image::FORMAT_ETC2_RGB8`` / ``FORMAT_ETC2_RGBA8``), where 0.87 kept
lossless WebP.  This turns one level of such a texture back into pixels, the
way the GPU reads it (Khronos Data Format spec, ETC2 / EAC), so Extract can put
the pictures out on any platform.

A 4x4 block is 8 bytes of colour (RGB8) or 8 bytes of EAC alpha then 8 of
colour (RGBA8), blocks row by row.  Colour blocks are ETC1 individual or
differential, or ETC2's T, H and planar modes (a differential block whose
red, green or blue sum leaves 0..31).
"""

from __future__ import annotations

import numpy as np

FORMAT_ETC2_RGB8 = 30
FORMAT_ETC2_RGBA8 = 31

_MOD = np.array([[2, 8], [5, 17], [9, 29], [13, 42],
                 [18, 60], [24, 80], [33, 106], [47, 183]], np.int32)
_DIST = np.array([3, 6, 11, 16, 23, 32, 41, 64], np.int32)
_EAC = np.array([
    [-3, -6, -9, -15, 2, 5, 8, 14], [-3, -7, -10, -13, 2, 6, 9, 12],
    [-2, -5, -8, -13, 1, 4, 7, 12], [-2, -4, -6, -13, 1, 3, 5, 12],
    [-3, -6, -8, -12, 2, 5, 7, 11], [-3, -7, -9, -11, 2, 6, 8, 10],
    [-4, -7, -8, -11, 3, 6, 7, 10], [-3, -5, -8, -11, 2, 4, 7, 10],
    [-2, -6, -8, -10, 1, 5, 7, 9], [-2, -5, -8, -10, 1, 4, 7, 9],
    [-2, -4, -8, -10, 1, 3, 7, 9], [-2, -5, -7, -10, 1, 4, 6, 9],
    [-3, -4, -7, -10, 2, 3, 6, 9], [-1, -2, -3, -10, 0, 1, 2, 9],
    [-4, -6, -8, -9, 3, 5, 7, 8], [-3, -5, -7, -9, 2, 4, 6, 8]], np.int32)

# pixel p of a block (p = x * 4 + y, the spec's column order) as (y, x)
_PY = np.arange(16) % 4
_PX = np.arange(16) // 4


def block_bytes(fmt):
    return {FORMAT_ETC2_RGB8: 8, FORMAT_ETC2_RGBA8: 16}.get(fmt)


def level_size(fmt, width, height):
    """Bytes of one level of a *width* x *height* texture."""
    return ((width + 3) // 4) * ((height + 3) // 4) * block_bytes(fmt)


def _bits(word, hi, lo):
    return ((word >> np.uint64(lo)) & np.uint64((1 << (hi - lo + 1)) - 1)).astype(np.int32)


def _ext(v, n):
    return (v << (8 - n)) | (v >> (2 * n - 8))


def _signed3(v):
    return np.where(v >= 4, v - 8, v)


def _colour(words):
    """(N, 16, 3) uint8 pixels of the N 64-bit colour blocks *words*."""
    n = len(words)
    out = np.zeros((n, 16, 3), np.int32)
    diff = _bits(words, 33, 33).astype(bool)
    flip = _bits(words, 32, 32).astype(bool)
    msb = np.stack([_bits(words, 16 + p, 16 + p) for p in range(16)], 1)
    lsb = np.stack([_bits(words, p, p) for p in range(16)], 1)
    idx = msb * 2 + lsb                                  # (N, 16)

    # base colours of the individual / differential modes
    r5, g5, b5 = _bits(words, 63, 59), _bits(words, 55, 51), _bits(words, 47, 43)
    r2 = r5 + _signed3(_bits(words, 58, 56))
    g2 = g5 + _signed3(_bits(words, 50, 48))
    b2 = b5 + _signed3(_bits(words, 42, 40))
    t_mode = diff & ((r2 < 0) | (r2 > 31))
    h_mode = diff & ~t_mode & ((g2 < 0) | (g2 > 31))
    p_mode = diff & ~t_mode & ~h_mode & ((b2 < 0) | (b2 > 31))
    etc1 = ~(t_mode | h_mode | p_mode)

    if etc1.any():
        w = words[etc1]
        d = diff[etc1]
        c1 = np.where(d[:, None],
                      np.stack([_ext(r5[etc1], 5), _ext(g5[etc1], 5), _ext(b5[etc1], 5)], 1),
                      np.stack([_ext(_bits(w, 63, 60), 4), _ext(_bits(w, 55, 52), 4),
                                _ext(_bits(w, 47, 44), 4)], 1))
        r2c, g2c, b2c = (np.clip(v[etc1], 0, 31) for v in (r2, g2, b2))
        c2 = np.where(d[:, None],
                      np.stack([_ext(r2c, 5), _ext(g2c, 5), _ext(b2c, 5)], 1),
                      np.stack([_ext(_bits(w, 59, 56), 4), _ext(_bits(w, 51, 48), 4),
                                _ext(_bits(w, 43, 40), 4)], 1))
        cw1, cw2 = _bits(w, 39, 37), _bits(w, 36, 34)
        fl = flip[etc1][:, None]
        second = np.where(fl, _PY[None, :] >= 2, _PX[None, :] >= 2)    # (M, 16)
        base = np.where(second[:, :, None], c2[:, None, :], c1[:, None, :])
        cw = np.where(second, cw2[:, None], cw1[:, None])
        i = idx[etc1]
        mag = _MOD[cw, i & 1]
        delta = np.where(i >= 2, -mag, mag)
        out[etc1] = base + delta[:, :, None]

    if t_mode.any():
        w = words[t_mode]
        c1 = np.stack([_ext((_bits(w, 60, 59) << 2) | _bits(w, 57, 56), 4),
                       _ext(_bits(w, 55, 52), 4), _ext(_bits(w, 51, 48), 4)], 1)
        c2 = np.stack([_ext(_bits(w, 47, 44), 4), _ext(_bits(w, 43, 40), 4),
                       _ext(_bits(w, 39, 36), 4)], 1)
        d = _DIST[(_bits(w, 35, 34) << 1) | _bits(w, 32, 32)][:, None]
        paint = np.stack([c1, c2 + d, c2, c2 - d], 1)                  # (M, 4, 3)
        out[t_mode] = np.take_along_axis(paint, idx[t_mode][:, :, None], 1)

    if h_mode.any():
        w = words[h_mode]
        r1, g1 = _bits(w, 62, 59), (_bits(w, 58, 56) << 1) | _bits(w, 52, 52)
        b1 = (_bits(w, 51, 51) << 3) | _bits(w, 49, 47)
        r2h, g2h, b2h = _bits(w, 46, 43), _bits(w, 42, 39), _bits(w, 38, 35)
        ge = ((r1 << 8) | (g1 << 4) | b1) >= ((r2h << 8) | (g2h << 4) | b2h)
        d = _DIST[(_bits(w, 34, 34) << 2) | (_bits(w, 32, 32) << 1) | ge.astype(np.int32)][:, None]
        c1 = np.stack([_ext(r1, 4), _ext(g1, 4), _ext(b1, 4)], 1)
        c2 = np.stack([_ext(r2h, 4), _ext(g2h, 4), _ext(b2h, 4)], 1)
        paint = np.stack([c1 + d, c1 - d, c2 + d, c2 - d], 1)
        out[h_mode] = np.take_along_axis(paint, idx[h_mode][:, :, None], 1)

    if p_mode.any():
        w = words[p_mode]
        ro = _ext(_bits(w, 62, 57), 6)
        go = _ext((_bits(w, 56, 56) << 6) | _bits(w, 54, 49), 7)
        bo = _ext((_bits(w, 48, 48) << 5) | (_bits(w, 44, 43) << 3) | _bits(w, 41, 39), 6)
        rh = _ext((_bits(w, 38, 34) << 1) | _bits(w, 32, 32), 6)
        gh = _ext(_bits(w, 31, 25), 7)
        bh = _ext(_bits(w, 24, 19), 6)
        rv = _ext(_bits(w, 18, 13), 6)
        gv = _ext(_bits(w, 12, 6), 7)
        bv = _ext(_bits(w, 5, 0), 6)
        x, y = _PX[None, :], _PY[None, :]
        chans = []
        for o, h, v in ((ro, rh, rv), (go, gh, gv), (bo, bh, bv)):
            o, h, v = o[:, None], h[:, None], v[:, None]
            chans.append((x * (h - o) + y * (v - o) + 4 * o + 2) >> 2)
        out[p_mode] = np.stack(chans, 2)

    return np.clip(out, 0, 255).astype(np.uint8)


def _alpha(words):
    """(N, 16) uint8 alpha of the N 64-bit EAC blocks *words*."""
    base = _bits(words, 63, 56)[:, None]
    mult = _bits(words, 55, 52)[:, None]
    table = _EAC[_bits(words, 51, 48)]                                 # (N, 8)
    sel = np.stack([_bits(words, 47 - 3 * p, 45 - 3 * p) for p in range(16)], 1)
    a = base + np.take_along_axis(table, sel, 1) * mult
    return np.clip(a, 0, 255).astype(np.uint8)


def decode(data, fmt, width, height):
    """An (height, width, 3 or 4) uint8 array of the ETC2 level *data*."""
    bb = block_bytes(fmt)
    if bb is None:
        raise ValueError("not an ETC2 RGB8 / RGBA8 texture (format %d)" % fmt)
    bw, bh = (width + 3) // 4, (height + 3) // 4
    need = bw * bh * bb
    if len(data) < need:
        raise ValueError("the texture is %d bytes short" % (need - len(data)))
    words = np.frombuffer(bytes(data[:need]), ">u8").reshape(bw * bh, bb // 8)
    rgb = _colour(words[:, -1])
    if fmt == FORMAT_ETC2_RGBA8:
        px = np.concatenate([rgb, _alpha(words[:, 0])[:, :, None]], 2)
    else:
        px = rgb
    ch = px.shape[2]
    # (blocks, p, ch) with p = x * 4 + y -> (bh, 4 rows, bw, 4 cols, ch)
    img = px.reshape(bh, bw, 4, 4, ch).transpose(0, 3, 1, 2, 4).reshape(bh * 4, bw * 4, ch)
    return np.ascontiguousarray(img[:height, :width])
