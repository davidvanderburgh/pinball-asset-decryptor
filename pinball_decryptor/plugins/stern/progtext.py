"""Editable display strings inside the Spike 2 game program (the ARM ELF).

Not every string the machine shows lives in a ``.radium`` scene.  Mode titles,
battle names, award lines and status text are C strings in the game binary's
data segments, composed at runtime by game code — the scene's own Text node is
just a placeholder the code overwrites.  Godzilla's battle intro is the proving
case: the tester edited every radium occurrence of EBIRAH and the machine kept
showing EBIRAH, because the intro title is drawn from the ELF's string table.

Two structures matter (validated on Godzilla 1.15 Pro):

* **String spans** — plain NUL-terminated ASCII in the PT_LOAD file ranges.
  Patched IN PLACE like radium text when the replacement fits the original's
  byte length; NUL-padded (a C string ends at the first NUL, so unlike the
  radium patch there is no visible space padding).

* **Name groups with interior pointers** — the UI references strings through
  groups of five ``char*``, one per UI language (the same shape
  :mod:`.spike2.sfx_names` mines).  Most point all five at the English text;
  some hundreds of the numbered lines point at a translation instead
  (:mod:`.stock_lines`).  Some
  groups point INTO a longer string: Godzilla shows the bare battle name via
  ``"GODZILLA VS EBIRAH" + 12`` — ``"GODZILLA VS "`` is exactly 12 bytes, so
  there is no standalone ``EBIRAH`` string at all.  Those tails are surfaced
  as their own editable rows, and the Write plan repoints the group pointers
  so the tail can move inside the (possibly shorter) replacement title:
  editing the title to ``"GZ VS BIOLLANTE"`` with the name row set to
  ``"BIOLLANTE"`` lands the pointers on ``+6``.  A tail row's byte budget is
  therefore its HOST string's length, not its own.

**Longer than the original.**  A replacement that does NOT fit its slot can
still be applied when the caller offers an extension segment (``reloc`` in
:func:`plan_writes`): the original bytes stay untouched, ``new_text + NUL``
goes into a blob the caller maps as a new read-only ``PT_LOAD`` (in the
text/data hole, through the repurposed ``PT_GNU_STACK`` header — the
mechanism the old spike2 longer program text notes proved under qemu), and
EVERY reference the census can see is retargeted at the copy: the name
groups, lone pointer words (adjustment captions, high-score default records,
per-monster structs, literal pools) and ``movw``/``movt`` immediate pairs in
code.  :mod:`.progreloc` is that census and the instruction codecs; a span
with no visible reference is not growable (nothing could be repointed, so a
longer copy would never be shown) and keeps the in-place rule.  A reference
INTO the string (a tail) is retargeted to ``copy + new_delta`` and needs the
new text to END with the (possibly edited) tail, the same rule the in-place
tail move already enforces.

A write that offers NO extension segment (``reloc = None``: a direct-SD
destination, a host that can't grow files inside an ext4 image, an ELF with
no room) is a different refusal entirely, and the log has to keep the two
apart — the line is growable, this write just has nowhere to put it, so the
skip names the write's reason (``no_grow_why``) and never asks for shorter
text.  Godzilla's kaiju rename (PAD-111) is the case: every one of the
strings a tester was told the tool "can't follow" relocates cleanly.

Reuse of an extension segment: the caller stores ``b"PADTXT01" + u32 used``
at the segment's start (:func:`progreloc.extension_segment` reads it back)
and passes ``reloc = {"base_va", "capacity", "used"}``; the blob is placed
from ``used`` on, so a second Write (or a Write onto a re-extracted, already
relocated card) extends rather than clobbers.  ``base_va = 0`` is a legal
sizing pass — the blob and the set of applied edits do not depend on the
base, only the pointer values do — so the caller may size first, allocate,
then plan again with the real base.

Everything here is best-effort: an ELF that doesn't parse yields no rows, and
any edit that can't be resolved safely is skipped with a warning rather than
partially applied.
"""

import re
import struct

from ...core import text_manifest
from . import progreloc, progtext64
from .radium import _has_letter, _is_identifier_like

# Longest string offered for editing.  Longer runs are EULA / service-menu
# paragraphs and engine diagnostics — not the display text a modder retitles.
# It is also the longest RELOCATED replacement (the extension segment's blob
# holds ~1000 lines of that size in a 28 KB hole).
MAX_EDIT_LEN = 96
# Spans shorter than this with no spaces are too ambiguous to expose (raw
# tokens, file stems, enum words).
MIN_BARE_LEN = 4

# NUL-terminated printable-ASCII runs (preceded by a NUL, i.e. string starts).
# Newlines are real content: multi-line titles exist ("GODZILLA, MOTHRA, AND
# RODAN\nVS.\nKING GHIDORAH" is the battle-select card, and its KING GHIDORAH
# tail is what the name-group pointers reference).
_SPAN_RE = re.compile(rb"(?<=\x00)[\x20-\x7e\n]{2,%d}(?=\x00)" % (MAX_EDIT_LEN,))
_HEX_RE = re.compile(r"^[0-9a-fA-F]{16,}$")
# One word of a line that reads as a file path or a URL: from the root (``/games``), a
# scheme (``http://``), relative (``./``, ``../``), a file name after a slash
# (``sound/fx.ogg``), a web address (``www.sternpinball.com/EULA``), a folder
# (``0-0/``), a hash folder (``293641e4.../``) or a media type
# (``application/octet-stream``).  A slash between words or '%'-tokens (``Up/down``,
# ``IMPOSTER BATTLE %d/%d``, ``SHOT%P1//S/%``) is wording.
_PATH_WORD_RE = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:)?/|^\.\.?/|/.*\.[A-Za-z0-9]{1,5}$"
                           r"|\.(?:com|org|net)\b|^www\.|/$|^[0-9a-fA-F]{8,}/"
                           r"|^(?:application|text|image|audio|video|multipart)/[a-z]")
