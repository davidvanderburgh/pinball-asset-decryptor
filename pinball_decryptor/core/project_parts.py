"""The parts of two projects that are not pictures or scenes, compared and brought across: text, videos,
sounds and music modes, the service menu with the game's options, and modes.

Simon (2026-12-22): "we want to know what's different (compare) and selectively merge one file into
another".  :mod:`.project_compare` lists these beside its own rows, :mod:`.project_merge` brings the
ticked ones in and :mod:`.project_pack` keeps them in a file; what each part is, is all here.

* Text goes by what the game will say: the Text tab's replacement, else the words on the card.
* A video or a sound goes by the file a Write would put on the card: the tab's pick, else the
  project's own.  Merged, it becomes a pick of the open project's tab, copied into the project; one
  read off a card goes on as it is, for a Write has made it once already.
* A music mode is one row, by its name; so is each option of the game, and each custom mode.

The slots of two game versions are paired as an Update pairs them (:mod:`.mod_transfer`): a sound's
number, or a clip's place in its scene, is another one in the next version.
"""
import copy
import os
import re
import shutil
import wave

from . import mod_transfer as MT
from . import staged_changes
from . import video_sizes
from .project_layout import KINDS

#: where the files a merge brings in are kept in the project (checksums.NON_ASSET_DIRS)
from .checksums import MERGED_FILES_DIR as FILES_DIR

KEYS = ("text", "video", "audio", "service", "modes")
#: the first letter of a row's id
LETTER = {"text": "w", "video": "v", "audio": "a", "service": "m", "modes": "c"}
PART_OF = {v: k for k, v in LETTER.items()}

_VARIANT = re.compile(r"__Pad(?:Var|Thm)\d+", re.IGNORECASE)
_OTHER_VERSION = ("The two projects are not the same game version, and this names sounds or clips by their number. "
                  "Those numbers mean other ones in this project.")


def part_of(rid):
    return PART_OF.get(str(rid)[:1])


def key_of(row):
    """What a row is about, whatever number it has in the list."""
    return (part_of(row["id"]), row["kind"], str(row["key"]))


# ------------------------------------------------------------------ files
_SEEN = {}


def _stamp(path):
    st = os.stat(path)
    return os.path.normcase(path), st.st_mtime_ns, st.st_size


def same_file(a, b, sound=False):
    """Whether two files are the same clip, or the same sound (a decode can be one sample apart).  None when one
    cannot be read."""
    try:
        if os.path.normcase(a) == os.path.normcase(b):
            return True
        key = (_stamp(a), _stamp(b), sound)
    except OSError:
        return None
    if key not in _SEEN:
        if len(_SEEN) > 50000:
            _SEEN.clear()
        _SEEN[key] = MT._same_sound(a, b) if sound else not MT._files_differ(a, b) or _only_notes_differ(a, b)
    return _SEEN[key]


def _only_notes_differ(a, b):
    """Whether two pictures or clips differ in nothing but their hidden data, which a merge leaves out of the copy it
    makes (:func:`.hidden_data.clean_copy`)."""
    from . import hidden_data as HD
    kind = HD.kind_of(a)
    if not kind or kind != HD.kind_of(b):
        return False
    if kind == "picture":
        return MT._pixels_identical(a, b)
    was = HD.streams_hash(a)
    return bool(was) and was == HD.streams_hash(b) and bool(HD.found(a) or HD.found(b))


#: how alike two recordings are (correlation) to be the same one, and to be one that was only saved again
SAME_TAKE, SAVED_AGAIN = 0.95, 0.999


def heard(a, b):
    """How sound *b* differs from *a* to the ear, in words: ``""`` for not at all, a card's own packing of it
    included; None when one cannot be read."""
    got = same_file(a, b, True)
    if got is not False:
        return "" if got else None
    key = (_stamp(a), _stamp(b), "heard")
    if key not in _SEEN:
        _SEEN[key] = _heard(a, b)
    return _SEEN[key]


def _heard(a, b):
    import math
    import numpy as np

    def read(path):
        with wave.open(path, "rb") as w:
            if w.getsampwidth() != 2:
                raise wave.Error("not 16 bit")
            return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32), (w.getnchannels(), w.getframerate())

    def decode(path):
        from .original_match import SOUND_RATE, decode_sound
        got = decode_sound(path)
        if not got:
            raise wave.Error("not a sound")
        return got[0] * 32768.0, (1, SOUND_RATE)
    try:
        try:
            (x, fx), (y, fy) = read(a), read(b)
        except (EOFError, wave.Error):                   # an Ogg, an MP3: by what they play
            (x, fx), (y, fy) = decode(a), decode(b)
    except (OSError, EOFError, RuntimeError, wave.Error):
        return "Another sound"
    n = min(len(x), len(y))
    if fx != fy or not n:
        return "Another sound"
    longer = (len(y) - len(x)) / float(fx[0] * fx[1])
    x, y = x[:n], y[:n]
    ex, ey = float((x * x).sum()), float((y * y).sum())
    like = float((x * y).sum()) / math.sqrt(ex * ey) if ex and ey else float(ex == ey)
    if like < SAME_TAKE:
        return "Another sound"
    db = 10 * math.log10(ey / ex) if ex and ey else 0.0
    bits = ["%.1f s %s" % (abs(longer), "longer" if longer > 0 else "shorter")] if abs(longer) >= 0.05 else []
    bits += ["%.1f dB %s" % (abs(db), "louder" if db > 0 else "quieter")] if abs(db) >= 0.5 else []
    if bits:
        return "The same recording, %s in B" % " and ".join(bits)
    return "" if like >= SAVED_AGAIN else "The same recording, changed a little"


def _mb(path):
    try:
        n = os.path.getsize(path)
    except OSError:
        return ""
    return "%.1f MB" % (n / 1e6) if n >= 1e5 else "%d KB" % max(1, round(n / 1e3))


def _sound_words(path):
    try:
        with wave.open(path, "rb") as w:
            return "%.1f s" % (w.getnframes() / float(w.getframerate() or 1))
    except Exception:                                    # noqa: BLE001 - not a plain WAV
        pass
    from .audio_slots import detect_audio_info
    try:
        length = detect_audio_info(path).duration
    except Exception:                                    # noqa: BLE001
        length = 0
    return "%.1f s" % length if length else _mb(path)


def _clip_words(path):
    from .video import detect_video_info
    try:
        i = detect_video_info(path)
    except Exception:                                    # noqa: BLE001
        i = None
    bits = ["%d x %d" % (i.width, i.height), "%.1f s" % i.duration] if i and i.width else []
    return ", ".join(bits + [_mb(path)])


class _Side:
    """One project's settings and the files behind its slots."""

    def __init__(self, folder, as_extracted=False, maker=""):
        from .project_layout import Layout
        self.folder = os.path.normpath(str(folder))
        self.layout = Layout(self.folder, maker)
        self.side = {} if as_extracted else staged_changes.load(self.folder) or {}
        self.as_extracted = as_extracted
        self._colored = None

    def pick(self, kind, rel):
        p = (self.side.get(kind) or {}).get(rel)
        return p if isinstance(p, str) and os.path.isfile(p) else ""

    def colored_stock(self, rel):
        """Whether the game's own clip *rel* is switched on for its color profile (the Video tab's Advanced box)."""
        if self._colored is None:
            from . import colour_profile as cp
            self._colored = set(cp.stock_video_rels(self.side))
        return rel in self._colored

    def file(self, kind, rel):
        own = MT._stock_path(self.folder, rel) if self.as_extracted or kind == "video" and self.colored_stock(rel) else os.path.join(self.folder, *rel.split("/"))
        return self.pick(kind, rel) or own


