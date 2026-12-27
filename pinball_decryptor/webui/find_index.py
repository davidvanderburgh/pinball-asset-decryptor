"""What Find anything (Ctrl+K, PAD-2546) searches: every sound, video, picture, text line and setting of the open project,
read into memory once, and the search over it. No UI here: webui/finder.py builds it on a worker and answers the page.

The files are listed by the scans the Audio, Video and Images tabs use, with the maker's own folders and endings, so a hit
is always a row its tab has. Nothing is written and no file is hashed or probed.
"""
import collections
import csv
import heapq
import os
import re
import unicodedata

#: kind -> the tab its rows are on
TABS = {"audio": "audio", "video": "video", "image": "images", "text": "text"}
#: how many hits of one kind are listed: 3,000 pictures must not push out the one setting looked for
PER_KIND = 8

Entry = collections.namedtuple("Entry", "kind tab key label detail hay head words")

_GAP = re.compile(r"[\W_]+")


def fold(text):
    """*text* as it is compared: no capitals, no accents ("pokemon" finds "Pokémon")."""
    s = str(text or "")
    if not s.isascii():
        s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return s.casefold()


def entry(kind, tab, key, label, detail="", more=""):
    """One row. *label* is its name, *detail* the line beside it, *more* words that find it and are not shown."""
    head = fold(label)
    return Entry(kind, tab, key, label, detail, "\n".join((head, fold(detail), fold(more))), head,
                 " " + _GAP.sub(" ", head))


def _rank(e, whole, words):
    """0 the name starts with what was typed, 1 each word starts a word of the name, 2 all are in the name, 3 the rest."""
    if e.head.startswith(whole):
        return 0
    if all(" " + w in e.words for w in words):
        return 1
    return 2 if all(w in e.head for w in words) else 3


def search(entries, query, limit=PER_KIND):
    """``[{"kind", "total", "hits": [Entry]}]``, a kind with no hit left out. Every word typed has to be in the row, in any
    order; *limit* hits of each kind, the best first, and how many there are in all."""
    whole = " ".join(fold(query).split())
    words = whole.split(" ") if whole else []
    if not words:
        return []
    found = {}
    first = max(words, key=len)
    rest = [w for w in dict.fromkeys(words) if w != first]
    for e in entries:
        if first in e.hay and all(w in e.hay for w in rest):
            found.setdefault(e.kind, []).append(e)
    return [{"kind": kind, "total": len(rows), "hits": heapq.nsmallest(
        limit, rows, key=lambda e: (_rank(e, whole, words), len(e.head), e.head, str(e.key)))}
        for kind, rows in found.items()]


# ---- the rows ------------------------------------------------------------------------------------
def _file_entry(kind, rel, detail="", more=""):
    folder, _, name = rel.rpartition("/")
    return entry(kind, TABS[kind], rel, name, detail or folder, folder + "\n" + more if detail else more)


def _said(project):
    """``{rel: words}`` from callouts.csv: what each callout says, and the user's comment on it."""
    from ..core import transcribe as T
    path = os.path.join(project, T.CALLOUTS_CSV)
    if not os.path.isfile(path):
        return {}
    try:
        got = T.CalloutsFile(path)
    except (OSError, ValueError, csv.Error):
        return {}
    out = {}
    for row in got.rows:
        words = " · ".join(w for w in (got.get(row, "text"), got.get(row, T.COMMENT)) if w)
        if words:
            out[T._row_rel(got, row)] = words
    return out


def _titles(project):
    """``{rel: "title - artist"}`` from music_titles.csv (the songs that were recognized)."""
    from ..core.musicid import MUSIC_IDS_CSV
    try:
        with open(os.path.join(project, MUSIC_IDS_CSV), encoding="utf-8", newline="") as f:
            rows = list(csv.reader(f))
    except (OSError, ValueError, csv.Error):
        return {}
    if not rows:
        return {}
    heads = [h.strip().lower() for h in rows[0]]
    cols = [heads.index(h) for h in ("title", "artist") if h in heads]
    return {r[0]: " - ".join(r[c] for c in cols if c < len(r) and r[c]) for r in rows[1:] if r and r[0]}


def audio_entries(project, mfr):
    from ..core.audio_slots import scan_audio_slots
    from ..core.retheme_map import _scan
    said, titles = _said(project), _titles(project)
    out = []
    for s in _scan(scan_audio_slots, mfr, project, "audio"):
        rel = s.rel_path
        words = [w for w in (said.get(rel), titles.get(rel)) if w]
        out.append(_file_entry("audio", rel, " · ".join(words)))
    return out


def video_entries(project, mfr):
    from ..core.retheme_map import _scan
    from ..core.video_slots import scan_video_slots
    return [_file_entry("video", s.rel_path) for s in _scan(scan_video_slots, mfr, project, "video")]


def image_entries(project, mfr):
    from ..core.image_slots import scan_image_slots
    from ..core.retheme_map import _scan
    from .tabs.images import scan_image_groups
    try:
        groups = scan_image_groups(project)[0]
    except Exception:                                   # noqa: BLE001 - only extra words
        groups = {}
    out = []
    for s in _scan(scan_image_slots, mfr, project, "image"):
        group = groups.get(s.rel_path)
        out.append(_file_entry("image", s.rel_path, more=str(group[1]) if group else ""))
    return out


def text_entries(project, mfr=None):
    from ..core import asset_marks, text_manifest
    rows = [dict(r) for r in text_manifest.load(project)]
    out = []
    for r, key in zip(rows, asset_marks.text_keys(rows)):
        now = r["replacement"] if r["replacement"] != r["original"] else ""
        out.append(entry("text", "text", key, r["original"], "→ " + now if now else "", r["path"] or ""))
    return out


#: kind -> its reader, the quickest first (each kind can be found as soon as it is in)
FILES = (("text", text_entries), ("audio", audio_entries), ("video", video_entries), ("image", image_entries))


def stamp(project):
    """Changes when one of the lists the index reads was saved again (an edited line, a renamed callout)."""
    from ..core.musicid import MUSIC_IDS_CSV
    from ..core.transcribe import CALLOUTS_CSV
    out = []
    for parts in (("text", "strings.tsv"), (CALLOUTS_CSV,), (MUSIC_IDS_CSV,)):
        try:
            st = os.stat(os.path.join(project, *parts))
            out.append((st.st_mtime_ns, st.st_size))
        except OSError:
            out.append(None)
    return tuple(out)