# a line of an HTTP exchange (``Content-Type: application/octet-stream``)
_HEADER_RE = re.compile(r"^[A-Z][a-z]+(?:-[A-Z][a-z]+)+: ")


def _has_path_word(s):
    """True when a word of *s* reads as a path (:data:`_PATH_WORD_RE`), or *s* is an HTTP
    header line; a word holding a '%'-token is a printf line's, never a path."""
    return bool(_HEADER_RE.match(s)) or any(
        "/" in w and "%" not in w and _PATH_WORD_RE.search(w) for w in s.split())


def encode_text(s):
    r"""Manifest form of a program string: real newlines become the two-char
    sequence ``\n`` so the string stays on one TSV line and can be typed in a
    single-line entry.  Program strings never contain a literal backslash
    (:func:`is_display_string` rejects them), so the escape is unambiguous."""
    return s.replace("\n", "\\n")


def decode_text(s):
    r"""Inverse of :func:`encode_text` (``\n`` -> newline)."""
    return s.replace("\\n", "\n")


def _fmt_tokens(s):
    """The '%'-token fingerprint of *s* — the characters following each '%'
    (``$`` for a trailing one).  A replacement must keep this identical so a
    printf-style consumer keeps its arguments lined up.  A plural's own endings are wording
    (:func:`..core.text_manifest.fill_in_codes`)."""
    return text_manifest.fill_in_codes(s)


def is_display_string(s):
    """Would a modder recognise *s* as player-facing text?  Deliberately
    permissive (search narrows the list in the GUI); the hard exclusions are
    strings whose EDIT could break a lookup rather than a label:

      * identifier-shaped bare tokens (snake_case / dotted / CamelCase)
      * ``SE ``-prefixed sound-event names (the firmware finds sounds by them)
      * path / hash / option-flag shapes

    A slash in a line of words is wording, not a path (PAD-1256): Godzilla's
    imposter battle screen reads ``IMPOSTER BATTLE %d/%d``, and so does
    every plural (``%d SKILL SHOT%P1//S/%``) and counter (``SECRET COMBO
    %d/%d``) line; 400 such lines on Godzilla 1.16 were never offered.  A
    slash in a string with no space or line break, or in a word that reads
    as a path (:func:`_has_path_word`), still rules it out.
    """
    if not _has_letter(s):
        return False
    if len(s.strip()) < 2:
        return False
    has_space = " " in s or "\n" in s
    if "_" in s or "\\" in s:
        return False
    if "/" in s and (not has_space or _has_path_word(s)):
        return False
    if s.startswith(("SE ", "-", "--")):
        return False
    if not has_space:
        if len(s) < MIN_BARE_LEN:
            return False
        if _is_identifier_like(s):
            return False
        if _HEX_RE.match(s):
            return False
    return True


def _load_ranges(raw):
    """``[(file_lo, file_hi)]`` of the PT_LOAD segments, or ``None`` when the
    ELF doesn't parse (callers then yield nothing)."""
    if progtext64.is_elf64(raw):
        return progtext64.load_ranges(raw) or None
    try:
        from .spike2.elf import parse_elf
        segs, _relocs = parse_elf(raw)
    except Exception:
        return None
    out = [(o, o + fs) for (_v, o, fs, _m) in segs if fs > 0]
    return sorted(out) or None


def _seg_funcs(raw):
    """(off2va, va2off) closures over the PT_LOAD segments."""
    if progtext64.is_elf64(raw):
        return progtext64.seg_funcs(raw)
    from .spike2.elf import parse_elf
    from .spike2.sfx_names import _seg_maps
    segs, _relocs = parse_elf(raw)
    return _seg_maps(segs)


def _display_spans(raw, ranges):
    """Every display-candidate string span: ``[(file_off, text)]``, file order.
    *ranges* is the sorted PT_LOAD list from :func:`_load_ranges`.  The
    header of a text extension segment (:data:`progreloc.EXT_MAGIC`) is not
    a string, however printable it looks."""
    # parity: dispatch, longer text in a 64-bit program has no segment of its own
    ext = None if progtext64.is_elf64(raw) else progreloc.extension_segment(raw)
    hdr = ((ext["seg_off"], ext["seg_off"] + progreloc.EXT_HEADER_LEN)
           if ext else None)
    out = []
    for m in _SPAN_RE.finditer(raw):
        off = m.start()
        if not any(lo <= off < hi for lo, hi in ranges):
            continue
        if hdr and hdr[0] <= off < hdr[1]:
            continue
        s = m.group().decode("latin1")
        if is_display_string(s):
            out.append((off, s))
    return out


def _group_pointer_words(raw):
    """Word offsets that are members of a run of >= 5 identical non-zero
    dwords (the five-language name-group shape), as ``{word_off: value}``."""
    import numpy as np
    n = len(raw) // 4
    if n < 5:
        return {}
    a = np.frombuffer(raw[: n * 4], dtype="<u4")
    same = np.concatenate(([False], a[1:] == a[:-1]))
    # run id per position, then run lengths
    run_id = np.cumsum(~same)
    counts = np.bincount(run_id)
    member = (counts[run_id] >= 5) & (a != 0)
    idx = np.flatnonzero(member)
    return {int(i) * 4: int(a[i]) for i in idx}