class Pair:
    """Both projects, the references with them, and what pairs their slots."""

    def __init__(self, here, there, stock_here="", stock_there="", maker=""):
        from . import project_compare as PC, project_pack
        from .project_layout import of_pair
        maker = maker or of_pair(here, there)[0].maker
        self.a, self.b = _Side(here, maker=maker), _Side(there, maker=maker)
        #: whether the projects list where the card keeps each file; else a slot is the file at the same place
        self.listed = self.a.layout.listed and self.b.layout.listed
        # a reference of another version numbers its sounds another way
        self.stock = [_Side(f, True, maker) if f and PC.same_game(f, s.folder) else None
                      for f, s in ((stock_here, self.a), (stock_there, self.b))]
        self.same_version = PC.same_game(here, there) or (
            self.listed and not PC.version_of(here) and not PC.version_of(there) and MT._game_folder(here) == MT._game_folder(there))
        self.to_here = MT._model_remap(self.b.folder, self.a.folder)
        self.pack = project_pack.pairs_of(self.b.folder)   # None: a whole project
        self.sure = (self.pack or {}).get("%s %s" % (PC.game_of(self.a.folder), PC.version_of(self.a.folder)), {})

    def who(self, kind, a, b):
        """Who changed the file of a slot, by that side's own reference."""
        from . import project_compare as PC
        alike = [None if ref is None else same_file(s.file(kind, rel), ref.file(kind, _slot(ref, rel)), kind == "audio")
                 for s, ref, rel in ((self.a, self.stock[0], a), (self.b, self.stock[1], b))]
        return PC._who(*(None if x is None else not x for x in alike))


def _row(part, rows, kind, key, name, say, details, **more):
    if kind not in ("line", "clip", "sound"):            # the game's maker sets none of these
        more.setdefault("who", "there" if "Only in B" in (d["text"] for d in details[:1]) and len(details) == 1 else
                        "here" if more.get("b", True) is None else "both")
    r = {"id": "%s%d" % (LETTER[part], len(rows)), "kind": kind, "key": key, "name": name, "a": True, "b": True,
         "say": list(say), "details": [dict(d, n=1, who="") for d in details], "who": "", "no": "",
         "what": details[0]["text"] if len(details) == 1 else "%d differences" % len(details)}
    r.update(more)
    rows.append(r)
    return r


def _d(part, text):
    return {"part": part, "text": text}


# ------------------------------------------------------------------ text
def _text_rows(side):
    from . import text_manifest
    out = {}
    for r in text_manifest.load(side.folder):
        out.setdefault(r["path"], {}).setdefault(r["original"], r)
    return out


def _same_lines(mine, theirs):
    """``([(a line of *mine*, its line in *theirs*)], how many of *theirs* have none)``"""
    pairs = [(x, x) for x in mine if x in theirs]
    pairs += [p for p in MT._pair_text_lists(list(mine), list(theirs))[0] if p[0] not in theirs and p[1] not in mine]
    return pairs, len(theirs) - len(pairs)


def _shown(row, as_extracted=False):
    return (row["original"] if as_extracted else row.get("replacement") or row["original"])


def _bare(words):
    """Words without the spaces that only fill the line's old length."""
    return "\n".join(x.strip() for x in words.replace("\\n", "\n").split("\n"))


def _said(words):
    return "\u201c%s\u201d" % _bare(words).replace("\n", " / ")


def _text(pair, meter, only, label_of, fits):
    here, there = _text_rows(pair.a), _text_rows(pair.b)
    refs = [_text_rows(s) if s else None for s in pair.stock]
    rows, same, lone = [], 0, 0

    def stock_words(ref, path, mine):
        """``{original on this card: the same line on the untouched one}``"""
        if ref is None or path not in ref:
            return {}
        return {m: s for m, s in _same_lines(mine, ref[path])[0]}
    at = {pair.to_here(p): p for p in there}
    for i, (path, mine) in enumerate(here.items()):
        if i % 100 == 0:
            meter.step(i, len(here), "Comparing the text")
        other = at.get(path)
        if other is None:
            continue
        theirs = there[other]
        pairs, left = _same_lines(mine, theirs)
        lone += left if only is None else sum(p == other for p, _o in only) - sum((other, b) in only for _a, b in pairs)
        news = None
        for a, b in pairs:
            if only is not None and (other, b) not in only:
                continue
            x, y = _shown(mine[a]), _shown(theirs[b])
            if _bare(x) == _bare(y):
                same += 1
                continue
            if news is None:
                news = stock_words(refs[0], path, mine), stock_words(refs[1], other, theirs)
            sa, sb = news[0].get(a), news[1].get(b)
            from . import project_compare as PC
            who = PC._who(None if sa is None else _bare(sa) != _bare(x), None if sb is None else _bare(sb) != _bare(y))
            card, part = path.partition("#")[::2]
            scene = "scene.radium" in card
            if not scene and not pair.same_version and only is None and who not in ("here", "there", "both") and not (
                    mine[a].get("replacement") or theirs[b].get("replacement")):
                lone += 1                                # the next program's own words, and code that reads as words
                continue
            where = ((label_of(card) if label_of else "") or PC._short(card)) if scene else (
                "Game program" if pair.listed else os.path.basename(card) or "Text")
            _row("text", rows, "line", (other, b), _bare(x).replace("\n", " / ") or "(empty)", [_said(x), _said(y)],
                 [_d(where, "%s \u2192 %s" % (_said(x), _said(y)))], who=who, at=(path, a), to=y,
                 what=_said(y), where="%s%s" % (where, ", mode " + part.replace("cmode_", "").replace("_", " ") if part else ""),
                 no="" if fits is None or fits(mine[a], y.strip(" ")) else
                 "These words are too long for this project's line.")
    return {"rows": rows, "same": same, "lone": lone}


def _merge_text(pair, rows, ctx):
    from . import text_manifest
    want = {tuple(r["at"]): r["to"] for r in rows}
    lines = text_manifest.load(pair.a.folder)
    for r in lines:
        new = want.get((r["path"], r["original"]))
        if new is not None:
            new = new.strip(" ")
            r["replacement"] = "" if _bare(new) == _bare(r["original"]) else new
    text_manifest.save(pair.a.folder, lines)


def _pack_text(side, keys, files, out):
    from . import text_manifest
    paths = {p for p, _o in keys}
    rows = text_manifest.load(out)
    have = {r["path"] for r in rows}
    text_manifest.save(out, rows + [r for r in text_manifest.load(side.folder) if r["path"] in paths - have])


# ------------------------------------------------------------------ videos
def _clips(side):
    if not side.layout.listed:
        return list(side.layout.files("video"))
    root = side.folder
    listed = set(MT._video_card_paths(root).values())
    return [r for r in MT._walk_rels(root, "video") if not _VARIANT.search(r) and (not listed or r in listed)
            and os.path.splitext(r)[1].lower() not in (".txt", ".json", ".tsv")]


def _variants(side, rel):
    got = (side.side.get("video_variants") or {}).get(rel)
    return [p for p in got if isinstance(p, str) and os.path.isfile(p)] if isinstance(got, list) else []


#: what a slot of these tabs has besides its file
_VIDEO_SET = ("video_own_sound_slots", "video_sound_links", "video_asis_slots", "video_length_slots", "video_keep_size_slots", "video_full_frame_slots", "video_color_slots", "video_color_profiles",
              "video_sharpen")
_AUDIO_SET = ("audio_loop", "audio_keep", "audio_levels", "audio_eq", "grow_keep_whole", "audio_cut_rels", "audio_unused")
#: the ticks one video or sound has, by the tabs' own words (a file that is the same in both projects can still be
#: ticked another way)
_VIDEO_TICKS = (("video_asis_slots", "Always use my file as-is"), ("video_length_slots", "This clip's length"),
                ("video_own_sound_slots", "Use my clip's own sound"),
                (video_sizes.KEEP_KEY, "Keep original size"), ("video_full_frame_slots", "Full frame"),
                ("video_sharpen", "Sharpen with AI"))
_AUDIO_TICKS = (("audio_loop", "Loop"), ("audio_keep", "Full"), ("grow_keep_whole", "Keep this song whole"),
                ("audio_cut_rels", "Cut to the original's length"), ("audio_unused", "Left out of the game"))
