"""How many processor cores WSL gets: ``processors`` in the user's .wslconfig
(PAD-2594).

Windows can refuse to start WSL's VM with ERROR_NO_SYSTEM_RESOURCES while the
PC has plenty of memory free: the hypervisor needs a few pages of it in ONE
piece, more of them the more cores the VM gets, and memory gets broken up the
longer Windows is up (Microsoft, github.com/microsoft/WSL/issues/5231).  Their
cure is ``processors=4``; a WSL restart alone asks for the same cores again.

The file is the user's own.  Only that one key is changed, the old line stays
as a comment, and every other byte is kept.
"""

import os
import re
import tempfile

#: the counts to try, in order: Microsoft's own number, then the ones some
#: PCs needed
LADDER = (4, 2, 1)

_SECTION = re.compile(r"\s*\[\s*([^\]]*?)\s*\]")
_KEY = re.compile(r"\s*processors\s*=\s*[\"']?\s*(\d*)", re.I)

#: (byte-order mark, how the rest is read); Notepad has written all three
_BOMS = ((b"\xef\xbb\xbf", "latin-1"),
         (b"\xff\xfe", "utf-16-le"),
         (b"\xfe\xff", "utf-16-be"))


def path() -> str:
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    return os.path.join(home, ".wslconfig")


def read():
    """The file's bytes, or None when there is none."""
    try:
        with open(path(), "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def write(raw):
    """Put *raw* in the file (None: remove it), all of it or nothing."""
    real = os.path.realpath(path())             # a link stays a link
    if raw is None:
        if os.path.exists(real):
            os.remove(real)
        return
    fd, tmp = tempfile.mkstemp(prefix=".wslconfig-", dir=os.path.dirname(real))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        os.replace(tmp, real)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _lines(raw):
    """(BOM, encoding, lines) of *raw*, each line without its newline.
    ValueError when it does not decode."""
    for bom, enc in _BOMS:
        if raw.startswith(bom):
            return bom, enc, raw[len(bom):].decode(enc).split("\n")
    return b"", "latin-1", raw.decode("latin-1").split("\n")


def _find(lines):
    """(the [wsl2] header's index or None, the indexes of its processors
    lines)."""
    header, keys, inside = None, [], False
    for i, line in enumerate(lines):
        section = _SECTION.match(line)
        if section:
            inside = section.group(1).lower() == "wsl2"
            if inside and header is None:
                header = i
        elif inside and _KEY.match(line):
            keys.append(i)
    return header, keys


def processors(raw) -> int:
    """The cores WSL gets: the file's count, else every core of this PC."""
    have = os.cpu_count() or 1
    if raw:
        try:
            lines = _lines(raw)[2]
        except ValueError:
            return have
        for i in _find(lines)[1]:
            count = _KEY.match(lines[i]).group(1)
            if count and int(count):
                return min(have, int(count))
    return have


def fewer(raw):
    """The counts of :data:`LADDER` below what WSL gets now."""
    have = processors(raw)
    return [n for n in LADDER if n < have]


def can_lower() -> bool:
    try:
        return bool(fewer(read()))
    except OSError:
        return False


def first_step() -> int:
    """The count tried first (0 when there is none below today's)."""
    try:
        return (fewer(read()) or [0])[0]
    except OSError:
        return 0


def with_processors(raw, count) -> bytes:
    """*raw* with WSL's cores set to *count*."""
    note = "# Set by Pinball Asset Decryptor so WSL can start."
    key = "processors=%d" % count
    if not raw:
        return "\r\n".join(["[wsl2]", note, key, ""]).encode("ascii")
    bom, enc, lines = _lines(raw)
    cr = "\r" if any(line.endswith("\r") for line in lines) else ""
    header, keys = _find(lines)
    if keys:
        for i in keys:
            lines[i] = "# " + lines[i].lstrip()
        lines[keys[0] + 1:keys[0] + 1] = [note + " It was the line above." + cr,
                                          key + cr]
    elif header is not None:
        if header == len(lines) - 1:            # the last line, unended
            lines[header] += cr
            lines.append("")
        lines[header + 1:header + 1] = [note + cr, key + cr]
    else:
        if lines[-1]:                           # the last line, unended
            lines[-1] += cr
            lines.append("")
        lines[-1:] = ["[wsl2]" + cr, note + cr, key + cr, ""]
    return bom + "\n".join(lines).encode(enc)