def _census(raw, spans):
    """:func:`progreloc.reference_census` over *raw*, ``{}`` when the ELF's
    program headers don't parse."""
    try:
        if progtext64.is_elf64(raw):
            return progtext64.census(raw, spans)
        segs = progreloc.load_segments(raw)
        return progreloc.reference_census(raw, spans, segs)
    except Exception:
        return {}


def _spans_and_census(raw, ranges):
    """``(spans, census)`` of the program's display strings.  In a 64-bit program only the
    strings something refers to: every reference there is visible, and what is left over is
    data that happens to read as text (PAD-2732)."""
    spans = _display_spans(raw, ranges)
    census = _census(raw, spans)
    if progtext64.is_elf64(raw):
        spans = [(o, t) for o, t in spans if o in census]
    return spans, census


def _movable(refs):
    """Whether every one of a string's references can be pointed at a longer copy."""
    return bool(refs) and not any(r.get("fixed") for r in refs)


def _tail_map(raw, spans, census=None):
    """``{host_off: [(delta, tail_text, [refs])]}`` for every display span
    that some reference points INTO (delta > 0), one entry per delta — name
    groups as before, and now lone words and movw/movt pairs too (*refs* are
    :func:`progreloc.reference_census` records)."""
    if census is None:
        census = _census(raw, spans)
    by_off = dict(spans)
    tails = {}
    for off, refs in census.items():
        text = by_off.get(off)
        if text is None:
            continue
        per = {}
        for r in refs:
            d = r["delta"]
            if 0 < d < len(text):
                per.setdefault(d, []).append(r)
        if per:
            tails[off] = sorted(((d, text[d:], rs) for d, rs in per.items()),
                                key=lambda t: t[0])
    return tails


def enumerate_program_strings(raw, modes=False, ctx=None):
    """The editable program-text rows for the manifest:
    ``[{"text", "budget", "tail_of", "growable", "refs"}]`` in file order,
    deduped by text.

    With *modes* (PAD-470, :mod:`.text_modes`) a row also carries ``modes``,
    the game's own modes that show it, and a text two modes show is followed
    by a row per mode (``part`` = its mode class): that mode's own text,
    which leaves every other line of the text as it is.  *ctx*, a dict when
    given, gets ``scenes`` and ``boxes``: the screens each mode names and
    the text boxes it names with them (:func:`.text_modes.mode_scenes`,
    PAD-485), ``shown``, the texts a name group points at (one pointer a
    language: words the game shows, PAD-2336), and ``paths``, every node path the program points at
    (:func:`.text_modes.node_refs`, PAD-513).

    ``budget`` is the byte length a replacement must fit: :data:`MAX_EDIT_LEN`
    for a *growable* row (every reference to the string is visible to the
    census, so a longer replacement can be placed in new space and pointed
    at — see the module docstring), otherwise the original's own length (a
    tail row's budget is its host's).  ``tail_of`` names the host text for
    tail rows, ``None`` for plain strings; a tail row inherits its host's
    ``growable``.  ``refs`` counts the references the census found (a
    five-word name group counts once) — 0 means nothing in the program
    points at the string, which is what a dead original looks like after a
    relocation.  ``text`` / ``tail_of`` are in manifest form
    (:func:`encode_text`); ``budget`` counts the raw on-card bytes."""
    ranges = _load_ranges(raw)
    if not ranges:
        return []
    spans, census = _spans_and_census(raw, ranges)
    tails = _tail_map(raw, spans, census)
    by_off = dict(spans)
    rows = []
    seen = {}
    for off, text in spans:
        n = len(census.get(off, []))
        movable = _movable(census.get(off))
        r = seen.get(text)
        if r is None:
            r = {"text": encode_text(text), "budget": len(text),
                 "tail_of": None, "growable": movable, "refs": n}
            seen[text] = r
            rows.append(r)
        else:
            # A duplicate span of the same text: an edit patches every copy,
            # so the row is growable only when each copy can be repointed.
            r["refs"] += n
            if not movable:
                r["growable"] = False
        if ctx is not None and any(c["kind"] == progreloc.KIND_GROUP for c in census.get(off, ())):
            ctx.setdefault("shown", set()).add(text)
    for r in rows:
        if r["growable"]:
            r["budget"] = MAX_EDIT_LEN
    for host_off, tinfos in sorted(tails.items()):
        host_text = by_off.get(host_off)
        host = seen.get(host_text)
        for _delta, ttext, trefs in tinfos:
            if not is_display_string(ttext):
                continue        # '.'-style fragment: not worth a row of its own
            r = seen.get(ttext)
            if r is None:
                growable = bool(host and host["growable"])
                r = {"text": encode_text(ttext),
                     "budget": MAX_EDIT_LEN if growable else len(host_text),
                     "tail_of": encode_text(host_text),
                     "growable": growable, "refs": len(trefs)}
                seen[ttext] = r
                rows.append(r)
            elif r["tail_of"] is None:
                # Also exists standalone: keep the standalone budget (an edit
                # patches both forms; the smaller budget is the safe one).
                pass
    # parity: which mode shows a line is read from the 32-bit program's numbered line table (text_modes)
    if modes and not progtext64.is_elf64(raw):
        rows = _with_mode_rows(raw, spans, census, rows, ctx)
    return rows


