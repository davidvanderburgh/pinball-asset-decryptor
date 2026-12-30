"""THE ATTRACT MODE EDITOR (PAD-782): an owner's own items between the game's attract screens (Stern Spike 2).

The attract mode of a Spike 2 game is a table of pages its sequencer shows one after another (:mod:`.portattract`):
the last scores, PRESS START, the high scores and champions, the tutorial clips, the logos. A project adds items of
its own between them - photos (one item each, a slideshow when several follow each other), a clip, a text card -
each after (or before) one of the game's pages, each with how long it stays on the glass.

The project records them (``attract_items`` in ``.staged_changes.json``)::

    {"items": [{"kind": "photo" | "clip" | "text", "file": path, "text": "line\\nline",
                "seconds": 0..120 (0: a clip's own length), "entry": <the game page's number>,
                "where": "after" | "before"}, ...],
     "champions": true,          # false: the modes' challenge champions (PAD-660/663) are not shown in attract
     "hidden": [<entry>, ...],   # PAD-1407: the game's own screens taken off (a whole new game's own attract)
     "code": {"keys": "LLRRLR",  # PAD-1746: a flipper code entered in attract plays a set of the owner's own
              "items": [{"kind": "clip" | "photo" | "text", "file": .., "text": .., "seconds": ..}, ...],
              "loop": true}}     # the set plays round again until the Action button (false: back after its last)

PAD-1747: an item may carry SOUND (``"sound"`` on any item, the round's or the set's): ``"own"`` (a clip's own sound
track) or the path of a sound file of the owner's (any item: music under a photo or a text card). The Write takes it out
as a WAV (:func:`sound_wavs`) for the sound build, which puts it on a carrier of its own as the spoken scores' words are
(engine ``_aclip_carrier``, sounds.cfg ``aclip``); the item's line in attract.cfg names its sound by number (its
:func:`sound_id`) and the runtime plays it from the moment the item goes up and stops it when it ends.

and a Write (or a run in the emulator) makes every item a clip of the title's video bank - a photo or a text card a still clip of
its time at the screen's size, a video converted as a slot's replacement is, the project's colour profile applied,
never cut to a slot's length - added under ``PadAttract<k>``, and writes ``attract.cfg`` beside the mode runtime.
The runtime (pad_mode_runtime.c "attract items") plays them between the pages. A card with attract items carries the
mode runtime's Insider Connected gate, which holds back only a game a mode or co-op took part in (PAD-2422): attract
items change no score, so they hold nothing back.

PAD-1746 (DoomWalrus666): a FLIPPER CODE. The set's clips (behind-the-scenes videos, say) never play in the attract
round; entering the code on the flipper buttons in attract plays them one after another in place of the game's attract
screens - the right flipper button steps to the next, the left back - until the Action button is pressed (or a game
starts). It keeps nothing off Insider Connected.

PAD-1843 (DoomWalrus666): a photo or a text card may carry a LOOK (``"look"``), drawn on the PC into the one picture
the item's still clip is made from (:func:`render_card`)::

    {"font": path to a TTF/OTF ("" the app's own), "color": "#rrggbb" (the words), "size": "large"|"medium"|"small",
     "place": "middle"|"top"|"bottom" (the words, over or beside the pictures), "bg": "#rrggbb" (the background),
     "bg_file": a picture filling the background,
     "pics": [{"file": path, "turn": 0|90|180|270 (clockwise), "crop": [left, top, right, bottom] (percent cut off each
              side, after the turn), "fill": false (whole, with bars) | true (fills its space, edges cut)}, ...]}

A photo item's own ``file`` is its first picture (``pics[0]``); up to :data:`LOOK_PICS` share the slide. A text card's
pictures sit beside its words (``place`` top or bottom) or under them (middle). An item with no look is drawn as it
always was.
"""
from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass, field

from ...core import build_encoder

#: the project sidecar's key
STAGED_KEY = "attract_items"
#: items a card may carry (pad_mode_runtime.c AIT_ITEMS) and game pages that may take them (AIT_ANCHORS)
MAX_ITEMS = 48
MAX_PAGES = 16
#: PAD-1407: the game's screens past this cannot be taken off (the runtime's AIT_WRAP)
MAX_HIDE = 192
#: an item's time on the glass, seconds
MAX_SECONDS = 120
DEFAULT_SECONDS = {"photo": 5, "text": 5, "clip": 0}
#: PAD-1746: the flipper code - its presses, and the set it plays
CODE_MIN = 3
CODE_MAX = 16
CODE_ITEMS = 16
CODE_SECONDS = 1200                  # a clip of the set plays at most 20 minutes (the runtime's ACODE_ITEM_MS)
CODE_ENTRY = 0                       # the game's attract screen whose page plays the set
CODE_DEFAULT = "LLRRLLRR"
KINDS = ("photo", "clip", "text")
#: the runtime's file, beside mode.so
CFG_NAME = "attract.cfg"
#: an item's clip in the video bank (k = its number, 1..)
CLIP_NAME = "PadAttract%d"
#: a text card's lines, at most
TEXT_LINES = 4
PHOTO_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff")
VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".wmv", ".mpg", ".mpeg")
CACHE_DIR = os.path.join(".write_cache", "attract_items")
#: PAD-1843: an item's look - pictures on one slide, the words' sizes and places, the font files it may name
LOOK_PICS = 4
LOOK_SIZES = {"large": 1.0, "medium": 0.75, "small": 0.5}
LOOK_PLACES = ("middle", "top", "bottom")
LOOK_TURNS = (0, 90, 180, 270)
CROP_MAX = 45                       # percent off one side: a tenth of the picture is always left
FONT_EXTS = (".ttf", ".otf", ".ttc")
DEFAULT_LOOK = {"color": "#ffffff", "bg": "#000000", "size": "large", "place": "middle"}
#: PAD-1747: an item's sound - its clip's own (``SOUND_OWN``) or a sound file's path; the files it may be
SOUND_OWN = "own"
SOUND_EXTS = (".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac", ".wma", ".opus") + VIDEO_EXTS
#: the sound ids attract.cfg and sounds.cfg name: the round's item i is 1 + i, the set's item j SOUND_SET + 1 + j
SOUND_SET = 64
SOUND_IDS = SOUND_SET + CODE_ITEMS
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

NO_TITLE = ("The app cannot tell which game this project is for, so it cannot add to its attract screens. Extract "
            "the project from a card again and try once more.")
NOT_SPIKE2 = "Only a Stern Spike 2 game's attract screens can take items of your own."
NO_TABLE = ("%s starts its attract screens in a way the app cannot add to yet, so this game's attract screens cannot "
            "take items of your own.")
NO_CLIPS = ("%s plays its clips in a way the app cannot use, so this game's attract screens cannot take items of your "
            "own.")
#: PAD-782 library sweep: on the titles whose clips play on the video bank's surface the attract mode never draws that
#: surface by itself. Items go where a route puts them on the glass (emulator sweep, a marker item pictured): the game's
#: own clip call (Godzilla, Jaws, King Kong), the attract pages' video element (James Bond), or the page showing the
#: bank's scene each frame as the game's own clip pages do (Aerosmith, Beatles, Foo Fighters, Guardians, John Wick, Led
#: Zeppelin, Mando, Star Wars, Stranger Things, TMNT, X-Men, JP The Pin, and since PAD-2588 Jurassic Park and
#: Avengers: Infinity Quest). Deadpool (its video layer) was pictured without the item on the glass.
NO_GLASS = ("%s shows its attract clips in a way the app cannot put your items through yet, so this game's attract "
            "screens cannot take items of your own.")
#: PAD-2588: the game is known, this build of it is not (:func:`no_title`)
NO_BUILD = ("The app does not know how %s runs its attract screens, so it cannot add to them.")
#: the gate, said on the page, in the Write log and in the help
INSIDER_WORDS = ("Attract items change no score, so games still go to Insider Connected.")
#: PAD-1746: the flipper code's set, said where the gate is
CODE_INSIDER_WORDS = ("A flipper code's clips change no score, so games still go to Insider Connected.")


class AttractError(ValueError):
    """An item that cannot be made, or a build that cannot carry them."""


# ---- the record ------------------------------------------------------------------------------------------------
@dataclass
class Item:
    kind: str
    entry: int
    where: str = "after"
    file: str = ""
    text: str = ""
    seconds: int = 0
    sound: str = ""                 # PAD-1747: "" silent, SOUND_OWN (a clip's own), or a sound file's path
    look: dict = field(default_factory=dict)        # PAD-1843: a photo's or a text card's look ({} as it always was)

    def as_dict(self):
        d = {"kind": self.kind, "entry": self.entry, "where": self.where, "seconds": self.seconds}
        if self.kind == "text":
            d["text"] = self.text
        else:
            d["file"] = self.file
        if self.sound:
            d["sound"] = self.sound
        if self.look and self.kind != "clip":
            d["look"] = self.look
        return d

    def pictures(self):
        """PAD-1843: the pictures of the slide, as the look has them (a photo's own file first)."""
        pics = list(self.look.get("pics") or ())
        if self.kind == "photo" and not pics and self.file:
            pics = [{"file": self.file}]
        return pics

    def look_files(self):
        """PAD-1843: every file the item's look names (its font, background picture and pictures)."""
        lk = self.look
        out = [p["file"] for p in lk.get("pics") or () if p.get("file")]
        out += [lk[k] for k in ("font", "bg_file") if lk.get(k)]
        return out

    def sound_source(self):
        """PAD-1747: the file whose sound plays with the item (the clip itself for its own), or ``""``."""
        if self.sound == SOUND_OWN:
            return self.file if self.kind == "clip" else ""
        return self.sound

    def sound_label(self):
        """PAD-1747: the item's sound, as the page and the log say it."""
        if not self.sound:
            return "silent"
        if self.sound == SOUND_OWN:
            return "its own sound"
        return os.path.basename(self.sound.replace("\\", "/"))     # a record from another OS too

    def label(self):
        if self.kind == "text":
            return "Text: %s" % " / ".join(l for l in self.text.splitlines() if l.strip())
        more = len(self.pictures()) - 1 if self.kind == "photo" else 0
        return "%s: %s%s" % ("Photo" if self.kind == "photo" else "Clip", os.path.basename(self.file),
                             " and %d more" % more if more > 0 else "")


