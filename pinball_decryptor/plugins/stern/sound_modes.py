"""MUSIC MODES (PAD-494): one card, several sets of sounds; the operator's MUSIC MODE picks the set.

A tester rebuilding Godzilla kept an "Orchestral Edition" and a "Standard Edition" of every card
and asked instead for "multiple audio files slotted into the same replacement" - Slot A, B, C - and
"a service menu setting [that] allows the user to select a MUSIC MODE", the modes "custom titled
by the user"; then, once it shipped, "need at least 4" and more on demand. The Audio tab gives a
sound files for modes 2 to :data:`MAX_MODES` beside its own (mode 1: the sound the slot plays
today, its replacement or the stock one; :data:`SHOWN_MODES` are offered before the user adds
more), the project names the modes (``.staged_changes.json`` ``sound_modes``: ``{"names": [...],
"slots": {rel: {"2": file, "3": file}}, "levels": {rel: {"2": dB}}}``; unnamed ones are
"Standard", "Custom A"...), and a Write does three things:

1. each mode file is made into its slot's own format (the conversion a replacement gets,
   :func:`core.audio_slots.stage_replacement` against the slot's pristine sound) and goes into
   the sound bank as a record of its own: a grown copy of a record the project does not touch
   (a HOST), left un-pointed, so nothing the game plays names it (the engine's forced grows, the
   path the modes' own sounds take); its loudness is matched to the SLOT's, as a replacement's is,
   then moved by the mode file's OWN loudness offset (``levels``; the Audio tab's "Loudness for
   this clip" while that file is in the Replacement pane). The slot's own offset is its own
   sound's: "the individual loudness setting [should be] specific to mode files", the tester
   asked, once a level set on a stock song for its mode files read as a level on the stock song.
   A project saved before mode files had their own (no ``levels`` key) gives each one its slot's
   offset, as those builds did. One file in several modes of a slot at one level is one record. A
   file longer than its slot's sound is cut
   to that length unless the build may keep replacements whole ("Allow replacements longer or shorter than
   the original"), as a replacement is;
2. the operator menu gets MUSIC MODE (:mod:`.menu_settings`: Audio Content, the modes' names in
   its help line, values 1..n; PAD-724: on the 21 games whose Adjustments are Standard and Feature
   Adjustments, the last rows of Standard Adjustments, where the DMD shows no help line);
3. ``sounds.cfg`` beside the mode runtime names, for every sound id of the game that plays a slot
   with a mode file, that mode's DESCRIPTOR - the game's own script for the sound, naming the
   mode's record and declaring the mode file's own length - and where the setting's value lives.
   The runtime (pad_mode_runtime.c "music modes") hands the game those bytes whenever the setting
   says that mode (emulator-proven on Godzilla Premium/LE 1.16: Music Mode set to 2 in the menu,
   and the game's music request played the mode's record; PAD-724: on the latest build of every
   Spike 2 game, each port naming its game's resolver as ``site sound_resolve``). A sound id plays one line per mode,
   every slot of that mode it plays swapped in it. A slot the game plays as the OPENING part of
   a song in parts (Godzilla's "SE GZ MX TUNE 16": idx 2241's 9.6 s, then the unnamed idx 799,
   looped; PAD-511, where the tester heard their file's first seconds and then the game's own
   song) gets a descriptor that plays the mode's record in place of the whole song, once or looped
   as the song was, and the song's length is its file's room. So do the sound ids that play that
   song without its opening ("SE GZ MX TUNE 16 NO INTRO": idx 799 alone).

It rides the modes' delivery (the runtime, its port and the cfg on p2), so it needs an image
file and a host that can add files to one, and it grows the game program, so an image build.

SOUNDS IN TURN (PAD-565): an owner asked "is it possible to assign two other sounds to a single
sound and play them alternately?". A slot can also have more files that the game plays IN TURN
with its own (``turns``: ``{rel: [file 2, file 3, ...]}``, at most :data:`TURN_MAX` in all, its
own one included): each time the game starts that sound it plays the next one, its own sound (or
its replacement) first, then file 2, file 3... and round again. They take the music modes' road
whole: each one is a record of its own made the same way, under a pseudo mode
(:func:`turn_mode`: :data:`TURN_BASE` + k, never a menu value), and ``sounds.cfg`` names its
record key on a ``turn`` line beside the slot's own (pad_mode_runtime.c "sounds in turn": the
game's record lookup, ``site sound_lookup``, gets the next key each time it looks the slot up). A
file plays for as long as its slot's sound, so each one is cut to that length. No setting goes in the menu for them.
While a music mode gives the slot a file of its own, that file plays every time (its descriptor
names that file's record, not the slot's).

IN A MUSIC MODE (PAD-638, round 3: "can a set of random variants be assigned to an audio mode
slot?"): a slot's file for music mode m can have files in turn (or at random) of its own
(``mode_turns``: ``{rel: {m: [file 2, ...]}}``, ``mode_random``: ``{rel: [m, ...]}``,
``mode_turn_levels``: ``{rel: {m: {k: dB}}}``). Mode m's descriptors name the mode file's own new
record, so the game looks THAT record's key up while the setting says m: its ``turn`` / ``random``
lines name that key, and the runtime swaps it as it does a slot's (no runtime change). Each is cut
to its mode file's length (the descriptor declares it). PAD-1005: a mode file in a sound bank is
reached by a bank sound id, not its key, so its own files in turn go into banks with it, each a bank
sound id of its own (``tsid`` lines with a 6th field, m, and a key of their own,
:func:`mode_turn_key`): the play worker turns them, in mode m alone. A set one of which has to stay
in image.bin all stays there (an owner's seven multiball tracks with three songs at random each
were refused when the fourteen others filled image.bin).

AT RANDOM (PAD-638): an owner asked for "random audio variants ... like a jukebox". A slot with
files in turn can play them AT RANDOM instead (``random``: ``[rel, ...]``, slots with files in
turn only): each play picks any of its files but the one it played last. The same files, records
and lines; ``sounds.cfg`` adds a ``random`` line naming the slot's record key (pad_mode_runtime.c
"AT RANDOM").

IN A SOUND BANK (PAD-608): a file goes into a sound bank of the app's own (``image-scNN.bin``,
PAD-595), as the modes' own sounds and the longer replacements do: since PAD-749 every file a bank
can hold, even while ``image.bin`` has room (the game holds ``image.bin`` in memory for good and a
bank only while it plays), a file with files in turn of its own with them (PAD-1005). The game
plays a bank's sound only under a sound id of the bank's own (it streams from the file of the id's
category), so such a file gets one bank sound id for every game sound id that plays its slot, each
with that game id's descriptor naming the bank's record, and ``sounds.cfg`` says which (``bsid``
for a mode's file, ``tsid`` for a file in turn): the runtime points the game's sound requests at
the bank's ids when the setting (or the turn) wants that file (pad_mode_runtime.c "IN A SOUND
BANK"). The card's record names such a file's record as ``<bank>:<record>``, and an extract of the
card decodes that bank to bring it back. PAD-791: a slot the game plays in parts (Iron Maiden's
intro, song and outro sequences and medleys: a sound id that plays the slot with other records) can
go too: a bank sound id's descriptor names only records of its own bank, so the file's bank gets a
copy of every other record those sound ids play (the game's own, or the user's replacement), and
files one sound id plays together in one mode (a medley's two songs) share a bank; each (mode, sound
id) gets its own bank sound id there, on the same ``bsid`` lines.

ATTRACT FLIPPER SOUNDS (PAD-641): an owner noticed every other Spike 2 game plays a sound or a
callout when a flipper button is pressed in attract mode, and James Bond plays none (measured in the
emulator: Godzilla LE 1.16 plays its request 64, Bond LE 1.06 nothing in 8 presses), and asked to add
a few. The project lists its own files (``attract``: ``[file 1, file 2, ...]``, at most
:data:`ATTRACT_MAX`); a press of either flipper button in attract plays the next of them, in turn.
The game has no sound for that, so the files ride a CARRIER, a request the game never plays (the
modes' own calls' road, :mod:`.mode_sounds`): each is a record of its own, made as a file in turn
is (a grown copy of a host record; PAD-809: whole, not cut to the carrier's length, which a swapped
record plays past) under a pseudo mode
(:func:`attract_mode`) on the carrier's slot, and ``sounds.cfg`` names the carrier, its record's
key, the flipper buttons' switch ids and each file's record key and length (``attract`` /
``afile`` lines). The runtime (pad_mode_runtime.c "attract flipper sounds") hooks the framework's
switch drain and plays the carrier with the next file's key swapped in at the game's record lookup,
only while the game's mode mask says attract, and not while the last one still plays.

SOUNDS ON SHOTS IN THE GAME'S MODES (PAD-945): a tester on Venom asked to put "unused game's
sounds on shots that don't have sound requests" in one of the game's modes (Grendel Mode). The
project lists rows (``shots``: ``[{"mode", "mode_name", "switch", "switch_name", "file"}, ...]``, at
most :data:`SHOT_MAX`): while the game's mode ``mode`` (an id the card's port names, ``text
block_name_<id>``) runs, a press of switch ``switch`` plays ``file``. The game has no sound there, so
the files ride a carrier as the flipper buttons' sounds in attract do (another request the game never
plays): each a record of its own under a pseudo mode (:func:`shot_mode`) on the carrier's slot, played
whole, and ``sounds.cfg`` names the carrier and its record's key (``gshot``) and, per file, the mode,
the switch, its record's key and its length (``gsfile``). The runtime (pad_mode_runtime.c "a sound on a
shot") hooks the framework's switch drain and plays the carrier with the file's key swapped in, only
in a game while that mode's own ACTIVE virtual says it runs, and not while the last one still plays.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import struct
from dataclasses import dataclass, field

from . import menu_settings as _MS

#: the project sidecar's key: ``{"names": [name, ...], "slots": {rel: {"2": file, "3": file}},
#: "levels": {rel: {"2": dB}}}``
STAGED_KEY = "sound_modes"
#: a mode file's loudness offset, as the per-clip one: whole dB, at most this far either way
LEVEL_MAX = 12
#: how many modes a project may have (mode 1 is the card's own sounds). The tester asked for "at
#: least 4" and room for more; the runtime and the menu setting both take 8
MAX_MODES = 8
#: how many the Audio tab offers before the user adds more
SHOWN_MODES = 4
#: PAD-641: the most files the flipper buttons play in attract, and the pseudo mode file k of them
#: is built under (:func:`attract_mode`; above :data:`TURN_BASE`, so the build treats it as a file in
#: turn: matched to the carrier's loudness; PAD-809: never cut to the carrier's length)
ATTRACT_MAX = 16
#: PAD-641 round 2: the times the Audio tab offers between two of them, in seconds (0: any time, once
#: the last one has played), the owner's "only allow playing the flipper sounds every so often like 30
#: seconds"; a project's own value is kept within 0..ATTRACT_GAP_MAX
ATTRACT_GAPS = (0, 10, 30, 60, 120, 300)
ATTRACT_GAP_MAX = 3600
ATTRACT_BASE = 200
#: PAD-645: the pseudo file the build adds after them, a short silence: the game's own sound at the
#: press plays it instead (``aquiet`` in sounds.cfg), so only the project's file is heard
ATTRACT_QUIET = ATTRACT_MAX + 1
ATTRACT_QUIET_SECONDS = 0.1
#: the runtime's table, beside mode.so on p2 (pad_mode_runtime.c SNDM_FILES)
CFG_NAME = "sounds.cfg"
#: PAD-995: the most of a descriptor the runtime holds for a mode's sound line
#: (pad_mode_runtime.c SNDM_DESC): a call's whole script is 94 bytes on Godzilla
RUNTIME_DESC = 96
#: ``PAD_STERN_SOUND_MODES=0`` leaves every mode file out of a build
GATE_ENV = "PAD_STERN_SOUND_MODES"
#: where the converted mode files are kept between builds, in the project
CACHE_DIR = os.path.join(".write_cache", "sound_modes")
#: ``<game>-<version>`` of the builds where the swap and the menu setting were SEEN working
#: (emulator: the setting on Audio Content, set in the menu, the game playing the mode's record).
#: PAD-724: the latest build of every Spike 2 game (:data:`.menu_settings.PROVEN`; each port names
#: its game's ``sound_resolve``)
PROVEN = _MS.PROVEN
#: PAD-565: the most files one sound plays in turn, its own one included (pad_mode_runtime.c
#: SNDT_MAX), and the pseudo mode file k of them is built under (:func:`turn_mode`)
TURN_MAX = 16
TURN_BASE = 100
#: PAD-638: music mode m's file k in turn is built under pseudo mode MODE_TURN_BASE + m * 20 + k
#: (:func:`mode_turn`; above :data:`TURN_BASE`, so the build treats it as a file in turn)
MODE_TURN_BASE = 1000
#: PAD-685: the jukebox's song k (1..) is built under pseudo mode JUKE_BASE + k (:func:`juke_mode`;
#: above :data:`TURN_BASE`, so the build treats it as a file in turn, matched to its slot's loudness -
#: but never cut: the game plays a song whole, :mod:`.jukebox`)
JUKE_BASE = 5000
#: PAD-945: the sound on a shot k (1..) is built under pseudo mode SHOT_BASE + k (:func:`shot_mode`;
#: above :data:`TURN_BASE`, so the build treats it as a file in turn, matched to the carrier's loudness -
#: but never cut, as a flipper sound in attract is not); between the music modes' own files in turn
#: (up to MODE_TURN_BASE + 8 * 20 + 16) and the jukebox
SHOT_BASE = 3000
#: PAD-945: the most sounds on shots a project may have (pad_mode_runtime.c GMS_FILES)
SHOT_MAX = 32
#: PAD-945 round 2 (the tester: Grendel Mode's roving lit shots come in four colors, one per attack level): a
#: row may ask for its shot's insert to be lit, in any color or in one of these, as the game shows it at the
#: hit. The index is the runtime's class (pad_mode_runtime.c GMS_*: 0 any time, 1 lit, 2.. a color)
SHOT_LIT = ("", "lit", "white", "red", "orange", "yellow", "green", "cyan", "blue", "purple")


def shot_lit_words(lit):
    """How a row's condition reads: "" (any hit), "lit", "lit blue"."""
    return "" if not lit else "lit" if lit == "lit" else "lit " + lit
