"""PAD-2337: captions - each callout's words on the game's screen while it plays (Play options > Captions).

The words are the project's transcripts (``callouts.csv``, Transcribe on the Audio tab), corrected there or in the
option's own list. A Write joins them to the recordings: the game looks a recording up by an 8-byte key
(``sound_keys.tsv``, written by Extract), so ``captions.cfg`` holds one line for each key that speaks, and the runtime
(``pad_mode_runtime.c`` "captions") shows the line of the key it sees looked up, until that sound's channel is quiet.
A request is never enough: one request plays any of several recordings.

``captions.cfg``: ``<16 hex digits>\\t<ms>\\t<words>`` lines, UTF-8, sorted by key, each key once. The runtime searches
the list by halves and refuses a line out of order.

A replaced sound keeps its caption only when its words are known to be the new recording's
(:mod:`...core.caption_words`). Anything else would put the old words under a new voice."""
import os
import re
import unicodedata

from ...core.caption_words import stale

CFG_NAME = "captions.cfg"
FONT_NAME = "captions.padgfx"
#: the runtime's limits (pad_mode_runtime.c CAP_WORDS, CAP_MAX and its file buffer; the last byte is the end mark)
WORDS_MAX = 639
LINES_MAX = 16384
BYTES_MAX = 2 * 1024 * 1024 - 1
#: the letters' height in px, as the runtime lays its two lines out
FONT_PX = 44
#: PAD-2410: the height the large sizes are drawn from
BIG_PX = 76
#: what a caption can be written with: ASCII, and the Latin letters other languages' callouts use
CHARS = "".join(chr(c) for c in list(range(32, 127)) + list(range(0xA1, 0x180)) if c != 0xAD)
_CHARSET = frozenset(CHARS)
_PLAIN = {"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u201c": '"', "\u201d": '"', "\u201e": '"',
          "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2015": "-", "\u2212": "-",
          "\u2026": "...", "\u00a0": " ", "\u2032": "'", "\u2033": '"'}

NO_WORDS = "Transcribe the callouts on the Audio tab first: no callout of this project has words yet."
NO_KEYS = ("This project was extracted before PAD kept each sound's key. Extract the card again and the captions can "
           "find their callouts.")


def clean(text):
    """*text* as one line the caption font can write: curly quotes and long dashes made plain, a letter the font lacks
    without its accent or left out, at most :data:`WORDS_MAX` bytes (cut at a word)."""
    out = []
    for ch in str(text or ""):
        ch = _PLAIN.get(ch, ch)
        if ch.isspace():
            out.append(" ")
        elif all(c in _CHARSET for c in ch):
            out.append(ch)
        else:
            out.append("".join(c for c in unicodedata.normalize("NFKD", ch) if c in _CHARSET))
    s = " ".join("".join(out).split())
    if not any(c.isalnum() for c in s):
        return ""
    if len(s.encode("utf-8")) > WORDS_MAX:
        s = s.encode("utf-8")[:WORDS_MAX - 3].decode("utf-8", "ignore")
        s = (s.rsplit(" ", 1)[0] if " " in s else s).rstrip(" ,;:-") + "..."
    return s


def _idx(name):
    from .engine import _wav_idx
    return _wav_idx(os.path.splitext(os.path.basename(name or ""))[0])


def _rel(f, row):
    folder = f.get(row, "folder").replace("\\", "/").strip("/")
    return "/".join(p for p in ("" if folder == "." else folder, f.get(row, "file")) if p)


def _others(rel):
    """Whether *rel* is a sound of another program on a Spike 3 card (``audio_<folder>``, :func:`.spike3_write.sound_dir`):
    it has numbers of its own, which are not the game's (PAD-2399)."""
    return "/" in rel and rel.split("/", 1)[0].lower().startswith("audio_")


def callouts(project):
    """``{idx: {"rel", "text", "ms"}}`` of the project's callouts that have words: its ``callouts.csv`` rows of speech
    (or with no type), one for each of the game's sounds. ``{}`` without the file, or when it cannot be read."""
    from ...core.transcribe import CALLOUTS_CSV, CalloutsFile
    path = os.path.join(project or "", CALLOUTS_CSV)
    if not project or not os.path.isfile(path):
        return {}
    try:
        f = CalloutsFile(path)
    except (OSError, ValueError):
        return {}
    out = {}
    for row in f.rows:
        idx = _idx(f.get(row, "file"))
        text = " ".join(f.get(row, "text").split())
        if idx is None or not text or f.get(row, "classification").lower() not in ("speech", ""):
            continue
        try:
            ms = max(0, int(float(f.get(row, "seconds").replace(",", ".")) * 1000))
        except ValueError:
            ms = 0
        rel = _rel(f, row)
        if _others(rel):
            continue
        out[idx] = {"rel": rel, "text": text, "ms": ms}
    return out


def refusal(project, keys=True):
    """Why the project has no captions to put on a card, or ``""``. *keys* False: the project need not have the sounds'
    keys, as a Spike 3 Write reads them off the card itself (PAD-2399)."""
    from . import clip_sounds as CS
    if not callouts(project):
        return NO_WORDS
    return "" if not keys or CS.read_keys(project) else NO_KEYS


# ---- the app's list ----------------------------------------------------------------------------------------------
def replaced(project):
    """``{idx: wav}`` of the sounds the user replaced, as Write finds them."""
    from ...core.checksums import read_checksums
    from .engine import _select_changed_idx_wavs
    try:
        return {i: w for i, w in _select_changed_idx_wavs(project, read_checksums(project)).items()
                if not _others(os.path.relpath(w, project).replace(os.sep, "/"))}
    except Exception:                                   # noqa: BLE001 - no baseline: nothing is known to be replaced
        return {}