@dataclass
class Record:
    items: list = field(default_factory=list)
    champions: bool = True
    hidden: list = field(default_factory=list)          # PAD-1407: the game's screens (entries) taken off, sorted
    code: str = ""                                      # PAD-1746: the flipper code, "L"/"R" presses in order
    code_items: list = field(default_factory=list)      # PAD-1746: the set it plays (Items; entry/where unused)
    code_loop: bool = True

    def as_dict(self):
        d = {"items": [i.as_dict() for i in self.items], "champions": bool(self.champions)}
        if self.hidden:
            d["hidden"] = sorted(set(self.hidden))
        if self.code or self.code_items:
            d["code"] = {"keys": self.code, "items": [i.as_dict() for i in self.code_items],
                         "loop": bool(self.code_loop)}
        return d

    def empty(self):
        return self.round_empty() and not self.code_live()

    def round_empty(self):
        """PAD-1746: nothing asked of the attract round itself (no item, the champions shown, no screen taken off)."""
        return not self.items and self.champions and not self.hidden

    def code_live(self):
        """PAD-1746: a code that can be entered and a set for it to play."""
        return len(self.code) >= CODE_MIN and bool(self.code_items)


def asks(raw):
    """Whether a sidecar's raw ``attract_items`` value asks anything of the attract mode (for the code that carries
    the record without loading it: mod packs, Move Your Mods)."""
    return isinstance(raw, dict) and bool(raw.get("items") or raw.get("champions") is False or raw.get("hidden")
                                          or (isinstance(raw.get("code"), dict) and raw["code"].get("items")))


def clean_code(keys):
    """PAD-1746: ``"l, L r"`` -> ``"LLR"``: the presses, left and right, at most :data:`CODE_MAX`; anything else is
    left out."""
    out = "".join(c for c in str(keys or "").upper() if c in "LR")
    return out[:CODE_MAX]


def code_words(keys):
    """``"LLR"`` -> ``"left, left, right"``."""
    return ", ".join("left" if c == "L" else "right" for c in clean_code(keys))


def clean_seconds(v, kind, most=MAX_SECONDS):
    try:
        s = int(round(float(v)))
    except (TypeError, ValueError):
        s = DEFAULT_SECONDS.get(kind, 5)
    lo = 0 if kind == "clip" else 1
    return max(lo, min(most, s))


def _clean_item(d, most=MAX_SECONDS):
    """An :class:`Item` from a sidecar's dict, or None when it has nothing to show."""
    if not isinstance(d, dict) or d.get("kind") not in KINDS:
        return None
    kind = d["kind"]
    try:
        entry = int(d.get("entry", 0))
    except (TypeError, ValueError):
        return None
    it = Item(kind=kind, entry=max(0, entry), where="before" if d.get("where") == "before" else "after",
              seconds=clean_seconds(d.get("seconds", DEFAULT_SECONDS[kind]), kind, most))
    if kind == "text":
        it.text = clean_text(d.get("text"))
        if not it.text:
            return None
    else:
        it.file = str(d.get("file") or "").strip()
        if not it.file:
            return None
    it.sound = clean_sound(d.get("sound"), kind)
    it.look = clean_look(d.get("look"), kind, it.file)
    return it


def _hex(v, default):
    v = str(v or "").strip().lower()
    if len(v) == 4 and v.startswith("#"):
        v = "#" + "".join(c * 2 for c in v[1:])
    return v if len(v) == 7 and v[0] == "#" and all(c in "0123456789abcdef" for c in v[1:]) else default


def _clean_pic(p):
    if isinstance(p, str):
        p = {"file": p}
    if not isinstance(p, dict) or not str(p.get("file") or "").strip():
        return None
    out = {"file": str(p["file"]).strip()}
    try:
        turn = int(p.get("turn") or 0) % 360
    except (TypeError, ValueError):
        turn = 0
    if turn in LOOK_TURNS and turn:
        out["turn"] = turn
    crop = p.get("crop") or ()
    try:
        crop = [max(0, min(CROP_MAX, int(round(float(c))))) for c in list(crop)[:4]]
    except (TypeError, ValueError):
        crop = []
    if len(crop) == 4 and any(crop):
        out["crop"] = crop
    if p.get("fill") is True:
        out["fill"] = True
    return out


def clean_look(raw, kind, file=""):
    """PAD-1843: an item's look as kept: only what differs from :data:`DEFAULT_LOOK`, at most :data:`LOOK_PICS`
    pictures, a photo's own *file* its first; ``{}`` for a clip or a look that asks nothing."""
    if kind == "clip" or not isinstance(raw, dict):
        return {}
    out = {}
    for k in ("color", "bg"):
        v = _hex(raw.get(k), DEFAULT_LOOK[k])
        if v != DEFAULT_LOOK[k]:
            out[k] = v
    if kind == "text":
        if raw.get("size") in LOOK_SIZES and raw["size"] != DEFAULT_LOOK["size"]:
            out["size"] = raw["size"]
        if raw.get("place") in LOOK_PLACES and raw["place"] != DEFAULT_LOOK["place"]:
            out["place"] = raw["place"]
        font = str(raw.get("font") or "").strip()
        if font and os.path.splitext(font)[1].lower() in FONT_EXTS:
            out["font"] = font
    else:
        out.pop("color", None)
    bg_file = str(raw.get("bg_file") or "").strip()
    if bg_file:
        out["bg_file"] = bg_file
    pics = [q for q in (_clean_pic(p) for p in raw.get("pics") or ()) if q]
    if kind == "photo" and file and (not pics or os.path.normcase(pics[0]["file"]) != os.path.normcase(file)):
        pics.insert(0, {"file": file})
    pics = pics[:LOOK_PICS]
    if kind == "photo" and pics == [{"file": file}]:
        pics = []                                       # the photo alone, as it always was
    if pics:
        out["pics"] = pics
    return out


def map_files(d, fn):
    """PAD-1843: a sidecar item dict with every file it names - its photo or clip, its sound, its look's font,
    background picture and pictures - replaced by ``fn(path)``: a mod pack's member for a file, a file for a member.
    ``fn`` returning ``""``/None means the file cannot go: the piece is left off (the item itself, None, when it is
    its own photo or clip)."""
    if not isinstance(d, dict):
        return None
    d = dict(d)
    if d.get("kind") in ("photo", "clip"):
        new = fn(str(d.get("file") or ""))
        if not new:
            return None
        d["file"] = new
    snd = d.get("sound")
    if snd and snd != SOUND_OWN:
        new = fn(str(snd))
        if new:
            d["sound"] = new
        else:
            d.pop("sound")
    look = d.get("look")
    if isinstance(look, dict):
        look = dict(look)
        for k in ("font", "bg_file"):
            if look.get(k):
                new = fn(str(look[k]))
                if new:
                    look[k] = new
                else:
                    look.pop(k)
        pics = []
        for q in look.get("pics") or ():
            q = dict(q) if isinstance(q, dict) else {"file": q}
            new = fn(str(q.get("file") or ""))
            if new:
                q["file"] = new
                pics.append(q)
        if "pics" in look:
            look["pics"] = pics
        d["look"] = look
    return d


def clean_sound(v, kind):
    """PAD-1747: an item's sound as kept: ``"own"`` for a clip, a sound file's path, else ``""`` (silent)."""
    v = str(v or "").strip()
    if v == SOUND_OWN:
        return v if kind == "clip" else ""
    return v if v and os.path.splitext(v)[1].lower() in SOUND_EXTS else ""


def sound_id(rec, it):
    """PAD-1747: the number attract.cfg and sounds.cfg name *it*'s sound by (0: it is not one of *rec*'s)."""
    for k, x in enumerate(rec.items):
        if x is it:
            return 1 + k
    for k, x in enumerate(rec.code_items):
        if x is it:
            return SOUND_SET + 1 + k
    return 0


def sound_items(rec):
    """PAD-1747: ``[(sound id, item)]`` the items of *rec* that carry a sound whose file is on this PC."""
    out = []
    for it in list(rec.items) + list(rec.code_items):
        src = it.sound_source()
        if src and os.path.isfile(src):
            out.append((sound_id(rec, it), it))
    return out