def _with_mode_rows(raw, spans, census, rows, ctx=None):
    """*rows* with each one's ``modes`` and, after a text two modes show, a
    row per mode (PAD-470).  A mode's row is always growable: its lines are
    references the census sees, and a copy of new text is placed for them
    alone when the string is not theirs alone."""
    from . import text_modes
    reading = text_modes.read(raw, spans, census)
    if ctx is not None:
        ctx["table"] = (getattr(reading, "table_va", 0), getattr(reading, "count", 0))
        ctx["scenes"] = dict(getattr(reading, "scenes", None) or {})
        ctx["boxes"] = dict(getattr(reading, "boxes", None) or {})
        ctx["paths"] = list(getattr(reading, "paths", None) or ())
    if not reading.keys:
        return rows
    offs_of = {}
    for off, text in spans:
        offs_of.setdefault(text, []).append(off)
    out = []
    for r in rows:
        out.append(r)
        if r["tail_of"] is not None:
            continue
        offs = offs_of.get(decode_text(r["text"]), ())
        shown, parts = text_modes.text_modes(reading, offs)
        if shown:
            r["modes"] = shown
        for cls in parts:
            out.append({"text": r["text"], "part": cls, "modes": [cls],
                        "budget": MAX_EDIT_LEN, "tail_of": None,
                        "growable": True,
                        "refs": sum(len(reading.refs_of(o, cls))
                                    for o in offs)})
    return out


def _settings_captions(table, mode, buf, extra=None):
    """``{adjustment_id: caption text}`` read through *buf* (the ELF bytes,
    possibly with pending writes applied) at the descriptor offsets *table*
    found in the pristine bytes.

    Mirrors :func:`adjustments._caption_at` / :func:`adjustments.menu_label`,
    but takes the bytes to read TEXT from as a parameter so a planned edit
    shows the caption it would leave on the card.  The descriptor and pointer
    layout always comes from the pristine *table* — a text edit never moves a
    descriptor — except the five-language indirection word, which IS a name
    group and can be repointed by the very writes being checked, so it is
    re-read from *buf*.  *extra* = ``(base_va, blob_bytes)`` maps a planned
    extension segment (text relocated OUT of the pristine segments) so a
    repointed caption still reads as its new text."""
    from .adjustments import OFF_MENU_LABEL, _is_caption
    ext_lo, ext_bytes = extra if extra else (None, b"")

    def cstr(va):
        src = buf
        o = table._off(va)
        if o is None:
            if ext_lo is not None and ext_lo <= va < ext_lo + len(ext_bytes):
                src, o = ext_bytes, va - ext_lo
            else:
                return None
        e = src.find(b"\x00", o, o + 96)
        if e < 0:
            return None
        try:
            s = bytes(src[o:e]).decode("latin1")
        except Exception:
            return None
        return s if s.isprintable() else None

    out = {}
    for idx in range(table.count):
        doff = table._off(table.table_va + idx * table.elem)
        if doff is None or OFF_MENU_LABEL + 4 > table.elem:
            continue
        va = struct.unpack_from("<I", buf, doff + OFF_MENU_LABEL)[0]
        if not va:
            continue
        direct = cstr(va)
        indirect = None
        inner = table._off(va)
        if inner is not None and inner + 4 <= len(buf):
            w = struct.unpack_from("<I", buf, inner)[0]
            if w:
                indirect = cstr(w)
        order = (indirect, direct) if mode == "indirect" else (direct, indirect)
        for c in order:
            if _is_caption(c):
                out[idx] = c
                break
    return out


def _drop_caption_collisions(captions, edits, log):
    """Remove every edit that would leave two operator settings with the SAME
    caption, and say why.  Returns the pruned copy of *edits*.

    The firmware hashes each adjustment's menu caption when it builds its
    settings store; two captions with the same text is ``** FATAL: error 249
    (NVMigration: ADJUSTMENT hash is NOT UNIQUE)`` at every boot — on a
    machine an endless flash between the loading screen and "initializing"
    (Godzilla 1.16 Heisei retheme, 2026-08-26: two champ-score captions were
    renamed to the same text and the write boot-looped real hardware).
    Display-string duplicates stay allowed — that same mod merges three award
    lines into one on purpose, and a card fixed ONLY in its captions boots —
    so this prunes nothing outside the settings captions, and tolerates
    whatever caption sharing the stock build itself carries (its boot is the
    proof the firmware accepts it).

    When two EDITS claim one name, the first setting in the operator menu's
    own order keeps it and the rest are skipped."""
    new = {idx: edits.get(text, text) for idx, text in captions.items()}
    groups = {}
    for idx in sorted(new):
        groups.setdefault(new[idx], []).append(idx)
    pruned = dict(edits)
    for txt, idxs in groups.items():
        if len(idxs) < 2 or len({captions[i] for i in idxs}) < 2:
            continue
        unedited = [i for i in idxs if captions[i] == txt]
        keep = unedited or [idxs[0]]
        for i in idxs:
            orig = captions[i]
            if i in keep or orig == txt or orig not in pruned:
                continue
            if unedited:
                why = ('another operator setting is already named "%s"'
                       % encode_text(txt))
            else:
                why = ('the edit renaming "%s" already takes that name'
                       % encode_text(captions[keep[0]]))
            log('Program text: "%s" -> "%s" is skipped: %s, and a machine '
                "with two identically-named settings REFUSES TO BOOT (it "
                "flashes between the loading screen and initializing "
                "forever). Pick a name no other setting uses."
                % (encode_text(orig), encode_text(txt), why), "warning")
            del pruned[orig]
    return pruned


