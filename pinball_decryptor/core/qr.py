"""A QR code from a short piece of text, in plain Python (PAD-2292: the Phone page's link).

Byte mode, error correction level M, versions 1 to 10: up to 213 bytes, far more than a link on the home network.
:func:`matrix` gives the squares, :func:`svg_path` the same as one SVG path.
"""
from __future__ import annotations

#: version -> (error-correction bytes a block, [(blocks, data bytes a block)]), level M.
_BLOCKS = {
    1: (10, [(1, 16)]), 2: (16, [(1, 28)]), 3: (26, [(1, 44)]), 4: (18, [(2, 32)]), 5: (24, [(2, 43)]),
    6: (16, [(4, 27)]), 7: (18, [(4, 31)]), 8: (22, [(2, 38), (2, 39)]), 9: (22, [(3, 36), (2, 37)]),
    10: (26, [(4, 43), (1, 44)]),
}
_ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42],
          9: [6, 26, 46], 10: [6, 28, 50]}
_LEVEL_M = 0                                             # the two level bits of the format word
_MASKS = (
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: (r * c) % 2 + (r * c) % 3 == 0,
    lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
    lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0,
)

_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _mul(a, b):
    return _EXP[_LOG[a] + _LOG[b]] if a and b else 0


def error_bytes(data, count):
    """The *count* Reed-Solomon bytes that follow *data*."""
    gen = [1]
    for i in range(count):
        nxt = gen + [0]
        for j, g in enumerate(gen):
            nxt[j + 1] ^= _mul(g, _EXP[i])
        gen = nxt
    rem = [0] * count
    for byte in data:
        lead = byte ^ rem[0]
        rem = rem[1:] + [0]
        for j in range(count):
            rem[j] ^= _mul(gen[j + 1], lead)
    return rem


def _capacity(version):
    return sum(n * size for n, size in _BLOCKS[version][1])


def _codewords(data, version):
    bits = []

    def put(value, width):
        bits.extend((value >> i) & 1 for i in range(width - 1, -1, -1))

    room = _capacity(version) * 8
    put(4, 4)                                            # byte mode
    put(len(data), 8 if version < 10 else 16)
    for byte in data:
        put(byte, 8)
    put(0, min(4, room - len(bits)))
    put(0, -len(bits) % 8)
    out = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pads = (0xEC, 0x11)
    out += [pads[i % 2] for i in range(_capacity(version) - len(out))]

    ec, groups = _BLOCKS[version]
    blocks, at = [], 0
    for count, size in groups:
        for _ in range(count):
            blocks.append(out[at:at + size])
            at += size
    checks = [error_bytes(b, ec) for b in blocks]
    mixed = [b[i] for i in range(max(map(len, blocks))) for b in blocks if i < len(b)]
    return mixed + [c[i] for i in range(ec) for c in checks]


def _format_word(mask):
    value = (_LEVEL_M << 3) | mask
    rem = value
    for _ in range(10):
        rem = (rem << 1) ^ (0x537 if rem >> 9 else 0)
    return ((value << 10) | rem) ^ 0x5412


def _version_word(version):
    rem = version
    for _ in range(12):
        rem = (rem << 1) ^ (0x1F25 if rem >> 11 else 0)
    return (version << 12) | rem


def _frame(version):
    """``(squares, fixed)`` with every pattern that is not data drawn; the format squares are only reserved."""
    size = 17 + 4 * version
    grid = [[False] * size for _ in range(size)]
    fixed = [[False] * size for _ in range(size)]

    def put(r, c, dark):
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = dark
            fixed[r][c] = True

    for i in range(size):
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)
    for r0, c0 in ((3, 3), (3, size - 4), (size - 4, 3)):
        for dr in range(-4, 5):
            for dc in range(-4, 5):
                put(r0 + dr, c0 + dc, max(abs(dr), abs(dc)) not in (2, 4))
    centres = _ALIGN[version]
    corners = {(6, 6), (6, centres[-1]), (centres[-1], 6)} if centres else set()
    for r0 in centres:
        for c0 in centres:
            if (r0, c0) in corners:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    put(r0 + dr, c0 + dc, max(abs(dr), abs(dc)) != 1)
    _draw_format(put, size, 0)
    if version >= 7:
        word = _version_word(version)
        for i in range(18):
            dark = bool((word >> i) & 1)
            put(size - 11 + i % 3, i // 3, dark)
            put(i // 3, size - 11 + i % 3, dark)
    return grid, fixed


def _draw_format(put, size, mask):
    word = _format_word(mask)

    def bit(i):
        return bool((word >> i) & 1)

    for i in range(6):
        put(i, 8, bit(i))
    put(7, 8, bit(6))
    put(8, 8, bit(7))
    put(8, 7, bit(8))
    for i in range(9, 15):
        put(8, 14 - i, bit(i))
    for i in range(8):
        put(8, size - 1 - i, bit(i))
    for i in range(8, 15):
        put(size - 15 + i, 8, bit(i))
    put(size - 8, 8, True)


def _penalty(grid):
    size = len(grid)
    total = 0
    finder = ([True, False, True, True, True, False, True, False, False, False, False],
              [False, False, False, False, True, False, True, True, True, False, True])
    for lines in (grid, [list(col) for col in zip(*grid)]):
        for line in lines:
            run = 1
            for i in range(1, size + 1):
                if i < size and line[i] == line[i - 1]:
                    run += 1
                    continue
                if run >= 5:
                    total += run - 2
                run = 1
            total += 40 * sum(line[i:i + 11] in finder for i in range(size - 10))
    for r in range(size - 1):
        for c in range(size - 1):
            if grid[r][c] == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                total += 3
    dark = sum(map(sum, grid))
    return total + 10 * (abs(dark * 20 - size * size * 10) // (size * size))


def matrix(text):
    """*text* as rows of squares, True for dark, with no quiet zone. ValueError when it is too long."""
    data = text.encode("utf-8")
    for version in _BLOCKS:
        if len(data) + (2 if version < 10 else 3) <= _capacity(version):
            break
    else:
        raise ValueError("too long for this QR code: %d bytes" % len(data))
    size = 17 + 4 * version
    base, fixed = _frame(version)
    bits = [(byte >> i) & 1 for byte in _codewords(data, version) for i in range(7, -1, -1)]
    at, up, col = 0, True, size - 1
    while col > 0:
        if col == 6:
            col -= 1
        for r in (range(size - 1, -1, -1) if up else range(size)):
            for c in (col, col - 1):
                if not fixed[r][c]:
                    base[r][c] = bool(bits[at]) if at < len(bits) else False
                    at += 1
        up, col = not up, col - 2

    best = None
    for number, flips in enumerate(_MASKS):
        grid = [[v != (flips(r, c) and not fixed[r][c]) for c, v in enumerate(row)] for r, row in enumerate(base)]

        def put(r, c, dark, grid=grid):
            grid[r][c] = dark

        _draw_format(put, size, number)
        score = _penalty(grid)
        if best is None or score < best[0]:
            best = (score, grid)
    return best[1]


def svg_path(text, quiet=4):
    """``dict(size, path)``: the code as one SVG path in a *size* by *size* box, the white margin included."""
    grid = matrix(text)
    parts = []
    for r, row in enumerate(grid):
        c = 0
        while c < len(row):
            start = c
            while c < len(row) and row[c]:
                c += 1
            if c > start:
                parts.append("M%d %dh%dv1h-%dz" % (start + quiet, r + quiet, c - start, c - start))
            c += 1
    return {"size": len(grid) + 2 * quiet, "path": "".join(parts)}