def sound_wavs(project, log=None, ffmpeg=None):
    """PAD-1747: ``[(sound id, WAV)]`` the sounds of the project's attract items, each taken out of its file (a clip's
    own track, or a sound file) as a 44.1 kHz WAV no longer than the item stays up, in the project's write cache (named
    for the file as it is: the sound build reads the set several times). An item whose file has no sound is left out
    (said once); ``[]`` when none carries one or ffmpeg is not here."""
    from . import coop_play as _CP
    import hashlib
    log = log or (lambda *a, **k: None)
    rec = load(project)
    if rec.empty():
        return []
    want = sound_items(rec)
    for it in list(rec.items) + list(rec.code_items):
        src = it.sound_source()
        if src and not os.path.isfile(src):
            log("Attract sounds: the sound of %s is left out: %s is not on this PC any more"
                % (it.label(), os.path.basename(src)), "warning")
    if not want:
        return []
    ff = ffmpeg or _ffmpeg_or_none()
    if not ff:
        log("Attract sounds: %d item(s)' sound left out of this build: ffmpeg was not found." % len(want), "warning")
        return []
    from ...core.source_alias import origin   # PAD-2022: an exported copy is the file it was copied from
    folder = os.path.join(project, CACHE_DIR, "sounds")
    os.makedirs(folder, exist_ok=True)
    out, keep = [], set()
    for sid, it in want:
        src = it.sound_source()
        most = CODE_SECONDS if sid > SOUND_SET else MAX_SECONDS
        if it.kind == "clip":
            # PAD-1797: a clip is up for its own length (or its seconds, when shorter) and its sound stops then
            # (pad_mode_runtime.c acl_stop): a 6-minute song under a 30-second clip was kept whole, in the
            # machine's memory beside the music modes' songs, for 30 seconds of it ever heard
            ms = clip_ms(clip_seconds(it.file), it.seconds, sid > SOUND_SET)
        else:
            ms = 1000 * max(1, min(most, it.seconds or most))
        st = os.stat(src)
        name = "sound_%s.wav" % hashlib.md5(("%s|%d|%d|ms%d" % (origin(src), st.st_size, st.st_mtime_ns,
                                                                ms)).encode()).hexdigest()[:12]
        wav = os.path.join(folder, name)
        keep.add(name)
        if not (os.path.isfile(wav) and os.path.getsize(wav) > 44):
            try:
                got = _CP.intro_audio(src, wav + ".part.wav", ff, max_seconds="%.3f" % (ms / 1000.0))
            except (OSError, _CP.CoopError) as e:
                log("Attract sounds: the sound of %s is left out: %s" % (it.label(), str(e).rstrip(".")), "warning")
                continue
            if not got:
                log("Attract sounds: %s has no sound, so %s plays silent."
                    % (os.path.basename(src), it.label()), "info")
                continue
            os.replace(got, wav)
        out.append((sid, wav))
    for f in os.listdir(folder):                          # the sounds of files no item names any more
        if f.startswith("sound_") and f not in keep:
            try:
                os.remove(os.path.join(folder, f))
            except OSError:
                pass
    return out


def _ffmpeg_or_none():
    try:
        return _ffmpeg()
    except AttractError:
        return None