#: a tick that is more than on or off, in the tabs' words
_TICK_WORDS = {video_sizes.KEEP_BEST: "its best size", "stock": "match the stock clip", "full": "keep the full length",
               "loop": "loop to the stock clip's length", "stretch": "speed to the stock clip's length"}
#: the ticks for every video or sound of the project.  They are listed but not merged: one would change all of (A)'s
_FOR_ALL = {"video": (("video_no_conversion", "Use my files as-is"), ("video_trim", "Trim / pad to the original clip length"),
                      ("video_best_quality", "Best quality"), ("video_own_sound", "Use my clips' own sound")),
            "audio": (("audio_trim", "Trim / pad replacements to the original slot length"),
                      ("audio_cut", "Cut to the original's length"))}
_NOT_ALL = {"video": "This setting is for every video of the project. Change it on the Video tab.",
            "audio": "This setting is for every sound of the project. Change it on the Audio tab."}


def _ticks_apart(pair, kind, a, b, ticks):
    """The *ticks* one slot has otherwise in the two projects, as details.  They count only for a file picked on the
    tab."""
    if not (pair.a.pick(kind, a) and pair.b.pick(kind, b)):
        return []

    def on(side, key, rel):
        v = side.side.get(key)
        if key == video_sizes.KEEP_KEY:
            v = video_sizes.saved_keep(video_sizes.own_keeps(v, [rel]).get(rel))
        else:
            v = v.get(rel) if isinstance(v, dict) else rel in v if isinstance(v, list) else None
        return v or False

    def say(v):
        return _TICK_WORDS.get(v, v) if isinstance(v, str) else ("on" if v else "off") if isinstance(v, bool) else "%s s" % v
    return [_d("Setting", "%s: %s in A, %s in B" % (name, say(x), say(y))) for key, name in ticks
            for x, y in [(on(pair.a, key, a), on(pair.b, key, b))] if x != y]


def _for_all_rows(pair, part, rows):
    """Adds a row for each tick for every slot that differs."""
    for key, name in _FOR_ALL[part]:
        x, y = (bool(s.side.get(key)) for s in (pair.a, pair.b))
        if x != y:
            say = ["On" if v else "Off" for v in (x, y)]
            _row(part, rows, "all", key, "For every %s: %s" % ("video" if part == "video" else "sound", name), say,
                 [_d(name, "%s in A, %s in B" % (say[0].lower(), say[1].lower()))], no=_NOT_ALL[part])


def _match_clips(pair, only):
    """``{(B)'s clip: (A)'s}``"""
    mine, theirs = _clips(pair.a), _clips(pair.b)
    if only is not None:
        theirs = [r for r in theirs if r in only]
    if not pair.listed:
        names = set(mine)
        return {r: r if r in names else None for r in theirs}, mine
    if pair.same_version:
        cards = MT._video_card_paths(pair.b.folder)
        ours, at = MT._video_card_paths(pair.a.folder), {r: c for c, r in cards.items()}
        names = set(mine)
        return {r: ours.get(at.get(r)) or (r if r in names else None) for r in theirs}, mine
    if pair.pack is not None:                            # too few videos to go by: only what was known when it was saved
        sure = pair.sure.get("video") or {}
        return {r: sure.get(r) if sure.get(r) in mine else None for r in theirs}, mine
    got = MT._pair_videos(pair.b.folder, pair.a.folder, theirs, pair.to_here)
    return {r: (got.get(r) or {}).get("rel") for r in theirs}, mine


def _video(pair, meter, only, label_of, fits):
    match, mine = _match_clips(pair, only)
    rows, todo = [], []
    items = sorted(match.items(), key=lambda x: MT._natural(x[0]))

    def look(item):
        b, a = item
        if not a:
            return None
        fa, fb = pair.a.file("video", a), pair.b.file("video", b)
        va, vb = _variants(pair.a, a), _variants(pair.b, b)
        clip = same_file(fa, fb)
        extra = len(va) == len(vb) and all(same_file(x, y) for x, y in zip(va, vb))
        col = [_color(s, "video", r) for s, r in ((pair.a, a), (pair.b, b))]
        return clip, extra, col, fa, fb, va, vb, _ticks_apart(pair, "video", a, b, _VIDEO_TICKS)
    got = meter.map(look, items, "Comparing the videos")
    same = lone = 0
    for (b, a), g in zip(items, got):
        if g is None and pair.pack is not None and not pair.same_version:
            lone += 1
        elif g is None:
            todo.append((None, b, None))
        elif g[0] and g[1] and g[2][0] == g[2][1] and not g[7]:
            same += 1
        else:
            todo.append((a, b, g))
    taken = set(match.values())
    if only is None:
        todo += [(a, None, None) for a in mine if a not in taken]
    says = meter.map(lambda t: ("" if t[0] is None else _clip_words(pair.a.file("video", t[0])),
                                "" if t[1] is None else _clip_words(pair.b.file("video", t[1]))), todo, "Reading the videos")
    for (a, b, g), say in zip(todo, says):
        name = os.path.basename(a or b)
        if g is None:
            _row("video", rows, "clip", b or a, name, [say[0] or "Not in this project", say[1] or "Not in this project"],
                 [_d("The video", "Only in A" if a else "Only in B")], a=a, b=b,
                 no="" if a else "Only in B: this project has no place for this video.",
                 files=[pair.a.file("video", a) if a else "", pair.b.file("video", b) if b else ""])
            continue
        clip, extra, col, fa, fb, va, vb, ticks = g
        d = [] if clip else [_d("The video", "Another video" if clip is False else "It could not be read")]
        if not extra:
            d.append(_d("Random clips", "%d in A, %d in B" % (len(va), len(vb)) if len(va) != len(vb) else "Other clips"))
        if col[0] != col[1]:
            d.append(_d("Colors", "Another color profile"))
        d += ticks
        who = pair.who("video", a, b)
        _row("video", rows, "clip", b, name, say, d, a=a, b=b, who=who, files=[fa, fb])
    if only is None:
        _for_all_rows(pair, "video", rows)
    return {"rows": rows, "same": same, "lone": lone, "match": match}


def _slot(ref, rel):
    """The untouched project's file for a slot: its name can carry another title."""
    if not ref.layout.listed or os.path.isfile(os.path.join(ref.folder, *rel.split("/"))) or not rel.startswith("audio/"):
        return rel
    if not hasattr(ref, "by_key"):
        ref.by_key = MT._audio_by_slot_key(ref.folder)
    return ref.by_key.get(MT.audio_slot_key(os.path.basename(rel)), rel)


def _color(side, kind, rel):
    """The color profile a Write still puts on a clip, None for none: a pick by its own switch, else by the one for every
    video, and a clip of the game's by its own alone."""
    from ..plugins.stern import scene_share
    if side.pick(kind, rel):
        own = (side.side.get(kind + "_color_slots") or {}).get(rel)
        on = own if own is not None else side.side.get("color_all_%ss" % kind)
    else:
        on = side.colored_stock(rel)
    return scene_share._profile_raw(side.side, rel, kind + "s") if on else None


def _merge_video(pair, rows, ctx):
    data = ctx.data
    for r in rows:
        if r["kind"] != "clip":
            continue
        a, b = r["a"], r["b"]
        _pick(ctx, "video", a, b, _VIDEO_SET)
        color = _color(pair.b, "video", b)               # said for this clip: (A)'s own profile and switch can differ
        if color is not None or data.get("color_all_videos") or not pair.b.pick("video", b):
            data.setdefault("video_color_slots", {})[a] = color is not None
        if color is not None:
            data.setdefault("video_color_profiles", {})[a] = copy.deepcopy(color)
        elif not pair.b.pick("video", b):                # off a card: a Write made it once already
            data.setdefault("video_asis_slots", {})[a] = True
        clips = [ctx.bring(p) for p in _variants(pair.b, b)]
        if clips:
            data.setdefault("video_variants", {})[a] = clips
        elif isinstance(data.get("video_variants"), dict):
            data["video_variants"].pop(a, None)


