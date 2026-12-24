"""Editable on-screen text in the Pinball Brothers game programs (PAD-1732).

Alien, ABBA, Queen and Predator draw every word on their displays from C
strings compiled into two x86-64 Linux programs in the game folder:
``vidprog`` (the display: award titles, high-score categories, the service
menu's headings) and ``pinprog`` (the rules: mode and award lines it sends to
the display, the test and audit names).  Nothing else holds text: the media
are pictures, clips and TrueType fonts, and the programs render a line with
``TTF_RenderUTF8_*`` straight from its ``char*``.

So the Text tab's rows are those strings, written to the same
``text/strings.tsv`` the Stern plugin uses (:mod:`...core.text_manifest`),
under the program's path in the game (``/game/queen/vidprog``).

A row is a display-looking string in ``.rodata`` that the program really
points at, found by a reference census:

* ``lea reg, [rip+disp32]`` whose target is the string (Queen's and ABBA's
  ``vidprog``, Predator's programs),
* a 32-bit absolute address loaded by ``mov reg, imm32`` / ``push imm32``
  (Alien's ``vidprog``, every ``pinprog``: non-PIC code),
* a 64-bit pointer to it in ``.data`` / ``.data.rel.ro`` / ``.rodata``
  (string tables).

A reference that lands INSIDE a string is a shorter line the linker folded
into the longer one's tail (``TILT`` is the end of ``SLAM TILT`` in every
``pinprog``), and a reference to a string's closing NUL is the end pointer
of a ``std::string`` built with its length baked in (``TESTING`` = end - 7).

Edits are made in place: a new line may be as long as the original, in
bytes, and a shorter one ends with a NUL, so the font draws exactly the new
words.  (A line the program reads with its length baked in is padded with
spaces instead, so text joined after it still shows.)  The programs come in
three builds - RIP-relative, absolute and position-independent - so a
longer line, which would mean moving it and every pointer to it, is not
offered.  Lines that share bytes are written so each still reads its own
text; an edit that can't be (a line edited to no longer end with the
shorter line folded into it) is skipped with a note in the log.
"""

import os
import re
import struct

from ...core.translate import GameWords
from ..stern.progtext import _SPAN_RE, _fmt_tokens, is_display_string

#: The game programs whose strings are offered.
PROGRAMS = ("vidprog", "pinprog")

#: Folders of a project that are never the game's (the manifest itself and
#: the app's own snapshot of replaced files).
_SKIP_DIRS = {"text", ".orig", "logs", "build"}

_ELF_MAGIC = b"\x7fELF"
_EM_X86_64 = 62
_DATA_SECTIONS = (".data", ".data.rel.ro", ".rodata")


def _sections(raw):
    """``{name: (addr, offset, size)}`` of an x86-64 ELF *raw*, or ``{}``."""
    if raw[:4] != _ELF_MAGIC or raw[4] != 2 or len(raw) < 64:
        return {}
    try:
        if struct.unpack_from("<H", raw, 18)[0] != _EM_X86_64:
            return {}
        shoff = struct.unpack_from("<Q", raw, 0x28)[0]
        shentsize, shnum, shstrndx = struct.unpack_from("<HHH", raw, 0x3a)
        if not shoff or shentsize < 64 or shstrndx >= shnum:
            return {}
        hdrs = [struct.unpack_from("<IIQQQQ", raw, shoff + i * shentsize)
                for i in range(shnum)]
        str_off = hdrs[shstrndx][4]
        out = {}
        for name, sh_type, _fl, addr, off, size in hdrs:
            if sh_type == 8:                        # SHT_NOBITS: no bytes
                continue
            end = raw.index(b"\0", str_off + name)
            out[raw[str_off + name:end].decode("latin-1")] = (addr, off, size)
        return out
    except (struct.error, ValueError, IndexError):
        return {}


