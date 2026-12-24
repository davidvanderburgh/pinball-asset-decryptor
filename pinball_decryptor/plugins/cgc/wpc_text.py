"""Editable display text in Chicago Gaming's WPC remakes (PAD-2159).

Medieval Madness, Attack from Mars and Monster Bash run the original
Williams WPC-95 game ROM under CGC's ``emumm`` (``<data>/rom/<game>.bin``,
the name the program opens).  Every word the game shows on the display -
award names, mode titles, the attract lines, the operator menus - is a
NUL-terminated string in that ROM, so the Text tab's rows are those strings,
under the ROM's path in the project (``mbdata/rom/mb_106b.bin``).

A row is a run of the display font's characters (space to ``Z``, ``[ \\ ]
_``, with the game's own ``%`` codes) between NULs, with two or more letters,
that the code points at: a big-endian 16-bit CPU address of it in the same
16 KB page, or in the fixed 32 KB every page can see.  (The census is a
filter, not a proof: a 16-bit value turns up by chance now and then.)

Edits are made in place and can't grow: the game reaches a string by a
16-bit address with no page byte, packed against the next one, so a longer
line would have to move inside its own 16 KB page and every pointer to it
with it.  A shorter line is padded with spaces.  The font has capitals only,
so letters are written as capitals, and a ``%`` code (a number the game fills
in) must stay as it was.  The ROM's 16-bit byte sum is checked at power-on
against the word at CPU ``0xFFEE``; Write keeps the sum where it was through
the balance word at ``0xFFEC`` (and the checksum's high byte when the
balance word alone can't take it up: the low byte is the game's version).

Cactus Canyon's text is not in its ROM: the remake's own ``pin`` program
draws it and never opens the ROM, so its rows come from that program
(pin_text.py), through the same extract and Write below.  So does Pulp
Fiction's: its rows are the service and test screens (see pin_text.py).
"""

import os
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

#: Folders of a project that are never the game's.
_SKIP_DIRS = {"text", ".orig", "logs", "build", "dmd", "pad_mods", "modes"}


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


def scan(raw):
    """The ROM's editable lines: ``[{"original", "budget", "fixed"}]``, one
    per distinct text, in ROM order."""
    rows, seen = [], set()
    for _off, text in spans(raw):
        if text not in seen:
            seen.add(text)
            rows.append({"original": text, "budget": len(text),
                         "fixed": True})
    return rows


def _program_names(project):
    """The ROM file names emumm opens, read from the program itself, or None
    when it doesn't name them: Medieval Madness and Attack from Mars add
    ``.rom`` to a name they are started with (PAD-2402)."""
    path = os.path.join(project, "emumm")
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    return program_names(raw)


def program_names(raw):
    """:func:`_program_names` of the emumm program *raw*."""
    if b"%s.rom\x00" in raw:
        return None
    return {m.decode("latin-1") for m in re.findall(rb"[\w.-]+\.bin(?=\x00)",
                                                     raw)}


def find_roms(project):
    """``[rel]`` of the WPC ROMs the game runs, under ``<data>/rom/``."""
    names = _program_names(project)
    out = []
    for top in sorted(os.listdir(project)) if os.path.isdir(project) else ():
        rom_dir = os.path.join(project, top, "rom")
        if top in _SKIP_DIRS or top.startswith(".") or not os.path.isdir(
                rom_dir):
            continue
        for fn in sorted(os.listdir(rom_dir)):
            if names is not None and fn not in names:
                continue
            path = os.path.join(rom_dir, fn)
            try:
                if os.path.getsize(path) > 0x100000:
                    continue
                with open(path, "rb") as f:
                    raw = f.read()
            except OSError:
                continue
            if is_wpc_rom(raw):
                out.append("%s/rom/%s" % (top, fn))
    return out


def extract_text(project, log=None):
    """Write the ROM's lines to ``text/strings.tsv``, keeping replacements
    already typed.  Returns the number of rows; never raises."""
    from ...core import text_manifest, staged_originals
    log = log or (lambda *a, **k: None)
    rows = []
    try:
        for rel, kind in _sources(project):
            src = (staged_originals.snapshot_path(project, rel)
                   or os.path.join(project, *rel.split("/")))
            with open(src, "rb") as f:
                for r in kind.scan(f.read()):
                    r["path"] = rel
                    rows.append(r)
    except Exception as e:                              # noqa: BLE001
        log("Couldn't read the game's text (%s)." % e, "warning")
        return 0
    if not rows:
        return 0
    try:
        kept = {(r["path"], r["original"]): r["replacement"]
                for r in text_manifest.load(project) if r["replacement"]}
    except (OSError, ValueError):
        kept = {}
    for r in rows:
        r["replacement"] = kept.get((r["path"], r["original"]), "")
    try:
        text_manifest.save(project, rows)
    except OSError as e:
        log("Couldn't write text/strings.tsv (%s); text skipped." % e,
            "warning")
        return 0
    log("Display text: %d line(s) of the game's program in "
        "text/strings.tsv (edit them on the Text tab)." % len(rows), "info")
    return len(rows)


def ensure_manifest(project, log=None):
    from ...core import text_manifest
    if os.path.isfile(text_manifest.manifest_path(project)):
        return True
    return extract_text(project, log) > 0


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
    return new.ljust(len(orig)), None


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


def _edit(rel, live, want):
    with open(live, "rb") as f:
        raw = bytearray(f.read())
    done, refused = set(), []
    for off, text in spans(bytes(raw)):
        if text not in want:
            continue
        new, why = fit(text, want[text])
        if new is None:
            refused.append((text, why))
            continue
        raw[off:off + len(text)] = new.encode("latin-1")
        done.add(text)
    if done:
        if not balance(raw):
            raise ValueError("%s: the ROM's checksum can't be balanced" % rel)
        assert is_wpc_rom(bytes(raw))
        with open(live, "wb") as f:
            f.write(raw)
    return done, list({t: w for t, w in refused}.items())


def apply_text_edits(project, log_cb=None):
    """Write the Text tab's edits into the game ROM.  Returns the number of
    lines written."""
    from ...core import text_files, text_manifest
    try:
        edits = text_manifest.changed(project)
    except (OSError, ValueError):
        edits = {}
    kinds = dict(_sources(project))
    mine = {k: dict(v) for k, v in edits.items() if k in kinds}
    rels = set(mine) | text_files.pending(project, set(kinds))

    def edit(rel, live, want):
        return kinds[rel].edit(rel, live, want)
    return text_files.rebuild(project, rels, mine, edit, log_cb=log_cb)


class _Kind(object):
    def __init__(self, scan_fn, edit_fn):
        self.scan, self.edit = scan_fn, edit_fn


def _sources(project):
    """``[(rel, kind)]``: the WPC ROMs Medieval Madness, Attack from Mars and
    Monster Bash run, and Cactus Canyon's ``pin`` program (pin_text)."""
    from . import pin_text
    out = [(rel, _Kind(scan, _edit)) for rel in find_roms(project)]
    out += [(rel, _Kind(pin_text.scan, pin_text._edit))
            for rel in pin_text.find_programs(project)]
    return out
