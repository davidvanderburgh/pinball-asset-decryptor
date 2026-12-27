"""PAD-2337: captions - each callout's words on the game's screen while it plays (Play options > Captions).

The words are the project's transcripts (``callouts.csv``, Transcribe on the Audio tab), corrected there or in the
option's own list. A Write joins them to the recordings: the game looks a recording up by an 8-byte key
(``sound_keys.tsv``, written by Extract), so ``captions.cfg`` holds one line for each key that speaks, and the runtime
(``pad_mode_runtime.c`` "captions") shows the line of the key it sees looked up, until that sound's channel is quiet.
A request is never enough: one request plays any of several recordings.

``captions.cfg``: ``<16 hex digits>\\t<ms>\\t<words>`` lines, UTF-8, sorted by key, each key once. The runtime searches
the list by halves and refuses a line out of order. ``<ms>,<t0>,<t1>...`` also says when each word is said, and the
words come up one by one (PAD-2565, :mod:`...core.word_times`); without the times the lines show whole.

A replaced sound keeps its caption only when its words are known to be the new recording's
(:mod:`...core.caption_words`). Anything else would put the old words under a new voice."""
import os
import re

from ...core.caption_words import stale
from ...core.captions import (BYTES_MAX, CFG_NAME, CHARS, LINES_MAX, NO_WORDS, WORDS_MAX, _rel, _wav_ms,  # noqa: F401
                              cfg_text, clean, impossible)

FONT_NAME = "captions.padgfx"
#: the letters' height in px, as the runtime lays its two lines out
FONT_PX = 44
#: PAD-2410: the height the large sizes are drawn from
BIG_PX = 76
NO_KEYS = ("This project was extracted before PAD kept each sound's key. Extract the card again and the captions can "
           "find their callouts.")


def _idx(name):
    from .engine import _wav_idx
    return _wav_idx(os.path.splitext(os.path.basename(name or ""))[0])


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
def impossible_words(project):
    """The sounds whose words cannot be what is said, which a Write leaves out until they are corrected."""
    return sorted(i for i, w in callouts(project).items() if impossible(w["ms"], clean(w["text"])))


def collect(project, edits=None, hosts=(), params=None, wavs=None):
    """``(rows, left_out)`` for a Write. *rows* is ``{16 hex digits: (ms, words)}``, by the keys the card's sounds have
    in the end; *left_out* the replaced sounds with words of the old recording. *edits* are the project's replaced
    sounds (``{idx: wav}``), *hosts* the sounds whose recording a mode took over (a sound of several takes is left out
    the same way: its words are all the takes' in a row, and the game plays one), *params* the finished sound table
    when this Write changed sounds (a longer recording gets a new key; the old one still counts, as the game keeps
    both). *wavs*, a dict, is given each key's recording (:func:`timed`)."""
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
                if wavs is not None:
                    wavs.setdefault(key, (edits or {}).get(idx) or os.path.join(project, *w["rel"].split("/")))
    return rows, sorted(old)


def timed(rows, wavs, log, progress=None, cancel=None):
    """*rows* (:func:`collect`) with when each word is said: ``(ms, words, times)``, the times ``[]`` where they are not
    known. Never fails a build: without the word timer the captions show whole, and a line says so (PAD-2565)."""
    from ...core import word_times as WT
    keys = [k for k in rows if wavs.get(k)]
    items = [(wavs[k], rows[k][1]) for k in keys]
    try:
        new = sum(1 for it in dict.fromkeys(items) if WT.known(*it) is None)
        if new:
            size = WT.download_size()
            log("Captions: finding when each word is said in %s callout%s%s. They are kept for the next Write."
                % ("{:,}".format(new), "" if new == 1 else "s",
                   ", after a download of %d MB" % round(size / 1e6) if size else ""), "info")
        got = WT.time_all(items, progress=progress, cancel=cancel, log=log)
    except WT.Cancelled:
        return rows
    except Exception as e:                              # noqa: BLE001 - never fails a build
        log("Captions: each comes up whole, not word by word, because the words could not be timed: %s" % e, "warning")
        return rows
    out = dict(rows)
    for k, t in zip(keys, got):
        out[k] = rows[k][:2] + (t,)
    return out


#: the runtime's own (pad_mode_runtime.c CAP_WIDE, CAP_LINES), which the preview breaks its lines by
WIDE = 1160
LINES = 24
_faces = {}


def _widths(px):
    """``({letter: width}, height)`` of the caption letters drawn at *px*, as :func:`write_font` makes them."""
    if px not in _faces:
        from PIL import ImageFont
        from . import video_mode_build as VMB
        font = None
        for face in [f for f in VMB.PROMPT_FACES if os.path.isfile(f)]:
            try:
                font = ImageFont.truetype(face, px)
                break
            except Exception:                           # noqa: BLE001 - as write_font: the next one
                continue
        font = font or ImageFont.load_default(px)
        _faces[px] = ({c: font.getlength(c) for c in CHARS}, sum(font.getmetrics()))
    return _faces[px]


def pages(text, ms, times=(), size=44, big=False):
    """What the machine shows of a caption, for the preview: ``[{"at", "lines": [[[word, at], ...], ...]}]``, two lines
    at a time, each word with the ms it comes up at (PAD-2565; the runtime's cap_wrap, cap_page and cap_step).
    *times* ``[]`` shows the lines whole."""
    words = text.split()
    if not words:
        return []
    wide, high = _widths(BIG_PX if big else FONT_PX)
    width = lambda ws: sum(wide.get(c, wide[" "]) for c in " ".join(ws)) * size / high      # noqa: E731
    lines = [[]]
    for w in words:
        if lines[-1] and width(lines[-1] + [w]) > WIDE:
            if len(lines) >= LINES:
                break
            lines.append([])
        lines[-1].append(w)
    timed_ = len(times) == len(words)
    total = len(text.encode("utf-8")) + 1
    out, n, begun = [], 0, 0
    for p in range(0, len(lines), 2):
        pair = lines[p:p + 2]
        start = times[n] if timed_ else int(ms * begun / total)
        rows = []
        for line in pair:
            rows.append([[w, times[n + i] if timed_ else start] for i, w in enumerate(line)])
            n += len(line)
            begun += len(" ".join(line).encode("utf-8")) + 1
        out.append({"at": start, "lines": rows})
    return out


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