#: PAD-565: ``<game>-<version>`` of the builds where the sounds in turn were SEEN working: the
#: LATEST build of every Stern Spike 2 game in the image library (David: "just the latest
#: versions"), each swept in the emulator (an override set built by Write's own code, the slot's
#: request fired six times, the files heard in the order the runtime picked them; work/artifacts/
#: PAD-565/emulator/sweep; Avengers Infinity Quest Pro 1.10 by the same sweep once PAD-481 let its
#: sound bank be rewritten). They need only the record lookup, not the resolver or the menu setting.
#: Not here: every build older than its game's latest.
TURN_PROVEN = frozenset({
    # PAD-2185 2026-12-16 (turnjob.sh, sets built by engine.write_overrides, stock 1.17 cards, rig at 1x): LE idx 25 and Pro
    # idx 2174 fired six times; the runtime played files 1 2 3 1 2 3 and the recording held 500 / 1000 / 2000 Hz in that
    # order, each at its fire (turncheck's 1.6 s cut spans the next tone there: the capture leaves out the silence)
    "godzilla_le-1.17", "godzilla_pro-1.17",
    # PAD-1555 2026-11-25 (newbuild/turnjob.sh + turncheck.py; sets built by engine.write_overrides: a slot one request
    # plays alone replaced by a 500 Hz tone, its files 2 and 3 in turn 1000 / 2000 Hz in the app's sound bank; the
    # request fired six times in attract): the tone after each fire was the file the runtime said it played, in turn;
    # each in its game's earlier build's place (the latest build only)
    "king_kong_le-1.01", "avengers_infinity_le-1.12", "avengers_infinity_pro-1.12", "foo_fighters_pro-1.05",
    "king_kong_pro-1.01", "metallica_spike-1.05",
    "foo_fighters_le-1.05",   # its slot (idx 450) runs 3.45 s: fired 5 s apart (a fire while it plays starts nothing)
    # D&D 1.11 in 1.10's place: its image.bin and its own bank fill the machine's memory (BANK_SONG_NO_ROOM), so Write
    # refuses the files of an audible slot ("too long for this card: it goes into a sound bank") on 1.11 exactly as it
    # does on 1.10 today (PAD-1555, the same one-slot build on both)
    "dungeons_and_dragons_le-1.11", "dungeons_and_dragons_pro-1.11",
    "aerosmith-1.16", "aerosmith_le-1.16", "batman-1.14",
    "beatles-1.29", "deadpool_le-1.16", "deadpool_pro-1.16", 
    "elvira3-1.13", "godzilla_le-1.16", "godzilla_pro-1.16", "guardians-1.15",
    "guardians_le-1.15", "iron_maiden_le-1.18", "iron_maiden_pro-1.18", "james_bond_60th_le-1.11",
    "james_bond_le-1.06", "james_bond_pro-1.06", "jaws_le-1.02", "jaws_pro-1.02",
    "john_wick_le-1.02", "john_wick_pro-1.02", "jurassic_park_le-1.16", "jurassic_park_pro-1.16",
    "jurassic_park_the_pin-1.05", 
    "led_zeppelin_le-1.22", "led_zeppelin_pro-1.22", "mando_le-1.45", "mando_pro-1.45",
    "munsters_le-1.28", "munsters_pro-1.28", "rush_le-1.19",
    "rush_pro-1.19", "star_wars_elg-1.10", "star_wars_le-1.31", "star_wars_pro-1.31",
    "stranger_things-1.13", "stranger_things_le-1.13", "sword_of_rage_le-1.19",
    "sword_of_rage_pro-1.19", "turtles_le-1.59", "turtles_pro-1.59", "uncanny_xmen_le-0.98",
    "uncanny_xmen_pro-0.98", "venom_le-1.07", "venom_pro-1.07",
})

NO_TITLE = ("The app cannot tell which game this project is for, so it cannot give it a "
            "MUSIC MODE.")
NOT_PROVEN = ("Music modes are not offered on %s. They work on the latest version of each Stern "
              "Spike 2 game: update the machine's code to use them.")
#: PAD-724: the latest builds whose program cannot grow (:data:`.menu_settings.NO_ROOM`)
NO_ROOM = ("Music modes are not offered on %s: its game program has no room to grow, so its "
           "operator menu cannot take MUSIC MODE.")
#: PAD-1378: why a song of the game's own sound banks takes no file on a build with no room for a
#: bank of this app's beside them (:data:`BANK_SONG_NO_ROOM`)
NO_BANK_ROOM = ("On %s, a song of the game's music banks cannot have a file for another mode: the "
                "game's sound bank and its biggest music bank fill the machine's memory, so there is "
                "no room for the bank its files would play from.")
NOT_PROVEN_TURNS = ("Sounds in turn are not offered on %s. They work on the latest version of each "
                    "Stern Spike 2 game: update the machine's code to use them.")
NOT_SOUND = ("Only one of the game's own sounds (an idx file, or a song of its music banks: "
             "music_catNN_NNNN) can have a file for another mode.")
NOT_SOUND_TURN = ("Only one of the game's own sounds (an idx file, or a song of its music banks: "
                  "music_catNN_NNNN) can play files in turn.")
#: PAD-2587: :data:`NO_BANK_ROOM`, of files in turn
NO_BANK_ROOM_TURNS = ("On %s, a song of the game's music banks cannot play files in turn: the game's sound bank and "
                      "its biggest music bank fill the machine's memory, so there is no room for the files.")
#: PAD-641: why the flipper buttons cannot play sounds in attract on a build
NO_TITLE_ATTRACT = ("The app cannot tell which game this project is for, so it cannot give its flipper "
                    "buttons sounds in attract mode.")
NO_ATTRACT = ("Sounds for the flipper buttons in attract mode are not offered on %s: %s.")
#: PAD-945: why the game's modes cannot play sounds on shots on a build
NO_TITLE_SHOTS = ("The app cannot tell which game this project is for, so it cannot add sounds to "
                  "the shots of the game's modes.")
NO_SHOTS = "Sounds on the shots of the game's modes are not offered on %s: %s."

#: PAD-1068: or the Extract tab's Length-prefix names, ``audio/02m21s867 - idx0384 - music - ....wav``
_IDX_RE = re.compile(r"(?:^|/)(?:\d+m\d+s\d+ - )?idx(\d+)")
#: PAD-1358: a music bank's song, ``audio/music_cat02_0000 - name.wav`` (record 0 of image-sc02.bin)
_BANK_SLOT_RE = re.compile(r"(?:^|/)(?:\d+m\d+s\d+ - )?music_cat(\d+)_(\d+)", re.IGNORECASE)


class SoundModeError(ValueError):
    """Mode files a build cannot carry; the message says why."""


def enabled():
    return os.environ.get(GATE_ENV, "1") != "0"


@dataclass
class Modes:
    """A project's music modes: the names of modes 1..n, each slot's files for modes 2..n, and
    their loudness offsets (``None``: a project saved before mode files had their own, whose mode
    files take their slot's)."""
    names: list = field(default_factory=list)
    slots: dict = field(default_factory=dict)      # {rel: {mode: file}}
    levels: dict = field(default_factory=dict)     # {rel: {mode: dB}}, or None
    turns: dict = field(default_factory=dict)      # PAD-565: {rel: [file 2, file 3, ...]}
    random: set = field(default_factory=set)       # PAD-638: slots whose files in turn play at random
    turn_levels: dict = field(default_factory=dict)  # PAD-638: {rel: {k: dB}}, file k in turn's own
    #: PAD-638: a music mode's own files in turn: {rel: {m: [file 2, ...]}}, the slots' modes of
    #: them that play at random {rel: {m, ...}}, and their loudness {rel: {m: {k: dB}}}
    mode_turns: dict = field(default_factory=dict)
    mode_random: dict = field(default_factory=dict)
    mode_turn_levels: dict = field(default_factory=dict)
    #: PAD-1774: a mode file's own EQ (core.audio_eq, compact): {rel: {key: eq}}, keyed as the mod
    #: routes carry the file (:func:`eq_key`: "2" for mode 2's, "t3" for file 3 in turn, "m2t3" for
    #: mode 2's own file 3 in turn)
    eqs: dict = field(default_factory=dict)
    attract: list = field(default_factory=list)    # PAD-641: [file 1, file 2, ...]
    #: PAD-1781: each of them's own EQ (core.audio_eq, compact): {k: eq}, k its place in the list (1..)
    attract_eqs: dict = field(default_factory=dict)
    #: PAD-641 round 2: at least this many seconds from one of them to the next (0: any time)
    attract_gap: int = 0
    #: PAD-641: the carrier's slot the attract files are built on (a build sets it; never saved)
    attract_rel: str = ""
    #: PAD-641: the build's carrier for them: ``{"request", "slot", "switches"}`` (never saved)
    attract_plan: dict = field(default_factory=dict)
    #: PAD-645: the silence the build adds for the game's own sound at a press (a build sets it;
    #: never saved)
    attract_quiet: str = ""
    #: PAD-685: the jukebox's songs' audio files and the slot they are made like (a build sets them
    #: from :mod:`.jukebox`; never saved here)
    jukebox: list = field(default_factory=list)
    #: PAD-1781: each song's own EQ, in the order of :attr:`jukebox` (a build sets it; never saved here)
    juke_eqs: list = field(default_factory=list)
    juke_rel: str = ""
    #: PAD-685: the build's jukebox: ``{"box": jukebox.Jukebox, "prof": profile}`` (never saved)
    juke_plan: dict = field(default_factory=dict)
    #: PAD-945: sounds on shots in the game's modes (PAD-1781: a row's own EQ is its ``"eq"``): ``[{"mode", "mode_name", "switch",
    #: "switch_name", "file"}, ...]``
    shots: list = field(default_factory=list)
    #: PAD-945: the carrier's slot the files are built on, and the build's carrier ``{"request",
    #: "slot"}`` (a build sets them; never saved)
    shot_rel: str = ""
    shot_plan: dict = field(default_factory=dict)
    #: PAD-1114: the co-op intro's sound (a WAV the build takes out of the intro video, coop_play.intro_audio), the
    #: carrier's slot it is built on and the build's carrier ``{"request", "slot"}`` (a build sets them; never saved)
    intro: str = ""
    intro_rel: str = ""
    intro_plan: dict = field(default_factory=dict)
    #: PAD-1123: each co-op character's sound once picked, ``[(character number, WAV)]``, on the intro's carrier (a
    #: build sets them; never saved)
    picks: list = field(default_factory=list)
    #: PAD-1317: the co-op awards ceremony's music (a WAV, coop_play.ceremony_audio), on the intro's carrier (a build
    #: sets it; never saved)
    ceremony: str = ""
    #: PAD-1611: the co-op character select's music (a WAV, coop_play.select_audio), on the intro's carrier (a build
    #: sets it; never saved)
    select: str = ""
    #: PAD-1637: the co-op sounds' own files in music modes 2.., ``[(role, music mode, WAV)]`` (role: the pseudo mode
    #: of the sound in mode 1, :data:`INTRO_MODE` .. :data:`SELECT_MODE`), on the intro's carrier (a build sets them;
    #: never saved)
    coop_modes: list = field(default_factory=list)
    #: PAD-1637: the highest music mode a co-op sound has a file of its own for in the project (:func:`load` sets it
    #: from coop_play; never saved), so the card's MUSIC MODE offers it before a build has made the WAVs
    coop_top: int = 0
    #: PAD-1637: the highest music mode a game mode's own sound has a file for (:func:`load`; never saved), and
    #: whether this build carries any of them (the engine sets it once the modes' sounds are on the card)
    own_top: int = 0
    own_mm: bool = False
    #: PAD-1589: the spoken scores' number words, ``[(word number, WAV)]`` (accessibility.WORDS), on a carrier of their
    #: own: its slot and the build's carrier ``{"request", "slot"}`` (a build sets them; never saved)
    speak: list = field(default_factory=list)
    speak_rel: str = ""
    speak_plan: dict = field(default_factory=dict)
    #: PAD-1747: the attract items' sounds, ``[(sound id, WAV)]`` (attract_items.sound_id: the round's items 1..,
    #: the flipper code set's 65..), on a carrier of their own: its slot and the build's carrier ``{"request", "slot"}``
    #: (a build sets them; never saved)
    aclips: list = field(default_factory=list)
    aclip_rel: str = ""
    aclip_plan: dict = field(default_factory=dict)
    aclip_banked: dict = field(default_factory=dict)   # PAD-1797: {host idx: its sound bank entry}
    #: PAD-1908: a build's audio profiles (:mod:`.audio_profiles`, :func:`.audio_profiles.expand`): the card's own
    #: music modes before the profiles' sounds joined :attr:`slots` as combined modes (-1: not expanded), how many
    #: profiles it carries (0: none) and their names (never saved)
    music_n: int = -1
    profile_n: int = 0
    profile_names: list = field(default_factory=list)

    @property
    def coop(self):
        """PAD-1123: whether a build carries a co-op sound: the intro's, a character's once picked or (PAD-1317) the
        awards ceremony's music or (PAD-1611) the character select's."""
        return bool(self.intro or self.picks or self.ceremony or self.select or self.coop_modes)

    @property
    def any(self):
        """Whether a build has anything of these to carry: a music mode, a sound in turn or a
        sound for the flipper buttons in attract (PAD-945: or a sound on a shot in a game mode)."""
        return bool(self.count or self.slots or self.turns or self.attract or self.jukebox or self.shots or self.coop
                    or self.speak or self.aclips)

    @property
    def count(self):
        """How many modes the card offers: the highest mode a file is set for (2 or more), else 0
        (PAD-1908: once a build's audio profiles joined the slots, the music modes before them)."""
        if self.music_n >= 0:
            return self.music_n
        top = max((m for files in self.slots.values() for m in files), default=0)
        top = max([top, int(self.coop_top or 0), int(self.own_top or 0)]
                  + [int(m) for _r, m, _f in self.coop_modes])   # PAD-1637: co-op's and the game modes' own
        return top if top >= 2 else 0

    @property
    def swaps(self):
        """PAD-1908: whether the card swaps sounds by a setting: MUSIC MODE's, or AUDIO PROFILE's."""
        return bool(self.count or (self.profile_n > 1 and self.slots))

    def profile_of(self, mode):
        """PAD-1908: ``(profile, music mode)`` of a mode a build's audio profiles added (a combined mode, or a music
        mode's own file in turn of one), else ``None``."""
        m = int(mode)
        if is_mode_turn(m):
            m = mode_turn_of(m)[0]
        n = max(self.count, 1)
        if self.profile_n < 2 or not n < m < TURN_BASE:
            return None
        return (m - 1) // n + 1, (m - 1) % n + 1

    def name(self, mode):
        pm = self.profile_of(mode) if not is_mode_turn(mode) else None
        if pm:
            p, m = pm
            names = self.profile_names or []
            pn = names[p - 1] if 0 < p <= len(names) else "Profile %s" % chr(ord("A") + p - 1)
            return "%s, audio profile %d %s" % (self.name(m), p, pn) if self.count else "audio profile %d %s" % (p, pn)
        if is_juke(mode):
            return "jukebox"
        if is_shot(mode):
            return "on a shot"
        if is_attract(mode):
            return "in attract"
        if is_mode_turn(mode):
            return "%s, in turn" % self.name(mode_turn_of(mode)[0])
        if is_turn(mode):
            return "in turn"
        n = self.names[mode - 1] if 0 < mode <= len(self.names) else ""
        return " ".join(str(n or "").split()) or default_name(mode)

    def menu_names(self):
        """The names the menu's help line gives modes 1..count."""
        return [self.name(m) for m in range(1, self.count + 1)]

    def files(self):
        """``[(rel, mode, file)]``, in slot then mode order, then the sounds in turn (each under
        its pseudo mode, :func:`turn_mode`), then the flipper buttons' sounds in attract on the
        carrier's slot once a build has named it (:attr:`attract_rel`, :func:`attract_mode`)."""
        return ([(rel, m, f) for rel in sorted(self.slots) for m, f in sorted(self.slots[rel].items())]
                + [(rel, turn_mode(k), f) for rel in sorted(self.turns)
                   for k, f in enumerate(self.turns[rel], 2)]
                + [(rel, mode_turn(m, k), f) for rel in sorted(self.mode_turns)
                   for m in sorted(self.mode_turns[rel])
                   for k, f in enumerate(self.mode_turns[rel][m], 2)]
                + ([(self.attract_rel, attract_mode(k), f) for k, f in enumerate(self.attract, 1)]
                   if self.attract_rel else [])
                + ([(self.attract_rel, attract_mode(ATTRACT_QUIET), self.attract_quiet)]
                   if self.attract_rel and self.attract_quiet and self.attract else [])
                + ([(self.juke_rel, juke_mode(k), f) for k, f in enumerate(self.jukebox, 1)]
                   if self.juke_rel else [])
                + ([(self.shot_rel, shot_mode(k), r["file"]) for k, r in enumerate(self.shots, 1)]
                   if self.shot_rel else [])
                + ([(self.intro_rel, INTRO_MODE, self.intro)] if self.intro_rel and self.intro else [])
                + ([(self.intro_rel, INTRO_MODE + int(n), f) for n, f in self.picks] if self.intro_rel else [])
                + ([(self.intro_rel, CEREMONY_MODE, self.ceremony)] if self.intro_rel and self.ceremony else [])
                + ([(self.intro_rel, SELECT_MODE, self.select)] if self.intro_rel and self.select else [])
                + ([(self.intro_rel, coop_mode(r, m), f) for r, m, f in self.coop_modes] if self.intro_rel else [])
                + ([(self.speak_rel, speak_mode(k), f) for k, f in self.speak] if self.speak_rel else [])
                + ([(self.aclip_rel, aclip_mode(k), f) for k, f in self.aclips] if self.aclip_rel else []))

    def eq(self, rel, mode):
        """PAD-1774: mode *mode*'s file's own EQ settings for slot *rel* (``{}``: none). A music mode's
        file, a file in turn and a music mode's own file in turn can have one; PAD-1781: so can a flipper
        sound in attract, a sound on a shot and a jukebox song, kept with the file (they have no slot of
        their own until a build picks their carrier)."""
        if is_juke(mode):
            k = int(mode) - JUKE_BASE
            return dict(self.juke_eqs[k - 1] or {}) if 1 <= k <= len(self.juke_eqs) else {}
        if is_shot(mode):
            k = shot_of(mode)
            return dict(self.shots[k - 1].get("eq") or {}) if 1 <= k <= len(self.shots) else {}
        if is_attract(mode):
            return dict(self.attract_eqs.get(attract_of(mode)) or {})
        k = eq_key(mode)
        return dict((self.eqs.get(rel) or {}).get(k) or {}) if k else {}

    def level(self, rel, mode):
        """Mode *mode*'s file's loudness offset in dB for slot *rel* (0: matched to the slot's
        sound), or ``None`` for a project saved before mode files had their own. A file in turn
        has a loudness of its own too (PAD-638: ``turn_levels``), 0 unless one was set."""
        if is_juke(mode) or is_shot(mode) or is_intro(mode) or is_speak(mode) or is_aclip(mode):
            return 0
        if is_mode_turn(mode):
            m, k = mode_turn_of(mode)
            return int(((self.mode_turn_levels.get(rel) or {}).get(m) or {}).get(k, 0) or 0)
        if is_turn(mode):
            return int((self.turn_levels.get(rel) or {}).get(turn_of(mode), 0) or 0)
        if self.levels is None:
            return None
        return int((self.levels.get(rel) or {}).get(mode, 0) or 0)