def clean_text(t):
    lines = [l.strip()[:40] for l in str(t or "").replace("\r", "").split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    while lines and not lines[0]:
        lines.pop(0)
    return "\n".join(lines[:TEXT_LINES])


def clean(raw):
    """A :class:`Record` from a sidecar's value: unknown kinds, items with nothing to show and items past
    :data:`MAX_ITEMS` dropped."""
    rec = Record()
    if not isinstance(raw, dict):
        return rec
    rec.champions = raw.get("champions", True) is not False
    hidden = set()
    for e in raw.get("hidden") or ():
        try:
            e = int(e)
        except (TypeError, ValueError):
            continue
        if 0 <= e < MAX_HIDE:
            hidden.add(e)
    rec.hidden = sorted(hidden)
    for d in raw.get("items") or ():
        it = _clean_item(d)
        if it is None:
            continue
        rec.items.append(it)
        if len(rec.items) >= MAX_ITEMS:
            break
    code = raw.get("code")
    if isinstance(code, dict):                          # PAD-1746
        rec.code = clean_code(code.get("keys"))
        rec.code_loop = code.get("loop", True) is not False
        for d in code.get("items") or ():
            it = _clean_item(d, CODE_SECONDS)
            if it is None:
                continue
            it.entry, it.where = CODE_ENTRY, "after"
            rec.code_items.append(it)
            if len(rec.code_items) >= CODE_ITEMS:
                break
    return rec


def load(project):
    if not project:
        return Record()
    from ...core import staged_changes
    try:
        return clean(staged_changes.load(project).get(STAGED_KEY))
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: none
        return Record()


def save(project, rec):
    from ...core import staged_changes
    side = staged_changes.load(project)
    if rec.empty():
        side.pop(STAGED_KEY, None)
    else:
        side[STAGED_KEY] = rec.as_dict()
    staged_changes.save(project, side)


def wanted(project):
    """Whether the project asks anything of the attract mode (an item, or the champions off)."""
    return not load(project).empty()


# ---- the title -------------------------------------------------------------------------------------------------
def port_table(prof):
    """``{"table", "size", "page_at", "count", "sleep"}`` from ``prof``'s port, or None."""
    from . import mode_project as MP
    if prof is None or not getattr(prof, "port", None):
        return None
    try:
        port = MP.read_port(MP.port_path(prof))
    except (OSError, MP.ModeProjectError):
        return None
    data, values, sites = port["data"], port["value"], port["site"]
    if not data.get("attract_table") or "attract_sleep" not in sites:
        return None
    return {"table": data["attract_table"], "size": int(values.get("attract_entry_size", 0)),
            "video_clip": (port.get("text") or {}).get("attract_video_clip", "") if data.get("attract_video") else "",
            # the scene show an item's page puts the bank's scene on the glass with (pad_mode_runtime.c ait_show)
            "show": bool(("attract_show" in port["site"] or "scene_show" in port["site"])
                         and "player_advance" in port["site"]),
            "player": "video_player" in port["site"],
            "page_at": int(values.get("attract_page_at", 4)), "count": int(values.get("attract_count", 0))}


#: (PAD-1380: Walking Dead Remastered LE plays its attract clips from the framework bank 60ed7e50 and its play clips
#: from 71e39c43; PAD-1415 gave its port `scene attract_bank` 60ed7e50, so its items go in and play there)
#: PAD-2588: games that load their video bank on demand. Only their own getter (`site video_player`) hands over the
#: scene an item is drawn with, so a build whose port lacks it cannot show one.
ON_DEMAND = ("avengers_infinity_le", "avengers_infinity_pro", "jurassic_park_le", "jurassic_park_pro")


def no_title(project):
    """Why a project with no profile takes no items: the game's name when its card says it and only the build is not
    known, :data:`NO_TITLE` when the card names no game either (PAD-2588)."""
    from . import mode_project as MP
    card = MP.project_card(project)
    return NO_BUILD % MP.title_label(card.game_dir, card.version) if card is not None and card.game_dir else NO_TITLE


def title_refusal(prof):
    """Why ``prof``'s attract mode cannot take items, or ``""``."""
    from . import clip_variants as CV
    if prof is None:
        return NO_TITLE
    t = port_table(prof)
    if t is None or t["size"] not in (8, 12, 16, 24, 32) or not 2 <= t["count"] <= 256:     # 24: Pokemon LE (Spike 3)
        return NO_TABLE % prof.label
    route = CV.route_of(prof)
    if not route:
        return NO_CLIPS % prof.label
    if getattr(prof, "game_dir", "") in ON_DEMAND and not t.get("player"):
        return NO_GLASS % prof.label
    if route != "clip_play" and not t.get("video_clip") and not (route == "surface" and t.get("show")):
        return NO_GLASS % prof.label
    return ""


# ---- the game's pages ------------------------------------------------------------------------------------------
@dataclass
class Page:
    entry: int
    page: int
    test: int
    seconds: float = 0.0
    name: str = ""

    @property
    def sometimes(self):
        """The game shows it only at times (its entry has a test: after a game, with the setting on...)."""
        return bool(self.test)


def _strings_of(e, fn, limit=240):
    """C strings a function (and the functions it calls, one level) loads by movw/movt or a literal pool."""
    from .portchallenge import bl_target
    out = []

    def cstr(va):
        o = e.off(va) if va else None
        if o is None:
            return None
        end = e.d.find(b"\0", o, o + 120)
        b = e.d[o:end] if end > o else b""
        if len(b) < 4 or not all(32 <= c < 127 for c in b):
            return None
        return b.decode()

    def scan(start, depth):
        k = (start - e.text_va) // 4
        w = e.words
        if not 0 <= k < len(w):
            return
        lo = {}
        for i in range(k, min(len(w), k + limit)):
            x = w[i]
            if x & 0xFFF00000 == 0xE3000000:
                lo[x >> 12 & 15] = (x >> 4 & 0xF000) | (x & 0xFFF)
            elif x & 0xFFF00000 == 0xE3400000 and (x >> 12 & 15) in lo:
                s = cstr(lo.pop(x >> 12 & 15) | ((x >> 4 & 0xF000) | (x & 0xFFF)) << 16)
                if s:
                    out.append(s)
            elif x & 0xFFFF0000 == 0xE59F0000:                  # ldr rX, [pc, #imm]
                lit = e.text_va + 4 * i + 8 + (x & 0xFFF)
                if e.off(lit) is not None:
                    s = cstr(e.word(lit))
                    if s:
                        out.append(s)
            elif depth and bl_target(e.text_va + 4 * i, x) is not None:
                scan(bl_target(e.text_va + 4 * i, x), depth - 1)
            if x & 0xFFFF8000 == 0xE8BD8000 or x == 0xE12FFF1E:  # pop {.., pc} / bx lr
                break

    scan(fn, 1)
    return out


def _nice(s):
    """A program's name for a thing in words: its first dotted part, CamelCase and underscores split."""
    import re
    s = s.split(".")[0].replace("_", " ").strip()
    s = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s[:1].upper() + s[1:] if s else s


def _page_name(e, page, champion_fns, clip_names):
    """A few words saying what a page of the game's shows."""
    from .portchallenge import bl_target
    if page in champion_fns:
        return "High score / champion page"
    k = (page - e.text_va) // 4
    if 0 <= k < len(e.words):
        for i in range(k, min(len(e.words), k + 400)):
            t = bl_target(e.text_va + 4 * i, e.words[i])
            if t is not None and t in champion_fns:
                return "High score / champion page"
            if e.words[i] & 0xFFFF8000 == 0xE8BD8000:
                break
    strings = _strings_of(e, page)
    for s in strings:
        if s in clip_names:
            return "Clip: %s" % _nice(s)
    for s in strings:
        if " " not in s and any(c.isalpha() for c in s) and len(s) <= 64 and not s.startswith("/") \
                and not _generic(s):
            return _nice(s)
    return ""


#: names a page's program uses for its parts that say nothing of what it shows
_GENERIC = {"videosurface", "line1", "line2", "line3", "text", "text2", "textbox", "background", "instance",
            "bug_layer"}


def _generic(s):
    import re
    head = s.split(".")[0]
    return (head.lower() in _GENERIC or re.fullmatch(r"[0-9a-f]{16,}", head) is not None
            or re.fullmatch(r"(?i)line\d+", head) is not None)


#: PAD-1407: the words a page's name has when it shows the game's high scores or champions
_KEPT_WORDS = ("high score", "highscore", "champ", "hstd")       # HSTD: high score to date


def kept_on_replace(page):
    """Whether Replace the game's attract keeps ``page``: its high score and champion screens (the scores played on
    the machine, and the modes' challenge champions shown after them), not its title, tutorials and logos."""
    name = (getattr(page, "name", "") or "").lower()
    return any(w in name for w in _KEPT_WORDS)


# ---- PAD-1407: a screen named by the words of its own scene -------------------------------------------------------



def scene_words(raw, limit=6):
    """The words a scene file shows (its text boxes' own text: 8-byte length, then the text), capital letters only so
    that ids and paths are left out: ``["HIGH SCORES", "CHAMPION"]``."""
    import re
    out = []
    for m in re.finditer(rb"([\x03-\x30])\x00{7}", raw):
        n = raw[m.start()]
        s = raw[m.end():m.end() + n]
        if len(s) != n or not re.fullmatch(rb"[A-Z0-9][A-Z0-9 #!'.,&:%/-]*", s):
            continue
        if sum(65 <= c <= 90 for c in s) < 4:
            continue
        if len({c for c in s if 65 <= c <= 90}) < 3:      # a text box's filler: WWWWWWWWWW, MMMM
            continue
        t = s.decode("ascii").strip()
        if t and t not in out:
            out.append(t)
            if len(out) >= limit:
                break
    return out


def _weak(pages):
    """The pages whose program name says nothing of what they show: "Game screen N", or a name many pages share (the
    score layout's, "Layout 4 players"), and not a champion page already."""
    from collections import Counter
    n = Counter(p.name for p in pages)
    return [p for p in pages if not kept_on_replace(p) and (p.name.startswith("Game screen") or n[p.name] >= 3)]


def name_from_scenes(card, elf, prof, pages):
    """PAD-1407: name the pages the program names vaguely by the words of the scene each loads, read off the card
    (Aerosmith LE 1.16's six "Layout 4 players" pages: HIGH SCORES / CHAMPION, REPLAY AT, PRESENTS, ...; emulator
    census). A page's own scene is the one, of the scene ids its code names, the fewest other pages name. Spike 3
    programs keep their names. Changes ``pages`` in place."""
    import re
    from collections import Counter
    from . import engine as E
    from .portchallenge import Elf
    if bytes(elf[4:5]) == b"\x02":
        return pages
    weak = _weak(pages)
    if not weak:
        return pages
    e = Elf(elf)
    ids = {}
    for p in pages:
        ids[p.entry] = set(re.findall(r"[0-9a-f]{40}", " ".join(_strings_of(e, p.page))))
    count = Counter(h for s in ids.values() for h in s)
    own = {}
    for p in weak:
        hs = ids.get(p.entry) or set()
        if hs:
            least = min(count[h] for h in hs)
            own[p.entry] = {h for h in hs if count[h] == least}
    wanted = {h for s in own.values() for h in s}
    if not wanted:
        return pages
    words = {}
    top = "/%s/assets/lcd/" % prof.game_dir
    with open(card, "rb") as f:
        reader, _fw, _img = E._locate(f, E._linux_partitions(card))
        for path, _ino, node in reader.iter_regular_files(max_depth=12):
            if not path.endswith("/scene.radium") or not ("/" + path.lstrip("/")).startswith(top):
                continue
            h = path.rstrip("/").split("/")[-2]
            if h in wanted and node is not None:
                words[h] = scene_words(bytes(reader.read_file_bytes(node)))
    for p in weak:
        got = [w for h in sorted(own.get(p.entry, ())) for w in words.get(h, [])]
        got.sort(key=lambda w: not any(k in w for k in ("SCORE", "CHAMP")))      # what the screen is about, first
        if got:
            p.name = " / ".join(dict.fromkeys(" ".join(x[:1].upper() + x[1:].lower() for x in w.split())
                                              for w in got[:2]))
    return pages


# ---- PAD-1328: a Spike 3 (64-bit ARM) program's pages ---------------------------------------------------------
def _a64_calls(e, fn, limit):
    """``[(va, word)]`` of a 64-bit function from *fn* to its first ``ret`` (at most *limit* words)."""
    out = []
    for i in range(limit):
        w = e.u32(fn + 4 * i)
        if w is None:
            break
        out.append((fn + 4 * i, w))
        if w == 0xD65F03C0:                                     # ret
            break
    return out


def _a64_branch(va, w):
    """The target of a ``bl`` / ``b`` at *va*, or None."""
    if (w & 0x7C000000) != 0x14000000:
        return None
    imm = w & 0x3FFFFFF
    if imm & (1 << 25):
        imm -= 1 << 26
    return va + 4 * imm


def _a64_strings_of(e, fn, depth=1, limit=240, seen=None):
    """C strings a 64-bit function (and those it calls or branches to, *depth* levels) makes by ``adrp`` +
    ``add``."""
    from .screen_time import _a64_adrp
    seen = set() if seen is None else seen
    if fn in seen:
        return []
    seen.add(fn)
    out, page, subs = [], {}, []
    for va, w in _a64_calls(e, fn, limit):
        if (w & 0x9F000000) == 0x90000000:                      # adrp xd
            page[w & 31] = _a64_adrp(va, w)
        elif (w & 0xFFC00000) == 0x91000000 and ((w >> 5) & 31) in page:     # add xd, xn, #imm
            s = _a64_cstr(e, page[(w >> 5) & 31] + ((w >> 10) & 0xFFF))
            if s:
                out.append(s)
        b = _a64_branch(va, w)
        if b is not None and b != fn:
            subs.append(b)
    if depth:
        for b in subs:
            out += _a64_strings_of(e, b, depth - 1, limit, seen)
    return out


def _a64_cstr(e, va):
    o = e.off(va)
    if o is None:
        return None
    end = e.b.find(b"\0", o, o + 120)
    b = e.b[o:end] if end > o else b""
    if len(b) < 4 or not all(32 <= c < 127 for c in b):
        return None
    return b.decode()


def _a64_page_name(e, page, champion_fns, clip_names):
    if page in champion_fns:
        return "High score / champion page"
    for va, w in _a64_calls(e, page, 400):
        if _a64_branch(va, w) in champion_fns:
            return "High score / champion page"
    strings = _a64_strings_of(e, page)
    for s in strings:
        if s in clip_names:
            return "Clip: %s" % _nice(s)
    for s in strings:
        if " " not in s and any(c.isalpha() for c in s) and len(s) <= 64 and not s.startswith("/") \
                and not _generic(s) and not s.startswith(("src/", "basic_string", "bool ", "m_p")):
            return _nice(s)
    return ""


def _read_pages_a64(elf_bytes, t, champion_fns, names):
    """:func:`read_pages` for a Spike 3 program: the table's words are 8-byte pointers (RELATIVE relocations: the
    file holds 0, the relocation the address), 16-byte entries {test, page} or 24 {test, page, float seconds}."""
    from .screen_time import _Elf64
    e = _Elf64(bytes(elf_bytes))
    out = []
    for k in range(t["count"]):
        va = t["table"] + t["size"] * k
        if e.off(va + t["size"] - 1) is None:
            break
        test, page = e.u64(va) or 0, e.u64(va + t["page_at"]) or 0
        secs = 0.0
        if t["size"] >= 24:
            secs = struct.unpack("<f", struct.pack("<I", e.u32(va + 16) or 0))[0]
        p = Page(entry=k, page=page, test=test, seconds=secs if 0 < secs < 600 else 0.0)
        p.name = (_a64_page_name(e, page, champion_fns, names) if page else "") or "Game screen %d" % (k + 1)
        out.append(p)
    # the stub pages of one screen kind (Star Wars ELG 1.10's twelve tutorial clips, one function each with the
    # clip's number) read the same: each says which of them it is
    seen = {}
    for p in out:
        seen.setdefault(p.name, []).append(p)
    for name, ps in seen.items():
        if len(ps) > 1 and not name.startswith(("Game screen", "High score")):
            for n, p in enumerate(ps, 1):
                p.name = "%s %d" % (name, n)
    return out


def read_pages(elf_bytes, prof, clip_names=()):
    """The game's attract pages in table order (:class:`Page`), read off its program with ``prof``'s port lines."""
    from . import mode_project as MP
    from .portchallenge import Elf
    t = port_table(prof)
    if t is None:
        return []
    try:
        sites = MP.read_port(MP.port_path(prof))["site"]
    except (OSError, MP.ModeProjectError):
        sites = {}
    champion_fns = set()
    for name, s in sites.items():
        if name.startswith("challenge_pages_") or name in ("challenge_page", "challenge_list_page",
                                                            "challenge_score_entry"):
            addr = s[0] if isinstance(s, (tuple, list)) else s
            if isinstance(addr, int):
                champion_fns |= {addr, addr - 4}
    names = set(clip_names or ())
    if bytes(elf_bytes[4:5]) == b"\x02":                        # PAD-1328: ELFCLASS64, a Spike 3 program
        return _read_pages_a64(elf_bytes, t, champion_fns, names)
    e = Elf(elf_bytes)
    out = []
    for k in range(t["count"]):
        va = t["table"] + t["size"] * k
        if e.off(va + t["size"] - 1) is None:
            break
        test, page = e.word(va), e.word(va + t["page_at"])
        secs = 0.0
        if t["size"] > 8:
            secs = struct.unpack("<f", struct.pack("<I", e.word(va + 8)))[0]
        p = Page(entry=k, page=page, test=test, seconds=secs if 0 < secs < 600 else 0.0)
        p.name = _page_name(e, page, champion_fns, names) or "Game screen %d" % (k + 1)
        out.append(p)
    return _score_runs(out)


def _score_runs(pages, least=4, widest=0x400):
    """PAD-1407: the high score and champion screens of a build whose port names no champion page. The game makes
    them one per category from a template: a run of entries whose page functions (and tests) are the same size, so
    they lie evenly spaced (Uncanny X-Men LE 0.98: entries 23-41, 0x74 apart - GRAND CHAMPION, HIGH SCORE #1-#4, the
    champions, emulator census), or stubs of one each laid out downwards with one test (Foo Fighters LE 1.04: 8 bytes
    apart; Star Wars LE 1.31: 16, its first five just beside the run). Such a run's pages whose program name says
    nothing of them (:func:`_weak`) are named as the champion pages are."""
    weak = _weak(pages)
    k = 0
    while k < len(pages):
        j = k
        step = pages[k + 1].page - pages[k].page if k + 1 < len(pages) else 0
        if 0 < abs(step) <= widest and pages[k].test:
            tstep = pages[k + 1].test - pages[k].test
            while (j + 1 < len(pages) and pages[j + 1].page - pages[j].page == step and pages[j + 1].test
                   and pages[j + 1].test - pages[j].test == tstep):
                j += 1
        if j - k + 1 >= least:
            run = pages[k:j + 1]
            if abs(step) <= 0x40:       # stubs: the category's others lie just beside (Star Wars LE 1.31: 14-18)
                lo, hi, pad = min(p.page for p in run), max(p.page for p in run), 8 * abs(step)
                run = [p for p in pages if lo - pad <= p.page <= hi + pad]
            for p in run:
                if p in weak:
                    p.name = "High score / champion page"
            k = j + 1
        else:
            k += 1
    return pages


NO_BANK = ("%s keeps its clips in a way the app cannot add to yet, so this game's attract screens cannot take "
           "items of your own.")


def _bank_refusal(card, prof):
    """Why the scene the items' clips go into (the attract video element's own on a clip v2 title, else the video
    bank) cannot take them on ``card``, or ``""``."""
    from . import engine as E, mode_write as MW, video_bank as VB
    from . import clip_variants as CV
    from . import spike3
    clip = (port_table(prof) or {}).get("video_clip") or ""

    def check(reader):
        scene = element_scene(reader, prof.game_dir, clip) if clip else CV.attract_scene(prof)
        node = MW.lookup(reader, scene) if scene else None
        if node is None:
            return NO_BANK % prof.label
        VB.parse_scene(bytes(reader.read_file_bytes(node)))
        return ""
    try:
        # parity: dispatch, each era has its own card reader, Spike 3 is encrypted
        if spike3.is_spike3_card(card):                 # PAD-1328: its games partition, opened with the user's key
            from . import spike3_card
            from .ext4 import Ext4Reader
            vol = spike3_card.open_games(card)
            try:
                return check(Ext4Reader(vol, 0, vol.size))
            finally:
                getattr(vol, "close", lambda: None)()
        with open(card, "rb") as f:
            reader, _fw, _img = E._locate(f, E._linux_partitions(card))
            why = check(reader)
            if why:
                return why
    except VB.VideoBankError:
        return NO_BANK % prof.label
    except Exception:                                   # noqa: BLE001 - an unreadable card: the build says
        return ""
    return ""


def project_refusal(project, prof=None):
    """Why the card this project was made from cannot take attract items (read with :func:`project_pages`, cached
    with them), or ``""``."""
    project_pages(project, prof)
    return _CARD_WHY.get(os.path.abspath(project), "")


_CARD_WHY = {}


def project_image(project):
    """The card image to read this project's game off: the one it was extracted from, else (PAD-2350: moved or
    renamed since) the newest card the app built from it, in the project's ``build`` folder. ``""`` with neither."""
    from . import mode_project as MP
    got = MP.project_card(project)
    card = (getattr(got, "image", "") if got is not None else "") or ""
    if card and os.path.isfile(card):
        return card
    built = []
    try:
        with os.scandir(os.path.join(project, "build")) as entries:
            for f in entries:
                if f.name.lower().endswith((".raw", ".img")) and f.is_file():
                    st = f.stat()
                    if st.st_size > 1 << 30:            # a card, not a part of one still being written
                        built.append((st.st_mtime, f.path))
    except OSError:
        return ""
    return max(built)[1] if built else ""


def project_pages(project, prof=None):
    """The game's attract pages for a project, read from the card it was extracted from (cached by the program's
    hash in the title cache), or ``[]`` when the card is not on this PC. Whether the card's clip scene can take the
    items is read with them (:func:`project_refusal`)."""
    import hashlib
    import json
    from . import title_reader as TR, clip_variants as CV
    prof = prof or CV.project_title(project)
    if prof is None:
        return []
    card = project_image(project)
    if not card:
        return []
    cache = os.path.join(TR.cache_dir("attract"), "%s.json" % CV.title_key(prof))
    key = "%s|%d|%d" % (card, os.path.getsize(card), int(os.path.getmtime(card)))
    try:
        with open(cache, encoding="utf-8") as f:
            got = json.load(f)
        if got.get("key") == key and got.get("v") == 4:
            _CARD_WHY[os.path.abspath(project)] = got.get("why", "")
            return [Page(**p) for p in got["pages"]]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        _g, _v, elf = TR.game_program(card)
    except Exception:                                   # noqa: BLE001 - no card, no names
        return []
    if _g and prof.game_dir and _g != prof.game_dir and os.path.dirname(card) == os.path.join(project, "build"):
        return []                                       # PAD-2350: a card of another game left in the build folder
    names = {os.path.splitext(os.path.basename(r))[0] for r in CV.manifest(project)}
    names |= {n.split("_", 1)[-1] for n in names}
    pages = read_pages(elf, prof, names)
    try:
        name_from_scenes(card, elf, prof, pages)
    except Exception:                                   # noqa: BLE001 - the program's names stay
        pass
    why = _bank_refusal(card, prof) if pages else ""
    _CARD_WHY[os.path.abspath(project)] = why
    try:
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "w", encoding="utf-8") as f:
            json.dump({"v": 4, "key": key, "sha1": hashlib.sha1(elf).hexdigest(), "why": why,
                       "pages": [p.__dict__ for p in pages]}, f)
    except OSError:
        pass
    return pages