def _new_caption_collisions(captions, final):
    """Caption texts that *final* (post-edit) duplicates across settings whose
    pristine captions in *captions* were distinct.  Settings that already
    shared one caption (or one caption string) in the pristine build stay
    exempt — see :func:`_drop_caption_collisions`."""
    groups = {}
    for idx, txt in final.items():
        if idx in captions:
            groups.setdefault(txt, []).append(idx)
    return sorted(txt for txt, idxs in groups.items()
                  if len(idxs) > 1 and len({captions[i] for i in idxs}) > 1)


class _Blob(object):
    """The extension segment's new bytes for one plan: strings appended
    ``text + NUL`` at 4-aligned offsets from ``reloc["used"]`` on, deduped
    by text, refused once ``capacity`` would be exceeded.  Layout depends on
    the edits and ``used`` only — never on ``base_va`` — which is what makes
    a sizing pass at base 0 and the real pass agree byte for byte."""

    def __init__(self, reloc):
        self.base_va = int(reloc.get("base_va", 0))
        self.capacity = int(reloc.get("capacity", 0))
        self.used = max(0, int(reloc.get("used", 0)))
        self.data = bytearray()
        self._where = {}

    def place(self, text):
        """The VA the copy of *text* gets, or ``None`` when it doesn't fit."""
        if text in self._where:
            return self.base_va + self.used + self._where[text]
        pad = (-(self.used + len(self.data))) & 3
        body = text.encode("latin1", "replace") + b"\x00"
        if self.used + len(self.data) + pad + len(body) > self.capacity:
            return None
        self.data.extend(b"\x00" * pad)
        off = len(self.data)
        self.data.extend(body)
        self._where[text] = off
        return self.base_va + self.used + off