def clean_gap(v):
    """PAD-641 round 2: a time between two flipper sounds as kept: whole seconds within
    0..:data:`ATTRACT_GAP_MAX` (0 for junk)."""
    try:
        v = int(round(float(v)))
    except (TypeError, ValueError):
        return 0
    return max(0, min(ATTRACT_GAP_MAX, v))


def attract_mode(k):
    """PAD-641: the pseudo mode the flipper buttons' file *k* in attract (1..:data:`ATTRACT_MAX`)
    is built under."""
    return ATTRACT_BASE + int(k)


def is_attract(mode):
    return ATTRACT_BASE < int(mode) < MODE_TURN_BASE


def mode_turn(m, k):
    """PAD-638: the pseudo mode music mode *m*'s file *k* in turn (2..:data:`TURN_MAX`) is built
    under."""
    return MODE_TURN_BASE + int(m) * 20 + int(k)


def is_mode_turn(mode):
    return MODE_TURN_BASE < int(mode) < SHOT_BASE


def mode_turn_key(slot, m):
    """PAD-1005: the key the ``tsid`` lines of music mode *m*'s own files in turn on sound idx
    *slot* name, when they are in sound banks. It names their turn alone: the worker moves it on,
    and no record lookup is ever swapped at it (one in image.bin is turned at its mode file's own
    record key instead)."""
    return b"\xfa\xde" + struct.pack(">IBB", int(slot) & 0xFFFFFFFF, int(m), 0x1d)


def bank_turn_key(slot):
    """PAD-2587: the key the ``tsid`` lines and the ``random`` line of a song of the game's own sound banks name
    (*slot* its :func:`bank_slot_key`): :func:`mode_turn_key`'s of the song's own files in turn. No record of
    image.bin holds the song, so there is no key of the game's to name them by."""
    return mode_turn_key(slot, 1)


def shot_mode(k):
    """PAD-945: the pseudo mode the sound on a shot *k* (1..:data:`SHOT_MAX`) is built under."""
    return SHOT_BASE + int(k)


def is_shot(mode):
    return SHOT_BASE < int(mode) <= SHOT_BASE + SHOT_MAX


#: PAD-1114: the co-op intro's sound is built under this pseudo mode (above the shots', below the jukebox's: built as a
#: file in turn, matched to the carrier's loudness, never cut)
INTRO_MODE = 4000


#: PAD-1123: co-op character n's sound once picked is built under INTRO_MODE + n (n 1..PICKED_MAX), on the same carrier
PICKED_MAX = 16


#: PAD-1317: the co-op awards ceremony's music is built under this one, on the same carrier
CEREMONY_MODE = INTRO_MODE + PICKED_MAX + 1


#: PAD-1611: the co-op character select's music is built under this one, on the same carrier
SELECT_MODE = CEREMONY_MODE + 1


#: PAD-1637: a co-op sound's own file in music mode m (2..MAX_MODES) is built under COOP_MM_BASE + (m - 2) *
#: COOP_MM_STRIDE + (its role - INTRO_MODE): above the spoken words, below the jukebox
COOP_MM_BASE = 4200
COOP_MM_STRIDE = 32


def coop_mode(role, m):
    """PAD-1637: the pseudo mode co-op sound *role* (:data:`INTRO_MODE` .. :data:`SELECT_MODE`) is built under in
    music mode *m* (mode 1: *role* itself)."""
    return int(role) if int(m) <= 1 else COOP_MM_BASE + (int(m) - 2) * COOP_MM_STRIDE + int(role) - INTRO_MODE


def _is_coop_mm(mode):
    k = int(mode) - COOP_MM_BASE
    return 0 <= k < (MAX_MODES - 1) * COOP_MM_STRIDE and k % COOP_MM_STRIDE <= SELECT_MODE - INTRO_MODE


def coop_role(mode):
    """PAD-1637: the co-op sound a pseudo mode is (its mode 1 pseudo mode), whatever music mode it is for."""
    return INTRO_MODE + (int(mode) - COOP_MM_BASE) % COOP_MM_STRIDE if _is_coop_mm(mode) else int(mode)


def coop_music_mode(mode):
    """PAD-1637: the music mode a co-op sound built under *mode* plays in (1: the plain one, mode 1's)."""
    return 2 + (int(mode) - COOP_MM_BASE) // COOP_MM_STRIDE if _is_coop_mm(mode) else 1


def only_in_music_mode(mode):
    """PAD-1834: the one music mode (2..:data:`MAX_MODES`) a sound built under *mode* plays in, or None when it
    can play in any of them. A music mode's own file, its files in turn and its co-op sounds play only while that
    mode is picked, so two of them for different modes never play at the same time."""
    m = int(mode)
    if is_mode_turn(m):
        m = mode_turn_of(m)[0]
    elif _is_coop_mm(m):
        m = coop_music_mode(m)
    return m if 2 <= m < TURN_BASE else None     # PAD-1908: an audio profile's combined mode too


def gain_mode_of(mode):
    """PAD-1909: the music mode (1..:data:`MAX_MODES`) whose MODE n LOUDNESS row a file built under *mode* follows - a
    mode's own file and its files in turn - or 0 (the co-op sounds play on a carrier of their own, which the runtime
    cannot tell a mode's: they keep their own level)."""
    m = int(mode)
    if is_mode_turn(m):
        m = mode_turn_of(m)[0]
    return m if 1 <= m <= MAX_MODES else 0


def is_intro(mode):
    """The co-op intro's sound, or (PAD-1123) a co-op character's once picked, or (PAD-1317) the awards ceremony's
    music, or (PAD-1611) the character select's: the sounds on the co-op intro's carrier (PAD-1637: in any music
    mode)."""
    return INTRO_MODE <= int(mode) <= SELECT_MODE or _is_coop_mm(mode)


#: PAD-1589: the spoken scores' word k (accessibility.WORDS, 0..SPEAK_MAX - 1) is built under SPEAK_BASE + k: above the
#: co-op sounds, below the jukebox (built as a file in turn, matched to the carrier's loudness, never cut)
SPEAK_BASE = 4100
SPEAK_MAX = 64


def speak_mode(k):
    """PAD-1589: the pseudo mode spoken word *k* is built under."""
    return SPEAK_BASE + int(k)


def is_speak(mode):
    """PAD-1589: one of the spoken scores' words."""
    return SPEAK_BASE <= int(mode) < SPEAK_BASE + SPEAK_MAX


def speak_of(mode):
    """PAD-1589: the word number a sound built under *mode* says."""
    return int(mode) - SPEAK_BASE


def _speak_what(mode):
    from .accessibility import WORDS
    k = speak_of(mode)
    return "the spoken word \"%s\"" % (WORDS[k] if 0 <= k < len(WORDS) else k)


#: PAD-1747: attract item sound k (attract_items.sound_id, 1..ACLIP_MAX - 1) is built under ACLIP_BASE + k: above the
#: co-op sounds by music mode, below the jukebox (built as a file in turn, matched to the carrier's loudness, never cut)
ACLIP_BASE = 4500
ACLIP_MAX = 128


def aclip_mode(k):
    """PAD-1747: the pseudo mode attract item sound *k* is built under."""
    return ACLIP_BASE + int(k)


def is_aclip(mode):
    """PAD-1747: the sound of one of the attract items."""
    return ACLIP_BASE < int(mode) < ACLIP_BASE + ACLIP_MAX


def aclip_of(mode):
    """PAD-1747: the attract item sound id a sound built under *mode* is."""
    return int(mode) - ACLIP_BASE


def _aclip_what(mode):
    k = aclip_of(mode)
    if k > 64:
        return "the sound of the flipper code set's item %d" % (k - 64)
    return "the sound of attract item %d" % k


def is_ceremony(mode):
    """PAD-1317: the co-op awards ceremony's music (PAD-1637: in any music mode)."""
    return coop_role(mode) == CEREMONY_MODE


def is_select(mode):
    """PAD-1611: the co-op character select's music (PAD-1637: in any music mode)."""
    return coop_role(mode) == SELECT_MODE


def picked_of(mode):
    """PAD-1123: the co-op character a sound built under *mode* is for (1-based), 0 for the intro's (and the
    ceremony's, and the character select's)."""
    mode = coop_role(mode)                                  # PAD-1637: in any music mode
    return int(mode) - INTRO_MODE if INTRO_MODE <= int(mode) <= INTRO_MODE + PICKED_MAX else 0


def _coop_what(mode):
    """The words for a sound on the co-op intro's carrier."""
    mm = coop_music_mode(mode)
    tail = " in music mode %d" % mm if mm > 1 else ""       # PAD-1637
    if is_ceremony(mode):
        return "the co-op awards ceremony's music" + tail
    if is_select(mode):
        return "the co-op character select's music" + tail
    return ("co-op character %d's sound once picked" % picked_of(mode) if picked_of(mode)
            else "the co-op intro's sound") + tail


def shot_of(mode):
    """Row k of the sounds on shots, from its pseudo mode."""
    return int(mode) - SHOT_BASE


def juke_mode(k):
    """PAD-685: the pseudo mode the jukebox's song *k* (1..) is built under."""
    return JUKE_BASE + int(k)


def is_juke(mode):
    return int(mode) > JUKE_BASE


def mode_turn_of(mode):
    """``(m, k)``: music mode m's file k in turn, from its pseudo mode."""
    return divmod(int(mode) - MODE_TURN_BASE, 20)


def attract_of(mode):
    """File k of the flipper buttons' sounds in attract, from its pseudo mode."""
    return int(mode) - ATTRACT_BASE


def turn_mode(k):
    """The pseudo mode a slot's file *k* in turn (2..:data:`TURN_MAX`) is built under."""
    return TURN_BASE + int(k)


def is_turn(mode):
    """Whether a file is built as a file in turn is: a slot's file in turn, or (PAD-641) a sound of
    the flipper buttons in attract (:func:`is_attract`)."""
    return int(mode) > TURN_BASE


def turn_of(mode):
    """File k of a slot's sounds in turn, from its pseudo mode (PAD-638: of a music mode's too)."""
    if is_intro(mode):
        return 1
    if is_speak(mode) or is_aclip(mode):
        return 1
    if is_juke(mode):
        return int(mode) - JUKE_BASE
    if is_shot(mode):
        return shot_of(mode)
    if is_mode_turn(mode):
        return mode_turn_of(mode)[1]
    return int(mode) - TURN_BASE


