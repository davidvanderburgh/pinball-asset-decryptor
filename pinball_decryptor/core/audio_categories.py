"""Best-effort audio-slot categories for the Replace Audio "Type" filter.

Four buckets cover what the naming pipelines can tell apart (a tester's
"working on callouts, hide everything else"):

* ``music``    — jukebox/bank tracks: ``music_cat``-stem decodes, files the
                 transcriber isolation-tagged " - music", AcoustID-titled
                 rows from ``music_titles.csv``, and the sounds the game's DJ
                 Mixer songs play (``dj_mixer_songs.tsv``, PAD-2118).
* ``sfx``      — effects the game's own Sound Test menu names ("SE FX ...").
* ``callouts`` — speech: rows ``callouts.csv`` classified as speech, plus any
                 other user/transcript-labelled file.
* ``other``    — everything left (short unnamed effects, non-speech beds).

Everything is derived after the fact from filenames plus the two CSV
sidecars, so it works on any already-extracted folder — no re-extract needed.
Folders with no recognisable naming (other manufacturers, or a Stern extract
before any Auto-name pass) mostly classify ``other``; the GUI hides the
filter when it would be useless.
"""

import csv
import os
import re

MUSIC, SFX, CALLOUTS, OTHER = "music", "sfx", "callouts", "other"

# The Music filter can fall back to duration on top of the name/CSV
# categories: any track at least this long is music to a listener, whatever
# the game calls it.  Led Zeppelin proved the need — it has NO music banks;
# its mode songs are ordinary cat-0 sounds the Sound Test names "SE FX SEQ
# ..." (David's 1.22.0 extract: every song classified sfx, the Music filter
# showed nothing).  Same threshold the transcribe/music-ID pipelines use.
MUSIC_MIN_SECONDS = 20.0

_DUR_PREFIX_RE = re.compile(r"^(\d+)m(\d+)s(\d+) - ", re.IGNORECASE)
_DECODE_RE = re.compile(
    r"^(?P<stem>idx\d+|music_cat\d+_\d+)(?: - (?P<label>.+))?$",
    re.IGNORECASE)


def name_duration_seconds(basename):
    """Play length parsed from a Length-prefix name ("01m22s235 - ..."),
    or None.  Instant duration for prefixed extracts — no header read."""
    m = _DUR_PREFIX_RE.match(basename)
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2)) + int(m.group(3)) / 1000.0


def needs_length_fallback(categories, songs=()):
    """True when a folder's own naming can't identify music at all, so the
    Music filter has to fall back to play length (see
    :func:`effective_category`).

    One folder-wide decision, not a per-slot one.  A folder that classifies
    even one slot as music (a music bank, a "music - " label, an AcoustID
    title) can be trusted to say which tracks are music, and the length rule
    is then pure damage: it drags long effects into Music under a Type column
    that still reads "Sound FX" — a tester photographed exactly that, a 1:01
    "Cheering" SFX sitting in a Music-filtered list (2026-08-11).

    *songs* (:func:`partial_songs`) don't count: the DJ Mixer and Music ID
    know only some of a title's music, so they alone must not hide the rest.  Nor do
    tunes known by a Sound Test name ("SE GZ MX ..."), for the same reason."""
    return not any(c == MUSIC for rel, c in (categories or {}).items()
                   if rel not in songs and not re.search(
                       r" - se (?:[a-z0-9]+ )?mx\b", rel.lower()))


def effective_category(category, duration, length_fallback=True):
    """The single bucket a slot files under — what the Type COLUMN shows and
    what the Type FILTER matches, so the two can never disagree.

    Normally that is just *category*.  Only when the folder gives the filter
    nothing to work with (*length_fallback*, see :func:`needs_length_fallback`)
    does play *duration* promote a long non-speech slot to music: Led
    Zeppelin's songs are cat-0 sounds its own Sound Test calls "SE FX SEQ ...",
    and without this its Music filter is empty.  Promoted rows read "Music" in
    the Type column too — the promotion is the folder's best answer to "what
    is this", not a filter-only special case."""
    if (length_fallback and category != CALLOUTS
            and (duration or 0) >= MUSIC_MIN_SECONDS):
        return MUSIC
    return category or OTHER


def matches_filter(category, duration, type_key, length_fallback=True):
    """Does a slot with *category* and play *duration* (seconds, 0/None when
    unknown) belong under the Type filter *type_key*?  No filter = every
    slot."""
    if not type_key:
        return True
    return effective_category(category, duration, length_fallback) == type_key