class _Program(object):
    """The strings of one program and the references to them."""

    def __init__(self, raw):
        self.raw = raw
        secs = _sections(raw)
        self.ok = ".rodata" in secs and ".text" in secs
        self.spans = []             # [(file offset, text)] in .rodata
        self.refs = {}              # {(span offset, delta): count}
        if not self.ok:
            return
        ro_va, ro_off, ro_size = secs[".rodata"]
        # a string at the very start of .rodata has no NUL before it
        scan_from = ro_off - 1 if ro_off and raw[ro_off - 1] == 0 else ro_off
        self.spans = [(m.start(), m.group().decode("latin-1"))
                      for m in _SPAN_RE.finditer(raw, scan_from,
                                                 ro_off + ro_size)
                      if m.start() >= ro_off]
        # every address inside a span (and its closing NUL) -> (span, delta)
        where = {}
        for off, text in self.spans:
            va = ro_va + off - ro_off
            for d in range(len(text) + 1):
                where[va + d] = (off, d)
        lo, hi = ro_va, ro_va + ro_size
        self._census(secs[".text"], where, lo, hi)
        for name in _DATA_SECTIONS:
            if name in secs:
                _va, off, size = secs[name]
                for k in range(off, off + size - 7, 8):
                    v = struct.unpack_from("<Q", raw, k)[0]
                    if lo <= v < hi and v in where:
                        self._ref(where[v])

    def _ref(self, key):
        self.refs[key] = self.refs.get(key, 0) + 1

    def _census(self, text_sec, where, lo, hi):
        """Count the code's references to the strings: ``lea`` RIP-relative
        targets and the 32-bit immediates of ``mov reg, imm32`` / ``push
        imm32`` (non-PIC builds)."""
        import numpy as np
        va0, off, size = text_sec
        code = np.frombuffer(self.raw, dtype=np.uint8, count=size, offset=off)
        if size < 8:
            return
        c = code.astype(np.int64)
        word = c[:-3] | (c[1:-2] << 8) | (c[2:-1] << 16) | (c[3:] << 24)
        pos = np.arange(len(word))
        # lea r64, [rip + disp32]: 8D, ModRM mod=00 rm=101, disp32 last
        is_lea = np.zeros(len(word), dtype=bool)
        is_lea[2:] = (code[:len(word) - 2] == 0x8D) & (
            (code[1:len(word) - 1] & 0xC7) == 0x05)
        disp = np.where(word >= 1 << 31, word - (1 << 32), word)
        target = va0 + pos + 4 + disp
        for i in np.nonzero(is_lea & (target >= lo) & (target < hi))[0]:
            key = where.get(int(target[i]))
            if key is not None:
                self._ref(key)
        # mov r32, imm32 (B8+r) / push imm32 (68): the immediate follows
        is_imm = np.zeros(len(word), dtype=bool)
        op = code[:len(word) - 1]
        is_imm[1:] = ((op >= 0xB8) & (op <= 0xBF)) | (op == 0x68)
        for i in np.nonzero(is_imm & (word >= lo) & (word < hi))[0]:
            key = where.get(int(word[i]))
            if key is not None:
                self._ref(key)

    def referenced(self, off, d):
        return self.refs.get((off, d), 0)

    def positions(self, off, text):
        """The deltas of span *off* the program reads a line from (0 for the
        string itself, a later one for a line folded into its tail)."""
        return [d for d in range(len(text)) if (off, d) in self.refs]

    def fixed_length(self, off, text):
        """Does the program read the span with its length baked in (a
        reference to its closing NUL)?"""
        return (off, len(text)) in self.refs


#: Never a line on screen: a file the game loads (Predator names its fonts
#: ``fonts/Invisible Killer.ttf``), C++ library names (``map::at``,
#: ``stoi``), and log pieces (``Screen 0: ``, `` invalidated``).
_NOT_TEXT_RE = re.compile(
    r"\.(?:ttf|otf|png|jpe?g|bmp|ogg|wav|mp3|mp4|mkv|webm|avi|xml|ini|txt|"
    r"json|conf|sh|so|sprites?)$|::|^sto(?:i|l|ul|ll|ull|f|d|ld)$|"
    r"[:=] $|^ | $", re.I)


def _row_text(s):
    """Is program string *s* a line worth offering?  The Stern display test
    (no identifiers, paths, sound-event names) plus: no line break (those
    are log lines; the fonts draw one line), no file or library name, no
    log fragment, and some letters to change."""
    if "\n" in s or not is_display_string(s) or _NOT_TEXT_RE.search(s):
        return False
    return bool(re.search(r"[A-Za-z]{2}", s))


def scan(raw):
    """The editable lines of program *raw*: ``[{"original", "budget",
    "fixed"}]`` in file order, one per distinct text.  ``budget`` is the
    original's byte length (edits are in place).  ``[]`` for a file that
    isn't an x86-64 game program."""
    prog = _Program(raw)
    rows, seen = [], set()
    for off, text in prog.spans:
        deltas = prog.positions(off, text)
        if prog.fixed_length(off, text) and 0 not in deltas:
            deltas = [0] + deltas
        for d in deltas:
            t = text[d:]
            if t in seen or not _row_text(t):
                continue
            seen.add(t)
            rows.append({"original": t, "budget": len(t.encode("latin-1")),
                         "fixed": True})
    return rows


def _encode(s):
    return (s or "").replace("\\n", "\n").encode("utf-8")