#: PAD-1908: the build's audio profiles while it logs, ``(music modes, profiles)``, else None. :func:`load` clears it at
#: a build's start and :func:`.audio_profiles.expand` sets it, so the log lines below name a profile's record by its
#: AUDIO PROFILE and MUSIC MODE values, not by the combined mode the runtime swaps by.
PROFILE_LAYOUT = None


def _in_profile(mode):
    """PAD-1908: ``(profile, music mode)`` of a plain *mode* a build's audio profiles added, else None."""
    lay = PROFILE_LAYOUT
    if not lay:
        return None
    n, np_ = max(int(lay[0]), 1), int(lay[1])
    m = int(mode)
    p = (m - 1) // n + 1
    return (p, (m - 1) % n + 1) if 2 <= p <= np_ and m < TURN_BASE else None


def _profile_when(p, m):
    return "while AUDIO PROFILE is %d" % p + (" and MUSIC MODE is %d" % m if m > 1 else "")


def who(mode):
    """The log lines' heading for a file built under *mode*."""
    if is_intro(mode):
        return ("Co-op awards" if is_ceremony(mode) else "Co-op characters" if picked_of(mode) or is_select(mode)
                else "Co-op intro")
    if is_speak(mode):
        return "Spoken scores"
    if is_aclip(mode):
        return "Attract sounds"
    if is_juke(mode):
        return "Jukebox"
    if is_shot(mode):
        return "Sounds on shots"
    if is_attract(mode):
        return "Attract flipper sounds"
    return "Sounds in turn" if is_turn(mode) else "Music modes"


def what(rel, mode, name=""):
    """A file built under *mode* for slot *rel*, as the log names it."""
    base = os.path.basename(str(rel).replace("\\", "/"))
    if is_intro(mode):
        return _coop_what(mode)
    if is_speak(mode):
        return _speak_what(mode)
    if is_aclip(mode):
        return _aclip_what(mode)
    if is_juke(mode):
        return "song %d" % turn_of(mode)
    if is_shot(mode):
        return "sound on a shot %d" % shot_of(mode)
    if is_attract(mode):
        if attract_of(mode) == ATTRACT_QUIET:
            return "the silence the game's own sound at a press plays"
        return "flipper sound %d" % attract_of(mode)
    if is_mode_turn(mode):
        m, k = mode_turn_of(mode)
        pm = _in_profile(m)
        if pm:
            return "%s's file %d in turn for audio profile %d, music mode %d" % (base, k, pm[0], pm[1])
        return "%s's mode %d file %d in turn" % (base, m, k)
    if is_turn(mode):
        return "%s's file %d in turn" % (base, turn_of(mode))
    pm = _in_profile(mode)
    if pm:
        return ("%s's file for music mode %d (%s)" % (base, pm[1], name) if pm[1] > 1
                else "%s's own sound (%s)" % (base, name or "audio profile %d" % pm[0]))
    return "%s's file for mode %d (%s)" % (base, mode, name or default_name(mode))


def tag(rel, mode):
    """The build record's words for a file built under *mode* for slot *rel*."""
    base = os.path.basename(str(rel).replace("\\", "/"))
    if is_intro(mode):
        return _coop_what(mode)
    if is_speak(mode):
        return _speak_what(mode)
    if is_aclip(mode):
        return _aclip_what(mode)
    if is_juke(mode):
        return "jukebox song %d" % turn_of(mode)
    if is_shot(mode):
        return "sound on a shot %d in one of the game's modes" % shot_of(mode)
    if is_attract(mode):
        if attract_of(mode) == ATTRACT_QUIET:
            return "the silence for the game's own sound at a flipper button press in attract"
        return "flipper sound %d in attract" % attract_of(mode)
    if is_mode_turn(mode):
        pm = _in_profile(mode_turn_of(mode)[0])
        if pm:
            return "%s (audio profile %d, mode %d, file %d in turn)" % ((base,) + pm + (mode_turn_of(mode)[1],))
        return "%s (mode %d, file %d in turn)" % ((base,) + mode_turn_of(mode))
    if is_turn(mode):
        return "%s (file %d in turn)" % (base, turn_of(mode))
    pm = _in_profile(mode)
    if pm:
        return "%s (audio profile %d, mode %d)" % ((base,) + pm)
    return "%s (mode %d)" % (base, int(mode))


def when(mode):
    """When the game plays a file built under *mode*: "while MUSIC MODE is 2", "every 2nd time"."""
    mm = coop_music_mode(mode) if is_intro(mode) else 1
    tail = ", while MUSIC MODE is %d" % mm if mm > 1 else ""   # PAD-1637
    if is_ceremony(mode):
        return "as the award cards show at a co-op or team game's end" + tail
    if is_select(mode):
        return "looped while a teammate picks a character" + tail
    if is_intro(mode):
        return ("when a teammate picks co-op character %d" % picked_of(mode) if picked_of(mode)
                else "as a co-op or team game's intro plays") + tail
    if is_speak(mode):
        return "when the machine says a score"
    if is_aclip(mode):
        return "while its item plays in attract"
    if is_juke(mode):
        return "when the jukebox draws it for a song mode"
    if is_shot(mode):
        return "at a shot in one of the game's modes (sound %d)" % shot_of(mode)
    if is_attract(mode):
        if attract_of(mode) == ATTRACT_QUIET:
            return "in place of the game's own sound at a flipper button press in attract"
        return "at a flipper button press in attract (sound %d)" % attract_of(mode)
    if is_mode_turn(mode):
        pm = _in_profile(mode_turn_of(mode)[0])
        if pm:
            return "%s, at its turn (file %d)" % (_profile_when(*pm), mode_turn_of(mode)[1])
        return "while MUSIC MODE is %d, at its turn (file %d)" % mode_turn_of(mode)
    if is_turn(mode):
        return "at its turn (file %d)" % turn_of(mode)
    pm = _in_profile(mode)
    if pm:
        return _profile_when(*pm)
    return "while MUSIC MODE is %d" % int(mode)


def default_name(mode):
    """A mode nobody named: "Standard" for mode 1 (the sounds as they are), then "Custom A",
    "Custom B"... (the tester's own words for them)."""
    return "Standard" if mode <= 1 else "Custom %s" % chr(ord("A") + mode - 2)


def _modes_of(files, keep):
    """``{mode: value}`` of *files*' modes 2..:data:`MAX_MODES` whose value *keep* turns into
    something (``None`` drops it)."""
    out = {}
    for m, v in files.items():
        try:
            m = int(m)
        except (TypeError, ValueError):
            continue
        if 2 <= m <= MAX_MODES:
            v = keep(v)
            if v is not None:
                out[m] = v
    return out


def eq_key(mode):
    """PAD-1774: the key a file's EQ is kept under (the key the mod routes carry it under,
    core.staged_changes): "2" for music mode 2's file, "t3" for a slot's file 3 in turn, "m2t3" for
    mode 2's own file 3 in turn; ``""`` for a file that keeps no EQ of its own."""
    mode = int(mode)
    if is_mode_turn(mode):
        m, k = mode_turn_of(mode)
        return "m%dt%d" % (m, k)
    if TURN_BASE < mode < ATTRACT_BASE:
        return "t%d" % (mode - TURN_BASE)
    if 2 <= mode < TURN_BASE:                   # PAD-1908: and an audio profile's (a combined mode)
        return str(mode)
    return ""


def _eq_keys(modes, rel):
    """The EQ keys slot *rel* has a file for in *modes*."""
    keys = {str(m) for m in (modes.slots.get(rel) or {})}
    keys |= {"t%d" % k for k in range(2, len(modes.turns.get(rel) or []) + 2)}
    keys |= {"m%dt%d" % (m, k) for m, files in (modes.mode_turns.get(rel) or {}).items()
             for k in range(2, len(files) + 2)}
    return keys


def clean_eqs(modes, raw):
    """PAD-1774: *raw* (a sidecar's ``eqs``) as kept on *modes*: compact EQs of files it has only."""
    from ...core import audio_eq
    out = {}
    for rel, by in (raw.items() if isinstance(raw, dict) else ()):
        if not isinstance(by, dict):
            continue
        keys = _eq_keys(modes, rel)
        keep = {str(k): audio_eq.compact(v) for k, v in by.items()
                if str(k) in keys and isinstance(v, dict) and audio_eq.compact(v)}
        if keep:
            out[rel] = keep
    return out


def clean_eq(raw):
    """PAD-1781: one file's EQ as kept: compact (only what differs from no EQ), ``{}`` for none or junk."""
    if not isinstance(raw, dict) or not raw:
        return {}
    from ...core import audio_eq
    try:
        return audio_eq.compact(raw) or {}
    except Exception:                                   # noqa: BLE001 - junk: no EQ
        return {}


def clean_attract_eqs(raw, n):
    """PAD-1781: the flipper sounds' EQs as kept, ``{k: eq}`` for k in 1..*n* (the files there are)."""
    out = {}
    for k, v in (raw.items() if isinstance(raw, dict) else ()):
        try:
            k = int(k)
        except (TypeError, ValueError):
            continue
        eq = clean_eq(v)
        if 1 <= k <= n and eq:
            out[k] = eq
    return out


def clean_level(v):
    """A loudness offset as kept: whole dB within :data:`LEVEL_MAX`, ``None`` for 0 or junk."""
    try:
        v = int(round(float(v)))
    except (TypeError, ValueError):
        return None
    return max(-LEVEL_MAX, min(LEVEL_MAX, v)) or None


def clean(raw):
    """A :class:`Modes` from a sidecar's value: modes 2..:data:`MAX_MODES` only, empty paths and
    empty slots dropped, at most :data:`MAX_MODES` names, levels of files the slot has only."""
    out = Modes()
    if not isinstance(raw, dict):
        return out
    names = raw.get("names")
    if isinstance(names, (list, tuple)):
        out.names = [str(n) if isinstance(n, str) else "" for n in names][:MAX_MODES]
    slots = raw.get("slots")
    if isinstance(slots, dict):
        for rel, files in slots.items():
            if not isinstance(rel, str) or not isinstance(files, dict):
                continue
            keep = _modes_of(files, lambda f: f if isinstance(f, str) and f.strip() else None)
            if keep:
                out.slots[rel] = keep
    turns = raw.get("turns")
    if isinstance(turns, dict):
        for rel, files in turns.items():
            if not isinstance(rel, str) or not isinstance(files, (list, tuple)):
                continue
            keep = [f for f in files if isinstance(f, str) and f.strip()][:TURN_MAX - 1]
            if keep:
                out.turns[rel] = keep
    rnd = raw.get("random")
    if isinstance(rnd, (list, tuple)):
        out.random = {rel for rel in rnd if isinstance(rel, str) and rel in out.turns}
    tl = raw.get("turn_levels")
    for rel, v in (tl.items() if isinstance(tl, dict) else ()):
        if rel not in out.turns or not isinstance(v, dict):
            continue
        keep = {}
        for k, db in v.items():
            try:
                k = int(k)
            except (TypeError, ValueError):
                continue
            if 2 <= k <= len(out.turns[rel]) + 1 and clean_level(db):
                keep[k] = clean_level(db)
        if keep:
            out.turn_levels[rel] = keep
    # PAD-638: a music mode's own files in turn, only for a mode the slot has a file for
    mt = raw.get("mode_turns")
    for rel, by in (mt.items() if isinstance(mt, dict) else ()):
        if rel not in out.slots or not isinstance(by, dict):
            continue
        for m, files in by.items():
            try:
                m = int(m)
            except (TypeError, ValueError):
                continue
            keep = [f for f in (files if isinstance(files, (list, tuple)) else ())
                    if isinstance(f, str) and f.strip()][:TURN_MAX - 1]
            if m in out.slots[rel] and keep:
                out.mode_turns.setdefault(rel, {})[m] = keep
    mr = raw.get("mode_random")
    for rel, ms in (mr.items() if isinstance(mr, dict) else ()):
        keep = set()
        for m in (ms if isinstance(ms, (list, tuple)) else ()):
            try:
                m = int(m)
            except (TypeError, ValueError):
                continue
            if m in (out.mode_turns.get(rel) or {}):
                keep.add(m)
        if keep:
            out.mode_random[rel] = keep
    ml = raw.get("mode_turn_levels")
    for rel, by in (ml.items() if isinstance(ml, dict) else ()):
        for m, v in (by.items() if isinstance(by, dict) else ()):
            try:
                m = int(m)
            except (TypeError, ValueError):
                continue
            files = (out.mode_turns.get(rel) or {}).get(m)
            if not files or not isinstance(v, dict):
                continue
            keep = {}
            for k, db in v.items():
                try:
                    k = int(k)
                except (TypeError, ValueError):
                    continue
                if 2 <= k <= len(files) + 1 and clean_level(db):
                    keep[k] = clean_level(db)
            if keep:
                out.mode_turn_levels.setdefault(rel, {})[m] = keep
    attract = raw.get("attract")
    if isinstance(attract, (list, tuple)):
        out.attract = [f for f in attract if isinstance(f, str) and f.strip()][:ATTRACT_MAX]
    out.attract_gap = clean_gap(raw.get("attract_gap")) if out.attract else 0
    out.attract_eqs = clean_attract_eqs(raw.get("attract_eqs"), len(out.attract))   # PAD-1781
    out.shots = clean_shots(raw.get("shots"))
    out.eqs = clean_eqs(out, raw.get("eqs"))           # PAD-1774
    levels = raw.get("levels")
    if not isinstance(levels, dict):
        out.levels = None
        return out
    for rel, files in levels.items():
        if rel in out.slots and isinstance(files, dict):
            keep = {m: v for m, v in _modes_of(files, clean_level).items() if m in out.slots[rel]}
            if keep:
                out.levels[rel] = keep
    return out