def _load_callouts(assets_dir):
    """``{rel: classification}`` from callouts.csv ('' folder = root)."""
    path = os.path.join(assets_dir, "callouts.csv")
    out = {}
    try:
        with open(path, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                folder = (row.get("folder") or "").strip()
                fname = (row.get("file") or "").strip()
                kind = (row.get("classification") or "").strip().lower()
                if fname and kind:
                    rel = (folder + "/" + fname) if folder else fname
                    out[rel] = kind
    except (OSError, ValueError, KeyError, csv.Error):
        return {}
    return out


def _load_music_titles(assets_dir):
    """Relative paths music_titles.csv confidently titled (nonempty title)."""
    path = os.path.join(assets_dir, "music_titles.csv")
    out = set()
    try:
        with open(path, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                rel = (row.get("relative_path") or "").strip()
                if rel and (row.get("title") or "").strip():
                    out.add(rel)
    except (OSError, ValueError, KeyError, csv.Error):
        return set()
    return out


def classify(assets_dir, rel_paths):
    """``{rel: category}`` for every path in *rel_paths*.

    Precedence: the user's own remembered category (a right-click rename
    records the slot's bucket, so a renamed SFX stays an SFX — a tester),
    then bank/menu identity from the filename (music_cat stem, "SE FX"
    label) which beats the CSVs — a tester's pre-fix Led Zeppelin extract
    has SFX rows inside music_titles.csv, and a later user rename orphans a
    CSV row — then CSV classifications, then the label heuristics."""
    callouts = _load_callouts(assets_dir)
    titled = _load_music_titles(assets_dir)
    remembered = _load_renamed_cats(assets_dir)
    songs = mixer_songs(assets_dir, rel_paths)
    out = {}
    for rel in rel_paths:
        out[rel] = remembered.get(rel) or (
            MUSIC if rel in songs else _classify_one(rel, callouts, titled))
    return out


def mixer_songs(assets_dir, rel_paths):
    """The paths in *rel_paths* that are sounds the game's DJ Mixer songs play
    (``audio/idxNNNN...`` listed in ``dj_mixer_songs.tsv``, PAD-2118)."""
    try:
        from ..plugins.stern.dj_mixer import song_sounds
        idx = song_sounds(assets_dir)
    except Exception:                                   # noqa: BLE001
        return set()
    if not idx:
        return set()
    out = set()
    for rel in rel_paths:
        folder, _s, base = rel.replace("\\", "/").rpartition("/")
        if folder != "audio":
            continue
        m = _DECODE_RE.match(_DUR_PREFIX_RE.sub("", os.path.splitext(base)[0]))
        if m and m.group("stem").lower().startswith("idx") and \
                int(m.group("stem")[3:]) in idx:
            out.add(rel)
    return out


def partial_songs(assets_dir, rel_paths):
    """The paths in *rel_paths* known as music by a list that holds only some
    of a title's songs: the DJ Mixer's (:func:`mixer_songs`), and the ones
    Music ID recognized on a game that keeps its file names (PAD-2361).  A
    decoded sound Music ID renamed carries the title as its label and is not
    one of these."""
    out = mixer_songs(assets_dir, rel_paths)
    titled = _load_music_titles(assets_dir)
    for rel in rel_paths:
        if rel in titled:
            stem = os.path.splitext(rel.rpartition("/")[2])[0]
            if not _DECODE_RE.match(_DUR_PREFIX_RE.sub("", stem)):
                out.add(rel)
    return out


def _load_renamed_cats(assets_dir):
    """``{rel: category}`` for slots currently carrying a user-remembered
    name: the rename memory keys by factory content hash (baseline md5) and
    records the Type bucket the slot had when renamed.  Applied only while
    the on-disk label still equals the remembered one — a re-rename or an
    auto-name pass takes the file back to the derived rules.  A Type the user
    gave a sound with no name (an entry with no label, PAD-1061) holds
    whatever the file is called."""
    from . import name_memory
    cats = name_memory.load_categories()
    if not cats:
        return {}
    labels = name_memory.load()
    from .checksums import read_baseline_any
    try:
        baseline = read_baseline_any(assets_dir) or {}
    except Exception:
        return {}
    out = {}
    for rel, md5 in baseline.items():
        md5 = str(md5).lower()
        cat = cats.get(md5)
        if cat not in (MUSIC, SFX, CALLOUTS, OTHER):
            continue
        if md5 not in labels:
            out[rel] = cat
            continue
        parts = name_memory.split_decode_name(rel.rpartition("/")[2])
        if parts and parts[1] == labels.get(md5):
            out[rel] = cat
    return out


def derived(assets_dir, rel):
    """The Type *rel* gets from its name and the project's CSVs alone, as if
    the user had never picked one."""
    return _classify_one(rel, _load_callouts(assets_dir),
                         _load_music_titles(assets_dir))


#: A Sound Test name of an effect ("SE FX ...") or a tune ("SE GZ MX ..."),
#: with the game's own letters in it or not (PAD-2335).  "SE GZ VO ..." is
#: speech and goes by the rules for a name.
_CODE_NAME_RE = re.compile(r"se (?:[a-z0-9]+ )?(fx|mx)\b")


def _classify_one(rel, callouts, titled):
    base = rel.rpartition("/")[2]
    stem = os.path.splitext(base)[0]
    m = _DECODE_RE.match(_DUR_PREFIX_RE.sub("", stem))
    label = (m.group("label") or "").strip() if m else ""
    if m and m.group("stem").lower().startswith("music_cat"):
        return MUSIC
    if label:
        low = label.lower()
        coded = _CODE_NAME_RE.match(low)
        if coded:
            return SFX if coded.group(1) == "fx" else MUSIC
        if low == "music" or low.startswith("music - "):
            return MUSIC
    kind = callouts.get(rel)
    if kind == "speech":
        return CALLOUTS
    if kind == "music":
        return MUSIC
    if kind == "non-speech":
        return OTHER
    if rel in titled:
        return MUSIC
    if label:
        return CALLOUTS          # a transcript or the user's own name
    return OTHER