def plan(raw, edits, log=None):
    """Apply *edits* (``{original: replacement}``) to program *raw*.

    Returns ``(new bytes, lines changed, [skipped originals])``.  Each span
    holding an edited line is rebuilt so every line the program reads from
    it (the string itself, the lines folded into its tail) reads its new or
    original text; a span that can't be is left as it was."""
    log = log or (lambda *a, **k: None)
    prog = _Program(raw)
    out = bytearray(raw)
    if not prog.ok or not edits:
        return bytes(out), 0, sorted(edits or ())
    done, skipped = set(), set()
    for off, text in prog.spans:
        deltas = prog.positions(off, text)
        fixed_len = prog.fixed_length(off, text)
        if fixed_len and 0 not in deltas:
            deltas = [0] + deltas
        hits = [d for d in deltas if text[d:] in edits]
        if not hits:
            continue
        final = {}
        bad = None
        for d in deltas:
            orig = text[d:]
            rep = edits.get(orig)
            if rep is None or rep == orig:
                final[d] = orig.encode("latin-1")
                continue
            new = _encode(rep)
            if len(new) > len(orig.encode("latin-1")):
                bad = (orig, "is %d bytes; the line holds %d"
                       % (len(new), len(orig)))
                break
            if _fmt_tokens(rep) != _fmt_tokens(orig):
                bad = (orig, "has to keep its %-codes ("
                       + " ".join("%" + t for t in _fmt_tokens(orig)) + ")")
                break
            if b"\0" in new:
                bad = (orig, "can't hold a NUL")
                break
            final[d] = new
        if bad is None:
            buf, bad, carried = _compose(text, deltas, final, fixed_len)
            for host, now in carried:
                log('  text "%s" now reads "%s" (it ends with an edited '
                    'line)' % (host, now), "info")
        if bad is not None:
            orig, why = bad
            log('  ! text "%s" left as it was: the new text %s'
                % (orig, why), "warning")
            skipped.add(orig)
            continue
        out[off:off + len(text)] = buf[:len(text)]
        for d in hits:
            done.add(text[d:])
    return bytes(out), len(done), sorted(skipped)


def _compose(text, deltas, final, fixed_len):
    """The bytes span *text* is rewritten to: ``(buf, bad, carried)``.

    *final* holds each read position's text (the edit, else the original).
    The edited lines are written from the last one back; an edited line
    that runs over a shorter line folded into its tail must end with that
    line's text at the same place (when it ends with it but is shorter, the
    gap before it is filled with spaces: ``SLAM TILT`` -> ``BIG  TILT``).
    An unedited longer line just reads on into its edited tail (*carried*:
    ``[(original, now)]``).  *bad* is ``(original, why)`` when an edit
    can't be written."""
    orig_b = text.encode("latin-1")
    buf = bytearray(orig_b) + b"\0"
    edited = [d for d in deltas if final[d] != orig_b[d:]]
    for d in sorted(edited, reverse=True):
        s = final[d]
        for e in sorted(x for x in deltas if x > d):
            if e > d + len(s):
                break
            tail = final[e]
            if s[e - d:] == tail:
                continue
            gap = e - d - (len(s) - len(tail))
            if s.endswith(tail) and len(tail) and gap > 0:
                s = s[:len(s) - len(tail)] + b" " * gap + tail
                continue
            return None, (text[d:], 'shares its last letters with "%s": '
                          'end it with "%s" (at most %d characters before '
                          'it), or make it shorter than %d characters'
                          % (text[e:], tail.decode("utf-8", "replace"),
                             e - d, e - d)), []
        buf[d:d + len(s)] = s
        buf[d + len(s)] = 0
        if fixed_len and d == 0 and len(deltas) == 1:
            # read with its length baked in: pad with spaces so text the
            # program joins after it isn't cut off at a NUL
            buf[len(s):len(orig_b)] = b" " * (len(orig_b) - len(s))
    carried = []
    for d in deltas:
        if d in edited:
            continue
        now = bytes(buf[d:buf.index(b"\0", d)])
        if now != orig_b[d:]:
            carried.append((text[d:], now.decode("utf-8", "replace")))
    return buf, None, carried


# ---------------------------------------------------------------------------
# project side: the manifest at extract, the patched programs at Write
# ---------------------------------------------------------------------------