def to_json(modes):
    """The sidecar value for *modes* (``None`` when there is nothing to keep)."""
    names = [n for n in modes.names]
    while names and not str(names[-1] or "").strip():
        names.pop()
    if not modes.slots and not names and not modes.turns and not modes.attract and not modes.shots:
        return None
    out = {"names": names,
           "slots": {rel: {str(m): f for m, f in sorted(files.items())}
                     for rel, files in sorted(modes.slots.items()) if files}}
    if modes.turns:
        out["turns"] = {rel: list(files) for rel, files in sorted(modes.turns.items()) if files}
        rnd = sorted(rel for rel in modes.random if modes.turns.get(rel))
        if rnd:
            out["random"] = rnd
        tl = {rel: {str(k): int(db) for k, db in sorted(v.items()) if db}
              for rel, v in sorted(modes.turn_levels.items()) if modes.turns.get(rel)}
        tl = {rel: v for rel, v in tl.items() if v}
        if tl:
            out["turn_levels"] = tl
    mt = {rel: {str(m): list(f) for m, f in sorted(by.items()) if f and m in (modes.slots.get(rel) or {})}
          for rel, by in sorted(modes.mode_turns.items())}
    mt = {rel: by for rel, by in mt.items() if by}
    if mt:
        out["mode_turns"] = mt
        mr = {rel: sorted(str(m) for m in ms if str(m) in mt.get(rel, {}))
              for rel, ms in sorted(modes.mode_random.items())}
        mr = {rel: ms for rel, ms in mr.items() if ms}
        if mr:
            out["mode_random"] = mr
        ml = {rel: {str(m): {str(k): int(db) for k, db in sorted(v.items()) if db}
                    for m, v in sorted(by.items()) if str(m) in mt.get(rel, {})}
              for rel, by in sorted(modes.mode_turn_levels.items())}
        ml = {rel: {m: v for m, v in by.items() if v} for rel, by in ml.items()}
        ml = {rel: by for rel, by in ml.items() if by}
        if ml:
            out["mode_turn_levels"] = ml
    if modes.attract:
        out["attract"] = list(modes.attract)
        if modes.attract_gap:
            out["attract_gap"] = int(modes.attract_gap)
        aq = clean_attract_eqs(modes.attract_eqs, len(modes.attract))       # PAD-1781
        if aq:
            out["attract_eqs"] = {str(k): v for k, v in sorted(aq.items())}
    if modes.shots:
        out["shots"] = [dict(r) for r in modes.shots]
    if modes.levels is not None:
        out["levels"] = {rel: {str(m): int(db) for m, db in sorted(v.items()) if db}
                         for rel, v in sorted(modes.levels.items()) if any(v.values())}
    eqs = clean_eqs(modes, modes.eqs)                   # PAD-1774
    if eqs:
        out["eqs"] = {rel: dict(sorted(v.items())) for rel, v in sorted(eqs.items())}
    return out


def clean_shots(raw):
    """PAD-945: the sounds on shots as kept: rows with a mode id, a switch id and a file, at most
    :data:`SHOT_MAX`, a (mode, switch, lit) once (the first row wins). Round 2: ``lit`` (one of
    :data:`SHOT_LIT`, "" when absent) is the condition on the shot's insert."""
    out, seen = [], set()
    for r in (raw if isinstance(raw, (list, tuple)) else ()):
        if not isinstance(r, dict):
            continue
        try:
            mode, sw = int(r.get("mode")), int(r.get("switch"))
        except (TypeError, ValueError):
            continue
        f = r.get("file")
        lit = str(r.get("lit") or "").strip().lower()
        if lit not in SHOT_LIT:
            continue
        if not (0 <= mode < 128 and 0 < sw < 1024 and isinstance(f, str) and f.strip()) or (mode, sw, lit) in seen:
            continue
        seen.add((mode, sw, lit))
        row = {"mode": mode, "mode_name": _rec_word(r.get("mode_name")) or "mode %d" % mode,
               "switch": sw, "switch_name": _rec_word(r.get("switch_name")) or "switch %d" % sw, "file": f}
        if lit:
            row["lit"] = lit
        eq = clean_eq(r.get("eq"))                      # PAD-1781: its own EQ
        if eq:
            row["eq"] = eq
        out.append(row)
        if len(out) >= SHOT_MAX:
            break
    return out


def load(project):
    """The project's music modes (a :class:`Modes`; empty when it has none)."""
    global PROFILE_LAYOUT
    PROFILE_LAYOUT = None                               # PAD-1908: a build starts with no profiles of its own
    if not project:
        return Modes()
    from ...core import staged_changes
    try:
        modes = clean(staged_changes.load(project).get(STAGED_KEY))
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: none
        modes = Modes()
    modes.coop_top = coop_top(project)
    modes.own_top = own_top(project)
    return modes


def left_off_notes(project):
    """PAD-2206: plain sentences for sound files the project holds that a build leaves off the card, because the
    Service menu row that picks them is not ticked (the engine drops them with only a log line).  Side-effect free:
    no :data:`PROFILE_LAYOUT` reset, so the Write and Emulate tabs may call it any time.  ``[]`` when nothing is."""
    if not project:
        return []
    from ...core import staged_changes
    from . import service_menu, audio_profiles
    try:
        off = service_menu.off_keys(project)
        staged = staged_changes.load(project)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: say nothing
        return []
    if not isinstance(staged, dict):
        return []
    out = []
    if "music_mode" in off:
        try:
            modes = clean(staged.get(STAGED_KEY))
        except Exception:                               # noqa: BLE001
            modes = Modes()
        files = sum(len(m) for m in modes.slots.values())
        turns = sum(len(fs) for m in modes.mode_turns.values() for fs in m.values())
        if files or turns:
            n = files + turns
            text = ("Your %d sound file(s) for music modes 2 and up won't go on the card, because Music Mode is not "
                    "ticked on the Service menu tab." % n)
            if turns:
                text += " That includes the %d you set to play in turn." % turns
            out.append(text + " Each sound will play only its own file. Tick Music Mode there to add them: the "
                       "card then gets a Music Mode row in the operator menu to pick which mode plays.")
        if battle_top(project) > 1:
            out.append("The battle's music for music modes 2 and up won't go on the card, because Music Mode is not "
                       "ticked on the Service menu tab. The battle plays its Music Mode 1 music. Tick Music Mode there "
                       "to add the others.")
    if "audio_profile" in off:
        prof = audio_profiles.load(project)
        n = len((prof or {}).get("names") or ())
        if n > 1:
            out.append("Only audio profile 1 of your %d goes on the card, because Audio Profile is not ticked on "
                       "the Service menu tab. Tick Audio Profile there to add the others, with an Audio Profile row "
                       "in the operator menu to pick one." % n)
    return out


def own_top(project):
    """PAD-1637: the highest music mode one of the project's game modes has a sound file of its own for (0: none)."""
    from . import mode_project as _MP
    try:
        specs, _broken = _MP.list_modes(project)
    except Exception:                                   # noqa: BLE001 - unreadable: none
        return 0
    top = max((m for _slug, spec in specs for _k, m, _f in _MP.own_mode_files(spec)), default=0)
    return max(top, battle_top(project))


def battle_top(project):
    """PAD-2078 round 6: the highest music mode the Split Flipper Battle has music of its own for (0: none, or the
    battle is off) - its music section's other music modes need the card's MUSIC MODE row."""
    from . import split_battle as _SB
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(_SB.STAGED_KEY) if project else None
    except Exception:                                   # noqa: BLE001
        return 0
    if not isinstance(raw, dict) or not raw.get("on") or not isinstance(raw.get("music"), dict):
        return 0
    return max((int(k.split("@")[1]) for k, v in raw["music"].items()
                if v and "@" in str(k) and k in _SB.MUSIC_KEYS), default=0)


def coop_top(project):
    """PAD-1637: the highest music mode one of the project's co-op sounds has a file of its own for (0: none, or
    co-op is off)."""
    from . import coop_play as _CP
    try:
        if not _CP.load(project):
            return 0
        return max((int(m) for _k, m, _p in _CP.mode_sounds(project)), default=0)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: none
        return 0


def slot_idx(rel):
    """The sound-bank record a slot's file is (``audio/idx2095 - music - ...wav`` or, with Length-prefix names,
    ``audio/02m21s867 - idx2095.wav`` -> 2095), or None."""
    m = _IDX_RE.search(str(rel or "").replace("\\", "/"))
    return int(m.group(1)) if m else None


def bank_slot(rel):
    """PAD-1358: ``(bank, record)`` of a music bank's song (``audio/music_cat02_0000 - ....wav`` -> (2, 0),
    record 0 of ``image-sc02.bin``), or None."""
    m = _BANK_SLOT_RE.search(str(rel or "").replace("\\", "/"))
    return (int(m.group(1)), int(m.group(2))) if m else None


def bank_slot_key(bank, record):
    """PAD-1378: the slot number a Spike 2 Write gives a music bank's song (record *record* of
    ``image-scNN.bin``, NN *bank*), which has no idx: below zero, so it is never an idx."""
    return -(((int(bank) << 16) | int(record)) + 1)


def bank_of_key(key):
    """PAD-1414: ``(bank, record)`` of a :func:`bank_slot_key` (below zero), or None for an idx."""
    if not isinstance(key, int) or isinstance(key, bool) or key >= 0:
        return None
    k = -int(key) - 1
    return k >> 16, k & 0xFFFF


def slot_key(rel):
    """The slot number of *rel*: its idx (``idx2095`` -> 2095), or PAD-1378 a music bank's song's
    :func:`bank_slot_key`; None for neither."""
    i = slot_idx(rel)
    if i is not None:
        return i
    b = bank_slot(rel)
    return bank_slot_key(*b) if b is not None else None


#: PAD-1378: the newest builds whose ``image.bin`` and biggest music bank of their own fill the
#: machine's :data:`.spike2.soundbank.MAPPED_MAX` (read off the library's cards: Dungeons & Dragons
#: 1.10's 2,142,352,388 + 39,598,976; the next closest, Rush 1.19, leaves 126 MB): a mode file for
#: one of their bank songs has no bank of this app's to go into, and no other road
#: PAD-1555: 1.11 carries the same image.bin (2,142,352,388) and image-sc01.bin (39,598,976), read off its cards
BANK_SONG_NO_ROOM = frozenset({"dungeons_and_dragons_le-1.10", "dungeons_and_dragons_pro-1.10",
                               "dungeons_and_dragons_le-1.11", "dungeons_and_dragons_pro-1.11"})


def slot_ok(rel, prof):
    """Whether slot *rel* can have files for other music modes on title *prof*: a sound of the game's
    sound bank (an idx file), or a music bank's song (PAD-1358 on a Spike 3 card: its files go into
    its own bank, :mod:`.spike3_music`; PAD-1378 on a Spike 2 card: into a sound bank of this app's,
    played by the game's bank sound ids, :mod:`.bank_songs`)."""
    if slot_idx(rel) is not None:
        return True
    return bank_slot(rel) is not None


# ---- which titles -------------------------------------------------------------------------------
def title_key(prof):
    return "%s-%s" % (prof.game_dir, prof.version) if prof is not None else ""


#: PAD-565: ``PAD_STERN_TURNS_ANY=1`` offers the sounds in turn on every build whose port names
#: ``sound_lookup``, proven or not: the proof sweep builds each one with it before it is listed in
#: :data:`TURN_PROVEN`
TURNS_ANY_ENV = "PAD_STERN_TURNS_ANY"


def turns_any():
    return os.environ.get(TURNS_ANY_ENV) == "1"


#: PAD-724: ``PAD_STERN_MODES_ANY=1`` offers the music modes (and :mod:`.editions` EDITION) on every
#: build whose port names ``sound_resolve`` and whose menu takes the setting, proven or not: the proof
#: sweep builds each one with it before it is listed in :data:`PROVEN`
MODES_ANY_ENV = "PAD_STERN_MODES_ANY"


def modes_any():
    return os.environ.get(MODES_ANY_ENV) == "1"


#: PAD-641: what the runtime needs of a build's port for the flipper buttons' sounds in attract: the
#: framework's switch drain (the presses), the game's record lookup (the swap) and its sound play
ATTRACT_SITES = ("switch_edge", "switch_drain", "sound_lookup", "sound_play")
#: PAD-645: the builds whose sound bank the app reads without each record's play key (TMNT Pro 1.58:
#: the codec's validated path, 2053 records, none with a key; TMNT LE 1.58's bank does not derive),
#: so no request can be told the record it plays and nothing can carry the flipper buttons' sounds
ATTRACT_NO_KEYS = frozenset({"turtles_pro-1.58", "turtles_le-1.58"})
ATTRACT_VALUES = ("switch_drain_size", "switch_record_size", "switch_level_at", "switch_flags_at",
                  "switch_polarity_at")
ATTRACT_DATA = ("switch_records", "mode_mask")


def attract_refusal(prof):
    """PAD-641: why ``prof``'s build cannot play the flipper buttons' sounds in attract, or ``""``:
    it needs a port with the switch drain, the record lookup and the sound play. Its carrier is a
    request the game never plays (:func:`.mode_sounds.carriers`) or, on a build none was measured
    on (PAD-645: an older or a locally derived build), a call read off its own play tables when
    it is built (:func:`.mode_sounds.own_calls`)."""
    if prof is None:
        return NO_TITLE_ATTRACT
    # parity: dispatch, Spike 3 has its own attract-sound refusal
    if getattr(prof, "arch", "arm") == "a64":             # PAD-2145: a Spike 3 build's presses are its switch edges
        return attract_refusal_a64(prof)
    if title_key(prof) in ATTRACT_NO_KEYS:
        return NO_ATTRACT % (prof.label, "the app cannot tell which of its sound records each of its "
                             "sounds plays")
    from . import mode_project as MP
    try:
        port = MP.read_port(MP.port_path(prof))
    except OSError:
        return NO_ATTRACT % (prof.label, "the app has no map of its game program")
    if any(x not in port["site"] for x in ATTRACT_SITES) or any(
            x not in port.get("data", {}) for x in ATTRACT_DATA) or any(
            x not in port.get("value", {}) for x in ATTRACT_VALUES):
        return NO_ATTRACT % (prof.label, "the app has not found where its game program reads the "
                             "switches or looks its sounds up")
    return ""


#: PAD-2145: what a Spike 3 port needs for them: the switch edges (PAD-1322, ``site switch_edge`` and the values that
#: read a switch record), the mode mask (attract or a game), the record lookup and the sound play
ATTRACT_SITES_A64 = ("switch_edge", "sound_lookup", "sound_play")
ATTRACT_VALUES_A64 = ("switch_record_reg", "switch_id_at", "switch_level_at", "switch_desc_via", "switch_flags_at",
                      "switch_polarity_at")
ATTRACT_DATA_A64 = ("mode_mask",)


def attract_refusal_a64(prof):
    """PAD-2145: :func:`attract_refusal` of a Spike 3 build: its port's switch edges, mode mask, lookup and play, and a
    request the game never plays (:func:`.accessibility.carrier_calls`)."""
    from . import mode_project as MP
    from . import accessibility as AC
    try:
        port = MP.read_port(MP.port_path(prof))
    except OSError:
        return NO_ATTRACT % (prof.label, "the app has no map of its game program")
    if any(x not in port["site"] for x in ATTRACT_SITES_A64) or any(
            x not in port.get("data", {}) for x in ATTRACT_DATA_A64) or any(
            x not in port.get("value", {}) for x in ATTRACT_VALUES_A64):
        return NO_ATTRACT % (prof.label, "the app has not found where its game program reads the "
                             "switches or looks its sounds up")
    if not AC.carrier_calls(prof):
        return NO_ATTRACT % (prof.label, "the app has not found a sound of it the game never plays")
    return ""