def word_list(project):
    """The app's list of the callouts' words, the ones that need a look first: ``[{"idx", "rel", "text", "sec",
    "why"}]``. *why* is ``"old"`` for a replaced sound with the words of the old recording, ``"takes"`` for a sound
    the game picks one of several takes of, else ``""``; Write leaves both of those without a caption."""
    from . import clip_sounds as CS
    words = callouts(project)
    old = stale(project, {i: w for i, w in replaced(project).items() if i in words})
    takes = set(CS.sound_variants(project))
    rows = [{"idx": i, "rel": w["rel"], "text": w["text"], "sec": round(w["ms"] / 1000.0, 1),
             "why": "old" if i in old else "takes" if i in takes else ""} for i, w in words.items()]
    return sorted(rows, key=lambda r: (r["why"] != "old", r["idx"]))


def save_words(project, idx, text):
    """Give sound *idx* the words *text* in ``callouts.csv`` and mark them checked; the file name stays. ``False``
    when the sound has no row there."""
    from ...core.caption_words import mark
    from ...core.transcribe import CALLOUTS_CSV, CalloutsFile
    f = CalloutsFile(os.path.join(project, CALLOUTS_CSV))
    hits = [r for r in f.rows if _idx(f.get(r, "file")) == idx and not _others(_rel(f, r))]
    if not hits:
        return False
    for row in hits:
        row[f.key("text")] = " ".join(str(text or "").split())
    f.save()
    word = callouts(project).get(idx)
    if word:
        mark(project, [os.path.join(project, *word["rel"].split("/"))])
    return True


# ---- the card ----------------------------------------------------------------------------------------------------
def impossible(ms, text):
    """Whether *text* is more than anyone can say in *ms*: a transcriber making words up over a noise or a short shout
    (327 letters for one second on a King Kong LE 1.00 card). Real callouts stay well under 20 letters a second."""
    return len(text) > 40 + ms * 0.04


def impossible_words(project):
    """The sounds whose words cannot be what is said, which a Write leaves out until they are corrected."""
    return sorted(i for i, w in callouts(project).items() if impossible(w["ms"], clean(w["text"])))


def collect(project, edits=None, hosts=(), params=None):
    """``(rows, left_out)`` for a Write. *rows* is ``{16 hex digits: (ms, words)}``, by the keys the card's sounds have
    in the end; *left_out* the replaced sounds with words of the old recording. *edits* are the project's replaced
    sounds (``{idx: wav}``), *hosts* the sounds whose recording a mode took over (a sound of several takes is left out
    the same way: its words are all the takes' in a row, and the game plays one), *params* the finished sound table
    when this Write changed sounds (a longer recording gets a new key; the old one still counts, as the game keeps
    both)."""
    from . import clip_sounds as CS
    words = callouts(project)
    old = stale(project, {i: w for i, w in (edits or {}).items() if i in words})
    hosts = set(hosts or ()) | set(CS.sound_variants(project))
    keys = {}
    for key, idx in CS.read_keys(project).items():
        keys.setdefault(idx, set()).add(key)
    for p in params or ():
        for k in ("findkey", "stock_findkey"):
            if p.get(k) is not None and p.get("idx") is not None:
                keys.setdefault(int(p["idx"]), set()).add(bytes(p[k]).hex())
    rows = {}
    for idx, w in sorted(words.items()):
        if idx in old or idx in hosts:
            continue
        text = clean(w["text"])
        if not text:
            continue
        ms = w["ms"]
        if idx in (edits or {}):
            ms = _wav_ms(edits[idx]) or ms
        if impossible(ms, text):
            continue
        for key in keys.get(idx, ()):
            if re.fullmatch(r"[0-9a-f]{16}", key):
                rows.setdefault(key, (ms, text))
    return rows, sorted(old)


def _wav_ms(path):
    from ...core.transcribe import _wav_seconds
    return int((_wav_seconds(path) or 0) * 1000)


def cfg_text(rows):
    """``captions.cfg`` for *rows* (:func:`collect`)."""
    out, size = [], 0
    for key in sorted(rows)[:LINES_MAX]:
        line = "%s\t%d\t%s\n" % (key, rows[key][0], rows[key][1])
        size += len(line.encode("utf-8"))
        if size > BYTES_MAX:
            break
        out.append(line)
    return "".join(out)


def offered(mfr):
    """Whether the callouts' words can be shown on *mfr*'s picked era."""
    # parity: the runtime that draws them (pad_mode_runtime.c) runs on Spike 2 and Spike 3
    return getattr(mfr, "key", "") == "stern" and getattr(mfr, "current_era", "") in ("spike2", "spike3")


def write_font(path):
    """The caption letters as the runtime's font set: this computer's bold sans, or Pillow's own face."""
    from . import gfx_set as G
    from . import video_mode_build as VMB
    err = None
    for face in [f for f in VMB.PROMPT_FACES if os.path.isfile(f)] + [None]:
        try:
            # PAD-2410: a second set of letters for the large sizes, so they are not the small ones stretched
            G.write(path, [], fonts=[G.ttf_font(face, FONT_PX, chars=CHARS, name="captions"),
                                     G.ttf_font(face, BIG_PX, chars=CHARS, name="captions_big")])
            return
        except Exception as e:                          # noqa: BLE001 - a face Pillow cannot read: the next one
            err = e
    raise RuntimeError("the caption letters could not be made (%s)" % err)