def _pick(ctx, kind, a, b, keys):
    """(B)'s file of slot *b* as (A)'s pick of slot *a*, with what (B) set on it."""
    data, theirs = ctx.data, ctx.pair.b.side
    data.setdefault(kind, {})[a] = ctx.bring(ctx.pair.b.file(kind, b))
    picked = bool(ctx.pair.b.pick(kind, b))
    for k in keys:
        src, dst = theirs.get(k), data.get(k)
        if k == video_sizes.KEEP_KEY:                    # (B)'s tick for every clip comes along, (A)'s doesn't take over
            src = video_sizes.own_keeps(src, [b])
            if not src and isinstance(dst, dict) and dst.get(video_sizes.KEEP_ALL):
                src = {b: False}
        has = picked and isinstance(src, (dict, list)) and b in src
        if isinstance(src if has else dst, list):
            dst = [x for x in dst or () if x != a] + ([a] if has else [])
            if dst or k in data:
                data[k] = dst
        elif has:
            data.setdefault(k, {})[a] = copy.deepcopy(src[b])
        elif isinstance(dst, dict):
            dst.pop(a, None)
    names = data.get("replacement_names")
    if isinstance(names, dict):
        names.pop(a, None)


def _pack_video(side, keys, files, out):
    from . import project_pack
    keep = {}
    for rel in keys:
        files.add(os.path.join(side.folder, *rel.split("/")))
        files.add(side.file("video", rel))
        for p in _variants(side, rel):
            files.add(p)
    for k in ("video", "video_variants") + _VIDEO_SET:
        v = side.side.get(k)
        if k == video_sizes.KEEP_KEY:
            v = video_sizes.own_keeps(v, keys)
        keep[k] = project_pack.for_slots(v, set(keys), files)
    if any(_color(side, "video", r) is not None for r in keys) and side.side.get("asset_color_profile"):
        keep["asset_color_profile"] = side.side["asset_color_profile"]
    for k in ("color_all_videos", "video_color_stock"):
        if side.side.get(k):
            keep[k] = True
    return keep


# ------------------------------------------------------------------ sounds and music modes
def _sounds(side):
    """``{slot key: rel}`` of every sound, those only the music modes name too (a pack has no files of them)."""
    in_modes = (staged_changes.sound_modes_of(side.side) or {}).get("slots") or {}
    if not side.layout.listed:                           # two folders can hold sounds of one name
        return {rel: rel for rel in list(side.layout.files("audio")) + list(in_modes)}
    out = MT._audio_by_slot_key(side.folder)
    for rel in in_modes:
        out.setdefault(MT.audio_slot_key(os.path.basename(rel)), rel)
    return out


def _match_sounds(pair):
    """``{(B)'s sound: (A)'s}`` for every sound that has a sure partner."""
    mine, theirs = _sounds(pair.a), _sounds(pair.b)
    if pair.same_version or not pair.listed:
        return {rel: mine[k] for k, rel in theirs.items() if k in mine}
    if pair.pack is not None:
        sure = {rel: MT.audio_slot_key(os.path.basename(a)) for rel, a in (pair.sure.get("audio") or {}).items()}
        return {rel: mine[sure[rel]] for rel in theirs.values() if sure.get(rel) in mine}
    out = {rel: mine[k] for k, rel in theirs.items() if k in mine and k[0] != "idx"}
    asked = MT.request_sound_pairs(pair.b.folder, pair.a.folder)
    if asked:
        out.update({theirs["idx", b]: mine["idx", a] for b, a in asked.items()
                    if ("idx", b) in theirs and ("idx", a) in mine})
    rest = {rel: 0 for k, rel in theirs.items() if rel not in out and k[0] == "idx"}
    taken = set(out.values())
    for rel, g in MT._pair_audio(pair.b.folder, pair.a.folder, rest).items():
        if g["how"] in ("matched", "remapped") and g["tgt_rel"] not in taken:
            out[rel] = g["tgt_rel"]
            taken.add(g["tgt_rel"])
    return out


def _turns_of(rec, rel):
    """The files a slot plays in turn, with their loudness and EQ."""
    files = (rec or {}).get("slots", {}).get(rel) or {}
    keys = sorted((k for k in files if re.match(r"^t\d+$", k)), key=lambda k: int(k[1:]))
    return [_music_file(rec, rel, k) for k in keys]


def _music_file(rec, rel, key):
    return (rec["slots"][rel][key], ((rec.get("levels") or {}).get(rel) or {}).get(key) or 0,
            ((rec.get("eqs") or {}).get(rel) or {}).get(key) or {})


def _of_mode(rec, rel, m):
    """``{"": the slot's file in music mode m, "t2": ... the ones in turn}``"""
    out = {}
    for k in (rec or {}).get("slots", {}).get(rel) or {}:
        if k == str(m):
            out[""] = _music_file(rec, rel, k)
        elif re.match(r"^m%dt\d+$" % m, k):
            out[k[len(str(m)) + 1:]] = _music_file(rec, rel, k)
    return out


def _alike(x, y):
    """Whether two lists of files, each with its loudness and EQ, play the same."""
    return set(x) == set(y) and all(heard(x[k][0], y[k][0]) == "" and x[k][1:] == y[k][1:] for k in x)


def _mode_names(rec):
    """``{number: name}`` of the music modes 2 and up a record has files for."""
    rec = rec or {}
    used = {int(re.match(r"^m?(\d+)", k).group(1)) for files in (rec.get("slots") or {}).values()
            for k in files if re.match(r"^m?\d+", k)}
    names = rec.get("names") or []
    return {m: (names[m - 1].strip() if m <= len(names) and str(names[m - 1] or "").strip() else "Music mode %d" % m)
            for m in sorted(used | {i for i, n in enumerate(names, 1) if i > 1 and str(n or "").strip()}) if m > 1}


def _title(rel):
    return re.sub(r"\.(wav|ogg|mp3|flac|m4a|aac|opus)$", "", os.path.basename(rel), flags=re.IGNORECASE)