def offer_attract(project, probe=True):
    """PAD-641: why the project's game cannot give its flipper buttons sounds in attract (``""``
    when it can)."""
    if not enabled():
        return "%s=0 leaves the flipper buttons' sounds in attract out of this app." % GATE_ENV
    return attract_refusal(project_title(project, probe=probe))


#: PAD-945: what the runtime needs of a build's port for sounds on the shots of the game's modes:
#: the switch drain (the presses), the record lookup (the swap) and the sound play, as PAD-641's; and
#: one of the virtuals that tell a mode of the game's runs
SHOT_SITES = ATTRACT_SITES
SHOT_VALUES = ATTRACT_VALUES
SHOT_DATA = ("switch_records",)
SHOT_ACTIVE = ("mode_slot_active", "stock_slot_active")


def game_modes(prof):
    """PAD-945: ``[(id, name)]`` of the game's modes the card's port names with an object
    (``text block_name_<id>`` and ``data block_obj_<id>``: the runtime asks the object whether the
    mode runs), in id order; ``[]`` when there is no port or it names none."""
    from . import mode_project as MP
    if prof is None:
        return []
    try:
        # parity: dispatch, a Spike 3 port lists its modes as rule or gmode rows
        if getattr(prof, "arch", "arm") == "a64":
            return game_modes_a64(MP.port_path(prof))
        port = MP.read_port(MP.port_path(prof))
    except OSError:
        return []
    out = []
    for key, name in port.get("text", {}).items():
        if not key.startswith("block_name_"):
            continue
        try:
            mid = int(key[len("block_name_"):])
        except ValueError:
            continue
        if port.get("data", {}).get("block_obj_%d" % mid) and name.strip():
            out.append((mid, " ".join(name.split())))
    return sorted(out)


def game_modes_a64(port_path):
    """PAD-2379: :func:`game_modes` of a Spike 3 port: the modes it can start (:func:`.game_mode_start.modes`) that
    it can also tell are running (the runtime's ``s3mode_known``): its rule rows, or a plain-C title's ``gmode_``
    ones."""
    from . import game_mode_start as GMS
    from . import mode_project as MP
    port = MP.read_port(port_path)
    values, datas, sites = port.get("value", {}), port.get("data", {}), port["site"]
    rules = "stock_slot_running" in values or "stock_slot_active" in values

    def known(route, n):
        if route == "rule":
            return rules
        return (route == "gmode" and (
            "gmode_flag_%d" % n in values or "gmode_on_%d" % n in datas or "gmode_is_%d" % n in sites
            or ("gmode_proc_%d" % n in values and "proc_exists" in sites)))
    return sorted((m["n"], " ".join(m["label"].split())) for m in GMS.modes_for_port(port_path)
                  if known(m["route"], m["n"]))


def shot_refusal_a64(prof):
    """PAD-2379: :func:`shot_refusal` of a Spike 3 build: its port's switch edges, lookup and play, a request the game
    never plays, and modes the port can tell are running."""
    from . import mode_project as MP
    from . import accessibility as AC
    try:
        port = MP.read_port(MP.port_path(prof))
    except OSError:
        return NO_SHOTS % (prof.label, "the app has no map of its game program")
    if any(x not in port["site"] for x in ATTRACT_SITES_A64) or any(
            x not in port.get("value", {}) for x in ATTRACT_VALUES_A64):
        return NO_SHOTS % (prof.label, "the app has not found where its game program reads the "
                           "switches or looks its sounds up")
    if not AC.carrier_calls(prof):
        return NO_SHOTS % (prof.label, "the app has not found a sound of it the game never plays")
    if not game_modes(prof):
        return NO_SHOTS % (prof.label, "the app cannot tell when one of its modes runs")
    return ""


def shot_refusal(prof):
    """PAD-945: why ``prof``'s build cannot play sounds on the shots of the game's modes, or
    ``""``: the port needs the switch drain, the record lookup and the sound play (as PAD-641's),
    a virtual that tells whether a mode of the game's runs, and modes it names with their objects
    (C++ rule titles; a plain-C title's modes have none)."""
    if prof is None:
        return NO_TITLE_SHOTS
    # parity: dispatch, a Spike 3 port names other sites and tells its modes another way
    if getattr(prof, "arch", "arm") == "a64":
        return shot_refusal_a64(prof)
    if title_key(prof) in ATTRACT_NO_KEYS:
        return NO_SHOTS % (prof.label, "the app cannot tell which of its sound records each of its "
                           "sounds plays")
    from . import mode_project as MP
    try:
        port = MP.read_port(MP.port_path(prof))
    except OSError:
        return NO_SHOTS % (prof.label, "the app has no map of its game program")
    if any(x not in port["site"] for x in SHOT_SITES) or any(
            x not in port.get("data", {}) for x in SHOT_DATA) or any(
            x not in port.get("value", {}) for x in SHOT_VALUES):
        return NO_SHOTS % (prof.label, "the app has not found where its game program reads the "
                           "switches or looks its sounds up")
    if not any(x in port.get("value", {}) for x in SHOT_ACTIVE) and "stock_any_running" not in port["site"]:
        return NO_SHOTS % (prof.label, "the app cannot tell when one of its modes runs")
    if not game_modes(prof):
        return NO_SHOTS % (prof.label, "the app knows none of its modes by name")
    return ""


def lit_switches(port):
    """PAD-945 round 2: the switch ids whose shot has an insert the runtime can read the color of: a
    ``switch`` line of *port* (:func:`.mode_project.read_port`) sharing a bit with a ``lamp`` line's shot."""
    lamp = 0
    for entry in port.get("lamp") or ():
        try:
            lamp |= int(entry[-1])
        except (TypeError, ValueError, IndexError):
            continue
    return {int(sid) for sid, mask, _name in port.get("switch") or () if int(mask) & lamp}


def shot_choices(project):
    """PAD-945: ``(why, modes, switches, lit)`` for the project's game: :func:`offer_shots`'s reason
    ("" when it can), the game's modes ``[(id, name)]`` (:func:`game_modes`), its shots
    ``[(id, name)]`` - the playfield switches of the card's game program (:func:`shot_switches`), or
    when the card is not on this PC, the port's ``switch`` lines - and (round 2) the ids of those whose
    insert's color a row can ask for (:func:`lit_switches`)."""
    why = offer_shots(project, probe=True)
    if why:
        return why, [], [], set()
    from . import mode_project as MP
    prof = project_title(project, probe=True)
    modes = game_modes(prof)
    switches = []
    try:
        card = MP.project_card(project)
        if card is not None and card.image and os.path.isfile(card.image):
            from .title_reader import game_program
            switches = shot_switches(game_program(card.image)[2])
    except Exception:                                   # noqa: BLE001 - the port's lines then
        switches = []
    try:
        port = MP.read_port(MP.port_path(prof))
    except OSError:
        port = {}
    lit = lit_switches(port)
    if not switches:
        try:
            seen = {}
            for sid, _mask, name in port.get("switch") or ():
                seen.setdefault(int(sid), " ".join(str(name).split()))
            switches = sorted(seen.items())
        except (ValueError, TypeError):
            switches = []
    if not switches:
        return (NO_SHOTS % (prof.label, "the app cannot read its switches from the card this project "
                            "was extracted from") if prof is not None else NO_TITLE_SHOTS), modes, [], set()
    return "", modes, switches, lit


def offer_shots(project, probe=True):
    """PAD-945: why the project's game cannot play sounds on the shots of its modes (``""``
    when it can)."""
    if not enabled():
        return "%s=0 leaves the sounds on the shots of the game's modes out of this app." % GATE_ENV
    return shot_refusal(project_title(project, probe=probe))


def shot_switches(game_elf):
    """PAD-945: ``[(id, name)]`` of the playfield switches in the game program *game_elf* (bytes) that
    are shots, by the game's own switch names in sentence case, in id order (the derived ports'
    ``switch`` lines' pick, :func:`.portswitch.shot_switches`: not the ball's way in or out, a button,
    a flipper's end of stroke or a mechanism's position). ``[]`` when its switch table cannot be read."""
    from . import portgen as G
    from . import portswitch as PS
    from .adjustments import is_wide
    if is_wide(bytes(game_elf[:0x40])):                 # PAD-2379: a Spike 3 program
        return []                                       # the port's measured `switch` lines name them
    try:
        got = PS.shot_switches(PS.switches(G.Elf(bytes(game_elf))))
    except (G.PortgenError, ValueError, struct.error, IndexError):
        return []
    return sorted((int(i), PS.nice(n)) for i, n in got if int(i) > 0)


_FLIPPER_BUTTON = re.compile(r"^(LEFT|L|RIGHT|R) FLIPPER BUTTON$")


def flipper_buttons(game_elf):
    """PAD-641: the switch ids of the left and right flipper buttons in the game program
    *game_elf* (bytes), by the game's own switch names ("LEFT FLIPPER BUTTON", "R FLIPPER
    BUTTON"; never an upper flipper's), ``[]`` when its switch table cannot be read. Every Spike 2
    build in the image library names them so (69 of 69, 2026-10-20)."""
    from . import portgen as G
    from . import portswitch as PS
    from .adjustments import is_wide
    if is_wide(bytes(game_elf[:0x40])):                 # PAD-1326: a Spike 3 program's device table
        sws = PS.switches_a64(game_elf)
    else:
        try:
            sws = PS.switches(G.Elf(bytes(game_elf)))
        except (G.PortgenError, ValueError, struct.error, IndexError):
            return []
    out = []
    for side in ("L", "R"):
        for sw in sws:
            m = _FLIPPER_BUTTON.match(" ".join(str(sw["name"]).upper().split()))
            if m and m.group(1)[0] == side:
                out.append(int(sw["id"]))
                break
    return out


def title_refusal(prof, turns=False):
    """Why no sound of ``prof``'s title can have mode files (*turns*: files in turn, PAD-565: the
    record lookup, not the resolver), or ``""``."""
    if prof is None:
        return NO_TITLE if not turns else NO_TITLE.replace("give it a MUSIC MODE",
                                                           "play its sounds in turn")
    # parity: dispatch, Spike 3 has its own music-mode rules
    if getattr(prof, "arch", "arm") == "a64":          # PAD-1324: a Spike 3 build's own rules
        from . import spike3_music
        return spike3_music.title_refusal(prof, turns=turns)
    if not turns and title_key(prof) in _MS.NO_ROOM:
        return NO_ROOM % prof.label
    if title_key(prof) not in (TURN_PROVEN if turns else PROVEN) and not (turns_any() if turns else modes_any()):
        return (NOT_PROVEN_TURNS if turns else NOT_PROVEN) % prof.label
    from . import mode_project as MP
    try:
        port = MP.read_port(MP.port_path(prof))
    except OSError:
        return (NOT_PROVEN_TURNS if turns else NOT_PROVEN) % prof.label
    if ("sound_lookup" if turns else "sound_resolve") not in port["site"]:
        return (NOT_PROVEN_TURNS if turns else NOT_PROVEN) % prof.label
    return ""


def project_title(project, probe=False):
    """The profile of the card ``project`` was made from, or None (:func:`.clip_variants.project_title`).
    PAD-565: with *probe*, a build no port was shipped for gets one derived now from the card's
    game program (:func:`.title_reader.read_card`, as the Modes tab's read does), so the sounds in
    turn reach every Spike 2 build, not only the ones a person opened the Modes tab on."""
    from .clip_variants import project_title as _pt
    prof = _pt(project, probe=probe)
    if prof is not None or not probe:
        return prof
    from . import mode_project as MP
    try:
        card = MP.project_card(project)
        if card is None or not card.game_dir or not card.image or not os.path.isfile(card.image):
            return None
        from .title_reader import read_card
        if not read_card(card.image).port_path:
            return None
        return MP.profile_for_card(card.game_dir, card.version)
    except Exception:                                   # noqa: BLE001 - no port to be had: no title
        return None


def offer_turns(project, rels, probe=True):
    """PAD-565: :func:`offer` for the sounds in turn (PAD-2587: a music bank's songs too)."""
    if not enabled():
        return ("%s=0 leaves sounds in turn out of this app." % GATE_ENV), {}
    prof = project_title(project, probe=probe)
    why = title_refusal(prof, turns=True)
    if why:
        return why, {}
    full = _no_bank_room(prof)

    def why_not(rel):
        if not slot_ok(rel, prof):
            return NOT_SOUND_TURN
        return NO_BANK_ROOM_TURNS % prof.label if full and slot_idx(rel) is None else ""
    return "", {rel: why_not(rel) for rel in rels}


def _no_bank_room(prof):
    """PAD-1378: whether *prof*'s card has no room for a file on a song of the game's own sound banks."""
    # parity: dispatch, the bank-song room table lists Spike 2 builds
    return getattr(prof, "arch", "arm") != "a64" and title_key(prof) in BANK_SONG_NO_ROOM


def offer(project, rels, probe=True):
    """``(title_why, {rel: why})`` for the Audio tab: why no sound of the project's game can have
    files for other modes (``""`` when they can), and per slot why that one cannot (``""`` when it
    can)."""
    if not enabled():
        return ("%s=0 leaves music modes out of this app." % GATE_ENV), {}
    prof = project_title(project, probe=probe)
    why = title_refusal(prof)
    if why:
        return why, {}
    full = _no_bank_room(prof)

    def why_not(rel):
        if not slot_ok(rel, prof):
            return NOT_SOUND
        if full and slot_idx(rel) is None:                  # PAD-1378: a bank song with no room
            return NO_BANK_ROOM % prof.label
        return ""
    return "", {rel: why_not(rel) for rel in rels}


# ---- the files ----------------------------------------------------------------------------------
def _pristine(project, rel):
    """The slot's own sound as it shipped: the ``.orig`` snapshot when a build replaced it, else
    the file in the slot."""
    from ...core import staged_originals
    orig = staged_originals.snapshot_path(project, rel)
    if orig and os.path.isfile(orig):
        return orig
    return os.path.join(project, *rel.split("/"))


#: Simon (2026-12-21: "once that has happened ... there is no reason why the end result should be any different to the
#: first version"): ``{project rel: {"md5", "db": [dB, ...]}}`` - each file an Extract copied out of the card's own
#: records (a music mode's, a file in turn, the jukebox's, an attract flipper sound, a sound on a shot), as the card
#: plays it, with the loudness offset(s) it was written at. While the file and its offset are still those, a Write
#: puts it on as it is (engine ``_LEVEL_ASIS``): no band-limit, level fit or edge fades a second time.
CARD_FILES = ".card_music.json"


def _card_key(project, path):
    p = os.path.abspath(path)
    try:
        rel = os.path.relpath(p, os.path.abspath(project))
    except ValueError:                                  # another drive
        return p
    return p if rel.startswith("..") else rel.replace("\\", "/")


