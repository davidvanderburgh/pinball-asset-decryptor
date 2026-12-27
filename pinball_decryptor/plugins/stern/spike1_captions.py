"""PAD-2489: captions on Stern Spike 1 - the table of callouts' words that is compiled into the game program.

A Spike 1 game knows a recording by where it starts in the card's ``image.bin``, and nothing in the program names it. The
project's sound files carry the recording's number (``idx0021-t2.wav``), so the words of ``captions.cfg``
(:mod:`...core.captions`) are matched to the card's own directory of sounds here. ``tools/padvm/s1/s1_captions.h``
shows them on the dot display, in the capitals that font has."""
import os
import unicodedata

from ...core import captions as CC

#: what s1_captions.h's font can write besides capitals and digits (core/video_mode/engine/vm_words.h)
_MARKS = " ,.!?'\"&+/:-()%$"
_SAME = {";": ",", "[": "(", "]": ")", "{": "(", "}": ")", "_": " ", "`": "'", "\u00df": "SS", "\u00c6": "AE",
         "\u00d8": "O", "\u0152": "OE", "\u0141": "L"}


def plain(text):
    """*text* in the letters of the dot display's font: capitals, with no accents."""
    out = []
    for c in unicodedata.normalize("NFKD", str(text or "").upper()):
        for x in _SAME.get(c, c):
            if ("A" <= x <= "Z") or ("0" <= x <= "9") or x in _MARKS:
                out.append(x)
    return " ".join("".join(out).split())


def lines(mode_dir):
    """``{(record, track): (ms, words, when each is said)}`` of *mode_dir*'s captions.cfg, or ``{}`` when it has none or title.cfg does not
    ask for captions."""
    from .spike1 import parse_wav_stem
    if not mode_dir or not CC.on_folder(mode_dir):
        return {}
    try:
        with open(os.path.join(mode_dir, CC.CFG_NAME), encoding="utf-8") as f:
            rows = [ln.rstrip("\r\n").split("\t", 2) for ln in f if ln.count("\t") >= 2]
    except OSError:
        return {}
    out = {}
    for path, ms, words in rows:
        key = parse_wav_stem(os.path.splitext(path.rsplit("/", 1)[-1])[0])
        ms, due = _times(ms, words)
        words = plain(words)
        if key and words:
            out.setdefault(key, (ms, words, due))
    return out


def _times(field, words):
    """(ms, when each word of the display's text is said) from "<ms>[,<when>...]" (PAD-2578); () when that is not known.
    A word can become none of the display's or two, so each of those has its word's time."""
    f, words = field.split(","), words.split()
    ms = int(f[0]) if f[0].isdigit() else 0
    due = [int(x) for x in f[1:] if x.isdigit()]
    if not due or len(due) != len(f) - 1 or len(due) != len(words) or due != sorted(due) or due[-1] > 0xFFFF:
        return ms, ()
    return ms, tuple(t for w, t in zip(words, due) for _x in plain(w).split())


def by_offset(found, records):
    """``[(offset, ms, words, when each is said)]`` in order for *found* (:func:`lines`) and the card's sound *records*
    (``spike1.parse_master``). A recording that two entries play with different words gets none."""
    at, clash = {}, set()
    for rec in records:
        for track, body in enumerate(rec["tracks"]):
            got = found.get((rec["idx"], track))
            if got is None:
                continue
            if at.setdefault(body[0], got)[1] != got[1]:
                clash.add(body[0])
    return [(off,) + at[off] for off in sorted(at) if off not in clash]


def _records(card):
    from . import spike1 as S
    from .formats import spike1_linux_partitions
    from ...core.longpath import ext as lp
    parts = spike1_linux_partitions(card)
    with open(lp(card), "rb") as disk:
        reader, _dir, image, _sp, _sn = S.locate_assets(disk, parts)
        fmap = S._FileMap(reader, image)
        return S.parse_master(S._CardWindow(disk, fmap), fmap.size)["records"]


def table_c(mode_dir, card, log=None):
    """The end of ``padrules_data.h`` for the title's *mode_dir* and the card its sounds are on, or ``""`` for no
    captions."""
    found = lines(mode_dir)
    if not found:
        return ""
    if not card or not os.path.isfile(card):
        if log:
            log("Captions: left out, there is no card image to look the callouts up on.", "warning")
        return ""
    rows = by_offset(found, _records(card))
    if not rows:
        if log:
            log("Captions: left out, none of the callouts with words is on this card.", "warning")
        return ""
    if log:
        log("Captions: %d callouts have words on the display." % len(rows), "info")
    body = "\n".join('    {0x%XULL, %du, "%s", %s},' % (
        off, ms, words.replace("\\", "").replace('"', '\\"').replace("??", "?\\?"),
        "(const uint16_t[]){%s}" % ",".join(map(str, due)) if due else "0") for off, ms, words, due in rows)
    return ("#define S1_CAPTIONS %d\nstatic const struct { uint64_t off; uint32_t ms; const char *words; const uint16_t *due; } "
            "S1_CAP[S1_CAPTIONS] = {\n%s\n};\n" % (len(rows), body))
