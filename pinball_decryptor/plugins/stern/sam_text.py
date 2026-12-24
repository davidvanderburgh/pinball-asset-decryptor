"""Editable on-screen text in a Stern SAM code update (PAD-2159).

A SAM game is one ARM flash image (the ``.bin`` PinMAME runs), mapped at
``0x04000000``.  Every line the DMD prints from text - the service menu's
adjustments and audits, mode names, award lines, GAME OVER - is a NUL-ended
ASCII string in the code section, 4-byte aligned, and the code finds it
through a message group: five absolute ``char*`` words (English, German,
French, Spanish, Italian) and a zero word.  That is the same shape Spike 1's
language tables have.  The scan offers the strings those groups point at,
English ones first, one row per distinct text.

Lines are edited in place: a new line may use the string's own bytes and the
NUL padding after it up to the next string (0 to 3 spare bytes), never more.
Longer text would mean moving the string into the free space of the code
section and repointing every table word, which nothing has proven on the
game yet, so it is not offered (``text_can_grow`` is False for SAM).

The DMD fonts hold space to ``Z`` (about 59 glyphs, no lowercase), so Write
upper-cases a replacement (its ``%`` codes kept as they are) and refuses a
character no font has.  The section checksums and the 2010+ file-end sum are
put right by :func:`...pinmame_classic.sam_sound.fix_checksums`, from the
``(start, end, byte-sum delta)`` each edit returns.
"""

import collections
import os
import re

#: The manifest path of the game code's rows.
PATH = "/game code"
BASE = 0x04000000
_SPAN_RE = re.compile(rb"(?<=\x00)[\x20-\x7e]{1,96}(?=\x00)")
#: printf codes and the plural code ``%P0/I/O/I/%`` the game prints
_FMT_RE = re.compile(r"%P\d[^%]*%|%[-+ #0,]*\d*(?:\.\d+)?l?[a-zA-Z]|%%")
#: what the DMD fonts can draw
_FONT_RE = re.compile(r"^[\x20-\x5a]*$")


class SamTextError(Exception):
    pass


def _bare(s):
    return _FMT_RE.sub("", s)


def _code_end(data):
    from ..pinmame_classic import sam_sound
    secs = sam_sound.section_table(data)
    return secs[0][2] + 1 if secs else min(len(data), 0x200000)