def _md5_of(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def card_files(project):
    """The project's :data:`CARD_FILES` record (``{}`` when it has none)."""
    try:
        with open(os.path.join(project, CARD_FILES), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def remember_card_files(project, files):
    """Add *files* ``{path: {dB, ...}}`` - copied out of the card by an Extract - to :data:`CARD_FILES`."""
    if not files:
        return
    rec = card_files(project)
    for path, dbs in files.items():
        if not os.path.isfile(path):
            continue
        key = _card_key(project, path)
        old = rec.get(key) if isinstance(rec.get(key), dict) else {}
        md5 = _md5_of(path)
        was = set(old.get("db") or []) if old.get("md5") == md5 else set()
        rec[key] = {"md5": md5, "db": sorted(was | {int(d or 0) for d in dbs})}
    with open(os.path.join(project, CARD_FILES), "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, sort_keys=True)


def card_gain_built(cfg_text):
    """True when a card's ``sounds.cfg`` (*cfg_text*) carries PAD-1909 loudness lines (``mgain`` / ``mroom``): its
    music mode files were built with a row's default and room to turn up in them, which the runtime takes back off, so
    an Extract's copy of one is not what the card plays at the row's default and is never put back on as it is."""
    return any(l.startswith(("mgain\t", "mroom\t")) for l in str(cfg_text or "").split("\n"))


def card_file_as_is(project, src, db=0, eq=None):
    """True when *src* is still a file an Extract copied out of the card (:data:`CARD_FILES`, by its bytes), at the
    loudness offset it was written at (*db*) and with no EQ of its own: it goes on as the card already plays it."""
    if eq or not src or not os.path.isfile(src):
        return False
    got = card_files(project).get(_card_key(project, src))
    if not isinstance(got, dict) or int(db or 0) not in set(got.get("db") or []):
        return False
    try:
        return _md5_of(src) == got.get("md5")
    except OSError:
        return False


def convert(project, rel, mode, src, log=None, eq=None):
    """*src* made into slot *rel*'s own format (channels, rate, bit depth; never trimmed), kept in
    the project's write cache and reused while neither changes. Returns the WAV's path. Raises
    :class:`SoundModeError` with the reason when it cannot be made.

    *eq* (PAD-1774) is the file's own EQ (:meth:`Modes.eq`): the file goes through its filter chain
    on the way in, as a replacement does. The cache is keyed on it, so one file at two EQs is two
    conversions (and two records)."""
    from ...core import audio_eq
    eq = audio_eq.compact(eq) if eq else {}
    from ...core.audio_slots import AudioSlot, stage_replacement
    from ...core.audio import detect_audio_info
    if not os.path.isfile(src):
        raise SoundModeError("%s is not there any more" % src)
    pristine = _pristine(project, rel)
    st, sp = os.stat(src), os.stat(pristine)
    # not keyed on the mode: one file in several modes of a slot is one conversion (and one record)
    ident = [os.path.abspath(src), st.st_size, st.st_mtime_ns,
             os.path.abspath(pristine), sp.st_size, sp.st_mtime_ns, rel]
    if eq:
        ident.append(sorted(eq.items()))
    key = hashlib.md5(json.dumps(ident).encode()).hexdigest()[:16]
    cache = os.path.join(project, CACHE_DIR)
    out = os.path.join(cache, "%s.wav" % key)
    if os.path.isfile(out) and os.path.getsize(out) > 44:
        return out
    os.makedirs(cache, exist_ok=True)
    info = detect_audio_info(pristine)
    if info is None:
        raise SoundModeError("the slot's own sound (%s) cannot be read" % os.path.basename(pristine))
    tmp = os.path.join(cache, "%s.part.wav" % key)
    shutil.copyfile(pristine, tmp)
    ok, why = stage_replacement(AudioSlot(rel_path=rel, abs_path=tmp, ext=".wav", info=info, size=0), src,
                                trim_to_length=False, eq=eq or None)
    if not ok:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise SoundModeError("%s could not be made into the slot's format (%s)"
                             % (os.path.basename(src), why))
    os.replace(tmp, out)
    if log:
        log("%s: %s (%s) made into the slot's format%s." % (
            who(mode), os.path.basename(src), what(rel, mode), " (%s)" % why if why else ""), "info")
    return out


def cut(wav, frames, out_dir=None):
    """*wav* (a converted PCM WAV) cut to its first *frames* card samples (44.1 kHz), as a copy
    beside it (or in *out_dir*: PAD-1741, a project's own sound never gets a copy beside it),
    kept while it is there. Returns the copy's path."""
    import wave
    out = "%s.cut%d.wav" % (os.path.splitext(wav if out_dir is None else
                                             os.path.join(out_dir, os.path.basename(wav)))[0],
                            int(frames))
    if os.path.isfile(out) and os.path.getsize(out) > 44:
        return out
    with wave.open(wav, "rb") as r:
        params = r.getparams()
        n = int(round(int(frames) * r.getframerate() / 44100.0))
        data = r.readframes(min(n, r.getnframes()))
    tmp = out + ".part"
    with wave.open(tmp, "wb") as w:
        w.setparams(params)
        w.writeframes(data)
    os.replace(tmp, out)
    return out


# ---- the runtime's table ------------------------------------------------------------------------
def cfg_text(live, count, sounds, only, record=(), turns=(), bsids=(), tsids=(), randoms=(),
             attract=None, jukebox=None, shots=None, intro=None, speak=None, aclips=None, profile=None):
    """``sounds.cfg``: *live* the setting's value address, *count* the modes (0: no MUSIC MODE,
    the card has sounds in turn only), *sounds* ``[(mode, sound id, descriptor bytes)]`` (a
    *only* when the card carries no modes, *turns* ``[(k, slot key, file k's key)]`` the sounds in
    turn (PAD-565: ``turn`` lines, the record keys the runtime swaps at the game's lookup).
    PAD-608: *bsids* ``[(mode, sound id, bank sound id)]`` and *tsids* ``[(k, slot key, sound id,
    bank sound id)]``, the files in a sound bank (``bsid`` / ``tsid`` lines: the runtime points the
    game's requests at the bank's id); PAD-1005: a *tsids* entry ``(k, key, sound id, bank sound
    id, m)`` is music mode m's own file k in turn (:func:`mode_turn_key`), its line a 6th field. PAD-638: *randoms* the slot keys whose files play at random
    (``random`` lines).
    PAD-553: *record* (:func:`card_record`) goes in as comment lines the runtime skips, so an
    extract of the card brings the modes back (:func:`read_card_record`).
    PAD-641: *attract* ``{"request", "key", "switches": [id, ...], "files": [(key, ms), ...]}``, the
    flipper buttons' sounds in attract: an ``attract`` line (the carrier, its own record's key, the
    buttons' switch ids) and an ``afile`` line per file (its record's key, its length in ms);
    PAD-645: and with ``"quiet"`` (a silent record's key) an ``aquiet`` line: the game's own sound
    at a press plays it instead.
    PAD-685: *jukebox* ``{"modes": [(start site, [intro clip names], [record keys], pool)], "songs":
    [(weight, record key, clip name or "", pool)]}``, a ``jmode`` line per song mode and a ``jsong`` line per
    song (pad_mode_runtime.c "the jukebox"); PAD-1007: a pool other than 0 ends the line. PAD-1012: a
    song's 5th field, its number when it is in several pools (one number on each pool's copy), follows
    its pool (written then even when 0).
    PAD-945: *shots* ``{"request", "key", "files": [(mode id, switch id, record key, ms[, lit]), ...]}``,
    the sounds on the shots of the game's modes: a ``gshot`` line (the carrier, its own record's key)
    and a ``gsfile`` line per file (pad_mode_runtime.c "a sound on a shot"); round 2: a row with a
    condition on its shot's insert (*lit*, one of :data:`SHOT_LIT`) adds its class as a 7th field.
    PAD-1114: *intro* ``{"request", "key", "host", "ms"}``, the co-op intro's sound: a ``cintro`` line (the carrier, its
    own record's key, the sound's record key, its length in ms; pad_mode_runtime.c "the intro"). PAD-1123: its
    ``picks`` ``[(character number, record key, ms)]``, the co-op characters' sounds once picked on the same carrier: a
    ``cpick`` line each (with no ``host`` of the intro's, no ``cintro`` line). PAD-1317: its ``ceremony`` ``(record
    key, ms)``, the co-op awards ceremony's music on the same carrier: a ``ccer`` line. PAD-1611: its ``select``
    ``(record key, ms)``, the character select's music on the same carrier: a ``cselm`` line. PAD-1637: its
    ``by_mode`` ``[(role, music mode, record key, ms)]``, a co-op sound's own file in a music mode 2..: its line with
    the mode as a last field. PAD-1908: *profile* ``(live, profiles, music modes)``, AUDIO PROFILE's value address:
    a ``profile`` line (the runtime's sounds play the combined mode of :mod:`.audio_profiles`)."""
    lines = ["# PAD-494 music modes: the operator's MUSIC MODE picks which descriptor each sound id plays"]
    if only:
        lines.append("only")
    if count:
        lines.append("setting\t0x%08x\t%d" % (int(live), int(count)))
    if profile:
        lines.append("profile\t0x%08x\t%d\t%d" % tuple(int(v) for v in profile))
    for mode, sid, desc in sounds:
        lines.append("sound\t%d\t%d\t%s" % (int(mode), int(sid), bytes(desc).hex()))
    for k, slot, host in turns:
        lines.append("turn\t%d\t%s\t%s" % (int(k), bytes(slot).hex(), bytes(host).hex()))
    for mode, sid, bank in bsids:
        lines.append("bsid\t%d\t%d\t%d" % (int(mode), int(sid), int(bank)))
    for k, slot, sid, bank, *m in tsids:
        lines.append("tsid\t%d\t%s\t%d\t%d" % (int(k), bytes(slot).hex(), int(sid), int(bank))
                     + ("\t%d" % int(m[0]) if m else ""))       # PAD-1005: a music mode's own
    for slot in randoms:
        lines.append("random\t%s" % bytes(slot).hex())
    if attract and attract.get("files"):
        lines.append("attract\t%d\t%s\t%s" % (int(attract["request"]), bytes(attract["key"]).hex(),
                                               ",".join(str(int(i)) for i in attract["switches"])))
        for k, (key, ms) in enumerate(attract["files"], 1):
            lines.append("afile\t%d\t%s\t%d" % (k, bytes(key).hex(), int(ms)))
        if attract.get("quiet"):
            lines.append("aquiet\t%s" % bytes(attract["quiet"]).hex())
        if attract.get("gap_ms"):
            lines.append("agap\t%d" % int(attract["gap_ms"]))      # PAD-641 round 2
    if jukebox and jukebox.get("modes") and jukebox.get("songs"):
        for site, clips, keys, *pool in jukebox["modes"]:
            lines.append("jmode\t%s\t%s\t%s" % (site or "-", ",".join(clips) or "-",
                                                 ",".join(bytes(k).hex() for k in keys))
                         + ("\t%d" % int(pool[0]) if pool and pool[0] else ""))
        for weight, key, clip, *pool in jukebox["songs"]:
            same = int(pool[1]) if len(pool) > 1 and pool[1] else 0          # PAD-1012
            lines.append("jsong\t%d\t%s\t%s" % (int(weight), bytes(key).hex(), clip or "-")
                         + ("\t%d" % int(pool[0]) if pool and (pool[0] or same) else "")
                         + ("\t%d" % same if same else ""))
    if shots and shots.get("files"):
        lines.append("gshot\t%d\t%s" % (int(shots["request"]), bytes(shots["key"]).hex()))
        for k, row in enumerate(shots["files"], 1):
            mode, sw, key, ms = row[:4]
            lit = row[4] if len(row) > 4 else ""
            lines.append("gsfile\t%d\t%d\t%d\t%s\t%d" % (k, int(mode), int(sw), bytes(key).hex(), int(ms))
                         + ("\t%d" % SHOT_LIT.index(lit) if lit else ""))
    if intro and intro.get("host"):
        lines.append("cintro\t%d\t%s\t%s\t%d" % (int(intro["request"]), bytes(intro["key"]).hex(),
                                                   bytes(intro["host"]).hex(), int(intro["ms"])))
    for n, host, ms in (intro or {}).get("picks") or ():     # PAD-1123: a co-op character's sound once picked
        lines.append("cpick\t%d\t%d\t%s\t%s\t%d" % (int(n), int(intro["request"]), bytes(intro["key"]).hex(),
                                                     bytes(host).hex(), int(ms)))
    if (intro or {}).get("ceremony"):                         # PAD-1317: the awards ceremony's music
        host, ms = intro["ceremony"]
        lines.append("ccer\t%d\t%s\t%s\t%d" % (int(intro["request"]), bytes(intro["key"]).hex(), bytes(host).hex(),
                                                int(ms)))
    if (intro or {}).get("select"):                           # PAD-1611: the character select's music
        host, ms = intro["select"]
        lines.append("cselm\t%d\t%s\t%s\t%d" % (int(intro["request"]), bytes(intro["key"]).hex(), bytes(host).hex(),
                                                 int(ms)))
    for role, m, host, ms in (intro or {}).get("by_mode") or ():   # PAD-1637: a co-op sound's own in music mode m
        req, key = int(intro["request"]), bytes(intro["key"]).hex()
        n = picked_of(role)
        if n:
            lines.append("cpick\t%d\t%d\t%s\t%s\t%d\t%d" % (n, req, key, bytes(host).hex(), int(ms), int(m)))
        else:
            lines.append("%s\t%d\t%s\t%s\t%d\t%d" % ("ccer" if is_ceremony(role) else "cselm" if is_select(role)
                                                       else "cintro", req, key, bytes(host).hex(), int(ms), int(m)))
    for k, host, ms in (speak or {}).get("words") or ():     # PAD-1589: a spoken score's word
        lines.append("sword\t%d\t%d\t%s\t%s\t%d" % (int(k), int(speak["request"]), bytes(speak["key"]).hex(),
                                                     bytes(host).hex(), int(ms)))
    for snd in (aclips or {}).get("sounds") or ():   # PAD-1747: an attract item's sound
        k, host, ms = snd[:3]
        sid = int(snd[3]) if len(snd) > 3 and snd[3] else 0     # PAD-1797: its bank sid, in a sound bank
        lines.append("aclip\t%d\t%d\t%s\t%s\t%d" % (int(k), int(aclips["request"]), bytes(aclips["key"]).hex(),
                                                     bytes(host or bytes(8)).hex(), int(ms))
                     + ("\t%d" % sid if sid else ""))
    lines += list(record)
    return "\n".join(lines) + "\n"


# ---- the card's record (PAD-553) ----------------------------------------------------------------
#: the comment lines of ``sounds.cfg`` that say what the project gave the card: a mode's name
#: (``#mode <m> <name>``) and a slot's file for a mode (``#file <m> <slot idx> <record idx> <dB or
#: -> <slot rel> <the file's own name>``), TAB-separated. The runtime skips every ``#`` line.
REC_MODE, REC_FILE = "#mode", "#file"
#: PAD-565: a slot's file in turn: ``#turn <k> <slot idx> <record idx> <dB or -> <slot rel>
#: <the file's own name>``
REC_TURN = "#turn"
#: PAD-638: a slot whose files in turn play at random: ``#random <slot idx> <slot rel>``
REC_RANDOM = "#random"
#: PAD-638: music mode m's own file k in turn: ``#mturn <m> <k> <slot idx> <record idx> <dB or ->
#: <slot rel> <the file's own name>``; and ``#mrandom <m> <slot idx> <slot rel>`` when they play at
#: random
REC_MTURN, REC_MRANDOM = "#mturn", "#mrandom"
#: PAD-641: a flipper button sound in attract: ``#attract <k> <slot idx> <record idx> - <slot rel>
#: <the file's own name>`` (the slot is the carrier's)
REC_ATTRACT = "#attract"
#: PAD-641 round 2: the time between two of them: ``#agap <seconds>``
REC_AGAP = "#agap"
#: PAD-685: a jukebox song: ``#jsong <k> <slot idx> <record idx> <weight> <slot rel> <the file's own
#: name> [<pool>]`` (its intro clip, when it has one, is in the video bank as ``jukebox.clip_name(k)``;
#: PAD-1007: its pool's key, none for the song modes')
REC_JSONG = "#jsong"
#: PAD-945: a sound on a shot: ``#gshot <k> <slot idx> <record idx> <mode id> <switch id> <slot rel>
#: <the file's own name> <the mode's name> <the switch's name> [<lit>]`` (the slot is the carrier's;
#: round 2: the condition on the shot's insert, one of :data:`SHOT_LIT`, when it has one)
REC_GSHOT = "#gshot"
#: PAD-608: a file in a sound bank names its record as ``<bank category>:<record idx>`` (an app
#: before PAD-608 skips such a line: its record field is not a number)
_BANK_HOST = re.compile(r"^(\d{1,2}):(\d+)$")


def _rec_host(u):
    """The record field of a used entry *u*: ``<bank>:<record>`` for a file in a sound bank."""
    if u.get("bank") is not None and u.get("bank_idx") is not None:
        return "%d:%d" % (int(u["bank"]), int(u["bank_idx"]))
    return str(int(u["host"]))


def _rec_slot(u):
    """The slot field of a used entry *u*: its idx, or PAD-2587 a music bank's song's :func:`bank_slot_key` (a Spike 3
    build's entries have the song's bare record number, which read back as that idx's sound)."""
    return slot_key(u["rel"]) if slot_idx(u["rel"]) is None and bank_slot(u["rel"]) else int(u["slot"])


def _read_host(text):
    """``(record idx, bank category or None)`` of a record field (:func:`_rec_host`)."""
    m = _BANK_HOST.match(text.strip())
    if m:
        return int(m.group(2)), int(m.group(1))
    return int(text), None


def _read_slot(text, rel):
    """The slot number of a record line whose sound is *rel*: *text*, but a music bank's song's from its own name
    (:func:`_rec_slot`; PAD-2587: a Spike 3 card written before that has the bare record number)."""
    return slot_key(rel) if slot_idx(rel) is None and bank_slot(rel) else int(text)


def _rec_word(text):
    """*text* as one field of a record line: no TAB or line break in it."""
    return re.sub(r"[\t\r\n]+", " ", str(text or "")).strip()


def card_record(modes, used):
    """The record lines for a card built with *modes* (a :class:`Modes`): every mode's name, and
    for every file that landed (*used*, the engine's entries: ``rel``, ``slot``, ``mode``,
    ``host``, ``db`` and ``lines``, how many sound ids play it) the record holding it (PAD-608:
    ``bank`` and ``bank_idx`` for one in a sound bank)."""
    out = ["# PAD-553 what the project gave the card, for an extract of it to bring back"]
    out += ["%s\t%d\t%s" % (REC_MODE, m, _rec_word(modes.name(m))) for m in range(1, modes.count + 1)]
    for u in used:
        if not u.get("lines"):
            continue
        m = int(u["mode"])
        if modes.profile_of(m):                     # PAD-1908: an audio profile's sound: the project's settings
            continue                                # make it again, and an extract would read it as a music mode
        if is_intro(m) or is_speak(m) or is_aclip(m):   # PAD-1114: it comes from the intro video, kept by co-op's
            continue                                # own (PAD-1589: the spoken words, made by every Write; PAD-1747: the
            #                                         attract items' sounds, kept by the attract record)
        if is_juke(m):
            k = turn_of(m)
            src = modes.jukebox[k - 1] if 0 < k <= len(modes.jukebox) else ""
            box = (modes.juke_plan or {}).get("box")
            weight = box.songs[k - 1].weight if box is not None and 0 < k <= len(box.songs) else 2
            pool = box.songs[k - 1].pool if box is not None and 0 < k <= len(box.songs) else ""
            out.append("\t".join([REC_JSONG, str(k), str(int(u["slot"])), _rec_host(u), str(int(weight)),
                                  _rec_word(u["rel"]),
                                  _rec_word(os.path.basename(str(src).replace("\\", "/")))]
                                 + ([_rec_word(pool)] if pool and pool != "songs" else [])))
            continue
        if is_shot(m):
            k = shot_of(m)
            row = modes.shots[k - 1] if 0 < k <= len(modes.shots) else {}
            out.append("\t".join([REC_GSHOT, str(k), str(int(u["slot"])), _rec_host(u),
                                  str(int(row.get("mode", 0))), str(int(row.get("switch", 0))),
                                  _rec_word(u["rel"]),
                                  _rec_word(os.path.basename(str(row.get("file") or "").replace("\\", "/"))),
                                  _rec_word(row.get("mode_name")), _rec_word(row.get("switch_name"))]
                                 + ([row["lit"]] if row.get("lit") else [])))
            continue
        if is_attract(m):
            k = attract_of(m)
            if k == ATTRACT_QUIET:                  # the build's own silence: nothing to bring back
                continue
            src = modes.attract[k - 1] if 0 < k <= len(modes.attract) else ""
            out.append("\t".join([REC_ATTRACT, str(k), str(int(u["slot"])), _rec_host(u), "-",
                                  _rec_word(u["rel"]),
                                  _rec_word(os.path.basename(str(src).replace("\\", "/")))]))
            continue
        if is_mode_turn(m):
            mm, k = mode_turn_of(m)
            files = (modes.mode_turns.get(u["rel"]) or {}).get(mm) or []
            src = files[k - 2] if 0 <= k - 2 < len(files) else ""
            db = u.get("db")
            out.append("\t".join([REC_MTURN, str(mm), str(k), str(_rec_slot(u)), _rec_host(u),
                                  "-" if db is None else str(int(db)), _rec_word(u["rel"]),
                                  _rec_word(os.path.basename(str(src).replace("\\", "/")))]))
            continue
        if is_turn(m):
            files = modes.turns.get(u["rel"]) or []
            src = files[turn_of(m) - 2] if 0 <= turn_of(m) - 2 < len(files) else ""
        else:
            src = (modes.slots.get(u["rel"]) or {}).get(m, "")
        db = u.get("db")
        out.append("\t".join([REC_TURN if is_turn(m) else REC_FILE,
                               str(turn_of(m) if is_turn(m) else m), str(_rec_slot(u)), _rec_host(u),
                              "-" if db is None else str(int(db)), _rec_word(u["rel"]),
                              _rec_word(os.path.basename(str(src).replace("\\", "/")))]))
    landed = {u["rel"]: _rec_slot(u) for u in used if u.get("lines") and is_turn(u["mode"])
              and not is_mode_turn(u["mode"]) and not is_juke(u["mode"]) and not is_shot(u["mode"])}
    out += ["%s\t%d\t%s" % (REC_RANDOM, landed[rel], _rec_word(rel))
            for rel in sorted(modes.random) if rel in landed]
    mlanded = {(u["rel"], mode_turn_of(u["mode"])[0]): _rec_slot(u) for u in used
               if u.get("lines") and is_mode_turn(u["mode"])}
    out += ["%s\t%d\t%d\t%s" % (REC_MRANDOM, m, mlanded[(rel, m)], _rec_word(rel))
            for rel in sorted(modes.mode_random) for m in sorted(modes.mode_random[rel])
            if (rel, m) in mlanded]
    if modes.attract_gap and any(u.get("lines") and is_attract(u["mode"]) for u in used):
        out.append("%s\t%d" % (REC_AGAP, int(modes.attract_gap)))
    return out


def read_card_record(text):
    """``{"names": [...], "files": [{"mode", "slot", "host", "db", "rel", "name"}]}`` (and
    ``"turns"`` ``[{"turn", "slot", "host", "db", "rel", "name"}]`` when the card plays sounds in
    turn, PAD-565; ``"random"`` ``[{"slot", "rel"}]`` the slots of them that play at random,
    PAD-638; ``"attract"`` ``[{"k", "slot", "host", "rel", "name"}]`` when its flipper buttons
    play sounds in attract, PAD-641; ``"shots"`` ``[{"k", "slot", "host", "mode", "switch", "rel",
    "name", "mode_name", "switch_name"}]`` when the game's modes play sounds on shots, PAD-945)
    from a card's ``sounds.cfg`` (*text*), or ``None``
    when it has no record (a card written before PAD-553). PAD-608: an entry whose file is in a
    sound bank has ``"bank"``, the bank's category, and ``"host"`` is the bank's record."""
    names, files, turns, rnd, attract, seen = {}, [], [], [], [], False
    mturns, mrnd, juke, gshots = [], [], [], []
    agap = 0
    for line in str(text or "").splitlines():
        f = line.split("\t")
        try:
            if f[0] == REC_MODE and len(f) >= 3:
                seen = True
                m = int(f[1])
                if 1 <= m <= MAX_MODES:
                    names[m] = f[2].strip()
            elif f[0] == REC_FILE and len(f) >= 6:
                seen = True
                m = int(f[1])
                if 2 <= m <= MAX_MODES:
                    host, bank = _read_host(f[3])
                    files.append(dict({"mode": m, "slot": _read_slot(f[2], f[5]), "host": host,
                                       "db": None if f[4] == "-" else (clean_level(f[4]) or 0),
                                       "rel": f[5], "name": f[6] if len(f) > 6 else ""},
                                      **({"bank": bank} if bank is not None else {})))
            elif f[0] == REC_TURN and len(f) >= 6:
                seen = True
                k = int(f[1])
                if 2 <= k <= TURN_MAX:
                    host, bank = _read_host(f[3])
                    turns.append(dict({"turn": k, "slot": _read_slot(f[2], f[5]), "host": host,
                                       "db": None if f[4] == "-" else (clean_level(f[4]) or 0),
                                       "rel": f[5], "name": f[6] if len(f) > 6 else ""},
                                      **({"bank": bank} if bank is not None else {})))
            elif f[0] == REC_RANDOM and len(f) >= 3:
                rnd.append({"slot": _read_slot(f[1], f[2]), "rel": f[2]})
            elif f[0] == REC_MTURN and len(f) >= 7:
                seen = True
                m, k = int(f[1]), int(f[2])
                if 2 <= m <= MAX_MODES and 2 <= k <= TURN_MAX:
                    host, bank = _read_host(f[4])
                    mturns.append(dict({"mode": m, "turn": k, "slot": _read_slot(f[3], f[6]), "host": host,
                                        "db": None if f[5] == "-" else (clean_level(f[5]) or 0),
                                        "rel": f[6], "name": f[7] if len(f) > 7 else ""},
                                       **({"bank": bank} if bank is not None else {})))
            elif f[0] == REC_MRANDOM and len(f) >= 4:
                mrnd.append({"mode": int(f[1]), "slot": _read_slot(f[2], f[3]), "rel": f[3]})
            elif f[0] == REC_ATTRACT and len(f) >= 6:
                seen = True
                k = int(f[1])
                if 1 <= k <= ATTRACT_MAX:
                    host, bank = _read_host(f[3])
                    attract.append(dict({"k": k, "slot": int(f[2]), "host": host, "rel": f[5],
                                         "name": f[6] if len(f) > 6 else ""},
                                        **({"bank": bank} if bank is not None else {})))
            elif f[0] == REC_GSHOT and len(f) >= 7:          # PAD-945
                seen = True
                k = int(f[1])
                if 1 <= k <= SHOT_MAX:
                    host, bank = _read_host(f[3])
                    gshots.append(dict({"k": k, "slot": int(f[2]), "host": host, "mode": int(f[4]),
                                        "switch": int(f[5]), "rel": f[6], "name": f[7] if len(f) > 7 else "",
                                        "mode_name": f[8] if len(f) > 8 else "",
                                        "switch_name": f[9] if len(f) > 9 else "",
                                        "lit": f[10] if len(f) > 10 and f[10] in SHOT_LIT else ""},
                                       **({"bank": bank} if bank is not None else {})))
            elif f[0] == REC_AGAP and len(f) >= 2:
                agap = clean_gap(f[1])
            elif f[0] == REC_JSONG and len(f) >= 6:          # PAD-685
                seen = True
                juke.append({"k": int(f[1]), "slot": int(f[2]), "host": int(f[3]),
                             "weight": int(f[4]) if f[4].isdigit() else 2, "rel": f[5],
                             "name": f[6] if len(f) > 6 else "",
                             "pool": f[7] if len(f) > 7 and f[7] else "songs"})     # PAD-1007
        except ValueError:
            continue
    if not seen:
        return None
    top = max(list(names) + [0])
    out = {"names": [names.get(m, "") for m in range(1, top + 1)], "files": files}
    if turns:
        out["turns"] = turns
        if rnd:
            out["random"] = rnd
    if attract:
        out["attract"] = sorted(attract, key=lambda a: a["k"])
        if agap:
            out["attract_gap"] = agap
    if mturns:
        out["mode_turns"] = mturns
        if mrnd:
            out["mode_random"] = mrnd
    if juke:
        out["jukebox"] = sorted(juke, key=lambda j: j["k"])
    if gshots:
        out["shots"] = sorted(gshots, key=lambda g: g["k"])
    return out


def card_bank_records(rec):
    """``{bank category: {record idx, ...}}``: the records of the app's sound banks a card's record
    (:func:`read_card_record`) names (PAD-608: files in a sound bank), for an extract to decode."""
    out = {}
    for f in (list((rec or {}).get("files") or ()) + list((rec or {}).get("turns") or ())
              + list((rec or {}).get("mode_turns") or ())             # (PAD-1005)
              + list((rec or {}).get("attract") or ()) + list((rec or {}).get("shots") or ())):
        if f.get("bank") is not None:
            out.setdefault(int(f["bank"]), set()).add(int(f["host"]))
    return out