def _audio(pair, meter, only, label_of, fits):
    match = _match_sounds(pair)
    keyed = {MT.audio_slot_key(os.path.basename(b)): a for b, a in match.items()} if pair.listed else {}

    def partner(rel):
        return match.get(rel) or keyed.get(MT.audio_slot_key(os.path.basename(rel)))
    recs = [staged_changes.sound_modes_of(s.side) for s in (pair.a, pair.b)]
    items = [(b, a) for b, a in sorted(match.items(), key=lambda x: MT._natural(x[1]))
             if only is None or ("sound", b) in only]

    def look(item):
        b, a = item
        fa, fb = pair.a.file("audio", a), pair.b.file("audio", b)
        turns = [_turns_of(recs[0], a), _turns_of(recs[1], b)]
        sets = [{k: _setting(s, k, r) for k in ("audio_levels", "audio_eq")} if s.pick("audio", r) else {}
                for s, r in ((pair.a, a), (pair.b, b))]
        return heard(fa, fb), _alike(*(dict(enumerate(t)) for t in turns)), turns, sets, fa, fb, _ticks_apart(
            pair, "audio", a, b, _AUDIO_TICKS)
    rows, same = [], 0
    for (b, a), (unlike, turned, turns, sets, fa, fb, ticks) in zip(items, meter.map(look, items, "Comparing the sounds")):
        level = [s.get("audio_levels") or 0 for s in sets]
        eq = [s.get("audio_eq") or {} for s in sets]
        if unlike == "" and turned and level[0] == level[1] and eq[0] == eq[1] and not ticks:
            same += 1
            continue
        d = [] if unlike == "" else [_d("The sound", unlike or "It could not be read")]
        if not turned:
            d.append(_d("Sounds in turn", "%d in A, %d in B" % (len(turns[0]), len(turns[1])) if len(turns[0]) != len(turns[1])
                        else "Other sounds"))
        if level[0] != level[1]:
            d.append(_d("Loudness", "%+d dB in A, %+d dB in B" % tuple(level)))
        if eq[0] != eq[1]:
            d.append(_d("EQ", "Another EQ"))
        d += ticks
        who = pair.who("audio", a, b)
        _row("audio", rows, "sound", b, _title(a), [_sound_words(fa), _sound_words(fb)], d, a=a, b=b, who=who, files=[fa, fb])
    a_names, b_names = _mode_names(recs[0]), _mode_names(recs[1])
    by_name = {n.lower(): m for m, n in a_names.items()}
    for m, name in b_names.items():
        if only is not None and ("music", str(m)) not in only:
            continue
        twin = by_name.get(name.lower())
        d, plan, lost = [], {}, []
        for rel in sorted((recs[1] or {}).get("slots") or {}, key=MT._natural):
            got = _of_mode(recs[1], rel, m)
            if not got:
                continue
            to = partner(rel)
            if not to:
                lost.append(_title(rel))
                continue
            plan[to] = rel
            was = _of_mode(recs[0], to, twin) if twin else {}
            if not _alike(was, got):
                off = heard(was[""][0], got[""][0]) if set(was) == set(got) == {""} else "Other files"
                d.append(_d(_title(to), "Only in B" if not was else off or (
                    "It could not be read" if off is None else "Another loudness or EQ")))
        if twin:
            d += [_d(_title(rel), "Only in A") for rel in sorted((recs[0] or {}).get("slots") or {}, key=MT._natural)
                  if rel not in plan and _of_mode(recs[0], rel, twin)]
        elif not d:
            d.append(_d("The music mode", "Only in B"))
        if not d:
            same += 1
            continue
        count = "%d sound%s"
        n = len(plan)
        na = sum(bool(_of_mode(recs[0], rel, twin)) for rel in (recs[0] or {}).get("slots") or {}) if twin else 0
        _row("audio", rows, "music", str(m), "Music mode: %s" % name,
             [count % (na, "" if na == 1 else "s") if twin else "Not in this project", count % (n, "" if n == 1 else "s")], d,
             plan=plan, twin=twin or 0, title=name, lost=lost,
             what="Only in B" if not twin else "%d sound%s" % (len(d), " differs" if len(d) == 1 else "s differ"))
    if only is None:
        b_low = {n.lower() for n in b_names.values()}
        for m, name in a_names.items():
            if name.lower() not in b_low:
                _row("audio", rows, "music", "a%d" % m, "Music mode: %s" % name, ["In this project", "Not in this project"],
                     [_d("The music mode", "Only in A")], b=None)
    for key, name in (("attract", "Flipper button sounds in attract"), ("shots", "Sounds on the shots of the game's modes")):
        if only is not None and (key, key) not in only:
            continue
        x, y = ((r or {}).get(key) or [] for r in recs)

        def bare(v):
            return [f for f in v] if key == "attract" else [f["file"] for f in v]

        def rest(v):
            return [] if key == "attract" else [{k: q for k, q in f.items() if k != "file"} for f in v]
        if len(x) == len(y) and all(heard(p, q) == "" for p, q in zip(bare(x), bare(y))) and rest(x) == rest(y):
            same += bool(x)
            continue
        _row("audio", rows, key, key, name, ["%d sounds" % len(x), "%d sounds" % len(y)],
             [_d(name, "%d in A, %d in B" % (len(x), len(y)) if len(x) != len(y) else "Other sounds")], b=bool(y) or None)
    if only is None:
        _for_all_rows(pair, "audio", rows)
    lone = len(_sounds(pair.b)) - len(match) if only is None else sum(kind == "sound" and not partner(rel) for kind, rel in only)
    return {"rows": rows, "same": same, "lone": lone, "match": match}


def _setting(side, key, rel):
    v = side.side.get(key)
    return v.get(rel) if isinstance(v, dict) else None


def _merge_audio(pair, rows, ctx):
    from ..plugins.stern import sound_modes as SM
    data, left = ctx.data, {}
    here = staged_changes.sound_modes_of(data) or {"names": [], "slots": {}, "levels": {}}
    there = staged_changes.sound_modes_of(pair.b.side) or {"names": [], "slots": {}, "levels": {}}
    here, touched, cards = copy.deepcopy(here), False, {}
    names = list(here.get("names") or [])

    def put(rel_a, key_a, rel_b, key_b):
        path, level, eq = _music_file(there, rel_b, key_b)
        here["slots"].setdefault(rel_a, {})[key_a] = new = ctx.bring(path)
        for part, v in (("levels", level), ("eqs", eq)):
            at = here.setdefault(part, {}).setdefault(rel_a, {})
            at.pop(key_a, None)
            if v:
                at[key_a] = copy.deepcopy(v)
        if SM.card_file_as_is(pair.b.folder, path, level, eq):
            cards.setdefault(new, set()).add(level)

    def clear(rel, pat):
        for part in ("slots", "levels", "eqs"):
            at = (here.get(part) or {}).get(rel) or {}
            for k in [k for k in at if re.match(pat, k)]:
                del at[k]

    def flag(rec_key, rel_a, rel_b, m_a=None, m_b=None):
        """Whether the files in turn play at random."""
        if m_a is None:
            on = rel_b in (there.get(rec_key) or ())
            here[rec_key] = [r for r in here.get(rec_key) or () if r != rel_a] + ([rel_a] if on else [])
        else:
            on = str(m_b) in ((there.get(rec_key) or {}).get(rel_b) or ())
            at = here.setdefault(rec_key, {})
            at[rel_a] = [m for m in at.get(rel_a) or () if m != str(m_a)] + ([str(m_a)] if on else [])
    for r in rows:
        if r["kind"] == "sound":
            a, b = r["a"], r["b"]
            _pick(ctx, "audio", a, b, _AUDIO_SET)
            if pair.listed:
                own = ctx.own_sounds()
                own.pop(a, None)
                if not pair.b.pick("audio", b):          # as its card plays it: no second loudness match
                    own[a] = SM._md5_of(data["audio"][a])
            turns = [k for k in there["slots"].get(b) or {} if re.match(r"^t\d+$", k)]
            if turns or any(re.match(r"^t\d+$", k) for k in here["slots"].get(a) or {}):
                touched = True
                clear(a, r"^t\d+$")
                for k in turns:
                    put(a, k, b, k)
                flag("random", a, b)
        elif r["kind"] == "music":
            m, to = int(r["key"]), r["twin"]
            if not to:
                used = set(_mode_names(dict(here, names=names)))
                to = next((n for n in range(2, SM.MAX_MODES + 1) if n not in used), 0)
                if not to:
                    left[r["id"]] = ["This project has all %d music modes in use." % SM.MAX_MODES]
                    continue
            touched = True
            while len(names) < to:
                names.append("Standard" if not names else "")
            names[to - 1] = r["title"]
            here["names"] = names
            for rel in list(here["slots"]):
                clear(rel, r"^(%d|m%dt\d+)$" % (to, to))
            for a, b in r["plan"].items():
                for k in list(there["slots"][b]):
                    if k == str(m):
                        put(a, str(to), b, k)
                    elif k.startswith("m%dt" % m):
                        put(a, "m%dt%s" % (to, k.partition("t")[2]), b, k)
                flag("mode_random", a, b, to, m)
            if r["lost"]:
                left[r["id"]] = ["No partner in this project for: %s" % ", ".join(r["lost"])]
        elif r["kind"] in ("attract", "shots"):
            touched = True
            for k in ("attract_gap", "attract_eqs") if r["kind"] == "attract" else ():
                here.pop(k, None)
                if there.get(k):
                    here[k] = copy.deepcopy(there[k])
            got = there.get(r["kind"]) or []
            here[r["kind"]] = [ctx.bring(f) for f in got] if r["kind"] == "attract" else [
                dict(copy.deepcopy(f), file=ctx.bring(f["file"])) for f in got]
    if touched:
        here["slots"] = {rel: v for rel, v in here["slots"].items() if v}
        fresh = {}
        staged_changes.merge_sound_modes(fresh, here)
        if fresh.get(staged_changes.SOUND_MODES_KEY):
            data[staged_changes.SOUND_MODES_KEY] = fresh[staged_changes.SOUND_MODES_KEY]
        ctx.after.append(lambda: SM.remember_card_files(pair.a.folder, cards))
    return left