# ---- making the clips ------------------------------------------------------------------------------------------
def reference_slot(project, prof):
    """``(slot rel, info)``: the bank clip of the project whose picture is the biggest - the format every item is
    made into - or ``(None, None)``. PAD-1415: the clips of the scene the items go in (the port's attract_bank, where
    it has one: Walking Dead Remastered's play bank clips are a mid-screen box, and an item made in their shape was
    squeezed into a pillar on its full-screen attract bank); the bank's when the project has none of those. PAD-2680:
    the game's own clip is measured, not a replacement of it: one that went on bigger made every item that big."""
    from . import clip_variants as CV
    from ...core import staged_originals
    from ...core.video import detect_video_info
    best = (None, None, 0)
    scene = CV.attract_scene(prof)
    own = scene[:-len("scene.radium")] + "scene.assets/"
    bank = own if own != CV.bank_assets(prof) and any(
        c.startswith(own) for c in CV.manifest(project).values()) else CV.bank_assets(prof)
    for rel, card in sorted(CV.manifest(project).items()):
        if not card.startswith(bank):
            continue
        path = os.path.join(project, *rel.split("/"))
        if not os.path.isfile(path):
            continue
        info = detect_video_info(staged_originals.snapshot_path(project, rel) or path)
        if not info:
            continue
        area = int(getattr(info, "width", 0) or 0) * int(getattr(info, "height", 0) or 0)
        if area > best[2]:
            best = (rel, info, area)
        if area >= 1360 * 768:
            break
    return best[0], best[1]