def _groups(data):
    """``({string offset: [language slots]}, {offset: text}, refs)``: the
    strings the five-language message groups point at, every string span of
    the code section, and how often the code section's words point at each
    address."""
    import numpy as np
    end = _code_end(data)
    a = np.frombuffer(bytes(data[:end // 4 * 4]), "<u4").astype(np.int64)
    spans = {m.start(): m.group().decode("latin-1")
             for m in _SPAN_RE.finditer(data, 0, end)}
    inside = (a >= BASE) & (a < BASE + end)
    refs = collections.Counter((a[inside] - BASE).tolist())
    is_str = np.zeros(len(a), dtype=bool)
    if spans:
        keys = np.fromiter(spans.keys(), dtype=np.int64)
        is_str = inside & np.isin(a - BASE, keys)
    slots = collections.defaultdict(list)
    n = len(a)
    if n <= 6:
        return slots, spans, refs, end
    cand = np.nonzero(is_str[:n - 5] & is_str[1:n - 4] & is_str[2:n - 3]
                      & is_str[3:n - 2] & is_str[4:n - 1] & (a[5:] == 0))[0]
    for i in cand.tolist():
        for k in range(5):
            slots[int(a[i + k]) - BASE].append(k)
    return slots, spans, refs, end


def _room(data, off, text, refs, end):
    """The bytes a line at *off* may use: its own and the NUL padding after
    it that nothing points into, less the closing NUL."""
    j = off + len(text)
    while j < end and data[j] == 0 and not refs.get(j):
        j += 1
    return j - off - 1


def _offered(text):
    bare = _bare(text)
    return (bool(re.search(r"[A-Z]{2}", bare)) and not re.search(r"[a-z]", bare)
            and bool(_FONT_RE.match(bare)))


def _lines(data):
    """``{text: [(offset, room)]}`` of every offered line, in row order
    (English slot first), and nothing pointing inside it."""
    slots, spans, refs, end = _groups(data)
    out = collections.OrderedDict()
    for english in (True, False):
        for off in sorted(slots):
            if (0 in slots[off]) != english:
                continue
            text = spans[off]
            if not _offered(text):
                continue
            # a shorter line folded into this one's tail is read from inside
            # it: rewriting the span would change that line too
            if any(refs.get(off + d) for d in range(1, len(text) + 1)):
                continue
            out.setdefault(text, []).append(
                (off, _room(data, off, text, refs, end)))
    return out


def scan(data):
    """The editable lines of SAM image *data*: ``[{"original", "budget",
    "fixed"}]``, one per distinct text."""
    return [{"original": t, "budget": min(r for _o, r in where),
             "fixed": True}
            for t, where in _lines(data).items()]


def card_text(original, replacement):
    """*replacement* the way the DMD can show it: letters upper-cased, its
    ``%`` codes as typed.  Raises :class:`SamTextError` when it can't be."""
    from .progtext import _fmt_tokens
    rep = replacement or ""
    parts = _FMT_RE.split(rep)
    codes = _FMT_RE.findall(rep)
    out = parts[0].upper()
    for code, part in zip(codes, parts[1:]):
        out += code + part.upper()
    if _fmt_tokens(out) != _fmt_tokens(original):
        raise SamTextError("has to keep its %-codes (" + " ".join(
            "%" + t for t in _fmt_tokens(original)) + ")")
    bad = sorted({c for c in _bare(out) if not _FONT_RE.match(c)})
    if bad:
        raise SamTextError("uses %s, which the display can't show"
                           % " ".join(repr(c) for c in bad))
    return out


def plan(image, edits, log=None):
    """Write *edits* (``{original: replacement}``) into *image* (a
    bytearray) in place.  Returns ``(changes, done, skipped)``:
    ``[(start, end, byte-sum delta)]`` for the checksums, the originals
    written and those that weren't."""
    log = log or (lambda *a, **k: None)
    lines = _lines(bytes(image))
    changes, done, skipped = [], [], []
    for orig, rep in sorted(edits.items()):
        where = lines.get(orig)
        if not where:
            skipped.append(orig)
            log('  ! text "%s": no such line in this game file - skipped'
                % orig, "warning")
            continue
        try:
            new = card_text(orig, rep).encode("latin-1")
        except (SamTextError, UnicodeEncodeError) as e:
            skipped.append(orig)
            log('  ! text "%s" left as it was: the new text %s'
                % (orig, e if isinstance(e, SamTextError)
                   else "uses a letter the display can't show"), "warning")
            continue
        room = min(r for _o, r in where)
        if len(new) > room:
            skipped.append(orig)
            log('  ! text "%s" left as it was: the new text is %d letters; '
                'the line holds %d' % (orig, len(new), room), "warning")
            continue
        for off, r in where:
            lo, hi = off, off + r + 1
            old_sum = sum(image[lo:hi])
            image[lo:hi] = new + b"\0" * (hi - lo - len(new))
            changes.append((lo, hi, sum(image[lo:hi]) - old_sum))
        done.append(orig)
    return changes, done, skipped


# ---------------------------------------------------------------------------
# project side
# ---------------------------------------------------------------------------

def extract_text(data, assets_dir, log=None):
    """Write the game file's lines to ``text/strings.tsv``, keeping every
    replacement already typed for a line still there.  Returns the number
    of rows; never raises."""
    from ...core import text_manifest
    log = log or (lambda *a, **k: None)
    try:
        rows = scan(bytes(data))
    except Exception as e:                           # noqa: BLE001
        log("Couldn't read the game file's text (%s)." % e, "warning")
        return 0
    if not rows:
        return 0
    try:
        kept = {(r["path"], r["original"]): r["replacement"]
                for r in text_manifest.load(assets_dir) if r["replacement"]}
    except (OSError, ValueError):
        kept = {}
    for r in rows:
        r["path"] = PATH
        r["replacement"] = kept.get((PATH, r["original"]), "")
    try:
        text_manifest.save(assets_dir, rows)
    except OSError as e:
        log("Couldn't write text/strings.tsv (%s); text skipped." % e,
            "warning")
        return 0
    from . import line_groups
    line_groups.keep(data, assets_dir, log)
    log("Display text: %d line(s) of the game code in text/strings.tsv "
        "(edit them on the Text tab)." % len(rows), "info")
    return len(rows)


def ensure_manifest(assets_dir, log=None):
    """Build the manifest for a project extracted before SAM had a Text
    tab, from the game file its extract recorded.  True when one is there
    afterwards."""
    from ...core import text_manifest
    from ...core.extract_source import read_extract_source
    if os.path.isfile(text_manifest.manifest_path(assets_dir)):
        return True
    src = (read_extract_source(assets_dir) or {}).get("input_path")
    if not src or not os.path.isfile(src):
        return False
    from .sam_audio import read_image
    try:
        data, _match = read_image(src)
    except Exception:                                # noqa: BLE001
        return False
    return extract_text(data, assets_dir, log) > 0


def patch(image, data, assets_dir, log=None, progress=None, cancel=None):
    """Write step of :func:`.sam_audio.write_image`: the Text tab's edits
    into *image*.  Returns ``(changes, written, skipped)``."""
    from ...core import text_manifest
    log = log or (lambda *a, **k: None)
    edits = {}
    for path, pairs in text_manifest.changed(assets_dir).items():
        if path == PATH:
            edits.update(pairs)
    if not edits:
        return [], 0, []
    log("Changed text: %d line(s)" % len(edits))
    changes, done, skipped = plan(image, edits, log)
    for orig in done:
        log('  text "%s" -> "%s"' % (orig, card_text(orig, edits[orig])))
    return changes, len(done), skipped