def _pack_audio(side, keys, files, out):
    from . import project_pack
    from ..plugins.stern import sound_modes as SM
    rels = {k for kind, k in keys if kind == "sound"}
    for rel in rels:
        files.add(os.path.join(side.folder, *rel.split("/")))
        files.add(side.file("audio", rel))
    for name in (MT.REQUESTS_TSV, "sound_keys.tsv", "sound_test_names.csv"):    # what pairs them with another version
        files.add(os.path.join(side.folder, name))
    keep = {k: project_pack.for_slots(side.side.get(k), rels, files) for k in ("audio",) + _AUDIO_SET}
    rec = staged_changes.sound_modes_of(side.side)
    if rec:
        rec, modes = copy.deepcopy(rec), {k for kind, k in keys if kind == "music"}
        for rel in list(rec["slots"]):
            rec["slots"][rel] = {k: f for k, f in rec["slots"][rel].items() if (
                rel in rels and re.match(r"^t\d+$", k)) or (re.match(r"^m?(\d+)", k) or [0, ""])[1] in modes}
        rec["slots"] = {rel: v for rel, v in rec["slots"].items() if v}
        rec["names"] = [n if str(i) in modes or i == 1 else "" for i, n in enumerate(rec.get("names") or [], 1)]
        for k in ("attract", "shots"):
            if (k, k) not in keys:
                rec.pop(k, None)
        used = [f for v in rec["slots"].values() for f in v.values()] + list(rec.get("attract") or []) + [
            f["file"] for f in rec.get("shots") or []]
        cards = SM.card_files(side.folder)
        own = {}
        for f in used:
            files.add(f)
            got = cards.get(SM._card_key(side.folder, f))
            if got and files.token(f):
                own[files.token(f)[len(project_pack.TOKEN):]] = got
        fresh = {}
        staged_changes.merge_sound_modes(fresh, rec)
        keep[staged_changes.SOUND_MODES_KEY] = project_pack.tokens(fresh.get(staged_changes.SOUND_MODES_KEY), files)
        if own:
            project_pack._json(os.path.join(out, SM.CARD_FILES), own)
    return keep


# ------------------------------------------------------------------ the service menu and the game's options
LAYOUT = "service_menu"
GAME_MODES = "stock_modes"
#: the project's options -> what the app calls them
OPTIONS = {
    "coop_play": "Co-op and team play", "handicap": "Handicap", "difficulty": "Difficulty", "colour_blind": "Color blind", "lamp_colours": "Lamp colors",
    "spoken_scores": "Spoken scores", "captions": "Captions", "prolonged_comp": "Prolonged competition",
    "game_history": "Game history", "boot_show": "Boot menu", "boot_timer": "Boot menu timer",
    "boot_flip": "Boot menu flipper", "editions": "Editions", "audio_profiles": "Audio profiles",
    "picture_settings": "Picture settings", "attract_items": "Attract screens", "online_coop": "Online co-op",
    "score_feed": "Score feed", "speaker": "Speaker", "room_lights": "Room lights", "duel": "Duel name", "idle_pause": "Idle pause", "saved_ask": "Ask about saved progress", "mode_records": "Mode records",
    "cab_shows": "Cabinet light shows", "settings": "Default settings", "high_scores": "Default high scores",
    "setting_ranges": "Setting ranges", "menu_expose_through": "Settings shown to the operator",
    "score_colors": "Score colors", "mode_select": "Practice Mode", "practice_save": "Practice ball save",
    "practice_idle": "Practice auto quit", "battle": "Split Flipper Battle", "battle_idle": "Split Flipper Battle auto quit",
    "insider": "Insider Connected", "own_clips": "Added clips", "start_menu": "Start menu settings",
    "practice_menu": "Start menu layout", "flipper_techniques": "Flipper Techniques",
    "quiet_hours": "Quiet hours", "play_times": "Play times", "caption_look": "Caption look",
    "color_profile": "Whole-screen color profile", "jukebox": "Jukebox",
    "jukebox_music": "Songs the jukebox plays in place of", "coin_door": "Coin door fitted",
    "final_wizard": "The final wizard does not end the game", "topper": "Topper treated as installed",
    "pokemon_pools": "Pok\u00e9mon encounters"}
#: Simon (2026-12-28, "double check we can compare all assets"): options no Standard card carries for its next owner, as they
#: are in its files already, which a project beside this one still has as settings
_IN_THE_FILES = ("color_profile", "jukebox", "jukebox_music", "play_times", "coin_door", "final_wizard", "topper",
                 "pokemon_pools")
#: what of an option is its owner's alone, and what the row says of it
_PRIVATE = {"play_times": (("pin",), "The PIN is not shown or merged. Set it on the Service menu tab.")}
#: every other project setting, and why it has no row: tests/test_project_parts.py fails on one that is in no list
NOT_COMPARED = {
    "video_own_sound_done": "the Video tab's record of the clip sounds it put on the Audio tab, which are compared there",
    **dict.fromkeys(("extras", "wifi_qr", "room_lights", "mode_boards"), "private: this owner's network and servers"),
    **dict.fromkeys(("project_on_card", "project_on_card_coop", "project_on_card_battle"),
                    "the Write's own choice of what goes on the card"),
    **dict.fromkeys(("transfers", "modes_let_go", "score_colors_written", "card_modes_restored", "replacement_names",
                     "totan_remake"), "a record PAD keeps for itself"),
    "image_group_tags": "how the Images tab groups the pictures",
    "color_locked_switches": "switches that count for nothing while they are locked"}
#: options that hold sound or clip numbers, which another game version gives to other ones
_NUMBERED = ("audio_profiles", "own_clips")
_NUMBER = re.compile(r"^(audio|video|images)/[^/]")
#: the project folders an option keeps its files in
_FOLDERS = {"coop_play": ("coop",), "battle": ("battle",), "cab_shows": ("cab_rec",),
            "score_feed": ("score_feed",)}


def _options():
    """The options that can be compared: those a card carries for its next owner, so nothing private."""
    from .project_bundle import SETTINGS_CARRY
    return [LAYOUT] + sorted((k for k in SETTINGS_CARRY.union(_IN_THE_FILES)
                              if k not in (LAYOUT, GAME_MODES, "scene_variants", "score_colors_written")),
                             key=lambda k: _option_name(k).lower())


def _option_name(key):
    return "Service menu layout" if key == LAYOUT else "Changes to the game's own modes" if key == GAME_MODES else \
        OPTIONS.get(key) or key.replace("_", " ").capitalize()


def _own_keys(key):
    """What of the option *key* is this owner's alone: the links to a server, a PIN."""
    from .project_bundle import CONNECTION_KEYS, CONNECTION_RECORDS
    return CONNECTION_KEYS if key in CONNECTION_RECORDS else _PRIVATE.get(key, ((),))[0]


def _value(side, key):
    """An option without what is this owner's alone."""
    v = side.side.get(key)
    if isinstance(v, dict) and _own_keys(key):
        v = {k: x for k, x in v.items() if k not in _own_keys(key)}
    return None if v in ({}, [], "") else v


def _hidden(rel):
    """Whether a part of *rel* starts with a dot: the project's own records and ``.git``, or a way out of it."""
    return any(p.startswith(".") for p in re.split(r"[\\/]", rel))