def _ffmpeg():
    from ...core.audio import find_ffmpeg
    f = find_ffmpeg()
    if not f:
        raise AttractError("ffmpeg was not found, so the attract items cannot be made into clips")
    return f


def text_card(text, out_png, w, h):
    """A text card: the lines centred, white on black, as big as fit."""
    from PIL import Image, ImageDraw
    from .mode_assets import _fit_font
    img = Image.new("RGB", (w, h), (0, 0, 0))
    d = ImageDraw.Draw(img)
    lines = [l for l in clean_text(text).split("\n")] or [" "]
    size = int(h / (len(lines) + 1.2))
    font = min((_fit_font(d, l or " ", int(w * 0.9), size) for l in lines), key=lambda f: f.size)
    lh = int(font.size * 1.25)
    y = (h - lh * len(lines)) // 2
    for l in lines:
        tw = d.textlength(l, font=font)
        d.text(((w - tw) / 2, y), l, font=font, fill=(255, 255, 255))
        y += lh
    img.save(out_png)
    return out_png


def _rgb(v):
    v = _hex(v, "#000000")
    return tuple(int(v[i:i + 2], 16) for i in (1, 3, 5))


def _open_picture(path, want=None):
    """PAD-1843: a picture of the look, whole, RGB or RGBA (a JPEG read at no more than about *want* (w, h) of size,
    for the editor's quick preview)."""
    from PIL import Image
    im = Image.open(path)
    if want and getattr(im, "format", "") == "JPEG":
        im.draft("RGB", (want[0] * 2, want[1] * 2))
    im.load()
    from PIL import ImageOps
    try:
        im = ImageOps.exif_transpose(im)               # a phone photo stands the way it was taken
    except Exception:                                   # noqa: BLE001 - a broken EXIF block: as it is
        pass
    return im.convert("RGBA" if ("A" in im.getbands() or "transparency" in im.info) else "RGB")


def _placed(im, pic):
    """A picture turned (clockwise) and then cropped as *pic* says."""
    from PIL import Image
    turn = int(pic.get("turn") or 0)
    if turn:
        im = im.transpose({90: Image.ROTATE_270, 180: Image.ROTATE_180, 270: Image.ROTATE_90}[turn])
    crop = pic.get("crop")
    if crop:
        l, t, r, b = crop
        w, h = im.size
        box = (int(w * l / 100), int(h * t / 100), w - int(w * r / 100), h - int(h * b / 100))
        if box[2] - box[0] >= 2 and box[3] - box[1] >= 2:
            im = im.crop(box)
    return im


def _into(canvas, im, box, fill):
    """*im* drawn in *box* of *canvas*: whole and centred (bars of the background), or filling it, edges cut."""
    from PIL import Image, ImageOps
    x0, y0, x1, y1 = [int(v) for v in box]
    bw, bh = max(1, x1 - x0), max(1, y1 - y0)
    if fill:
        im = ImageOps.fit(im, (bw, bh), Image.LANCZOS)
    else:
        k = min(bw / im.width, bh / im.height)
        im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.LANCZOS)
    x, y = x0 + (bw - im.width) // 2, y0 + (bh - im.height) // 2
    canvas.paste(im, (x, y), im if im.mode == "RGBA" else None)


def _grid(n, box, gap):
    """*n* (1..4) boxes laid out in *box*: one; two side by side (on top of each other in a tall space); three in a
    row (a column when tall); four two by two."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    if n <= 1:
        return [box]
    if n == 4:
        cw, ch = (w - gap) / 2, (h - gap) / 2
        return [(x0 + c * (cw + gap), y0 + r * (ch + gap), x0 + c * (cw + gap) + cw, y0 + r * (ch + gap) + ch)
                for r in (0, 1) for c in (0, 1)]
    if w >= h:
        cw = (w - gap * (n - 1)) / n
        return [(x0 + k * (cw + gap), y0, x0 + k * (cw + gap) + cw, y1) for k in range(n)]
    ch = (h - gap * (n - 1)) / n
    return [(x0, y0 + k * (ch + gap), x1, y0 + k * (ch + gap) + ch) for k in range(n)]


def _look_font(path, size):
    from PIL import ImageFont
    from .mode_assets import _font
    if path:
        try:
            return ImageFont.truetype(path, size)
        except Exception:                               # noqa: BLE001 - gone or not a font: the app's own, said
            pass
    return _font(size)


def font_name(path):
    """PAD-1843: a font file's own name ("Impact", "Arial Bold"), or its file name when it does not read."""
    try:
        from PIL import ImageFont
        fam, style = ImageFont.truetype(path, 20).getname()
        return fam if not style or style.lower() in ("regular", "normal") else "%s %s" % (fam, style)
    except Exception:                                   # noqa: BLE001
        return os.path.splitext(os.path.basename(path))[0]


