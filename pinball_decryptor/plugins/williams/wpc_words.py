"""The words a WPC game shows on its display, in its game ROM (PAD-2159, PAD-2782).

Every line - award names, mode titles, the attract lines, the operator menus - is a NUL-terminated string.  Used by
the Williams games and by Chicago Gaming's remakes, which run the same ROMs (plugins/cgc/wpc_text.py); what a row is,
and why a line can't grow, is told there.  Plain bytes in and out.
"""

import re
import struct

#: A display string: the font's characters (with lowercase only inside a
#: ``%`` code), three or more, NUL before and after.
_SPAN_RE = re.compile(rb"(?<=\x00)[\x20-\x7a]{3,}(?=\x00)")
_CODE_RE = re.compile(r"%[A-Za-z0-9]{1,3}")
_ALLOWED = re.compile(r"^[\x20-\x5f]*$")
_PAGE = 0x4000
_FIXED = 0x8000
_SUM_AT = 0xFFEE - _FIXED          # offsets inside the fixed 32 KB
_DELTA_AT = 0xFFEC - _FIXED


def rom_sum(raw):
    return sum(raw) & 0xFFFF


def is_wpc_rom(raw):
    """A WPC game ROM: a power-of-two size of 128 KB to 1 MB whose byte sum
    matches the checksum word it carries."""
    n = len(raw)
    if n < 0x20000 or n > 0x100000 or n & (n - 1):
        return False
    return rom_sum(raw) == struct.unpack_from(">H", raw, n - _FIXED + _SUM_AT)[0]


def _cpu(n, off):
    """``(CPU address, page start or None for the fixed area)`` of file
    offset *off* in a ROM of *n* bytes."""
    fixed = n - _FIXED
    if off >= fixed:
        return _FIXED + off - fixed, None
    return _PAGE + (off & (_PAGE - 1)), off & ~(_PAGE - 1)


def _shown(text):
    """Is ROM string *text* a line of display text?"""
    rest = _CODE_RE.sub("", text)
    # a line has a word once its codes are out ("%R2OA" is all code)
    if not re.search(r"[A-Z]{3}", rest):
        return False
    return bool(_ALLOWED.match(rest)) and not rest.startswith(("%", "@"))


def spans(raw):
    """``[(file offset, text)]`` of the display strings the code points at."""
    n = len(raw)
    fixed = n - _FIXED
    out = []
    for m in _SPAN_RE.finditer(raw):
        text = m.group().decode("latin-1")
        if not _shown(text):
            continue
        cpu, page = _cpu(n, m.start())
        word = struct.pack(">H", cpu)
        if raw.find(word, fixed, n) < 0 and (
                page is None or raw.find(word, page, page + _PAGE) < 0):
            continue
        out.append((m.start(), text))
    return out


def scan(raw, found=None):
    """The ROM's editable lines: ``[{"original", "budget", "fixed"}]``, one
    per distinct text, in ROM order.  *found*: those of :func:`spans` to take."""
    rows, seen = [], set()
    for _off, text in spans(raw) if found is None else found:
        if text not in seen:
            seen.add(text)
            rows.append({"original": text, "budget": len(text),
                         "fixed": True})
    return rows


def fit(orig, new):
    """*new* as the ROM will hold it in *orig*'s place, or ``(None, why)``."""
    new = new.upper()
    # the codes are written as the ROM has them (some lowercase)
    codes = _CODE_RE.findall(orig)
    got = re.findall(r"%[A-Z0-9]{1,3}", new)
    if [c.upper() for c in codes] != got:
        return None, "has to keep the game's codes (%s) as they are" % (
            " ".join(codes) or "none")
    parts = re.split(r"%[A-Z0-9]{1,3}", new)
    new = "".join(p + (codes[i] if i < len(codes) else "")
                  for i, p in enumerate(parts))
    if not _ALLOWED.match(_CODE_RE.sub("", new)):
        bad = sorted(set(c for c in _CODE_RE.sub("", new)
                         if not _ALLOWED.match(c)))
        return None, "uses characters the game's font doesn't have (%s)" % (
            "".join(bad))
    if len(new) > len(orig):
        return None, "is longer than the %d characters there is room for" % (
            len(orig))
    # ended early, not filled up with spaces: the games center most lines, and
    # spaces at the end would push the words to the left
    return new.ljust(len(orig), "\0"), None


def balance(raw):
    """Make ROM *raw* (a bytearray) sum to its checksum word again through the balance
    word at 0xFFEC, and the checksum's high byte if need be.  Returns False
    when it can't."""
    n = len(raw)
    d_at, s_at = n - _FIXED + _DELTA_AT, n - _FIXED + _SUM_AT
    rest = (sum(raw) - raw[d_at] - raw[d_at + 1] - raw[s_at]) & 0xFFFF
    lo = raw[s_at + 1]
    for hi in [raw[s_at]] + [h for h in range(256) if h != raw[s_at]]:
        target = (hi << 8) | lo
        need = (target - rest - hi) & 0xFFFF      # the balance bytes' sum
        if need <= 0x1FE:
            raw[s_at] = hi
            raw[d_at], raw[d_at + 1] = min(need, 0xFF), need - min(need, 0xFF)
            return True
    return False


def put(raw, want, rows=None):
    """Put the lines *want* ``{original: new}`` into *raw* (a bytearray).  *rows*: :func:`spans` of the ROM as it came
    from the game, when *raw* has other changes already.  Returns ``(the originals written, [(original, why not)])``.
    The checksum is left to :func:`balance`."""
    done, refused = set(), {}
    for off, text in spans(bytes(raw)) if rows is None else rows:
        if text not in want or raw[off:off + len(text)] != text.encode("latin-1"):
            continue
        new, why = fit(text, want[text])
        if new is None:
            refused[text] = why
            continue
        raw[off:off + len(text)] = new.encode("latin-1")
        done.add(text)
    return done, list(refused.items())