def plan_writes(raw, edits, log=None, reloc=None, no_grow_why="", parts=None,
                reading=None, longer=True):
    """Resolve *edits* (``{original: replacement}``) against the ELF *raw*
    and return ``(writes, n_applied, blob)`` where *writes* is a flat
    ``[(file_offset, bytes)]`` patch list and *blob* the bytes to place in
    the extension segment (``b""`` unless *reloc* is given and an edit
    needed it).

    *parts* (PAD-470) are one mode's own text: ``{(original, mode class):
    replacement}``.  That mode's references to the line (its numbered lines,
    :mod:`.text_modes`; *reading* is that module's :class:`Reading` when the
    caller has one) are pointed at a copy of the replacement in the
    extension segment, and every other line keeps the string - with
    *edits*' replacement for it, if any.  A string that mode alone shows is
    simply its line: the replacement goes over it like any edit.

    *no_grow_why* is why the caller could not offer *reloc* (the write's own
    reason: a direct-SD destination, no ext4 growth on this host, an ELF that
    can't take a segment...).  A string that the census CAN repoint is then
    skipped for that reason and says so — the line itself is fine, and telling
    its author to shorten it would be wrong.

    *longer* False (PAD-2206: the Write tab's longer-text option is off) keeps *reloc* for *parts*
    and the caller's own uses, and skips an edit longer than its line as a write without
    *reloc* would, naming *no_grow_why*.

    *reloc* = ``None`` (every edit must fit its slot) or ``{"base_va": int,
    "capacity": int, "used": int}`` describing the extension segment the
    caller has (or will) map at *base_va*: *capacity* bytes, the first
    *used* of them taken (the ``PADTXT01`` header and any earlier blob).
    The blob starts at ``base_va + used``.

    Rules per host span (see the module docstring):

      * plain span, edit fits -> in-place overwrite, NUL-padded.
      * edit longer than the slot, *reloc* given and the span growable
        (every reference visible) -> the original bytes stay, ``new + NUL``
        joins the blob, and every reference — name-group words, lone words,
        movw/movt pairs — is retargeted at the copy (tails at
        ``copy + new_delta``).  Refused over :data:`MAX_EDIT_LEN` bytes or
        when the blob would exceed *capacity*.
      * span with pointer tails: the (possibly edited) tail text must be a
        suffix of the (possibly edited) full text; the tail references move
        to the suffix position.  A tail-only edit rewrites the host as
        ``prefix + new_tail`` (relocating it when that no longer fits and the
        host is growable).
      * any conflict (too long, tail not a suffix, '%'-tokens changed) skips
        the whole span with a warning — never a partial patch.
      * an edit that would leave two operator settings with the same caption
        is skipped (:func:`_drop_caption_collisions` — the machine refuses to
        boot such a card), and if a collision still arrives sideways (e.g. a
        standalone-name rename inside a caption) the WHOLE plan is withheld
        rather than shipped.  The check reads captions through the planned
        writes AND the blob, so a relocated caption is still seen.
    """
    log = log or (lambda *a, **k: None)
    ranges = _load_ranges(raw)
    if not ranges:
        log("Program text: the game binary didn't parse as an ELF; "
            "no program strings patched.", "warning")
        return [], 0, b""
    # Manifest rows arrive in encoded form (\n escapes); resolve raw-vs-raw.
    edits = {decode_text(k): decode_text(v) for k, v in edits.items()}
    # The settings-caption census, for the duplicate-name boot guard.  Builds
    # that don't parse (no AD_ table) simply aren't checked — same best-effort
    # stance as the rest of this module.
    table = mode = None
    captions = {}
    if edits:
        try:
            from .adjustments import AdjustmentTable, _caption_mode
            table = AdjustmentTable(raw)
            mode = _caption_mode(table)
            captions = _settings_captions(table, mode, raw)
        except Exception:
            captions = {}
    if captions:
        edits = _drop_caption_collisions(captions, edits, log)
    spans, census = _spans_and_census(raw, ranges)
    tails = _tail_map(raw, spans, census)
    try:
        off2va, _va2off = _seg_funcs(raw)
    except Exception:
        return [], 0, b""
    blob = _Blob(reloc) if reloc is not None else None

    a64 = progtext64.is_elf64(raw)
    applied = set()
    found = set()          # edit keys some span matched, applied or skipped
    writes = []

    enc = encode_text                        # newline-safe form for the log
    # Why a growable line still can't grow on THIS write.  Never the line's
    # own fault, so it is worded as the write's limit and carries the reason
    # (with the fix in it) the caller passed down.
    why_write = (" (%s)" % no_grow_why) if no_grow_why else ""

    def _fmt_ok(old, new, where):
        if _fmt_tokens(old) == _fmt_tokens(new):
            return True
        log('Program text: "%s" -> "%s" changes the %%-placeholders; skipped '
            "(%s). Keep every %% token from the original."
            % (enc(old), enc(new), where), "warning")
        return False

    def _retarget(ref, new_va):
        """Writes moving *ref* to *new_va*, provided it still encodes the
        address the census saw (defensive: it always should)."""
        # parity: dispatch, a 64-bit program is referred to in its own way (progtext64)
        if a64:
            if ref["fixed"] or progtext64.reference_value(raw, ref) != ref["va"]:
                return []
            return progtext64.retarget_writes(raw, ref, new_va)
        if progreloc.reference_value(raw, ref) != ref["va"]:
            return []
        return progreloc.retarget_writes(raw, ref, new_va)

    # PAD-470: one mode's own text, before the lines every mode shares (the
    # mode's references leave the census, so a relocation of the shared
    # line below no longer moves them).
    span_part = {}         # span offset -> (replacement, mode class)
    part_found, part_applied = set(), set()
    parts = {(decode_text(t), c): decode_text(v)
             for (t, c), v in (parts or {}).items()}
    if parts:
        from . import text_modes
        if reading is None:
            reading = text_modes.read(raw, spans, census)
        census = {o: list(rs) for o, rs in census.items()}
        key = lambda r: (r["kind"], tuple(r["offs"]))          # noqa: E731
        for off, text in spans:
            for cls, new in sorted((c, v) for (t, c), v in parts.items()
                                   if t == text):
                have = census.get(off, [])
                own = {key(r) for r in reading.refs_of(off, cls)}
                mine = [r for r in have if key(r) in own]
                if not mine:
                    continue
                part_found.add((text, cls))
                label = reading.label(cls)
                where = "%s's line" % label
                if not _fmt_ok(text, new, where):
                    continue
                if len(new) > MAX_EDIT_LEN:
                    log('Program text: "%s" -> "%s" (%s) is %d bytes; the '
                        "longest a line can be is %d bytes. Skipped."
                        % (enc(text), enc(new), where, len(new),
                           MAX_EDIT_LEN), "warning")
                    continue
                left = [r for r in have if key(r) not in own]
                if not left:
                    # every reference to this string is the mode's: the
                    # string is its line, edited like any other below
                    span_part[off] = (new, cls)
                    continue
                if blob is None:
                    log('Program text: "%s" -> "%s" for %s only needs a copy '
                        "of the line of its own, and this write can't place "
                        "text in new space%s; skipped. Every mode keeps "
                        "sharing the line until a write that can."
                        % (enc(text), enc(new), label, why_write), "warning")
                    continue
                va = blob.place(new)
                if va is None:
                    log('Program text: "%s" -> "%s" for %s only needs new '
                        "space and the free space for longer text (%d KB) is "
                        "used up; skipped."
                        % (enc(text), enc(new), label,
                           (blob.capacity + 1023) // 1024), "warning")
                    continue
                moved = []
                for r in mine:
                    moved.extend(_retarget(r, va))
                writes.extend(moved)
                census[off] = left
                part_applied.add((text, cls))
                log('Program text: "%s" -> "%s" in %s only (a copy in new '
                    "space, %d reference word(s) repointed; the other "
                    "modes keep the line)." % (enc(text), enc(new), label,
                                               len(moved)), "info")
        for (t, c) in parts:
            if (t, c) not in part_found:
                log('Program text: "%s" for %s: this card\'s game program '
                    "has no line of it that mode alone shows; skipped."
                    % (enc(t), reading.label(c)), "warning")

    for off, text in spans:
        part = span_part.get(off)
        full_new = part[0] if part else edits.get(text)
        tinfos = tails.get(off, [])
        tail_edits = [(d, tt, refs, edits.get(tt)) for (d, tt, refs) in tinfos]
        if full_new is None and not any(tn is not None
                                        for (_d, _t, _p, tn) in tail_edits):
            continue
        # A standalone name nobody edited follows a full-line edit that kept
        # everything in front of it: "GODZILLA VS TITANOSAURUS" -> "GODZILLA
        # VS DESTROYAH" renames the "TITANOSAURUS" the game shows on its own
        # too.  Refusing the line instead left BOTH stock on the card, and a
        # Transfer Mods pass carries the line but not its tail row (PAD-198).
        followed = []
        if full_new is not None:
            for k, (d, tt, p, tn) in enumerate(tail_edits):
                # A name edit copied from a scene row carries that row's
                # space padding ("DESTROYAH   "); it still means the name the
                # line now ends with, not a different one (PAD-198 round 2).
                if (tn is not None and tn != tn.rstrip(" ")
                        and full_new.endswith(tn.rstrip(" "))):
                    tail_edits[k] = (d, tt, p, tn.rstrip(" "))
                elif (tn is None and len(full_new) > d
                        and full_new[:d] == text[:d] and full_new[d:] != tt
                        and _fmt_tokens(full_new[d:]) == _fmt_tokens(tt)):
                    tail_edits[k] = (d, tt, p, full_new[d:])
                    followed.append((tt, full_new[d:]))
        budget = len(text)
        refs = census.get(off, [])
        growable = blob is not None and longer and _movable(refs)
        # The string is fine and the WRITE is what can't take it: the two
        # halves of "not growable" get opposite advice, so never merge them.
        write_blocked = (blob is None or not longer) and _movable(refs)
        if full_new is not None:
            found.add(text)
        for _d, _tt, _p, _tn in tail_edits:
            if _tn is not None:
                found.add(_tt)

        new_full = full_new
        if new_full is None:
            # tail-only edit: rebuild the host around the renamed tail
            edited = [(d, tt, ptrs, tn) for (d, tt, ptrs, tn) in tail_edits
                      if tn is not None]
            if len(edited) > 1:
                log('Program text: "%s" has several standalone-name pointers '
                    "with conflicting edits; skipped." % enc(text), "warning")
                continue
            d, tt, _ptrs, tn = edited[0]
            new_full = text[:d] + tn
            if len(new_full) > budget and write_blocked:
                log('Program text: renaming "%s" to "%s" makes "%s" %d bytes '
                    "but only %d fit, and this write can't place longer "
                    "text%s; skipped. The line itself can be made longer, so "
                    "fix that and Write again — or edit the full line too "
                    '(any text ending in "%s" that fits).'
                    % (enc(tt), enc(tn), enc(new_full), len(new_full),
                       budget, why_write, enc(tn)), "warning")
                continue
            if len(new_full) > budget and not growable:
                log('Program text: renaming "%s" to "%s" makes "%s" %d bytes '
                    "but only %d fit. Edit the full line too (any text ending "
                    'in "%s", e.g. shorten the part before the name).'
                    % (enc(tt), enc(tn), enc(new_full), len(new_full),
                       budget, enc(tn)), "warning")
                continue
        if len(new_full) > budget and write_blocked:
            # The line CAN move — this write just has nowhere to put it.
            # Telling its author to shorten it would be wrong twice over:
            # the text is fine, and the thing to fix is one write setting.
            log('Program text: "%s" -> "%s" is %d bytes but only %d fit, and '
                "this write can't place longer text%s; skipped. The line "
                "itself can be made longer, so fix that and Write again — or "
                "use a replacement of %d bytes or fewer."
                % (enc(text), enc(new_full), len(new_full), budget,
                   why_write, budget), "warning")
            continue
        if len(new_full) > budget and not growable:
            # The Text tab offers longer text on any program row it has not
            # been told is immovable (a project extracted before the tool
            # measured them carries no such flag), so this warning is where
            # the user learns WHICH string that was — it has to say why,
            # not just that it is too long.
            log('Program text: "%s" -> "%s" is %d bytes but only %d fit, and '
                "the game reads this line in a way the tool can't follow, so "
                "it is patched in place and can't be made longer; skipped. "
                "Use a shorter replacement."
                % (enc(text), enc(new_full), len(new_full), budget),
                "warning")
            continue
        if len(new_full) > MAX_EDIT_LEN:
            log('Program text: "%s" -> "%s" is %d bytes; the longest a line '
                "can be is %d bytes. Skipped."
                % (enc(text), enc(new_full), len(new_full), MAX_EDIT_LEN),
                "warning")
            continue
        if not _fmt_ok(text, new_full, "full line"):
            continue
        # Every reference INTO the string must land on a suffix of the new
        # text.  One that can't (the name no longer ends the line) is split
        # off when the line can move: the new line goes to new space, an
        # unedited name keeps reading the original bytes (which stay put),
        # and an edited one gets a copy of its own.  Without new space the
        # old rule stands and the span is skipped.
        suffix_tails = []      # (refs, new_delta, old_delta)
        kept = []              # unedited names left on the original bytes
        own_copies = []        # (refs, name, old name): edited, placed alone
        ok = True
        for d, tt, trefs, tn in tail_edits:
            want = tn if tn is not None else tt
            if tn is not None and not _fmt_ok(tt, tn, "standalone name"):
                ok = False
                break
            if not new_full.endswith(want):
                if growable:
                    if tn is None:
                        kept.append(tt)
                    else:
                        own_copies.append((trefs, tn, tt))
                    continue
                # parity: a 32-bit program keeps its rule that both rows are edited (the Text tab help says so)
                if a64 and blob is not None and longer and _movable(trefs):
                    # the line stays where it is and the words that shared its end
                    # move out: "Free Play" ends in a "y" something else shows
                    own_copies.append((trefs, want, tt))
                    continue
                why = (" This write can't place text in new space%s, which "
                       "would let the two differ." % why_write
                       if write_blocked else "")
                log('Program text: "%s" is also shown on its own (the machine '
                    'points %d bytes into the line). The new line "%s" must '
                    'END with the new name "%s" — edit one of the two so it '
                    "does; skipped.%s"
                    % (enc(text), d, enc(new_full), enc(want), why), "warning")
                ok = False
                break
            suffix_tails.append((trefs, len(new_full) - len(want), d))
        if not ok:
            continue
        relocate = len(new_full) > budget or (growable and bool(kept or own_copies))
        tail_moves = [(r, nd) for trefs, nd, d in suffix_tails
                      if relocate or nd != d for r in trefs]

        moved = 0
        if relocate:
            mark = (len(blob.data), dict(blob._where))
            copy_va = blob.place(new_full)
            name_vas = [blob.place(tn) for _trefs, tn, _tt in own_copies]
            if copy_va is None or None in name_vas:
                blob.data[mark[0]:] = b""        # nothing half-placed
                blob._where = mark[1]
                log('Program text: "%s" -> "%s" needs new space and the free '
                    "space for longer text (%d KB) is used up; skipped. "
                    "Shorten it, or fewer long edits."
                    % (enc(text), enc(new_full),
                       (blob.capacity + 1023) // 1024), "warning")
                continue
            span_writes = []
            for r in refs:
                if r["delta"] == 0:
                    span_writes.extend(_retarget(r, copy_va))
            for r, nd in tail_moves:
                span_writes.extend(_retarget(r, copy_va + nd))
            for (trefs, _tn, _tt), va in zip(own_copies, name_vas):
                for r in trefs:
                    span_writes.extend(_retarget(r, va))
            moved = len(span_writes)
        else:
            va = off2va(off)
            span_writes = []
            if new_full != text:
                span_writes.append((off, new_full.encode("latin1", "replace")
                                    .ljust(budget, b" " if any(r.get("counted") for r in refs)
                                           else b"\x00")))
            if tail_moves and va is None:
                continue
            if any(r.get("fixed") for r, _nd in tail_moves):
                log('Program text: "%s" -> "%s" moves the name at its end, and the game reads '
                    "that name in a way the tool can't follow; skipped. Keep the part before "
                    "the name the same length." % (enc(text), enc(new_full)), "warning")
                continue
            for r, nd in tail_moves:
                ws = _retarget(r, va + nd)
                span_writes.extend(ws)
                moved += len(ws)
            name_vas = [blob.place(tn) for _trefs, tn, _tt in own_copies]
            if None in name_vas:
                log('Program text: "%s" -> "%s" needs new space for the words that share its '
                    "end, and the free space for longer text (%d KB) is used up; skipped."
                    % (enc(text), enc(new_full), (blob.capacity + 1023) // 1024), "warning")
                continue
            for (trefs, _tn, _tt), nva in zip(own_copies, name_vas):
                for r in trefs:
                    span_writes.extend(_retarget(r, nva))

        writes.extend(span_writes)
        if part:
            part_applied.add((text, part[1]))
        else:
            applied.add(text if full_new is not None else None)
        for d, tt, _p, tn in tail_edits:
            if tn is not None and tt in edits:
                applied.add(tt)
        if new_full != text:
            if relocate:
                how = (" (%s: placed in new space, %d reference word(s) "
                       "repointed)"
                       % ("longer than the original"
                          if len(new_full) > budget
                          else "so the name it used to end with can differ",
                          moved))
            else:
                how = " (standalone-name pointer moved)" if moved else ""
            who = (" in %s (a string only that mode shows)"
                   % reading.label(part[1])) if part else ""
            log('Program text: "%s" -> "%s"%s%s.' % (enc(text), enc(new_full), who, how),
                "info")
        for tt, tn in followed:
            log('Program text: "%s" (the game also shows it on its own) -> '
                '"%s", following its line.' % (enc(tt), enc(tn)), "info")
        for tt in kept:
            log('Program text: "%s" (the game also shows it on its own) stays '
                '"%s"; only the full line changed.' % (enc(tt), enc(tt)),
                "info")
        for _trefs, tn, tt in own_copies:
            if tn == tt:
                continue                         # moved out of the way, still the same words
            log('Program text: "%s" (the game also shows it on its own) -> '
                '"%s", placed on its own.' % (enc(tt), enc(tn)), "info")

    applied.discard(None)
    # "wasn't found" means exactly that.  A string the loop DID find and then
    # skipped has already been logged with its own reason; repeating it here
    # as missing sent a tester looking for a typo in text that was right in
    # front of him.
    for original in edits:
        if original not in applied and original not in found:
            log('Program text: "%s" wasn\'t found in the game program; '
                "skipped." % enc(original), "warning")

    blob_bytes = bytes(blob.data) if blob is not None else b""

    # Backstop for the caption guard: a collision can arrive SIDEWAYS — a
    # standalone-name (tail) rename rewrites its host string, and when that
    # host is a settings caption the pre-plan check above never saw the
    # caption's text in the edit keys.  Re-read every caption through the
    # planned writes (and the blob); if two settings would end up sharing a
    # name, withhold the whole plan rather than ship a card the machine
    # refuses to boot.
    if writes and captions:
        buf = bytearray(raw)
        for off, b in writes:
            buf[off:off + len(b)] = b
        extra = ((blob.base_va + blob.used, blob_bytes)
                 if blob_bytes else None)
        clashes = _new_caption_collisions(
            captions, _settings_captions(table, mode, buf, extra))
        if clashes:
            log("Program text: these edits would leave two operator settings "
                'named "%s", and a machine with two identically-named '
                "settings REFUSES TO BOOT (it flashes between the loading "
                "screen and initializing forever). The collision comes from "
                "a standalone-name rename inside a setting caption, so NO "
                "program-text edit was applied. Rename one of the colliding "
                "settings and Write again." % encode_text(clashes[0]),
                "warning")
            return [], 0, b""
    return writes, len(applied) + len(part_applied), blob_bytes