def _own_path(folder, text):
    """The project file a setting's *text* names, in full or by its name in the project, or ``""``."""
    if not text or len(text) > 400 or "\n" in text:
        return ""
    if os.path.isabs(text):
        return text if os.path.isfile(text) else ""
    if _NUMBER.match(text) or "/" not in text or _hidden(text) or ":" in text:
        return ""
    path = os.path.join(folder, *text.split("/"))
    return path if os.path.isfile(path) else ""


def _changes(x, y, fx, fy, words, out, most=60):
    """What differs between two settings, as ``{part, text}`` lines."""
    if len(out) >= most:
        return
    if isinstance(x, dict) and isinstance(y, dict):
        for k in list(x) + [k for k in y if k not in x]:
            _changes(x.get(k), y.get(k), fx, fy, words + [str(k).replace("_", " ")], out, most)
        return
    if isinstance(x, list) and isinstance(y, list) and len(x) == len(y):
        for i, (p, q) in enumerate(zip(x, y), 1):
            named = next((str(v[k]) for v in (q, p) if isinstance(v, dict) for k in ("name", "title") if v.get(k)), "")
            _changes(p, q, fx, fy, words + [named or str(i)], out, most)
        return
    if isinstance(x, str) and isinstance(y, str):
        p, q = _own_path(fx, x), _own_path(fy, y)
        if p and q:
            if not same_file(p, q):
                out.append(_d(" > ".join(words) or "The setting", "Another file: %s" % os.path.basename(q)))
            return
    if x != y:
        out.append(_d(" > ".join(words) or "The setting", "%s in A, %s in B" % (_plain(x), _plain(y))))


def _plain(v):
    if v is None or v in ("", {}, []):
        return "nothing"
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, list) and all(isinstance(x, (str, int, float)) for x in v):
        text = ", ".join(str(x).replace("_", " ") for x in v)
    elif isinstance(v, (dict, list)):
        return "%d %s" % (len(v), "entry" if len(v) == 1 else "entries")
    else:
        text = os.path.basename(v) if isinstance(v, str) and os.path.isabs(v) else str(v)
    return text if len(text) <= 90 else text[:87] + "\u2026"


def _files_in(folder, key):
    out = {}
    for top in _FOLDERS.get(key, ()):
        for d, _s, fs in os.walk(os.path.join(folder, top)):
            for f in fs:
                p = os.path.join(d, f)
                rel = os.path.relpath(p, folder).replace("\\", "/")
                if not _hidden(rel):
                    out[rel] = p
    return out


def _option_row(pair, part, rows, key, only):
    """1 when the option is the same, 0 when it is a row, None when neither has it."""
    if only is not None and key not in only:
        return None
    x, y = _value(pair.a, key), _value(pair.b, key)
    if x is None and y is None:
        return None
    d = []
    _changes(x, y, pair.a.folder, pair.b.folder, [], d)
    if y is not None and _value(pair.b, key) is not None:
        mine, theirs = _files_in(pair.a.folder, key), _files_in(pair.b.folder, key)
        said = {os.path.basename(t) for t in _strings(y)}
        d += [_d(rel, "Another file" if rel in mine else "Only in B") for rel, p in sorted(theirs.items())
              if os.path.basename(rel) not in said and not (rel in mine and same_file(mine[rel], p))]
    if not d:
        return 1
    blocked = _OTHER_VERSION if not pair.same_version and (key in _NUMBERED or any(
        _NUMBER.match(t) for t in _strings(y))) else ""
    say = ["Not set in this project" if v is None else _state(v) for v in (x, y)]
    if x is None or y is None:
        d = [_d(_option_name(key), "Only in B" if x is None else "Only in A")]
    _row(part, rows, "option", key, _option_name(key), say, d, b=True if y is not None else None, no=blocked,
         where=_PRIVATE.get(key, ("", ""))[1])
    return 0


def _state(v):
    if isinstance(v, dict) and isinstance(v.get("on"), bool):
        return "On" if v["on"] else "Off"
    return "Set"


def _strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, (dict, list)):
        for x in ([*v, *v.values()] if isinstance(v, dict) else v):
            yield from _strings(x)


def _service(pair, meter, only, label_of, fits):
    meter.step(0, 1, "Comparing the service menu and options")
    rows, same = [], 0
    for key in _options():
        same += _option_row(pair, "service", rows, key, only) or 0
    return {"rows": rows, "same": same}


def _merge_options(pair, rows, ctx):
    for r in rows:
        if r["kind"] != "option":
            continue
        key = r["key"]
        new = copy.deepcopy(_value(pair.b, key))
        was = ctx.data.get(key)
        if isinstance(new, dict) and isinstance(was, dict):      # this owner's own server and PIN stay
            new.update({k: v for k, v in was.items() if k in _own_keys(key)})
        for rel, path in _files_in(pair.b.folder, key).items():
            ctx.place(path, rel)
        ctx.data[key] = ctx.files_of(new)


def _merge_service(pair, rows, ctx):
    _merge_options(pair, rows, ctx)


def _pack_options(side, keys, files, out):
    from . import project_pack
    keep = {}
    for key in keys:
        v = _value(side, key)
        for t in _strings(v):
            p = _own_path(side.folder, t)
            if p:
                files.add(p)
        for p in _files_in(side.folder, key).values():
            files.add(p)
        keep[key] = project_pack.tokens(v, files)
    return keep


# ------------------------------------------------------------------ modes
_WORK = re.compile(r"(^|/)\.|\.(tmp|part)$|(^|/)maker\.id$", re.IGNORECASE)


def _mode_files(folder, slug):
    from ..plugins.stern import mode_project as MP, video_mode_build as VMB
    top, out = MP.mode_folder(folder, slug), {}
    for d, _s, fs in os.walk(top):
        for f in fs:
            rel = os.path.relpath(os.path.join(d, f), top).replace("\\", "/")
            if not _WORK.search(rel) and not rel.startswith(VMB.GEN_DIR + "/"):
                out[rel] = os.path.join(d, f)
    return out


def _modes_of(folder):
    """``{folder name: the mode's name}``"""
    from ..plugins.stern import code_modes as CM, mode_project as MP, video_mode_build as VMB
    out = {slug: spec.name for slug, spec in MP.list_modes(folder)[0]}
    for slug in CM.code_slugs(folder):
        try:
            out.setdefault(slug, CM.load(folder, slug).name)
        except (OSError, ValueError):
            out.setdefault(slug, slug.replace("_", " "))
    for slug in VMB.video_slugs(folder):
        out.setdefault(slug, MP.video_title(MP.mode_folder(folder, slug)) or slug.replace("_", " "))
    return out


def _modes(pair, meter, only, label_of, fits):
    meter.step(0, 1, "Comparing the modes")
    rows, same = [], 0
    mine, theirs = _modes_of(pair.a.folder), _modes_of(pair.b.folder)
    for slug in sorted(set(theirs) | (set(mine) if only is None else set()), key=lambda s: str(theirs.get(s) or mine.get(s)).lower()):
        if only is not None and slug not in only:
            continue
        name = theirs.get(slug) or mine[slug]
        say = ["In this project" if slug in m else "Not in this project" for m in (mine, theirs)]
        if slug not in mine or slug not in theirs:
            _row("modes", rows, "mode", slug, name, say, [_d("The mode", "Only in B" if slug in theirs else "Only in A")],
                 b=slug if slug in theirs else None)
            continue
        fa, fb = _mode_files(pair.a.folder, slug), _mode_files(pair.b.folder, slug)
        d = [_d(rel, "Only in A" if rel not in fb else "Only in B" if rel not in fa else "Another version")
             for rel in sorted(set(fa) | set(fb)) if not (rel in fa and rel in fb and same_file(fa[rel], fb[rel]))]
        if d:
            _row("modes", rows, "mode", slug, name, ["%d files" % len(fa), "%d files" % len(fb)], d,
                 what="%d file%s" % (len(d), " differs" if len(d) == 1 else "s differ"))
        else:
            same += 1
    same += _option_row(pair, "modes", rows, GAME_MODES, only) or 0
    return {"rows": rows, "same": same}