def find_programs(assets_dir):
    """``{manifest path: file}`` of the game programs in project
    *assets_dir* (``/game/queen/vidprog``)."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(assets_dir):
        rel_dir = os.path.relpath(dirpath, assets_dir).replace("\\", "/")
        if rel_dir == ".":
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
            rel_dir = ""
        for fn in filenames:
            if fn in PROGRAMS:
                rel = (rel_dir + "/" + fn).lstrip("/")
                out["/" + rel] = os.path.join(dirpath, fn)
    return dict(sorted(out.items()))


def extract_text(assets_dir, log=None):
    """Write the programs' lines to ``text/strings.tsv`` of *assets_dir*,
    keeping every replacement already typed for a line still there.
    Returns the number of rows; never raises."""
    from ...core import text_manifest
    log = log or (lambda *a, **k: None)
    progs = find_programs(assets_dir)
    if not progs:
        return 0
    try:
        kept = {(r["path"], r["original"]): r["replacement"]
                for r in text_manifest.load(assets_dir) if r["replacement"]}
    except (OSError, ValueError):
        kept = {}
    rows = []
    for path, f in progs.items():
        try:
            with open(f, "rb") as fh:
                found = scan(fh.read())
        except (OSError, ValueError) as e:
            log("Couldn't read %s for its text (%s)." % (path, e), "warning")
            continue
        for r in found:
            r["path"] = path
            r["replacement"] = kept.get((path, r["original"]), "")
        rows.extend(found)
    if not rows:
        return 0
    try:
        text_manifest.save(assets_dir, rows)
    except OSError as e:
        log("Couldn't write text/strings.tsv (%s); text skipped." % e,
            "warning")
        return 0
    log("Display text: %d line(s) of the game programs in text/strings.tsv "
        "(edit them on the Text tab)." % len(rows), "info")
    return len(rows)


def ensure_manifest(assets_dir, log=None):
    """Build the manifest for a project extracted before the Text tab
    existed (or whose programs an applied update replaced).  True when one
    is there afterwards."""
    from ...core import text_manifest
    if os.path.isfile(text_manifest.manifest_path(assets_dir)):
        return True
    return extract_text(assets_dir, log) > 0


def text_edits(assets_dir, linked=None):
    """``{manifest path: {original: replacement}}`` of the edited lines.

    A line both programs hold is the name they pass each other (pinprog
    names a service-menu item, vidprog finds its icon by the same words,
    PAD-1734): a copy left unedited takes the other program's edit, so a
    project edited before the Text tab linked them still builds right.
    Each such fill-in is appended to *linked* as ``(path, original)``."""
    from ...core import text_manifest
    try:
        rows = [r for r in text_manifest.load(assets_dir)
                if r["path"].rsplit("/", 1)[-1] in PROGRAMS]
    except (OSError, ValueError):
        return {}
    out, by_text = {}, {}
    for r in rows:
        rep = r["replacement"]
        if rep and rep != r["original"]:
            out.setdefault(r["path"], {})[r["original"]] = rep
            by_text.setdefault(r["original"], rep)
    for r in rows:
        rep = by_text.get(r["original"])
        if rep is not None and not r["replacement"]:
            out.setdefault(r["path"], {})[r["original"]] = rep
            if linked is not None:
                linked.append((r["path"], r["original"]))
    return out


def patched_programs(assets_dir, work_dir, log=None):
    """Write each program with edited lines, patched, into *work_dir*.
    Returns ``{rel path in the game: patched file}``."""
    log = log or (lambda *a, **k: None)
    linked = []
    edits = text_edits(assets_dir, linked)
    out = {}
    if not edits:
        return out
    for path, orig in linked:
        log('  Text: "%s" changed in %s too (both programs use that name)'
            % (orig, path.lstrip("/")), "info")
    progs = find_programs(assets_dir)
    for path, pairs in sorted(edits.items()):
        src = progs.get(path)
        if src is None:
            log("  ! %d text edit(s) for %s skipped: the program isn't in "
                "the project" % (len(pairs), path), "warning")
            continue
        with open(src, "rb") as f:
            raw = f.read()
        new, n, skipped = plan(raw, pairs, log)
        missing = set(pairs) - set(skipped)
        if n < len(missing):
            log("  ! %d text edit(s) for %s match no line of the program"
                % (len(missing) - n, path), "warning")
        if not n:
            continue
        rel = path.lstrip("/")
        dst = os.path.join(work_dir, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(new)
        log("  Text: %d line(s) changed in %s" % (n, rel), "info")
        out[rel] = dst
    return out


class ProgramWords(GameWords):
    """What Translate has to know of these lines (PAD-2402).

    The programs' lines hold more than what a player reads: lists of lamp colours, shell commands, the video player's
    own words.  Those are written in lower case or have no word in them."""
    _LIST = re.compile(r"\S*(?:[0-9A-F]{8},|--|[|;]|-\d+dB)|\d[A-Z][a-z]")
    _TOOL = re.compile(r"[a-z][\w.-]*(?:\s|$)")

    def leaves(self, row):
        en = row.get("original") or ""
        return bool(self._LIST.search(en) or self._TOOL.match(en))
