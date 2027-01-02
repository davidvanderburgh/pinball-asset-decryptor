"""Replace Audio tab: the Tk tab (gui/main_window.py ``_build_audio_tab`` and
the ``_audio_*`` methods it wires) on the web UI.

Everything the Tk tab decided stays decided here, in Python, by the same
core calls: the slot scan (``core.audio_slots``), the categories
(``core.audio_categories``), the change diff (``core.checksums`` +
``core.staged_originals``), the staged-changes sidecar
(``core.staged_changes`` + ``core.history_log``), folder matching
(``core.folder_match``), renames (``core.name_memory``), and the spectrogram
(``core.audio.render_spectrogram_png``).  The page renders the list and the
two preview panes and plays sound with its own ``<audio>`` elements; the
Python side tells it what to play (``audio_play`` / ``audio_stop`` events)
and it reports back when a clip ends on its own (sequential play).

Store namespace ``audio`` (what ``static/js/tabs/audio.js`` renders):

  folder, folder_note     the project folder mirror (path, or the note)
  ffmpeg_missing          the red ffmpeg banner
  scanning, empty         the scan state and the empty-list text
  rows                    the visible table rows (see :meth:`_refresh_list`)
  status                  "N of M slots changed  (K shown)  ·  still checking…"
  sel, cur                the selected slot rows, and the first one's state
  panes                   {orig, rep}: the two preview panes
  ...and the capability gates (col, level_cap, dups_cap, adv_cap, trim_visible)
"""

import copy
import csv
import os
import re
import sys
import threading
import time

#: PAD-494: the most music modes a project may have (mode 1 is the sounds as they are), and how
#: many the row menu offers before "Add a music mode…" ("need at least 4", the tester)
_MODES_MAX = 8
_MODES_SHOWN = 4
#: PAD-565: the most files one sound plays in turn, its own one included (sound_modes.TURN_MAX)
_TURNS_MAX = 16
#: PAD-638: the Replacement pane holds file k in turn as pseudo mode _TURN_BASE + k
#: (sound_modes.TURN_BASE), so the loudness box is that file's own
_TURN_BASE = 100


def _name_order(path):
    """PAD-1084: files picked together go in by name, numbers by value ("Song 2" before "Song 10")."""
    return [(0, int(t), "") if t.isdigit() else (1, 0, t)
            for t in re.split(r"(\d+)", os.path.basename(path).lower()) if t]


#: PAD-1005: the headers :func:`_memory_estimate` read for slots the scan had not, by (path, size,
#: modified): the tab reads a slot's format lazily, and a Deadpool card's 8,252 are mostly unread
_HEADERS = {}


def _header_info(path):
    from ...core import audio as _audio
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (path, st.st_size, st.st_mtime_ns)
    if key not in _HEADERS:
        if len(_HEADERS) > 50000:
            _HEADERS.clear()
        try:
            _HEADERS[key] = _audio.detect_audio_info(path)
        except Exception:                                   # noqa: BLE001
            _HEADERS[key] = None
    return _HEADERS[key]


def _memory_estimate(project, slots, modes, mturns, turns, assign, juke, uses=None, cut=False,
                     cut_rels=(), freed=0):
    """PAD-1005: :func:`...plugins.stern.memory_budget.estimate` for an Audio tab's project:
    *slots* ``[(rel, path, info)]``, *modes* ``{rel: {m: path}}``, *mturns* ``{rel: {m: [path,
    ...]}}``, *turns* ``{rel: [path, ...]}``, *assign* ``{rel: path}`` the replacements that keep
    their own length, *juke* the jukebox's songs. As the build plans it (``engine.
    _plan_sound_banks``): with music modes' files every sound a bank can hold goes into one, each
    at the slot's own channels, a file in turn cut to its slot's (or its mode file's) length, a
    longer replacement whole with the game's own recording out of ``image.bin``; a jukebox song
    stays in ``image.bin``; a game's own sound banks' sounds (``music_catNN_*``) count as those
    banks (PAD-1005: Deadpool, Metallica, D&D). *cut* (PAD-1741, "Cut to the original's
    length"): a music mode's file counts no longer than its slot's sound. *freed* (PAD-2685): the
    bytes the stock sounds left out of the game free in ``image.bin``."""
    from ...core import audio as _audio
    from ...core import card_paths
    from ...core import staged_originals
    from ...plugins.stern import memory_budget as _MB

    def dur(path):
        try:
            info = _audio.detect_audio_info(path)
            if info is not None and info.duration:
                return float(info.duration)
            return float(_audio.probe_duration(path) or 0.0)
        except Exception:                                   # noqa: BLE001
            return 0.0
    stock, chans, secs, vendor = 0, {}, {}, {}
    for rel, path, info in slots:
        orig = staged_originals.snapshot_path(project, rel)
        if orig and os.path.isfile(orig):
            info = _audio.detect_audio_info(orig) or info
        if info is None:                                    # (a header the scan has not read yet)
            info = _header_info(path)
        if info is None:
            continue
        ch = int(info.channels or 1)
        chans[rel], secs[rel] = ch, float(info.duration or 0.0)
        # (a game's own sound bank's sounds come out as music_catNN_*: that bank's, not
        # image.bin's; Deadpool Pro 1.16's add up to each image-scNN.bin's size)
        where = card_paths.audio_container(rel) or "image.bin"
        if where == "image.bin":
            stock += _MB.pcm_bytes(info.duration, ch)
        else:
            vendor[where] = vendor.get(where, 0) + _MB.pcm_bytes(info.duration, ch)
    banked, credit, grow = [], 0, 0
    # (a slot no sound request plays, *uses* ``{rel: [(request, name)]}``: the build keeps its
    # files in image.bin, and the game never plays them; Deadpool Pro 1.16's idx 2131)
    unplayed = {}

    def put(rel, name, nbytes):
        if uses is not None and rel in uses and not uses[rel]:
            unplayed[rel] = unplayed.get(rel, 0) + 1
            return nbytes
        banked.append((name, nbytes))
        return 0
    held = 0
    for rel, by in sorted(modes.items()):
        ch = chans.get(rel, 2)
        own = {}
        for m, f in sorted(by.items()):
            if f not in own:                                # (one file in two modes: one record)
                own[f] = dur(f)
                if (cut or rel in cut_rels) and secs.get(rel):
                    own[f] = min(own[f], secs[rel])
                held += put(rel, os.path.basename(f), _MB.pcm_bytes(own[f], ch))
            d = own[f]
            for t in (mturns.get(rel) or {}).get(m) or ():
                held += put(rel, os.path.basename(t), _MB.pcm_bytes(min(dur(t), d), ch))
    for rel, files in sorted(turns.items()):
        ch, room = chans.get(rel, 1), secs.get(rel, 0.0)
        for t in files:
            held += put(rel, os.path.basename(t), _MB.pcm_bytes(min(dur(t), room), ch))
    grow += held
    music = bool(banked or held) and bool(modes or turns)
    for rel, path in sorted(assign.items()):
        if rel not in secs:
            continue
        d, ch = dur(path), chans[rel]
        if d <= secs[rel] + 0.01:
            continue
        if music:                                           # (PAD-995: into a bank, whole)
            banked.append((os.path.basename(path), _MB.pcm_bytes(d, ch)))
            credit += _MB.pcm_bytes(secs[rel], ch)
        else:
            grow += _MB.pcm_bytes(d, ch) - _MB.pcm_bytes(secs[rel], ch)
    for f in juke:
        if f and os.path.isfile(f):
            grow += _MB.pcm_bytes(dur(f), 2)
    # PAD-1797: the attract items' sounds go into sound banks of their own (engine
    # _aclip_bank_entries), each as long as its item stays up and at its carrier's one channel (a
    # spoken word's request); an owner's meter read 2,040 of 2,182 MB while the Write refused
    # (in banks of their own, none of them held in a game: memory_budget.estimate)
    attract = _attract_sounds(project, dur)
    # PAD-1744: the banks image.bin can name on the project's card, the other limit Write has
    names = moved = None
    try:
        from ...plugins.stern import mode_project as _MP
        card = _MP.project_card(project)
        if card is not None and card.image and os.path.isfile(card.image):
            names = _MB.bank_names(card.image)
            moved = _MB.bank_names_moved(card.image)
    except Exception:                                       # noqa: BLE001 - left out
        names = moved = None
    est = _MB.estimate(max(0, stock - int(freed or 0)), banked, credit=credit, grow=grow, vendor=list(vendor.values()),
                       names=names, attract=attract, moved=moved)
    est["unplayed"] = [(os.path.basename(rel), n) for rel, n in sorted(unplayed.items())]
    return est
def _attract_sounds(project, dur):
    """PAD-1797: ``[(name, bytes)]`` the project's attract items' sounds as the Write builds them
    (:func:`...plugins.stern.attract_items.sound_wavs`): each cut to the time its item stays up, one
    record for a file and length two items share, mono as the carrier plays it. ``[]`` for none."""
    from ...plugins.stern import attract_items as _AI
    from ...plugins.stern import memory_budget as _MB
    try:
        rec = _AI.load(project)
        items = [] if rec.empty() else _AI.sound_items(rec)
    except Exception:                                       # noqa: BLE001 - left out
        return []
    out, seen = [], set()
    for sid, it in items:
        src = it.sound_source()
        try:
            if it.kind == "clip":
                ms = _AI.clip_ms(_AI.clip_seconds(it.file), it.seconds, sid > _AI.SOUND_SET)
            else:
                most = _AI.CODE_SECONDS if sid > _AI.SOUND_SET else _AI.MAX_SECONDS
                ms = 1000 * max(1, min(most, it.seconds or most))
        except Exception:                                   # noqa: BLE001
            continue
        key = (os.path.abspath(src), int(ms))
        if key in seen:
            continue
        seen.add(key)
        out.append((os.path.basename(src), _MB.pcm_bytes(min(dur(src), ms / 1000.0), 1)))
    return out


#: PAD-638: music mode m's own file k in turn is pseudo mode _MODE_TURN_BASE + m * 20 + k
#: (sound_modes.mode_turn)
_MODE_TURN_BASE = 1000
#: PAD-641: the most sounds the flipper buttons play in attract (sound_modes.ATTRACT_MAX)
_ATTRACT_MAX = 16
#: PAD-641 round 2: the times between two of them the menu offers (sound_modes.ATTRACT_GAPS)
_ATTRACT_GAPS = (0, 10, 30, 60, 120, 300)


def _gap_words(s):
    """A time between two flipper sounds in words: "30 seconds", "1 minute", "2 minutes"."""
    s = int(s)
    if s and s % 60 == 0:
        return "1 minute" if s == 60 else "%d minutes" % (s // 60)
    return "1 second" if s == 1 else "%d seconds" % s


#: PAD-641: what the Attract flipper sounds button says it does
_ATTRACT_TIP = ("Sounds the machine plays when a flipper button is pressed in attract mode (no game "
                "being played), one after another, in place of the game's own sound there. Each "
                "is played for at most the length of the game sound it rides on.")

#: PAD-945: what the Sounds on shots button and window say they do
_SHOT_TIP = ("Sounds the machine plays when a shot is hit while one of the game's modes runs: "
             "pick the mode, the shot and the sound (one of the game's own, or a file of yours). "
             "A shot can have a sound for each color its light shows (a mode whose lit shots "
             "change color with each level, say): the color it was lit when it was hit picks the "
             "sound. A sound plays whole, and a hit while the last one still plays adds no other. "
             "Write puts them on the card.")
#: PAD-2134: the same, on a maker whose shot lights PAD does not read
_SHOT_TIP_PLAIN = ("Sounds the machine plays when a shot is hit while one of the game's modes runs: "
                   "pick the mode, the shot and the sound (one of the game's own, or a file of yours). "
                   "A sound plays whole, and a hit while the last one still plays adds no other. "
                   "Write puts them on the card.")
#: PAD-945: the most of them (sound_modes.SHOT_MAX)
_SHOT_MAX = 32

from ...core import audio_balance, audio_profile
from .. import compat, see_in_game
from ..shellx_common import open_dialog, reveal_menu_label, reveal_picked
from ..find_originals import FindOriginalsMixin
from ..live_extract import WAITING, LiveExtractMixin
from ..mix_desk import MixDeskMixin
from ..song_cut import SongCutMixin
from ..sound_maker_ui import SoundMakerMixin
from ..split_song import SplitSongMixin
from .base import TabService, rpc
from ..testcard_tags import TestTagMixin
from ..list_pick import ListPickMixin
from ..picture_index import ContentSearchMixin, SoundIndex
from ..voice_studio import VoiceStudioMixin
from ..translate import TranslateCalloutsMixin
from ..voices import VoicesMixin
from ..undo_steps import NONE, SavedSteps, names_of, pick_words, put_entries

#: The tail the count line wears while the change diff runs.
_CHANGE_SCAN_NOTE = "  ·  still checking…"
#: Row id prefix of a "Group duplicates" parent row.
_GROUP = "::dupgrp::"
_NOT_ON_CARD_MARK = "⚠ not on this card"
_NO_PROJECT_NOTE = "(no project yet — extract into one on the Extract tab)"

_TYPE_KEYS = {"Music": "music", "Sound FX": "sfx", "Callouts": "callouts",
              "Other": "other"}
_CAT_DISP = {"music": "Music", "sfx": "Sound FX", "callouts": "Callouts"}

#: PAD-635: the Requests column's heading tip, and how many requests a cell's
#: tip names before it says how many more there are
_NO_LOST_MODES = (
    "No lost music modes were found.\n\nThe app looked in this project's settings and in its log. "
    "If the sounds had music modes in another project folder, open that folder and look there.\n\n"
    "A card you built with the music modes can bring them back too: extract that card into a new "
    "folder and look at its sounds.")
_REQ_TIP = ("How many of the game code's sound requests play this sound. The "
            "game's code asks for a sound by its request number, and each "
            "request plays one or more sounds. None = no request plays it: "
            "the game program never asks for it, so it is most likely a "
            "leftover the game does not use. Click the heading to sort by it.")
_REQ_TIP_MAX = 12


def _uses_lines(uses):
    """The Requests cell's tip: the requests that play a sound, by number and
    Sound Test name."""
    if not uses:
        return ["No sound request in the game's code plays this sound: the "
                "game program never asks for it, so it is most likely a "
                "leftover the game does not use."]
    lines = ["Played by %d of the game code's sound requests:" % len(uses)
             if len(uses) > 1 else
             "Played by one of the game code's sound requests:"]
    lines += ["#%d%s" % (r, "  " + n if n else "")
              for r, n in uses[:_REQ_TIP_MAX]]
    if len(uses) > _REQ_TIP_MAX:
        lines.append("and %d more" % (len(uses) - _REQ_TIP_MAX))
    return lines


def _song_name(rel, secs):
    """A sound as a song's tip names it: its file's name and length (PAD-1542)."""
    return "%s (%.1f s)" % (os.path.splitext(os.path.basename(rel))[0], secs or 0.0)


def _song_cells(rel, parts):
    """PAD-1542: row *rel*'s song-in-parts badge (``sp`` its words, ``spn`` how many parts the
    song has) and tip (``sp_tip``), off *parts* (every row's
    :meth:`.registry.Manufacturer.sound_song_parts`: the pieces a sound's song plays with it,
    or the songs' music it is a piece of).  A replacement for a song's music plays in place of
    the whole song: Write leaves its other pieces out, except those the game also plays in
    other sounds."""
    sp = parts.get(rel) or {}
    if sp.get("pieces"):
        kept = {r for r, _s in sp.get("kept") or ()}
        gone = [_song_name(r, s) for r, s in sp["pieces"] if r not in kept]
        stay = [_song_name(r, s) for r, s in sp["pieces"] if r in kept]
        n = len(sp["pieces"]) + 1
        lines = ["The game plays this sound as one song with %s." % ", ".join(
            _song_name(r, s) for r, s in sp["pieces"])]
        if gone:
            lines.append("A replacement here plays in place of the whole song: Write "
                         "leaves %s out of it." % ", ".join(gone))
        if stay:
            lines.append("Kept in it, as the game also plays them in other sounds: %s."
                         % ", ".join(stay))
        return {"sp": "Song in %d parts" % n, "spn": n, "sp_tip": lines}
    music = sp.get("music") or ()
    if not music:
        return {}
    songs = [parts.get(m) or {} for m, _s in music]
    held = all(rel in {k for k, _s in s.get("kept") or ()} for s in songs)
    lines = ["A piece of a song: the game plays it with %s, the song's music." % ", ".join(
        _song_name(r, s) for r, s in music),
             "This piece stays in the song even then: the game also plays it in other "
             "sounds." if held else
             "Replace that sound and this piece drops out, so the replacement plays in "
             "place of the whole song."]
    n = max(len(s.get("pieces") or ()) for s in songs) + 1
    return {"sp": "Piece of a song", "spn": n, "sp_tip": lines}


def _variants_lines(n, duration):
    """The Format cell's tip for a file of *n* variants of one sound (PAD-637)."""
    each = (duration or 0.0) / n
    return ["This sound comes in %d variants%s; the game plays one of them each "
            "time, picked by what is happening in the game. The file holds them "
            "one after another." % (n, ", %.2f s each" % each if each > 0 else ""),
            "Edit this file and keep its length, and each variant gets its own "
            "part back. Any other sound becomes every variant, cut to one "
            "variant's length."]


_CAT_NAMES =(("music", "Music"), ("sfx", "Sound FX"),
              ("callouts", "Callouts"), ("other", "Other"))
_SOUND_OUT = "Left out"              # PAD-2685: where the maker's build can leave a sound out
_CHANGE_FILTER_VALUES = ("All", "Changed", "Unchanged", _SOUND_OUT)
_SOUND_OUT_CELL = "Left out of the game"

# callouts.csv's classification for each Type (PAD-1060)
_TYPE_KINDS = {"callouts": "speech", "music": "music", "sfx": "non-speech",
               "other": "non-speech"}


def _type_kind(cat, kind):
    """The callouts.csv classification a sound of Type *cat* gets, its row
    holding *kind* now: kept unless it is one the Type classifier reads and
    says otherwise ("error" and the like stay; '' is a new row)."""
    want = _TYPE_KINDS.get(cat)
    if want is None or kind not in ("", "speech", "music", "non-speech"):
        return kind or "non-speech"
    return want

_AUDIO_FILETYPES = [("Audio files",
                     "*.wav *.ogg *.mp3 *.flac *.m4a *.aac *.opus "
                     "*.wma *.aiff *.aif"),
                    ("All files", "*.*")]
_FOLDER_MATCH_EXTS = (".wav", ".ogg", ".mp3", ".flac", ".m4a", ".aac",
                      ".opus", ".wma", ".aiff", ".aif")
#: PAD-685: a jukebox song's intro video
_VIDEO_FILETYPES = [("Video files", "*.mp4 *.mov *.m4v *.mkv *.avi *.webm *.wmv *.mpg *.mpeg"),
                    ("All files", "*.*")]
#: PAD-999: Add songs takes a song's audio and its intro video at once, named alike
_JUKE_FILETYPES = [("Songs and their intro videos", _AUDIO_FILETYPES[0][1] + " " + _VIDEO_FILETYPES[0][1]),
                   _AUDIO_FILETYPES[0], _VIDEO_FILETYPES[0], ("All files", "*.*")]
#: PAD-1106: the Replacement pane's title and a row's Replacement cell for a song mode's record the
#: jukebox plays songs in place of (its pool's song count)
_JUKE_PANE = "Replacement (jukebox: 1 of %d songs at random)"
_JUKE_CELL = "Jukebox: 1 of %d songs at random"
_JUKE_TIP = ("A jukebox for the song modes: each time a song mode starts, the game plays one of these "
             "songs, drawn at random, with its own intro video. A Common song comes up three times as "
             "often as a Rare one, and a song never comes back within five song modes, so none plays "
             "twice in a game. No setting, no choosing: every start throws the dice.")

#: Click-header sort: (column id, heading, default descending).
# Simon (2026-11-21): "another column (Probably audio, video, images and even text) to account for whether the
# asset is original or custom (custom being an asset that isn't original but has been extracted from the current
# card)" - Origin (core/asset_origin.py), as the Images tab's.
_SORT_CFG = (("#0", "Original Track", False), ("len", "Length", True),
             ("fmt", "Format", False), ("type", "Type", False), ("voice", "Voice", False),
             ("org", "Origin", False), ("mark", "Mark", False),
             ("rep", "Replacement", False), ("loop", "Loop", True),
             ("keep", "Full", True), ("lvl", "Level", True),
             ("rq", "Requests", True), ("cm", "Comment", False))
_SORT_DEFAULT_DESC = {c: d for c, _h, d in _SORT_CFG}

# Keep in step with App._AUDIO_ADV_DEFAULTS (and the Tk dialog).
ADV_DEFAULTS = {
    "head_mode": "encode", "leadout": "silence", "previews": False,
    "experiment_idxs": "", "slot_seed": False, "slot_seed_db": 65,
    "loudness": "match", "loudness_db": 0,
}
LOUDNESS_CHOICES = (
    ("match", "Match the sound being replaced (default)"),
    ("full", "Normalize each replacement to full scale"),
)
#: the only Advanced settings a build other than Spike 2's reads (PAD-588)
ADV_LOUDNESS_KEYS = ("loudness", "loudness_db")
#: PAD-2486: every maker normalizes; all but Spike 2 and Spike 3 can also
#: leave a replacement at the level it was made
LOUDNESS_CHOICES_OWN = LOUDNESS_CHOICES + (
    ("own", "Keep each replacement's own level"),
)
HEAD_CHOICES = (
    ("encode", "Re-encode from the first sample (default)"),
    ("stock", "Keep the stock head block (experimental, first 4.5 ms)"),
)
LEADOUT_CHOICES = (
    ("silence", "Encode the tail block to silence (default)"),
    ("stock", "Keep the stock tail scrap (pre-v0.71.1 behavior)"),
)

_FFMPEG_WARN = (
    "ffmpeg not found — you can still swap files already in the game's "
    "format (.wav→.wav, .ogg→.ogg), but converting other formats (mp3, "
    "flac, …) or matching sample rate needs ffmpeg. Install it with "
    "“Install Missing” above the tabs.")

#: Spectrogram strip size the page stretches to its pane.
_SPEC_W, _SPEC_H = 800, 90


class _ProfileButton:
    """What ``App._on_audio_profile_request`` drives as the "Profile vs
    stock" button: ``cget("state")`` / ``configure(state=...)``, mirrored
    into the page as ``audio.profile_busy``."""

    def __init__(self, svc):
        self._svc = svc
        self._state = "normal"

    def cget(self, key):
        return self._state if key == "state" else ""

    def configure(self, **kw):
        if "state" in kw:
            self._state = str(kw["state"])
            self._svc.set(profile_busy=self._state == "disabled")

    config = configure

    def winfo_ismapped(self):
        return bool(self._svc.get("adv_cap"))

    def pack(self, *_a, **_k):
        pass

    pack_forget = pack


class AudioTab(ContentSearchMixin, LiveExtractMixin, TestTagMixin, ListPickMixin, FindOriginalsMixin, SplitSongMixin, SongCutMixin, MixDeskMixin, SoundMakerMixin, VoiceStudioMixin, TranslateCalloutsMixin, VoicesMixin,
               SavedSteps, TabService):
    _u_label = "Replace Audio"        # PAD-2618: Undo / Redo (undo_steps.py)
    #: a sound's loudness and EQ, a set for each audio profile: the part of a step -> its key in audio_profiles.snapshot
    _U_PROFILE = {"level": "levels", "eq": "eq", "mode_levels": "mode_levels", "turn_levels": "turn_levels",
                  "mode_turn_levels": "mode_turn_levels", "mode_eqs": "mode_eqs"}
    _u_sliders = tuple(_U_PROFILE)
    _tc_kind = "sound"                # PAD-1279: a TEST tick puts the row on the test card

    def _tc_project(self):
        return self._assets()

    def _tc_file(self, rel):
        return (self._by_rel.get(rel).abs_path if self._by_rel.get(rel) is not None else None)

    ns = "audio"
    key = "Replace Audio"
    label = "Audio"
    group = "Replace"
    icon = "audio"
    exports = (
        "pending_audio_assignments", "audio_keep_full_rels",
        "audio_loop_basenames", "audio_trim_var", "_audio_grow_active",
        "_audio_profile_btn", "reveal_audio_slot",
    )
    _orig_kind = "sound"
    _orig_label = "Replace Audio"

    def __init__(self, window):
        super().__init__(window)
        self._ci_init()                 # PAD-2653: Search by content
        # Tk variables (same names and defaults as MainWindow's)
        self.audio_trim_var = self.var("trim", "bool", False)
        # PAD-1741: where every replacement plays at its own length (Stern
        # Spike 2 / 3), cut a longer one to the original's length instead
        self.audio_cut_var = self.var("cut", "bool", False)
        self.audio_search_var = self.var("search", "str", "")
        self.audio_type_var = self.var("type", "str", "All types")
        self.audio_change_filter_var = self.var("show", "str", "All")
        # PAD-1105: leave out the sounds no sound request plays (Requests: None)
        self.audio_hide_unused_var = self.var("hide_unused", "bool", False)
        self.audio_play_through_var = self.var("play_through", "bool", False)
        self.audio_play_subst_var = self.var("play_subst", "bool", False)
        self.audio_group_dups_var = self.var("group_dups", "bool", False)
        # PAD-1209: the Play boxes come back as the last session left them
        self.audio_play_through_var.set(
            self._pref("audio_play_through", bool) is True)
        self.audio_play_subst_var.set(
            self._pref("audio_play_subst", bool) is True)
        self.audio_play_through_var.trace_add(
            "write", lambda *a: self._remember_pref(
                "audio_play_through", bool(self.audio_play_through_var.get())))
        self.audio_play_subst_var.trace_add(
            "write", lambda *a: self._remember_pref(
                "audio_play_subst", bool(self.audio_play_subst_var.get())))
        self.audio_search_var.trace_add("write",
                                        lambda *a: self._on_search())
        self.audio_change_filter_var.trace_add(
            "write", lambda *a: self._refresh_list())
        self.audio_hide_unused_var.trace_add(
            "write", lambda *a: self._refresh_list())
        self.audio_group_dups_var.trace_add("write",
                                            lambda *a: self._refresh_list())
        self._audio_profile_btn = _ProfileButton(self)

        self._slots = []
        self._by_rel = {}
        self._comments = {}         # PAD-1069: rel -> the user's comment (callouts.csv)
        self._comments_sig = None
        self._reveal_rel = None     # a slot to show once the scan lands (reveal_audio_slot)
        self._assign = {}           # rel -> replacement path
        # recorded picks whose file can't be reached right now, kept in the project (Simon, 2026-12-21)
        self._missing = {}
        self._loop = {}             # rel -> bool (BOF)
        self._keep = {}             # rel -> bool (JJP)
        self._level = {}            # rel -> int dB (Stern)
        self._eq = {}               # rel -> EQ settings (PAD-1774)
        # PAD-1908: the audio profiles, or None: {"names", "shown", "sets": {p: snapshot}} - the shown
        # profile's loudness and EQ are the dicts above, the others wait in "sets"
        self._profiles = None
        self._eq_job = None
        self._eq_busy = False
        self._uses = None           # rel -> [(request, name)] (PAD-635)
        self._mixer_busy = False    # More > Name songs from the DJ Mixer (PAD-2172)
        self._variants = {}         # rel -> variants its file holds (PAD-637)
        self._parts = {}            # rel -> its song's pieces (PAD-1542)
        self._keep_whole = []       # ordered rels (Stern Spike 2 grow)
        self._cut_rels = []         # PAD-1741: rels cut to the original's length one at a time
        self._unused_rels = []      # PAD-2685: stock sounds left out of the game
        # PAD-494: a slot's files for the other MUSIC MODES ({rel: {mode: path}}),
        # the modes' names, and the plugin's answer to which slots can have them
        self._modes = {}
        self._mode_names = []
        self._sm_offer = None
        # each mode file's own loudness ({rel: {mode: dB}}), whether the folder's
        # record is from before they had one, and the mode file the Replacement
        # pane is playing ((rel, mode), or None: the slot's own replacement)
        self._mode_levels = {}
        self._modes_legacy = False
        self._rep_mode = None
        # PAD-565: a slot's files the game plays IN TURN with its own ({rel: [path, ...]}, file 2
        # first), kept in the same record as the music modes
        self._turns = {}
        # PAD-638: the slots of them whose files play AT RANDOM, not one after another
        self._random = set()
        # PAD-638: each file in turn's own loudness ({rel: {k: dB}}, k = 2..)
        self._turn_levels = {}
        # PAD-638: a music mode's own files in turn ({rel: {m: [path, ...]}}), the modes of them
        # that play at random ({rel: {m, ...}}) and their loudness ({rel: {m: {k: dB}}})
        self._mode_turns = {}
        self._mode_random = {}
        self._mode_turn_levels = {}
        # PAD-1774: a mode file's own EQ ({rel: {key: eq}}, key "2" / "t3" / "m2t3": :meth:`_eq_key`)
        self._mode_eqs = {}
        # PAD-641: the sounds the flipper buttons play in attract ([path, ...]), the same record
        self._attract = []
        self._attract_gap = 0            # PAD-641 round 2: seconds between two of them (0: any time)
        self._attract_eqs = {}           # PAD-1781: each one's own EQ, {k: eq} (k: 1..)
        # PAD-685: the jukebox's songs ([{"audio", "video", "weight", "pool"}]), its own sidecar key
        self._juke = []
        self._juke_pool = ""             # PAD-1007: the pool the Jukebox window shows (its first: "")
        # PAD-1106: a jukebox song the Replacement pane drew for a song mode's record (its rel, or None),
        # whether it was stopped or played to its end (the next Play draws again), and each pool's
        # last draws (the next keeps clear of them, as the game's does)
        self._juke_rep = None
        self._juke_spent = False
        self._juke_recent = {}
        # PAD-945: the sounds on the shots of the game's modes ([{"mode", "mode_name",
        # "switch", "switch_name", "file"}]), the same record; the sound the window adds next and
        # the game's modes and shots it offers (read once per project)
        self._shots = []
        self._shot_pick = ""
        self._shot_choices = None
        # PAD-1005: the machine-memory estimate's generation (a newer one drops an older's answer)
        self._mem_gen = 0
        self._cats = {}
        self._songs = set()      # PAD-2118: DJ Mixer / Music ID songs (Music, not the length rule's say)
        self._music_by_length = True
        self._sort = ("#0", False)
        self._scan_id = 0
        self._scan_dir = ""
        self._scan_dir_prev = ""
        self._scanning = False
        self._scan_t0 = None
        self._cancelled = False
        self._dup_groups = None     # [(label, dur_str, [rel, ...]), ...]
        self._dup_scan_dir = ""
        self._dup_scan_id = 0
        self._dup_scanning = False
        self._open_groups = set()
        self._changed = set()
        self._foreign = set()
        self._twins = {}
        self._change_scan_id = 0
        self._change_running = False
        self._foreign_notes = {}
        self._rep_names = {}
        self._rep_names_dir = ""
        self._finding_modes = False
        self._renames_seen = 0      # PAD-2260: how far slot_rename.since was read
        self._status_base = ""
        self._visible_rels = []
        self._row_index = {}
        self._sel = []
        self._current_rel = None
        self._select_job = None
        self._advance_job = None
        self._level_job = None
        self._traced_assets = None
        self._advanced = dict(window.cb.get("initial_audio_advanced") or {})
        self._panes = {"orig": self._blank_pane("Original"),
                       "rep": self._blank_pane("Replacement",
                                               "no replacement assigned")}
        self._pane_ids = {"orig": 0, "rep": 0}
        self.set(rows=[], sel=[], cur=None, status="", arrived="", empty="",
                 scanning=False, folder="", folder_note=_NO_PROJECT_NOTE,
                 ffmpeg_missing=False, ffmpeg_text=_FFMPEG_WARN,
                 col=None, level_cap=False, level_staged=False, dups_cap=False, adv_cap=False,
                 trim_visible=True, trim_tip="", type_useful=False,
                 level="0", level_enabled=False, level_label="", level_all=True, level_modes=[],
                 can_clear=False,
                 running=False, profile_busy=False, adv_marker=False,
                 prefix="", sort={"key": "#0", "desc": False},
                 panes=dict(self._panes), dup_scanning=False,
                 widths=self._saved_widths(), pex=False, modes_share=False, mixer=False, mixer_busy=False, attract=None, mem=None)
        self._u_dir = ""            # PAD-2618: the project folder the undo steps are of
        self._bal_undo = self._bal_step = None      # what the last Auto balance changed, and its Undo step
        self._u_init()

    # ------------------------------------------------------------------
    # small helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _blank_pane(base, hint=""):
        return {"base": base, "name": "", "path": None, "dur": 0.0,
                "limit": None, "grow_from": None, "gain": 0.0,
                "hint": hint, "spec": None, "spec_state": "", "v": 0,
                "rel": None}

    def _assets_var(self):
        return getattr(self.window, "write_assets_var", None)

    def _assets(self):
        var = self._assets_var()
        return ((var.get() if var is not None else "") or "").strip()

    @staticmethod
    def _norm(p):
        return os.path.normcase(os.path.normpath(p or ""))

    def _running(self):
        return bool(getattr(self.window, "_running", False))

    # ------------------------------------------------------------------
    # Undo / Redo (PAD-2618, undo_steps.py): the replacements, the files for the music modes and the files in turn,
    # each sound's own settings and the length boxes.  The attract sounds, the shots' and the jukebox's have windows of
    # their own and are no steps.
    # ------------------------------------------------------------------
    #: the parts kept by sound: (part, attribute)
    _U_DICTS = (("assign", "_assign"), ("missing", "_missing"), ("loop", "_loop"), ("keep", "_keep"), ("modes", "_modes"),
                ("turns", "_turns"), ("mode_turns", "_mode_turns"), ("mode_random", "_mode_random"), ("random", "_random"))
    _U_LISTS = (("whole", "_keep_whole"), ("cut", "_cut_rels"), ("unused", "_unused_rels"))
    _U_BOXES = {"trim": ("audio_trim_var", "Trim / pad"), "cut": ("audio_cut_var", "Cut to the original's length")}

    def _u_forget(self):
        """The picks are gone or read anew: no step reaches back over that."""
        self._u_dir = ""
        self._u_reset()

    def _u_rescan(self):
        self._u_forget()
        self._scan_async()

    def _u_blocked(self):
        return self._running() or self._scanning or not (
            self._scan_dir and self._norm(self._scan_dir) == self._norm(self._assets()))

    def _u_sets(self):
        """``{profile: {"levels", "eq", ...}}``, the shown profile's own dicts and the waiting ones'."""
        pr = self._profiles or {"shown": 1, "sets": {}}
        live = {key: getattr(self, "_level" if key == "levels" else "_" + key) for key in self._U_PROFILE.values()}
        return {**pr["sets"], pr["shown"]: live}

    def _u_picks(self):
        out = {part: dict.fromkeys(have, True) if isinstance(have, set) else copy.deepcopy(have)
               for part, have in ((part, getattr(self, attr)) for part, attr in self._U_DICTS)}
        for part, attr in self._U_LISTS:
            out[part] = dict.fromkeys(getattr(self, attr), True)
        sets = self._u_sets()
        for part, key in self._U_PROFILE.items():
            out[part] = {(p, rel): copy.deepcopy(v) for p, held in sets.items() for rel, v in held[key].items() if v}
        out["box"] = {box: bool(getattr(self, var).get()) for box, (var, _word) in self._U_BOXES.items()}
        return out

    def _u_saw(self):
        self._u_profiles = len((self._profiles or {}).get("names") or ()) or 1
        super()._u_saw()

    def _u_saved(self):
        now, was = len((self._profiles or {}).get("names") or ()) or 1, self._u_profiles
        if now < was:
            self._u_reset()                 # a profile was deleted, its settings with it, and those after it moved up
        elif now > was:
            self._u_saw()
        else:
            super()._u_saved()

    def _u_applied(self, rels):
        return self._applied_rels(rels)

    @staticmethod
    def _u_rels(moved):
        """The sounds *moved* (a step's slots) is about."""
        return list(dict.fromkeys(k[1] if isinstance(k, tuple) else k for part, m in moved.items() if part != "box" for k in m))

    def _u_name(self, moved):
        said = pick_words(moved)
        if said:
            return said
        if moved.get("box"):
            return self._U_BOXES[next(iter(moved["box"]))][1]
        for parts, what in ((("missing",), "the replacement"), (("modes", "mode_turns", "mode_random"), "the music mode files"),
                            (("turns", "random"), "the files in turn"), (("eq", "mode_eqs"), "the EQ"),
                            (("level", "mode_levels", "turn_levels", "mode_turn_levels"), "the loudness"),
                            (("unused",), "Leave out"), (("loop",), "Loop"), (("keep", "whole", "cut"), "the length setting")):
            if any(moved.get(part) for part in parts):
                return names_of(self._u_rels(moved), what + " of %s", what + " of %d sounds")
        return "the last change"

    def _u_put(self, step, side):
        slots = step["slots"]
        here = self._by_rel.__contains__
        for part, attr in self._U_DICTS:
            put_entries(getattr(self, attr), slots.get(part) or {}, side, here)
        for part, attr in self._U_LISTS:
            have = dict.fromkeys(getattr(self, attr), True)
            put_entries(have, slots.get(part) or {}, side, here)
            setattr(self, attr, list(have))
        sets, touched = self._u_sets(), set()
        for part, key in self._U_PROFILE.items():
            for (p, rel), pair in (slots.get(part) or {}).items():
                if p in sets:
                    touched.add(p)
                    put_entries(sets[p][key], {rel: pair}, side, here)
        shown = (self._profiles or {"shown": 1})["shown"]
        if touched and shown not in touched:
            self._profile_show(min(touched))            # what changed is another profile's: show that one
            self.set(profiles=self._profiles_state())
        for box, pair in (slots.get("box") or {}).items():
            getattr(self, self._U_BOXES[box][0]).set(pair[side])
        bare = self._u_bare(step, side)
        back = self._put_back_originals(self._applied_rels(bare)) if bare else []
        self._save_staged_changes()
        self._refresh_list()
        rels = self._u_rels(slots)
        cur = self._current_rel
        if cur is not None and (cur in rels or slots.get("box")):
            if self._rep_mode and not self._key_file(cur, self._eq_key(self._rep_mode[1])):
                self._rep_mode = None                   # the mode's file it was playing went with the step
            self._load_rep_pane(cur)
        self._level_sync()
        self._update_clear_all()
        self._memory_soon()
        return back

    def _u_keys(self, step):
        rels = sorted(rel for rel in self._u_rels(step["slots"]) if rel in self._by_rel)
        self._put_in_list(rels)
        return rels + ["box:" + box for box in step["slots"].get("box") or ()]

    def show_changed(self, keys, _deed=None):
        """PAD-2671: the rows an agent changed, in the list. False: none of them is in this project."""
        rels = [k for k in keys if k in self._by_rel]
        self._put_in_list(rels)
        return bool(rels)

    def _put_in_list(self, rels):
        """The filters cleared and the group opened when they hide every one of *rels*."""
        if rels and not set(rels).intersection(self._visible_rels or ()):
            self._show_all()
        if rels and self.audio_group_dups_var.get():
            moved = set(rels)
            self._open_groups |= {_GROUP + str(i) for i, g in enumerate(self._dup_groups or ()) if moved.intersection(g[2])}
            self._refresh_list()

    def _u_rename(self, renames, folder):
        """The steps follow sounds that got new names, as everything else held about them does."""
        from ...core import slot_rename
        named = lambda k: (k[0], renames.get(k[1], k[1])) if isinstance(k, tuple) else renames.get(k, k)    # noqa: E731
        paths = lambda v: v if v is NONE else slot_rename.move_paths(v, folder, renames)                    # noqa: E731
        for step in self._u_undo + self._u_redo:
            step["slots"] = {part: moved if part == "box" else {named(k): tuple(map(paths, pair)) for k, pair in moved.items()}
                             for part, moved in step["slots"].items()}
            step["built"] = {named(k) for k in step.get("built", ())}
        if self._u_last:
            self._u_last = {part: held if part == "box" else {named(k): paths(v) for k, v in held.items()}
                            for part, held in self._u_last.items()}

    def _post(self, fn, *args):
        self.ctx.loop.post(fn, *args)

    def _after(self, ms, fn, *args):
        return self.ctx.loop.after(ms, fn, *args)

    def _cancel(self, tid):
        if tid:
            self.ctx.loop.after_cancel(tid)

    def _publish(self, event, **data):
        self.ctx.bus.publish(event, **data)

    def _ask_path(self, mode, key, title, **opts):
        """``window.ask_open`` / ``ask_folder`` / ``ask_save`` with the Tk
        ``last_browse_dir`` rule: the folder remembered for *key* is where the
        picker opens only while it still exists.  One since deleted or renamed
        opens the picker's own default instead of "[WinError 3]" over an empty
        listing (Tk: ``v if v and os.path.isdir(v) else None``)."""
        start = self.window.last_browse_dir(key)
        if not (start and os.path.isdir(start)):
            start = ""
        fd = compat.filedialog
        if mode == "open":
            path = fd.askopenfilename(title=title, initialdir=start, **opts)
        elif mode == "open_many":
            path = fd.askopenfilenames(title=title, initialdir=start, **opts)
        elif mode == "folder":
            path = fd.askdirectory(title=title, initialdir=start)
        else:
            path = fd.asksaveasfilename(title=title, initialdir=start, **opts)
        if path:
            first = path[0] if isinstance(path, (list, tuple)) else path
            # Tk remember_browse_dir: only a folder that exists is kept
            folder = first if os.path.isdir(first) else os.path.dirname(first)
            if folder and os.path.isdir(folder):
                self.window.remember_browse_dir(key, folder)
        return path

    def _ask_audio_files(self, title):
        """PAD-1084: one or more sound files from one picker, in name order (the picker's own
        order is the order they were clicked in), or ``[]``."""
        self._cancel_select_job()
        self.stop_all_preview_playback()
        got = self._ask_path("open_many", "audio_replacement", title, filetypes=_AUDIO_FILETYPES)
        if isinstance(got, str):
            got = [got] if got else []
        out = []
        for p in got or ():
            p = os.path.normpath(p) if p else ""
            if p and p not in out:
                out.append(p)
        return sorted(out, key=_name_order)

    # ------------------------------------------------------------------
    # manufacturer / show / running
    # ------------------------------------------------------------------
    def on_manufacturer(self, mfr):
        caps = mfr.capabilities
        self.voice_close()
        self.voices_say_close()
        self.tr_close()
        self._tr_offer(mfr)
        self._vg_forget()
        self.cut_close()
        self._ci.forget()
        self._like = None
        self._watch_assets()
        # the Tk apply_manufacturer's clean slate
        self._slots = []
        self._by_rel = {}
        self._assign = {}
        self._missing = {}
        self._loop = {}
        self._keep = {}
        self._level = {}
        self._eq = {}
        self._profiles = None
        self._uses = None
        self.set(mixer=False)
        self._rep_mode = None
        self._u_forget()
        self._scan_dir = ""
        self._dup_groups = None
        self._dup_scan_dir = ""
        self._open_groups = set()
        self._cancelled = False
        self._sel = []
        self.audio_group_dups_var.set(False)
        if getattr(caps, "audio_loop_inject", False):
            col = "loop"
        elif getattr(caps, "audio_keep_length_override", False) \
                and not self._audio_grow_active():
            # PAD-2161: where the maker grows, "Cut to the original's length"
            # takes the Full tick's place
            col = "keep"
        elif getattr(caps, "audio_level_offset", False):
            col = "lvl"
        else:
            col = None
        # Spike 2's encoder reads every Advanced lever; SAM and Spike 1 only
        # the loudness row (PAD-588), so they get that row alone
        # parity: Spike 2 encoder reads every Advanced lever; other makers only the loudness row
        self._adv_full = (mfr.key == "stern"
                          and getattr(mfr, "current_era", "spike2")
                          == "spike2")
        # PAD-2124: the makers leveled at staging get the Level column beside
        # their Loop / Full one, and the Advanced dialog's loudness row alone
        staged = bool(getattr(caps, "audio_level_at_staging", False))
        self._level_staged = staged
        # PAD-2486: every maker normalizes to full scale, and every one but
        # these two can also keep a replacement's own level
        # parity: the Spike 2 and Spike 3 encoder has no own-level mode
        self._adv_own = not (
            mfr.key == "stern"
            and getattr(mfr, "current_era", "spike2") in ("spike2", "spike3"))
        self.set(col=col, req_cap=False, req_note="",
                 level_cap=bool(getattr(caps, "audio_level_offset", False)),
                 level_staged=staged,
                 dups_cap=getattr(mfr, "find_duplicate_sounds", None)
                 is not None,
                 # parity: Advanced levers need the Stern encoder or leveling at staging
                 adv_cap=(mfr.key == "stern" or staged), adv_full=self._adv_full,
                 adv_profile=audio_profile.offered(mfr),
                 sel=[],
                 pex=mfr.finds_partition_files(),
                 profile_busy=False)
        self._audio_profile_btn._state = "normal"
        self._clear_preview()
        self._refresh_list()
        self._apply_trim_lock(mfr)
        self._refresh_adv_marker()
        self._refresh_folder()

    def on_show(self):
        self._refresh_ffmpeg_warning()
        self._default_assets_from_extract()
        self._tc_publish()           # PAD-1279: the TEST column
        self._refresh_folder()
        self._maybe_rescan()

    def on_running(self, running, mode):
        self.set(running=bool(running))
        self._update_clear_all()
        self._ci.set_running(running)

    # PAD-2653: Search by content (picture_index.py), and "Find sounds like
    # this one"
    _CI = SoundIndex
    _LIKE_MOST = 50                     # the sounds "like" one, itself included
    _like = None                        # the sound the list is "like"

    def _ci_project(self):
        return self._scan_dir if self._slots else ""

    def _ci_files(self):
        # the sound the game came with, also once a Write has replaced it
        from ...core import staged_originals
        return [(s.rel_path, staged_originals.snapshot_path(
                    self._scan_dir, s.rel_path) or s.abs_path, "audio")
                for s in self._slots]

    def _ci_relist(self):
        if self._like or (self.audio_search_var.get() or "").strip():
            self._refresh_list()

    def _ci_query(self):
        """What the list is searched by, for :meth:`_ci_click`."""
        return "like\n" + self._like if self._like \
            else (self.audio_search_var.get() or "").strip().lower()

    def _on_search(self):
        if (self.audio_search_var.get() or "").strip():
            self._like = None           # typed words take the list over
        self._refresh_list()

    def _like_start(self, rel):
        """List the sounds nearest to *rel*, turning the tick on if need be."""
        if rel not in self._by_rel or not self.get("content")["offered"] \
                or self.get("content")["why"]:
            return False
        self._like = None
        self.audio_search_var.set("")
        self._like = rel
        self._sort = ("#0", False)
        self._ci_sorted = None
        if not self._ci.on or self._ci.stopped:
            self._ci.turn(True, self)
        self._refresh_list()
        return True

    @rpc
    def clear_like(self):
        """Every sound again."""
        self._like = None
        self._refresh_list()
        return True

    def _like_order(self, slots):
        """The nearest of *slots* to the picked sound, and their sort key."""
        near = self._ci.like(self._like, self._ci_project())
        slots = sorted((s for s in slots if s.rel_path in near),
                       key=lambda s: -near[s.rel_path])[:self._LIKE_MOST]
        self._ci_ranked = self._sort == ("#0", False) \
            and self._ci_sorted != self._ci_query()
        return slots, (lambda s: (-near[s.rel_path], s.rel_path.lower())) \
            if self._ci_ranked else None

    def _like_hint(self):
        """Why a "Sounds like" list is empty."""
        ci = self._ci
        if ci.heard(self._like, self._ci_project()):
            return ("No sound like this one matches the Show / Type filters."
                    if ci.like(self._like, self._ci_project()) else
                    "PAD hears nothing in this sound, so there is nothing to "
                    "compare.")
        if ci.running:
            return "The list fills once Extract or Write has finished."
        if ci.error:
            return ci.error
        if not ci.on:
            return "Tick Search by content to list the sounds like this one."
        if ci.stopped:
            return ("PAD has not listened to this sound yet. Press Continue "
                    "to go on.")
        if ci.job:
            return ("PAD is listening to the sounds. The list fills once it "
                    "gets to this one.")
        return "This sound could not be read."

    def on_close(self):
        self._ci.close()
        self._split_quit()
        self._ms_quit()
        self.stop_all_preview_playback()
        self.voice_close()
        self.voices_say_close()
        self.tr_close()
        self._vg_stop()
        self.cut_close()
        try:
            from .. import audio_media
            audio_media.cleanup()
        except Exception:                               # noqa: BLE001
            pass

    def _watch_assets(self):
        """Follow the shared project folder (a var another tab owns; looked
        up once every tab exists, so a missing owner is its gap, not ours)."""
        var = self._assets_var()
        if var is None or var is self._traced_assets:
            return
        self._traced_assets = var
        try:
            var.trace_add("write", lambda *a: self._refresh_folder())
        except Exception:                               # noqa: BLE001
            pass

    def _refresh_folder(self):
        path = self._assets()
        self.set(folder=path, folder_note="" if path else _NO_PROJECT_NOTE)

    def _refresh_ffmpeg_warning(self):
        from ...core import audio as _audio
        _audio._ffmpeg_path = None      # a fresh probe, not the cached one
        self.set(ffmpeg_missing=not _audio.find_ffmpeg())

    def _default_assets_from_extract(self):
        var = self._assets_var()
        if var is None or (var.get() or "").strip():
            return
        out_var = getattr(self.window, "extract_output_var", None)
        out = ((out_var.get() if out_var is not None else "") or "").strip()
        if out and os.path.isdir(out):
            var.set(out)

    def _maybe_rescan(self):
        mfr = self.mfr
        if mfr is None or not getattr(mfr.capabilities, "replace_audio",
                                      False):
            return
        path = self._assets()
        if path and path != self._scan_dir:
            self._scan_async()

    # ------------------------------------------------------------------
    # fan-out calls the run logic makes (window._fan)
    # ------------------------------------------------------------------
    def invalidate_asset_scans(self, rescan_visible=True):
        if rescan_visible and self._live_invalidate():      # PAD-2280
            return
        if self._scan_dir:
            self._scan_dir_prev = self._scan_dir
        self._scan_dir = ""
        if rescan_visible and self.window.current_tab_key() == self.key:
            self._scan_async()

    def reload_assets_tabs(self):
        self.invalidate_asset_scans(rescan_visible=False)
        self.window._relink_hint_for = None
        if getattr(self, "_visible", False):
            self._scan_async()

    def stop_all_preview_playback(self):
        self._cancel_advance()
        self._publish("audio_stop")

    def clear_replace_assignments(self, assets_dir):
        from ...core import staged_changes
        self._assign = {}
        self._missing = {}
        self._u_forget()
        kept = {}
        try:
            from ...plugins.stern import stock_modes
            kept = stock_modes.kept_by_revert_all(
                staged_changes.load(assets_dir))
        except Exception:                               # noqa: BLE001
            kept = {}
        staged_changes.save(assets_dir, kept)

    def forget_reset(self, assets_dir, kinds):
        """PAD-569 Reset…: forget the picks it resets, so a later save of this tab cannot
        write them back over the sidecar the reset just cleared."""
        if "sounds" in kinds:
            self._assign = {}
            self._missing = {}
            self._loop = {}
            self._keep = {}
            self._level = {}
            self._eq = {}
            self._profiles = None
            self.set(profiles=None)
            self._keep_whole = []
            self._cut_rels = []
            self._unused_rels = []
            self._modes = {}
        self._u_forget()

    def forget_project(self):
        """PAD-2343: the project goes back to an earlier state: nothing held here may be shown or written again."""
        self._u_forget()
        self._dup_groups, self._dup_scan_dir = None, ""

    def refresh_after_revert(self):
        self._changed = set()
        self._foreign = set()
        self._refresh_list()
        if self._slots:
            self._start_change_scan()

    def replacement_folder_mismatches(self, assets_dir):
        if not assets_dir:
            return []
        live = [rel for rel, rep in (self._assign or {}).items()
                if rep and rel in self._by_rel]
        if not live:
            return []
        scanned = self._scan_dir or self._scan_dir_prev or ""
        if self._norm(scanned) != self._norm(assets_dir):
            return [("audio", len(live), scanned or "(unknown)")]
        return []

    # ------------------------------------------------------------------
    # what the Write flow reads (same guards as the Tk window)
    # ------------------------------------------------------------------
    def _folder_matches(self, assets_dir):
        return self._norm(assets_dir) == self._norm(self._scan_dir or "")

    def pending_audio_assignments(self, assets_dir):
        mfr = self.mfr
        if mfr is None or not getattr(mfr.capabilities, "replace_audio",
                                      False):
            return None
        if not assets_dir or not self._folder_matches(assets_dir):
            return None
        assignments = {rel: rep for rel, rep in self._assign.items()
                       if rep and rel in self._by_rel}
        if not assignments:
            return None
        keep_full = frozenset(rel for rel in assignments
                              if self._keep.get(rel))
        return (dict(self._by_rel), assignments,
                bool(self.audio_trim_var.get()), keep_full)

    @staticmethod
    def _saved_picks(assets_dir):
        """The folder's staged changes, for a write of a project this tab has not listed (it was opened a moment ago, by
        the build queue or by a quick press of Build): its Loop and length ticks count all the same (PAD-2291)."""
        from ...core import staged_changes
        saved = staged_changes.load(assets_dir)
        saved["audio"] = {rel: rep for rel, rep in (saved.get("audio") or {}).items() if rep}
        return saved

    def audio_keep_full_rels(self, assets_dir):
        mfr = self.mfr
        if mfr is None or not getattr(
                mfr.capabilities, "audio_keep_length_override", False) \
                or not assets_dir:
            return frozenset()
        if not self._folder_matches(assets_dir):
            saved = self._saved_picks(assets_dir)
            if not self._audio_grow_active(assets_dir):
                keep = saved.get("audio_keep") or {}
                return frozenset(rel for rel in saved["audio"] if keep.get(rel))
            if saved.get("audio_cut"):
                return frozenset()
            return frozenset(saved["audio"]) - frozenset(saved.get("audio_cut_rels") or ())
        if self._audio_grow_active():
            # PAD-2161: every replacement keeps its own length unless it is
            # cut to the original's (the box, or the right-click tick)
            return frozenset(rel for rel, rep in self._assign.items()
                             if rep and rel in self._by_rel
                             and not self._cut_on(rel))
        return frozenset(rel for rel, rep in self._assign.items()
                         if rep and rel in self._by_rel
                         and self._keep.get(rel))

    def audio_loop_basenames(self, assets_dir):
        mfr = self.mfr
        if mfr is None or not getattr(
                mfr.capabilities, "audio_loop_inject", False) \
                or not assets_dir:
            return frozenset()
        if not self._folder_matches(assets_dir):
            saved = self._saved_picks(assets_dir)
            loops = saved.get("audio_loop") or {}
            return frozenset(os.path.basename(rel) for rel in saved["audio"]
                             if loops.get(rel, "loop" in os.path.basename(rel).lower()))
        return frozenset(os.path.basename(rel)
                         for rel, rep in self._assign.items()
                         if rep and rel in self._by_rel
                         and self._loop.get(rel))

    def _audio_grow_active(self, folder=None):
        """Does this maker's Write play a longer replacement at its own length
        (PAD-1186 Spike 3, PAD-843 Spike 2, PAD-2161 the rest)?  Then the tab
        offers "Cut to the original's length" instead of Trim / pad."""
        mfr = self.mfr
        grows = getattr(mfr, "audio_grows", None)
        if grows is None:
            return False
        try:
            return bool(grows(folder or self._scan_dir or None))
        except Exception:                               # noqa: BLE001 - a plugin's guess is not fatal
            return False

    # ------------------------------------------------------------------
    # scanning
    # ------------------------------------------------------------------
    def _scan_async(self):
        from ...core.audio_slots import scan_audio_slots

        assets_path = self._assets()
        self._scan_id += 1
        scan_id = self._scan_id
        self._cancelled = False
        if not assets_path or not os.path.isdir(assets_path):
            self._slots = []
            self._by_rel = {}
            self._cats = {}
            self._songs = set()
            self._refresh_type_filter()
            if self._scanning:
                self._set_scanning(False)
            self._refresh_list()
            return
        mfr = self.mfr

        def _work():
            try:
                roots = mfr.audio_slot_dirs(assets_path) if mfr else None
            except Exception:                           # noqa: BLE001
                roots = None
            try:
                exts = mfr.audio_slot_exts(assets_path) if mfr else None
            except Exception:                           # noqa: BLE001
                exts = None
            try:
                keep = mfr.slot_keep_dirs(assets_path) if mfr else ()
            except Exception:                           # noqa: BLE001
                keep = ()
            expected = self._live_expected(assets_path)     # PAD-2280
            try:
                slots = scan_audio_slots(assets_path, roots=roots, exts=exts,
                                         keep_dirs=keep,
                                         probe=False)
            except Exception:                           # noqa: BLE001
                slots = []
            slots = self._live_slots(slots, expected)
            try:
                from ...core import audio_categories
                cats = audio_categories.classify(
                    assets_path, [s.rel_path for s in slots])
            except Exception:                           # noqa: BLE001
                cats = {}
            # PAD-494: which slots can have files for other music modes (it
            # may open the card image, so here and not on the UI thread)
            try:
                offer = (mfr.sound_modes_offer(
                    assets_path, [s.rel_path for s in slots]) if mfr else None)
            except Exception:                           # noqa: BLE001
                offer = None
            # PAD-635: which of the game's sound requests play each slot
            try:
                uses = (mfr.sound_request_uses(
                    assets_path, [s.rel_path for s in slots]) if mfr else None)
            except Exception:                           # noqa: BLE001
                uses = None
            # and why there is no map for a project that could have one
            try:
                req_why = ((mfr.sound_request_why(assets_path) or "")
                           if mfr and uses is None else "")
            except Exception:                           # noqa: BLE001
                req_why = ""
            # PAD-637: which slots' files are several variants of one sound
            try:
                variants = (mfr.sound_variant_counts(
                    assets_path, [s.rel_path for s in slots]) if mfr else None)
            except Exception:                           # noqa: BLE001
                variants = None
            # PAD-1542: which slots the game plays as one song with others
            try:
                parts = (mfr.sound_song_parts(
                    assets_path, [s.rel_path for s in slots]) if mfr else None)
            except Exception:                           # noqa: BLE001
                parts = None
            # PAD-2260: what the project's log says of music modes, for a project just opened
            log = None
            if assets_path != self._scan_dir:
                try:
                    from ...core import mode_log, staged_changes
                    log = mode_log.read(assets_path, staged_changes.load(assets_path))
                except Exception:                       # noqa: BLE001
                    log = None
            if self._scan_id != scan_id:
                return
            self._post(self._populate_after_scan, slots, scan_id,
                       assets_path, cats, offer, uses, variants, req_why, parts, log)

        if not self._live_take_quiet(scan_id):
            self._set_scanning(True)
        threading.Thread(target=_work, daemon=True,
                         name="pad-audio-scan").start()

    def _set_scanning(self, active):
        if active:
            if self._scan_t0 is not None:
                self.log("Audio scan replaced after %.1f s by a newer scan."
                         % (time.monotonic() - self._scan_t0), "info")
            self._scan_t0 = time.monotonic()
            self.log("Audio scan started.", "info")
            self._scanning = True
            self.set(scanning=True, rows=[],
                     empty="Scanning for audio files…")
        else:
            t0, self._scan_t0 = self._scan_t0, None
            if t0 is not None:
                self.log("Audio scan finished in %.1f s."
                         % (time.monotonic() - t0), "info")
            self._scanning = False
            self.set(scanning=False)

    @rpc
    def scan(self):
        """The Scan button (it reads "Cancel scan" while a scan runs)."""
        if self._scanning:
            return self.cancel_scan()
        self._scan_async()
        return True

    @rpc
    def cancel_scan(self):
        self._scan_id += 1
        t0, self._scan_t0 = self._scan_t0, None
        if t0 is not None:
            self.log("Audio scan canceled after %.1f s."
                     % (time.monotonic() - t0), "info")
        self._scanning = False
        self._cancelled = True
        self.set(scanning=False, rows=[],
                 empty="Scan canceled — click Scan to try again.")
        return True

    def _populate_after_scan(self, slots, scan_id, scan_dir, cats=None,
                             offer=None, uses=None, variants=None,
                             req_why="", parts=None, mode_log=None):
        from ...core import slot_rename, staged_changes
        if self._scan_id != scan_id:
            return
        quiet = self._live_populate(slots, scan_id, scan_dir)
        self._set_scanning(False)
        # PAD-2260: what Auto-name renamed keeps its settings, and a file renamed while the
        # scan ran is shown under the name it has now
        self._follow_renames()
        renames, self._renames_seen = slot_rename.since(scan_dir, 0)
        if renames:
            for s in slots:
                new = renames.get(s.rel_path)
                if new:
                    s.rel_path, s.abs_path = new, os.path.join(scan_dir, *new.split("/"))
            cats, offer, uses, variants, parts = (
                slot_rename.move_all(x, renames) for x in (cats, offer, uses, variants, parts))
        lost = None
        self._cats = cats or {}
        try:
            from ...core import audio_categories as _ac
            self._songs = _ac.partial_songs(scan_dir, self._cats)
        except Exception:                               # noqa: BLE001
            self._songs = set()
        self._uses = uses if isinstance(uses, dict) else None
        # PAD-2172: a project too old for a request map gets one off its card first
        self.set(mixer=self._uses is not None or bool(req_why))
        self._variants = variants if isinstance(variants, dict) else {}
        self._parts = parts if isinstance(parts, dict) else {}
        if self._uses is None and self._sort[0] == "rq":
            self._sort = ("#0", False)
        self.set(req_cap=self._uses is not None, req_tip=_REQ_TIP,
                 req_note=(req_why or "") if self._uses is None else "")
        self._sm_offer = offer if isinstance(offer, dict) else None
        if scan_dir != self._scan_dir:
            # PAD-1209: the Type last picked, in any session
            want = self._pref("audio_type", str)
            self.audio_type_var.set(want if want in _TYPE_KEYS else "All types")
        self._refresh_type_filter()
        self._vg_load(scan_dir)                     # PAD-2335: who says what
        if scan_dir == self._scan_dir:
            old = self._by_rel
            for s in slots:
                prev = old.get(s.rel_path)
                if (prev is not None and prev.info is not None
                        and s.info is None and s.size == prev.size):
                    s.info = prev.info
        self._slots = slots
        self._by_rel = {s.rel_path: s for s in slots}
        saved_loops, saved_keep = {}, {}
        saved_levels = saved_keep_whole = saved_eq = None
        saved_cut_rels = saved_unused = None
        saved_profiles = None
        persisted_trim = bool(self.audio_trim_var.get())
        persisted_cut = bool(self.audio_cut_var.get())
        if scan_dir != self._scan_dir:
            staged = self._load_staged_changes(scan_dir)
            lost = slot_rename.lost_modes(staged, self._by_rel, mode_log)
            self._assign = staged_changes.live_assignments(
                staged.get("audio"), self._by_rel)
            self._missing = staged_changes.missing_picks(
                staged.get("audio"), self._by_rel)
            self._warn_dropped_assignments(staged.get("audio"), scan_dir)
            saved_loops = staged.get("audio_loop") or {}
            saved_keep = staged.get("audio_keep") or {}
            saved_levels = staged.get("audio_levels") or {}
            saved_eq = staged.get("audio_eq") or {}
            saved_keep_whole = list(staged.get("grow_keep_whole") or [])
            saved_cut_rels = list(staged.get("audio_cut_rels") or [])
            saved_unused = list(staged.get("audio_unused") or [])
            saved_profiles = staged.get("audio_profiles")      # PAD-1908
            persisted_trim = bool(staged.get("audio_trim", False))
            persisted_cut = bool(staged.get("audio_cut", False))
            self._restore_change_filter(staged)
            self.audio_group_dups_var.set(False)
            self._load_modes(staged)
        else:
            # PAD-2260: a file renamed outside the app keeps its settings under its new name
            self._move_rels(slot_rename.names_now(
                set().union(self._assign, self._missing, self._level, self._eq, self._modes,
                            self._turns, self._mode_eqs), self._by_rel))
            self._assign = {rel: rep for rel, rep in self._assign.items()
                            if rel in self._by_rel}
            self._missing = {rel: rep for rel, rep in self._missing.items()
                             if rel in self._by_rel}
            for rel, rep in list(self._missing.items()):        # its drive is back
                if os.path.isfile(rep):
                    self._assign.setdefault(rel, rep)
                    del self._missing[rel]
            self._modes = {rel: v for rel, v in self._modes.items()
                           if rel in self._by_rel}
            self._mode_levels = {rel: v for rel, v in self._mode_levels.items()
                                 if rel in self._modes}
            self._turns = {rel: v for rel, v in self._turns.items()
                           if rel in self._by_rel}
            self._random &= set(self._turns)
            self._turn_levels = {rel: v for rel, v in self._turn_levels.items()
                                 if rel in self._turns}
            self._mode_turns = {rel: v for rel, v in self._mode_turns.items()
                                if rel in self._modes}
            self._mode_eqs = {rel: v for rel, v in self._mode_eqs.items()
                              if rel in self._by_rel}
        self._loop = {
            s.rel_path: (bool(saved_loops[s.rel_path])
                         if s.rel_path in saved_loops
                         else self._loop.get(
                             s.rel_path,
                             "loop" in os.path.basename(s.rel_path).lower()))
            for s in slots}
        self._keep = {
            s.rel_path: (bool(saved_keep[s.rel_path])
                         if s.rel_path in saved_keep
                         else self._keep.get(s.rel_path, False))
            for s in slots}
        levels = self._level if saved_levels is None else saved_levels
        self._level = {}
        for rel, db in levels.items():
            if rel not in self._by_rel:
                continue
            try:
                db = int(db)
            except (TypeError, ValueError):
                continue
            if db:
                self._level[rel] = max(min(db, 12), -12)
        from ...core import audio_eq
        eqs = self._eq if saved_eq is None else saved_eq
        self._eq = {}
        for rel, v in (eqs or {}).items():
            c = audio_eq.compact(v) if isinstance(v, dict) else {}
            if c and rel in self._by_rel:
                self._eq[rel] = c
        if self._modes_legacy:
            # PAD-494: before mode files had a loudness of their own, a slot's
            # offset reached them too; they start where those builds put them
            self._modes_legacy = False
            for rel, md in self._modes.items():
                if self._level.get(rel):
                    self._mode_levels[rel] = {m: self._level[rel] for m in md}
        if scan_dir != self._scan_dir:
            self._profiles_load(saved_profiles)          # PAD-1908: after profile 1's, which they start from
        keep_whole = (self._keep_whole if saved_keep_whole is None
                      else saved_keep_whole)
        self._keep_whole = [r for r in keep_whole if r in self._by_rel]
        cut_rels = self._cut_rels if saved_cut_rels is None else saved_cut_rels
        self._cut_rels = [r for r in cut_rels if r in self._by_rel]
        unused = self._unused_rels if saved_unused is None else saved_unused
        self._unused_rels = [r for r in unused if r in self._by_rel]
        if self._like not in self._by_rel or scan_dir != self._scan_dir_prev \
                and scan_dir != self._scan_dir:
            self._like = None
        self._scan_dir = scan_dir
        self._apply_trim_lock(self.mfr, scan_dir,
                              persisted_trim=persisted_trim)
        self.audio_cut_var.set(persisted_cut)
        if self._norm(scan_dir) == self._u_dir:
            self._u_saw()
        else:
            self._u_dir = self._norm(scan_dir)
            self._u_reset()
        self.set(cut_visible=self._audio_grow_active(), leave_out=self._unused_can())
        self._unused_show()
        self._changed = set()
        self._foreign = set()
        if quiet or self._dup_scan_dir and self._dup_scan_dir != scan_dir:
            self._dup_groups = None             # quiet: more files came (PAD-2280)
        elif (self._dup_groups is not None
              and any(r not in self._by_rel
                      for _l, _d, rels in self._dup_groups for r in rels)):
            self._dup_groups = None
        self.set(prefix=self._common_prefix(),
                 modes_share=(self._sm_offer is not None or bool(self._modes)
                              or bool(self._turns) or bool(self._attract) or bool(self._shots)))
        if self.audio_group_dups_var.get():
            self._ensure_dup_groups(quiet=True)
        self._refresh_list()
        self._ci.kick(self)
        rel, self._reveal_rel = self._reveal_rel, None
        if rel not in self._by_rel or not self._reveal_now(rel):
            if not (quiet and self._sel and self._sel[0] in self._row_index):
                self._select_first_row()
        self._start_change_scan()
        listed = getattr(self.window, "picks_listed", None)
        if listed is not None:
            listed()
        self._probe_metadata_async(scan_id)
        # PAD-1068: the Expression lights songs are this scan's; however long it took
        announce = getattr(self.window, "audio_scanned", None)
        if announce is not None:
            announce(scan_dir)
        if lost:
            self._after(0, lambda: self._offer_lost_modes(scan_id, lost))

    def _offer_lost_modes(self, scan_id, lost):
        """PAD-2260: earlier versions left a sound's music modes behind when they renamed it.
        *lost* is :func:`.slot_rename.lost_modes`' find in the project just opened: ask once
        whether to put them back."""
        if self._scan_id == scan_id and self._scan_dir:
            self._settle_lost_modes(lost)

    @rpc
    def find_lost_modes(self):
        """More > Find lost music modes...: look for music modes sounds lost when an earlier
        version renamed them, and always say what came of it."""
        if not self._scan_dir or self._finding_modes:
            return False
        self.log("Replace Audio: looking for lost music modes...", "info")
        self._read_mode_log(None, self._lost_modes_answer)
        return True

    def _read_mode_log(self, look_in, done):
        """Read the project's log for its music modes off the UI thread, then call ``done(log)``.
        *look_in*: a folder the user says the files are in."""
        from ...core import mode_log, staged_changes
        folder = self._scan_dir
        self._finding_modes = True

        def _work():
            try:
                log = mode_log.read(folder, staged_changes.load(folder), look_in)
            except Exception as e:                      # noqa: BLE001
                self._post(self.log, "Replace Audio: couldn't read the project's log (%s)." % e,
                           "error")
                log = None
            self._post(_done, log)

        def _done(log):
            self._finding_modes = False
            if self._scan_dir == folder:                # else another project was opened
                done(log)

        threading.Thread(target=_work, daemon=True, name="mode-log").start()

    def _lost_modes_now(self, log):
        from ...core import slot_rename, staged_changes
        return slot_rename.lost_modes(staged_changes.load(self._scan_dir), self._by_rel, log, True)

    def _lost_modes_answer(self, log):
        lost = self._lost_modes_now(log)
        if lost and (lost["sounds"] or lost["gone"]):
            self._settle_lost_modes(lost, asked=True)
            return
        self.log("Replace Audio: found no lost music modes.", "info")
        compat.messagebox.showinfo("Find lost music modes", _NO_LOST_MODES)

    def _settle_lost_modes(self, lost, asked=False):
        """Ask what to do about *lost*. *asked*: the user started it, so a No changes nothing."""
        folder, yes = self._scan_dir, False
        if lost["sounds"]:
            n = len(lost["sounds"])
            yes = bool(compat.messagebox.askyesno(
                "Put music modes back?",
                "%d sound(s) lost their music modes when an earlier version of the app renamed "
                "them.\n\nPut the music modes back?" % n))
            if self._scan_dir != folder:
                return                          # another project was opened meanwhile
        if lost["gone"] and (yes or not lost["sounds"]):
            names = [re.split(r"[\\/]", f)[-1] for f in lost["gone"]]
            some = "\n".join(names[:6]) + ("\n..." if len(names) > 6 else "")
            self.log("Replace Audio: %d music mode file(s) of renamed sounds can't be found, so "
                     "they can't be put back:\n        %s"
                     % (len(names), "\n        ".join(lost["gone"])), "warning")
            pick = compat.messagebox.askyesno(
                "Find the music files?",
                "%d music file(s) your sounds played in music modes can't be found:\n\n%s\n\n"
                "Choose the folder they are in now?" % (len(names), some))
            if self._scan_dir != folder:
                return
            look_in = self._ask_path("folder", "audio_replacement",
                                     "Choose the folder your music files are in") if pick else None
            if self._scan_dir != folder:
                return
            if look_in:
                self._read_mode_log(look_in, self._lost_modes_from_folder)
                return
        if self._settle_in(folder, lost, yes if lost["sounds"] else None, asked) and yes:
            self._scan_dir = ""                 # read the project again
            self._u_forget()
            self._scan_async()

    def _lost_modes_from_folder(self, log):
        """The user showed where the files are: what is there goes back on."""
        lost = self._lost_modes_now(log)
        folder = self._scan_dir
        put = bool(lost and lost["sounds"])
        if lost and not self._settle_in(folder, lost, True if put else None):
            return
        left = len(lost["gone"]) if lost else 0
        if left or not put:
            compat.messagebox.showinfo(
                "Find lost music modes",
                "Put the music modes back on %d sound(s). %d file(s) were not in that folder, or "
                "it has different files with the same name."
                % (len(lost["sounds"]) if lost else 0, left))
        if put and self._scan_dir == folder:
            self._scan_dir = ""                 # read the project again
            self._u_forget()
            self._scan_async()

    def _settle_in(self, folder, lost, put_back, asked=False):
        """Save the answer to *lost* in *folder*: put back (True), let go (False), or only told
        (None). Returns whether it is saved."""
        from ...core import slot_rename, staged_changes
        data = staged_changes.load(folder)
        if put_back or (put_back is False and not asked):
            slot_rename.restore_modes(data, lost, put_back=put_back)
        else:
            slot_rename.let_go(data, lost)
        try:
            staged_changes.save(folder, data, strict=True)
        except OSError as e:
            self.log("Replace Audio: couldn't save the music modes (%s)." % e, "error")
            return False
        if put_back:
            self.log("Replace Audio: put the music modes back on %d sound(s): %s" % (
                len(lost["sounds"]),
                ", ".join(r.rpartition("/")[2] for r in lost["sounds"])), "success")
        return True

    def _follow_renames(self):
        """Move what this tab holds to the names Auto-name, Music ID or the saved names gave
        its sounds since it last looked (PAD-2260). Returns whether any moved."""
        from ...core import slot_rename
        if not self._scan_dir:
            return False
        renames, self._renames_seen = slot_rename.since(self._scan_dir, self._renames_seen)
        renames = {old: new for old, new in renames.items() if old in self._by_rel}
        self._move_rels(renames)
        return bool(renames)

    def _move_rels(self, renames):
        """Everything this tab holds about the sounds in *renames* (``{old_rel: new_rel}``),
        under their new names. A new per-sound setting belongs in here."""
        from ...core import slot_rename
        if not renames:
            return
        for old, new in renames.items():
            slot = self._by_rel.get(old)
            if slot is not None:
                slot.rel_path = new
                slot.abs_path = os.path.join(self._scan_dir, *new.split("/"))
        dicts = [self._by_rel, self._assign, self._missing, self._loop, self._keep, self._level,
                 self._eq, self._modes, self._mode_levels, self._turns, self._turn_levels,
                 self._mode_turns, self._mode_random, self._mode_turn_levels, self._mode_eqs,
                 self._cats, self._uses, self._variants, self._rep_names]
        for snap in ((self._profiles or {}).get("sets") or {}).values():
            dicts.extend(snap.values())
        for d in dicts:
            slot_rename.move_keys(d, renames)
        for name in ("_random", "_songs", "_changed", "_foreign", "_twins", "_parts", "_sm_offer",
                     "_juke_rep", "_rep_mode", "_current_rel", "_reveal_rel"):
            setattr(self, name, slot_rename.move_all(getattr(self, name), renames))
        for name in ("_keep_whole", "_cut_rels", "_unused_rels", "_sel"):
            setattr(self, name, slot_rename.move_items(getattr(self, name), renames))
        for _label, _dur, rels in (self._dup_groups or ()):
            rels[:] = [renames.get(r, r) for r in rels]
        # a sound of the project can be another one's replacement
        for name in ("_assign", "_missing", "_modes", "_turns", "_mode_turns", "_attract",
                     "_shots", "_juke"):
            setattr(self, name, slot_rename.move_paths(getattr(self, name), self._scan_dir,
                                                       renames))
        self._u_rename(renames, self._scan_dir)

    def _common_prefix(self):
        """The folder most slots share ("audio/" on a Stern extract), so the
        list can leave it off those rows (display only; a row in any other
        folder still shows its folder, and the full path is its tooltip)."""
        import collections
        dirs = collections.Counter(s.rel_path.rpartition("/")[0]
                                   for s in self._slots)
        if not dirs:
            return ""
        d, n = dirs.most_common(1)[0]
        if not d or n * 2 < len(self._slots):
            return ""
        return d + "/"

    def reveal_audio_slot(self, rel):
        """PAD-592: MainWindow.reveal_audio_slot (the Video tab's clip sounds): show one slot on
        this tab, clearing any filter that would hide it. A scan the tab makes on showing lands
        on it."""
        self.window.select_tab(self.ns)
        if rel in self._by_rel and not self._scanning:
            return self._reveal_now(rel)
        self._reveal_rel = rel if self._scanning else None
        return self._scanning

    PICK_VARS = (("audio_search_var", ""), ("audio_type_var", "All types"), ("audio_change_filter_var", "All"),
                 ("audio_hide_unused_var", False), ("audio_group_dups_var", False))

    def _pick_landed(self):
        self._select_first_row()

    def _show_all(self):
        """Every sound in the list: the search and the filters cleared."""
        self._vg_pick = None
        self._like = None
        self.audio_search_var.set("")
        self.audio_type_var.set("All types")
        self.audio_change_filter_var.set("All")
        self.audio_hide_unused_var.set(False)
        self._refresh_list()

    def _reveal_now(self, rel):
        self._pick_reveal(rel)
        if rel not in (self._visible_rels or ()) or self.audio_group_dups_var.get():
            self.audio_group_dups_var.set(False)
            self._show_all()
        if rel not in (self._visible_rels or ()):
            return False
        self._sel = [rel]
        self.set(sel=[rel])
        self._cancel_select_job()
        self._level_sync()
        self._publish_cur()
        self._load_track(rel)
        return True

    def _select_first_row(self):
        if not self._visible_rels:
            return
        self._sel = [self._visible_rels[0]]
        self.set(sel=list(self._sel))
        self._on_select(None)

    def _probe_metadata_async(self, scan_id):
        import queue as queue_mod
        from concurrent.futures import ThreadPoolExecutor, as_completed
        from ...core.audio import detect_audio_info

        pending = [s for s in self._slots if s.info is None]
        if not pending:
            return
        q = queue_mod.SimpleQueue()
        done = threading.Event()

        def _coordinator():
            try:
                workers = min(8, (os.cpu_count() or 4))
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    futs = {ex.submit(detect_audio_info, s.abs_path): s
                            for s in pending}
                    for fut in as_completed(futs):
                        if self._scan_id != scan_id:
                            for f in futs:
                                f.cancel()
                            return
                        try:
                            info = fut.result()
                        except Exception:               # noqa: BLE001
                            info = None
                        q.put((futs[fut].rel_path, info))
            except Exception:                           # noqa: BLE001
                pass
            finally:
                done.set()

        def _drain():
            if self._scan_id != scan_id:
                return
            with self.row_batch("rows"):
                for _ in range(500):
                    try:
                        rel, info = q.get_nowait()
                    except queue_mod.Empty:
                        break
                    self._apply_meta(scan_id, rel, info)
            if not (done.is_set() and q.empty()):
                self._after(100, _drain)

        threading.Thread(target=_coordinator, daemon=True,
                         name="pad-audio-probe").start()
        self._after(0, _drain)

    def _apply_meta(self, scan_id, rel, info):
        if self._scan_id != scan_id:
            return
        slot = self._by_rel.get(rel)
        if slot is None:
            return
        slot.info = info
        i = self._row_index.get(rel)
        if i is not None:
            self.patch_item("rows", i, len=slot.duration_str(),
                            **self._fmt_cells(slot))

    # ------------------------------------------------------------------
    # the on-disk change diff
    # ------------------------------------------------------------------
    def _start_change_scan(self):
        from ...core import checksums, staged_originals

        assets_path = self._assets()
        rels = [s.rel_path for s in self._slots]
        self._change_scan_id += 1
        scan_id = self._change_scan_id
        # (PAD-2280: a running Extract writes these files; it is asked at its end)
        if (not assets_path or not os.path.isdir(assets_path) or not rels
                or self._live_on()):
            self._changed = set()
            self._foreign = set()
            self._twins = {}
            self._mark_change_scan(False)
            return
        self._mark_change_scan(True)

        def _work():
            from ...core import folder_match
            foreign, twins = set(), {}
            try:
                baseline = checksums.read_baseline_any(assets_path)
                rel_set = set(rels)
                snaps = {r for r in staged_originals.snapshot_rels(
                    assets_path) if r in rel_set}
                to_hash = [r for r in rels if r not in snaps]
                changed = snaps | checksums.changed_rels(
                    assets_path, to_hash, baseline=baseline)
                if baseline:
                    foreign, twins = folder_match.foreign_twins(rels,
                                                                baseline)
            except Exception:                           # noqa: BLE001
                changed = set()
            self._post(_apply, changed, foreign, twins)

        def _apply(changed, foreign, twins):
            if self._change_scan_id != scan_id:
                return
            self._changed = set(changed)
            self._foreign = set(foreign)
            self._twins = dict(twins or {})
            self._mark_change_scan(False)
            self._note_foreign_slots(assets_path, self._foreign, self._twins)
            self._refresh_list()
            self._publish_cur()
            announce = getattr(self.window, "audio_compared", None)
            if announce is not None:
                announce(self._scan_dir)

        self._after(0, lambda: threading.Thread(
            target=_work, daemon=True, name="pad-audio-diff").start())

    def _mark_change_scan(self, running):
        self._change_running = bool(running)
        self._publish_status()

    def _note_foreign_slots(self, assets_path, foreign, twins=None):
        key = self._norm(assets_path)
        if self._foreign_notes.get(key) == len(foreign):
            return
        self._foreign_notes[key] = len(foreign)
        if not foreign:
            return
        shown = ", ".join(sorted(foreign)[:3])
        if len(foreign) > 3:
            shown += ", and %d more" % (len(foreign) - 3)
        self.log(
            "%s: %d file(s) in this folder aren't part of this extract (%s). "
            "They are listed here, but nothing on the card matches them so a "
            "build can't use them — usually files copied in from a different "
            "extract, or a mod pack built from a different card (importing "
            "that pack again takes them back out)."
            % ("Audio", len(foreign), shown), "warning")
        twins = twins or {}
        if twins:
            rel = sorted(twins)[0]
            self.log(
                "%s: %d of them are named like one of the card's files but "
                "are a different file type (%s where the card has %s), so "
                "they sit beside their slot instead of in it. Keep your files "
                "in a folder of their own and use \"Replace from folder…\": "
                "it matches names whatever the file type."
                % ("Audio", len(twins), os.path.basename(rel),
                   os.path.basename(twins[rel])), "warning")

    def _not_on_card(self, rel):
        return rel is not None and rel in self._foreign

    def _changed_on_disk(self, rel):
        if rel in self._changed:
            return True
        from ...core import staged_originals
        return staged_originals.snapshot_path(self._scan_dir, rel) is not None

    def _changed_on_disk_cell(self, rel):
        name = self._remembered_rep_name(rel)
        return ("✓ changed on disk (%s)" % name if name
                else "✓ changed on disk")

    def _rep_pane_empty_text(self, rel, default):
        from ...core import staged_originals
        if rel is None or not self._changed_on_disk(rel):
            return default
        if self._not_on_card(rel):
            twin = (self._twins or {}).get(rel)
            if twin:
                fix = ("keep your files in a folder of their own and use "
                       "\"Replace from folder…\" above, which matches names "
                       "whatever the file type." if twin in self._by_rel else
                       "extract the card again into a fresh folder, keep your "
                       "files in a folder of their own, and use \"Replace "
                       "from folder…\" there, which matches names whatever "
                       "the file type.")
                return ("this file is not part of this extract. The card's "
                        "file is %s and this one is %s: a file dropped into "
                        "the project folder only counts under the card's "
                        "exact name, file type included, so the next build "
                        "cannot use it. Instead, %s"
                        % (os.path.basename(twin), os.path.basename(rel),
                           fix))
            return ("this file is not part of this extract — nothing on the "
                    "card matches its name, so the next build cannot put it "
                    "anywhere. Files copied in from a different extract do "
                    "this (a scene picture's or glyph's name ends in a "
                    "fingerprint of the card it came from, so a copy from "
                    "another card, or from one already built with changes, "
                    "is named differently), and so does a mod pack made from "
                    "an older extract. Use \"Transfer Mods to New Version\" on "
                    "the Mod Pack tab to carry changes over by content instead "
                    "of by name.")
        if staged_originals.snapshot_path(self._scan_dir, rel):
            return default
        return ("already changed on disk — the change is on the left, and it "
                "is what the next build puts on the card. No original was "
                "saved for this slot.")

    # ------------------------------------------------------------------
    # the staged-changes sidecar
    # ------------------------------------------------------------------
    def _load_staged_changes(self, assets_dir):
        from ...core import staged_changes
        data = staged_changes.load(assets_dir)
        self._rep_names_dir = assets_dir
        self._rep_names = {
            rel: str(name)
            for rel, name in (data.get("replacement_names") or {}).items()
            if isinstance(name, str) and name.strip()}
        return data

    def _remembered_rep_name(self, rel):
        if not self._scan_dir or not self._rep_names:
            return ""
        if self._norm(self._scan_dir) != self._norm(
                self._rep_names_dir or "\0"):
            return ""
        return self._rep_names.get(rel, "")

    def _warn_dropped_assignments(self, saved, scan_dir):
        from ...core import staged_changes, staged_originals
        dropped = staged_changes.dropped_assignments(saved, self._by_rel)
        if not dropped:
            return
        any_pending = False
        for rel, path, why in dropped[:6]:
            alt = staged_changes.same_stem_sibling(path)
            hint = ('\n        (a file named "%s" IS in that folder — same '
                    "name, different extension. If that's this clip "
                    "re-exported, re-pick it.)" % alt) if alt else ""
            if staged_originals.snapshot_path(scan_dir, rel):
                self.log(
                    'Note: "%s" already holds its %s replacement (changed on '
                    'disk) — nothing is lost.  But the source file it was '
                    'made from wasn\'t found (%s), so it can\'t be '
                    're-applied until it\'s re-picked:\n        %s%s'
                    % (rel, "audio", why, path, hint), "info")
            elif rel in self._by_rel:
                # Simon (2026-12-21): kept in the project, not dropped
                self.log(
                    'The %s replacement for "%s" is kept, but its file can\'t '
                    'be found (%s):\n        %s%s'
                    % ("audio", rel, why, path, hint), "warning")
            else:
                any_pending = True
                self.log(
                    'Saved %s replacement for "%s" wasn\'t restored — %s:\n'
                    '        %s%s' % ("audio", rel, why, path, hint), "error")
        if len(dropped) > 6:
            self.log("…and %d more saved %s replacement(s) like this."
                     % (len(dropped) - 6, "audio"),
                     "error" if any_pending else "info")
        key = self._norm(scan_dir)
        if getattr(self.window, "_relink_hint_for", None) != key:
            self.window._relink_hint_for = key
            self.log(
                'Moved this project (or the files it points at) to another '
                'PC or drive? Project ▾ → "Relink moved files…" searches a '
                'folder you pick and re-points every one of these at once.',
                "info")

    def _restore_change_filter(self, staged):
        # PAD-1209: Show and Hide unused are app-wide, remembered between
        # sessions; a folder saved before that still says what it was
        # filtered to until they are first picked
        self.audio_change_filter_var.set("All")
        val = self._pref("audio_show", str)
        if val not in _CHANGE_FILTER_VALUES:
            val = staged.get("audio_change_filter")
        if val in _CHANGE_FILTER_VALUES:
            self.audio_change_filter_var.set(val)
        elif "audio_changed_only" in staged:
            self.audio_change_filter_var.set(
                "Changed" if staged["audio_changed_only"] else "All")
        hide = self._pref("audio_hide_unused", bool)
        if hide is None:
            hide = bool(staged.get("audio_hide_unused"))
        self.audio_hide_unused_var.set(hide)

    def _save_staged_changes(self):
        """Persist this tab's part of the folder's sidecar (the Tk window's
        ``_save_staged_changes``, audio sections): every other tab's
        sections are read back and kept."""
        from ...core import history_log, staged_changes
        assets_dir = self._assets()
        if not assets_dir or not os.path.isdir(assets_dir):
            return
        if not (self._scan_dir and self._norm(self._scan_dir)
                == self._norm(assets_dir)):
            return
        if self._follow_renames():              # PAD-2260: Auto-name is still at it
            self._refresh_list()
        data = staged_changes.load(assets_dir)
        # Simon (2026-12-21): a pick whose file can't be reached stays recorded
        for rel in [r for r in self._missing if r in self._assign]:
            del self._missing[rel]
        picks = staged_changes.with_missing(self._assign, self._missing)
        hist = history_log.diff_assignments("audio", data.get("audio"),
                                            picks)
        hist.append(history_log.diff_scalar(
            'audio  option "Trim / pad replacements to the original '
            'slot length"',
            data.get("audio_trim"), bool(self.audio_trim_var.get())))
        data["audio"] = picks
        data["audio_loop"] = dict(self._loop)
        data["audio_keep"] = dict(self._keep)
        # PAD-1908: the sidecar's loudness and EQ are profile 1's, whichever profile is shown
        prof_json, shown_snap = self._profiles_json()
        if prof_json:
            data["audio_profiles"] = prof_json
        else:
            data.pop("audio_profiles", None)
        try:
            data["audio_levels"] = {rel: int(db) for rel, db
                                    in self._level.items() if db}
            data["audio_eq"] = {rel: dict(v) for rel, v in self._eq.items()
                                if v and rel in self._by_rel}
            modes = self._modes_json()
        finally:
            if shown_snap is not None:
                from ...plugins.stern import audio_profiles as _APr
                _APr.restore(self, shown_snap)
        data["grow_keep_whole"] = [r for r in self._keep_whole
                                   if r in self._by_rel]
        # PAD-1741: the replacements cut to the original's length one at a time
        cut_rels = [r for r in self._cut_rels if r in self._by_rel]
        if cut_rels:
            data["audio_cut_rels"] = cut_rels
        else:
            data.pop("audio_cut_rels", None)
        unused = sorted(r for r in self._unused_rels if r in self._by_rel)        # PAD-2685
        if unused:
            data["audio_unused"] = unused
        else:
            data.pop("audio_unused", None)
        if modes:
            data["sound_modes"] = modes
        else:
            data.pop("sound_modes", None)
        data["audio_trim"] = bool(self.audio_trim_var.get())
        # PAD-1741: only a ticked box is written, so a project that never
        # used it keeps its staged changes as they were
        hist.append(history_log.diff_scalar(
            "audio  option \"Cut to the original's length\"",
            bool(data.get("audio_cut")), bool(self.audio_cut_var.get())))
        if self.audio_cut_var.get():
            data["audio_cut"] = True
        else:
            data.pop("audio_cut", None)
        data["audio_change_filter"] = self.audio_change_filter_var.get()
        if self.audio_hide_unused_var.get():
            data["audio_hide_unused"] = True
        else:
            data.pop("audio_hide_unused", None)
        names = dict(data.get("replacement_names") or {})
        for rel, path in self._assign.items():
            if isinstance(path, str) and path.strip():
                names[rel] = os.path.basename(path)
        if names:
            data["replacement_names"] = names
        staged_changes.save(assets_dir, data)
        self._u_saved()                     # PAD-2618
        history_log.record(assets_dir, [h for h in hist if h])
        cb = self.window.cb.get("on_folder_state_written")
        if cb is not None:
            cb(assets_dir)
        self._memory_soon()

    # ------------------------------------------------------------------
    # the trim / pad lock and the Advanced marker
    # ------------------------------------------------------------------
    def _apply_trim_lock(self, mfr, assets_dir=None, persisted_trim=None):
        if mfr is None:
            return False
        try:
            forces = mfr.audio_forces_length_match(assets_dir)
        except TypeError:
            forces = mfr.audio_forces_length_match()
        if forces:
            self.audio_trim_var.set(True)
        else:
            self.audio_trim_var.set(bool(persisted_trim))
        note = (mfr.audio_length_note() or "").strip()
        self.set(trim_visible=not forces,
                 trim_tip=("When on, a replacement longer or shorter than the "
                           "original is trimmed or padded to the original slot "
                           "length before Write. When off, the replacement is "
                           "used as-is." + (("\n\n" + note) if note else "")))
        return forces

    def _refresh_adv_marker(self):
        keys = ADV_DEFAULTS if getattr(self, "_adv_full", True) \
            else ADV_LOUDNESS_KEYS
        d = {k: ADV_DEFAULTS[k] for k in keys}
        d.update({k: v for k, v in self._advanced.items()
                  if k in d and v is not None})
        self.set(adv_marker=d != {k: ADV_DEFAULTS[k] for k in keys})

    # ------------------------------------------------------------------
    # the list
    # ------------------------------------------------------------------
    def _refresh_type_filter(self):
        from ...core import audio_categories as _ac
        self._music_by_length = _ac.needs_length_fallback(self._cats, self._songs)
        useful = any(c != "other" for c in self._cats.values())
        if not useful:
            self.audio_type_var.set("All types")
        self.set(type_useful=useful)

    def _change_filter_pred(self):
        mode = self.audio_change_filter_var.get()
        unused = set(self._unused_rels)
        if mode == _SOUND_OUT and self._unused_can():
            return unused.__contains__
        if mode not in ("Changed", "Unchanged"):
            return None
        # PAD-494: a slot with files for other music modes is a change too
        touched = set(self._assign) | self._changed | set(self._modes) | set(self._turns) | unused
        want = mode == "Changed"
        return lambda rel: (rel in touched) == want

    def _cat_key_fn(self):
        from ...core import audio_categories as _ac
        cats = self._cats
        by_length = bool(self._music_by_length)
        variants = self._variants

        def _cat_key(s):
            dur = s.duration or _ac.name_duration_seconds(
                os.path.basename(s.rel_path)) or 0.0
            # a file of variants plays one of them at a time (PAD-637)
            dur /= variants.get(s.rel_path, 1)
            return _ac.effective_category(cats.get(s.rel_path, "other"), dur,
                                          by_length)
        return _cat_key

    def _level_disp(self, rel):
        db = self._level.get(rel) or 0
        out = "%+d dB" % db if db else ""
        if self._eq.get(rel):
            out = (out + " · EQ") if out else "EQ"
        return out

    def _fmt_cells(self, s):
        """The Format cell, and its tip when the file is several variants of one
        sound one after another (PAD-637)."""
        if self._is_waiting(s.rel_path):
            return {"fmt": WAITING, "w": True}
        nv = self._variants.get(s.rel_path)
        if not nv:
            return {"fmt": s.format_summary()}
        return {"fmt": "%s · %d variants" % (s.format_summary(), nv),
                "fmt_tip": _variants_lines(nv, s.duration)}

    def _row(self, s, cat_disp, depth=0):
        rel = s.rel_path
        rep = self._assign.get(rel)
        is_changed = rel in self._changed
        gone = None if rep else self._missing.get(rel)
        if rep:
            rep_disp = os.path.basename(rep)
            tag = "ondisk" if is_changed else "picked"
        elif gone:
            from ...core import staged_changes
            rep_disp = "%s %s" % (os.path.basename(gone), staged_changes.MISSING_MARK)
            tag = "missing"
        elif self._not_on_card(rel):
            rep_disp, tag = _NOT_ON_CARD_MARK, "stray"
        elif is_changed:
            rep_disp, tag = self._changed_on_disk_cell(rel), "ondisk"
        elif self._unused_applies(rel):
            rep_disp, tag = _SOUND_OUT_CELL, "out"
        else:
            rep_disp, tag = self._juke_cell(rel) or "Choose…", ""
        row = {"k": rel, "len": s.duration_str(), "fmt": s.format_summary(),
               "type": cat_disp, "rep": rep_disp, "t": tag,
               "loop": bool(self._loop.get(rel)),
               "keep": bool(self._keep.get(rel)),
               "lvl": self._level_disp(rel)}
        if gone:
            row["mt"] = staged_changes.missing_tip(gone)
        if rel in self._cut_rels and not self.audio_cut_var.get():
            row["cut"] = True               # PAD-1741
        md = self._modes.get(rel)
        if md:
            row["md"] = sorted(md)
            row["md_tip"] = self._modes_words(rel)
            row["md_paths"] = [f for _m, f in sorted((self._modes.get(rel) or {}).items())]   # PAD-2430
        tn = self._turns.get(rel)
        mtn = self._mode_turns.get(rel) or {}
        if tn or mtn:
            row["tn"] = (len(tn) + 1 if tn else 0) + sum(len(v) + 1 for v in mtn.values())
            row["tn_tip"] = self._turns_words(rel)
            row["tn_paths"] = list(self._turns.get(rel) or []) + [
                f for _m, fs in sorted((self._mode_turns.get(rel) or {}).items()) for f in fs]
            if rel in self._random or self._mode_random.get(rel):
                row["tr"] = True
        if rel in self._comments:
            row["cm"] = self._comments[rel]
        uses = self._uses.get(rel) if self._uses else None
        if uses is not None:
            row["rq"] = len(uses)
            row["rq_tip"] = _uses_lines(uses)
        row.update(self._fmt_cells(s))
        row.update(_song_cells(rel, self._parts))
        # Simon (2026-11-21): Origin - the official card's sound, or custom
        info = getattr(self, "_origin_info", None)
        if info:
            from ...core import asset_origin
            og = asset_origin.origin_of(info, rel)
            if og:
                row["og"] = og
        mk = self._mark_of(rel)
        if mk:
            row["mk"] = mk
        vid = self._vg_ids.get(rel)
        if vid is not None:                         # PAD-2335
            row["vo"] = self._vg.label(vid)
            if not self._vg.names.get(vid):
                row["vn"] = True                    # nobody named it: drawn dim
        if depth:
            row["d"] = depth
        return row

    def _origins(self):
        """The project's Origin record (core/asset_origin.py, cached there), worked out once per list."""
        try:
            from ...core import asset_origin
            self._origin_info = asset_origin.origins(self._scan_dir) if self._scan_dir else None
        except Exception:                                # noqa: BLE001 - the rows go out without it
            self._origin_info = None
        return self._origin_info

    def _origin_word(self, rel):
        info = getattr(self, "_origin_info", None)
        if not info:
            return ""
        from ...core import asset_origin
        return asset_origin.origin_of(info, rel) or ""

    def _refresh_list(self):
        """The Tk ``_refresh_audio_list``: filter, sort, (group), count."""
        if self._pick_gate():
            return
        self._vg_index()
        query = (self.audio_search_var.get() or "").strip().lower()
        type_key = _TYPE_KEYS.get(self.audio_type_var.get())
        change_ok = self._change_filter_pred()
        # PAD-1105: a sound no request plays reads None; a blank cell (a music
        # bank's song, or no request map at all) is not known to be unused
        uses_map = self._uses if self.audio_hide_unused_var.get() else None
        _cat_key = self._cat_key_fn()
        comments = self._load_comments()

        def _cat_disp(s):
            return _CAT_DISP.get(_cat_key(s), "Other")

        def _passes(s):
            if not self._pick_ok(s.rel_path):
                return False
            if change_ok is not None and not change_ok(s.rel_path):
                return False
            if not self._vg_ok(s.rel_path):
                return False
            if uses_map and uses_map.get(s.rel_path, None) == []:
                return False
            if type_key is None:
                return True
            return _cat_key(s) == type_key

        def _named(s):
            return query in s.rel_path.lower() or query in (
                comments.get(s.rel_path) or "").lower()

        slots = [s for s in self._slots if _passes(s)]
        hits = {}
        if self._like:
            slots, rank = self._like_order(slots)
        else:
            slots, hits, rank = self._ci_order(query, slots, _named)
        listed = {s.rel_path for s in slots}
        col, desc = self._sort
        changed = self._changed
        self._origins()

        def _key(s):
            if col == "len":
                return (s.duration,)
            if col == "fmt":
                return (s.format_summary().lower(), s.rel_path.lower())
            if col == "rep":
                rep = self._assign.get(s.rel_path)
                if rep:
                    return (0, os.path.basename(rep).lower())
                if s.rel_path in changed:
                    return (1, "")
                return (2, "")
            if col == "loop":
                return (1 if self._loop.get(s.rel_path) else 0,)
            if col == "keep":
                return (1 if self._keep.get(s.rel_path) else 0,)
            if col == "lvl":
                return (self._level.get(s.rel_path, 0),)
            if col == "rq":
                uses = self._uses.get(s.rel_path) if self._uses else None
                return (-1 if uses is None else len(uses), s.rel_path.lower())
            if col == "type":
                return (_cat_disp(s), s.rel_path.lower())
            if col == "voice":
                return self._vg_sort(s.rel_path) + (s.rel_path.lower(),)
            if col == "org":
                return (self._origin_word(s.rel_path), s.rel_path.lower())
            if col == "mark":
                return (self._mark_sort(s.rel_path), s.rel_path.lower())
            if col == "cm":
                # the sounds with a comment first, A to Z
                cm = comments.get(s.rel_path)
                return (0 if cm else 1, (cm or "").lower(),
                        s.rel_path.lower())
            return (s.rel_path.lower(),)

        rows, visible = [], []
        # best first is an order of its own: a group would pull copies out
        grouped = (rank is None and bool(self.audio_group_dups_var.get())
                   and self._dup_groups is not None
                   and self._dup_scan_dir == self._scan_dir)
        if grouped:
            in_groups = set()
            for gidx, (label, dur_str, rels) in enumerate(self._dup_groups):
                members = [self._by_rel[r] for r in rels if r in self._by_rel]
                shown = [m for m in members if m.rel_path in listed]
                if len(members) < 2 or not shown:
                    continue
                in_groups.update(m.rel_path for m in shown)
                if col == "#0":
                    if desc:
                        shown = list(reversed(shown))
                else:
                    shown = sorted(shown, key=_key, reverse=desc)
                touched_n = sum(1 for m in members
                                if m.rel_path in self._assign
                                or m.rel_path in changed)
                giid = _GROUP + str(gidx)
                is_open = giid in self._open_groups
                rows.append({
                    "k": giid, "g": 1, "open": is_open,
                    "label": "%s — %d copies" % (label, len(members)),
                    "len": dur_str,
                    "rep": ("%d of %d modded" % (touched_n, len(members))
                            if touched_n else "")})
                for m in shown:
                    visible.append(m.rel_path)
                    if is_open:
                        rows.append(self._row(m, _cat_disp(m), depth=1))
            rest = [s for s in slots if s.rel_path not in in_groups]
            rest.sort(key=_key, reverse=desc)
            for s in rest:
                visible.append(s.rel_path)
                rows.append(self._row(s, _cat_disp(s)))
        else:
            slots.sort(key=rank or _key, reverse=desc)
            for s in slots:
                visible.append(s.rel_path)
                rows.append(self._row(s, _cat_disp(s)))

        total = len(self._slots)
        changed_total = len(set(self._assign) | changed | set(self._modes)
                            | set(self._turns))
        shown_n = len(slots)
        if total == 0:
            status = ""
            hint = self._idle_hint()
        else:
            extra = self._ci_shown(slots, hits) if hits else \
                "  (%d shown)" % shown_n if shown_n != total else ""
            status = "%d of %d slots changed%s" % (changed_total, total,
                                                   extra)
            hint = ""
            if shown_n == 0:
                hint = ("Nothing matches the Search / Show / Type filters%s."
                        % (" or Show unused" if uses_map else ""))
                if self._like:
                    hint = self._like_hint()
                elif self._vg_pick is not None:
                    hint = "No line of this voice matches the other filters."
                elif not query and type_key == "callouts":
                    hint = ("No call-outs identified in this folder yet.\n"
                            "Tick \"Auto-name call-outs\" on the Extract tab "
                            "and press Auto-name now to transcribe and name "
                            "the speech files.")
                elif not query and type_key == "music":
                    hint = ("No music identified in this folder — no music "
                            "banks and no Auto-name music results.")
                    if self._music_by_length:
                        hint = ("No music identified in this folder — no "
                                "music banks, no track 20 seconds or longer, "
                                "and no Auto-name music results.")
                elif not query and type_key is None:
                    mode = self.audio_change_filter_var.get()
                    if mode == "Unchanged":
                        hint = ("Every slot in this folder has a replacement "
                                "or already differs from the extract — "
                                "nothing is left unchanged.")
                    elif mode == "Changed":
                        hint = "Nothing in this folder has been changed yet."
        if self._scanning:
            rows, hint = [], "Scanning for audio files…"
        elif self._dup_scanning:
            rows = []
            hint = ("⏳  Scanning the sound banks for duplicates…\n"
                    "(about ten seconds)")
        self._visible_rels = visible
        self._row_index = {r["k"]: i for i, r in enumerate(rows)}
        self._status_base = status
        # keep the selection on rows that are still there
        keep = set(visible) | {r["k"] for r in rows}
        sel = [r for r in self._sel if r in keep]
        if sel != self._sel:
            self._sel = sel
        # PAD-1176: "Show comments" shows / hides the Comment column; until
        # it is first ticked or unticked the column shows once a sound has one
        shown = self._show_comments_pref()
        if shown is None:
            shown = bool(comments)
        self.set(rows=rows, empty=hint, sel=list(self._sel),
                 like=self._like and {
                     "rel": self._like,
                     "name": os.path.basename(self._like)},
                 sort={"key": col, "desc": desc}, comments=shown,
                 dup_scanning=self._dup_scanning, attract=self._attract_state(),
                 jukebox=self._jukebox_state(), shots=self._shots_state())
        self._publish_status()
        self._update_clear_all()
        self._level_sync()
        self._publish_cur()
        self._memory_soon()

    # ------------------------------------------------------------------
    # PAD-1005: the machine's memory, known before a Write
    # ------------------------------------------------------------------
    def _memory_soon(self):
        """Estimate how much of the machine's memory the card's sounds will take
        (:mod:`...plugins.stern.memory_budget`) off the UI thread, and show it beside the status
        (``mem``: None where it does not apply). An owner found out only at Write time that his
        songs at random did not fit, and asked what the limit was; it applies where a build puts
        sounds into sound banks: a Spike 2 project with music modes' files or files in turn."""
        self._unused_show()
        self._mem_gen += 1
        gen = self._mem_gen
        if self._room_soon(gen):
            return
        offer = self._sm_offer
        project = self._scan_dir
        if (offer is None or offer.get("why") or not project or self._scanning
                or "picks" in offer         # parity: the bank budget is Stern's sound banks
                or not (any(self._modes.values()) or any(self._turns.values()))):
            self.set(mem=None)
            return
        trim = bool(self.audio_trim_var.get())
        keep = set(self._keep_whole)
        slots = [(s.rel_path, s.abs_path, s.info) for s in self._slots]
        modes = {rel: dict(v) for rel, v in self._modes.items() if v}
        mturns = {rel: {m: list(f) for m, f in by.items()} for rel, by in self._mode_turns.items()}
        turns = {rel: list(v) for rel, v in self._turns.items() if v}
        cut = bool(self.audio_cut_var.get())
        cut_rels = set(self._cut_rels)
        assign = {} if cut else {
            rel: p for rel, p in self._assign.items()
            if isinstance(p, str) and p.strip() and (not trim or rel in keep)
            and rel not in cut_rels}
        juke = [str(g.get("audio") or "") for g in self._juke]
        uses = dict(self._uses) if isinstance(self._uses, dict) else None
        freed = self._unused_freed()[1]

        def _work():
            try:
                got = _memory_estimate(project, slots, modes, mturns, turns, assign, juke,
                                       uses=uses, cut=cut, cut_rels=cut_rels, freed=freed)
            except Exception:                           # noqa: BLE001 - the chip is left off
                got = None
            self._post(self._memory_show, gen, got)
        threading.Thread(target=_work, daemon=True, name="pad-audio-memory").start()

    def _room_soon(self, gen):
        """PAD-2668: the room on a maker's sound chips (``Manufacturer.audio_room``) in the same
        note, worked out off the UI thread. False: this maker has no such limit."""
        from ...core.registry import Manufacturer
        mfr, project = self.mfr, self._scan_dir
        if mfr is None or type(mfr).audio_room is Manufacturer.audio_room:
            return False
        if not project or self._scanning:
            self.set(mem=None)
            return True
        assigned = {rel: p for rel, p in self._assign.items() if isinstance(p, str) and p.strip()}
        levels = dict(self._level)

        def _work():
            try:
                got = mfr.audio_room(project, assigned, levels, lambda: gen != self._mem_gen)
            except Exception:                           # noqa: BLE001 - the note is left off
                got = None
            self._post(self._room_show, gen, got)
        threading.Thread(target=_work, daemon=True, name="pad-audio-room").start()
        return True

    def _room_show(self, gen, got):
        if gen == self._mem_gen:
            self.set(mem=got)

    def _memory_show(self, gen, got):
        if gen != self._mem_gen:
            return
        if not got:
            self.set(mem=None)
            return
        from ...plugins.stern import memory_budget as _MB
        text, kind, head, lines = _MB.words(got)
        self.set(mem={"text": text, "kind": kind, "head": head, "lines": lines})

    def _idle_hint(self):
        if self._cancelled:
            return "Scan canceled — click Scan to try again."
        if not self._scan_dir:
            return "Set the project folder on the Extract tab, then click Scan."
        return "No .wav / .ogg audio found in this folder."

    def _publish_status(self, text=None):
        if text is not None:
            self._status_base = text
        base = self._status_base
        if self._change_running and base and not base.endswith(
                _CHANGE_SCAN_NOTE):
            base = base + _CHANGE_SCAN_NOTE
        self.set(status=base)

    # ------------------------------------------------------------------
    # page calls: filters, sort, groups
    # ------------------------------------------------------------------
    @rpc
    def set_show(self, value):
        """Show: All / Changed / Unchanged (remembered between sessions)."""
        if value not in _CHANGE_FILTER_VALUES:
            return False
        self.audio_change_filter_var.set(value)
        self._remember_pref("audio_show", value)
        self._save_staged_changes()
        return True

    @rpc
    def set_hide_unused(self, on):
        """PAD-1105: leave out the sounds whose Requests read None (remembered
        between sessions). PAD-1275: the tick reads "Show unused" now, so it
        sends the opposite of what it shows."""
        self.audio_hide_unused_var.set(bool(on))
        self._remember_pref("audio_hide_unused", bool(on))
        self._save_staged_changes()
        return True

    @rpc
    def set_type(self, value):
        if value != "All types" and value not in _TYPE_KEYS:
            return False
        self.audio_type_var.set(value)
        self._remember_pref("audio_type", value)
        if value not in ("All types", "Callouts"):
            self._vg_pick = None                    # a voice's lines are callouts: nothing would be left
        self._refresh_list()
        return True

    @rpc
    def set_cut(self, on):
        """PAD-1741: "Cut to the original's length": a replacement longer than
        the sound it replaces (and a music mode's file) is cut to that sound's
        length on Write instead of growing the sound bank."""
        if not self._audio_grow_active():
            return False
        self.audio_cut_var.set(bool(on))
        self._save_staged_changes()
        if self._current_rel and self._assign.get(self._current_rel):
            self._load_rep_pane(self._current_rel)
        self._memory_soon()
        return True

    @rpc
    def set_trim(self, on):
        if not self.get("trim_visible"):
            return False
        self.audio_trim_var.set(bool(on))
        self._save_staged_changes()
        return True

    @rpc
    def set_play_subst(self, on):
        """"Play replacements": ticking it turns "Play sequentially" on."""
        self.audio_play_subst_var.set(bool(on))
        if (self.audio_play_subst_var.get()
                and not self.audio_play_through_var.get()):
            self.audio_play_through_var.set(True)
        return True

    @rpc
    def sort(self, col):
        if col not in _SORT_DEFAULT_DESC:
            return False
        cur = self._sort
        if self._ci_click(col, self._ci_query()):
            cur = None
        if cur and cur[0] == col:
            self._sort = (col, not cur[1])
        else:
            self._sort = (col, _SORT_DEFAULT_DESC[col])
        self._refresh_list()
        return True

    # PAD-1176 / PAD-1209: toolbar choices kept app-wide in settings.json
    _SHOW_COMMENTS_KEY = "audio_show_comments"

    def _show_comments_pref(self):
        """True / False once "Show comments" was ticked or unticked; None
        before (the Comment column then shows once a sound has a comment)."""
        return self._pref(self._SHOW_COMMENTS_KEY, bool)

    @rpc
    def set_show_comments(self, on):
        """PAD-1176: show or hide the Comment column, remembered between
        sessions; hiding the column the list is sorted by sorts by name."""
        on = bool(on)
        self._remember_pref(self._SHOW_COMMENTS_KEY, on)
        if not on and self._sort and self._sort[0] == "cm":
            self._sort = ("#0", False)
        self._refresh_list()
        return True

    @rpc
    def set_group_dups(self, on):
        self.audio_group_dups_var.set(bool(on))
        if self.audio_group_dups_var.get():
            self._ensure_dup_groups()
        return True

    @rpc
    def toggle_group(self, gid):
        if gid in self._open_groups:
            self._open_groups.discard(gid)
        else:
            self._open_groups.add(gid)
        self._refresh_list()
        return True

    # ------------------------------------------------------------------
    # duplicate grouping (CGC)
    # ------------------------------------------------------------------
    def _dup_siblings(self, rel):
        if not self._dup_groups:
            return []
        for _label, _dur, rels in self._dup_groups:
            if rel in rels:
                return [r for r in rels if r != rel and r in self._by_rel]
        return []

    def _fanout_to_copies(self, rel):
        rep = self._assign.get(rel)
        siblings = self._dup_siblings(rel)
        if not rep or not siblings:
            return
        for sib in siblings:
            self._assign[sib] = rep
        self._save_staged_changes()
        self.log("Replace Audio: applied %s to %d duplicate cop%s of %s"
                 % (os.path.basename(rep), len(siblings),
                    "y" if len(siblings) == 1 else "ies", rel), "info")
        self._refresh_list()
        self._publish_status("Applied to %d duplicate copy%s of this sound."
                             % (len(siblings),
                                "" if len(siblings) == 1 else "ies"))

    def _ensure_dup_groups(self, quiet=False):
        assets = self._scan_dir or self._assets()
        mfr = self.mfr
        if (not assets or not os.path.isdir(assets)
                or getattr(mfr, "find_duplicate_sounds", None) is None):
            return
        if self._dup_groups is not None and self._dup_scan_dir == assets:
            self._refresh_list()
            return
        if self._dup_scanning:
            return
        self._dup_scan_id += 1
        my_id = self._dup_scan_id
        self._dup_scanning = True
        self._refresh_list()
        self._publish_status("Grouping duplicates…")

        def _work():
            try:
                res = mfr.find_duplicate_sounds(assets)
            except Exception as e:                      # noqa: BLE001
                res = e
            self._post(self._apply_dup_groups, my_id, assets, res, quiet)

        threading.Thread(target=_work, daemon=True,
                         name="pad-audio-dups").start()

    def _apply_dup_groups(self, my_id, assets, res, quiet=False):
        if my_id != self._dup_scan_id:
            return
        self._dup_scanning = False
        if isinstance(res, Exception):
            self._dup_groups = []
            self.audio_group_dups_var.set(False)
            self._refresh_list()
            if not quiet:
                compat.messagebox.showinfo("Can't group duplicates", str(res))
            return

        def _dur(sec):
            m, s = divmod(max(0.0, float(sec or 0)), 60)
            return "%d:%06.3f" % (int(m), s)

        groups = []
        for g in getattr(res, "groups", ()):
            rels = [os.path.relpath(s.wav_path, assets).replace(os.sep, "/")
                    for s in g.slots if s.wav_path]
            if len(rels) >= 2:
                stem = os.path.splitext(os.path.basename(rels[0]))[0]
                groups.append((stem, _dur(g.duration_seconds), rels))
        self._dup_groups = groups
        self._dup_scan_dir = assets
        self._refresh_list()

    # ------------------------------------------------------------------
    # selection and the preview panes
    # ------------------------------------------------------------------
    def _selected_rel(self):
        return self._sel[0] if self._sel else None

    def _selected_slot_rels(self):
        return [r for r in self._sel if r in self._by_rel]

    @rpc
    def select(self, rels, playing=None):
        """The page's selection changed (click, Shift/Ctrl-click, arrows).
        *playing* names the pane that was playing at the time ("orig" /
        "rep" / None), so click-through listening keeps going."""
        rels = [r for r in (rels or []) if isinstance(r, str)]
        self._sel = rels
        self.set(sel=list(rels))
        self._on_select(playing)
        return True

    def _on_select(self, playing):
        self._level_sync()
        self._publish_cur()
        self._cancel(self._select_job)
        self._select_job = self._after(250, self._preview_selected, playing)

    def _preview_selected(self, playing=None):
        self._select_job = None
        rel = self._selected_rel()
        if rel is None or rel == self._current_rel:
            return
        resume = playing if playing in ("orig", "rep") else None
        self._load_track(rel, autoplay=resume)

    def _cancel_select_job(self):
        self._cancel(self._select_job)
        self._select_job = None

    def _publish_cur(self):
        rel = self._selected_rel()
        if rel is None or rel not in self._by_rel:
            self.set(cur=None)
            return
        self.set(cur={"rel": rel, "assigned": bool(self._assign.get(rel)),
                      "built": rel in self._changed})

    def _pane_publish(self, side):
        self.set(panes=dict(self._panes))

    def _pane_load(self, side, path, dur=0.0, limit_fn=None, autoplay=False,
                   label=None, gain_db=0.0, base=None, rel=None, eq=None):
        """Load *path* into pane *side*: the page's player gets the file at
        once; its length (ffprobe), the trim / grow marks and the strip
        picture come from a worker and land when ready.  *rel* names the
        row whose own sound this is (PAD-1074: that row's play button turns
        into a stop button while it plays); a mode's file, a jukebox song or
        a picked file leaves it None.

        *eq* (PAD-1774), when it changes the sound, makes the pane play and
        draw an EQ'd copy of *path*, made by the same filter chain the build
        uses; the copy lands when it is ready."""
        from ...core import audio_eq
        if eq and audio_eq.is_active(eq):
            return self._pane_load_eq(side, path, dur, limit_fn, autoplay,
                                      label, gain_db, base, rel, eq)
        self._pane_ids[side] += 1
        lid = self._pane_ids[side]
        pane = self._panes[side]
        v = pane["v"] + 1
        base = base or pane["base"]
        from ...core import audio as _audio
        have_ffmpeg = bool(_audio.find_ffmpeg())
        self._panes[side] = {
            "base": base, "name": label or os.path.basename(path),
            "path": path, "dur": float(dur or 0.0), "limit": None,
            "grow_from": None, "gain": float(gain_db or 0.0), "hint": "",
            "spec": None,
            "spec_state": "rendering" if have_ffmpeg else "noffmpeg",
            "v": v, "rel": rel}
        self._pane_publish(side)
        if autoplay:
            self._publish("audio_play", pane=side, path=path, pos=0.0, v=v)
        gain = float(gain_db or 0.0)

        def _work():
            d = 0.0
            try:
                d = _audio.probe_duration(path) or 0.0
            except Exception:                           # noqa: BLE001
                d = 0.0
            self._post(self._pane_set_dur, side, lid, d, limit_fn)
            self._render_strip(side, lid, path, gain)

        threading.Thread(target=_work, daemon=True,
                         name="pad-audio-pane").start()

    def _pane_load_eq(self, side, path, dur, limit_fn, autoplay, label,
                      gain_db, base, rel, eq):
        """:meth:`_pane_load` for a sound with an EQ: the pane says it is
        applying the EQ, a worker makes the EQ'd copy, then the pane loads
        that copy under the sound's own name."""
        from ...core import audio_eq
        self._pane_ids[side] += 1
        lid = self._pane_ids[side]
        v = self._panes[side]["v"] + 1
        pane = self._blank_pane(base or self._panes[side]["base"],
                                "Applying the EQ...")
        pane["v"] = v
        self._panes[side] = pane
        self._pane_publish(side)
        desc = audio_eq.describe(eq)

        def _work():
            from .. import audio_media
            try:
                copy = audio_media.eq_copy(path, eq)
            except Exception:                           # noqa: BLE001
                copy = None
            self._post(self._pane_eq_ready, side, lid, path, copy, dur,
                       limit_fn, autoplay, label, gain_db, base, rel, desc)

        threading.Thread(target=_work, daemon=True,
                         name="pad-audio-eq").start()

    def _pane_eq_ready(self, side, lid, path, copy, dur, limit_fn, autoplay,
                       label, gain_db, base, rel, desc):
        if self._pane_ids[side] != lid:
            return
        if not copy:
            # no ffmpeg, or it could not apply it: play the file as it is
            self._pane_load(side, path, dur, limit_fn, autoplay, label,
                            gain_db, base, rel)
            self.log("Replace Audio: could not apply the EQ to the preview "
                     "of %s, so it plays without it." % os.path.basename(path),
                     "warning")
            return
        self._pane_load(side, copy, dur, limit_fn, autoplay,
                        label or os.path.basename(path), gain_db, base, rel)
        pane = dict(self._panes[side])
        pane["eq"] = desc
        self._panes[side] = pane
        self._pane_publish(side)

    def _render_strip(self, side, lid, path, gain):
        from .. import audio_media
        try:
            png = audio_media.spectrogram_file(path, _SPEC_W, _SPEC_H, gain)
        except Exception:                               # noqa: BLE001
            png = None
        self._post(self._pane_set_spec, side, lid, png)

    def _pane_set_dur(self, side, lid, dur, limit_fn):
        if self._pane_ids[side] != lid:
            return
        pane = dict(self._panes[side])
        if dur > 0 or not pane["dur"]:
            pane["dur"] = float(dur or 0.0) or pane["dur"]
        if limit_fn is not None:
            limit, grow = limit_fn(pane["dur"])
            pane["limit"] = limit
            pane["grow_from"] = grow if limit is None else None
        self._panes[side] = pane
        self._pane_publish(side)

    def _pane_set_spec(self, side, lid, png):
        if self._pane_ids[side] != lid:
            return
        pane = dict(self._panes[side])
        pane["spec"] = png
        if png:
            pane["spec_state"] = "ready"
        else:
            from ...core import audio as _audio
            pane["spec_state"] = ("failed" if _audio.find_ffmpeg()
                                  else "noffmpeg")
        self._panes[side] = pane
        self._pane_publish(side)

    def _pane_clear(self, side, hint="", base=None):
        self._pane_ids[side] += 1
        v = self._panes[side]["v"] + 1
        pane = self._blank_pane(base or self._panes[side]["base"], hint)
        pane["v"] = v
        self._panes[side] = pane
        self._pane_publish(side)

    def _pane_set_gain(self, side, db):
        pane = self._panes[side]
        db = float(db or 0.0)
        if db == pane["gain"]:
            return
        pane = dict(pane)
        pane["gain"] = db
        self._pane_ids[side] += 1
        lid = self._pane_ids[side]
        path = pane["path"]
        if path:
            pane["spec"] = None
            pane["spec_state"] = "rendering"
        self._panes[side] = pane
        self._pane_publish(side)
        if path:
            # keep the duration/limit already known; only the picture moves
            threading.Thread(target=self._render_strip,
                             args=(side, lid, path, db), daemon=True,
                             name="pad-audio-gain").start()

    def _load_track(self, rel, autoplay=None):
        """Both panes for *rel*: its true original on the left (the ``.orig``
        snapshot when the slot is already changed), its replacement on the
        right.  *autoplay* names the pane to start."""
        if rel not in self._by_rel:
            return
        from ...core import staged_originals
        self._current_rel = rel
        if self._live_ask(rel, autoplay):       # PAD-2280
            self._pane_clear("orig", base=("Original (extracting it next)" if autoplay == "orig"
                                           else "Original (not extracted yet)"))
            self._load_rep_pane(rel, autoplay=(autoplay == "rep"))
            return
        slot = self._by_rel.get(rel)
        opath = slot.abs_path if slot else None
        snap_used = False
        changed = self._changed_on_disk(rel)
        if changed:
            snap = staged_originals.snapshot_path(self._scan_dir, rel)
            if snap:
                opath = snap
                snap_used = True
        base = ("Current file (already modified)" if changed and not snap_used
                else "Original (stock)" if snap_used else "Original")
        if opath and os.path.isfile(opath):
            self._pane_load("orig", opath,
                            slot.duration if not snap_used else 0.0,
                            autoplay=(autoplay == "orig"), base=base,
                            rel=rel)
        else:
            self._pane_clear("orig", base=base)
        self._load_rep_pane(rel, autoplay=(autoplay == "rep"))

    def _rep_available(self, rel):
        from ...core import staged_originals
        rpath = self._assign.get(rel)
        if rpath and os.path.isfile(rpath):
            return True
        if self._juke_songs_for(rel):
            return True
        if staged_originals.snapshot_path(self._scan_dir, rel):
            slot = self._by_rel.get(rel)
            return bool(slot and slot.abs_path
                        and os.path.isfile(slot.abs_path))
        return False

    def _load_rep_pane(self, rel, autoplay=False):
        from ...core import staged_originals
        self._juke_rep = None
        if self._rep_mode is not None:
            # the slot's own replacement again: the loudness box is its own
            self._rep_mode = None
            self._level_sync()
        rpath = self._assign.get(rel) if rel else None
        if rpath and os.path.isfile(rpath):
            self._pane_load(
                "rep", rpath, 0.0,
                limit_fn=lambda d, r=rel: (
                    self._compute_preview_limit(r, d),
                    self._preview_grow_from(r, d)),
                autoplay=autoplay, gain_db=self._level.get(rel, 0),
                base="Replacement", rel=rel, eq=self._eq.get(rel))
            return
        if rel and staged_originals.snapshot_path(self._scan_dir, rel):
            slot = self._by_rel.get(rel)
            cur = slot.abs_path if slot else None
            if cur and os.path.isfile(cur):
                self._pane_load(
                    "rep", cur, slot.duration, autoplay=autoplay,
                    label=self._remembered_rep_name(rel) or None,
                    gain_db=self._level.get(rel, 0),
                    base="Replacement (your file)", rel=rel)
                return
        if self._juke_load(rel, autoplay):
            return
        self._pane_clear("rep", self._rep_pane_empty_text(
            rel, "no replacement assigned"), base="Replacement")

    # -- PAD-2134: on a maker with no song modes, the person marks the game sounds songs replace --
    def _juke_mark_menu(self, rel):
        """The row menu's "Plays jukebox songs" tick, where the maker lets the person mark them."""
        offer = self._sm_offer or {}
        if not offer.get("jukebox_mark") or rel not in (offer.get("slots") or {}):
            return None
        return {"label": "Plays jukebox songs", "action": "juke_mark", "icon": "audio",
                "checked": rel in (offer.get("jukebox_slots") or {}),
                "disabled": self._running(),
                "title": "Ticked, the machine plays one of your jukebox songs in place of this sound."}

    def _toggle_juke_mark(self, rel):
        from ...plugins import mode_sounds as _MS
        offer = self._sm_offer
        if not offer or not self._scan_dir or self._running():
            return
        on = rel not in (offer.get("jukebox_slots") or {})
        try:
            marks = _MS.mark_song(self._scan_dir, rel, on)
        except Exception as e:                          # noqa: BLE001 - said in the log
            self.log("Replace Audio: could not mark %s (%s)." % (os.path.basename(rel), e), "error")
            return
        offer["jukebox_slots"] = {r: _MS.POOL["key"] for r in marks}
        if on and rel not in marks:
            self.log("Replace Audio: at most %d sounds can play jukebox songs." % _MS.MUSIC_MAX, "warn")
        else:
            self.log("Replace Audio: %s %s jukebox songs." % (
                os.path.basename(rel), "now plays" if on else "no longer plays"), "info")

    # -- PAD-1106: a song mode's record plays a jukebox song in the pane ------
    def _juke_pool_of(self, rel):
        """The jukebox pool whose songs the game plays in place of *rel* (a song mode's record), or None."""
        if rel is None:
            return None
        return ((self._sm_offer or {}).get("jukebox_slots") or {}).get(rel)

    def _juke_songs_for(self, rel):
        """The jukebox songs the game plays in place of *rel*: ``[(audio, weight)]`` of its pool whose file
        is there, ``[]`` when it is no jukebox music or its pool has none."""
        from ...plugins.stern import jukebox as _JB
        pool = self._juke_pool_of(rel)
        if pool is None:
            return []
        return [(g["audio"], g.get("weight")) for g in self._juke
                if (g.get("pool") or _JB.DEFAULT_POOL) == pool and g.get("audio")
                and os.path.isfile(g["audio"])]

    def _juke_load(self, rel, autoplay=False):
        """Draw one of *rel*'s pool's songs as the game draws them (by weight, none of the pool's last
        few) into the Replacement pane; False when *rel* has none."""
        from ...plugins.stern import jukebox as _JB
        songs = self._juke_songs_for(rel)
        if not songs:
            return False
        pool = self._juke_pool_of(rel)
        recent = self._juke_recent.setdefault(pool, [])
        path = _JB.draw(songs, recent[-min(5, len(songs) - 1):] if len(songs) > 1 else ())
        recent.append(path)
        del recent[:-5]
        self._pane_load("rep", path, autoplay=autoplay,
                        label=os.path.basename(path), base=_JUKE_PANE % len(songs),
                        rel=rel)
        self._juke_rep = rel
        self._juke_spent = False
        return True

    def _juke_redraw(self):
        """▶ on a pane holding a jukebox song that was stopped or played to its end: draw the next."""
        rel = self._current_rel
        if not (self._juke_spent and rel is not None and self._juke_rep == rel
                and self._panes["rep"].get("rel") == rel):
            return False
        return self._juke_load(rel, autoplay=True)

    def _juke_cell(self, rel):
        """The Replacement cell of a song mode's record the jukebox plays songs for, or None."""
        n = len(self._juke_songs_for(rel))
        return (_JUKE_CELL % n) if n else None

    def _compute_preview_limit(self, rel, rep_dur):
        if rel is None:
            return None
        if self._audio_grow_active():
            # PAD-1741: only "Cut to the original's length" cuts it here
            if not self._cut_on(rel):
                return None
        elif not self.audio_trim_var.get() or self._keep.get(rel):
            return None
        slot = self._by_rel.get(rel)
        slot_dur = slot.duration if slot else 0.0
        if slot_dur > 0 and rep_dur > slot_dur + 0.02:
            return slot_dur
        return None

    def _cut_on(self, rel):
        """PAD-1741: is *rel*'s replacement cut to the original's length on Write: the box for
        every replacement, or the right-click tick for this one."""
        return bool(self.audio_cut_var.get()) or rel in self._cut_rels or not self._slot_grows(rel)

    def _slot_grows(self, rel):
        """PAD-2712: can the game play a longer replacement of this one sound?  On Data East, Sega and
        Whitestar games a song can grow, a callout never does."""
        grows = getattr(self.mfr, "audio_slot_grows", None)
        return grows is None or bool(grows(rel))

    def _preview_grow_from(self, rel, rep_dur):
        if rel is None or not self._audio_grow_active() or self._cut_on(rel):
            return None
        slot = self._by_rel.get(rel)
        slot_dur = slot.duration if slot else 0.0
        if slot_dur > 0 and rep_dur > slot_dur + 0.02:
            return slot_dur
        return None

    def _clear_preview(self):
        self._cancel_select_job()
        self._current_rel = None
        self._pane_clear("orig", base="Original")
        self._pane_clear("rep", "no replacement assigned", base="Replacement")
        self._level_sync(reset=True)

    def _cancel_advance(self):
        self._cancel(self._advance_job)
        self._advance_job = None

    def _stop_playback(self):
        self._cancel_advance()
        self._publish("audio_stop")

    # -- transport (the page's buttons) -------------------------------------
    @rpc
    def play(self, side):
        """▶ on a pane that is not playing (the page pauses by itself)."""
        pane = self._panes.get(side)
        if pane is None:
            return False
        if not pane["path"]:
            self._activate_pane(side)
            return True
        if side == "orig" and self._play_intercept():
            return True
        if side == "rep" and self._juke_redraw():
            return True
        self._publish("audio_play", pane=side, path=pane["path"], pos=None,
                      v=pane["v"])
        return True

    def _play_intercept(self):
        if not self.audio_play_subst_var.get():
            return False
        rel = self._current_rel
        if rel is None or not self._rep_available(rel):
            return False
        pane = self._panes["rep"]
        if not pane["path"]:
            return False
        if self._juke_redraw():
            return True
        self._publish("audio_play", pane="rep", path=pane["path"], pos=0.0,
                      v=pane["v"])
        return True

    def _activate_pane(self, side):
        rel = self._selected_rel()
        if rel is None:
            return
        if (side == "orig" and self.audio_play_subst_var.get()
                and self._rep_available(rel)):
            side = "rep"
        self._load_track(rel, autoplay=side)

    @rpc
    def play_row(self, rel):
        """The row's own ▶: select it and play what the card will play
        for it (its replacement with "Play replacements" ticked)."""
        if rel not in self._by_rel:
            return False
        side = ("rep" if self.audio_play_subst_var.get()
                and self._rep_available(rel) else "orig")
        self._play_selected(rel, side)
        return True

    def _play_selected(self, rel, side):
        """Select *rel* alone and play its *side* pane."""
        self._sel = [rel]
        self.set(sel=[rel])
        self._cancel_select_job()
        self._level_sync()
        self._publish_cur()
        self._load_track(rel, autoplay=side)

    @rpc
    def step(self, side, delta):
        """PAD-701: a pane's ⏮ / ⏭: play the row before / after the one
        loaded (or selected), in the list as the sort, search and filters
        show it.  The Replacement pane's buttons play the replacement where
        the row has one; the Original pane's play what ▶ on the row would."""
        rels = self._visible_rels
        if not rels:
            return False
        base = next((r for r in (self._current_rel, self._selected_rel())
                     if r in rels), None)
        if base is None:
            nxt = rels[0] if delta > 0 else rels[-1]
        else:
            i = rels.index(base) + (1 if delta > 0 else -1)
            if not 0 <= i < len(rels):
                return False
            nxt = rels[i]
        if side == "rep" or self.audio_play_subst_var.get():
            side = "rep" if self._rep_available(nxt) else "orig"
        else:
            side = "orig"
        self._cancel_advance()
        self._play_selected(nxt, side)
        return True

    @rpc
    def space(self):
        """Space on the list with nothing playing (the page pauses a
        playing pane itself)."""
        rel = self._selected_rel()
        if rel is not None and rel != self._current_rel:
            self._cancel_select_job()
            self._load_track(rel, autoplay="orig")
        elif self._panes["orig"]["path"]:
            self.play("orig")
        return True

    @rpc
    def stop(self):
        """■: the page silenced both panes; drop a queued sequential step.
        PAD-1106: a jukebox song in the Replacement pane is done with: its
        next ▶ draws another."""
        self._cancel_advance()
        self._juke_spent = self._juke_rep is not None
        return True

    def on_tab_changed(self, ns):
        """Another tab was picked: ``window.select_tab`` has already stopped
        every preview (the Tk ``_on_tab_changed``); a row selected in the
        last 250 ms does not load (and resume playing) behind it."""
        if ns != self.ns:
            self._cancel_select_job()

    @rpc
    def clip_finished(self, side, path=None):
        """A clip finished on its own: step down the list when "Play
        sequentially" is on."""
        pane = self._panes.get(side)
        if pane is None or (path and pane["path"] != path):
            return False
        if side == "rep" and self._juke_rep is not None:
            self._juke_spent = True             # PAD-1106: played to its end, the next ▶ draws again
        if not self.audio_play_through_var.get():
            return False
        rel = self._current_rel
        if rel is None:
            return False
        nxt = self._next_visible_rel(rel)
        if nxt is None:
            self.log("Replace Audio: played through to the end of the list.",
                     "info")
            return False
        if self.audio_play_subst_var.get():
            side = "rep" if self._rep_available(nxt) else "orig"

        def _advance():
            self._advance_job = None
            self._play_selected(nxt, side)

        self._cancel_advance()
        self._advance_job = self._after(120, _advance)
        return True

    def _next_visible_rel(self, rel):
        rels = self._visible_rels
        try:
            i = rels.index(rel)
        except ValueError:
            return None
        return rels[i + 1] if i + 1 < len(rels) else None

    @rpc(loop=False)
    def playable(self, path):
        """A WAV the page's player can decode, for a file it could not
        (``None`` when ffmpeg is missing or cannot read it either)."""
        from .. import audio_media
        return audio_media.playable_copy(path)

    @rpc(loop=False)
    def levels(self, path):
        """The waveform and levels the panes draw for *path* (PAD-2302)."""
        from .. import audio_media
        return audio_media.sound_levels(path)

    @rpc(loop=False)
    def eq_tone(self, rel):
        """PAD-2758: the two shapes behind the EQ window's curve, the stock
        sound's tone and the replacement's own before any EQ: ``{"stock",
        "rep"}``, each None when there is no such sound or it is silent."""
        from .. import audio_media
        stock = rep = None
        hit = self._eq_extra(rel)
        if hit:
            rep = self._extra_file(*hit)
        elif self._eq_target(rel):
            stock, rep = self._stock_path(rel), self._eq_src(rel, self._pane_mode(rel))
        return {"stock": audio_media.eq_tone(stock), "rep": audio_media.eq_tone(rep)}

    @rpc
    def cant_preview(self, path=""):
        from ...core import audio as _audio
        exe = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
        msg = ("This file can't be previewed here:\n%s\n\nThe preview player "
               "can't read this format, and converting it for the preview "
               "needs %s.\n\nPreview is optional -- it doesn't affect "
               "building the update; your replacements still get staged and "
               "written." % (path, exe))
        cb = self.window.cb.get("on_install_prereqs")
        if not _audio.find_ffmpeg() and cb is not None \
                and sys.platform != "darwin":
            if compat.messagebox.askyesno(
                    "Can't Preview",
                    msg + "\n\nRun the prerequisites installer now?"):
                cb()
        else:
            compat.messagebox.showwarning("Can't Preview", msg)
        return True

    # ------------------------------------------------------------------
    # the per-clip loudness (Stern)
    # ------------------------------------------------------------------
    @staticmethod
    def _level_value(raw):
        raw = ("" if raw is None else str(raw)).strip()
        if not raw:
            return 0
        try:
            return max(min(int(float(raw)), 12), -12)
        except ValueError:
            return None

    def _pane_mode(self, rel):
        """The music mode whose file the Replacement pane is playing for *rel*
        (PAD-494), or None: the box is then the slot's own replacement's."""
        if rel is not None and self._rep_mode and self._rep_mode[0] == rel:
            return self._rep_mode[1]
        return None

    def _rep_gain(self, rel):
        """The loudness offset of what the Replacement pane holds for *rel*."""
        m = self._pane_mode(rel)
        return self._mode_level(rel, m) if m else self._level.get(rel, 0)

    def _level_sync(self, reset=False):
        rel = self._selected_rel()
        m = self._pane_mode(rel)
        if rel is not None or reset:
            self.set(level=str(self._rep_gain(rel) if rel else 0))
        self.set(level_enabled=bool(self._slots),
                 level_label=(("Mode %d sound %d's loudness:" % divmod(m - _MODE_TURN_BASE, 20))
                              if m and m > _MODE_TURN_BASE
                              else ("Sound %d's loudness:" % (m - _TURN_BASE)) if m and m > _TURN_BASE
                              else ("Mode %d's loudness:" % m) if m else ""),
                 level_all=not m, level_modes=self._level_modes())
        self._eq_sync(rel)

    # ------------------------------------------------------------------
    # EQ (PAD-1774)

    def _eq_target(self, rel):
        """Whether the EQ window can work on *rel*: the file the Replacement
        pane holds for it is there, its own replacement or (PAD-1774 round
        2) one of its music modes' files or files in turn."""
        if rel is None or rel not in self._by_rel:
            return False
        return bool(self._eq_src(rel, self._pane_mode(rel)))

    def _has_rep_file(self, rel):
        rpath = self._assign.get(rel)
        return bool(rpath and os.path.isfile(rpath))

    def _eq_src(self, rel, m=None):
        """The file the EQ of *rel*'s pane mode *m* works on (None or 0:
        its own replacement), or None when it is not there."""
        f = self._mode_file(rel, m) if m else self._assign.get(rel)
        return f if f and os.path.isfile(f) else None

    def _eq_get(self, rel, m=None):
        return self._mode_eq(rel, m) if m else dict(self._eq.get(rel) or {})

    def _eq_sync(self, rel=None):
        from ...core import audio_eq
        rel = self._selected_rel() if rel is None else rel
        ok = self._eq_target(rel)
        self.set(eq_enabled=ok,
                 eq_desc=audio_eq.describe(self._eq_get(rel, self._pane_mode(rel)))
                 if ok else "",
                 eq_why="" if ok else (
                     "Pick a sound first." if rel is None else
                     "This music mode file is not there any more."
                     if self._pane_mode(rel)
                     else "Give this sound a replacement file first."))

    def _stock_path(self, rel):
        """The sound *rel* shipped with: the slot's file, or its ``.orig/``
        snapshot once a build has written over it; None when neither is
        there."""
        from ...core import staged_originals
        slot = self._by_rel.get(rel)
        if slot is None:
            return None
        if self._changed_on_disk(rel):
            return staged_originals.snapshot_path(self._scan_dir, rel)
        return slot.abs_path if os.path.isfile(slot.abs_path) else None

    def _eq_targets_shown(self):
        """``[(rel, m, file)]``: each listed sound's own replacement (m 0)
        and (PAD-1774 round 2) each of its music mode files and files in
        turn, where the file is there."""
        out = []
        for rel in self._visible_rels:
            if self._has_rep_file(rel):
                out.append((rel, 0, self._assign[rel]))
            ms = [m for m in sorted(self._modes.get(rel) or {})]
            ms += [_TURN_BASE + k for k in range(2, len(self._turns.get(rel) or []) + 2)]
            ms += [self._mturn(mm, k) for mm, files in sorted((self._mode_turns.get(rel) or {}).items())
                   for k in range(2, len(files) + 2)]
            for m in ms:
                f = self._eq_src(rel, m)
                if f:
                    out.append((rel, m, f))
        return out

    @staticmethod
    def _music_mode_of(m):
        """PAD-1893: the music mode pane mode *m*'s file belongs to: 0 for the sound's own part
        (its replacement and its files in turn), N for music mode N's file and its files in turn."""
        m = int(m or 0)
        if m >= _MODE_TURN_BASE:
            return (m - _MODE_TURN_BASE) // 20
        return 0 if m >= _TURN_BASE else m

    def _eq_scope_jobs(self, scope="all"):
        """PAD-1893: the listed files the EQ window's bulk buttons work on: every one ("all"),
        the sounds' own part ("own"), music mode N's files ("mode:N") or every music mode's
        ("modes"), each mode's files in turn with it. None for a scope it does not know."""
        jobs = self._eq_targets_shown()
        if not scope or scope == "all":
            return jobs
        if scope == "own":
            return [j for j in jobs if not self._music_mode_of(j[1])]
        if scope == "modes":
            return [j for j in jobs if self._music_mode_of(j[1])]
        kind, _c, arg = str(scope).partition(":")
        try:
            n = int(arg) if kind == "mode" else 0
        except ValueError:
            n = 0
        if n < 2:
            return None
        return [j for j in jobs if self._music_mode_of(j[1]) == n]

    def _eq_scope_words(self, scope, n):
        """How a confirm dialog names *scope*'s *n* files."""
        if scope == "own":
            return "the listed sounds' own %d replacement file(s), sounds in turn included" % n
        if scope == "modes":
            return "every music mode's %d file(s) for the listed sounds, files in turn included" % n
        if scope and scope != "all":
            m = int(str(scope).partition(":")[2])
            return "%s's %d file(s) for the listed sounds, files in turn included" % (
                self._mode_said(m), n)
        return ("all %d replacement file(s) of the listed sounds, music modes and sounds in "
                "turn included" % n)

    def _eq_modes(self, jobs):
        """PAD-1893: the EQ window's bulk menu: how many listed files are the sounds' own and
        how many each music mode's ([{"m", "label", "files"}])."""
        own, out = 0, {}
        for _r, m, _f in jobs:
            n = self._music_mode_of(m)
            if n:
                out[n] = out.get(n, 0) + 1
            else:
                own += 1
        return own, [{"m": n, "label": self._mode_label(n), "files": c}
                     for n, c in sorted(out.items())]

    def _eq_state(self, rel):
        from ...core import audio_eq
        m = self._pane_mode(rel)
        eq = self._eq_get(rel, m)
        f = self._eq_src(rel, m) if m else None
        shown = self._eq_targets_shown()
        own, modes = self._eq_modes(shown)
        return {"rel": rel,
                "name": ("%s (%s)" % (self._mode_label_of(m, f), os.path.basename(rel))
                         if f else os.path.basename(rel)),
                "eq": audio_eq.normalize(eq),
                "desc": audio_eq.describe(eq),
                "defaults": dict(audio_eq.DEFAULTS),
                "presets": [{"name": n, "eq": audio_eq.normalize(v)}
                            for n, v in audio_eq.PRESETS],
                "draw": audio_eq.drawing(),
                # what the Replacement pane is called while it holds this file
                "pane": (self._mode_label_of(m, f) if f
                         else os.path.basename(self._eq_src(rel) or "")),
                "can_match": bool(self._stock_path(rel)),
                "shown": len(shown),
                "own": own, "modes": modes,
                "busy": self._eq_busy}

    @rpc
    def eq_open(self, rel):
        """The EQ window's data for what the Replacement pane holds for
        *rel*, or None when there is no file to work on."""
        if self._eq_extra(rel):
            return self._extra_eq_state(rel)
        if not self._eq_target(rel):
            return None
        return self._eq_state(rel)

    def _eq_put(self, rel, eq, m=None):
        """*eq* on *rel*'s own replacement, or (PAD-1774 round 2) on its
        pane mode *m*'s file."""
        from ...core import audio_eq
        c = audio_eq.compact(eq)
        i = self._row_index.get(rel)
        if m:
            key = self._eq_key(m)
            if c:
                self._mode_eqs.setdefault(rel, {})[key] = c
            else:
                self._mode_eq_drop(rel, lambda k: k == key)
            if i is not None:
                self.patch_item("rows", i, md_tip=self._modes_words(rel),
                                tn_tip=self._turns_words(rel))
            return
        if c:
            self._eq[rel] = c
        else:
            self._eq.pop(rel, None)
        if i is not None:
            self.patch_item("rows", i, lvl=self._level_disp(rel))

    @rpc
    def eq_set(self, rel, eq):
        """The EQ window changed the settings of what the pane holds for
        *rel*: keep them, and redo the Replacement preview once they
        settle."""
        if self._eq_extra(rel):
            return self._extra_eq_set(rel, eq)
        if not self._eq_target(rel):
            return None
        self._eq_put(rel, eq, self._pane_mode(rel))
        self._save_staged_changes()
        self._eq_sync(rel)
        self._eq_preview_soon(rel)
        return self._eq_state(rel)

    # -- PAD-1781: a flipper sound in attract, a sound on a shot, a jukebox song ------------------
    # They belong to no sound row (a build picks the slot they ride on), so the EQ window names one
    # "@attract:k" / "@shot:k" / "@juke:k" and its EQ is kept with the file in the project.

    def _eq_extra(self, rel):
        """``(kind, k)`` for the EQ window's name of one of these files, else None."""
        hit = re.match(r"^@(attract|shot|juke):(\d+)$", str(rel or ""))
        if not hit:
            return None
        kind, k = hit.group(1), int(hit.group(2))
        items = {"attract": self._attract, "shot": self._shots, "juke": self._juke}[kind]
        return (kind, k) if 1 <= k <= len(items) else None

    def _extra_file(self, kind, k):
        if kind == "attract":
            return self._attract[k - 1]
        return self._shots[k - 1]["file"] if kind == "shot" else self._juke[k - 1]["audio"]

    def _extra_label(self, kind, k):
        """How the Replacement pane and the EQ window name the file."""
        name = os.path.basename(self._extra_file(kind, k))
        if kind == "attract":
            return "Attract flipper sound %d: %s" % (k, name)
        if kind == "juke":
            return "Jukebox song %d: %s" % (k, name)
        from ...plugins.stern.sound_modes import shot_lit_words
        r = self._shots[k - 1]
        lit = shot_lit_words(r.get("lit"))
        return "%s%s in %s: %s" % (r["switch_name"], " (%s)" % lit if lit else "", r["mode_name"], name)

    def _extra_eq(self, kind, k):
        if kind == "attract":
            return dict(self._attract_eqs.get(k) or {})
        return dict((self._shots if kind == "shot" else self._juke)[k - 1].get("eq") or {})

    def _extra_play(self, kind, k, autoplay=True):
        """The file into the Replacement pane, with its own EQ."""
        self._pane_load("rep", self._extra_file(kind, k), autoplay=autoplay,
                        label=self._extra_label(kind, k), eq=self._extra_eq(kind, k))
        return True

    def _extra_eq_state(self, rel):
        from ...core import audio_eq
        kind, k = self._eq_extra(rel)
        eq = self._extra_eq(kind, k)
        return {"rel": rel, "name": self._extra_label(kind, k), "extra": True,
                "eq": audio_eq.normalize(eq), "desc": audio_eq.describe(eq),
                "defaults": dict(audio_eq.DEFAULTS),
                "presets": [{"name": n, "eq": audio_eq.normalize(v)} for n, v in audio_eq.PRESETS],
                "draw": audio_eq.drawing(), "pane": self._extra_label(kind, k),
                "can_match": False, "shown": 0, "busy": self._eq_busy}

    def _extra_eq_set(self, rel, eq):
        """The EQ window changed one of these files' settings: keep them with the file, and redo
        the Replacement preview once they settle when the pane holds that file."""
        from ...core import audio_eq
        kind, k = self._eq_extra(rel)
        c = audio_eq.compact(eq)
        if kind == "attract":
            if c:
                self._attract_eqs[k] = c
            else:
                self._attract_eqs.pop(k, None)
        else:
            item = (self._shots if kind == "shot" else self._juke)[k - 1]
            if c:
                item["eq"] = c
            else:
                item.pop("eq", None)
        if kind == "juke":
            self._juke_save()
        else:
            self._save_staged_changes()
        if kind == "attract":
            self.set(attract=self._attract_state())
        label = self._extra_label(kind, k)
        self._cancel(self._eq_job)

        def _go():
            self._eq_job = None
            if self._eq_extra(rel) == (kind, k) and (self._panes.get("rep") or {}).get("name") == label:
                self._extra_play(kind, k, autoplay=False)
        self._eq_job = self._after(500, _go)
        return self._extra_eq_state(rel)

    def _eq_preview_soon(self, rel, play=False):
        self._cancel(self._eq_job)
        m = self._pane_mode(rel)

        def _go():
            self._eq_job = None
            if self._current_rel != rel:
                return
            if m and self._pane_mode(rel) == m:
                self._mode_pane_load(rel, m, autoplay=play)
            elif not m:
                self._load_rep_pane(rel, autoplay=play)
        self._eq_job = self._after(10 if play else 500, _go)

    @rpc
    def eq_play(self, rel):
        """Play what the pane holds for *rel* with its EQ."""
        if self._eq_extra(rel):
            return self._extra_play(*self._eq_extra(rel))
        if not self._eq_target(rel):
            return False
        self._eq_preview_soon(rel, play=True)
        return True

    @rpc
    def eq_match(self, rel):
        """Measure *rel*'s stock sound and the file the pane holds for it,
        and set the EQ that brings that file close to the stock sound (a
        worker; the window hears back through the ``eq_done`` event)."""
        if self._eq_extra(rel) or not self._eq_target(rel) or self._eq_busy:   # PAD-1781: no stock sound
            return False
        stock = self._stock_path(rel)
        m = self._pane_mode(rel)
        rep = self._eq_src(rel, m)
        if not stock or not rep:
            return False
        self._eq_busy = True
        self.set(eq_busy=True)

        def _work():
            from ...core import audio_eq
            try:
                eq, why = audio_eq.match_stock(stock, rep)
            except Exception as e:                      # noqa: BLE001
                eq, why = None, str(e)
            self._post(self._eq_matched, rel, eq, why, m)

        threading.Thread(target=_work, daemon=True,
                         name="pad-audio-eq-match").start()
        return True

    def _eq_what(self, rel, m):
        """How the log names *rel*'s pane mode *m*'s file."""
        if not m:
            return rel
        f = self._mode_file(rel, m) or ""
        return "%s (%s)" % (rel, self._mode_label_of(m, f))

    def _eq_matched(self, rel, eq, why, m=None):
        from ...core import audio_eq
        self._eq_busy = False
        self.set(eq_busy=False)
        if eq is None:
            self.log("Replace Audio: could not match %s to its stock sound: "
                     "%s." % (self._eq_what(rel, m), why), "error")
            self._publish("eq_done", rel=rel, error=why or "it failed")
            return
        self._eq_put(rel, eq, m)
        self._save_staged_changes()
        self._eq_sync()
        self.log("Replace Audio: %s matched to its stock sound: %s." % (
            self._eq_what(rel, m), audio_eq.describe(eq) or "no change needed"), "info")
        self._publish("eq_done", rel=rel, state=self._eq_state(rel)
                      if self._eq_target(rel) else None)
        if self._pane_mode(rel) == (m or None):
            self._eq_preview_soon(rel)

    @rpc
    def eq_apply_all(self, eq, scope="all"):
        """The window's settings on every listed sound's replacement and
        music mode files (search, Type and Show filters included). PAD-1893:
        *scope* narrows it to the sounds' own files ("own"), one music mode's
        ("mode:N") or every music mode's ("modes")."""
        from ...core import audio_eq
        jobs = self._eq_scope_jobs(scope)
        if jobs is None:
            return False
        if not jobs:
            compat.messagebox.showinfo(
                "EQ", "No sound listed has a file there to apply it to.")
            return False
        on = audio_eq.is_active(eq)
        what = self._eq_scope_words(scope, len(jobs))
        if not compat.messagebox.askyesno(
                "EQ",
                ("Put this EQ on %s?\n\n%s" % (what, audio_eq.describe(eq)))
                if on else ("Take the EQ off %s?" % what)):
            return False
        for rel, m, _f in jobs:
            self._eq_put(rel, eq, m)
        self._save_staged_changes()
        self._refresh_list()
        self._eq_sync()
        if self._current_rel in {r for r, _m, _f in jobs}:
            self._eq_preview_soon(self._current_rel)
        self.log("Replace Audio: EQ %s on %d file(s)." % (
            "set" if on else "taken off", len(jobs)), "info")
        return True

    @rpc
    def eq_match_all(self, scope="all"):
        """Match every listed sound's replacement and music mode files to
        that sound's own stock sound (a worker; one log line each). PAD-1893:
        *scope* as ``eq_apply_all``'s."""
        if self._eq_busy:
            return False
        jobs = self._eq_scope_jobs(scope)
        if jobs is None:
            return False
        jobs = [(r, m, self._stock_path(r), f) for r, m, f in jobs]
        jobs = [j for j in jobs if j[2]]
        if not jobs:
            compat.messagebox.showinfo(
                "EQ", "No sound listed has both a file there and its stock "
                "sound to match it to.")
            return False
        if not compat.messagebox.askyesno(
                "EQ",
                "Match %s to their sounds' stock sounds?\n\n"
                "This replaces their EQ settings." % self._eq_scope_words(scope, len(jobs))):
            return False
        self._eq_busy = True
        self.set(eq_busy=True)
        self.log("Replace Audio: matching %d file(s) to their stock sounds..."
                 % len(jobs), "info")

        def _work():
            from ...core import audio_eq
            done = []
            for rel, m, stock, rep in jobs:
                try:
                    eq, why = audio_eq.match_stock(stock, rep)
                except Exception as e:                  # noqa: BLE001
                    eq, why = None, str(e)
                done.append((rel, m, eq, why))
            self._post(self._eq_matched_all, done)

        threading.Thread(target=_work, daemon=True,
                         name="pad-audio-eq-match-all").start()
        return True

    def _eq_matched_all(self, done):
        from ...core import audio_eq
        self._eq_busy = False
        self.set(eq_busy=False)
        good = 0
        for rel, m, eq, why in done:
            if eq is None:
                self.log("  could not match %s: %s" % (self._eq_what(rel, m), why), "error")
                continue
            self._eq_put(rel, eq, m)
            good += 1
            self.log("  %s: %s" % (self._eq_what(rel, m), audio_eq.describe(eq)
                                   or "no change needed"), "info")
        self._save_staged_changes()
        self._refresh_list()
        self._eq_sync()
        self.log("Replace Audio: matched %d of %d file(s) to their stock "
                 "sounds." % (good, len(done)),
                 "success" if good == len(done) else "warning")
        cur = self._current_rel
        self._publish("eq_done", rel=cur,
                      state=self._eq_state(cur) if self._eq_target(cur)
                      else None)
        if cur and any(r == cur for r, _m, _e, _w in done):
            self._eq_preview_soon(cur)

    def _level_modes(self, rels=None):
        """PAD-1740: the music modes "Apply to all shown" can set: each mode one of the listed
        sounds (*rels*, default the list's) has a file for, with how many files that is
        (its files in turn included)."""
        out = {}
        for rel in (self._visible_rels if rels is None else rels):
            for m in (self._modes.get(rel) or {}):
                out[m] = out.get(m, 0) + 1 + len((self._mode_turns.get(rel) or {}).get(m) or [])
        return [{"m": m, "label": self._mode_label(m), "files": n} for m, n in sorted(out.items())]

    def _put_mode_files_level(self, rel, m, db):
        """PAD-1740: music mode *m*'s file for *rel* and its files in turn at *db*, quietly (the
        caller refreshes and saves once). Returns how many files that was."""
        if m not in (self._modes.get(rel) or {}):
            return 0
        lv = self._mode_levels.setdefault(rel, {})
        if db:
            lv[m] = db
        else:
            lv.pop(m, None)
        if not lv:
            self._mode_levels.pop(rel, None)
        files = (self._mode_turns.get(rel) or {}).get(m) or []
        tl = self._mode_turn_levels.setdefault(rel, {}).setdefault(m, {})
        for k in range(2, len(files) + 2):
            if db:
                tl[k] = db
            else:
                tl.pop(k, None)
        if not tl:
            self._mode_turn_levels[rel].pop(m, None)
        if not self._mode_turn_levels[rel]:
            self._mode_turn_levels.pop(rel, None)
        return 1 + len(files)

    # ------------------------------------------------------------------
    # PAD-1908: audio profiles - sets of loudness and EQ the operator picks with AUDIO PROFILE
    # ------------------------------------------------------------------
    def _profiles_load(self, raw):
        """The project's profiles from its sidecar value *raw*, showing the one it was left on."""
        from ...plugins.stern import audio_profiles as APr
        prof = APr.clean(raw)
        self._profiles = None
        if prof:
            self._profiles = {"names": list(prof["names"]), "shown": 1,
                              "sets": {p: APr.set_to_snapshot(s) for p, s in prof["sets"].items()}}
            if prof["shown"] != 1:
                self._profile_show(prof["shown"])
        self.set(profiles=self._profiles_state())

    def _profiles_state(self):
        """The page's profile picker: ``{"names", "shown", "max"}``, or None with one profile."""
        from ...plugins.stern import audio_profiles as APr
        pr = self._profiles
        if not pr:
            return None
        return {"names": [n or APr.default_name(p) for p, n in enumerate(pr["names"], 1)],
                "shown": pr["shown"], "max": APr.MAX}

    def _profiles_json(self):
        """``(sidecar value or None, the shown profile's snapshot or None)``: with a profile other than 1
        shown, profile 1's loudness and EQ are put in the tab's dicts (for the sidecar's own keys) and the
        snapshot is what puts the shown one's back."""
        from ...plugins.stern import audio_profiles as APr
        pr = self._profiles
        if not pr or len(pr["names"]) < 2:
            return None, None
        sets = dict(pr["sets"])
        shown = pr["shown"]
        snap = APr.snapshot(self)
        sets[shown] = snap
        out = {"names": list(pr["names"]), "shown": shown,
               "sets": {str(p): APr.snapshot_to_set(s) for p, s in sorted(sets.items()) if p != 1}}
        if shown == 1:
            return out, None
        APr.restore(self, sets[1])
        return out, snap

    def _profile_show(self, p):
        """Show profile *p*: the shown one's loudness and EQ wait in the sets, *p*'s come out."""
        from ...plugins.stern import audio_profiles as APr
        pr = self._profiles
        pr["sets"][pr["shown"]] = APr.snapshot(self)
        APr.restore(self, pr["sets"].pop(p))
        pr["shown"] = p

    def _profiles_after(self):
        """The page after a profile change: the picker, the list's loudness, the pane, the sidecar."""
        self.set(profiles=self._profiles_state())
        self._refresh_list()
        self._level_sync()
        if self._current_rel:
            self._level_preview_soon(self._current_rel)
        self._save_staged_changes()

    @rpc
    def profile_select(self, p):
        """Show audio profile *p* (1-based): its loudness and EQ are the ones the tab edits."""
        pr = self._profiles
        try:
            p = int(p)
        except (TypeError, ValueError):
            return False
        if not pr or not 1 <= p <= len(pr["names"]) or p == pr["shown"]:
            return False
        self._profile_show(p)
        self._profiles_after()
        return True

    @rpc
    def profile_add(self):
        """A new audio profile, a copy of the one shown, and show it."""
        from ...plugins.stern import audio_profiles as APr
        if not self._scan_dir:
            return False
        pr = self._profiles
        if pr is None:
            pr = self._profiles = {"names": [APr.default_name(1)], "shown": 1, "sets": {}}
        n = len(pr["names"])
        if n >= APr.MAX:
            compat.messagebox.showinfo(
                "Audio profiles", "A project can have up to %d audio profiles." % APr.MAX)
            return False
        pr["names"].append(APr.default_name(n + 1))
        pr["sets"][n + 1] = APr.snapshot(self)
        self._profile_show(n + 1)
        self._profiles_after()
        return True

    @rpc
    def profile_rename(self, p, name=None):
        """Name audio profile *p* (*name* None: asked); an empty name gives back its first one ("Profile B")."""
        from ...plugins.stern import audio_profiles as APr
        pr = self._profiles
        try:
            p = int(p)
        except (TypeError, ValueError):
            return False
        if not pr or not 1 <= p <= len(pr["names"]):
            return False
        if name is None:
            name = compat.simpledialog.askstring(
                "Audio profiles", ("The profile's name (up to %d characters):"
                                   if getattr(self, "_level_staged", False) else
                                   "The profile's name, as the operator menu shows it (up to %d characters):")
                % APr.NAME_MAX, initialvalue=pr["names"][p - 1] or APr.default_name(p))
            if name is None:
                return False
        pr["names"][p - 1] = " ".join(str(name or "").split())[:APr.NAME_MAX] or APr.default_name(p)
        self._profiles_after()
        return True

    @rpc
    def profile_delete(self, p):
        """Delete audio profile *p* (never profile 1) and its loudness and EQ."""
        pr = self._profiles
        try:
            p = int(p)
        except (TypeError, ValueError):
            return False
        if not pr or not 2 <= p <= len(pr["names"]):
            return False
        if not compat.messagebox.askyesno(
                "Audio profiles",
                "Delete the audio profile \"%s\"? Its loudness and EQ settings are lost." % pr["names"][p - 1]):
            return False
        if pr["shown"] == p:
            self._profile_show(1)
        pr["sets"].pop(p, None)
        pr["sets"] = {(q - 1 if q > p else q): s for q, s in pr["sets"].items()}
        del pr["names"][p - 1]
        if pr["shown"] > p:
            pr["shown"] -= 1
        if len(pr["names"]) < 2:
            self._profiles = None
        self._profiles_after()
        return True

    @rpc
    def set_level(self, rel, value):
        """The dB box, typed for *rel* (the row that was selected when the
        user typed; 0 clears)."""
        db = self._level_value(value)
        if db is None or rel is None or rel not in self._by_rel:
            return False
        m = self._pane_mode(rel)
        if m:
            # a music mode's file is in the pane: the box is that file's own
            return self._set_mode_level(rel, m, db, typed=value)
        if db:
            self._level[rel] = db
        else:
            self._level.pop(rel, None)
        if rel == self._selected_rel():
            self.set(level=str(value).strip() or "0")
        i = self._row_index.get(rel)
        if i is not None:
            self.patch_item("rows", i, lvl=self._level_disp(rel))
        self._level_preview_soon(rel)
        self._save_staged_changes()
        return True

    def _level_preview_soon(self, rel):
        self._cancel(self._level_job)

        def _go():
            self._level_job = None
            if self._current_rel == rel:
                self._pane_set_gain("rep", self._rep_gain(rel))
        self._level_job = self._after(350, _go)

    @rpc
    def level_apply_all(self, value, scope="own"):
        """Apply to all shown: the box's value on every row the list is
        showing (search, Type and Show filters included). PAD-1740: *scope*
        "own" sets those sounds' own offsets; "mode:N" music mode N's files
        for them, and "modes" every music mode's (files in turn included)."""
        db = self._level_value(value)
        if db is None:
            return False
        rels = list(self._visible_rels)
        if not rels:
            compat.messagebox.showinfo(
                "Replacement loudness",
                "No sounds are listed to apply that to.")
            return False
        if scope and scope != "own":
            return self._level_apply_modes(db, rels, scope)
        if not compat.messagebox.askyesno(
                "Replacement loudness",
                ("Clear the loudness offset on all %d sound(s) currently "
                 "listed?" % len(rels)) if not db else
                ("Set the loudness offset to %+d dB on all %d sound(s) "
                 "currently listed?\n\nThis affects only what the list is "
                 "showing right now (search, Type and Show filters "
                 "included)." % (db, len(rels)))):
            return False
        for rel in rels:
            if db:
                self._level[rel] = db
            else:
                self._level.pop(rel, None)
        self._refresh_list()
        if self._current_rel in rels:
            self._level_preview_soon(self._current_rel)
        self._save_staged_changes()
        return True

    def _level_apply_modes(self, db, rels, scope):
        """PAD-1740: *db* on music mode N's files ("mode:N") or every music mode's ("modes") for
        the listed sounds *rels*, each mode's files in turn included."""
        if scope == "modes":
            modes = None
        else:
            kind, _c, arg = str(scope).partition(":")
            try:
                modes = {int(arg)} if kind == "mode" else ()
            except ValueError:
                modes = ()
            if not modes:
                return False
        have = [e for e in self._level_modes(rels) if modes is None or e["m"] in modes]
        if not have:
            compat.messagebox.showinfo(
                "Music modes' loudness",
                "None of the sounds listed has a file for %s." % (
                    "a music mode" if modes is None else self._mode_said(min(modes))))
            return False
        n = sum(e["files"] for e in have)
        sounds = sum(1 for rel in rels
                     if any(e["m"] in (self._modes.get(rel) or {}) for e in have))
        what = ("every music mode" if modes is None else self._mode_said(have[0]["m"]))
        if not compat.messagebox.askyesno(
                "Music modes' loudness",
                ("Clear the loudness offset on %s's %d file(s) for the %d sound(s) "
                 "currently listed?" % (what, n, sounds)) if not db else
                ("Set the loudness offset to %+d dB on %s's %d file(s) for the %d "
                 "sound(s) currently listed?\n\nThis affects only what the list is "
                 "showing right now (search, Type and Show filters included). The "
                 "sounds' own replacements keep their loudness." % (db, what, n, sounds))):
            return False
        for rel in rels:
            for e in have:
                self._put_mode_files_level(rel, e["m"], db)
        self.log("Replace Audio: %s's %d file(s) for %d listed sound(s) play at %s." % (
            what[0].upper() + what[1:], n, sounds, self._db_words(db)), "info")
        self._refresh_list()
        cur = self._current_rel
        if cur in rels and self._pane_mode(cur):
            self._level_preview_soon(cur)
        self._save_staged_changes()
        return True

    # ------------------------------------------------------------------
    # PAD-1916: Audio balancing - the report, and files set to play as loud as one picked file
    # ------------------------------------------------------------------
    def _bal_files(self, rels, modes=None):
        """``[(rel, m, mode, file)]``: the replacement files of the sounds *rels* that play in the
        music modes *modes* (None: every one): mode 1's are a sound's own replacement (m 0) and its
        files in turn, mode N's its file for that mode and that file's files in turn (m the pane
        mode, as the loudness box keeps it)."""
        out = []
        for rel in rels:
            if modes is None or 1 in modes:
                if self._assign.get(rel):
                    out.append((rel, 0, 1, self._assign[rel]))
                for k, f in enumerate(self._turns.get(rel) or [], 2):
                    out.append((rel, _TURN_BASE + k, 1, f))
            for mm, f in sorted((self._modes.get(rel) or {}).items()):
                if modes is not None and mm not in modes:
                    continue
                out.append((rel, mm, mm, f))
                for k, g in enumerate((self._mode_turns.get(rel) or {}).get(mm) or [], 2):
                    out.append((rel, self._mturn(mm, k), mm, g))
        return out

    def _bal_clip(self, rel, m):
        return int(self._mode_level(rel, m) if m else self._level.get(rel, 0) or 0)

    def _bal_put(self, rel, m, db):
        """The clip offset *db* on *rel*'s pane mode *m* file, quietly (the caller saves once)."""
        if m:
            self._set_mode_level(rel, m, db, save=False)
        else:
            self._set_own_level(rel, db)

    def _bal_how(self):
        """``(how the build levels replacements, the project-wide offset)``."""
        from ...core import audio_balance as AB
        adv = self._advanced or {}
        how = AB.level_how(adv, own=getattr(self, "_adv_own", False))
        try:
            project = int(float(adv.get("loudness_db") or 0))
        except (TypeError, ValueError):
            project = 0
        return how, project

    def _bal_name(self, rel):
        return os.path.splitext(os.path.basename(rel))[0]

    def _bal_role(self, m):
        if m >= _MODE_TURN_BASE:
            return "File %d in turn" % ((m - _MODE_TURN_BASE) % 20)
        if m >= _TURN_BASE:
            return "File %d in turn" % (m - _TURN_BASE)
        return "Mode file" if m else "Own replacement"

    def _bal_label(self, rel, m, mode, f):
        """"idx0003 · Main theme.wav (Mode 2 (Orchestral))"."""
        role = self._bal_role(m)
        extra = (", %s" % role.lower()) if "turn" in role else ""
        return "%s · %s (%s%s)" % (self._bal_name(rel), os.path.basename(f), self._mode_label(mode), extra)

    def _bal_jobs(self, rels, modes=None):
        """The files to measure, as dicts the worker fills (:meth:`_bal_measure`)."""
        from ...core import audio_eq
        _cat_key = self._cat_key_fn()
        out = []
        for rel, m, mode, f in self._bal_files(rels, modes):
            slot = self._by_rel.get(rel)
            eq = self._eq_get(rel, m)
            out.append({"key": "%s|%d" % (rel, m), "rel": rel, "m": m, "mode": mode, "file": f,
                        "label": self._bal_label(rel, m, mode, f),
                        "type": _CAT_DISP.get(_cat_key(slot), "Other") if slot is not None else "Other",
                        "clip": self._bal_clip(rel, m), "stock_path": self._stock_path(rel),
                        "chain": audio_eq.filter_chain(eq) if eq else "",
                        "missing": not os.path.isfile(f)})
        return out

    def _bal_measure(self, jobs, what, run=None):
        """Measure *jobs* (a worker: four ffmpeg runs at a time, the page told how far it is)
        and give each its stock and file measurements and its in-game estimate. With *run* (the
        page's own number for this go) each file's bar is published as soon as it is known
        (``balance_bars``: the files, then ``balance_bar``), ahead of what the run ends with."""
        from concurrent.futures import ThreadPoolExecutor
        from ...core import audio_balance as AB
        how, project = self._bal_how()
        work = {}
        for j in jobs:
            if j["stock_path"]:
                work[("", j["stock_path"])] = None
            if not j["missing"]:
                work[(j["chain"], j["file"])] = None
        keys = list(work)
        done = [0]
        waits, of = {}, {k: [] for k in keys}           # a job's measurements still to come; a measurement's jobs
        for j in jobs:
            need = ({("", j["stock_path"])} if j["stock_path"] else set()) | (
                set() if j["missing"] else {(j["chain"], j["file"])})
            waits[j["key"]] = len(need)
            for k in need:
                of[k].append(j)
        lock = threading.Lock()
        ready, sent = [], [0.0]

        def _ready(j):
            j["stock"] = work.get(("", j["stock_path"])) if j["stock_path"] else None
            j["rep"] = None if j["missing"] else work.get((j["chain"], j["file"]))
            j["est"] = AB.estimate(j["stock"], j["rep"], j["clip"], project, how)
            ready.append(j)

        def _send(last=False):
            """The bars known since the last time, at most ten times a second."""
            if run is None or not ready or not (last or time.monotonic() - sent[0] >= 0.1):
                return
            got = AB.bars(ready)
            ready.clear()
            sent[0] = time.monotonic()
            self._post(lambda: self._publish("balance_bar", run=run, bars=got))

        if run is not None:
            files = [{"key": j["key"], "label": j["label"]} for j in jobs]
            self._post(lambda: self._publish("balance_bars", run=run, files=files))

        def _one(k):
            got = AB.measure(k[1], k[0])
            with lock:
                work[k] = got
                done[0] += 1
                if done[0] % 4 == 0 or done[0] == len(keys):
                    msg = "%s: measured %d of %d files..." % (what, done[0], len(keys))
                    self._post(lambda: self.set(bal_busy=msg))
                for j in of[k]:
                    waits[j["key"]] -= 1
                    if not waits[j["key"]]:
                        _ready(j)
                _send()
        for j in jobs:
            if not waits[j["key"]]:                     # nothing of it can be measured
                _ready(j)
        with ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(_one, keys))
        _send(last=True)
        return jobs, project

    def _bal_start(self, what, jobs, then, run=None, bars=False):
        """Run :meth:`_bal_measure` on *jobs* in a worker, then *then(jobs, project)* on the page's loop.
        *run*: the page's number for this go, in every event of it; *bars*: publish the files' bars too."""
        if getattr(self, "_bal_running", False):
            return False
        from ...core.audio import find_ffmpeg
        if not find_ffmpeg():
            compat.messagebox.showinfo("Audio balancing", "Audio balancing needs ffmpeg to measure "
                                       "the files, and PAD cannot find it.")
            return False
        self._bal_running = True
        self.set(bal_busy="%s: measuring %d file(s)..." % (what, len(jobs)))

        def _work():
            try:
                res = self._bal_measure(jobs, what, run if bars else None)
            except Exception as e:                      # noqa: BLE001 - said on the page
                res = e

            def _done():
                self._bal_running = False
                self.set(bal_busy="")
                if isinstance(res, Exception):
                    self.log("Audio balancing: %s" % res, "error")
                    self._publish("balance_error", error=str(res), run=run)
                    return
                then(*res)
            self._post(_done)
        threading.Thread(target=_work, daemon=True, name="pad-audio-balance").start()
        return True

    def _bal_modes(self, modes):
        try:
            got = {int(m) for m in (modes or ())}
        except (TypeError, ValueError):
            return set()
        return {m for m in got if 1 <= m <= _MODES_MAX}

    @rpc
    def balance_open(self):
        """The Auto loudness balancing window's data: each music mode the project has, with how
        many replacement files the listed sounds have for it, and what the list is showing."""
        if not self._slots:
            compat.messagebox.showinfo("Audio balancing", "Scan an assets folder first: the audio "
                                       "table is empty.")
            return None
        files = self._bal_files(self._visible_rels)
        n = {}
        for _r, _m, mode, _f in files:
            n[mode] = n.get(mode, 0) + 1
        return {"modes": [{"m": m, "label": self._mode_label(m), "files": n.get(m, 0)}
                          for m in range(1, self._modes_max() + 1)],
                "shown": len(self._visible_rels), "type": self.audio_type_var.get(),
                "voice": "" if self._vg_pick is None else self._vg.label(self._vg_pick),
                "search": (self.audio_search_var.get() or "").strip()}

    @rpc
    def balance_files(self, modes):
        """The files the ticked *modes* cover among the listed sounds, for picking one by hand."""
        modes = self._bal_modes(modes)
        return [{"key": "%s|%d" % (rel, m), "label": self._bal_label(rel, m, mode, f)}
                for rel, m, mode, f in self._bal_files(self._visible_rels, modes) if os.path.isfile(f)]

    @rpc
    def balance_measure(self, modes, run=0):
        """Manual: measure the ticked *modes*' listed files, so their bars are there to pick by."""
        jobs = self._bal_jobs(self._visible_rels, self._bal_modes(modes))
        if not jobs:
            return False
        return self._bal_start("Measuring the files", jobs, lambda jobs, project: None, run, True)

    @rpc
    def balance_ideal(self, modes, run=0):
        """Automatic: measure the ticked *modes*' listed files and pick the one to balance the
        rest to (published as ``balance_ideal``)."""
        from ...core import audio_balance as AB
        modes = self._bal_modes(modes)
        jobs = self._bal_jobs(self._visible_rels, modes)
        if not jobs:
            compat.messagebox.showinfo("Audio balancing", "No replacement files are in that "
                                       "selection.")
            return False

        def _then(jobs, project):
            best, why = AB.pick_ideal(jobs, project)
            if best is None:
                self._publish("balance_error", error="None of these files can be measured cleanly, "
                              "so PAD cannot pick one. Pick one by hand.", run=run)
                return
            self.log("Audio balancing: %s. %s" % (best["label"], why), "info")
            self._publish("balance_ideal", key=best["key"], label=best["label"], why=why,
                          est=round(best["est"]["est"], 1), run=run)
        return self._bal_start("Finding the ideal balancing point", jobs, _then, run, True)

    @rpc
    def balance_apply(self, modes, key, run=0):
        """Auto balance loudness: every file the ticked *modes* cover among the listed sounds gets
        the offset that makes it play as loud as the file *key* (published as ``balance_applied``,
        with every file's bar before and after)."""
        from ...core import audio_balance as AB
        modes = self._bal_modes(modes)
        jobs = self._bal_jobs(self._visible_rels, modes)
        ref = next((j for j in jobs if j["key"] == key), None)
        if ref is None:
            compat.messagebox.showinfo("Audio balancing", "The ideal balancing point is not in the "
                                       "selection any more. Set it again.")
            return False

        def _then(jobs, project):
            ref = next(j for j in jobs if j["key"] == key)
            if (ref.get("est") or {}).get("est") is None:
                self._publish("balance_error", error="PAD cannot measure %s, so it cannot balance to "
                              "it." % ref["label"], run=run)
                return
            changes, short = AB.plan(jobs, ref, project)
            was, now = AB.bars(jobs), AB.bars(jobs, changes, short, project, how)
            by = {j["key"]: j for j in jobs}
            before = {}
            up = down = 0
            for k, db in changes.items():
                j = by[k]
                before[k] = j["clip"]
                up += db > j["clip"]
                down += db < j["clip"]
                self._bal_put(j["rel"], j["m"], db)
                self.log("  %s: %s -> %s" % (j["label"], self._db_words(j["clip"]), self._db_words(db)),
                         "info")
            skipped = [j for j in jobs if j is not ref and now[j["key"]]["state"] == "none"]
            kept = [j for j in jobs if j is not ref and now[j["key"]]["state"] == "kept"]
            moved = len(jobs) - 1 - len(skipped) - len(kept)
            if changes:
                self._refresh_list()
                self._level_sync()
                if self._current_rel:
                    self._level_preview_soon(self._current_rel)
                self._u_moved_at = 0.0                  # never the same step as a loudness typed a moment ago
                self._save_staged_changes()
                self._bal_step = self._u_undo[-1] if self._u_undo else None
                if self._bal_step is not None:
                    self._bal_step["what"] = "balancing the loudness of %d file%s" % (len(changes), "" if len(changes) == 1 else "s")
                    self._u_publish()
            self._bal_undo = before
            text = "Balanced %d file(s) to %s: %d turned up, %d turned down, %d already there." % (
                moved, ref["label"], up, down, moved - len(set(changes) | set(short)))
            if short:
                text += " %d could not get all the way (the +/-12 dB limit)." % len(short)
            if kept:
                text += " %d kept their loudness, as their stock sounds are too quiet to match to." % len(kept)
            if skipped:
                text += " %d could not be measured and kept their loudness." % len(skipped)
            self.log("Audio balancing: " + text, "success")
            self._publish("balance_applied", text=text, changed=len(changes), undo=bool(before), run=run,
                          was=was, bars=now)
        how, _project = self._bal_how()
        return self._bal_start("Balancing", jobs, _then, run)

    @rpc
    def balance_undo(self):
        """Put back the loudness the last Auto balance loudness changed."""
        before, step = self._bal_undo, self._bal_step
        if not before:
            return False
        self._bal_undo = self._bal_step = None
        if step is not None and self._u_undo and self._u_undo[-1] is step and self.undo():
            return True
        for k, db in before.items():
            rel, _c, m = k.rpartition("|")
            if rel in self._by_rel:
                self._bal_put(rel, int(m), db)
        self._refresh_list()
        self._level_sync()
        if self._current_rel:
            self._level_preview_soon(self._current_rel)
        self._save_staged_changes()
        self.log("Audio balancing: put back the loudness of %d file(s)." % len(before), "info")
        return True

    @rpc
    def balance_report(self):
        """Audio balance report: every replacement file of the project, by music mode, with its
        levels, its loudness boost and what PAD makes of it, as a CSV."""
        if not self._slots:
            compat.messagebox.showinfo("Audio balance report", "Scan an assets folder first: the "
                                       "audio table is empty.")
            return False
        jobs = self._bal_jobs([s.rel_path for s in sorted(self._slots, key=lambda q: q.rel_path)])
        if not jobs:
            compat.messagebox.showinfo("Audio balance report", "This project has no replacement "
                                       "files to report on yet.")
            return False
        path = self._ask_path(
            "save", "audio_csv", "Save the audio balance report as CSV",
            initialfile="audio_balance_report.csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")], defaultextension=".csv")
        if not path:
            return False

        def _then(jobs, project):
            try:
                n = self._bal_write_report(path, jobs, project)
            except OSError as e:
                compat.messagebox.showerror("Audio balance report", "Couldn't write the report:\n%s" % e)
                return
            self.log("Audio balance report: %d file(s) -> %s" % (n, os.path.normpath(path)), "success")
            self._publish("balance_report", path=path, files=n)
        return self._bal_start("Audio balance report", jobs, _then)

    def _bal_write_report(self, path, jobs, project):
        from ...core import audio_balance as AB

        def f1(v):
            return "" if v is None else "%.1f" % v
        med = AB.medians(jobs)
        jobs = sorted(jobs, key=lambda j: (j["mode"], j["type"], j["rel"], j["m"]))
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["Music Mode", "Mode Name", "Original Sound", "Type", "File Role", "Replacement File",
                        "Length", "Channels", "Sample Rate", "Stock Loudness (LUFS)",
                        "File Loudness (LUFS)", "File Peak (dBFS)", "Loudness Boost (dB)",
                        "Project-wide Boost (dB)", "In-game Loudness (LUFS)",
                        "Vs Others In Mode (dB)", "Peak After Levelling (dBFS)", "PAD Notes"])
            for j in jobs:
                rep, st, est = j.get("rep") or {}, j.get("stock") or {}, j.get("est") or {}
                m = med.get((j["mode"], j["type"]))
                e = est.get("est")
                dur = rep.get("dur") or 0
                w.writerow([j["mode"], self._mode_name(j["mode"]), self._bal_name(j["rel"]), j["type"],
                            self._bal_role(j["m"]), j["file"],
                            "%d:%04.1f" % divmod(dur, 60) if dur else "",
                            {1: "mono", 2: "stereo"}.get(rep.get("ch"), rep.get("ch") or ""),
                            rep.get("rate") or "", f1(st.get("lufs")), f1(rep.get("lufs")),
                            f1(rep.get("peak")), j["clip"], project, f1(e),
                            "" if e is None or m is None else "%+.1f" % (e - m),
                            f1(est.get("peak_after")),
                            " ".join(AB.notes(j, m, project))])
        return len(jobs)

    # ------------------------------------------------------------------
    # picking, flags, undo
    # ------------------------------------------------------------------
    @rpc
    def choose_selected(self):
        rel = self._selected_rel()
        if rel is None:
            compat.messagebox.showinfo(
                "No Slot Selected",
                "Select a track in the list first, then choose a "
                "replacement.")
            return False
        return self.choose(rel)

    @rpc
    def choose(self, rel):
        """The replacement picker for *rel* (the Replacement cell, a
        double-click, the menu or the pane's Choose…)."""
        if not rel or rel not in self._by_rel:
            return False
        self._cancel_select_job()
        self.stop_all_preview_playback()
        path = self._ask_path(
            "open", "audio_replacement", "Choose a replacement for %s" % rel,
            filetypes=_AUDIO_FILETYPES)
        if not path:
            return False
        if isinstance(path, (list, tuple)):
            path = path[0] if path else ""
            if not path:
                return False
        self._assign_file(rel, path)
        return True

    def _assign_file(self, rel, path):
        """*path* is *rel*'s replacement now, and *rel* the sound shown."""
        self._assign[rel] = path
        self._save_staged_changes()
        self.log("Replace Audio: %s ← %s" % (rel, os.path.basename(path)),
                 "info")
        self._sel = [rel]
        self._refresh_list()
        if rel == self._current_rel:
            self._load_rep_pane(rel)
        else:
            self._on_select(None)

    def take_clip_sounds(self, put, drop):
        """PAD-2661: the Video tab's clips play their own sound: *put* ``{rel: file}`` are replacements now, and
        *drop* no longer are. The sound shown stays the one shown."""
        with self._u_quiet():               # the Video tab has an Undo of its own
            self._take_clip_sounds(put, drop)

    def _take_clip_sounds(self, put, drop):
        gone = [rel for rel in drop if rel in self._assign or rel in self._missing]
        if gone:
            self._clear_picks(gone, reselect=False)
        put = {rel: path for rel, path in put.items() if rel in self._by_rel}
        if not put:
            return
        self._assign.update(put)
        self._save_staged_changes()
        self._refresh_list()
        self._update_clear_all()
        if self._current_rel in put:
            self._load_rep_pane(self._current_rel)

    @rpc
    def toggle_flag(self, rel, which):
        """Click in the Loop (BOF) or Full (JJP) cell."""
        if rel not in self._by_rel or which not in ("loop", "keep"):
            return False
        store = self._loop if which == "loop" else self._keep
        store[rel] = not store.get(rel, False)
        self._save_staged_changes()
        i = self._row_index.get(rel)
        if i is not None:
            self.patch_item("rows", i, **{which: bool(store[rel])})
        return True

    def _cut_menu(self, rel):
        """PAD-1741: the right-click tick that cuts this replacement (or the selection's) to
        the original's length, where the bank can grow.  Ticked and greyed while the tab's
        box cuts every replacement."""
        if not self._audio_grow_active() or not self._slot_grows(rel):
            return None
        box = bool(self.audio_cut_var.get())
        return {"label": "Cut to the original's length", "action": "cut_one",
                "checked": box or rel in self._cut_rels, "disabled": box}

    def _toggle_cut(self, rels, rel):
        """PAD-1741: tick or untick "Cut to the original's length" for *rels*: the clicked
        row *rel* decides which, so a mixed selection ends up all one way."""
        rels = [r for r in rels if r in self._by_rel and self._slot_grows(r)]
        if not rels or not self._audio_grow_active() or self.audio_cut_var.get():
            return False
        on = rel not in self._cut_rels
        for r in rels:
            if on and r not in self._cut_rels:
                self._cut_rels.append(r)
            elif not on and r in self._cut_rels:
                self._cut_rels.remove(r)
        self._save_staged_changes()
        at = [self._row_index.get(r) for r in rels]
        self.patch_items("rows", {i: {"cut": on} for i in at if i is not None})
        if self._current_rel in rels and self._assign.get(self._current_rel):
            self._load_rep_pane(self._current_rel)
        self._memory_soon()
        return True

    # PAD-2685: stock sounds left out of the game
    @property
    def _unused_rels(self):
        return self._unused_list

    @_unused_rels.setter
    def _unused_rels(self, rels):               # (thousands of them, asked for by row: kept as a set too)
        self._unused_list, self._unused_set = list(rels), frozenset(rels)

    def _unused_can(self, folder=None):
        """Can this maker's build leave a stock sound out of the game?"""
        try:
            return bool(self.mfr.audio_unused(folder or self._scan_dir or None))
        except Exception:                               # noqa: BLE001 - no such thing on this maker
            return False

    def _unused_applies(self, rel):
        """Is *rel* left out: marked, with nothing of the project's own to play in its place?"""
        return (rel in self._unused_set and not self._assign.get(rel) and rel not in self._changed
                and not self._modes.get(rel) and not self._turns.get(rel))

    def _unused_markable(self, rels):
        if not self._unused_can():
            return []
        can = self.mfr.audio_unused_info(())[1]
        return [r for r in rels if r in self._by_rel and can(r)]

    def _unused_menu(self, rel, sel=()):
        """The right-click tick that leaves *rel* (or the selection) out of the game."""
        rels = self._unused_markable(list(sel) or [rel])
        if not rels:
            return None
        return {"label": "Leave out of the game", "action": "leave_out",
                "checked": self._unused_set.issuperset(rels)}

    def _toggle_unused(self, rels):
        """Tick or untick "Leave out of the game" for *rels*: all of them the same way, off only
        when every one is ticked."""
        rels = self._unused_markable(rels)
        if not rels:
            return False
        have, mine = set(self._unused_rels), set(rels)
        if mine <= have:
            self._unused_rels = [r for r in self._unused_rels if r not in mine]
        else:
            self._unused_rels += [r for r in rels if r not in have]
        self._save_staged_changes()
        self._refresh_list()
        return True

    def _unused_freed(self):
        """``(sounds, bytes)`` the sounds left out free on the card."""
        if not self._unused_rels or not self._unused_can():
            return 0, 0
        slots = []
        for rel in self._unused_rels:
            s = self._by_rel.get(rel)
            if s is None or not self._unused_applies(rel):
                continue
            info = s.info or _header_info(s.abs_path)
            slots.append((rel, float(info.duration or 0) if info else 0.0,
                          int(info.channels or 1) if info else 1))
        return len(slots), self.mfr.audio_unused_info(slots)[0]

    def _unused_show(self):
        """The chip that says how many sounds are left out and what that frees."""
        n, freed = self._unused_freed()
        if not n:
            self.set(left_out=None)
            return
        lines = ["The game plays nothing where it asks for %s." % ("this sound" if n == 1 else "these sounds"),
                 "Your own sounds can use the freed space."]
        other = len(self._unused_rels) - n
        if other:
            lines.append("%d more %s a file of yours, which plays instead." % (other, "has" if other == 1 else "have"))
        self.set(left_out={"text": "%s sound%s left out · frees %s MB" % (
            format(n, ","), "" if n == 1 else "s",
            format(round(freed / 1e6), ",") if freed >= 9.5e6 else "%.1f" % (freed / 1e6)), "lines": lines})

    def _toggle_keep_whole(self, rel):
        if rel in self._keep_whole:
            self._keep_whole.remove(rel)
        else:
            self._keep_whole.append(rel)
        self._save_staged_changes()

    def _revert(self, rel):
        from ...core import staged_originals
        if rel is None:
            return
        assets_dir = self._assets()
        had = rel in self._assign
        if had:
            del self._assign[rel]
        restored = False
        on_disk = rel in self._changed
        if on_disk and assets_dir:
            restored = staged_originals.revert(assets_dir, rel)
        if restored:
            self._changed.discard(rel)
        self._save_staged_changes()
        if had or restored:
            self.log("Replace Audio: reverted %s to the extracted original"
                     % rel, "info")
        self._refresh_list()
        if rel == self._current_rel:
            self._load_track(rel)
        self._sel = [rel]
        self.set(sel=[rel])
        self._publish_cur()
        if on_disk and not restored:
            compat.messagebox.showinfo(
                "No saved original",
                "This track was changed on disk without a per-edit backup — "
                "edited outside the app, or before this version started "
                "keeping backups — so there's no saved original to restore "
                "here.\n\nUse “Revert all changes…” on the Write tab to "
                "rebuild it from the source card, or re-extract the card.")

    @rpc
    def remove_selected(self):
        """The Replacement pane's Remove replacement / Revert to original
        (one row, by state, like the row menu)."""
        rel = self._selected_rel()
        if rel is None or rel not in self._by_rel:
            return False
        if rel in self._changed:
            self._revert(rel)
        elif self._assign.get(rel):
            self._clear_picks(self._selected_slot_rels()[:1])
        return True

    # -- the bulk clear (one implementation for every entry point) ----------
    def _applied_rels(self, rels=None):
        from ...core import staged_originals
        snaps = staged_originals.snapshot_rels(self._scan_dir or None)
        if rels is None:
            return sorted(rel for rel in snaps if rel in self._by_rel)
        return [rel for rel in dict.fromkeys(rels)
                if rel in snaps and rel in self._by_rel]

    def _targets(self, rels=None):
        if rels is None:
            rels = list(self._assign) + list(self._missing) + self._applied_rels()
        applied = set(self._applied_rels(rels))
        return [rel for rel in dict.fromkeys(rels)
                if self._assign.get(rel) or rel in applied or rel in self._missing]

    def _put_back_originals(self, rels):
        from ...core import history_log, staged_changes, staged_originals
        scan_dir = self._scan_dir
        done = [rel for rel in rels if staged_originals.revert(scan_dir, rel)]
        if not done:
            return []
        self._changed.difference_update(done)
        data = staged_changes.load(scan_dir)
        names = data.get("replacement_names") or {}
        if any(rel in names for rel in done):
            for rel in done:
                names.pop(rel, None)
            data["replacement_names"] = names
            staged_changes.save(scan_dir, data)
        for rel in done:
            self._rep_names.pop(rel, None)
        history_log.record(scan_dir, [
            "%s  %s  put back to the extract's original (its replacement "
            "was cleared)" % ("audio", rel) for rel in done])
        return done

    def _clear_picks(self, rels, reselect=True):
        rels = list(dict.fromkeys(rels))
        picks = [rel for rel in rels if rel in self._assign or rel in self._missing]
        applied = [] if self._running() else self._applied_rels(rels)
        if not picks and not applied:
            return 0
        for rel in picks:
            self._assign.pop(rel, None)
            self._missing.pop(rel, None)
        restored = self._put_back_originals(applied)
        self._save_staged_changes()
        gone = list(dict.fromkeys(picks + restored))
        label = "Replace Audio"
        if len(gone) == 1:
            msg = "%s: cleared replacement for %s" % (label, gone[0])
            if restored:
                msg += (" and put the card's original file back in the "
                        "project folder")
        else:
            msg = ("%s: cleared %d replacements (the folder's history log "
                   "names each one)" % (label, len(gone)))
            if restored:
                msg += ("; %d of them had already been applied to the "
                        "project folder and have the card's original file "
                        "back" % len(restored))
        self.log(msg, "info")
        stuck = [rel for rel in applied if rel not in restored]
        if stuck:
            self.log(
                "%s: could not put the card's original file back in %s — is "
                "it open in another program? Clear it again once it is "
                "closed." % (label, ", ".join(stuck[:3])
                             + (" and %d more" % (len(stuck) - 3)
                                if len(stuck) > 3 else "")), "warning")
        if reselect:
            self._sel = [r for r in gone if r in self._by_rel]
        self._refresh_list()
        if self._current_rel is not None and self._current_rel in set(gone):
            self._load_rep_pane(self._current_rel)
        if reselect and self._sel:
            self._on_select(None)
        self._update_clear_all()
        return len(gone)

    def _clear_confirm_text(self, targets, question):
        applied = len(self._applied_rels(targets))
        if not applied:
            return ("%s\n\nThis only drops the picks: none of your own files "
                    "are touched." % question)
        one = applied == 1
        return ("%s\n\n%d of these %s already applied to the project folder "
                "(by a build, or by Start on the Emulate tab), and %s back "
                "to the card's original file. None of your own files are "
                "touched."
                % (question, applied, "is" if one else "are",
                   "it goes" if one else "they go"))

    def _clear_selected(self, rels):
        rels = [r for r in rels if r in self._by_rel]
        targets = self._targets(rels)
        if len(targets) > 1 and not compat.messagebox.askyesno(
                "Clear replacements",
                self._clear_confirm_text(
                    targets, "Clear the replacements for these %d slots?"
                    % len(targets))):
            return False
        self._clear_picks(rels)
        return True

    def assign_many(self, picks):
        """PAD-2468: ``{slot: file, or None for no pick}`` at once, for a window of another tab.  The picks that were
        there, in the same form, so they can be put back; None when the list is not this project's or a build runs."""
        if self._running() or self._scanning or not (
                self._scan_dir and self._norm(self._scan_dir) == self._norm(self._assets() or "")):
            return None
        picks = {rel: path for rel, path in picks.items() if rel in self._by_rel}
        earlier = {rel: self._assign.get(rel) for rel in picks}
        for rel, path in picks.items():
            self._missing.pop(rel, None)
            if path:
                self._assign[rel] = path
            else:
                self._assign.pop(rel, None)
        self._save_staged_changes()
        self._refresh_list()
        if self._current_rel in picks:
            self._load_rep_pane(self._current_rel)
        self._update_clear_all()
        return earlier

    @rpc
    def clear_all(self):
        """Clear replacements…: every replacement on this tab."""
        if self._running():
            return False
        targets = self._targets()
        n = len(targets)
        if not n:
            compat.messagebox.showinfo(
                "Clear replacements",
                "Nothing is picked on this tab, so there is nothing to "
                "clear.")
            return False
        if not compat.messagebox.askyesno(
                "Clear replacements",
                self._clear_confirm_text(
                    targets, "Clear all %d replacement%s on this tab?"
                    % (n, "" if n == 1 else "s"))):
            return False
        self._clear_picks(targets, reselect=False)
        return True

    def _update_clear_all(self):
        live = (not self._running()) and bool(self._targets())
        self.set(can_clear=live)

    # -- Replace from folder… -----------------------------------------------
    @staticmethod
    def _folder_match_list(names, cap=10):
        shown = ", ".join(names[:cap])
        if len(names) > cap:
            shown += ", and %d more" % (len(names) - cap)
        return shown

    @rpc
    def replace_from_folder(self):
        return self._replace_from_folder(
            [rel for rel in self._by_rel if rel not in self._foreign])

    def _replace_from_folder(self, slot_rels, voice=""):
        """Pick a folder's files for the slots *slot_rels* by name.  *voice*:
        the name of the voice they are the lines of (PAD-2335)."""
        from ...core import folder_match
        if self._running():
            return False
        label = "Replace Audio"
        where = "in the voice %s" % voice if voice else "on this tab"
        if not slot_rels:
            compat.messagebox.showinfo(
                "Replace from folder",
                "There are no slots on this tab to match files to yet. Set "
                "the project folder on the Extract tab and Scan first.")
            return False
        folder = self._ask_path(
            "folder", "audio_replacement",
            "Choose a folder of replacement files")
        if not folder:
            return False
        folder = os.path.normpath(folder)
        project = self._assets()
        if project:
            a = os.path.normcase(os.path.abspath(folder))
            b = os.path.normcase(os.path.abspath(project))
            if a == b or a.startswith(b.rstrip(os.sep) + os.sep) \
                    or b.startswith(a.rstrip(os.sep) + os.sep):
                compat.messagebox.showwarning(
                    "Replace from folder",
                    "That folder is part of the project folder, and the "
                    "files in the project folder are the card's own. Keep "
                    "your replacement files in a folder of their own, "
                    "outside the project, and choose that one.")
                return False
        found = folder_match.match_folder(folder, slot_rels,
                                          _FOLDER_MATCH_EXTS)
        pairs = found["pairs"]
        fingerprinted = [f for f in found["unmatched"]
                         if folder_match.FINGERPRINT_RE.search(f)]
        fingerprint_note = (
            "\n\nScene pictures and font glyphs are named with a fingerprint "
            "of the card they were extracted from (the 8 letters and digits "
            "at the end, like _bba78124), so the same picture from a "
            "different card, or from a card that was already built with "
            "changes, has a different name. To carry those over, use "
            "\"Transfer Mods to New Version\" on the Mod Pack tab with that "
            "extract's whole folder as the old extract."
            if fingerprinted else "")
        if not pairs:
            compat.messagebox.showinfo(
                "Replace from folder",
                "None of the %d file(s) in that folder is named like a slot "
                "%s. Files pair by name: the file type and capital "
                "letters don't matter, and subfolders are fine.%s"
                % (found["files"], where, fingerprint_note))
            return False
        n = len(pairs)
        lines = ["Use %d file(s) from\n%s\nas replacements, each for the slot "
                 "with its name?" % (n, folder)]
        if found["retyped"]:
            slot = found["retyped"][0]
            lines.append(
                "%d of them are a different file type from their slot (%s "
                "for %s). That's fine: each is converted to suit its slot, "
                "like any other pick."
                % (len(found["retyped"]), os.path.basename(pairs[slot]),
                   os.path.basename(slot)))
        already = [rel for rel in pairs if self._assign.get(rel)]
        if already:
            lines.append("%d of those slots already have a replacement "
                         "picked; it is swapped for the file from this "
                         "folder." % len(already))
        left = (len(found["unmatched"]) + len(found["ambiguous"])
                + len(found["duplicates"]))
        if left:
            lines.append("%d file(s) in the folder are left out; the log "
                         "names them." % left)
        if not compat.messagebox.askyesno("Replace from folder",
                                          "\n\n".join(lines)
                                          + fingerprint_note):
            return False
        self._assign.update(pairs)
        self._save_staged_changes()
        self.log(
            "%s: picked %d replacement(s) by name from %s%s."
            % (label, n, folder,
               (" (%d of a different file type, converted to suit their "
                "slot)" % len(found["retyped"])) if found["retyped"] else ""),
            "info")
        if found["unmatched"]:
            self.log("%s: %d file(s) named like no slot %s: %s"
                     % (label, len(found["unmatched"]), where,
                        self._folder_match_list(found["unmatched"])),
                     "warning")
        if found["ambiguous"]:
            self.log(
                "%s: %d file(s) named like more than one slot, so left out "
                "(put each in a subfolder named like its slot's to say "
                "which): %s"
                % (label, len(found["ambiguous"]),
                   self._folder_match_list(found["ambiguous"])), "warning")
        if found["duplicates"]:
            self.log(
                "%s: %d file(s) left out because another file in the folder "
                "has the same name: %s"
                % (label, len(found["duplicates"]),
                   self._folder_match_list(found["duplicates"])), "warning")
        if fingerprinted:
            self.log(
                "%s: %d of the left-out files are scene pictures or glyphs "
                "named for a different card's contents; \"Transfer Mods to "
                "New Version\" carries those over by content."
                % (label, len(fingerprinted)), "warning")
        self._refresh_list()
        if self._current_rel in pairs:
            self._load_rep_pane(self._current_rel)
        self._update_clear_all()
        return True

    # -- Find originals… (webui/find_originals.py, PAD-443) ------------------
    def _orig_picks(self):
        return {rel: rep for rel, rep in self._assign.items()
                if rep and rel in self._by_rel}

    def _orig_changed(self):
        return {rel for rel in self._changed
                if rel in self._by_rel and rel not in self._foreign}

    def _orig_slot_path(self, rel):
        slot = self._by_rel.get(rel)
        return slot.abs_path if slot is not None else ""

    def _orig_project(self):
        assets = self._assets()
        if assets and self._scan_dir and \
                self._norm(assets) == self._norm(self._scan_dir):
            return assets
        return ""

    def _orig_busy(self):
        return self._running()

    def _orig_trim(self):
        return bool(self.get("trim_visible")), bool(self.audio_trim_var.get())

    def _orig_set_trim(self):
        self.audio_trim_var.set(True)
        self._save_staged_changes()

    def _orig_use(self, pairs):
        changed = sum(1 for rel, path in pairs.items()
                      if self._assign.get(rel) != path)
        self._assign.update(pairs)
        self._save_staged_changes()
        self._refresh_list()
        if self._current_rel in pairs:
            self._load_rep_pane(self._current_rel)
        self._update_clear_all()
        return changed

    # ------------------------------------------------------------------
    # the row menu
    # ------------------------------------------------------------------
    @staticmethod
    def _reveal_label():
        if sys.platform == "darwin":
            return "Reveal in Finder"
        if sys.platform == "win32":
            return "Show in File Explorer"
        return "Show in File Manager"

    @rpc
    def menu(self, rel, sel=None):
        """The right-click menu for *rel* (*sel*: the page's selection; a
        click inside a multi-row selection keeps it and gets the bulk
        menu).  Items: {label, action, disabled, sep, checked, icon}."""
        sel = [r for r in (sel or []) if r in self._by_rel]
        if rel not in self._by_rel:
            return []
        if rel in sel and len(sel) >= 2:
            picked = self._targets(sel)
            items = [{"label": "%d slot%s selected"
                      % (len(sel), "" if len(sel) == 1 else "s"),
                      "disabled": True}, {"sep": True}]
            if picked:
                items.append({"label": "Clear %d replacement%s in this "
                              "selection" % (len(picked),
                                             "" if len(picked) == 1 else "s"),
                              "action": "clear_selection"})
            else:
                items.append({"label": "No replacements in this selection",
                              "disabled": True})
            tm = [m for m in (self._type_menu(sel), self._voice_menu(sel)) if m]
            if tm:
                items[2:2] = tm + [{"sep": True}]
            cm = self._cut_menu(rel)
            um = self._unused_menu(rel, sel)
            if cm or um:
                items += [{"sep": True}] + [m for m in (cm, um) if m]
            return items
        from ...core import name_memory as _nmem
        items = [{"label": "Play original", "action": "play_orig",
                  "icon": "play"},
                 {"label": "Choose replacement…", "action": "choose",
                  "icon": "file"},
                 {"label": "Voice studio…", "action": "voice",
                  "icon": "mic"}]
        if _nmem.split_decode_name(os.path.basename(rel)):
            items.append({"label": "Properties…  (name / type / comment)",
                          "action": "props", "kbd": "F2", "icon": "edit"})
        else:
            items.append({"label": "Comment…", "action": "props",
                          "kbd": "F2", "icon": "edit"})
        items += [m for m in (self._type_menu([rel]), self._voice_menu([rel])) if m]
        why = self.get("content")["why"]
        items.append({"label": "Find sounds like this one", "action": "like",
                      "icon": "search", "disabled": bool(why),
                      "title": why or "Lists the sounds nearest to this one."})
        has_assignment = bool(self._assign.get(rel))
        is_built = rel in self._changed
        if has_assignment:
            items.append({"label": "Play replacement", "action": "play_rep",
                          "icon": "play"})
        items.append({"label": "Use part of a song…", "action": "part",
                      "icon": "audio"})
        items.append({"label": "Mix desk…", "action": "mix",
                      "icon": "audio"})
        items.append({"label": "Make a sound…", "action": "make_sound",
                      "icon": "audio"})
        items.append({"label": "Split vocals and music…", "action": "split",
                      "icon": "music"})
        siblings = self._dup_siblings(rel)
        if has_assignment and siblings:
            items.append({"label": "Apply to all %d copies of this sound"
                          % (len(siblings) + 1), "action": "fanout",
                          "icon": "copy"})
        if is_built:
            items += [{"sep": True},
                      {"label": "Revert to original", "action": "revert",
                       "icon": "undo"}]
        elif has_assignment:
            items += [{"sep": True},
                      {"label": "Remove replacement", "action": "remove",
                       "icon": "x"}]
        sm = self._modes_menu(rel)
        if sm:
            items += [{"sep": True}, sm]
        tm = self._turns_menu(rel)
        if tm:
            items += [] if sm else [{"sep": True}]
            items.append(tm)
        if self._shots_state() is not None:       # PAD-945
            items += [] if sm or tm else [{"sep": True}]
            items.append({"label": "Play on a shot in one of the game's modes…", "action": "shot_here",
                          "icon": "audio", "disabled": bool(self._shots_why())})
        see = see_in_game.menu_entry(self.window)
        if see:                                    # PAD-2289
            items += [{"sep": True}, {"label": see["label"], "title": see["tip"], "action": "see_game",
                                      "icon": "play"}]
        jm = self._juke_mark_menu(rel)
        if jm:
            items += [{"sep": True}, jm]
        if self._audio_grow_active() and re.match(
                r"idx\d+", os.path.basename(rel) or ""):
            items += [{"sep": True},
                      {"label": "Keep this song whole if the bank fills up",
                       "action": "keep_whole",
                       "checked": rel in self._keep_whole}]
        cm = self._cut_menu(rel)
        if cm:
            items += [] if items[-1].get("action") == "keep_whole" else [{"sep": True}]
            items.append(cm)
        um = self._unused_menu(rel)
        if um:
            items += [] if items[-1].get("action") in ("keep_whole", "cut_one") else [{"sep": True}]
            items.append(um)
        items += [{"sep": True},
                  {"label": "Open in default app", "action": "open_orig",
                   "icon": "file"}]
        if self._open_target(rel, "rep"):
            items.append({"label": "Open replacement in default app",
                          "action": "open_rep", "icon": "file"})
        items.append({"label": self._reveal_label(), "action": "reveal",
                      "icon": "folder"})
        if has_assignment:                          # PAD-2430: the picked files, not the game's own
            items.append({"label": reveal_menu_label("replacement"), "action": "show_rep",
                          "icon": "folder"})
        if has_assignment or self._modes.get(rel) or self._turns.get(rel):
            items.append({"label": "File locations…", "action": "locations", "icon": "folder"})
        if self.mfr.finds_partition_files():
            items.append({"label": "Find in Partition Explorer",
                          "action": "find_pex", "icon": "search"})
        return items

    @rpc
    def menu_action(self, action, rel, sel=None):
        if action == "clear_selection":
            return self._clear_selected(list(sel or self._sel))
        if action == "like":                        # PAD-2653
            return self._like_start(rel)
        if action == "cut_one":
            # PAD-1741: the whole selection when the click was inside it
            sel = [r for r in (sel or []) if r in self._by_rel]
            return self._toggle_cut(sel if rel in sel and len(sel) >= 2 else [rel], rel)
        if action == "leave_out":                   # PAD-2685
            sel = [r for r in (sel or []) if r in self._by_rel]
            return self._toggle_unused(sel if rel in sel and len(sel) >= 2 else [rel])
        if action.startswith("settype_"):
            # PAD-1784: the whole selection when the click was inside it
            sel = [r for r in (sel or []) if r in self._by_rel]
            rels = sel if rel in sel and len(sel) >= 2 else [rel]
            return self._set_types(rels, action[len("settype_"):])
        if action.startswith("voice_"):             # PAD-2335
            sel = [r for r in (sel or []) if r in self._by_rel]
            rels = sel if rel in sel and len(sel) >= 2 else [rel]
            return self._voice_action(action, rels) if rel in self._by_rel else False
        if rel not in self._by_rel:
            return False
        if action.startswith("mode_"):
            return self._mode_action(action, rel)
        if action.startswith("turn_"):
            return self._turn_action(action, rel)
        if action.startswith("mturn_"):
            return self._mode_turn_action(action, rel)
        if action == "see_game":                     # PAD-2289
            return see_in_game.go(self.window, "audio", rel, self._scan_dir,
                                  bool(self._assign.get(rel)) or self._changed_on_disk(rel))
        if action == "play_orig":
            self._load_track(rel, autoplay="orig")
        elif action == "choose":
            return self.choose(rel)
        elif action == "voice":
            return {"open": "voice", "data": self.voice_open(rel)}
        elif action == "props":
            return {"open": "props", "data": self.props_info(rel)}
        elif action == "shot_here":                  # PAD-945: this sound, on a shot of a game mode
            if self._shots_why():
                return False
            self._shot_pick = self._shot_source(rel)
            return {"open": "shots", "data": self._shots_rows()}
        elif action == "play_rep":
            if not self._assign.get(rel):
                compat.messagebox.showinfo(
                    "No Replacement",
                    "Assign a replacement to this slot first.")
                return False
            self._load_track(rel, autoplay="rep")
        elif action == "part":
            return {"open": "cut", "data": self.cut_open(rel)}
        elif action == "mix":
            return self.mix_open(rel)
        elif action == "split":
            return self._split_open(rel)
        elif action == "make_sound":
            return self.ms_open(rel)
        elif action == "fanout":
            self._fanout_to_copies(rel)
        elif action == "revert":
            self._revert(rel)
        elif action == "remove":
            self._clear_picks([rel])
        elif action == "keep_whole":
            self._toggle_keep_whole(rel)
        elif action == "juke_mark":
            self._toggle_juke_mark(rel)
        elif action == "reveal":
            slot = self._by_rel.get(rel)
            if slot is not None:
                self._reveal(slot.abs_path)
        elif action == "show_rep":
            return reveal_picked(self.ctx, self._assign.get(rel))
        elif action == "locations":
            open_dialog(self.ctx, "project_files", slot=rel)
        elif action in ("open_orig", "open_rep"):
            path = self._open_target(rel, action[5:])
            if path is None:
                return False
            from ..shellx_common import open_in_default_app_or_warn
            return open_in_default_app_or_warn(path)
        elif action == "find_pex":
            self._find_in_partition(rel)
        else:
            return False
        return True

    # ------------------------------------------------------------------
    # PAD-494: music modes - a slot's files for the other MUSIC MODES
    # ------------------------------------------------------------------
    def _load_modes(self, staged):
        """The folder's music modes (``.staged_changes.json`` ``sound_modes``:
        ``{"names": [...], "slots": {rel: {"2": file, ...}}}``), its slots
        held to the ones this scan found."""
        raw = staged.get("sound_modes") if isinstance(staged, dict) else None
        raw = raw if isinstance(raw, dict) else {}
        names = raw.get("names")
        self._mode_names = ([str(n) if isinstance(n, str) else "" for n in names][:_MODES_MAX]
                            if isinstance(names, (list, tuple)) else [])
        self._modes = {}
        slots = raw.get("slots")
        for rel, files in (slots.items() if isinstance(slots, dict) else ()):
            if rel not in self._by_rel or not isinstance(files, dict):
                continue
            keep = {}
            for m, f in files.items():
                try:
                    m = int(m)
                except (TypeError, ValueError):
                    continue
                if 2 <= m <= _MODES_MAX and isinstance(f, str) and f.strip():
                    keep[m] = f
            if keep:
                self._modes[rel] = keep
        # each mode file's own loudness; a record without any is from before
        # they had one (its slots' offsets are carried over once levels load)
        self._mode_levels = {}
        levels = raw.get("levels")
        self._modes_legacy = bool(self._modes) and not isinstance(levels, dict)
        for rel, v in (levels.items() if isinstance(levels, dict) else ()):
            if rel not in self._modes or not isinstance(v, dict):
                continue
            keep = {}
            for m, db in v.items():
                try:
                    m, db = int(m), int(round(float(db)))
                except (TypeError, ValueError):
                    continue
                if m in self._modes[rel] and db:
                    keep[m] = max(min(db, 12), -12)
            if keep:
                self._mode_levels[rel] = keep
        self._turns = {}
        turns = raw.get("turns")
        for rel, files in (turns.items() if isinstance(turns, dict) else ()):
            if rel not in self._by_rel or not isinstance(files, (list, tuple)):
                continue
            keep = [f for f in files if isinstance(f, str) and f.strip()][:_TURNS_MAX - 1]
            if keep:
                self._turns[rel] = keep
        rnd = raw.get("random")
        self._random = {rel for rel in (rnd if isinstance(rnd, list) else ())
                        if isinstance(rel, str) and rel in self._turns}
        self._turn_levels = {}
        tl = raw.get("turn_levels")
        for rel, v in (tl.items() if isinstance(tl, dict) else ()):
            if rel not in self._turns or not isinstance(v, dict):
                continue
            keep = {}
            for k, db in v.items():
                try:
                    k, db = int(k), int(round(float(db)))
                except (TypeError, ValueError):
                    continue
                if 2 <= k <= len(self._turns[rel]) + 1 and db:
                    keep[k] = max(min(db, 12), -12)
            if keep:
                self._turn_levels[rel] = keep
        self._mode_turns, self._mode_random, self._mode_turn_levels = {}, {}, {}
        mt = raw.get("mode_turns")
        for rel, by in (mt.items() if isinstance(mt, dict) else ()):
            for m, files in (by.items() if isinstance(by, dict) else ()):
                try:
                    m = int(m)
                except (TypeError, ValueError):
                    continue
                keep = [f for f in (files if isinstance(files, (list, tuple)) else ())
                        if isinstance(f, str) and f.strip()][:_TURNS_MAX - 1]
                if keep and m in (self._modes.get(rel) or {}):
                    self._mode_turns.setdefault(rel, {})[m] = keep
        mr = raw.get("mode_random")
        for rel, ms in (mr.items() if isinstance(mr, dict) else ()):
            keep = set()
            for m in (ms if isinstance(ms, (list, tuple)) else ()):
                try:
                    if int(m) in (self._mode_turns.get(rel) or {}):
                        keep.add(int(m))
                except (TypeError, ValueError):
                    continue
            if keep:
                self._mode_random[rel] = keep
        ml = raw.get("mode_turn_levels")
        for rel, by in (ml.items() if isinstance(ml, dict) else ()):
            for m, v in (by.items() if isinstance(by, dict) else ()):
                try:
                    m = int(m)
                except (TypeError, ValueError):
                    continue
                files = (self._mode_turns.get(rel) or {}).get(m)
                for k, db in (v.items() if files and isinstance(v, dict) else ()):
                    try:
                        k, db = int(k), int(round(float(db)))
                    except (TypeError, ValueError):
                        continue
                    if 2 <= k <= len(files) + 1 and db:
                        self._mode_turn_levels.setdefault(rel, {}).setdefault(m, {})[k] = \
                            max(min(db, 12), -12)
        # PAD-1774: each mode file's own EQ
        from ...core import audio_eq
        self._mode_eqs = {}
        eqs = raw.get("eqs")
        for rel, by in (eqs.items() if isinstance(eqs, dict) else ()):
            if rel not in self._by_rel or not isinstance(by, dict):
                continue
            keep = {str(k): audio_eq.compact(v) for k, v in by.items()
                    if isinstance(v, dict) and audio_eq.compact(v)}
            if keep:
                self._mode_eqs[rel] = keep
        attract = raw.get("attract")
        self._attract = ([f for f in attract if isinstance(f, str) and f.strip()][:_ATTRACT_MAX]
                         if isinstance(attract, (list, tuple)) else [])
        from ...plugins.stern.sound_modes import clean_gap, clean_shots
        self._attract_gap = clean_gap(raw.get("attract_gap")) if self._attract else 0
        from ...plugins.stern.sound_modes import clean_attract_eqs
        self._attract_eqs = clean_attract_eqs(raw.get("attract_eqs"), len(self._attract))   # PAD-1781
        self._shots = clean_shots(raw.get("shots"))           # PAD-945
        self._shot_choices = None
        # PAD-685: the jukebox
        from ...plugins.stern import jukebox as _JB
        box = _JB.clean(staged.get(_JB.STAGED_KEY) if isinstance(staged, dict) else None)
        self._juke = [dict({"audio": g.audio, "video": g.video, "weight": g.weight, "pool": g.pool},
                           **({"eq": dict(g.eq)} if g.eq else {})) for g in box.songs]   # PAD-1781: its own EQ

    def _modes_json(self):
        names = list(self._mode_names)
        while names and not str(names[-1] or "").strip():
            names.pop()
        slots = {rel: {str(m): f for m, f in sorted(v.items())}
                 for rel, v in sorted(self._modes.items()) if v}
        turns = {rel: list(v) for rel, v in sorted(self._turns.items()) if v}
        if not slots and not names and not turns and not self._attract and not self._shots:
            return None
        levels = {}
        for rel, v in sorted(self._mode_levels.items()):
            keep = {str(m): int(db) for m, db in sorted(v.items())
                    if db and m in (self._modes.get(rel) or {})}
            if keep:
                levels[rel] = keep
        out = {"names": names, "slots": slots, "levels": levels}
        if turns:
            out["turns"] = turns
            rnd = sorted(rel for rel in self._random if rel in turns)
            if rnd:
                out["random"] = rnd
            tl = {rel: {str(k): int(db) for k, db in sorted(v.items()) if db}
                  for rel, v in sorted(self._turn_levels.items()) if rel in turns}
            tl = {rel: v for rel, v in tl.items() if v}
            if tl:
                out["turn_levels"] = tl
        mt = {rel: {str(m): list(f) for m, f in sorted(by.items())
                    if f and m in (self._modes.get(rel) or {})}
              for rel, by in sorted(self._mode_turns.items())}
        mt = {rel: by for rel, by in mt.items() if by}
        if mt:
            out["mode_turns"] = mt
            mr = {rel: sorted(str(m) for m in ms if str(m) in mt.get(rel, {}))
                  for rel, ms in sorted(self._mode_random.items())}
            mr = {rel: ms for rel, ms in mr.items() if ms}
            if mr:
                out["mode_random"] = mr
            ml = {rel: {str(m): {str(k): int(db) for k, db in sorted(v.items()) if db}
                        for m, v in sorted(by.items()) if str(m) in mt.get(rel, {})}
                  for rel, by in sorted(self._mode_turn_levels.items())}
            ml = {rel: {m: v for m, v in by.items() if v} for rel, by in ml.items()}
            ml = {rel: by for rel, by in ml.items() if by}
            if ml:
                out["mode_turn_levels"] = ml
        if self._attract:
            out["attract"] = list(self._attract)
            if self._attract_gap:
                out["attract_gap"] = int(self._attract_gap)
            aq = {str(k): dict(v) for k, v in sorted(self._attract_eqs.items())
                  if v and 1 <= k <= len(self._attract)}
            if aq:
                out["attract_eqs"] = aq                  # PAD-1781
        if self._shots:
            out["shots"] = [dict(r) for r in self._shots]
        eqs = {}
        for rel, by in sorted(self._mode_eqs.items()):   # PAD-1774: of files it still has
            keep = {k: dict(v) for k, v in sorted(by.items())
                    if v and self._key_file(rel, k)}
            if keep:
                eqs[rel] = keep
        if eqs:
            out["eqs"] = eqs
        return out

    # -- PAD-1774: a mode file's own EQ ------------------------------------
    @staticmethod
    def _eq_key(m):
        """The key pane mode *m*'s file keeps its EQ under: "2" for music mode 2's file, "t3" for
        file 3 in turn, "m2t3" for mode 2's own file 3 in turn (as the mod routes carry it)."""
        if m > _MODE_TURN_BASE:
            return "m%dt%d" % divmod(m - _MODE_TURN_BASE, 20)
        if m > _TURN_BASE:
            return "t%d" % (m - _TURN_BASE)
        return str(int(m))

    def _key_file(self, rel, key):
        """The file of slot *rel* an EQ key names, or None."""
        hit = re.match(r"^m(\d+)t(\d+)$", key)
        if hit:
            files = (self._mode_turns.get(rel) or {}).get(int(hit.group(1))) or []
            k = int(hit.group(2))
            return files[k - 2] if 2 <= k <= len(files) + 1 else None
        if key.startswith("t") and key[1:].isdigit():
            files = self._turns.get(rel) or []
            k = int(key[1:])
            return files[k - 2] if 2 <= k <= len(files) + 1 else None
        if key.isdigit():
            return (self._modes.get(rel) or {}).get(int(key))
        return None

    def _mode_file(self, rel, m):
        """Pane mode *m*'s file for slot *rel*, or None."""
        return self._key_file(rel, self._eq_key(m))

    def _mode_eq(self, rel, m):
        return dict((self._mode_eqs.get(rel) or {}).get(self._eq_key(m)) or {})

    def _mode_eq_shift(self, rel, prefix, k):
        """File *k* of the files in turn keyed *prefix* ("t" or "m2t") is gone: the EQs of
        the files after it move up one, as their loudness does."""
        by = self._mode_eqs.get(rel)
        if not by:
            return
        out = {}
        for key, eq in by.items():
            if key.startswith(prefix) and key[len(prefix):].isdigit():
                j = int(key[len(prefix):])
                if j == k:
                    continue
                key = "%s%d" % (prefix, j - 1 if j > k else j)
            out[key] = eq
        if out:
            self._mode_eqs[rel] = out
        else:
            self._mode_eqs.pop(rel, None)

    def _mode_eq_drop(self, rel, pred):
        by = {k: v for k, v in (self._mode_eqs.get(rel) or {}).items() if not pred(k)}
        if by:
            self._mode_eqs[rel] = by
        else:
            self._mode_eqs.pop(rel, None)

    def _mode_label_of(self, m, f):
        """The Replacement pane's label for pane mode *m*'s file *f*."""
        if m > _MODE_TURN_BASE:
            mm, k = divmod(m - _MODE_TURN_BASE, 20)
            return "%s, sound %d in turn: %s" % (self._mode_label(mm), k, os.path.basename(f))
        if m > _TURN_BASE:
            return "Sound %d in turn: %s" % (m - _TURN_BASE, os.path.basename(f))
        return "%s: %s" % (self._mode_label(m), os.path.basename(f))

    def _mode_pane_load(self, rel, m, autoplay=True):
        """Pane mode *m*'s file of slot *rel* into the Replacement pane, at its own loudness and
        with its own EQ; the loudness box and EQ button are then that file's."""
        f = self._mode_file(rel, m)
        if not f:
            return False
        if rel != self._current_rel:
            self._load_track(rel)
        self._pane_load("rep", f, autoplay=autoplay, gain_db=self._mode_level(rel, m),
                        label=self._mode_label_of(m, f), eq=self._mode_eq(rel, m))
        self._rep_mode = (rel, m)
        self._level_sync()
        return True

    def _mode_level(self, rel, m):
        """Mode *m*'s file's own loudness offset for slot *rel*, in dB (PAD-638: *m* past
        :data:`_TURN_BASE` is file m - _TURN_BASE in turn)."""
        if m > _MODE_TURN_BASE:
            mm, k = divmod(m - _MODE_TURN_BASE, 20)
            return int(((self._mode_turn_levels.get(rel) or {}).get(mm) or {}).get(k, 0) or 0)
        if m > _TURN_BASE:
            return int((self._turn_levels.get(rel) or {}).get(m - _TURN_BASE, 0) or 0)
        return int((self._mode_levels.get(rel) or {}).get(m, 0) or 0)

    def _set_mode_level(self, rel, m, db, typed=None, save=True):
        """Mode *m*'s file's loudness for slot *rel*: its own, never the
        slot's (the slot's offset is its own replacement's). PAD-638: or file k in turn's,
        *m* = :data:`_TURN_BASE` + k. PAD-1916: *save* False leaves the sidecar to the caller."""
        turn = m > _TURN_BASE
        if m > _MODE_TURN_BASE:
            mm, k = divmod(m - _MODE_TURN_BASE, 20)
            if not 2 <= k <= len((self._mode_turns.get(rel) or {}).get(mm) or []) + 1:
                return False
            lv = self._mode_turn_levels.setdefault(rel, {}).setdefault(mm, {})
            if db:
                lv[k] = db
            else:
                lv.pop(k, None)
                if not lv:
                    self._mode_turn_levels[rel].pop(mm, None)
                if not self._mode_turn_levels[rel]:
                    self._mode_turn_levels.pop(rel, None)
            if rel == self._selected_rel() and self._pane_mode(rel) == m:
                self.set(level=(str(typed).strip() if typed is not None else "") or str(db))
            i = self._row_index.get(rel)
            if i is not None:
                self.patch_item("rows", i, tn_tip=self._turns_words(rel))
            if self._pane_mode(rel) == m:
                self._level_preview_soon(rel)
            if save:
                self._save_staged_changes()
            return True
        elif turn:
            if not 2 <= m - _TURN_BASE <= len(self._turns.get(rel) or []) + 1:
                return False
            store, key = self._turn_levels, m - _TURN_BASE
        else:
            if m not in (self._modes.get(rel) or {}):
                return False
            store, key = self._mode_levels, m
        lv = store.setdefault(rel, {})
        if db:
            lv[key] = db
        else:
            lv.pop(key, None)
            if not lv:
                store.pop(rel, None)
        if rel == self._selected_rel() and self._pane_mode(rel) == m:
            self.set(level=(str(typed).strip() if typed is not None else "") or str(db))
        i = self._row_index.get(rel)
        if i is not None:
            if turn:
                self.patch_item("rows", i, tn_tip=self._turns_words(rel))
            else:
                self.patch_item("rows", i, md_tip=self._modes_words(rel))
        if self._pane_mode(rel) == m:
            self._level_preview_soon(rel)
        if save:
            self._save_staged_changes()
        return True

    @staticmethod
    def _db_words(db):
        return "%+d dB" % db if db else "0 dB"

    def _mode_name(self, m):
        """Mode *m*'s name: the user's, else "Standard" (mode 1) / "Custom A"... (the plugin
        writes the same defaults into the machine's menu)."""
        n = self._mode_names[m - 1] if 0 < m <= len(self._mode_names) else ""
        return " ".join(str(n or "").split()) or (
            "Standard" if m <= 1 else "Custom %s" % chr(ord("A") + m - 2))

    def _mode_label(self, m):
        """"Mode 2 (Orchestral)"."""
        return "Mode %d (%s)" % (m, self._mode_name(m))

    def _mode_said(self, m):
        """"mode 2 (Orchestral)", mid-sentence (the name as the user wrote it)."""
        return "mode %d (%s)" % (m, self._mode_name(m))

    def _modes_cap(self):
        """The most modes this project's game takes."""
        return max(2, min(_MODES_MAX, int((self._sm_offer or {}).get("max") or _MODES_MAX)))

    def _modes_max(self):
        """How many modes the project has: :data:`_MODES_SHOWN`, or more once the user named or
        added more, or set a file for a higher one."""
        top = max((m for v in self._modes.values() for m in v), default=0)
        return min(self._modes_cap(), max(_MODES_SHOWN, len(self._mode_names), top))

    def _modes_words(self, rel):
        """What the row says of a slot's music modes, or "" for one with none."""
        md = self._modes.get(rel) or {}
        if not md:
            return ""
        own = (os.path.basename(self._assign[rel]) if self._assign.get(rel)
               else "the game's own sound")
        parts = ["%s: %s" % (self._mode_said(1), own)]
        parts += ["%s: %s%s%s" % (self._mode_said(m), os.path.basename(f),
                                  (" at %s" % self._db_words(self._mode_level(rel, m))
                                   if self._mode_level(rel, m) else ""),
                                  " with EQ" if self._mode_eq(rel, m) else "")
                  for m, f in sorted(md.items())]
        picks = (self._sm_offer or {}).get("picks")
        if picks:                   # parity: each maker names its own MUSIC MODE row
            return "Music modes - %s picks which plays: %s." % (picks, "; ".join(parts))
        return ("Music modes - the machine's MUSIC MODE setting picks which "
                "plays: " + "; ".join(parts) + "." + self._modes_unticked())

    def _modes_unticked(self):
        """PAD-1393 round 3: MUSIC MODE starts unticked on the Service menu tab; said while it is."""
        from ...plugins.stern import service_menu as _SvM
        try:
            if self._scan_dir and "music_mode" not in _SvM.on_keys(self._scan_dir):
                return (" MUSIC MODE is not on the card yet: tick Music Mode on the Service menu tab "
                        "to put it there.")
        except Exception:                               # noqa: BLE001 - nothing said then
            pass
        return ""

    def _modes_why(self, rel):
        offer = self._sm_offer or {}
        return offer.get("why") or (offer.get("slots") or {}).get(rel, "")

    def _modes_menu(self, rel):
        """The row menu's "Music modes" entry and its submenu, or None where
        the plugin offers no music modes and the slot has no mode files."""
        md = self._modes.get(rel) or {}
        if self._sm_offer is None and not md:
            return None
        why = self._modes_why(rel)
        sub = []
        if why:
            sub.append({"label": "Why not this sound?", "action": "mode_why"})
        else:
            for m in range(2, self._modes_max() + 1):
                f = md.get(m)
                sub.append({"label": "%s: %s" % (
                    self._mode_label(m),
                    "change %s…" % os.path.basename(f) if f else "choose a sound…"),
                    "action": "mode_pick:%d" % m, "icon": "file"})
        if md:
            sub.append({"sep": True})
            for m, f in sorted(md.items()):
                if not why:
                    sub.append({"label": "Play mode %d's sound (%s)" % (m, os.path.basename(f)),
                                "action": "mode_play:%d" % m, "icon": "play"})
                    sub.append({"label": "Loudness of mode %d's sound (%s)…" % (
                        m, self._db_words(self._mode_level(rel, m))),
                                "action": "mode_level:%d" % m, "icon": "wave"})
                sub.append({"label": "Take off mode %d's sound (%s)" % (m, os.path.basename(f)),
                            "action": "mode_off:%d" % m, "icon": "x"})
                sub.append({"label": reveal_menu_label(os.path.basename(f)),
                            "action": "mode_show:%d" % m, "icon": "folder"})
        if not why:
            sub.append({"sep": True})
            if self._modes_max() < self._modes_cap():
                sub.append({"label": "Add a music mode…", "action": "mode_add", "icon": "plus"})
            sub.append({"label": "Name the music modes…", "action": "mode_names", "icon": "edit"})
        return {"label": "Music modes" + (" (%d)" % len(md) if md else ""),
                "icon": "music", "submenu": sub}

    def _modes_changed(self, rel):
        self._save_staged_changes()
        self._sel = [rel]
        self._refresh_list()

    def _mode_action(self, action, rel):
        kind, _c, arg = action.partition(":")
        try:
            m = int(arg) if arg else 0
        except ValueError:
            return False
        md = self._modes.get(rel) or {}
        if kind == "mode_why":
            why = self._modes_why(rel)
            if why:
                compat.messagebox.showinfo("Music modes", why)
            return bool(why)
        if kind == "mode_names":
            return self._name_modes()
        if kind == "mode_add":
            return self._add_mode()
        if not 2 <= m <= _MODES_MAX:
            return False
        if kind == "mode_pick":
            if self._modes_why(rel):
                return False
            # PAD-1084: pick several and the first (by name) is the mode's, the rest play in
            # turn with it (at random, or one after another: the Play in turn menu's choice)
            turns_ok = not self._turns_why(rel)
            paths = self._ask_audio_files(
                ("Choose the sound %s plays in music %s (pick several and the first is its "
                 "sound, the others play in turn with it)" if turns_ok else
                 "Choose the sound %s plays in music %s") % (rel, self._mode_said(m)))
            if not paths:
                return False
            path = paths[0]
            self._modes.setdefault(rel, {})[m] = path
            self.log("Replace Audio: %s ← %s, for music %s."
                     % (rel, os.path.basename(path), self._mode_said(m)), "info")
            if len(paths) > 1:
                if turns_ok:
                    files = self._mode_turns.setdefault(rel, {}).setdefault(m, [])
                    self._add_in_turn(rel, files, paths[1:], " in %s" % self._mode_said(m))
                    if not files:
                        self._mode_turns[rel].pop(m, None)
                        if not self._mode_turns[rel]:
                            self._mode_turns.pop(rel, None)
                else:
                    self.log("Replace Audio: %s cannot play sounds in turn, so %d of the files "
                             "picked were left out: %s" % (
                                 rel, len(paths) - 1,
                                 ", ".join(os.path.basename(p) for p in paths[1:])), "warning")
            self._modes_changed(rel)
            return True
        f = md.get(m)
        if not f:
            return False
        if kind == "mode_show":                     # PAD-2430
            return reveal_picked(self.ctx, md.get(m))
        if kind == "mode_play":
            # the loudness box and the EQ (PAD-1774) are this file's own while it is in the pane
            return self._mode_pane_load(rel, m)
        if kind == "mode_level":
            text = compat.simpledialog.askstring(
                "Loudness of mode %d's sound" % m,
                "How loud mode %d's sound (%s) plays, in dB from -12 to +12. 0 matches the "
                "sound it stands in for. It is this file's own: the loudness set on %s itself "
                "is that sound's, not this one's." % (m, os.path.basename(f), os.path.basename(rel)),
                initialvalue=str(self._mode_level(rel, m)))
            if text is None:
                return False
            db = self._level_value(text)
            if db is None:
                return False
            self.log("Replace Audio: %s's sound for music %s plays at %s." % (
                rel, self._mode_said(m), self._db_words(db)), "info")
            return self._set_mode_level(rel, m, db)
        if kind == "mode_off":
            md.pop(m, None)
            # PAD-1774: its EQ, and its own files in turn's, go with it
            self._mode_eq_drop(rel, lambda key, m=m: key == str(m) or key.startswith("m%dt" % m))
            if not md:
                self._modes.pop(rel, None)
            # PAD-638: its own files in turn go with it
            for store in (self._mode_turns, self._mode_turn_levels):
                (store.get(rel) or {}).pop(m, None)
                if not store.get(rel, True):
                    store.pop(rel, None)
            (self._mode_random.get(rel) or set()).discard(m)
            if not self._mode_random.get(rel, True):
                self._mode_random.pop(rel, None)
            (self._mode_levels.get(rel) or {}).pop(m, None)
            if not self._mode_levels.get(rel, True):
                self._mode_levels.pop(rel, None)
            if self._pane_mode(rel) == m:
                self._load_rep_pane(rel)
            self.log("Replace Audio: %s no longer has a sound for music %s."
                     % (rel, self._mode_said(m)), "info")
            self._modes_changed(rel)
            return True
        return False

    # ------------------------------------------------------------------
    # PAD-565: sounds in turn - a slot's files the game plays one after another
    # ------------------------------------------------------------------
    def _turns_why(self, rel):
        offer = self._sm_offer or {}
        return offer.get("turns_why") or (offer.get("turn_slots") or {}).get(rel, "")

    def _turns_words(self, rel):
        """What the row says of a slot's files in turn, or "" for one with none."""
        tn = self._turns.get(rel) or []
        mtn = self._mode_turns.get(rel) or {}
        if not tn and not mtn:
            return ""
        own = (os.path.basename(self._assign[rel]) if self._assign.get(rel)
               else "the game's own sound")
        out = []
        if tn:
            names = [own] + [os.path.basename(f) + (
                " at %s" % self._db_words(self._mode_level(rel, _TURN_BASE + k))
                if self._mode_level(rel, _TURN_BASE + k) else "") + (
                " with EQ" if self._mode_eq(rel, _TURN_BASE + k) else "") for k, f in enumerate(tn, 2)]
            out.append(self._turn_words(rel in self._random, names))
        # PAD-638: each music mode's own
        for m, files in sorted(mtn.items()):
            mf = os.path.basename((self._modes.get(rel) or {}).get(m, ""))
            names = [mf] + [os.path.basename(f) + (
                " at %s" % self._db_words(self._mode_level(rel, self._mturn(m, k)))
                if self._mode_level(rel, self._mturn(m, k)) else "") + (
                " with EQ" if self._mode_eq(rel, self._mturn(m, k)) else "")
                for k, f in enumerate(files, 2)]
            out.append("In %s: %s" % (self._mode_said(m), self._turn_words(
                m in (self._mode_random.get(rel) or ()), names)[0].lower()
                + self._turn_words(m in (self._mode_random.get(rel) or ()), names)[1:]))
        return " ".join(out)

    @staticmethod
    def _turn_words(random, names):
        listed = "; ".join("%d. %s" % (k, n) for k, n in enumerate(names, 1)) + "."
        if random:
            return ("Each time the game plays this sound it plays one of these at random, and none "
                    "of them again in the same game until all have played: " + listed)
        return ("Each time the game plays this sound it plays the next of these, then starts "
                "again: " + listed)

    def _add_in_turn(self, rel, files, paths, where=""):
        """PAD-1084: *paths* onto *files* (a slot's, or one music mode's, files in turn) as far
        as :data:`_TURNS_MAX` goes, the one they play with counted; the rest are logged as left
        out. Returns how many went on."""
        room = max(0, _TURNS_MAX - 1 - len(files))
        took = [p for p in paths if p not in files][:room]
        left = [p for p in paths if p not in files and p not in took]
        files.extend(took)
        for p in took:
            self.log("Replace Audio: %s plays %s in turn%s (sound %d of %d)." % (
                rel, os.path.basename(p), where, files.index(p) + 2, len(files) + 1), "info")
        if left:
            self.log("Replace Audio: a sound plays at most %d files in turn, its own one "
                     "included, so %d were left out: %s" % (
                         _TURNS_MAX, len(left), ", ".join(os.path.basename(p) for p in left)),
                     "warning")
        return len(took)

    def _turn_dbs(self, rel):
        """PAD-1084: the loudness of each file "Loudness of all" sets for a slot's own part: its
        replacement (when it has one: the game's own sound has no offset) and each file in turn."""
        own = [self._level.get(rel, 0)] if self._assign.get(rel) else []
        return own + [self._mode_level(rel, _TURN_BASE + k)
                      for k in range(2, len(self._turns.get(rel) or []) + 2)]

    def _mturn_dbs(self, rel, m):
        """PAD-1084: the same for music mode *m*'s part: its file and each file in turn with it."""
        return [self._mode_level(rel, m)] + [
            self._mode_level(rel, self._mturn(m, k))
            for k in range(2, len((self._mode_turns.get(rel) or {}).get(m) or []) + 2)]

    def _level_all_words(self, dbs):
        """PAD-1084: the "Loudness of all" entry's value: the one they share, or "mixed"."""
        return self._db_words(dbs[0]) if len(set(dbs)) == 1 else "mixed"

    def _ask_level_all(self, title, what, dbs):
        """PAD-1084: one dB for several files (blank = 0), or None when cancelled / not a number."""
        text = compat.simpledialog.askstring(
            title, "How loud %s play, in dB from -12 to +12. 0 matches the sound they stand in "
            "for. Each one can still be set on its own afterwards." % what,
            initialvalue=str(dbs[0]) if len(set(dbs)) == 1 else "")
        if text is None:
            return None
        return self._level_value(text)

    def _set_own_level(self, rel, db):
        """The slot's own replacement's loudness (the box's own value, no file in turn in it)."""
        if db:
            self._level[rel] = db
        else:
            self._level.pop(rel, None)
        i = self._row_index.get(rel)
        if i is not None:
            self.patch_item("rows", i, lvl=self._level_disp(rel))

    @staticmethod
    def _mturn(m, k):
        """PAD-638: the pane's pseudo mode for music mode *m*'s own file *k* in turn."""
        return _MODE_TURN_BASE + int(m) * 20 + int(k)

    def _turns_menu(self, rel):
        """The row menu's "Play in turn" entry and its submenu, or None where the plugin offers
        no sounds in turn and the slot has none."""
        tn = self._turns.get(rel) or []
        offer = self._sm_offer or {}
        if "turns_why" not in offer and not tn:
            return None
        why = self._turns_why(rel)
        sub = []
        if why:
            sub.append({"label": "Why not this sound?", "action": "turn_why"})
        elif len(tn) + 1 < _TURNS_MAX:
            sub.append({"label": "Add sounds to play in turn…", "action": "turn_add",
                        "icon": "plus"})
        if tn:
            # PAD-638: one after another, or at random (a jukebox)
            rnd = rel in self._random
            sub += [{"sep": True},
                    {"label": "One after another", "action": "turn_order:0",
                     "checked": not rnd, "radio": True},
                    {"label": "At random", "action": "turn_order:1",
                     "checked": rnd, "radio": True}]
            dbs = self._turn_dbs(rel)
            if not why and len(dbs) > 1:            # PAD-1084: one loudness for them all
                sub.append({"label": "Loudness of all %d sounds (%s)…" % (
                    len(dbs), self._level_all_words(dbs)), "action": "turn_level_all",
                    "icon": "wave"})
            sub.append({"sep": True})
            for k, f in enumerate(tn, 2):
                if not why:
                    sub.append({"label": "Play sound %d (%s)" % (k, os.path.basename(f)),
                                "action": "turn_play:%d" % k, "icon": "play"})
                    sub.append({"label": "Loudness of sound %d (%s)…" % (
                        k, self._db_words(self._mode_level(rel, _TURN_BASE + k))),
                                "action": "turn_level:%d" % k, "icon": "wave"})
                sub.append({"label": "Take off sound %d (%s)" % (k, os.path.basename(f)),
                            "action": "turn_off:%d" % k, "icon": "x"})
                sub.append({"label": reveal_menu_label(os.path.basename(f)),
                            "action": "turn_show:%d" % k, "icon": "folder"})
        # PAD-638: a slot with music mode files: each mode's file can have files in turn of its own
        md = self._modes.get(rel) or {}
        if md and not why:
            sub = [{"header": "Its own sound"}] + sub
            for m, mf in sorted(md.items()):
                files = (self._mode_turns.get(rel) or {}).get(m) or []
                sub += [{"sep": True},
                        {"header": "%s: %s" % (self._mode_label(m), os.path.basename(mf))}]
                if len(files) + 1 < _TURNS_MAX:
                    sub.append({"label": "Add sounds to play in turn…",
                                "action": "mturn_add:%d" % m, "icon": "plus"})
                if files:
                    rnd = m in (self._mode_random.get(rel) or ())
                    dbs = self._mturn_dbs(rel, m)
                    sub += [{"label": "One after another", "action": "mturn_order:%d:0" % m,
                             "checked": not rnd, "radio": True},
                            {"label": "At random", "action": "mturn_order:%d:1" % m,
                             "checked": rnd, "radio": True},
                            {"label": "Loudness of all %d sounds (%s)…" % (
                                len(dbs), self._level_all_words(dbs)),
                             "action": "mturn_level_all:%d" % m, "icon": "wave"}]
                for k, f in enumerate(files, 2):
                    # (the part's header names the mode)
                    sub += [{"label": "Play sound %d (%s)" % (k, os.path.basename(f)),
                             "action": "mturn_play:%d:%d" % (m, k), "icon": "play"},
                            {"label": "Loudness of sound %d (%s)…" % (
                                k, self._db_words(self._mode_level(rel, self._mturn(m, k)))),
                             "action": "mturn_level:%d:%d" % (m, k), "icon": "wave"},
                            {"label": "Take off sound %d (%s)" % (k, os.path.basename(f)),
                             "action": "mturn_off:%d:%d" % (m, k), "icon": "x"},
                            {"label": reveal_menu_label(os.path.basename(f)),
                             "action": "mturn_show:%d:%d" % (m, k), "icon": "folder"}]
        return {"label": ("Play at random" if tn and rel in self._random else "Play in turn")
                + (" (%d sounds)" % (len(tn) + 1) if tn else ""),
                "icon": "shuffle", "submenu": sub}

    def _mode_turn_action(self, action, rel):
        """PAD-638: music mode m's own files in turn (``mturn_<what>:<m>[:<k>]``)."""
        kind, _c, arg = action.partition(":")
        try:
            nums = [int(x) for x in arg.split(":")] if arg else []
        except ValueError:
            return False
        if not nums or nums[0] not in (self._modes.get(rel) or {}) or self._turns_why(rel):
            return False
        m, k = nums[0], (nums[1] if len(nums) > 1 else 0)
        files = (self._mode_turns.get(rel) or {}).get(m) or []
        if kind == "mturn_show":                    # PAD-2430
            return 2 <= k < len(files) + 2 and reveal_picked(self.ctx, files[k - 2])
        if kind == "mturn_add":
            if len(files) + 1 >= _TURNS_MAX:
                return False
            # PAD-1084: as many as the picker is given at once
            paths = self._ask_audio_files(
                "Choose sounds %s plays in turn with its own in %s (pick one or several)"
                % (rel, self._mode_said(m)))
            if not paths:
                return False
            files = self._mode_turns.setdefault(rel, {}).setdefault(m, [])
            if not self._add_in_turn(rel, files, paths, " in %s" % self._mode_said(m)):
                if not files:
                    self._mode_turns[rel].pop(m, None)
                    if not self._mode_turns[rel]:
                        self._mode_turns.pop(rel, None)
                return False
            self._modes_changed(rel)
            return True
        if kind == "mturn_level_all":
            if not files:
                return False
            dbs = self._mturn_dbs(rel, m)
            db = self._ask_level_all(
                "Loudness of %s's sounds" % self._mode_said(m),
                "all %d sounds in %s (%s and the %d in turn with it)" % (
                    len(dbs), self._mode_said(m),
                    os.path.basename(self._modes[rel][m]), len(files)), dbs)
            if db is None:
                return False
            self._set_mode_level(rel, m, db)
            for j in range(2, len(files) + 2):
                self._set_mode_level(rel, self._mturn(m, j), db)
            self.log("Replace Audio: all %d of %s's sounds in %s play at %s." % (
                len(dbs), rel, self._mode_said(m), self._db_words(db)), "info")
            self._level_sync()
            self._modes_changed(rel)
            return True
        if kind == "mturn_order":
            if not files or bool(k) == (m in (self._mode_random.get(rel) or ())):
                return False
            if k:
                self._mode_random.setdefault(rel, set()).add(m)
            else:
                self._mode_random.get(rel, set()).discard(m)
                if not self._mode_random.get(rel, True):
                    self._mode_random.pop(rel, None)
            self.log("Replace Audio: %s plays its %d sounds in %s %s." % (
                rel, len(files) + 1, self._mode_said(m),
                "at random" if k else "one after another"), "info")
            self._modes_changed(rel)
            return True
        if not 2 <= k <= len(files) + 1:
            return False
        f = files[k - 2]
        if kind == "mturn_play":
            return self._mode_pane_load(rel, self._mturn(m, k))
        if kind == "mturn_level":
            text = compat.simpledialog.askstring(
                "Loudness of %s sound %d" % (self._mode_said(m), k),
                "How loud sound %d (%s) plays in %s, in dB from -12 to +12. 0 matches the sound "
                "it stands in for. It is this file's own." % (k, os.path.basename(f),
                                                              self._mode_said(m)),
                initialvalue=str(self._mode_level(rel, self._mturn(m, k))))
            if text is None:
                return False
            db = self._level_value(text)
            if db is None:
                return False
            self.log("Replace Audio: %s's sound %d in %s (%s) plays at %s." % (
                rel, k, self._mode_said(m), os.path.basename(f), self._db_words(db)), "info")
            return self._set_mode_level(rel, self._mturn(m, k), db)
        if kind == "mturn_off":
            del files[k - 2]
            self._mode_eq_shift(rel, "m%dt" % m, k)          # PAD-1774
            lv = (self._mode_turn_levels.get(rel) or {}).get(m) or {}
            moved = {(j - 1 if j > k else j): db for j, db in lv.items() if j != k}
            if moved:
                self._mode_turn_levels.setdefault(rel, {})[m] = moved
            else:
                (self._mode_turn_levels.get(rel) or {}).pop(m, None)
                if not self._mode_turn_levels.get(rel, True):
                    self._mode_turn_levels.pop(rel, None)
            if self._pane_mode(rel) and self._pane_mode(rel) > _MODE_TURN_BASE:
                self._load_rep_pane(rel)
            if not files:
                self._mode_turns[rel].pop(m, None)
                if not self._mode_turns[rel]:
                    self._mode_turns.pop(rel, None)
                (self._mode_random.get(rel) or set()).discard(m)
                if not self._mode_random.get(rel, True):
                    self._mode_random.pop(rel, None)
            self.log("Replace Audio: %s no longer plays %s in turn in %s."
                     % (rel, os.path.basename(f), self._mode_said(m)), "info")
            self._modes_changed(rel)
            return True
        return False

    def _turn_action(self, action, rel):
        kind, _c, arg = action.partition(":")
        try:
            k = int(arg) if arg else 0
        except ValueError:
            return False
        tn = self._turns.get(rel) or []
        if kind == "turn_why":
            why = self._turns_why(rel)
            if why:
                compat.messagebox.showinfo("Play in turn", why)
            return bool(why)
        if kind == "turn_show":                     # PAD-2430
            return 2 <= k < len(tn) + 2 and reveal_picked(self.ctx, tn[k - 2])
        if kind == "turn_add":
            if self._turns_why(rel) or len(tn) + 1 >= _TURNS_MAX:
                return False
            # PAD-1084: as many as the picker is given at once
            paths = self._ask_audio_files(
                "Choose sounds %s plays in turn with its own (pick one or several)" % rel)
            if not paths:
                return False
            files = self._turns.setdefault(rel, [])
            if not self._add_in_turn(rel, files, paths):
                if not files:
                    self._turns.pop(rel, None)
                return False
            self._modes_changed(rel)
            return True
        if kind == "turn_level_all":
            dbs = self._turn_dbs(rel)
            if self._turns_why(rel) or len(dbs) < 2:
                return False
            own = bool(self._assign.get(rel))
            db = self._ask_level_all(
                "Loudness of the sounds in turn",
                "all %d sounds %s plays in turn%s" % (
                    len(dbs), os.path.basename(rel),
                    " (its replacement %s and the %d with it)" % (
                        os.path.basename(self._assign[rel]), len(tn)) if own else ""), dbs)
            if db is None:
                return False
            if own:
                self._set_own_level(rel, db)
            for j in range(2, len(tn) + 2):
                self._set_mode_level(rel, _TURN_BASE + j, db)
            self.log("Replace Audio: all %d of %s's sounds in turn play at %s." % (
                len(dbs), rel, self._db_words(db)), "info")
            self._level_sync()
            if self._current_rel == rel:
                self._level_preview_soon(rel)
            self._modes_changed(rel)
            return True
        if kind == "turn_order":
            if not tn or bool(k) == (rel in self._random):
                return False
            if k:
                self._random.add(rel)
            else:
                self._random.discard(rel)
            self.log("Replace Audio: %s plays its %d sounds %s." % (
                rel, len(tn) + 1, "at random" if k else "one after another"), "info")
            self._modes_changed(rel)
            return True
        if not 2 <= k <= len(tn) + 1:
            return False
        f = tn[k - 2]
        if kind == "turn_play":
            if rel != self._current_rel:
                self._load_track(rel)
            # PAD-638: the loudness box is this file's own while it is in the pane (PAD-1774: its EQ too)
            return self._mode_pane_load(rel, _TURN_BASE + k)
        if kind == "turn_level":
            text = compat.simpledialog.askstring(
                "Loudness of sound %d" % k,
                "How loud sound %d (%s) plays, in dB from -12 to +12. 0 matches the sound it "
                "stands in for. It is this file's own: the loudness set on %s itself is that "
                "sound's, not this one's." % (k, os.path.basename(f), os.path.basename(rel)),
                initialvalue=str(self._mode_level(rel, _TURN_BASE + k)))
            if text is None:
                return False
            db = self._level_value(text)
            if db is None:
                return False
            self.log("Replace Audio: %s's sound %d (%s) plays at %s." % (
                rel, k, os.path.basename(f), self._db_words(db)), "info")
            return self._set_mode_level(rel, _TURN_BASE + k, db)
        if kind == "turn_off":
            del tn[k - 2]
            self._mode_eq_shift(rel, "t", k)                 # PAD-1774
            # PAD-638: the files after it move up one, their loudness with them
            lv = self._turn_levels.get(rel) or {}
            moved = {(j - 1 if j > k else j): db for j, db in lv.items() if j != k}
            if moved:
                self._turn_levels[rel] = moved
            else:
                self._turn_levels.pop(rel, None)
            if self._pane_mode(rel) and self._pane_mode(rel) > _TURN_BASE:
                self._load_rep_pane(rel)
            if not tn:
                self._turns.pop(rel, None)
                self._random.discard(rel)
            self.log("Replace Audio: %s no longer plays %s in turn."
                     % (rel, os.path.basename(f)), "info")
            self._modes_changed(rel)
            return True
        return False

    # ------------------------------------------------------------------
    # PAD-641: the sounds the flipper buttons play in attract
    # ------------------------------------------------------------------
    def _attract_why(self):
        return str((self._sm_offer or {}).get("attract_why") or "")

    def _attract_state(self):
        """The page's Attract flipper sounds button: ``{"files": [name, ...], "paths", "why", "max",
        "tip"}``, or None where the plugin offers no such thing and the project has none."""
        if "attract_why" not in (self._sm_offer or {}) and not self._attract:
            return None
        names = [os.path.basename(f) for f in self._attract]
        tip = [_ATTRACT_TIP]
        if names:
            tip.append("In turn: " + "; ".join("%d. %s" % (k, n) for k, n in enumerate(names, 1)) + ".")
        if self._attract_gap:
            tip.append("At most one every %s." % _gap_words(self._attract_gap))
        if self._attract_why():
            tip.append(self._attract_why())
        return {"files": names, "paths": list(self._attract), "why": self._attract_why(), "max": _ATTRACT_MAX, "tip": tip,
                "eqs": [bool(self._attract_eqs.get(k)) for k in range(1, len(self._attract) + 1)],   # PAD-1781
                "gap": int(self._attract_gap),
                "gaps": [{"s": g, "label": "Any time" if not g else "At most one every %s" % _gap_words(g)}
                         for g in sorted(set(_ATTRACT_GAPS) | {int(self._attract_gap)})]}

    @rpc
    def attract_action(self, action):
        """The Attract flipper sounds menu: ``add`` (choose a file), ``play:k`` (file k in the
        Replacement pane), ``off:k`` (take file k off), ``why`` (why this game cannot)."""
        kind, _c, arg = str(action or "").partition(":")
        try:
            k = int(arg) if arg else 0
        except ValueError:
            return False
        why = self._attract_why()
        if kind == "why":
            if why:
                compat.messagebox.showinfo("Attract flipper sounds", why)
            return bool(why)
        if kind == "gap":                   # PAD-641 round 2: the time between two of them
            from ...plugins.stern.sound_modes import clean_gap
            g = clean_gap(arg)
            if not self._attract or g == self._attract_gap:
                return False
            self._attract_gap = g
            self.log("Replace Audio: the flipper buttons play %s in attract mode."
                     % ("a sound at any press, once the last one has played" if not g
                        else "at most one sound every %s" % _gap_words(g)), "info")
            self._attract_changed()
            return True
        if kind == "add":
            if why or len(self._attract) >= _ATTRACT_MAX or not self._scan_dir:
                return False
            self._cancel_select_job()
            self.stop_all_preview_playback()
            path = self._ask_path(
                "open", "audio_replacement",
                "Choose a sound the flipper buttons play in attract mode",
                filetypes=_AUDIO_FILETYPES)
            if isinstance(path, (list, tuple)):
                path = path[0] if path else ""
            if not path:
                return False
            self._attract.append(os.path.normpath(path))
            self.log("Replace Audio: the flipper buttons play %s in attract mode (sound %d of %d)."
                     % (os.path.basename(path), len(self._attract), len(self._attract)), "info")
            self._attract_changed()
            return True
        if not 1 <= k <= len(self._attract):
            return False
        f = self._attract[k - 1]
        if kind == "play":
            self._extra_play("attract", k)
            return True
        if kind == "off":
            del self._attract[k - 1]
            # PAD-1781: the EQs of the ones after it move up with them
            self._attract_eqs = {(j - 1 if j > k else j): v for j, v in self._attract_eqs.items() if j != k}
            self.log("Replace Audio: the flipper buttons no longer play %s in attract mode."
                     % os.path.basename(f), "info")
            self._attract_changed()
            return True
        return False

    def _attract_changed(self):
        self._save_staged_changes()
        self.set(modes_share=(self._sm_offer is not None or bool(self._modes)
                              or bool(self._turns) or bool(self._attract) or bool(self._shots)))
        self._refresh_list()

    # ------------------------------------------------------------------
    # PAD-945: sounds on the shots of the game's modes
    # ------------------------------------------------------------------
    def _shots_why(self):
        return str((self._sm_offer or {}).get("shots_why") or "")

    def _shots_state(self):
        """The page's Sounds on shots button: ``{"n", "why", "tip"}``, or None where the plugin
        offers no such thing and the project has none."""
        if "shots_why" not in (self._sm_offer or {}) and not self._shots:
            return None
        tip = [_SHOT_TIP if (self._sm_offer or {}).get("shot_lit", True) else _SHOT_TIP_PLAIN]
        from ...plugins.stern.sound_modes import shot_lit_words
        for r in self._shots:
            lit = shot_lit_words(r.get("lit"))
            tip.append("%s%s in %s: %s." % (r["switch_name"], " (%s)" % lit if lit else "", r["mode_name"],
                                             os.path.basename(r["file"])))
        if self._shots_why():
            tip.append(self._shots_why())
        return {"n": len(self._shots), "why": self._shots_why(), "tip": tip}

    def _shot_source(self, rel):
        """The file a slot plays now: its replacement when it has one, else the game's own sound."""
        rep = self._assign.get(rel)
        if isinstance(rep, str) and rep.strip() and os.path.isfile(rep):
            return os.path.normpath(rep)
        slot = self._by_rel.get(rel)
        return os.path.normpath(slot.abs_path) if slot is not None else ""

    def _shot_menus(self):
        """``(why, modes, switches)`` of the project's game, read once per project
        (:func:`.sound_modes.shot_choices`)."""
        assets = self._scan_dir or self._assets()
        if self._shot_choices is None or self._shot_choices[0] != assets:
            from ...plugins.stern import sound_modes as _SMo
            offer = self._sm_offer or {}
            try:
                if "shot_switches" in offer:    # parity: dispatch, the maker's port names its modes and shots
                    got = ("", list(offer.get("shot_modes") or ()), list(offer.get("shot_switches") or ()), set())
                else:
                    got = _SMo.shot_choices(assets)
            except Exception as e:                      # noqa: BLE001 - said in the window
                got = ("The game's modes and shots could not be read (%s)." % e, [], [], set())
            self._shot_choices = (assets, got)
        return self._shot_choices[1]

    def _shots_rows(self):
        from ...plugins.stern.sound_modes import SHOT_LIT, shot_lit_words
        why, modes, switches, lit = self._shot_menus()
        why = self._shots_why() or why
        return {"rows": [{"k": k, "mode": r["mode_name"],
                          "shot": r["switch_name"] + (" (%s)" % shot_lit_words(r.get("lit"))
                                                      if r.get("lit") else ""),
                          "sound": os.path.basename(r["file"]), "path": r["file"],
                          "gone": not os.path.isfile(r["file"]), "eq": bool(r.get("eq"))}
                         for k, r in enumerate(self._shots, 1)],
                "modes": [{"value": str(i), "label": n} for i, n in modes],
                "shots": [{"value": str(i), "label": n} for i, n in switches],
                # round 2: the conditions on the shot's light, and the shots whose light can be read
                "lits": [{"value": v, "label": shot_lit_words(v) or "any time"} for v in SHOT_LIT
                         # parity: only Stern's shot lights are read
                         if not v or (self._sm_offer or {}).get("shot_lit", True)],
                "lit_ok": sorted(str(i) for i in lit),
                "pick": os.path.basename(self._shot_pick) if self._shot_pick else "",
                "max": _SHOT_MAX, "why": why, "running": self._running(),
                "tip": _SHOT_TIP if (self._sm_offer or {}).get("shot_lit", True) else _SHOT_TIP_PLAIN}

    @rpc
    def shots_open(self):
        """The Sounds on shots window's rows (no sound picked yet)."""
        self._shot_pick = ""
        return self._shots_rows()

    @rpc
    def shots_action(self, action):
        """The Sounds on shots window: ``choose`` (pick the sound from a file),
        ``add:<mode>:<switch>[:<lit>]`` (the picked sound on that shot of that mode; round 2: only when its
        light shows *lit*, one of :data:`.sound_modes.SHOT_LIT`), ``play:k`` (row k's sound in the
        Replacement pane), ``off:k``, ``why``. Returns the window's rows."""
        kind, _c, rest = str(action or "").partition(":")
        a, _c, b = rest.partition(":")
        b, _c, lit = b.partition(":")
        if kind == "why":
            why = self._shots_rows()["why"]
            if why:
                compat.messagebox.showinfo("Sounds on shots", why)
            return self._shots_rows()
        if kind == "choose":
            if self._shots_why() or not self._scan_dir:
                return self._shots_rows()
            self._cancel_select_job()
            self.stop_all_preview_playback()
            path = self._ask_path("open", "audio_replacement",
                                  "Choose the sound a shot plays in one of the game's modes",
                                  filetypes=_AUDIO_FILETYPES)
            if isinstance(path, (list, tuple)):
                path = path[0] if path else ""
            if path:
                self._shot_pick = os.path.normpath(path)
            return self._shots_rows()
        if kind == "add":
            got = self._shots_rows()
            if got["why"] or got["running"] or not self._shot_pick or len(self._shots) >= _SHOT_MAX:
                return got
            mode = {m["value"]: m["label"] for m in got["modes"]}.get(a)
            shot = {s["value"]: s["label"] for s in got["shots"]}.get(b)
            if mode is None or shot is None or not any(x["value"] == lit for x in got["lits"]) \
                    or (lit and b not in got["lit_ok"]):
                return got
            row = {"mode": int(a), "mode_name": mode, "switch": int(b), "switch_name": shot,
                   "file": self._shot_pick}
            if lit:
                row["lit"] = lit
            key = (row["mode"], row["switch"], lit)
            self._shots = [r for r in self._shots if (r["mode"], r["switch"], r.get("lit") or "") != key]
            self._shots.append(row)
            from ...plugins.stern.sound_modes import shot_lit_words
            self.log("Replace Audio: %s plays %s when %s is hit%s." % (
                mode, os.path.basename(self._shot_pick), shot,
                " while it is %s" % shot_lit_words(lit) if lit else ""), "info")
            self._shot_pick = ""
            self._shots_changed()
            return self._shots_rows()
        try:
            k = int(a)
        except ValueError:
            return self._shots_rows()
        if not 1 <= k <= len(self._shots):
            return self._shots_rows()
        r = self._shots[k - 1]
        if kind == "play":
            self._extra_play("shot", k)
        elif kind == "off" and not self._running():
            del self._shots[k - 1]
            self.log("Replace Audio: %s no longer plays %s when %s is hit." % (
                r["mode_name"], os.path.basename(r["file"]), r["switch_name"]), "info")
            self._shots_changed()
        return self._shots_rows()

    def _shots_changed(self):
        self._save_staged_changes()
        self.set(modes_share=(self._sm_offer is not None or bool(self._modes)
                              or bool(self._turns) or bool(self._attract) or bool(self._shots)))
        self._refresh_list()

    # ------------------------------------------------------------------
    # PAD-685: the jukebox - the song modes play songs drawn at random
    # ------------------------------------------------------------------
    def _jukebox_why(self):
        return (self._sm_offer or {}).get("jukebox_why")

    def _jukebox_state(self):
        """The page's Jukebox button: ``{"n", "why", "tip"}``, or None on a game with no song modes
        and a project with no songs."""
        why = self._jukebox_why()
        if why is None and not self._juke:
            return None
        why = str(why or "")
        tip = [_JUKE_TIP]
        if self._juke:
            tip.append("%d song(s), %d with an intro video." % (
                len(self._juke), sum(1 for g in self._juke if g.get("video"))))
        if why:
            tip.append(why)
        return {"n": len(self._juke), "why": why, "tip": tip}

    def _juke_pools(self):
        """PAD-1007: the Jukebox window's pools (``jukebox.pool_rows``, read off the UI thread with the
        offer), any pool a song names that the offer did not list after them."""
        from ...plugins.stern import jukebox as _JB
        rows = [dict(r) for r in ((self._sm_offer or {}).get("jukebox_pools") or ())] or [
            {"key": _JB.DEFAULT_POOL, "name": _JB.SONG_MODES_POOL.name, "about": _JB.SONG_MODES_POOL.about,
             "intro": True}]
        have = {r["key"] for r in rows}
        for g in self._juke:
            key = g.get("pool") or _JB.DEFAULT_POOL
            if key not in have:
                have.add(key)
                rows.append({"key": key, "name": key, "intro": False,
                             "about": "This game has no pool of this name: these songs are left out of a build."})
        return rows

    def _juke_pool_now(self, pools=None):
        """The pool the window shows: the one picked last, while the game has it; else its first."""
        pools = pools or self._juke_pools()
        keys = [r["key"] for r in pools]
        return self._juke_pool if self._juke_pool in keys else keys[0]

    def _juke_in(self, pool):
        """PAD-1007: ``[(k, song)]`` - the songs of *pool*, k their place in the whole jukebox (1..)."""
        from ...plugins.stern import jukebox as _JB
        return [(k, g) for k, g in enumerate(self._juke, 1) if (g.get("pool") or _JB.DEFAULT_POOL) == pool]

    def _jukebox_rows(self):
        from ...plugins.stern import jukebox as _JB
        words = dict(_JB.WEIGHTS)
        pools = self._juke_pools()
        pool = self._juke_pool_now(pools)
        here = self._juke_in(pool)
        for r in pools:
            r["n"] = len(self._juke_in(r["key"]))
        return {"songs": [{"k": k, "n": n, "audio": os.path.basename(g["audio"]), "path": g["audio"],
                           "video": os.path.basename(g["video"]) if g.get("video") else "",
                           "vpath": g.get("video") or "",
                           "gone": not os.path.isfile(g["audio"]) or bool(
                               g.get("video") and not os.path.isfile(g["video"])),
                           "weight": int(g.get("weight") or _JB.DEFAULT_WEIGHT),
                           "weight_word": words.get(int(g.get("weight") or _JB.DEFAULT_WEIGHT), ""),
                           "eq": bool(g.get("eq"))}                     # PAD-1781
                          for n, (k, g) in enumerate(here, 1)],
                "pools": pools, "pool": pool, "total": len(self._juke),
                "weights": [{"w": w, "label": n} for w, n in _JB.WEIGHTS],
                "max": _JB.MAX_SONGS, "why": str(self._jukebox_why() or ""),
                "tip": _JUKE_TIP, "running": self._running()}

    @rpc
    def jukebox_open(self):
        """The Jukebox window's rows."""
        return self._jukebox_rows()

    @rpc(loop=False)
    def jukebox_preview(self, k, fmt="mp4"):
        """PAD-1003: a copy of jukebox song *k*'s intro video the page's engine can play, for the
        Jukebox window's preview when the engine can't take the file as it is (an .avi, .wmv, .mpg,
        ProRes...): ``{"path"}``, or ``{"error"}``. Off the loop: ffmpeg can take a while."""
        juke = list(self._juke)
        try:
            path = juke[int(k) - 1].get("video") or ""
        except (IndexError, TypeError, ValueError):
            path = ""
        if not path or not os.path.isfile(path):
            return {"error": "This intro video is not on this PC any more."}
        from .. import video_helpers as _vh
        try:
            return {"path": _vh.browser_proxy(path, fmt)}
        except Exception as e:                              # noqa: BLE001
            return {"error": "This video can't be played here: %s" % (str(e) or e.__class__.__name__)}

    @rpc
    def jukebox_action(self, action):
        """The Jukebox window: ``add`` (choose songs' audio files), ``video:k`` (song k's intro
        video), ``novideo:k``, ``weight:k:w`` (1 Rare .. 3 Common), ``play:k`` (song k in the
        Replacement pane), ``up:k`` / ``down:k``, ``off:k`` and ``clear`` (every song, once the
        person says yes: PAD-1002). PAD-1007: ``pool:<key>`` shows that pool's songs; ``add``,
        ``clear`` and the moves are the shown pool's. Returns the window's rows."""
        from ...plugins.stern import jukebox as _JB
        kind, _c, rest = str(action or "").partition(":")
        if kind == "pool":
            if rest in [r["key"] for r in self._juke_pools()]:
                self._juke_pool = rest
            return self._jukebox_rows()
        k_s, _c, val = rest.partition(":")
        try:
            k = int(k_s) if k_s else 0
        except ValueError:
            return self._jukebox_rows()
        if kind == "why":
            why = str(self._jukebox_why() or "")
            if why:
                compat.messagebox.showinfo("Jukebox", why)
            return self._jukebox_rows()
        if kind == "add":
            if self._jukebox_why() or len(self._juke) >= _JB.MAX_SONGS or not self._scan_dir:
                return self._jukebox_rows()
            self._cancel_select_job()
            self.stop_all_preview_playback()
            start = self.window.last_browse_dir("audio_replacement")
            paths = compat.filedialog.askopenfilenames(
                title="Choose the jukebox's songs (and their intro videos)",
                initialdir=start if start and os.path.isdir(start) else "", filetypes=_JUKE_FILETYPES)
            if isinstance(paths, str):
                paths = [paths] if paths else []
            paths = [os.path.normpath(p) for p in (paths or ()) if p]
            if not paths:
                return self._jukebox_rows()
            self.window.remember_browse_dir("audio_replacement", os.path.dirname(paths[0]))
            self._juke_add(paths)
            return self._jukebox_rows()
        if kind == "clear":
            # PAD-1007: the shown pool's songs (the whole jukebox when the game has one pool)
            pools = self._juke_pools()
            pool = self._juke_pool_now(pools)
            here = self._juke_in(pool)
            if self._running() or not here:
                return self._jukebox_rows()
            n = len(here)
            name = next((r["name"] for r in pools if r["key"] == pool), pool)
            if not compat.messagebox.askyesno(
                    "Jukebox", ("Take all %d song%s out of the jukebox and start over?" if len(pools) == 1 else
                                "Take all %d song%s out of " + name + " and start over?")
                    % (n, "" if n == 1 else "s")):
                return self._jukebox_rows()
            gone = {k for k, _g in here}
            self._juke[:] = [g for k, g in enumerate(self._juke, 1) if k not in gone]
            if len(pools) == 1:
                self.log("Replace Audio: the jukebox's %d song(s) were taken out; it is empty." % n, "info")
            else:
                self.log("Replace Audio: the jukebox's %d song(s) of %s were taken out." % (n, name), "info")
            self._juke_changed()
            return self._jukebox_rows()
        if not 1 <= k <= len(self._juke):
            return self._jukebox_rows()
        g = self._juke[k - 1]
        name = os.path.basename(g["audio"])
        if kind == "video":
            start = self.window.last_browse_dir("video_replacement")
            path = compat.filedialog.askopenfilename(
                title="Choose the intro video of %s" % name,
                initialdir=start if start and os.path.isdir(start) else "", filetypes=_VIDEO_FILETYPES)
            if isinstance(path, (list, tuple)):
                path = path[0] if path else ""
            if not path:
                return self._jukebox_rows()
            self.window.remember_browse_dir("video_replacement", os.path.dirname(path))
            g["video"] = os.path.normpath(path)
            self.log("Replace Audio: jukebox song %d (%s) opens with %s." % (k, name, os.path.basename(path)),
                     "info")
        elif kind == "novideo":
            g["video"] = ""
            self.log("Replace Audio: jukebox song %d (%s) opens with its song mode's own intro." % (k, name),
                     "info")
        elif kind == "weight":
            w = _JB.clean_weight(val)
            if w == g.get("weight"):
                return self._jukebox_rows()
            g["weight"] = w
            self.log("Replace Audio: jukebox song %d (%s) is %s." % (k, name, dict(_JB.WEIGHTS)[w]), "info")
        elif kind == "play":
            self._extra_play("juke", k)
            return self._jukebox_rows()
        elif kind in ("up", "down"):
            # PAD-1007: past the next song of its own pool
            places = [i for i, _g in self._juke_in(g.get("pool") or _JB.DEFAULT_POOL)]
            at = places.index(k)
            other = at - 1 if kind == "up" else at + 1
            if not 0 <= other < len(places):
                return self._jukebox_rows()
            j = places[other] - 1
            self._juke[k - 1], self._juke[j] = self._juke[j], self._juke[k - 1]
        elif kind == "off":
            del self._juke[k - 1]
            self.log("Replace Audio: %s is no longer in the jukebox." % name, "info")
        else:
            return self._jukebox_rows()
        self._juke_changed()
        return self._jukebox_rows()

    def _juke_pick(self, what, files, none_label):
        """PAD-999: one of several files picked for a song under one name (``Hey Jude.wav`` and
        ``Hey Jude.mp3``): which is it? None for *none_label*."""
        if len(files) == 1:
            return files[0]
        buttons = [dict({"id": str(i), "label": os.path.basename(f)}, **({"style": "primary"} if not i else {}))
                   for i, f in enumerate(files)] + [{"id": "none", "label": none_label}]
        answer = compat.ctx().dialogs.message(
            "question", "Jukebox: which %s?" % what,
            "%d of the files you picked are the %s of %s. Which one goes in the jukebox?"
            % (len(files), what, os.path.splitext(os.path.basename(files[0]))[0]),
            buttons, default="0")
        try:
            return files[int(answer)]
        except (TypeError, ValueError, IndexError):
            return None

    def _juke_add(self, paths):
        """PAD-999: Add songs with the songs' audio and intro videos picked at once. A song's files
        are named alike but for the extension; a video with no audio of its name makes no song, and
        an audio with no video is a song with its song mode's own intro. Several audio (or video)
        files of one name ask which one. A song whose name is in the jukebox already takes that
        song's place (its weight and place in the list kept, its intro video kept when none came
        with it), and the person is told. PAD-1007: the songs go in the pool the window shows, and
        only a song of that pool is taken to be the same song (one song may be in several pools)."""
        from ...plugins.stern import jukebox as _JB
        songs, lone = _JB.pair_files(paths)
        added, replaced, full = 0, [], []
        pool = self._juke_pool_now()
        mine = [g for _k, g in self._juke_in(pool)]
        for key, audios, videos in songs:
            audio = self._juke_pick("song's audio", audios, "Leave this song out")
            if audio is None:
                continue
            video = self._juke_pick("intro video", videos, "No intro video") if videos else ""
            name = os.path.basename(audio)
            old = next((g for g in mine if _JB.song_key(g["audio"]) == key), None)
            if old is not None:
                old["audio"] = audio
                if video:
                    old["video"] = video
                replaced.append(name)
                continue
            if len(self._juke) >= _JB.MAX_SONGS:
                full.append(name)
                continue
            g = {"audio": audio, "video": video or "", "weight": _JB.DEFAULT_WEIGHT, "pool": pool}
            self._juke.append(g)
            mine.append(g)
            added += 1
        lone_names = [os.path.basename(v) for v in lone]
        said = ["the jukebox has %d more song(s) (%d in all)" % (added, len(self._juke))]
        if replaced:
            said.append("%d took the place of the song(s) of the same name" % len(replaced))
        self.log("Replace Audio: %s." % ", ".join(said), "info")
        for v in lone_names:
            self.log("Replace Audio: %s was left out of the jukebox: no song's audio of its name was "
                     "picked with it." % v, "warning")
        notes = []
        if replaced:
            notes.append("Already in the jukebox, so these took the place of the song of the same "
                         "name (it keeps its place in the list and how often it comes up):\n"
                         + "\n".join(replaced))
        if lone_names:
            notes.append("Left out: these videos have no song's audio file of the same name, and a "
                         "video is only a song's intro:\n" + "\n".join(lone_names))
        if full:
            notes.append("Left out: the jukebox takes at most %d songs:\n%s"
                         % (_JB.MAX_SONGS, "\n".join(full)))
        if notes:
            compat.messagebox.showwarning("Jukebox", "\n\n".join(notes))
        if added or replaced:
            self._juke_changed()

    def _juke_changed(self):
        self._juke_save()
        self._juke_spent = self._juke_rep is not None    # PAD-1106: the next ▶ draws from the new list
        self._refresh_list()

    def _juke_save(self):
        from ...plugins.stern import jukebox as _JB
        assets_dir = self._assets()
        if assets_dir and os.path.isdir(assets_dir) and self._scan_dir and \
                self._norm(self._scan_dir) == self._norm(assets_dir):
            _JB.save(assets_dir, _JB.clean({"songs": self._juke}))
            cb = self.window.cb.get("on_folder_state_written")
            if cb is not None:
                cb(assets_dir)

    def _add_mode(self):
        """One more music mode (up to the game's most), named as it is added."""
        n = self._modes_max() + 1
        if n > self._modes_cap():
            return False
        text = compat.simpledialog.askstring(
            "Add a music mode",
            "The name of music mode %d: the machine's MUSIC MODE setting names it in its help "
            "line." % n, initialvalue=self._mode_name(n))
        if text is None:
            return False
        self._mode_names = ([self._mode_name(m) for m in range(1, n)]
                            + [" ".join(str(text).split())])
        self.log("Replace Audio: music %s added." % self._mode_said(n), "info")
        self._save_staged_changes()
        self._refresh_list()
        return True

    def _name_modes(self):
        """Ask for the music modes' names, one line: the machine shows them in
        MUSIC MODE's help line ("1 = Standard, 2 = Orchestral"). More names than
        modes add modes, up to the game's most."""
        n = self._modes_max()
        now = ", ".join(self._mode_name(m) for m in range(1, n + 1))
        text = compat.simpledialog.askstring(
            "Name the music modes",
            "The names of modes 1 to %d, separated by commas (up to %d names). Mode 1 is every "
            "sound as it plays now; the machine's MUSIC MODE setting names them in its help "
            "line." % (n, self._modes_cap()), initialvalue=now)
        if text is None:
            return False
        names = [" ".join(t.split()) for t in str(text).split(",")][:self._modes_cap()]
        n = max(n, len(names))
        self._mode_names = names
        self.log("Replace Audio: the music modes are %s." % ", ".join(
            "%d %s" % (m, self._mode_name(m)) for m in range(1, n + 1)), "info")
        self._save_staged_changes()
        self._refresh_list()
        return True

    # PAD-553: the music modes as a file of their own
    @rpc
    def modes_save(self):
        """More > Save the music modes to a file...: the modes' names, every sound's files for
        the other modes with their loudness, and those files, in one file another project
        loads. Returns its path, or None."""
        from ...plugins.stern import media_share as MS
        project = self._assets()
        if not project or not (self._modes or self._turns or self._attract):
            compat.messagebox.showinfo(
                "Save the music modes",
                "This project has no music modes to save: no sound has a file for another mode "
                "yet (right-click a sound > Music modes).")
            return None
        self._save_staged_changes()
        path = self._ask_path(
            "save", "music_modes_file", "Save the music modes to a file",
            initialfile="%s music modes.zip" % (os.path.basename(os.path.normpath(project))
                                                or "project"),
            filetypes=[("PAD music modes", "*.zip")], defaultextension=".zip")
        if not path:
            return None
        try:
            got = MS.save_music_modes(project, path)
        except (MS.ShareError, OSError) as e:
            compat.messagebox.showinfo("Save the music modes", str(e))
            return None
        self.log("Replace Audio: saved the music modes (%d sound(s), %d file(s)) to %s."
                 % (got["slots"], got["files"], path), "success")
        if got["gone"]:
            compat.messagebox.showinfo(
                "Save the music modes", "Saved to %s.\n\nLeft out, no longer on this PC: %s."
                % (os.path.basename(path), ", ".join("%s (mode %d)" % (os.path.basename(f), m)
                                                     for _r, m, f in got["gone"])))
        return path

    @rpc
    def modes_load(self, path=None):
        """More > Load music modes from a file...: a file Save the music modes to a file wrote,
        here or on another PC, onto this project's sounds (the same sound found by what it is
        when this card numbers it otherwise). A sound's file for a mode replaces the one it has
        (asked first). Returns the report, or None."""
        from ...plugins.stern import media_share as MS
        from ...core import staged_changes
        project = self._assets()
        if not project or self._running():
            return None
        if not path:
            path = self._ask_path("open", "music_modes_file", "Load music modes from a file",
                                  filetypes=[("PAD music modes", "*.zip"), ("All files", "*.*")])
            if isinstance(path, (list, tuple)):
                path = path[0] if path else ""
        if not path:
            return None
        self._save_staged_changes()
        try:
            got = MS.load_music_modes(project, path)
        except (MS.ShareError, OSError) as e:
            compat.messagebox.showinfo("Load music modes", str(e))
            return None
        rec = got["record"]
        if not rec["slots"] and not rec.get("attract"):
            compat.messagebox.showinfo(
                "Load music modes", "Nothing in %s could be loaded here:\n\n%s" % (
                    os.path.basename(path), "\n".join("%s: %s" % (os.path.basename(r), w)
                                                      for r, w in got["left"][:12])))
            return None
        clash = MS.replaced_music(project, rec)
        if clash and not compat.messagebox.askyesno(
                "Load music modes",
                "%d of the sounds in %s already have a file here for the same mode (%s). Loading "
                "replaces them.\n\nLoad the file?" % (
                    len(clash), os.path.basename(path), ", ".join(
                        "%s mode %d" % (os.path.basename(r), m) for r, m in clash[:6])
                    + (", ..." if len(clash) > 6 else ""))):
            return None
        n = MS.put_music(project, rec)
        self._load_modes(staged_changes.load(project))
        self._u_saved()
        self.set(modes_share=True)
        self._refresh_list()
        self.log("Replace Audio: loaded the music modes of %s: %d sound(s), their files in the "
                 "\"%s\" folder." % (os.path.basename(path), n, MS.MUSIC_DIR), "success")
        lines = ["%d sound(s) have their files for the other music modes (%s)." % (
            len(rec["slots"]), ", ".join("%d %s" % (m, self._mode_name(m))
                                         for m in range(1, self._modes_max() + 1)))]
        if rec.get("attract"):
            lines.append("The flipper buttons play %d sound(s) in attract mode." % len(rec["attract"]))
        made = (got["about"] or {}).get("label")
        if made:
            lines.append("The file was saved from a project of %s." % made)
        for r, to, how in got["found"]:
            self.log("Replace Audio: %s from the file is %s here (%s)." % (
                os.path.basename(r), os.path.basename(to), how), "info")
        if got["found"]:
            lines.append("%d sound(s) have another name on this card and were found by what "
                         "they are (the log names them)." % len(got["found"]))
        for r, why in got["left"]:
            self.log("Replace Audio: %s from the file is left out: %s." % (r, why), "warning")
        if got["left"]:
            more = len(got["left"]) - 6
            lines.append("Left out: %s%s." % ("; ".join(
                "%s (%s)" % (os.path.basename(r), w) for r, w in got["left"][:6]),
                " and %d more (the log names them)" % more if more > 0 else ""))
        compat.messagebox.showinfo("Load music modes", "\n\n".join(lines))
        return {"loaded": n, "found": len(got["found"]), "left": len(got["left"])}

    def _open_target(self, rel, which):
        """The file "Open in default app" hands the OS (PAD-208): the
        slot's own file, or its assigned replacement when that is a file."""
        slot = self._by_rel.get(rel)
        if slot is None:
            return None
        if which == "orig":
            return slot.abs_path
        rep = self._assign.get(rel)
        return rep if isinstance(rep, str) and os.path.isfile(rep) else None

    def _reveal(self, path):
        import subprocess
        if not path:
            return
        path = os.path.abspath(path)
        folder = path if os.path.isdir(path) else os.path.dirname(path)
        try:
            if sys.platform == "win32":
                if os.path.isfile(path):
                    subprocess.Popen(
                        'explorer /select,"%s"' % os.path.normpath(path))
                else:
                    os.startfile(folder)                # noqa: S606
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", path] if os.path.isfile(path)
                                 else ["open", folder])
            else:
                from ...core import desktop
                ok, err = desktop.open_path(folder)
                if not ok:
                    raise RuntimeError(err)
        except Exception as e:                          # noqa: BLE001
            compat.messagebox.showwarning(
                "Couldn't open file manager",
                "Couldn't reveal this file:\n%s\n\n%s" % (path, e))

    @rpc
    def open_folder(self):
        """The project folder link."""
        path = self._assets()
        if not path:
            compat.messagebox.showinfo(
                "Open folder",
                "No project folder yet — set it on the Extract tab.")
            return False
        if not os.path.exists(path):
            compat.messagebox.showinfo(
                "Open folder", "This folder doesn't exist yet:\n%s" % path)
            return False
        self._reveal(path)
        return True

    def _find_in_partition(self, rel):
        """Hand the row to the Partition Explorer service (the Tk
        ``_asset_find_in_partition``: it resolves the sound's bank on the
        card, opens the image and reveals it)."""
        svc = self.window.service("partitions")
        fn = (getattr(svc, "find_in_partition", None) if svc is not None
              else None)
        if fn is not None:
            fn("audio", rel, self._scan_dir)
            return
        from ...core import card_paths
        want, note = card_paths.audio_card_hint(rel)
        compat.messagebox.showinfo("Find in Partition Explorer", note)

    # ------------------------------------------------------------------
    # Properties… (rename / Type)
    # ------------------------------------------------------------------
    def _sound_test_suggestions(self):
        path = os.path.join(self._scan_dir or "", "sound_test_names.csv")
        if not self._scan_dir or not os.path.isfile(path):
            return []
        rows = []
        try:
            with open(path, encoding="utf-8", newline="") as f:
                for row in csv.DictReader(f):
                    nm = (row.get("name") or "").strip()
                    num = (row.get("sound_number") or "").strip()
                    if nm:
                        rows.append((int(num) if num.isdigit() else 10 ** 9,
                                     nm))
        except Exception:                               # noqa: BLE001
            return []
        return ["#%d  %s" % (n, nm) if n < 10 ** 9 else nm
                for n, nm in sorted(rows)]

    @rpc
    def props_info(self, rel=None):
        """What the Audio Properties dialog opens with, or None when the
        slot's name can't be renamed (F2 then does nothing)."""
        from ...core import name_memory
        rel = rel or self._selected_rel()
        if rel is None or rel not in self._by_rel:
            return None
        comment = self._load_comments().get(rel, "")
        parts = name_memory.split_decode_name(os.path.basename(rel))
        if parts is None:
            # PAD-1069: a sound whose name can't change still takes a comment
            return {"rel": rel, "renamable": False, "comment": comment,
                    "prompt": os.path.basename(rel)}
        prefix, label, ext = parts
        return {
            "rel": rel, "renamable": True, "comment": comment,
            "prompt": ("Name for this sound — remembered for future extracts\n"
                       "(blank restores \"%s\" and forgets it):"
                       % (prefix + ext)),
            # PAD-1310: the words as typed (callouts.csv), not the file-safe
            # name, while they still make it
            "label": self._callout_words(rel, label),
            "suggestions": self._sound_test_suggestions(),
            "category": self._cats.get(rel) or "other",
            "cats": [{"value": k, "label": v} for k, v in _CAT_NAMES],
        }

    @rpc
    def rename(self, rel, text, new_cat, comment=None):
        """OK in Audio Properties: rename the file in place (keeping its
        decode index), re-point the baseline, remember the name and Type;
        then the sound's *comment* (None: left as it is) goes into
        callouts.csv (PAD-1069)."""
        new_rel = self._props_rename(rel, text, new_cat)
        if new_rel is None:
            return False
        if comment is not None:
            self.set_comment(new_rel, comment)
        return True

    def words_typed(self, rel, text):
        """PAD-2337: the words typed for sound *rel* in Play options' Captions list name it here too, as typing them
        in Audio Properties would. Nothing when this tab has not listed the sound."""
        if rel not in self._by_rel:
            return False
        return self._props_rename(rel, text, self._cats.get(rel) or "other") is not None

    def _props_rename(self, rel, text, new_cat):
        """:meth:`rename` without the comment: the sound's path after it, or
        None when it failed."""
        from ...core import name_memory
        slot = self._by_rel.get(rel)
        if slot is None:
            return None
        parts = name_memory.split_decode_name(os.path.basename(rel))
        if parts is None:
            return None
        prefix, label, ext = parts
        m = re.match(r"^#\d+\s+(.*)$", text or "")
        name = m.group(1) if m else (text or "")
        # PAD-1310: only the file name loses what Windows can't hold; the
        # words as typed go into callouts.csv
        words = " ".join(name.split())
        if new_cat not in dict(_CAT_NAMES):
            new_cat = "other"
        cur_cat = self._cats.get(rel) or "other"
        wanted = name_memory.sanitize_label(name)
        new_label = self._fit_label(rel, wanted)
        if wanted and not new_label:
            compat.messagebox.showerror(
                "Audio Properties",
                "This sound's folder is too deep for Windows to hold a name "
                "after it:\n%s\n\nMove the project to a shorter folder."
                % os.path.dirname(slot.abs_path))
            return None
        if new_label != wanted:
            self.log("Replace Audio: name shortened to %d characters so the "
                     "file's path stays inside Windows' 260-character limit."
                     % len(new_label), "info")
        if new_label == label:
            if new_cat == cur_cat:
                # the same file name, but the words may differ ("Here?" for
                # "Here_")
                self._callouts_follow({rel: rel}, {rel: words})
                return rel
            if self._set_slot_type(rel, new_label, new_cat):
                note = " (remembered)"
            else:
                note = (" (this session only: the slot is modded and has "
                        "no baseline)")
            self.log("Replace Audio: %s Type → %s%s" % (rel, new_cat, note),
                     "info")
            self._callouts_follow({rel: rel}, {rel: words})
            self._refresh_type_filter()
            self._refresh_list()
            return rel
        new_base = ("%s - %s%s" % (prefix, new_label, ext) if new_label
                    else prefix + ext)
        if name_memory.clashes(slot.abs_path, os.path.join(
                os.path.dirname(slot.abs_path), new_base)):
            compat.messagebox.showerror(
                "Audio Properties",
                "A file named\n%s\nalready exists in that folder." % new_base)
            return None
        self._stop_playback()
        try:
            new_rel, md5 = self._rename_slot(rel, new_label, new_cat)
        except OSError as e:
            compat.messagebox.showerror("Audio Properties",
                                        "Rename failed:\n%s" % e)
            return None
        if md5 and not new_label and new_cat != cur_cat:
            # the name was cleared but the Type the user picked stays
            name_memory.remember_category(md5, new_cat)
        self._settings_follow({rel: new_rel})
        self._callouts_follow({rel: new_rel}, {new_rel: words})
        self._sel = [new_rel]
        self._refresh_type_filter()
        self._refresh_list()
        self._on_select(None)
        if not md5:
            note = " (not remembered: the slot is modded and has no baseline)"
        elif new_label:
            note = " (remembered for future extracts)"
        elif (new_cat != cur_cat
              or self._cat_to_remember(new_rel, "", new_cat)):
            note = " (name forgotten, Type %s remembered)" % new_cat
        else:
            note = " (forgotten)"
        self.log("Replace Audio: renamed %s → %s%s" % (rel, new_base, note),
                 "info")
        self._save_staged_changes()
        return new_rel

    def _set_slot_type(self, rel, label, cat):
        """Give decode slot *rel* (name *label*, unchanged) the Type *cat*
        and remember it against its factory hash.  True when remembered,
        False when it holds for this session only (a modded slot with no
        baseline).  The caller logs, follows callouts.csv and repaints."""
        from ...core import name_memory
        slot = self._by_rel[rel]
        md5 = name_memory.baseline_md5(self._scan_dir, rel)
        if md5 is None and rel not in self._changed:
            md5 = name_memory.file_md5(slot.abs_path)
        self._cats[rel] = cat
        if not md5:
            return False
        # PAD-1061: a sound with no name keeps its Type too
        if label:
            name_memory.remember(md5, label, category=cat)
        else:
            name_memory.remember_category(md5, cat)
        return True

    def _set_types(self, rels, cat):
        """PAD-1784: the right-click menu's Type for every sound in *rels* at
        once, the same as picking it in each one's Audio Properties.  Sounds
        whose name can't change (no Type there either) are left out."""
        from ...core import name_memory
        if cat not in dict(_CAT_NAMES):
            return False
        done, session_only, skipped, words = [], 0, 0, {}
        for rel in rels:
            parts = (name_memory.split_decode_name(os.path.basename(rel))
                     if rel in self._by_rel else None)
            if parts is None:
                skipped += 1
                continue
            if (self._cats.get(rel) or "other") == cat:
                continue
            if not self._set_slot_type(rel, parts[1], cat):
                session_only += 1
            done.append(rel)
            words[rel] = self._callout_words(rel, parts[1])
        name = dict(_CAT_NAMES)[cat]
        if not done:
            self.log("Replace Audio: the selected sounds are already %s."
                     % name if not skipped else
                     "Replace Audio: none of the selected sounds can take a "
                     "Type.", "info")
            return False
        self._callouts_follow({r: r for r in done}, words)
        note = ""
        if session_only:
            note += (" %d of them modded with no baseline, so for this "
                     "session only." % session_only)
        if skipped:
            note += (" %d left out: their name can't change, so they have "
                     "no Type to set." % skipped)
        self.log("Replace Audio: %d sound%s set to Type %s.%s"
                 % (len(done), "" if len(done) == 1 else "s", name, note),
                 "info")
        self._refresh_type_filter()
        self._refresh_list()
        return True

    def _type_menu(self, rels):
        """The right-click menu's "Type" submenu for *rels*, or None when
        none of them can take a Type.  A Type all of them already have is
        ticked."""
        from ...core import name_memory
        ok = [r for r in rels
              if name_memory.split_decode_name(os.path.basename(r))]
        if not ok:
            return None
        have = {self._cats.get(r) or "other" for r in ok}
        return {"label": "Type", "icon": "edit", "submenu": [
            {"label": label, "action": "settype_" + key,
             "checked": have == {key}} for key, label in _CAT_NAMES]}

    def _cat_to_remember(self, rel, label, cat):
        """The Type to remember with *label* for slot *rel*: always with a
        name; with a cleared one only when it is not the Type the slot gets
        anyway (PAD-1060: a cleared name took the user's Type with it)."""
        if label:
            return cat
        from ...core import audio_categories
        try:
            return None if cat == audio_categories.derived(
                self._scan_dir, rel) else cat
        except Exception:                               # noqa: BLE001
            return cat

    def _fit_label(self, rel, label):
        """*label* (already sanitized) as much of it as fits as decode slot
        *rel*'s name where the file lives (PAD-1158:
        :func:`name_memory.fit_label`)."""
        from ...core import name_memory
        slot = self._by_rel.get(rel)
        parts = name_memory.split_decode_name(os.path.basename(rel))
        if slot is None or parts is None or not label:
            return label
        return name_memory.fit_label(os.path.dirname(slot.abs_path),
                                     parts[0], label, parts[2])

    def _rename_slot(self, rel, new_label, new_cat):
        """Rename decode slot *rel* on disk to ``<prefix> - <new_label>``
        (bare prefix when blank), remember the name and Type against its
        factory hash. Returns ``(new_rel, md5)`` (md5 None when nothing was
        remembered); raises OSError when the target exists or the move
        fails.  The caller moves the settings (:meth:`_settings_follow`) of
        all it renamed and repaints the list."""
        from ...core import name_memory
        from ...core.audio_slots import replace_with_retry
        slot = self._by_rel[rel]
        prefix, _label, ext = name_memory.split_decode_name(
            os.path.basename(rel))
        new_base = ("%s - %s%s" % (prefix, new_label, ext) if new_label
                    else prefix + ext)
        folder = rel.rpartition("/")[0]
        new_rel = (folder + "/" + new_base) if folder else new_base
        dst = os.path.join(os.path.dirname(slot.abs_path), new_base)
        if name_memory.clashes(slot.abs_path, dst):
            raise OSError("a file named %s already exists" % new_base)
        md5 = name_memory.baseline_md5(self._scan_dir, rel)
        if md5 is None and rel not in self._changed:
            md5 = name_memory.file_md5(slot.abs_path)
        replace_with_retry(slot.abs_path, dst)
        if md5:
            try:
                name_memory.remember(
                    md5, new_label,
                    category=self._cat_to_remember(new_rel, new_label,
                                                   new_cat))
            except OSError as e:
                self.log(
                    "Replace Audio: couldn't remember \"%s\" for future "
                    "extracts (%s)." % (new_label, e), "error")
        self._cats.pop(rel, None)
        self._cats[new_rel] = new_cat
        slot.rel_path = new_rel
        slot.abs_path = dst
        self._by_rel.pop(rel, None)
        self._by_rel[new_rel] = slot
        if self._current_rel == rel:
            self._clear_preview()
        return new_rel, md5

    def _settings_follow(self, renames):
        """The sounds in *renames* were renamed (:meth:`_rename_slot`): move
        every setting they have, in this tab and in the project, and the
        extract baseline, so they don't read as "changed on disk"."""
        from ...core import slot_rename
        if not renames:
            return
        self._move_rels(renames)
        try:
            slot_rename.renamed(self._scan_dir, renames)
        except OSError as e:
            self.log(
                "Replace Audio: renamed the sound, but couldn't update the "
                "project's records (%s). It can show as \"changed on disk\" "
                "until the next Extract; its audio is untouched." % e,
                "error")

    # ------------------------------------------------------------------
    # More > Rename from callouts.csv (PAD-894)
    # ------------------------------------------------------------------
    def _callout_finder(self, callouts):
        """A function giving the scanned sound a *callouts* row is about, or
        None: by folder + file, or, when that name has changed since the CSV
        was written (a rename in Audio Properties), by its idx number in the
        same folder."""
        from ...core import name_memory
        by_stem = {}
        for rel in self._by_rel:
            parts = name_memory.split_decode_name(rel.rpartition("/")[2])
            if parts:
                stem = parts[0].rpartition(" - ")[2].lower()
                by_stem[(rel.rpartition("/")[0].lower(), stem)] = rel

        def find(row):
            fname = callouts.get(row, "file")
            if not fname:
                return None
            folder = callouts.get(row, "folder").replace("\\", "/").strip("/")
            rel = (folder + "/" + fname) if folder else fname
            if rel in self._by_rel:
                return rel
            parts = name_memory.split_decode_name(fname)
            stem = parts[0].rpartition(" - ")[2].lower() if parts else None
            return by_stem.get((folder.lower(), stem))
        return find

    def _callout_renames(self, callouts):
        """``(plan, unmatched, fixed)`` for *callouts*: plan is
        ``[(rel, label, row)]`` for every row whose text names a scanned
        decode sound something other than what it is called now (rows find
        their sound by :meth:`_callout_finder`).  *unmatched* counts rows with
        text whose sound is not here; *fixed* the sounds whose names cannot
        change (not idx-numbered)."""
        from ...core import name_memory
        find = self._callout_finder(callouts)
        plan, seen = [], set()
        unmatched = fixed = 0
        for row in callouts.rows:
            text = callouts.get(row, "text")
            if not text or not callouts.get(row, "file"):
                continue
            rel = find(row)
            if rel is None:
                unmatched += 1
                continue
            if rel in seen:
                continue
            seen.add(rel)
            parts = name_memory.split_decode_name(rel.rpartition("/")[2])
            if parts is None:
                fixed += 1
                continue
            label = self._fit_label(rel, name_memory.sanitize_label(text))
            if label and label != parts[1]:
                plan.append((rel, label, row))
        return plan, unmatched, fixed

    @rpc
    def rename_from_callouts(self):
        """More > Rename from callouts.csv…: give every sound the text its
        row in the project's callouts.csv has now (corrected by hand or in a
        spreadsheet), the way Audio Properties renames one: the idx number
        stays, characters a file name can't hold become '_', and the name is
        remembered for future extracts.  The CSV's file column follows."""
        from ...core.transcribe import CALLOUTS_CSV, CalloutsFile
        title = "Rename from callouts.csv"
        if self._running():
            return False
        if not self._slots or not self._scan_dir:
            compat.messagebox.showinfo(
                title, "Scan an assets folder first — the audio table is "
                       "empty.")
            return False
        path = os.path.join(self._scan_dir, CALLOUTS_CSV)
        if not os.path.isfile(path):
            compat.messagebox.showinfo(
                title, "This project has no %s yet.\n\nAuto-name call-outs on "
                       "the Extract tab writes one: a row per sound with the "
                       "words heard in it, which you can correct and bring "
                       "back here." % CALLOUTS_CSV)
            return False
        try:
            callouts = CalloutsFile(path)
        except (OSError, ValueError, csv.Error) as e:
            compat.messagebox.showerror(title, "Couldn't read %s:\n%s"
                                        % (CALLOUTS_CSV, e))
            return False
        plan, unmatched, fixed = self._callout_renames(callouts)
        notes = []
        if unmatched:
            notes.append("%d row(s) name a sound this project doesn't have."
                         % unmatched)
        if fixed:
            notes.append("%d sound(s) keep their names: only idx-numbered "
                         "sounds can be renamed." % fixed)
        if not plan:
            compat.messagebox.showinfo(
                title, "Every sound already has the name %s gives it."
                       % CALLOUTS_CSV + "".join("\n\n" + n for n in notes))
            return True
        if not compat.messagebox.askyesno(
                title, "Rename %d sound(s) to their text in %s?\n\nEach keeps "
                       "its idx number, characters a file name can't hold "
                       "become _, and the names are remembered for future "
                       "extracts." % (len(plan), CALLOUTS_CSV)):
            return False
        self._stop_playback()
        renames, failed, forgot = {}, [], 0
        file_key = callouts.key("file")
        for rel, label, row in plan:
            try:
                new_rel, md5 = self._rename_slot(
                    rel, label, self._cats.get(rel) or "other")
            except OSError as e:
                failed.append("%s: %s" % (rel, e))
                continue
            renames[rel] = new_rel
            row[file_key] = new_rel.rpartition("/")[2]
            forgot += not md5
        self._settings_follow(renames)
        if renames:
            try:
                callouts.save()
            except OSError as e:
                self.log("Replace Audio: renamed the sounds, but couldn't "
                         "update %s (%s)." % (CALLOUTS_CSV, e), "error")
            self._refresh_type_filter()
            self._refresh_list()
            self._on_select(None)
            self._save_staged_changes()
        for line in failed:
            self.log("Replace Audio: couldn't rename %s" % line, "error")
        self.log("Replace Audio: renamed %d sound(s) from %s."
                 % (len(renames), CALLOUTS_CSV),
                 "success" if renames else "info")
        msg = "Renamed %d sound(s)." % len(renames)
        if forgot:
            notes.append("%d of them were modded with no extract baseline, so "
                         "their names are not remembered for future extracts."
                         % forgot)
        if failed:
            notes.append("%d couldn't be renamed:\n%s" % (
                len(failed), "\n".join(failed[:10])
                + ("\n…" if len(failed) > 10 else "")))
        compat.messagebox.showinfo(title, msg + "".join("\n\n" + n
                                                        for n in notes))
        return True

    # ------------------------------------------------------------------
    # More > Name songs from the DJ Mixer (PAD-2172)
    # ------------------------------------------------------------------
    _MIXER_TITLE = "Name songs from the DJ Mixer"

    @rpc
    def name_mixer_songs(self):
        """More > Name songs from the DJ Mixer…: give a project extracted before PAD-2118 the
        song names the game's DJ Mixer shows, without extracting it again. The game program is
        read off the card the project came from (one picked by hand when that card has moved);
        the project's own request map says which sound each song is."""
        if self._running() or self._mixer_busy:
            return False
        if not self._slots or not self._scan_dir:
            compat.messagebox.showinfo(
                self._MIXER_TITLE, "Scan an assets folder first: the audio table is empty.")
            return False
        self._read_mixer(self._scan_dir, None)
        return True

    def _read_mixer(self, project, card):
        """Read the DJ Mixer off *card* (None: the one the extract recorded) on a worker
        thread, then :meth:`_mixer_read`."""
        from ...plugins.stern import dj_mixer
        self._mixer_busy = True
        self.set(mixer_busy=True)
        self.log("Reading the game's DJ Mixer songs off the card…", "info")

        def log(msg, level="info", *_a, **_k):
            self._post(self.log, msg, level)

        def work():
            got = songs = err = None
            built = 0
            try:
                got = dj_mixer.project_program(project, card)
                if got is not None and dj_mixer.needs_request_map(project):
                    # PAD-2172: an extract older than the request map; read it off the card
                    log("This project has no record of which sound each game request plays, "
                        "so that is read off the card too. This can take a minute.")
                    built = dj_mixer.build_request_map(project, got[1], log=log)
                if got is not None:
                    songs = dj_mixer.project_songs(project, got[0])
            except Exception as e:                          # noqa: BLE001
                err = e
            self._post(self._mixer_read, project, got, songs, err, built)

        threading.Thread(target=work, daemon=True, name="pad-audio-mixer").start()

    def _mixer_read(self, project, got, songs, err, built=0):
        self._mixer_busy = False
        self.set(mixer_busy=False)
        if project != self._scan_dir:
            return                       # the tab moved to another project meanwhile
        if built:
            self.log("Replace Audio: recorded which sounds %d of the game's requests play, off "
                     "the card." % built, "info")
        if not self._mixer_apply(project, got, songs, err) and built:
            self._scan_async()           # the new map's Requests column, whatever was decided

    def _mixer_apply(self, project, got, songs, err):
        """The rest of :meth:`_mixer_read`; True when it rescanned."""
        from ...core import name_memory
        from ...plugins.stern import dj_mixer
        from ...plugins.stern.clip_sounds import _IDX_RE
        title = self._MIXER_TITLE
        if err is not None:
            self.log("Replace Audio: couldn't read the DJ Mixer songs (%s)." % err, "error")
            compat.messagebox.showerror(title, "Couldn't read the song names:\n%s" % err)
            return
        if got is None:
            from ...plugins.stern.mode_project import project_card
            rec = project_card(project)
            where = rec.image if rec is not None and rec.image else ""
            if not compat.messagebox.askyesno(
                    title, "The song names are read from the card this project was extracted "
                           "from, and that card isn't on this computer any more%s.\n\nPick the "
                           "card image now?" % (":\n" + where if where else "")):
                return
            path = self._ask_path("open", "audio_mixer_card", "Pick the card image this "
                                  "project came from", filetypes=[
                                      ("SD-card image", "*.raw *.img *.bin"),
                                      ("All files", "*.*")])
            if path:
                self._read_mixer(project, path)
            return
        if songs is None:
            compat.messagebox.showinfo(
                title, "The card's sound requests couldn't be matched to this project's sounds, "
                       "so the songs can't be named.\n\nExtract the card again to get the song "
                       "names.")
            return
        names, songs = songs
        if not names:
            compat.messagebox.showinfo(
                title, "This game has no DJ Mixer song list, so there are no song names to "
                       "add.")
            return
        by_idx = {}
        for rel in self._by_rel:
            folder, _s, base = rel.rpartition("/")
            parts = name_memory.split_decode_name(base) if folder == "audio" else None
            m = _IDX_RE.search(parts[0]) if parts else None
            if m:
                by_idx.setdefault(int(m.group(1)), rel)
        # only a placeholder gives way (no name, Auto-name's "music" tag or words it guessed):
        # a Sound Test name, a music ID title or one typed in Audio Properties stays
        guesses = dj_mixer.placeholder_labels(project)
        plan, named = [], 0
        for _req, idx, name in songs:
            rel = by_idx.get(idx)
            if rel is None:
                continue
            have = name_memory.split_decode_name(rel.rpartition("/")[2])[1]
            if not dj_mixer.is_placeholder(rel, have, guesses):
                named += 1
                continue
            label = self._fit_label(rel, name_memory.sanitize_label(name))
            if label and all(r != rel for r, _l in plan):
                plan.append((rel, label))
        if plan and not compat.messagebox.askyesno(
                title, "Name %d song(s) with the names the game's DJ Mixer gives them?\n\n"
                       "Each keeps its idx number, a song that already has a real name keeps "
                       "it, and every DJ Mixer song is filed under Music." % len(plan)):
            return
        dj_mixer.write_songs(project, songs)
        dj_mixer.fill_request_names(project, names)
        self._stop_playback()
        renames, failed = {}, []
        for rel, label in plan:
            try:
                new_rel, _md5 = self._rename_slot(rel, label, "music")
            except OSError as e:
                failed.append("%s: %s" % (rel, e))
                continue
            renames[rel] = new_rel
        self._settings_follow(renames)
        if renames:
            self._callouts_follow(renames)      # their comments too
            self._save_staged_changes()
        for line in failed:
            self.log("Replace Audio: couldn't rename %s" % line, "error")
        self.log("Replace Audio: named %d song(s) from the game's DJ Mixer (%d found)."
                 % (len(renames), len(names)), "success" if renames else "info")
        # the scan files the songs under Music and shows their names in the Requests column
        self._scan_async()
        msg = ("Named %d song(s)." % len(renames) if renames else
               "Every DJ Mixer song already has its name, so none were renamed.")
        notes = ["All %d of the game's DJ Mixer songs are now filed under Music." % len(songs)
                 if len(songs) == len(names) else
                 "%d of the game's %d DJ Mixer songs are sounds in this project. They are now "
                 "filed under Music." % (len(songs), len(names))]
        if named and renames:
            notes.append("%d already had a real name and kept it." % named)
        if failed:
            notes.append("%d couldn't be renamed:\n%s" % (
                len(failed), "\n".join(failed[:10]) + ("\n…" if len(failed) > 10 else "")))
        compat.messagebox.showinfo(title, msg + "".join("\n\n" + n for n in notes))
        return True

    # ------------------------------------------------------------------
    # More > Update callouts.csv from the names (PAD-1048)
    # ------------------------------------------------------------------
    def _callouts_from_names(self, callouts, rels=None, words=None):
        """Bring *callouts* in step with the names the sounds have now (all
        scanned sounds, or only *rels*): a row whose sound was renamed since
        the CSV was written gets its file and, unless its words already make
        that name, its text; with *rels* None a named sound with no row gets
        one.  PAD-1060: the row's classification follows the Type the sound
        has now (a callout moved to Sound FX is no longer "speech"), and a
        sound with no name that is not a callout loses its words, or Rename
        from callouts.csv put the old name back (with *rels* None only as
        its row stops being speech: the rows earlier Properties saves left
        behind).  A cleared callout keeps them.  Returns ``(updated,
        added)``; nothing is saved here.  PAD-1310: *words* (``{rel: text}``,
        what was typed in Audio Properties) is the text a row gets in place
        of the file-safe name while it makes that name ("Who are you?" for
        "Who are you_"), and gives a sound with no row one when it differs
        from the name."""
        from ...core import name_memory
        find = self._callout_finder(callouts)
        want = set(self._by_rel if rels is None else rels)
        keys = {k: callouts.key(k) for k in
                ("folder", "file", "seconds", "classification", "text")}
        updated = added = 0
        seen = set()
        for row in callouts.rows:
            rel = find(row)
            if rel is None or rel in seen:
                continue
            seen.add(rel)
            if rel not in want:
                continue
            fname = rel.rpartition("/")[2]
            parts = name_memory.split_decode_name(fname)
            if parts is None:
                continue
            label, text = parts[1], callouts.get(row, "text")
            changed = callouts.get(row, "file") != fname
            row[keys["file"]] = fname
            kind = (callouts.get(row, "classification") or "").strip().lower()
            want_kind = _type_kind(self._cats.get(rel), kind)
            if keys["classification"] and want_kind != kind:
                row[keys["classification"]] = want_kind
                changed = True
            if not label and text and want_kind != "speech" and (
                    rels is not None or kind == "speech"):
                row[keys["text"]] = ""
                changed = True
            # the words win while they still make this name ("Kaiju award:
            # 2x" files as "Kaiju award_ 2x"); a blank name keeps them
            # typed words win only while they hold what the file name can't
            # (typing the plain name keeps "Okay." for "Okay")
            typed = (words or {}).get(rel, "")
            if label and typed not in (text, label) and self._words_make(
                    rel, typed, label):
                row[keys["text"]] = typed
                changed = True
            elif label and not self._words_make(rel, text, label):
                row[keys["text"]] = label
                changed = True
            updated += changed
        if rels is not None:
            for rel in sorted(want - seen, key=str.lower):
                parts = name_memory.split_decode_name(rel.rpartition("/")[2])
                typed = (words or {}).get(rel, "")
                if (parts and parts[1] and typed != parts[1]
                        and rel in self._by_rel
                        and self._words_make(rel, typed, parts[1])):
                    callouts.rows.append(self._new_callout_row(
                        callouts, rel, typed))
                    added += 1
            return updated, added
        for rel in sorted(want - seen, key=str.lower):
            parts = name_memory.split_decode_name(rel.rpartition("/")[2])
            if not parts or not parts[1]:
                continue
            callouts.rows.append(self._new_callout_row(
                callouts, rel, parts[1]))
            added += 1
        return updated, added

    def _new_callout_row(self, callouts, rel, text):
        """A callouts.csv row for scanned sound *rel* with *text*."""
        keys = {k: callouts.key(k) for k in
                ("folder", "file", "seconds", "classification", "text")}
        slot = self._by_rel[rel]
        folder, _, fname = rel.rpartition("/")
        row = {keys["file"]: fname, keys["text"]: text}
        if keys["folder"]:
            row[keys["folder"]] = folder
        if keys["seconds"]:
            row[keys["seconds"]] = ("%.3f" % slot.duration
                                    if slot.duration else "")
        if keys["classification"]:
            row[keys["classification"]] = _type_kind(self._cats.get(rel), "")
        return row

    def _words_make(self, rel, text, label):
        """Whether *text* makes the file name *label* for sound *rel* (the
        characters Windows can't hold swapped out, shortened to fit)."""
        from ...core import name_memory
        return bool(text) and self._fit_label(
            rel, name_memory.sanitize_label(text)) == label

    def _callout_words(self, rel, label):
        """The words callouts.csv has for sound *rel* when they make its file
        name *label* (PAD-1310: "Who are you? Spider-Man: Here!" for "Who are
        you_ Spider-Man_ Here!"), else *label*."""
        from ...core.transcribe import CALLOUTS_CSV, CalloutsFile
        if not label or not self._scan_dir:
            return label
        path = os.path.join(self._scan_dir, CALLOUTS_CSV)
        if not os.path.isfile(path):
            return label
        try:
            callouts = CalloutsFile(path)
        except (OSError, ValueError, csv.Error):
            return label
        find = self._callout_finder(callouts)
        for row in callouts.rows:
            if find(row) == rel:
                text = " ".join(callouts.get(row, "text").split())
                return text if self._words_make(rel, text, label) else label
        return label

    def _callouts_follow(self, renames, words=None):
        """A rename in Audio Properties: the project's callouts.csv rows for
        the renamed sounds follow (*renames* is ``{old_rel: new_rel}``), so
        the CSV never names a file that is gone.  Quiet when there is no CSV;
        an unreadable one is left alone and logged.  PAD-1310: *words* are
        the words typed for them (see :meth:`_callouts_from_names`); words
        the file name can't hold make the CSV when there is none."""
        from ...core import name_memory
        from ...core.transcribe import CALLOUTS_CSV, CalloutsFile
        if not renames or not self._scan_dir:
            return
        path = os.path.join(self._scan_dir, CALLOUTS_CSV)
        if words:                                       # PAD-2337: typed now, so they are this recording's
            from ...core import caption_words
            caption_words.mark(self._scan_dir, [os.path.join(self._scan_dir, *r.split("/")) for r in words])

        def lost(rel, typed):
            parts = name_memory.split_decode_name(rel.rpartition("/")[2])
            return bool(parts and parts[1] and typed and typed != parts[1])
        try:
            if os.path.isfile(path):
                callouts = CalloutsFile(path)
            elif any(lost(r, t) for r, t in (words or {}).items()):
                callouts = CalloutsFile.empty(path)
            else:
                return
            if any(self._callouts_from_names(
                    callouts, renames.values(), words)):
                callouts.save()
        except (OSError, ValueError, csv.Error) as e:
            self.log("Replace Audio: renamed the sound, but couldn't update "
                     "%s (%s)." % (CALLOUTS_CSV, e), "error")

    # ------------------------------------------------------------------
    # PAD-1069: comments on sounds, kept in callouts.csv
    # ------------------------------------------------------------------
    def _load_comments(self):
        """``{rel: comment}`` from the comment column of the project's
        callouts.csv (each row finds its sound by :meth:`_callout_finder`),
        read again only when the file or the sounds have changed."""
        from ...core.transcribe import CALLOUTS_CSV, COMMENT, CalloutsFile
        path = os.path.join(self._scan_dir or "", CALLOUTS_CSV)
        try:
            st = os.stat(path) if self._scan_dir else None
        except OSError:
            st = None
        sig = (path, st and st.st_mtime_ns, st and st.st_size,
               hash(frozenset(self._by_rel)))
        if sig == self._comments_sig:
            return self._comments
        self._comments_sig, self._comments = sig, {}
        if st is None or not self._by_rel:
            return self._comments
        try:
            callouts = CalloutsFile(path)
        except (OSError, ValueError, csv.Error):
            return self._comments
        if callouts.key(COMMENT) is None:
            return self._comments
        find = self._callout_finder(callouts)
        seen = set()
        for row in callouts.rows:
            rel = find(row)
            if rel is None or rel in seen:
                continue
            seen.add(rel)
            note = " ".join(callouts.get(row, COMMENT).split())
            if note:
                self._comments[rel] = note
        return self._comments

    @rpc
    def comments_from_callouts(self):
        """PAD-1246: More > Update comments from callouts.csv…: take every
        sound's comment from the comment column of the project's callouts.csv
        as it is now (filled in by hand, in a spreadsheet or by an LLM), each
        row finding its sound by folder + file or its idx number like Rename
        from callouts.csv.  Names, types and the other columns are left as
        they are.  Says how many comments came in, changed or went."""
        from ...core.transcribe import CALLOUTS_CSV, COMMENT, CalloutsFile
        title = "Update comments from callouts.csv"
        if not self._slots or not self._scan_dir:
            compat.messagebox.showinfo(
                title, "Scan an assets folder first — the audio table is "
                       "empty.")
            return False
        path = os.path.join(self._scan_dir, CALLOUTS_CSV)
        if not os.path.isfile(path):
            compat.messagebox.showinfo(
                title, "This project has no %s yet.\n\nAuto-name call-outs on "
                       "the Extract tab writes one, and so does a comment typed "
                       "in Audio Properties." % CALLOUTS_CSV)
            return False
        try:
            callouts = CalloutsFile(path)
        except (OSError, ValueError, csv.Error) as e:
            compat.messagebox.showerror(title, "Couldn't read %s:\n%s"
                                        % (CALLOUTS_CSV, e))
            return False
        if callouts.key(COMMENT) is None:
            compat.messagebox.showinfo(
                title, "%s has no comment column.\n\nAdd a column headed "
                       "\"comment\" and put each sound's note on its row, then "
                       "press this again." % CALLOUTS_CSV)
            return False
        shown = dict(self._comments)
        self._comments_sig = None            # read the file whatever it says
        now = dict(self._load_comments())
        find = self._callout_finder(callouts)
        unmatched = sum(1 for r in callouts.rows
                        if callouts.get(r, COMMENT) and callouts.get(r, "file")
                        and find(r) is None)
        added = sum(1 for r in now if r not in shown)
        changed = sum(1 for r in now if r in shown and shown[r] != now[r])
        cleared = sum(1 for r in shown if r not in now)
        self._refresh_list()
        parts = [("%d new" % added) if added else "",
                 ("%d changed" % changed) if changed else "",
                 ("%d cleared" % cleared) if cleared else ""]
        parts = [p for p in parts if p]
        msg = ("%d sound(s) have a comment from %s." % (len(now), CALLOUTS_CSV)
               if now else "%s gives no sound a comment." % CALLOUTS_CSV)
        msg += (" Since the list last showed them: %s." % ", ".join(parts)
                if parts else " The list already showed every one of them.")
        if unmatched:
            msg += ("\n\n%d row(s) with a comment name a sound this project "
                    "doesn't have." % unmatched)
        if now and self._show_comments_pref() is False:
            msg += ("\n\nTick Show comments in the toolbar to see the Comment "
                    "column.")
        self.log("Replace Audio: comments from %s: %d sound(s)%s."
                 % (CALLOUTS_CSV, len(now),
                    (" (" + ", ".join(parts) + ")") if parts else ""), "info")
        compat.messagebox.showinfo(title, msg)
        return True

    @rpc
    def set_comment(self, rel, text):
        """The comment on sound *rel* (Audio Properties): saved in the
        comment column of the project's callouts.csv, the column added and
        the sound given a row when it has none (the file made when the
        project has none).  Blank clears it."""
        from ...core import name_memory
        from ...core.transcribe import CALLOUTS_CSV, COMMENT, CalloutsFile
        slot = self._by_rel.get(rel)
        if slot is None or not self._scan_dir:
            return False
        text = " ".join(str(text or "").split())
        if text == self._load_comments().get(rel, ""):
            return True
        path = os.path.join(self._scan_dir, CALLOUTS_CSV)
        try:
            callouts = (CalloutsFile(path) if os.path.isfile(path)
                        else CalloutsFile.empty(path))
            if callouts.key(COMMENT) is None:
                callouts.fields.append(COMMENT)
            key = callouts.key(COMMENT)
            find = self._callout_finder(callouts)
            row = next((r for r in callouts.rows if find(r) == rel), None)
            if row is None:
                parts = name_memory.split_decode_name(rel.rpartition("/")[2])
                row = self._new_callout_row(callouts, rel,
                                            parts[1] if parts else "")
                callouts.rows.append(row)
            row[key] = text
            callouts.save()
        except (OSError, ValueError, csv.Error) as e:
            compat.messagebox.showerror(
                "Audio Properties",
                "Couldn't save the comment in %s:\n%s" % (CALLOUTS_CSV, e))
            return False
        self.log("Replace Audio: %s %s (%s)" % (
            rel, ("comment: " + text) if text else "comment cleared",
            CALLOUTS_CSV), "info")
        self._refresh_list()
        return True

    @rpc
    def update_callouts(self):
        """More > Update callouts.csv from the names…: write the names the
        sounds have now (renamed in Audio Properties, or by Rename from
        callouts.csv) into the project's callouts.csv, the reverse of Rename
        from callouts.csv, so the work survives a fresh extract or a share.
        A row for a sound that is gone stays as it was; a named sound with no
        row gets one; the file is made when the project has none."""
        from ...core.transcribe import CALLOUTS_CSV, CalloutsFile
        title = "Update callouts.csv"
        if self._running():
            return False
        if not self._slots or not self._scan_dir:
            compat.messagebox.showinfo(
                title, "Scan an assets folder first — the audio table is "
                       "empty.")
            return False
        path = os.path.join(self._scan_dir, CALLOUTS_CSV)
        try:
            callouts = (CalloutsFile(path) if os.path.isfile(path)
                        else CalloutsFile.empty(path))
        except (OSError, ValueError, csv.Error) as e:
            compat.messagebox.showerror(title, "Couldn't read %s:\n%s"
                                        % (CALLOUTS_CSV, e))
            return False
        updated, added = self._callouts_from_names(callouts)
        if not updated and not added:
            compat.messagebox.showinfo(
                title, "%s already has every sound's name." % CALLOUTS_CSV)
            return True
        if not compat.messagebox.askyesno(
                title, "Write the names the sounds have now into %s?\n\n"
                       "%d row(s) get their sound's new name and %d named "
                       "sound(s) get a row. Rows for sounds this project "
                       "doesn't have are kept as they are."
                       % (CALLOUTS_CSV, updated, added)):
            return False
        try:
            callouts.save()
        except OSError as e:
            compat.messagebox.showerror(title, "Couldn't write %s:\n%s"
                                        % (CALLOUTS_CSV, e))
            return False
        self.log("Replace Audio: %s: %d row(s) updated, %d added."
                 % (CALLOUTS_CSV, updated, added), "success")
        compat.messagebox.showinfo(
            title, "Updated %d row(s) and added %d.\n\n%s" % (
                updated, added, os.path.normpath(path)))
        return True

    # ------------------------------------------------------------------
    # Save settings to a file / Load settings from a file (PAD-300)
    # ------------------------------------------------------------------
    def _settings_dir(self):
        folder = self._assets()
        if self._scan_dir and folder and self._norm(self._scan_dir) == self._norm(folder):
            return self._scan_dir
        return ""

    @rpc
    def settings_save(self):
        """More > Save settings to a file...: this tab's picks and options
        (not the files) in one small file.  Returns its path, or None."""
        from .. import tab_settings_ui
        folder = self._settings_dir()
        return tab_settings_ui.save_media(self, "audio", folder, bool(folder),
                                          self._save_staged_changes)

    @rpc
    def settings_load(self, path=None):
        """More > Load settings from a file...: merge a saved settings file
        into this project and re-scan."""
        from .. import tab_settings_ui
        return tab_settings_ui.load_media(
            self, "audio", self._settings_dir(), set(self._by_rel),
            self._running(), self._save_staged_changes,
            self._u_rescan, path)

    # ------------------------------------------------------------------
    # Export CSV
    # ------------------------------------------------------------------
    @rpc
    def export_csv(self):
        if not self._slots:
            compat.messagebox.showinfo(
                "Export CSV",
                "Scan an assets folder first — the audio table is empty.")
            return False
        path = self._ask_path(
            "save", "audio_csv", "Save audio table as CSV",
            initialfile="audio_slots.csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
            defaultextension=".csv")
        if not path:
            return False
        _cat_key = self._cat_key_fn()
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                uses = self._uses
                w.writerow(["Original Track", "Length", "Format", "Type",
                            "Replacement", "Changed On Disk", "Loop",
                            "Full Length", "Level dB"]
                           + (["Game Sound Requests"] if uses is not None
                              else []) + ["Comment"])
                comments = self._load_comments()
                for s in sorted(self._slots, key=lambda q: q.rel_path):
                    rel = s.rel_path
                    row = [
                        rel, s.duration_str(), s.format_summary(),
                        _CAT_DISP.get(_cat_key(s), "Other"),
                        self._assign.get(rel, ""),
                        "yes" if rel in self._changed else "",
                        "yes" if self._loop.get(rel) else "",
                        "yes" if self._keep.get(rel) else "",
                        self._level.get(rel, "") or "",
                    ]
                    if uses is not None:
                        u = uses.get(rel)
                        row.append("" if u is None else " ".join(
                            "#%d" % r for r, _n in u) or "none")
                    row.append(comments.get(rel, ""))
                    w.writerow(row)
        except OSError as e:
            compat.messagebox.showerror("Export CSV",
                                        "Couldn't write the CSV:\n%s" % e)
            return False
        self.log("Audio table exported: %d slot(s) → %s"
                 % (len(self._slots), os.path.normpath(path)), "success")
        return True

    # ------------------------------------------------------------------
    # Advanced… and Profile vs stock (Stern)
    # ------------------------------------------------------------------
    @rpc
    def advanced_get(self):
        cfg = dict(ADV_DEFAULTS)
        # only the options the dialog has: an "audio_grow" an older
        # settings.json carries is gone with its checkbox (PAD-843)
        cfg.update({k: v for k, v in self._advanced.items()
                    if v is not None and k in ADV_DEFAULTS})
        own = getattr(self, "_adv_own", False)
        cfg["loudness"] = audio_balance.level_how(self._advanced, own=own)
        if cfg.get("head_mode") not in dict(HEAD_CHOICES):
            cfg["head_mode"] = "encode"
        if cfg.get("leadout") not in dict(LEADOUT_CHOICES):
            cfg["leadout"] = "silence"
        cfg["loudness_db"] = cfg.get("loudness_db") or 0
        cfg["slot_seed_db"] = cfg.get("slot_seed_db") or 65
        cfg["experiment_idxs"] = str(cfg.get("experiment_idxs") or "")
        full = getattr(self, "_adv_full", True)
        return {"cfg": cfg, "defaults": dict(ADV_DEFAULTS), "full": full,
                "own": own,
                "loudness": [{"value": k, "label": v}
                             for k, v in (LOUDNESS_CHOICES_OWN if own
                                          else LOUDNESS_CHOICES)],
                "head": [{"value": k, "label": v} for k, v in HEAD_CHOICES],
                "leadout": [{"value": k, "label": v}
                            for k, v in LEADOUT_CHOICES]}

    @rpc
    def advanced_set(self, cfg):
        """OK in Advanced Audio Options (the Tk dialog's ``_collect``)."""
        cfg = dict(cfg or {})

        def num(v, lo, hi, dflt):
            try:
                v = float(v)
            except (TypeError, ValueError):
                return dflt
            return int(min(max(v, lo), hi))

        idxs = ",".join(t.strip() for t in
                        str(cfg.get("experiment_idxs") or "")
                        .replace(";", ",").split(",")
                        if t.strip().isdigit())
        loud = cfg.get("loudness")
        if loud not in dict(LOUDNESS_CHOICES_OWN):
            loud = "match"
        if (loud == "full" and not getattr(self, "_adv_own", False)
                and audio_balance.level_how(self._advanced) == "own"):
            # Spike 2 and Spike 3 show the other makers' "own" as full scale:
            # OK on their dialog leaves it alone
            loud = "own"
        out = {
            "head_mode": cfg.get("head_mode") if cfg.get("head_mode")
            in dict(HEAD_CHOICES) else "encode",
            "leadout": cfg.get("leadout") if cfg.get("leadout")
            in dict(LEADOUT_CHOICES) else "silence",
            "previews": bool(cfg.get("previews")),
            "experiment_idxs": idxs,
            "slot_seed": bool(cfg.get("slot_seed")),
            "slot_seed_db": num(cfg.get("slot_seed_db"), 40, 90, 65),
            "loudness": loud, "loudness_v": audio_balance.HOW_VERSION,
            "loudness_db": num(cfg.get("loudness_db"), -12, 12, 0),
        }
        self._advanced = out
        cb = self.window.cb.get("on_audio_advanced_change")
        if cb is not None:
            cb(dict(out))
        try:
            self._load_rep_pane(self._current_rel)
        except Exception:                               # noqa: BLE001
            pass
        self._refresh_adv_marker()
        return True

    @rpc
    def profile(self):
        assets = self._scan_dir
        if not assets:
            compat.messagebox.showinfo(
                "Profile vs stock",
                "Scan an extract folder on the Audio tab first. The report "
                "measures the sounds in that folder.")
            return False
        cb = self.window.cb.get("on_audio_profile")
        if cb is not None:
            cb(assets)
        return True

    # ------------------------------------------------------------------
    # column widths: the ones the user drags, kept in settings.json under
    # column_widths["audio_cols"]; the page fits or stretches the others
    # ------------------------------------------------------------------
    _WIDTHS_KEY = "audio_cols"
    #: The keys earlier builds saved under; dropped on the next save.  Until
    #: then "audio" still counts, unless it holds every one of
    #: _ZOOMED_WIDTHS: away from 100 % app zoom each drag saved every column,
    #: wider or narrower each time (PAD-2442), so that set is no layout
    #: anybody chose.
    _OLD_WIDTHS_KEYS = ("audio", "audio_web")
    _ZOOMED_WIDTHS = {"#0", "org", "len", "fmt", "type", "rep"}
    #: Each column's Tk ``minwidth`` (``_build_audio_tab``): a saved width
    #: never shows narrower than the Tk tree let it be dragged.
    _MIN_WIDTHS = {"#0": 80, "len": 66, "fmt": 104, "rep": 110, "loop": 40,
                   "keep": 40, "type": 64, "lvl": 58, "cm": 90, "org": 58, "mark": 58, "voice": 64,
                   "rq": 58}

    def _all_widths(self):
        s = getattr(self.app, "_settings", None) if self.app else None
        widths = (s or {}).get("column_widths")
        if not isinstance(widths, dict):
            widths = getattr(self, "_widths_local", None)
        if not isinstance(widths, dict):
            widths = dict(self.window.cb.get("initial_column_widths") or {})
        return widths

    @staticmethod
    def _width_ok(v):
        return (isinstance(v, (int, float)) and not isinstance(v, bool)
                and 20 <= v <= 4000)

    def _kept_widths(self, allw):
        got = allw.get(self._WIDTHS_KEY)
        if isinstance(got, dict):
            return dict(got)
        old = allw.get(self._OLD_WIDTHS_KEYS[0])
        if not isinstance(old, dict) or self._ZOOMED_WIDTHS <= set(old):
            return {}
        return dict(old)

    def _saved_widths(self):
        try:
            got = self._kept_widths(self._all_widths())
        except Exception:                               # noqa: BLE001
            got = {}
        # Tk restored any positive width and let minwidth hold the floor
        return {k: min(max(int(v), self._MIN_WIDTHS[k]), 4000)
                for k, v in got.items()
                if k in self._MIN_WIDTHS and isinstance(v, (int, float))
                and not isinstance(v, bool) and v > 0}

    @rpc
    def save_widths(self, widths):
        """The columns a header drag set (the dragged one, and Original
        Track held in place), merged into the saved ones."""
        changed = {str(k): int(round(v)) for k, v in (widths or {}).items()
                   if str(k) in self._MIN_WIDTHS and self._width_ok(v)}
        if not changed:
            return False
        allw = dict(self._all_widths())
        allw[self._WIDTHS_KEY] = {**self._kept_widths(allw), **changed}
        for old in self._OLD_WIDTHS_KEYS:
            allw.pop(old, None)
        self._widths_local = allw
        cb = self.window.cb.get("on_column_widths_change")
        if cb is not None:
            cb(allw)
        self.set(widths=self._saved_widths())
        return True

    # ------------------------------------------------------------------
    # PAD-2280: the list while the Extract still runs (live_extract.py)
    # ------------------------------------------------------------------
    LIVE_KIND = "audio"
    LIVE_COUNTS = True

    def _live_path(self):
        return self._assets()

    def _live_pick(self, rel):
        return self._assign.get(rel)

    def _live_slot(self, row):
        from ...core.audio import AudioInfo
        from ...core.audio_slots import AudioSlot
        path = os.path.join(self._assets(), *row.rel.split("/"))
        return AudioSlot(rel_path=row.rel, abs_path=path,
                         ext=os.path.splitext(row.rel)[1].lower(),
                         info=AudioInfo(path, duration=row.duration or 0.0),
                         size=row.size or 0)

    def _live_info(self, path):
        from ...core.audio import detect_audio_info
        return detect_audio_info(path)

    def _live_fill(self, rel, size, info, side):
        slot = self._by_rel.get(rel)
        if slot is None:
            return
        slot.planned, slot.size, slot.info = False, size, info
        i = self._row_index.get(rel)
        if i is not None:
            self.patch_item("rows", i, len=slot.duration_str(),
                            **dict({"w": False}, **self._fmt_cells(slot)))
        if rel == self._current_rel:
            self._pane_load("orig", slot.abs_path, slot.duration,
                            autoplay=(side == "orig"), base="Original", rel=rel)
            self._publish_cur()


TAB = AudioTab