def _merge_modes(pair, rows, ctx):
    from ..plugins.stern import mode_project as MP
    left = {}
    _merge_options(pair, rows, ctx)
    slugs = {r["key"]: r["id"] for r in rows if r["kind"] == "mode"}
    if slugs:
        for slug in slugs:
            for p in _mode_files(pair.a.folder, slug).values():
                ctx.undo.keep(p)
        ctx.undo.keep_tree(MP.modes_dir(pair.a.folder), slugs)
        try:
            got = MP.copy_modes(pair.b.folder, pair.a.folder, list(slugs), replace=set(slugs))
        except MP.ModeProjectError as e:
            return dict(left, **{i: [str(e)] for i in slugs.values()})
        for m in got.modes:
            if m.state in (MP.COPY_SKIPPED, MP.COPY_TO_FIX) and m.words:
                left[slugs[m.slug]] = [m.words]
    return left


def _pack_modes(side, keys, files, out):
    from . import project_pack
    from . import mode_groups as MG
    from ..plugins.stern import mode_project as MP
    slugs = [k for k in keys if k != GAME_MODES]
    for slug in slugs:
        for p in _mode_files(side.folder, slug).values():
            files.add(p)
    groups = MG.only(MG.load(MP.modes_dir(side.folder)), slugs) if slugs else None
    if groups:
        os.makedirs(MP.modes_dir(out), exist_ok=True)
        MG.save(MP.modes_dir(out), groups)
    return _pack_options(side, [GAME_MODES], files, out) if GAME_MODES in keys else {}


# ------------------------------------------------------------------ what the others call
_COMPARE = {"text": _text, "video": _video, "audio": _audio, "service": _service, "modes": _modes}
_MERGE = {"text": _merge_text, "video": _merge_video, "audio": _merge_audio, "service": _merge_service, "modes": _merge_modes}
_PACK = {"text": _pack_text, "video": _pack_video, "audio": _pack_audio, "service": _pack_options, "modes": _pack_modes}


def compare(part, pair, meter, only=None, label_of=None, fits=None):
    """``{"rows": [...], "same": n}`` of one part (:data:`KEYS`); ``"lone"``: how many of its entries have no partner in
    the other project.  A row has ``id, kind, key, name, a, b, say, details, who, what, no``."""
    return _COMPARE[part](pair, meter, only, label_of, fits)


class _Merging:
    """The open project while rows go into it: its settings, saved once at the end, and the files that come."""

    def __init__(self, pair, undo):
        self.pair, self.undo, self.after = pair, undo, []
        self.data = staged_changes.load(pair.a.folder) or {}
        self.brought, self._own, self._slots = {}, None, None

    def bring(self, path):
        """*path* copied into the project; the copy's full name."""
        key = os.path.normcase(os.path.abspath(path))
        if key not in self.brought:
            from . import hidden_data
            folder = os.path.join(self.pair.a.folder, FILES_DIR)
            os.makedirs(folder, exist_ok=True)
            stem, ext = os.path.splitext(os.path.basename(path))
            dst, n = os.path.join(folder, stem + ext), 2
            while os.path.exists(dst) and not same_file(path, dst):
                dst, n = os.path.join(folder, "%s (%d)%s" % (stem, n, ext)), n + 1
            if not os.path.exists(dst):
                hidden_data.clean_copy(path, dst) if hidden_data.kind_of(path) and not self._from_card(path) else \
                    shutil.copyfile(path, dst)
            self.brought[key] = os.path.abspath(dst)
        return self.brought[key]

    def _from_card(self, path):
        """A file of the project's extraction goes as it is."""
        if self._is_slot(path):
            return True
        rel = os.path.relpath(path, self.pair.b.folder).replace("\\", "/") if os.path.splitdrive(path)[0].lower() == \
            os.path.splitdrive(self.pair.b.folder)[0].lower() else ".."
        return rel.split("/")[0] in ("audio", "video", "images", "Music mode files", "Random clip files")

    def _is_slot(self, path):
        """Whether *path* is one of (B)'s own slots, where no list says so: a file at the same place in both projects."""
        layout = self.pair.b.layout
        if self._slots is None:
            self._slots = set() if layout.listed else {
                os.path.normcase(os.path.join(layout.folder, *r.split("/"))) for k in KINDS for r in layout.files(k)}
        return os.path.normcase(os.path.normpath(path)) in self._slots

    def place(self, path, rel):
        """*path* at its own place *rel* in the project; what was there comes back with Undo."""
        dst = os.path.join(self.pair.a.folder, *rel.split("/"))
        if os.path.isfile(dst):
            if same_file(path, dst):
                return
            self.undo.keep(dst)
        else:
            self.undo.new(dst)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(path, dst)

    def files_of(self, v):
        """A setting with the files it names brought in too."""
        if isinstance(v, dict):
            return {k: self.files_of(x) for k, x in v.items()}
        if isinstance(v, list):
            return [self.files_of(x) for x in v]
        if isinstance(v, str):
            path = _own_path(self.pair.b.folder, v)
            if path and not os.path.isabs(v) and self._is_slot(path):
                return v                                 # the name of a slot, which each project has a file for
            if path and os.path.isabs(v):
                return self.bring(path)
            if path:
                self.place(path, v)
        return v

    def own_sounds(self):
        """The project's sounds that go on as the card plays them (engine.CARD_SOUNDS_FILE)."""
        if self._own is None:
            import json
            try:
                with open(self._own_path(), encoding="utf-8") as f:
                    self._own = json.load(f)
            except (OSError, ValueError):
                self._own = {}
        return self._own

    def _own_path(self):
        return os.path.join(self.pair.a.folder, ".card_sounds.json")

    def save(self):
        import json
        staged_changes.save(self.pair.a.folder, self.data)
        if self._own is not None and (self._own or os.path.exists(self._own_path())):
            with open(self._own_path(), "w", encoding="utf-8") as f:
                json.dump(self._own, f, indent=1, sort_keys=True)
        for fn in self.after:
            fn()


def size_of(rows):
    """How many bytes of videos and sounds *rows* copy, about."""
    paths = {f for r in rows for f in (r.get("files") or ("", ""))[1:] if f and r["b"]}
    return sum(os.path.getsize(p) for p in paths if os.path.isfile(p))


def merge(here, there, rows, undo, meter, maker=""):
    """Bring *rows* (of these parts) from the project *there* into *here*; ``{row id: [why something was left]}``."""
    from . import project_compare as PC
    need = size_of(rows)
    if need > shutil.disk_usage(here).free - (256 << 20):
        raise PC.CompareError("There is not enough free space for these videos and sounds. They need %.1f GB." % (need / 1e9))
    pair = Pair(here, there, maker=maker)
    ctx, left = _Merging(pair, undo), {}
    for part in KEYS:
        mine = [r for r in rows if part_of(r["id"]) == part]
        if mine:
            meter.step(KEYS.index(part), len(KEYS), "Bringing the %s in" % {
                "text": "text", "video": "videos", "audio": "sounds", "service": "options", "modes": "modes"}[part])
            left.update(_MERGE[part](pair, mine, ctx) or {})
    if any(part_of(r["id"]) != "text" for r in rows):
        ctx.save()
    return left


def pack(folder, only, files, out, maker=""):
    """What *only* (``{part: [key]}``) of the project *folder* needs in a pack: its files into *files*, its lists into the
    folder *out*; returns the settings that go with it."""
    side, keep = _Side(folder, maker=maker), {}
    for part in KEYS:
        if only.get(part):
            keep.update({k: v for k, v in (_PACK[part](side, [tuple(k) if isinstance(k, list) else k for k in only[part]],
                                                      files, out) or {}).items() if v not in (None, {}, [])})
    return keep


def pack_key(row):
    """How a pack names a row."""
    if row["kind"] == "line":
        return list(row["key"])
    return [row["kind"], str(row["key"])] if part_of(row["id"]) == "audio" else row["key"]