def render_card(it, out_png, w, h, quick=False):
    """PAD-1843: the photo or text card *it* drawn with its look at *w* x *h* into *out_png*: ``(out_png, [the files
    of the look that are not on this PC or do not read, drawn without])``. *quick*: the editor's preview (JPEGs read
    at a reduced size)."""
    from PIL import Image, ImageDraw
    lk = dict(DEFAULT_LOOK, **(it.look or {}))
    want = (w, h) if quick else None
    missing = []

    def picture(path):
        if not path or not os.path.isfile(path):
            missing.append(path)
            return None
        try:
            return _open_picture(path, want)
        except Exception:                               # noqa: BLE001 - said, drawn without
            missing.append(path)
            return None

    img = Image.new("RGB", (w, h), _rgb(lk["bg"]))
    if lk.get("bg_file"):
        bg = picture(lk["bg_file"])
        if bg is not None:
            _into(img, bg, (0, 0, w, h), True)
    pics = [(p, picture(p["file"])) for p in it.pictures()]
    pics = [(p, im) for p, im in pics if im is not None]
    lines = [l for l in clean_text(it.text).split("\n")] if it.kind == "text" else []
    area = (0, 0, w, h)
    font, lh = None, 0
    if lines:
        k = LOOK_SIZES.get(lk["size"], 1.0)
        beside = pics and lk["place"] in ("top", "bottom")
        size = int(h / (len(lines) + 1.2) * k * (0.5 if beside else 1.0))
        d = ImageDraw.Draw(img)
        from .mode_assets import _fit_font as _fit
        fits = []
        for l in lines:
            s0 = size
            while s0 > 12:
                f = _look_font(lk.get("font"), s0)
                if d.textlength(l or " ", font=f) <= w * 0.9:
                    break
                s0 -= max(2, s0 // 20)
            fits.append(max(12, s0))
        font = _look_font(lk.get("font"), min(fits))
        lh = int(font.size * 1.25)
        block = lh * len(lines)
        if beside:
            band = block + int(h * 0.06)
            area = (0, band, w, h) if lk["place"] == "top" else (0, 0, w, h - band)
    gap = int(w * 0.015) if len(pics) > 1 else 0
    pad = gap if len(pics) > 1 else 0
    boxes = _grid(len(pics), (area[0] + pad, area[1] + pad, area[2] - pad, area[3] - pad), gap)
    for (p, im), box in zip(pics, boxes):
        _into(img, _placed(im, p), box, bool(p.get("fill")))
    if lines:
        d = ImageDraw.Draw(img)
        block = lh * len(lines)
        if pics and lk["place"] == "top":
            y = (area[1] - block) // 2
        elif pics and lk["place"] == "bottom":
            y = area[3] + (h - area[3] - block) // 2
        elif lk["place"] == "top":
            y = int(h * 0.06)
        elif lk["place"] == "bottom":
            y = h - block - int(h * 0.06)
        else:
            y = (h - block) // 2
        over = bool(lk.get("bg_file") and not missing) or (pics and lk["place"] == "middle")
        fill = _rgb(lk["color"])
        dark = sum(fill) > 384
        for l in lines:
            tw = d.textlength(l, font=font)
            kw = {"stroke_width": max(2, font.size // 16), "stroke_fill": (0, 0, 0) if dark else (255, 255, 255)} \
                if over else {}
            d.text(((w - tw) / 2, y), l, font=font, fill=fill, **kw)
            y += lh
    img.save(out_png)
    return out_png, missing


def still_clip(image, seconds, out, w, h, ffmpeg=None):
    """A still picture as a clip of ``seconds`` at ``w`` x ``h`` (fitted, black bars), 30 frames a second."""
    ff = ffmpeg or _ffmpeg()
    vf = ("scale=%d:%d:force_original_aspect_ratio=decrease,pad=%d:%d:(ow-iw)/2:(oh-ih)/2:black,format=yuv420p"
          % (w, h, w, h))
    from .mode_assets import clean_still
    try:                                                # PAD-1192: a picture ffmpeg cannot decode loops forever
        still = clean_still(image, out + ".still.png")
    except ValueError as e:
        raise AttractError(str(e)) from None
    cmd = [ff, "-y", "-v", "error", "-loop", "1", "-i", still, "-t", "%d" % seconds, "-r", "30", "-vf", vf,
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-an", out]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, creationflags=_NO_WINDOW)
    finally:
        try:
            os.remove(still)
        except OSError:
            pass
    if r.returncode or not os.path.isfile(out):
        raise AttractError("%s could not be made into a clip: %s" % (os.path.basename(image),
                                                                      (r.stderr or "").strip()[-200:]))
    return out


def clip_ms(own, seconds, in_set):
    """How long a clip item stays up, in ms: the clip's own length *own* (seconds; 0 when it cannot be read), or the
    item's *seconds* when that is shorter, within the most an item (*in_set*: a flipper code set's) may stay."""
    ms = int(1000 * (min(own, seconds) if seconds and own else own or seconds or 5))
    return max(500, min((CODE_SECONDS if in_set else MAX_SECONDS) * 1000, ms))


def clip_seconds(path):
    from ...core.video import detect_video_info
    info = detect_video_info(path)
    d = float(getattr(info, "duration", 0) or 0) if info else 0.0
    return d


def _stage(project, rel, info, src, out, cancel=None):
    """``src`` made into slot ``rel``'s format (as its replacement would be: the project's colour profile, never cut
    to the slot's length) at ``out``. PAD-1939: kept from the build before when nothing it is made from changed
    (:data:`STAGED_NAME`): every build converted the whole of every clip again, 8 minutes of a Godzilla build with a
    flipper code set of 14 long clips."""
    from ...core import video_slots as VS
    from ...core import staged_originals
    pristine = staged_originals.snapshot_path(project, rel) or os.path.join(project, *rel.split("/"))
    ext = os.path.splitext(pristine)[1].lower()
    try:
        from ...core import colour_profile
        colour = colour_profile.active(project)
    except Exception:                                   # noqa: BLE001 - no profile then
        colour = None
    target = VS.VideoSlot(rel_path="%s#attract" % rel, abs_path=out, ext=ext, info=info,
                          size=os.path.getsize(pristine), probed=True)
    rate = VS._clip_bitrate(pristine)
    from ...core import staged_changes
    from .clip_variants import _sharpen
    want = _sharpen(project, (staged_changes.peek(project) or {}).get("video_sharpen"), rel, src, target, False)
    recipe = VS.StagedCache.recipe(target, src, pristine, attract=1, rate=round(rate or 0),
                                   colour=colour.key() if colour is not None else "",
                                   **({"sharpen": want.rev} if want else {}))
    kept = _staged_kept(project)
    key = os.path.basename(out)
    if recipe and _staged_fresh(kept.get(key), recipe, out) and _slot_sized(out, info):
        return out
    ok, detail = VS.stage_replacement(target, src, trim_to_length=False, no_conversion=False, cancel_cb=cancel,
                                      match_bitrate=rate, **({"colour": colour} if colour is not None else {}),
                                      **({"sharpen": want} if want else {}))
    if not ok:
        kept.pop(key, None)
        _staged_save(project, kept)
        raise AttractError("%s could not be made into the game's clip format: %s" % (os.path.basename(src), detail))
    try:
        st = os.stat(out)
        kept[key] = {"recipe": recipe, "size": st.st_size, "mtime_ns": st.st_mtime_ns}
        if build_encoder.made_by(detail):
            kept[key]["enc"] = "gpu"
        if want and want.failed:
            del kept[key]                               # made plainly: the next build tries again
    except OSError:
        kept.pop(key, None)
    _staged_save(project, kept)
    return out


#: PAD-1939: what each ``item<k>`` clip in :data:`CACHE_DIR` was made from (:meth:`.video_slots.StagedCache.recipe`)
STAGED_NAME = "staged.json"


def _staged_kept(project):
    import json
    try:
        with open(os.path.join(project, CACHE_DIR, STAGED_NAME), encoding="utf-8") as f:
            data = json.load(f)
        return dict(data.get("items") or {}) if isinstance(data, dict) and data.get("v") == 1 else {}
    except (OSError, ValueError):
        return {}


def _staged_fresh(entry, recipe, out):
    if not isinstance(entry, dict) or entry.get("recipe") != recipe:
        return False
    if not build_encoder.usable_entry(entry):
        return False
    try:
        st = os.stat(out)
    except OSError:
        return False
    return st.st_size == entry.get("size") and st.st_mtime_ns == entry.get("mtime_ns")


def _slot_sized(out, info):
    """Whether the kept clip *out* has the slot's picture size. PAD-2680: a build that measured a bigger replacement
    left clips at 1794x1012, and the recipe is the same for them: a real Spike 2 ran out of video memory on that size."""
    if not info:
        return True
    from ...core.video import detect_video_info
    own = detect_video_info(out)
    return bool(own) and abs(int(own.width) - int(info.width)) < 2 and abs(int(own.height) - int(info.height)) < 2


def _staged_save(project, kept):
    import json
    path = os.path.join(project, CACHE_DIR, STAGED_NAME)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"v": 1, "items": kept}, f, sort_keys=True)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


@dataclass
class AttractBuild:
    bank: bytes                 # the scene the clips went into, rewritten (``scene``: its card path)
    new: list
    cfg: str
    lines: list
    items: list
    scene: str = ""
    code_items: list = field(default_factory=list)      # PAD-1746: the flipper code's set, as it went on
    reused: list = field(default_factory=list)          # Simon (2026-12-05): clips a card already had, refilled


#: Simon (2026-12-05): which item the last Write made into which clip (the project's own, never on a card)
BUILT_NAME = "built.json"


def _record_clips(project, rec, plays):
    """Write which of *rec*'s items (round and set, by their place in its lists) became which ``PadAttract<k>``."""
    import json
    out = []
    for k, (it, in_set) in enumerate(plays, 1):
        pool = rec.code_items if in_set else rec.items
        at = next((n for n, x in enumerate(pool) if x is it), None)
        if at is None:
            at = next((n for n, x in enumerate(pool) if x == it), None)
        if at is not None:
            out.append({"set": bool(in_set), "at": at, "clip": CLIP_NAME % k})
    try:
        path = os.path.join(project, CACHE_DIR, BUILT_NAME)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1)
    except OSError:
        pass


#: where a card's settings carry the attract items' sounds (in the project after a restore)
SOUNDS_DIR = "Attract sounds"


def settings_for_card(project, raw):
    """Simon (2026-12-05: "Standard - able to extract the card and reform"): ``(record, files)`` - the sidecar's
    attract record *raw* as a card's settings carry it: every item that went on the card as its own clip there
    (``@clip/PadAttract<k>``, the clip an Extract of the card gives back), a photo's or text card's look and words
    already drawn into that clip; *files* ``[(project rel, file)]`` each item's sound as the card plays it (Simon:
    "Carry the sounds"), the WAV the Write made of it."""
    import json
    if not isinstance(raw, dict):
        return raw, []
    try:
        waves = dict(sound_wavs(project))
    except Exception:                                   # noqa: BLE001 - no sounds then
        waves = {}
    files = []
    try:
        with open(os.path.join(project, CACHE_DIR, BUILT_NAME), encoding="utf-8") as f:
            built = json.load(f)
    except (OSError, ValueError):
        built = []
    out = {k: v for k, v in raw.items() if k not in ("items", "code")}
    items, code_items = [], []
    for b in built:
        pool = ((raw.get("code") or {}).get("items") if b.get("set") else raw.get("items")) or []
        at = b.get("at")
        if not isinstance(at, int) or not 0 <= at < len(pool) or not isinstance(pool[at], dict):
            continue
        src = pool[at]
        secs = src.get("seconds")
        if src.get("kind") in ("photo", "text") and not secs:
            secs = DEFAULT_SECONDS.get(src.get("kind"), 5)
        item = {"kind": "clip", "file": "@clip/" + str(b.get("clip")), "seconds": secs or 0}
        sid = (SOUND_SET + 1 + at) if b.get("set") else (1 + at)
        wav = waves.get(sid)
        if src.get("sound") and wav and os.path.isfile(wav):
            rel = "%s/%s.wav" % (SOUNDS_DIR, str(b.get("clip")))
            files.append((rel, wav))
            item["sound"] = os.path.join(project, *rel.split("/"))
        if not b.get("set"):
            item.update({k: src[k] for k in ("entry", "where") if k in src})
        (code_items if b.get("set") else items).append(item)
    out["items"] = items
    if isinstance(raw.get("code"), dict):
        out["code"] = dict({k: v for k, v in raw["code"].items() if k != "items"}, items=code_items)
    return out, files


def cfg_text(entries, champions=True, hidden=(), code=None, only=False):
    """``attract.cfg``: ``entries`` = ``[(entry, where, clip name, ms[, sound id]), ...]`` in play order; ``hidden``: the game's
    own screens (entries) taken off (PAD-1407). PAD-1746: ``code`` = ``(entry, "LLRR", (left, right, action), [(clip
    name, ms), ...], loop)``, the flipper code and its set; ``only``: the card carries no modes."""
    out = ["# PAD-782: the owner's attract items (pad_mode_runtime.c attract items)"]
    if only:
        out.append("only")
    if not champions:
        out.append("champions off")
    out += ["hide %d" % e for e in sorted(set(hidden))]
    # PAD-1747: an item's sound id as a 6th field (a set clip's as a 4th); none: silent
    out += ["item %d %s %s %d" % tuple(e[:4]) + (" %d" % e[4] if len(e) > 4 and e[4] else "") for e in entries]
    if code:
        entry, keys, (left, right, action), clips, loop = code
        out.append("code %d %s" % (entry, keys))
        out.append("code_keys %d %d %d" % (left, right, action or 0))
        if not loop:
            out.append("code_loop off")
        out += ["code_item %s %d" % tuple(c[:2]) + (" %d" % c[2] if len(c) > 2 and c[2] else "") for c in clips]
    return "\n".join(out) + "\n"


def hidden_words(hidden):
    """``[0, 1, 2, 5]`` -> ``"screens 1-3, 6"`` (the page counts screens from 1)."""
    runs, out = [], []
    for e in sorted(set(hidden)):
        if runs and runs[-1][1] == e - 1:
            runs[-1][1] = e
        else:
            runs.append([e, e])
    for a, b in runs:
        out.append("%d" % (a + 1) if a == b else "%d-%d" % (a + 1, b + 1))
    return ("screen " if len(hidden) == 1 else "screens ") + ", ".join(out)


def element_scene(reader, game_dir, clip):
    """The card path (no leading slash) of the scene whose video library holds ``clip``: the attract video element's
    own scene on a clip v2 title, or None. Reads every scene of the game until one has it."""
    from . import video_bank as VB
    tag = struct.pack("<Q", len(clip)) + clip.encode("latin1")
    top = "/%s/assets/lcd/" % game_dir
    for path, _ino, node in reader.iter_regular_files(max_depth=12):
        if not path.endswith("/scene.radium") or not ("/" + path.lstrip("/")).startswith(top):
            continue
        raw = bytes(reader.read_file_bytes(node))
        if tag not in raw:
            continue
        try:
            if any(c.name == clip for c in VB.parse_scene(raw).library.entries):
                return path.lstrip("/")
        except VB.VideoBankError:
            continue
    return None


def build(project, prof, bank, out_dir, log=None, progress=None, cancel=None, rec=None, pages=None,
          read_card=None, find_scene=None, keys=None, only=False):
    """Every item made into a clip and added to ``bank`` (the title's bank scene, as the build has it so far), each
    clip copied to its card path under ``out_dir``, ``attract.cfg`` written there. None when the project asks
    nothing of the attract mode. Raises :class:`AttractError`. PAD-1746: ``keys`` = the game program's
    ``{"left", "right", "action"}`` switch ids (:func:`cabinet_buttons.switch_ids`) for the flipper code; ``only``:
    the card carries no modes."""
    from . import clip_variants as CV
    from . import video_bank as VB
    log = log or (lambda *a, **k: None)
    rec = load(project) if rec is None else rec
    if rec.empty():
        return None
    why = title_refusal(prof)
    if why:
        raise AttractError(why)
    count = port_table(prof)["count"]
    items = [i for i in rec.items if i.entry < count]
    hidden = [e for e in rec.hidden if e < count]
    for i in rec.items:
        if i.entry >= count:
            log("Attract items: %s is left out: the game has no screen %d" % (i.label(), i.entry + 1), "warning")
    gone = [i for i in items if i.kind != "text" and not os.path.isfile(i.file)]
    for i in gone:
        log("Attract items: %s is left out: the file is not on this PC any more" % i.label(), "warning")
    items = [i for i in items if i not in gone]
    code_items, code = _code_items(rec, keys or {}, count, log), None
    if hidden and len(hidden) >= count and not items:
        raise AttractError("every one of the game's attract screens is taken off and nothing of yours is shown in "
                           "their place; add a title card or a clip of your own, or show one of the game's screens")
    anchors = []
    for i in items:
        if i.entry not in anchors:
            anchors.append(i.entry)
    if len(anchors) > MAX_PAGES:
        raise AttractError("items follow %d of the game's screens; a card can carry items around %d"
                           % (len(anchors), MAX_PAGES))
    os.makedirs(out_dir, exist_ok=True)
    data = bank
    scene = CV.attract_scene(prof)
    if scene != CV.bank_scene(prof):
        # PAD-1415: the attract pages' own bank (the port's attract_bank), as the build has it so far
        data = read_card(scene) if read_card is not None else None
        if not data and (items or code_items):
            raise AttractError("the scene the game's attract clips play from (%s) was not found on the card" % scene)
    clip = port_table(prof).get("video_clip") or ""
    if clip and (items or code_items):
        # clip v2: the attract pages' own video element plays the items, from its own scene's library
        scene = find_scene(clip) if find_scene is not None else None
        data = read_card(scene) if scene and read_card is not None else None
        if not data:
            raise AttractError("the scene the game's attract clips play from (the one holding %s) was not found on "
                               "the card" % clip)
    new, entries, lines, code_clips, reused = [], [], [], [], []
    plays = [(it, False) for it in items] + [(it, True) for it in code_items]
    if plays:
        rel, info = reference_slot(project, prof)
        if rel is None:
            raise AttractError("the project has none of the game's clips to make the attract items like (extract "
                               "its videos first)")
        w, h = int(info.width), int(info.height)
        try:
            edit = VB.BankEdit(data)
        except VB.VideoBankError as e:
            raise AttractError("the game's video bank could not be read (%s)" % e) from None
        work = os.path.join(project, CACHE_DIR)
        os.makedirs(work, exist_ok=True)
        assets = scene[:-len("scene.radium")] + "scene.assets/"
        for k, (it, in_set) in enumerate(plays, 1):
            if cancel is not None and cancel():
                raise AttractError("cancelled")
            if progress is not None:
                progress(k - 1, len(plays), "Making attract item %d of %d..." % (k, len(plays)))
            name = CLIP_NAME % k
            # Simon (2026-12-05: "Standard - able to extract the card and reform"): a card an earlier build gave
            # attract items (one extracted with its settings, written again) - that clip's entry and file take this
            # one, as random clips do (clip_variants, PAD-862)
            reuse = name in edit
            src = it.file
            if it.kind in ("text", "photo") and it.look:            # PAD-1843: drawn with its look
                src, lost = render_card(it, os.path.join(work, "card%d.png" % k), w, h)
                for f in lost:
                    log("Attract items: %s is made without %s: the file is not on this PC any more or is not a "
                        "picture or font that reads" % (it.label(), os.path.basename(f) or "a file"), "warning")
            elif it.kind == "text":
                src = text_card(it.text, os.path.join(work, "text%d.png" % k), w, h)
            if it.kind in ("text", "photo"):
                src = still_clip(src, it.seconds, os.path.join(work, "still%d.mp4" % k), w, h)
                ms = it.seconds * 1000
            else:
                ms = clip_ms(clip_seconds(src), it.seconds, in_set)
            made = _stage(project, rel, info, src, os.path.join(work, "item%d%s" % (
                k, os.path.splitext(os.path.join(project, *rel.split("/")))[1].lower())), cancel=cancel)
            try:
                if reuse:
                    got = {"path": edit.set_size(name, os.path.getsize(made))}
                else:
                    got = edit.add(name, os.path.getsize(made))
            except VB.VideoBankError as e:
                raise AttractError("%s could not be added to the video bank (%s)" % (name, e)) from None
            card = assets + got["path"]
            dst = os.path.join(out_dir, *card.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(made, dst)
            (reused if reuse else new).append((card, dst))
            sid = sound_id(rec, it) if it.sound_source() else 0          # PAD-1747
            heard = ", with %s" % it.sound_label() if sid else ""
            if in_set:
                code_clips.append((name, ms, sid))
                lines.append("flipper code set: clip %d (%s, %.1f s%s)" % (len(code_clips), it.label(), ms / 1000.0,
                                                                           heard))
                continue
            entries.append((it.entry, it.where, name, ms, sid))
            lines.append("attract item %d (%s, %.1f s%s) %s the game's screen %d"
                         % (k, it.label(), ms / 1000.0, heard, it.where, it.entry + 1))
        try:
            data = edit.done()
        except VB.VideoBankError as e:
            raise AttractError("the attract items could not be added to the video bank (%s)" % e) from None
        if progress is not None:
            progress(len(plays), len(plays), "")
        _record_clips(project, rec, plays)
    if code_clips:
        action = int(keys.get("action") or 0)
        code = (CODE_ENTRY, rec.code, (int(keys["left"]), int(keys["right"]), action), code_clips, rec.code_loop)
        lines.append("flipper code %s (%s) in attract plays the set of %d; %s" % (
            rec.code, code_words(rec.code), len(code_clips),
            "the Action button ends it" + (", which plays round until then" if rec.code_loop else "")
            if action else "the game has no Action button: it ends after its last clip"))
        lines.append(CODE_INSIDER_WORDS.rstrip("."))
    if not rec.champions:
        lines.append("the modes' challenge champions are not shown in attract")
    if hidden:
        lines.append("%d of the game's %d attract screens taken off (%s)" % (len(hidden), count, hidden_words(hidden)))
    cfg = os.path.join(out_dir, CFG_NAME)
    with open(cfg, "w", encoding="utf-8", newline="\n") as f:
        f.write(cfg_text(entries, rec.champions, hidden, code=code, only=only))
    return AttractBuild(bank=data, new=new, cfg=cfg, lines=lines, items=items, scene=scene,
                        code_items=code_items if code else [], reused=reused)


def _code_items(rec, keys, count, log):
    """PAD-1746: the flipper code's set that can go on (its files still here), or [] with a warning why not."""
    if not rec.code_items:
        return []
    if len(rec.code) < CODE_MIN:
        log("Flipper code: the set is left out: the code needs at least %d flipper button presses" % CODE_MIN,
            "warning")
        return []
    if not keys.get("left") or not keys.get("right"):
        log("Flipper code: the set is left out: the app cannot tell which switches are this game's flipper buttons",
            "warning")
        return []
    if CODE_ENTRY >= count:
        return []
    out = []
    for i in rec.code_items:
        if i.kind != "text" and not os.path.isfile(i.file):
            log("Flipper code: %s is left out: the file is not on this PC any more" % i.label(), "warning")
            continue
        out.append(i)
    return out
