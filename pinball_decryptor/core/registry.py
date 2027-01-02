"""Manufacturer plugin registry.

Each plugin module under :mod:`pinball_decryptor.plugins` defines a
:class:`Manufacturer` subclass and calls :func:`register_manufacturer` at
import time.  :func:`load_plugins` imports every known plugin so its
``register()`` runs.
"""

import importlib
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from .config import EXTRACT_PHASES, WRITE_PHASES
from .pipeline_base import ReadCardPipeline
from .prereqs import Prerequisite  # re-exported for plugins

# Plugins are imported in this order at startup.  Order drives the
# dropdown ordering; auto-detect tries them in this sequence too.
_PLUGIN_MODULES = [
    "pinball_decryptor.plugins.pb",
    "pinball_decryptor.plugins.pedretti",
    # AP must precede spooky: AP's detector is key-validated (only claims
    # .pkg files that decrypt to a ZIP with the AP key), while spooky's
    # generic AES-magic fallback would otherwise grab AP packages first.
    "pinball_decryptor.plugins.ap",
    "pinball_decryptor.plugins.spooky",
    "pinball_decryptor.plugins.bof",
    "pinball_decryptor.plugins.jjp",
    "pinball_decryptor.plugins.cgc",
    "pinball_decryptor.plugins.williams",
    "pinball_decryptor.plugins.pinball2000",
    "pinball_decryptor.plugins.pinmame_classic",
    "pinball_decryptor.plugins.dp",
    "pinball_decryptor.plugins.stern",
]


# ---------------------------------------------------------------------------
# Data classes describing what a plugin exposes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Game:
    key: str               # "alien", "halloween", ...
    display: str           # "Alien", "Halloween", ...
    manufacturer_key: str  # "pb", "spooky", ...
    notes: str = ""        # optional UI-visible hint shown in detect badge
    # Optional sub-format/era discriminator for manufacturers that handle
    # multiple hardware generations under one picker entry (e.g. Stern:
    # "spike2" SD-card images vs "whitestar"/"sam" MAME ROM zips).  The GUI
    # re-applies the capability-dependent layout when the detected era
    # differs from the manufacturer's current era.  Empty = single-era.
    era: str = ""
    # Whether decryption/extraction is currently possible at all.
    # Set False for games whose encryption key isn't known or whose
    # format isn't (yet) implemented — picker shows them greyed out
    # with a tooltip explaining the reason.
    supported: bool = True
    unsupported_reason: str = ""


@dataclass(frozen=True)
class Capabilities:
    """Which tabs / actions the GUI should expose for this manufacturer."""
    extract: bool = True
    write: bool = False
    modpack: bool = False
    apply_delta: bool = False
    iso: bool = False
    # Runtime-capture path: spawn an emulator (e.g. PinMAME via
    # libpinmame), capture composed DMD frames + audio while attract
    # mode plays, and emit per-cinematic MP4s.  Used by Williams.
    capture: bool = False
    # Emulate tab: run the manufacturer's OWN game binary on this PC under
    # qemu-user with LD_PRELOAD hardware shims, in a window, with sound and
    # keyboard input.  Unlike ``capture`` this is interactive and is NOT driven
    # by the image on the Input box — it runs a prepared root filesystem built
    # from a card image by the rig in ``tools/spike2_emu`` (see
    # gui/emulate_tab.py).  Used by Stern Spike 2.  Windows only in practice:
    # the rig runs inside WSL and draws through WSLg.
    emulate: bool = False
    # Emulate tab for Jersey Jack.  A SEPARATE flag from ``emulate`` rather
    # than a shared one, because ``emulate`` is read at exactly one place to
    # gate exactly one frame — two manufacturers setting it True would both
    # get the STERN panel.  The two rigs have almost nothing in common beyond
    # "runs inside WSL": JJP's game is a native x86-64 binary (no qemu-user,
    # no GL bridge, no video bridge) but it cannot run at all without the
    # purple Sentinel USB key, which supplies the AES key its code is
    # encrypted with.  See gui/jjp_emulate_tab.py and tools/jjp_emu.
    emulate_jjp: bool = False
    # Emulate tab for Stern **Spike 1** (the DMD era).  Its own flag for the
    # same reason as ``emulate_jjp``: the rig is a *third* one — a static armel
    # ELF under a patched qemu-user with a CUSE device model, root-only — and
    # it is era-gated within the Stern plugin (Spike 2 sets ``emulate``, the
    # Spike 1 era sets this).  See gui/spike1_emulate_tab.py and tools/spike1_emu.
    emulate_spike1: bool = False
    # Emulate tab for American Pinball.  Its own rig (tools/ap_emu): the
    # games are SkeletonGame Python programs with the framework's own
    # simulator (FakePinPROC), so the rig supplies only what the machine's OS
    # did - the Python, a machine at rest, a window, switches.  No key beyond
    # the .pkg's, no CPU emulation.  See webui/tabs/emulate_ap.py.
    emulate_ap: bool = False
    # Emulate tab for Barrels of Fun.  Its own flag for the same reason as
    # the two above: a fourth rig (tools/bof_emu) - a native x86-64 Godot game
    # whose only missing piece is the USB serial hardware (FAST Neuron,
    # expansion LED bus, BoF's BICS board), which the rig answers.  No key,
    # no CPU emulation.  See webui/tabs/emulate_bof.py.
    emulate_bof: bool = False
    # Emulate tab for Dutch Pinball.  A fifth rig (tools/dp_emu), its own flag
    # for the same reason: The Big Lebowski is a native x86-64 program that
    # ships its own P-ROC simulator (`fakepinproc`), so the rig supplies only
    # what the machine's disk image gave it - no emulation, no key.  See
    # webui/tabs/emulate_dp.py.
    emulate_dp: bool = False
    # Emulate tab for Spooky Pinball (PAD-266).  Its own flag for the same
    # reason: a sixth rig (tools/spooky_emu) - a native x86-64 Unity game in
    # its own desktop mode, whose one missing piece is Spooky's Warden board
    # on USB serial.  Beetlejuice only so far; the tab says which games it
    # runs.  See webui/tabs/emulate_spooky.py.
    emulate_spooky: bool = False
    # Emulate tab for Pinball Brothers (PAD-271).  Its own flag for the same
    # reason: a seventh rig (tools/pb_emu) - Predator's two native x86-64
    # programs (pinprog, vidprog), whose one missing piece is the FAST
    # Neuron and its boards on USB serial.  Alien, ABBA and Queen are not
    # FAST machines: the tab runs them on a second rig (tools/pbio_emu) and
    # says which games it runs.  See webui/tabs/emulate_pb.py.
    emulate_pb: bool = False
    # Emulate tab for Chicago Gaming (PAD-2382).  Its own flag for the same
    # reason: two more rigs, both ARM programs under qemu-arm (tools/cgc_emu:
    # Medieval Madness, Attack From Mars, Monster Bash, Cactus Canyon;
    # tools/cgcpf_emu: Pulp Fiction).  See webui/tabs/emulate_cgc.py.
    emulate_cgc: bool = False
    # Emulate tab for Stern SAM and Whitestar, Sega and Data East (PAD-2512, PAD-2809, PAD-2812): the game runs in PinMAME, on this
    # computer itself.  See webui/tabs/emulate_sam.py.
    emulate_sam: bool = False
    # Emulate tab for Pedretti Gaming (PAD-2510): tools/pedretti_emu runs
    # Tales of the Arabian Nights' 64-bit ARM program from its update zip.
    # See webui/tabs/emulate_pedretti.py.
    emulate_pedretti: bool = False
    # Emulate tab for Pinball 2000 (PAD-2571): tools/p2k_emu runs the machine
    # from its chip dumps.  See webui/tabs/emulate_pinball2000.py.
    emulate_pinball2000: bool = False
    # Multi-boot tab (item 90): build ONE SD card that carries several
    # complete game images and a boot-time menu (the code selector in
    # tools/spike2_emu/codeselect) - stock code and a custom build on the
    # same machine without swapping cards.  The tab drives mkmulticard.py and
    # selectmedia.py under WSL and hands the result to the flash flow and the
    # Emulate tab.  Its own flag rather than a rider on ``emulate``: the card
    # builder needs no emulator, and a plugin with an Emulate tab does not
    # necessarily have a multi-image card layout.  Used by Stern Spike 2.
    multiboot: bool = False
    # Modes tab (item 127): choreograph a game mode of our own - its trigger,
    # clock, shots and awards, screens, lights and callouts - and play it in the
    # emulator.  A mode is a FILE (item 126): mode.so reads it and re-reads it
    # twice a second, so an edit lands in a RUNNING game inside a second, which
    # is what makes this an editor rather than a form.  Its own flag rather than
    # a rider on ``emulate``: the tab edits a mode file whether or not a rig run
    # is up, and an era could have an emulator without a mode runtime.  Used by
    # Stern Spike 2.  See gui/modes_tab.py and tools/spike2_emu/modes.
    modes: bool = False
    # PAD-1350: the Modes tab's JJP editor - custom modes for the JJP mode SDK
    # (tools/jjp_emu/MODES.md), one folder of mode files per title, checked
    # against the title's port report and built into its install ISO.  Its own
    # flag, never ``modes``: that one also gates the Stern-only Attract, Play
    # Options and Expression Lights tabs.  Used by JJP.  See webui/modes_jjp.py.
    jjp_modes: bool = False
    # PAD-1417: the Modes tab on a Spooky game - the JJP editor's mode files, run inside
    # Spooky's Unity titles by PAD's runtime (tools/spooky_emu/modes), built into the
    # title's update.  Its own flag, as jjp_modes.  See webui/modes_spooky.py.
    spooky_modes: bool = False
    # PAD-2032: the Modes tab on a Pinball Brothers game - the same mode files, run inside
    # the game's own programs by the video modes' preload (tools/padvm/pbmodes.h), built
    # into a small update of PAD's.  Its own flag, as jjp_modes.  See webui/modes_pb.py.
    pb_modes: bool = False
    # PAD-2155: the Modes tab on an American Pinball / Dutch Pinball game - the same mode
    # files, run inside the game's own procgame by Spooky's P-ROC runtime
    # (tools/spooky_emu/modes/proc), built into the game's own update.  Each its own flag,
    # as jjp_modes.  See webui/modes_proc.py and tools/proc_modes.
    ap_modes: bool = False
    dp_modes: bool = False
    # PAD-2156: the Modes tab on a Barrels of Fun game - the same mode files, run inside the
    # game by Looney Tunes' Godot runtime (tools/spooky_emu/modes/godot/pad_modes.gd, ports in
    # tools/bof_emu/modes).  Its own flag, as jjp_modes.  See webui/modes_bof.py.
    bof_modes: bool = False
    # PAD-2162: the Modes tab on a Stern Spike 1 game - the same mode files, compiled by the shared
    # rules core (core/padrules.py) into the game program that Write grows (tools/padvm/s1).  Its own
    # flag, as bof_modes.  See plugins/padrules_modes.py and webui/modes_proc.py.
    spike1_modes: bool = False
    #: PAD-2756: a Stern SAM game's Score feed, over the CPU board's serial plug: all its Network tab has
    #: (plugins/stern/sam_score_feed.py)
    sam_feed: bool = False
    #: PAD-2736: Tales of the Arabian Nights' Score feed, over the machine's own Wi-Fi or cable, with no remote access
    #: (plugins/pedretti/score_feed.py)
    ped_feed: bool = False
    #: PAD-2756: a Stern Whitestar game's, over a spare pin of its driver board (plugins/stern/whitestar_score_feed.py)
    whitestar_feed: bool = False
    # PAD-2162: the Modes tab on a Chicago Gaming remake (Medieval Madness, Attack From Mars, Monster Bash,
    # Cactus Canyon) - the same mode files and rules core, hosted in the remake's game program
    # (plugins/cgc/padrules_cgc.c, padrules_z5.c) and put in by the Write tab.  See plugins/padrules_modes.py and webui/modes_proc.py.
    cgc_modes: bool = False
    #: PAD-2384: custom modes for a Pedretti game (Tales of the Arabian Nights), put into its update by Write
    pedretti_modes: bool = False
    # PAD-2119: the Video Modes tab on a maker with no mode maker of its own, where the video mode engine still
    # delivers: Barrels of Fun, Dutch Pinball and American Pinball (the tab's "Make the machine's files", from the
    # game's own update or package: core/video_mode/deliver.py), Chicago Gaming (its Write builds the project's video
    # modes into the card: plugins/cgc/video_modes.py), Pedretti (its Write puts the project's into the Arabian Nights
    # update: plugins/pedretti/video_modes.py) and Stern Spike 1 (its Write grows the game program by one:
    # plugins/stern/spike1_video_modes.py). Never ``modes``: that one also gates Stern Spike 2's Attract, Play
    # Options, Service Menu and Expression Lights tabs, and the Modes tab.
    video_modes: bool = False
    # Auto-transcribe path: run faster-whisper across the extracted
    # audio files and emit a ``callouts.csv`` mapping each WAV to its
    # spoken text (non-speech samples are skipped via VAD).  The words
    # become each sound's comment, or its name with ``transcribe_renames``.
    transcribe: bool = False
    # Music-ID path: identify the extracted music WAVs online via AcoustID +
    # MusicBrainz (acoustic fingerprint -> title/artist) and name each by song.
    # For band pins (e.g. Stern Led Zeppelin) whose song->index binding is
    # unrecoverable from the firmware but whose music is a commercial recording.
    music_id: bool = False
    # Length-prefixed extract names: surfaces a "Length-prefix names" checkbox
    # on the Extract tab.  When ON, the plugin's extract leads each decoded
    # audio filename with its play length ("01m22s235 - idx0001.wav") so a
    # name sort orders by duration — durations are stable across firmware
    # versions while slot indexes shift, so this is how a modder lines up the
    # same sounds between two extracts (a tester).  app.py passes
    # ``duration_names`` (bool) to the extract factories.  Used by Stern
    # Spike 2, whose sounds are otherwise named only by index.
    audio_duration_names: bool = False
    # Direct-SSD path: read from / write to a physically-connected
    # game SSD instead of an ISO/file.  Surfaces a radio toggle on
    # the Extract / Write tabs swapping the file picker for a drive
    # picker + manual partition override.  Used by JJP.
    direct_ssd: bool = False
    # Dongle-decrypt path: surfaces a "Decrypt using the game's HASP dongle"
    # checkbox on the Extract tab (advanced).  When ticked, app.py routes the
    # ISO extract through the manufacturer's dongle factory instead of the
    # dongle-free one — the game binary is run under an LD_PRELOAD shim that
    # drives the game's OWN decryption via the plugged-in Sentinel/HASP key.
    # This is how a JJP title whose asset encryption isn't reverse-engineered
    # yet (e.g. Sonic) can still be extracted, provided the matching dongle is
    # present.  Windows/WSL only (needs usbipd USB passthrough).  Used by JJP.
    dongle_extract: bool = False
    # Per-category Extract filters: surfaces "Graphics" / "Sounds" /
    # "File System" checkboxes on the Extract tab.  Used by JJP where
    # the encrypted edata tree has two distinct asset categories and
    # a separately-toggled full filesystem dump.  When True, app.py
    # passes ``extract_graphics`` / ``extract_sounds`` / ``full_dump``
    # kwargs to the manufacturer's extract factories.
    asset_filters: bool = False
    # Per-type Extract selection: a tuple of ``(key, label)`` pairs the plugin's
    # Extract supports (e.g. ``(("audio","Audio"),("video","Video"),...)``).  When
    # non-empty the Extract tab shows a default-all-on checkbox per entry, and
    # app.py passes ``extract_categories={key: bool}`` to the extract factories so
    # the user can skip slow/unwanted categories.  Empty -> no checkboxes.
    # An entry may carry a third field, the box's default (PAD-2125).
    extract_categories: tuple = ()
    # PAD-2125: the boxes only add extras (BoF's and Spooky's Godot project)
    # to an Extract that writes everything else regardless, so they say
    # nothing about which output folders an Extract overwrites.
    extract_categories_extra: bool = False
    # Update-version date field: surfaces an "Update version date" control
    # on the Write tab (an Auto checkbox + an editable YYYY.MM.DD entry).
    # Used by BOF, whose game only applies a .fun whose embedded version
    # date is newer than what's installed — the field lets the user see the
    # date Write will stamp and override it (e.g. to force-install official
    # code over a higher-dated mod).  When set, app.py passes
    # ``version_date_override`` (None in Auto mode) to make_write_pipeline.
    write_version_date: bool = False
    # Per-slot audio-loop injection: surfaces a "Loop" checkbox column on the
    # Replace Audio tab (one per track, defaulted ON for tracks whose name
    # contains "LOOP").  When a looped slot's replacement is repacked, the
    # inverse converter adds resource-level forward looping to it.  Used by
    # BOF: Dune plays its mode-music stems once (engine loop is off), so a
    # replacement shorter than the long original goes silent partway through a
    # mode; looping the clip fills the mode (the game's music system fades/
    # stops it on the next song change).  app.py passes the set of looped
    # slot filenames to make_write_pipeline as ``loop_names``.
    audio_loop_inject: bool = False
    # Per-slot "keep full length" override: surfaces a "Full" checkbox column on
    # the Replace-Audio tab.  Only meaningful for plugins that otherwise force a
    # length match (audio_forces_length_match), where it lets the user exempt
    # individual slots from the trim-to-original-length so a longer replacement
    # plays at its full length.  Used by JJP: its Write trims every track to the
    # original slot length by default, but a slot the game doesn't immediately
    # play another sound over (e.g. the end-of-game cue before attract) can hold
    # a longer track.  app.py passes the set of exempt slot paths to the write
    # pipeline as ``keep_full_length_names`` and to staging.
    audio_keep_length_override: bool = False
    # Per-slot replacement loudness: surfaces a "Level" column plus a dB box
    # beside the Replacement preview on the Replace-Audio tab, in dB relative
    # to whatever the build-wide "Replacement loudness" setting does.  Only for
    # plugins whose encoder actually re-levels replacements (Stern Spike 2
    # gains each one to the stock sound's own loudness), where a single global
    # offset moves music and callouts together — a tester replacing a card's
    # music asked for exactly this after finding the Advanced setting was not
    # per clip.  The values are persisted per slot in the folder's
    # .staged_changes.json and read straight off it by the write pipeline.
    audio_level_offset: bool = False
    # PAD-2124: the replacements are leveled when they are staged into the
    # project folder, by the same rule a Stern build's encoder levels them
    # (core/audio_balance.py: matched to the stock sound's loudness, plus the
    # Level column and the project's offset, soft-limited at the ceiling).
    # For the makers whose sounds are loose files the game plays as they are
    # (JJP, Spooky, American Pinball, Pinball Brothers, Barrels of Fun, Dutch
    # Pinball, Chicago Gaming, Pedretti): their build carries the staged file,
    # so leveling it there is what lands on the card. Stern leaves it off: its
    # encoder levels each sound itself, and leveling twice would double it.
    # Audio profiles on these makers: the build takes the profile the Audio
    # tab shows, as these games have no PAD menu row to pick one at the
    # machine (Stern's AUDIO PROFILE row rides its mode runtime).
    audio_level_at_staging: bool = False
    # Optional WPC-DMD decode pass: surfaces a "Decode DMD scenes
    # (experimental, extract-only)" checkbox on the Extract tab.
    # When True, app.py passes ``decode_dmd`` to the extract factory.
    # Used by CGC's WPC remakes (MM/AFM/MB) — the bundled Williams
    # ROM is decoded into PNG scenes + MP4 animations + font sheets
    # under ``dmd/``.  Default OFF because the render is slow (a few
    # minutes) and the output isn't writable back to the eMMC.
    decode_dmd: bool = False
    # Chain-deltas-into-extract: surfaces an optional multi-file "updates
    # to apply on top" picker on the Extract tab.  The user supplies a full
    # image as the input plus the delta(s) needed; the extract auto-applies
    # them in version order so the output is a complete, up-to-date asset
    # set.  When True, app.py passes ``deltas`` (a list of paths) to the
    # extract factory.  Used by Dutch Pinball (The Big Lebowski).
    chain_deltas: bool = False
    # Replace-audio path: surfaces a "Replace Audio" tab that scans the
    # extracted assets folder for loose .wav/.ogg files, lists them as
    # named slots, and lets the user assign + preview a replacement track
    # per slot.  Assignments are format-matched to the original and staged
    # over the extracted files so the normal Write pipeline repacks them.
    # Set True only for plugins whose audio is loose .wav/.ogg in the
    # extract output (JJP, Spooky, American Pinball, Pinball Brothers,
    # Dutch Pinball, Pedretti's decoded PinSound packs) — not CGC
    # (indexed sound banks) or BOF (Godot .sample/.oggvorbisstr).
    replace_audio: bool = False
    # Replace-video path: surfaces a "Replace Video" tab that scans the
    # extracted assets folder for loose video files (.mp4/.mov/.webm/.ogv/…),
    # lists them as named slots, and lets the user assign + embedded-preview a
    # replacement clip per slot.  Assignments are re-encoded to the original's
    # container / codec / resolution (alpha preserved) and staged over the
    # extracted files so the normal Write pipeline repacks them.  Set True only
    # for plugins whose video is loose files Write actually round-trips — JJP
    # (loose containers), Dutch Pinball AAIW (.mp4/.mov; gated off for TBL,
    # whose .cdmd videos have no inverse encoder), and Spooky (the loose
    # video in the game tree, e.g. Halloween's 242 .webm).
    # NOT BOF (no .ogv->.ctex encoder yet) and NOT CGC/Williams (real-time
    # render, no video files to swap).
    replace_video: bool = False
    # Replace-image path: surfaces a "Replace Image" tab that scans the
    # extracted assets folder for loose image files (.png/.jpg/.bmp/…), lists
    # them as named slots with a thumbnail preview, and lets the user assign a
    # replacement per slot.  Assignments are scaled to the original's pixel
    # dimensions (via Pillow) and staged over the extracted files so the normal
    # Write pipeline repacks them.  Set True only for plugins whose images are
    # files Write round-trips — e.g. Stern Spike 2 (loose .png on the SD
    # card, patched in place size-neutral).  PAD-2158 parity: Stern, JJP,
    # Pedretti, Pinball Brothers (loose PNGs in the update), Barrels of Fun
    # (.ctex in the PCK), Spooky (loose files, Unity .assets textures, the
    # Godot PCK), Dutch Pinball (AAIW PNGs, TBL .cdmd stills through a
    # core.image picture codec) and CGC (display_art into cgc.so).  Not
    # Williams / classic PinMAME: no Write, the ROM draws every picture.
    replace_image: bool = False
    # The Scenes tab (and the Images tab's scene tools: Fonts…, Group by
    # scene; Replace Text's scene actions): only where the pictures sit in
    # scene trees the app can lay out - Stern Spike 2 and Spike 3.  Its own
    # switch since PAD-1612 gave JJP a Replace Images tab: JJP's pictures are
    # loose files with no scenes, and the Scenes tab used to follow
    # replace_image alone.
    scenes: bool = False
    # PAD-2160: the Scenes tab for a game made with Godot (Barrels of Fun,
    # Spooky's Looney Tunes): it lays out the text scenes of the Godot project
    # the Extract tab's "Godot project" box recovers (core/godot_scenes.py).
    # Stern Spike 3 Pokemon is Godot too; with ``scenes`` on, the tab shows
    # its Godot scenes when the project has them and no Stern scene trees.
    # Not offered, and why (so the gap is not taken for an oversight):
    # JJP, Pinball Brothers and Pedretti's Tales of the Arabian Nights draw
    # their screens in compiled code, with no scene file to change; Dutch
    # Pinball's screens are Python code and encoded clips; Spooky's Unity
    # titles keep theirs in Unity's binary asset files (see
    # plugins/spooky/unity.py).
    godot_scenes: bool = False
    # PAD-2160: the Scenes tab for American Pinball: the loading screen's
    # bar and the text styles in the card's asset lists
    # (core/ap_screens.py).
    ap_screens: bool = False
    # PAD-2499: the game's animations are runs of single pictures the app can
    # put in order (animation_frames): the Images tab says which picture of
    # which animation one is, plays it, and replaces all of it in one go.
    # Off where animations are video, code or a maker's own packed format.
    animated_pictures: bool = False
    # The pictures are shades of one color (Stern SAM's 16-shade DMD,
    # PAD-583): there is nothing for a color profile to do and no scenes to
    # lay them out in, so the Scenes and Color Profile tabs and the Images
    # tab's Colors bar stay away.
    dmd_shades: bool = False
    # Replace-text path: surfaces a "Replace Text" tab that loads the editable
    # on-screen-text manifest Extract produced (``<assets>/text/strings.tsv`` —
    # see core.text_manifest) and lets the user edit each player-facing display
    # string in place.  Edits are saved straight back to the manifest, and the
    # plugin engine patches every matching string size-neutral at Write time
    # (each replacement must fit its original's byte length).  Set True only for
    # plugins whose Extract writes that manifest — e.g. Stern Spike 2 (LCD text
    # in .radium scene files).
    replace_text: bool = False
    # PAD-2336 The game in your language: the Text and Audio tabs offer Translate (core/translate.py). A maker says so
    # once its texts and callouts have been through it on a real game; what it knows of its own games' translations
    # and text boxes comes from ``stock_translations``, ``text_fitter`` and ``game_words`` below.
    translate: bool = False
    # Flash-image path: surfaces a "Flash image to SD card" action (a button on
    # the Write tab that opens a small dialog) for putting a pre-built image
    # onto a physical card/stick.  For Stern/CGC that is a dd-style raw
    # whole-image write of a ``.img``/``.raw``; for JJP the same surface
    # instead formats the USB stick FAT32/MBR and copies the installer ISO's
    # files onto it and installs its boot code (the machine boots the stick's
    # own installer — a raw-imaged stick fails).  Distinct from the
    # asset-modifying Write/Direct-SD paths.  When True, the GUI calls
    # ``make_flash_pipeline`` and the ``flash_*`` wording attributes below
    # label the button/dialog; raw device writes need Administrator/root.
    flash_image: bool = False
    # Read-card path: surfaces a "Save card as image…" action on the Extract
    # tab's card row, dumping the whole physical card into one image file — the
    # exact inverse of ``flash_image``.  For backing a stock card up before
    # modding it, and for diffing a card against itself after a change made on
    # the machine (batch 33: the app could write a card but not read one, so
    # that round trip needed an outside imaging tool).  Set True only for
    # plugins whose medium IS a small raw whole-card image the app can hand
    # straight to its own Partitions / Compare tabs — Stern's Spike cards and
    # Chicago Gaming's.  Off
    # for JJP: its Direct medium is a multi-hundred-GB game SSD, and a sector
    # dump of one is neither practical nor useful to the rest of the flow.  The
    # button sits on the card row of a plugin with ``direct_ssd``, else beside
    # the input file box; ``card_image_ext`` names the saved file.  The read itself is manufacturer-
    # agnostic (see core.pipeline_base.ReadCardPipeline); raw device reads need
    # Administrator/root, elevated per-run exactly like the flash.
    read_card_image: bool = False
    # PAD-2689: "Save machine logs…" beside it: the machine's own logs off its
    # card or drive into one small zip.  Where each maker's machine keeps them
    # is core.card_logs.PLACES; it reads through open_for_card_logs below.
    card_logs: bool = False
    # Identify-the-card path: the plugin can say WHICH GAME a directly-connected
    # card is without copying it anywhere (PAD-191 — "i have several SD Cards on
    # my desk and like to simply check, what game it belongs to").  Surfaces the
    # game's name under the Extract tab's drive picker plus the ⓘ Image Info
    # badge on that row, both reading the card in place.  Needs ``direct_ssd``
    # (that is the row it lives on) and a plugin that implements
    # :meth:`Manufacturer.identify_card`.
    identify_card: bool = False
    # Mod-transfer path: surfaces a "Transfer Mods to New Version" section on the
    # (shared) Mod Pack tab that pulls a user's pending Replace edits from an OLD
    # extract folder onto the current new-version one, reconciling layout changes
    # (see core.mod_transfer), and "Update to <version>" on My machines.  Stern
    # Spike 2 and 3 match sounds by content inside the card; every other maker
    # goes by the extract's file names and stock checksums (PAD-2364,
    # core.version_pairing, laid out by :meth:`Manufacturer.version_layout`).
    # Off: the section is hidden.
    mod_transfer: bool = False
    # Partition-explorer path: surfaces the "Partition Explorer" tab, which
    # lists the partitions of a disk image, a backup or an update file, browses
    # the filesystems in them, previews files and extracts files or folders.
    # Set True for a maker whose files hold partitions the app can read; the
    # maker's ``partition_images`` and ``open_partition_image`` say which files
    # and how (PAD-2426).
    partition_explorer: bool = False
    # Settings-editor path: surfaces a "Settings" tab that opens a card image,
    # decodes the game firmware's compiled operator-adjustment DEFAULTS, and
    # lets the user preset them (free play, volume, pricing, …) for a fresh
    # flash / factory-reset machine — the only card-side settings lever, since
    # a configured machine keeps its board-NVRAM values.  Stern Spike 1/2/3
    # (plugins.stern.explorer + plugins.stern.adjustments); PAD-2140 the
    # other makers through core.default_settings (a settings module each).
    settings_editor: bool = False
    # Compare path: surfaces a "Compare" tab that takes two card images (two
    # releases, or a mod against its stock base) and reports what changed —
    # added / modified / deleted files per asset type by the cards' own
    # validation digests, sound counts, adjustment defaults and high-score
    # boards.  The plugin implements ``compare_images``.  Stern Spike 2 only
    # (plugins.stern.compare).  Without it the tab still compares two
    # extract FOLDERS for any manufacturer that extracts (PAD-442,
    # ``compare_folders``) — this flag only adds the card images.
    compare: bool = False
    # Video-quality report: surfaces a "Check card…" button on the Replace
    # Video tab that measures every clip ALREADY on a card image and lists the
    # ones below the bitrate the Write-time "it will look very blocky" warning
    # uses (a tester with a year of built editions and no build logs left).
    # On a card whose clips sit in fixed-size slots it also tells a clip a
    # Write squeezed apart from one that is simply a small file.  The plugin implements
    # ``video_quality``; Stern Spike 2 and 3 read the card itself, every
    # other maker's clips come out through ``extract_videos`` (PAD-2127).
    video_quality_report: bool = False
    # "Best quality…" on the Replace Video tab: re-encode every replaced clip
    # at constant quality for a card built with room to spare, and find the
    # files a built card's clips were made from by what they look like (a
    # modder picked 500 clips by hand from files named nothing like the
    # slots, and the card was all that was left to go on).  The plugin
    # implements ``find_video_sources`` (the default compares the clips
    # ``extract_videos`` pulls out of the two images, PAD-2127).
    video_source_search: bool = False


@dataclass(frozen=True)
class InputSpec:
    """File-dialog filter for the Extract tab's input picker."""
    label: str                              # "PB game files"
    extensions: Sequence[str] = field(default_factory=tuple)  # (".upd", ".iso")


@dataclass(frozen=True)
class PartitionImages:
    """What the Partition Explorer tab opens for a maker, and its words."""
    extensions: Sequence[str] = (".img", ".raw", ".bin")
    noun: str = "disk image"                # "Select a disk image"
    label: str = "Disk image"               # the file dialog's filter
    field: str = "Disk Image"               # the box at the top of the tab
    hint: str = "A disk image: .img, .raw or .bin"
    sub: str = ("Browse a disk image: see its partitions and files, preview "
                "pictures and text, and extract any file or folder.")
    # "Find in Partition Explorer" on the Replace tabs: core.card_paths can
    # name the file on the image that an extracted sound, clip or picture
    # came from.  It knows Stern's card layouts only.
    find: bool = False


# ---------------------------------------------------------------------------
# Manufacturer base class
# ---------------------------------------------------------------------------

class Manufacturer(ABC):
    """Base class for a manufacturer plugin.

    Subclasses must set class attributes ``key``, ``display``, ``games``,
    ``capabilities``, ``input_spec``, and implement :meth:`detect` plus the
    pipeline factories appropriate for their capabilities.
    """

    key: str = ""
    display: str = ""
    games: Sequence[Game] = ()
    capabilities: Capabilities = Capabilities()
    input_spec: InputSpec = InputSpec(label="Files", extensions=("*",))
    # The Partition Explorer tab (``capabilities.partition_explorer``).
    partition_images: PartitionImages = PartitionImages()

    def open_partition_image(self, path):
        """*path* opened for the Partition Explorer: a
        :class:`.partition_image.PartitionImage`, to be closed by the caller.
        Raises when it is no file this maker's tab can read."""
        from .partition_image import PartitionImage
        return PartitionImage(path)

    def finds_partition_files(self):
        """Whether the Replace tabs offer "Find in Partition Explorer"."""
        return bool(getattr(self.capabilities, "partition_explorer", False)
                    and self.partition_images.find)

    # Phase labels rendered in the GUI's phase indicator.  Each pipeline
    # produced by this manufacturer should call ``phase_cb(i)`` for
    # ``0 <= i < len(phases)``.  Override per manufacturer when the
    # default 4-step shape doesn't match — e.g. BOF's Decrypt has 5
    # phases (Detect/Decrypt/Extract/Checksums/Cleanup).
    extract_phases: Tuple[str, ...] = tuple(EXTRACT_PHASES)
    write_phases: Tuple[str, ...] = tuple(WRITE_PHASES)
    # Phase labels for the runtime-capture path (only meaningful
    # when ``capabilities.capture`` is True).
    capture_phases: Tuple[str, ...] = ()
    # Phase labels for the COMBINED extract + capture path (static
    # asset extract followed by runtime capture).  Used when the
    # capture toggle is on and capture is additive on top of static.
    # Falls back to capture_phases if a plugin doesn't define both.
    combined_phases: Tuple[str, ...] = ()
    # Phase labels for the auto-transcribe path (Whisper-based) —
    # used when ``capabilities.transcribe`` is True.
    transcribe_phases: Tuple[str, ...] = ("Load model", "Transcribe",
                                          "Write CSV")
    # PAD-2360: whether Auto-name call-outs may rename a sound file to its
    # words.  Only where Write finds a renamed sound again; for every other
    # maker the words go on the sound as its comment.
    transcribe_renames: bool = False
    # Phase labels for the music-ID path (``capabilities.music_id``).
    music_id_phases: Tuple[str, ...] = ("Scan", "Identify", "Write CSV")
    # PAD-2126: whether Auto-name music may rename a song file it titles.
    # Only Stern does: its Write finds a renamed sound by the idx number left
    # in its name.  Every other maker's Write finds each sound by the game's
    # own file name, so there the song name goes on the sound as its comment
    # instead.
    music_id_renames: bool = False
    # Phase labels for the Direct-SSD paths (only meaningful when
    # ``capabilities.direct_ssd`` is True).  Mount/Decrypt/Cleanup
    # for extract; Scan/Mount/Encrypt/Cleanup for write — same shape
    # the standalone jjp-decryptor used.
    direct_ssd_extract_phases: Tuple[str, ...] = ()
    direct_ssd_write_phases: Tuple[str, ...] = ()
    # The direct extract takes ``decode_dmd`` too (the tick box on Extract)
    direct_ssd_decode_dmd = False
    # The direct write puts the Default Settings tab's values on the card
    direct_ssd_default_settings = False
    # Phase labels for the flash-image path (only meaningful when
    # ``capabilities.flash_image`` is True) — a dd-style raw copy of a
    # pre-built image onto a card.
    flash_phases: Tuple[str, ...] = ()
    # The flash reads the card back and compares it to the image (the
    # "Verify card" phase), and the dialog may offer to skip that: a
    # "Skip verify" tick, off every time the dialog opens (PAD-217 - the
    # read-back doubles the flash time).  A plugin that sets this takes
    # ``verify=`` in ``make_flash_pipeline``; no other plugin is passed it.
    flash_skip_verify: bool = False
    # A rewrite reads back only what it wrote (PAD-2457), and the dialog offers
    # the slow, whole way as a tick, off every time it opens.  "card" = "Check
    # the whole card"; "stick" = "Write the whole stick again"; "" = no tick.
    # A plugin that sets this takes ``full_check=`` in ``make_flash_pipeline``.
    flash_full_check: str = ""
    # A second place the flash dialog can put an image (item 123): (key, wording,
    # drive kind) tuples with the brand's usual medium FIRST; empty = no choice
    # offered.  JJP's second is the game's own disk in a dock, installed on this
    # PC by ``make_install_to_disk_pipeline`` under ``install_to_disk_phases``.
    flash_targets: Tuple = ()
    install_to_disk_phases: Tuple[str, ...] = ()
    # Phase labels for the read-card path (``capabilities.read_card_image``).
    # The default matches the shared ReadCardPipeline; a plugin only needs to
    # override this if it also overrides ``make_read_card_pipeline``.
    read_card_phases: Tuple[str, ...] = ReadCardPipeline.PHASES
    # The file type a saved card gets: one this plugin's own Extract opens.
    card_image_ext: str = ".raw"
    # The "Save card as image" tooltip, where the usual one doesn't fit; "" = usual.
    read_card_help: str = ""
    # Save machine logs (PAD-2734): what the machine keeps its logs on and which
    # drives its dialog offers, where that isn't direct_medium_noun and
    # direct_target_kind; and its own text, where the usual one isn't true.
    logs_medium_noun: str = ""
    logs_target_kind: str = ""
    card_logs_help: str = ""

    # Runtime tools this plugin needs.  Probed on a worker thread when
    # the user picks this manufacturer in the GUI; results render as
    # `[✓] gpg [✗] partclone` indicators with hover tooltips.  Default
    # is empty (no prereqs to verify — e.g. PB's stdlib-only flow).
    prerequisites: Tuple[Prerequisite, ...] = ()

    # Label for the optional "decode DMD" extract checkbox (shown only when
    # ``capabilities.decode_dmd`` is True).  Plugins override this so the
    # toggle reads sensibly for their format (CGC decodes a WPC ROM; Dutch
    # Pinball applies a dot-matrix shader to its colour videos).
    decode_dmd_label: str = ("Decode DMD scenes to PNG/MP4 "
                             "(experimental, extract-only)")

    # Description text for the optional "updates to merge on top" picker
    # (shown only when ``capabilities.chain_deltas`` is True).  Plugins
    # override this to tell the user exactly which files to download.
    chain_deltas_help: str = (
        "Supply a full image as the Input above, then add the delta "
        "update(s) needed to reach the version you want — Extract merges "
        "them automatically, in version order.")

    # Optional: GitHub repo override.  When None, the core update checker
    # uses :data:`core.config.GITHUB_REPO`.
    update_repo: Optional[str] = None

    # Whether this plugin should be flagged as "Beta" in the UI.  Set
    # True on plugins where major features are still in active
    # development (e.g. capture pipeline emerging from initial
    # bring-up) so users know to expect rough edges.
    beta: bool = False

    # Optional custom corner badge shown on the manufacturer picker card
    # (e.g. "EXTRACT ONLY").  Takes precedence over the default "BETA" badge
    # that ``beta = True`` produces.
    badge: str = ""

    # Hardware-generation eras this plugin handles under one picker entry, as
    # ``((key, "LABEL"), ...)``.  When more than one is listed the working-view
    # header shows a segmented pill switcher (the active era highlighted) so the
    # user picks the era explicitly instead of relying on input auto-detection.
    # The plugin must accept ``set_era(key)`` and expose ``current_era``.  Empty
    # / single-entry → no switcher (the common single-era plugins).
    eras: tuple = ()

    # Active era key for an era-switching plugin (mirrors the last ``set_era``);
    # "" for single-era plugins.  Read by the GUI to light the right pill.
    current_era: str = ""

    # Labels for the Extract/Write source-vs-destination toggle (shown only
    # when ``capabilities.direct_ssd`` is True).  Defaults match JJP's "ISO file
    # vs physical SSD" wording; override per manufacturer when the medium is
    # different (e.g. Stern Spike ships on an SD card, so it reads "SD-card
    # image" / "SD card").
    extract_iso_label: str = "From ISO"
    extract_ssd_label: str = "From SSD"
    write_iso_label: str = "Build USB ISO"
    write_ssd_label: str = "Write to SSD"

    # Human noun for the Extract input field label (and the Write "Original …"
    # label), shown in place of the raw primary extension.  ``None`` falls back
    # to "<.ext>:" (e.g. ".img:") or "Input:".  Stern sets "Card image" so the
    # field reads "Card image:" instead of the jargony ".img:".
    extract_input_label = None

    # Whether a Text-tab line may be longer than the original (Stern grows a
    # game program or scene, PAD-375).  False hides the Write tab's "grow for
    # longer text" option: Pinball Brothers edits its programs in place
    # (PAD-1732).
    text_can_grow = True

    # Whether a Text-tab edit always goes to every row with the same words
    # (and Revert puts them all back), not only with "apply to every scene"
    # ticked.  Pinball Brothers (PAD-1734): pinprog names a service-menu item
    # and vidprog finds its icon by the same words in its own copy, so an
    # edit of one copy alone loses the icon.
    text_rows_linked = False

    # What the Text tab says under "No editable on-screen text found" when
    # this maker reads its text from something Extract only writes when
    # asked ("" keeps "Run Extract first").  BoF and Spooky (PAD-2159) read
    # it from the Godot project, an Extract option that is off by default.
    text_empty_hint = ""

    # Inserted before the extension of the built file's default name (which
    # otherwise mirrors the original's), so a build is obviously not the
    # stock file (a tester 5: "led_zeppelin…-modified.raw").  Only safe for
    # plugins whose output filename carries no meaning to the machine (a raw
    # card image you flash yourself); leave "" when the game/installer looks
    # the file up by name (e.g. BOF's .fun updates).
    write_output_suffix: str = ""

    # --- Flash-surface wording (capabilities.flash_image plugins) --------
    # The consolidated "Build / flash" button + dialog were written for
    # dd-style whole-image media (Stern SD card, CGC card/USB).  JJP reuses
    # the same surface for a *different* operation — format the stick FAT32
    # and copy the installer ISO's files onto it (a raw-imaged stick is
    # unreadable to a JJP machine) — so every user-facing word is
    # overridable.  ``None`` falls back to the dd-flavoured default (and,
    # for the noun/kind, to the Direct-SD attributes), keeping Stern/CGC
    # byte-identical.
    flash_button_text = None      # Write-tab button ("Build / flash SD card…")
    flash_button_tip = None       # its tooltip
    flash_medium_noun = None      # dialog noun -> direct_medium_noun/"SD card"
    flash_target_kind = None      # drive-pick bias -> direct_target_kind
    flash_target_label = None     # target-row label -> "Target <noun>:";
                                  # the column is 12 chars, long nouns clip
    flash_safety_text = None      # red banner -> direct_safety_text
    flash_dialog_title = None     # -> "Build / flash <noun> image"
    flash_header = None           # dialog heading -> "Build an image and/or
                                  # write one onto a <noun>"
    flash_section_label = None    # -> "Write an image onto the <noun>"
    flash_action_word = None      # Start-button verb -> "flash" ("Flash image",
                                  # "Build + flash")
    flash_confirm_verb = None     # erase-confirm clause -> "write the image
                                  # onto it"
    # File-dialog filter for the "Image file:" Browse (flash-only mode).
    flash_image_filetypes = (("SD-card image", "*.img *.raw *.bin"),
                             ("All files", "*.*"))

    # Extension (lower-case, leading dot, e.g. ".raw") the built file MUST
    # carry.  "" means the plugin pins nothing — the File Name box is used
    # verbatim.  Flash-image plugins build a raw card image the machine reads by
    # content, not by name, but the file still needs the extension the user's
    # imaging tools (and the app's own re-detection) expect — so they pin it
    # here (Stern Spike 2 = ".raw", CGC = ".img").  The GUI states this next to
    # the File Name box and Write forces it on, so a user-typed name can never
    # come out extensionless.  Era-aware plugins override as a method/property
    # (Stern only pins it for Spike 2, not the capture-only Whitestar era).
    def write_output_ext(self):
        return ""

    # PAD-1731: the build's file name when Write's source is *original_path*.
    # A plugin whose build differs by source renames it here (Pinball Brothers:
    # a Clonezilla restore .iso builds a .upd game update named the way the
    # machine's updater looks for it).  The Write tab's default name, its
    # "Will build:" target and the Save-As picker all pass through it.
    def write_name_for(self, original_path, name):
        return name

    # Updating a build in place.  A plugin that keeps a record of what a build
    # put on the card (core.build_record: Stern Spike 2, Chicago Gaming) can
    # patch the file already at the output with only what changed since it
    # was built instead of building it whole again.  The Build button asks
    # these two before its overwrite prompt: when the first is True and the
    # second answers None, the prompt offers the update, and the answer rides
    # into make_write_pipeline as ``update=``.  Every other plugin builds
    # whole, as before, and never sees the keyword.
    def supports_build_update(self):
        return False

    def build_update_reason(self, original_path, assets_dir, output_path):
        """``None`` when the build at *output_path* can be updated in place
        with the project's current edits, else one sentence saying why not."""
        return "this game's builds always start from the original"

    def plays_project(self, original_path):
        """PAD-2770: ``None`` when Emulate can play the open project over the
        unpacked *original_path* with no Write (``core/lay_over.py``), else a
        few words saying why not.  ``""`` asks about the maker."""
        return "the emulator has no way to lay changes over it"

    # A Build's first step, on its worker thread and BEFORE the Replace tabs'
    # assignments are staged (re-encoding every assigned video can take an
    # hour): ``None``, or the sentence that refuses the build because it
    # could never finish (Stern Spike 2: an SD card size the original or this
    # computer can't build, or assigned videos that can't fit the card even
    # before they are converted).  The Build hands it the project folder, the
    # output, its ``update=`` answer and ``prereqs`` (``{name: ok}`` for the
    # prerequisite checks that have finished), so nothing has to be asked
    # again.  Every other plugin has nothing to check.
    def write_preflight(self, original_path, assets_dir=None,
                        output_path=None, update=None, prereqs=None):
        return None

    # PAD-2515: does write_preflight refuse this card because it is another
    # game than the project's?  Then the app does not ask "Build anyway?"
    # about the card first.  Called on the UI loop: a quick look only.
    def refuses_other_game(self, original_path, assets_dir):
        return False

    def force_write_ext(self, name):
        """Return *name* guaranteed to end with :meth:`write_output_ext`.

        Appends the extension when the name has none (the reported bug: an
        extensionless build), swaps a recognised input extension for the
        required one (so ``.img`` typed for a Spike 2 card becomes ``.raw``,
        not ``.img.raw``), and leaves a correctly-suffixed name untouched.  A
        no-op when the plugin pins no extension (``write_output_ext`` == "")."""
        ext = (self.write_output_ext() or "").lower()
        if not ext or not name or name.lower().endswith(ext):
            return name
        stem, cur = os.path.splitext(name)
        known = {e.lower() for e in self.input_spec.extensions
                 if e and e != "*"}
        if cur and cur.lower() in known:
            return stem + ext
        return name + ext

    # Action-button captions on the Write tab, one per destination mode, so
    # the button restates the chosen action instead of a generic "Apply".
    # Defaults match JJP's historical wording (mirrors the standalone JJP
    # decryptor); override per manufacturer to track the destination radio.
    write_build_button: str = "Build update"        # build-image / ISO mode
    # Extract tab, for plugins with both a basic extract and a PinMAME
    # capture (Williams): the Basic box's words, and whether the capture's
    # "Simulate gameplay" box applies (it drives per-game shot scripts).
    capture_basic_label: str = (
        "Basic extract (raw ROM asset bitmaps + animation MP4s)")
    capture_simulates_gameplay: bool = True

    def capture_help_text(self, basic, capture):
        """The grey help under the Extract tab's capture boxes for this
        combination, or None for the shared wording."""
        return None
    write_direct_button: str = "Apply Modifications"  # write-to-medium mode

    # Generic noun for the physical medium in Direct-from-device mode, used
    # in dynamic prose (drive-pick hint, admin-required panel).  JJP ships on
    # an SSD; Stern Spike on an SD card.  Override per manufacturer.
    direct_medium_noun: str = "SSD"
    # Drive-picker bias for Direct mode: "ssd" prefers the largest external
    # (a removable game SSD, JJP); "sd_card" prefers a card reader / the
    # smallest external and never auto-trusts a multi-TB drive (Stern Spike's
    # small SD card).  Consumed by core.drives.pick_best_game_ssd.
    direct_target_kind: str = "ssd"
    # Red safety banner shown in Direct mode.  JJP's wording ("remove the SSD,
    # keep the ISO backup") is SSD/ISO-specific; override when the medium and
    # backup artifact differ (Stern reads from an SD-card image).
    direct_safety_text: str = (
        "⚠ Remove the SSD from the pinball machine before connecting. "
        "Always keep the original ISO as a backup.")

    @abstractmethod
    def detect(self, path):
        """Return a :class:`Game` if this manufacturer claims *path*, else None."""

    def title_caption(self, path, game):
        """Short human caption for the title bar once *game* was detected on
        *path* — e.g. "Led Zeppelin v1.22 LE".

        The happy-path "Detected: …" badge moved into the window title
        (feedback batch 20: repeating the game name, the platform, and "card
        image" on the tab was redundant), so this should be the leanest string
        that identifies the loaded game — no manufacturer/platform echo, plus
        a version when the plugin can recover one cheaply (filename-level;
        this runs on the Tk thread on every path change).  Default: the
        game's display name."""
        return game.display

    def colour_profile_on_display(self):
        """PAD-305: does this machine's Write apply the color profile to
        everything the game draws (its drawing shaders), so the user's
        replacement files must NOT be corrected as well?  ``False``: the
        profile corrects the replacement pictures and videos as they are
        staged, the only place it can reach."""
        return False

    def identify_card(self, path):
        r"""Which game the card at *path* is — a short caption like
        ``"Godzilla Pro"``, or ``""`` when this plugin can't tell.

        *path* is a raw-device path (``\\.\PHYSICALDRIVE2``, ``/dev/sdb``):
        the card the user just plugged into a reader, which is the whole point
        — the answer must come off the card in place, with nothing copied to
        the hard disk.  Called on a worker thread; keep it to the metadata
        reads that name the game, not a full probe.  Only consulted when
        ``capabilities.identify_card`` is set.
        """
        return ""

    def image_info(self, path, assets_dir=None):
        """Platform-specific sections for the Image Info tab, as
        ``[(section_title, [(name, value), ...]), ...]``.

        Called on a worker thread with the selected input *path* (and the
        current extracted-assets folder, when one is set) after the generic
        File/Detection sections; whatever a plugin returns is appended.  Must
        stay read-only and cheap — a slow probe holds the whole tab on
        "Reading image…".  The default contributes nothing.

        A plugin may also take a ``partial`` keyword: a callable it calls
        with its sections so far when part of the probe is slow, so the page
        shows them while the rest is read (Stern's video count, PAD-626).
        """
        return []

    def compare_images(self, path_a, path_b, assets_a=None, assets_b=None):
        """What changed from image *path_a* to image *path_b*, in the same
        section shape as :meth:`image_info`.

        *assets_a* / *assets_b* are the extract folders the two images were
        extracted to, when the Compare tab could find them (it matches each
        folder's ``.extract_source.json`` against the picked card).  A plugin
        that can say more once a card has been extracted than it can from the
        card alone — Stern's packed audio is the case — uses them; the rest
        may ignore them, and both are ``None`` when no extract was found.

        A row may carry a THIRD element — ``(name, value, ref)`` — an opaque,
        plugin-private token naming one file on one of the two images.  The
        Compare tab hands it straight back to :meth:`extract_report_file` when
        the user double-clicks that row; nothing else reads it, and renderers
        take ``row[0]``/``row[1]`` so a two-element row stays valid.

        LIST EVERYTHING; DO NOT TRUNCATE.  A row whose name is blank is an
        item of the named row above it (``image_info.group_rows``), and the
        tab shows the first N of each such run with the rest one double-click
        away.  A plugin that caps its own lists makes that setting cost two
        card reads instead of a repaint, and makes Copy Report a copy of the
        truncation.

        Called on a worker thread by the Compare tab; must stay read-only.
        Only meaningful for plugins advertising ``capabilities.compare`` —
        the default contributes nothing.
        """
        return []

    def compare_folders(self, dir_a, dir_b, progress=None, cancel=None):
        """What changed from project / extract folder *dir_a* to *dir_b*, in
        the same section shape as :meth:`compare_images` (PAD-442).

        Every manufacturer has one: the files are compared as they are on
        disk now, by kind (:func:`core.folder_compare.compare_folders`).  A
        plugin that pairs some files up better than by path overrides this
        and hands that function a ``special`` section (Stern's decoded
        sounds).  *progress(done, total)* / *cancel()* cover the reads; runs
        on a worker thread."""
        from .folder_compare import compare_folders
        return compare_folders(dir_a, dir_b, progress=progress, cancel=cancel)

    def video_quality(self, path, log=None, progress=None, cancel=None):
        """Measure every video clip already on the card image *path* ->
        ``[core.video_quality.ClipQuality]``.

        The after-the-fact form of the Write's "it will look very blocky"
        warning, for a user asking about a card that was built long ago.  Must
        stay read-only (it runs while the user waits); *log* / *progress* /
        *cancel* are the usual pipeline callbacks, all optional.  Only
        meaningful for plugins advertising
        ``capabilities.video_quality_report``.  The default (PAD-2127) pulls
        the clips out with :meth:`extract_videos` and measures those
        (:func:`core.image_videos.quality_report`); Stern reads them straight
        off the card instead.
        """
        if not getattr(self.capabilities, "video_quality_report", False):
            return []
        from .image_videos import quality_report
        return quality_report(self, path, log=log, progress=progress,
                              cancel=cancel)

    def find_video_sources(self, card, stock, assets_dir, roots,
                           cache_dir=None, log=None, progress=None,
                           cancel=None):
        """Match every clip the card image *card* replaced (against the
        stock image *stock*) to a video file under the folders *roots*, by
        content -> the dict :func:`plugins.stern.source_find.find_video_sources`
        returns.  Read-only on both images; runs on a worker thread.  Only
        meaningful for plugins advertising
        ``capabilities.video_source_search``; the default (PAD-2127) compares
        the clips :meth:`extract_videos` pulls out of each image.
        """
        if not getattr(self.capabilities, "video_source_search", False):
            raise NotImplementedError("finding video sources isn't supported "
                                      "for this manufacturer")
        from .image_videos import find_video_sources
        return find_video_sources(self, card, stock, assets_dir, roots,
                                  cache_dir=cache_dir, log=log,
                                  progress=progress, cancel=cancel)

    def extract_videos(self, image_path, out_dir, log=None, progress=None,
                       cancel=None):
        """Put the video clips of the game image *image_path* into *out_dir*,
        laid out exactly as this plugin's Extract lays them out (so a clip's
        path there is its Video-tab slot), for the quality report and the
        source search (PAD-2127).  Anything else that lands in *out_dir* is
        ignored; the caller removes the folder.

        The default runs the plugin's whole Extract, which is right but slow;
        plugins override it to skip everything that isn't a video.
        """
        from .image_videos import run_extract
        return run_extract(
            lambda *cbs: self.make_extract_pipeline(image_path, out_dir, *cbs),
            log=log, progress=progress, cancel=cancel)

    def extract_stock_videos(self, image_path, out_dir, built=None, log=None,
                             progress=None, cancel=None):
        """:meth:`extract_videos` of the stock image a source search compares
        the *built* image with (PAD-2362).  A plugin whose Write also carries
        the maker's own files from somewhere other than *image_path* adds
        those clips here, so they aren't taken for the user's."""
        return self.extract_videos(image_path, out_dir, log=log,
                                   progress=progress, cancel=cancel)

    def extract_report_file(self, image_path, ref, out_dir):
        """Copy the file *ref* names off *image_path* into *out_dir* and
        return the written path.

        *ref* is a token this plugin itself put on a :meth:`compare_images`
        row.  Called on a worker thread so the Compare tab can open a changed
        asset without an Extract.  Raise ``FileNotFoundError`` when the image
        no longer holds it; the default has no report rows to be asked about.
        """
        raise NotImplementedError(
            f"{self.display} cannot open a file out of a card image.")

    # ------------------------------------------------------------------
    # Pipeline factories — implement those your capabilities advertise.
    # ------------------------------------------------------------------

    def make_extract_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb):
        raise NotImplementedError(
            f"{self.display} does not implement an Extract pipeline.")

    def make_write_pipeline(self, original_path, assets_dir, output_path,
                            log_cb, phase_cb, progress_cb, done_cb):
        raise NotImplementedError(
            f"{self.display} does not implement a Write pipeline.")

    def version_layout(self, assets_dir):
        """How this maker's extract names its files, for moving a project's edits to a newer version of the game
        (:class:`core.version_pairing.Layout`). None: the version is paired by what is inside the card
        (:mod:`core.mod_transfer`, Stern Spike 2 and 3)."""
        from .version_pairing import Layout
        return Layout(self.key, bool(self.text_rows_linked))

    def patch_only(self, path, assets_dir=""):
        """What the update file *path* goes on top of ("version 1.10 or 1.11"), when it holds only the files that
        changed since then and not the whole game; "" for a full one. No new project is made from a patch
        (:func:`core.version_file.refuse`): :meth:`apply_delta` puts it on one, for the makers that have it."""
        return ""

    def ensure_text_manifest(self, assets_dir, log_cb=None):
        """Write ``text/strings.tsv`` for a project extracted before this
        maker's Extract wrote one (the Text tab calls it on a worker thread
        before loading).  Default: nothing to do."""
        return False

    def apply_delta(self, assets_dir, delta_path,
                    log_cb=None, progress_cb=None):
        """Returns ``(overwritten, added, total)``."""
        raise NotImplementedError(
            f"{self.display} does not implement apply-delta.")

    def make_capture_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb,
                              **kwargs):
        """Build the runtime-capture pipeline (emulator-driven).

        Only meaningful when ``capabilities.capture`` is True.
        ``kwargs`` carries pipeline-specific knobs (e.g.
        ``duration_seconds``); each plugin decides which it
        understands.
        """
        raise NotImplementedError(
            f"{self.display} does not implement a Capture pipeline.")

    def make_transcribe_pipeline(self, assets_dir,
                                 log_cb, phase_cb, progress_cb, done_cb,
                                 rename_after=False, model_size="tiny.en"):
        """Build the auto-transcribe pipeline (faster-whisper).

        Only meaningful when ``capabilities.transcribe`` is True.
        Walks ``assets_dir`` for sounds, runs Whisper with VAD
        filtering to skip non-speech, and emits ``callouts.csv`` at
        the root of the assets dir.  ``model_size`` is the whisper
        model (the ⚙ menu's voice-recognition quality pick).
        ``rename_after`` names each sound by its words: in its file name
        where :attr:`transcribe_renames` allows, else as its comment.
        """
        from .transcribe import TranscribePipeline
        if self.transcribe_renames:
            return TranscribePipeline(
                assets_dir, log_cb, phase_cb, progress_cb, done_cb,
                rename_after=rename_after, model_size=model_size)
        return TranscribePipeline(
            assets_dir, log_cb, phase_cb, progress_cb, done_cb,
            comment_after=True, model_size=model_size,
            sound_dirs=self.audio_slot_dirs(assets_dir),
            sound_exts=self.audio_slot_exts(assets_dir))

    def make_music_id_pipeline(self, assets_dir,
                               log_cb, phase_cb, progress_cb, done_cb,
                               rename_after=False):
        """Build the online music-ID pipeline (AcoustID + MusicBrainz).

        Only meaningful when ``capabilities.music_id`` is True.  Identifies
        each extracted music WAV under ``assets_dir`` by acoustic fingerprint
        and emits ``music_titles.csv``.  ``rename_after`` names each
        confident match by song: in its file name where
        :attr:`music_id_renames` allows, else as its comment.
        """
        from .musicid import MusicIdPipeline
        renames = self.music_id_renames
        return MusicIdPipeline(
            assets_dir, log_cb, phase_cb, progress_cb, done_cb,
            rename_after=bool(rename_after and renames),
            comment_after=bool(rename_after and not renames))

    def make_direct_ssd_extract_pipeline(
            self, device_path, output_dir,
            log_cb, phase_cb, progress_cb, done_cb,
            partition_override=None):
        """Build the Direct-SSD extract pipeline.

        Only meaningful when ``capabilities.direct_ssd`` is True.
        ``device_path`` is an OS-native physical-disk path
        (``\\\\.\\PHYSICALDRIVEn`` on Windows, ``/dev/diskN`` on
        macOS, ``/dev/sdX`` on Linux).  ``partition_override`` is the
        optional escape hatch from the "Force partition #" field —
        ``None`` means let the pipeline auto-discover.
        """
        raise NotImplementedError(
            f"{self.display} does not implement a Direct-SSD "
            f"extract pipeline.")

    def make_direct_ssd_write_pipeline(
            self, device_path, assets_dir,
            log_cb, phase_cb, progress_cb, done_cb,
            partition_override=None):
        """Build the Direct-SSD write/modify pipeline.

        Only meaningful when ``capabilities.direct_ssd`` is True.
        See :meth:`make_direct_ssd_extract_pipeline` for parameter
        semantics; this one takes an assets folder of modified
        files instead of an output folder.
        """
        raise NotImplementedError(
            f"{self.display} does not implement a Direct-SSD "
            f"write pipeline.")

    #: what a build's File Name gets after its stem on a plugin that flashes and pins no ``write_output_suffix``
    flash_name_suffix = "-modified"
    #: what Build makes, for the Write page's subtitle; None = "an image" where it can be flashed, else "an update"
    write_build_noun = None

    def flash_offered(self, image_path):
        """Whether *image_path* (the Original on the Write tab, or a file picked to write) goes onto a card or
        stick with Build / flash (PAD-2504).  A maker whose games do not all run from one answers per file; the
        file may be "" or missing.  Called on the UI loop, so it must be quick."""
        return bool(self.capabilities.flash_image)

    def flash_needs_bytes(self, image_path):
        """The smallest card *image_path* fits, where that is not the file's own size (an update PAD makes a
        card from); 0 = the file's size."""
        return 0

    def make_flash_pipeline(self, image_path, device_path,
                            log_cb, phase_cb, progress_cb, done_cb):
        """Build the flash-image pipeline (raw-copy a pre-built image onto a card).

        Only meaningful when ``capabilities.flash_image`` is True.
        ``image_path`` is the source ``.img``/``.raw``; ``device_path`` is an
        OS-native physical-disk path (``\\\\.\\PHYSICALDRIVEn`` / ``/dev/sdX``).
        A plugin that also names ``menu_flash_phases`` takes ``menu_only=``
        too; no other plugin is ever passed it.  Likewise ``keep_data=``,
        only to a plugin with ``flash_keep_data`` (PAD-736).
        """
        raise NotImplementedError(
            f"{self.display} does not implement a flash-image pipeline.")

    def make_install_to_disk_pipeline(self, image_path, device_path,
                                      log_cb, phase_cb, progress_cb, done_cb,
                                      menu_only=False, image=None, from_iso=None):
        """Install *image_path* onto the game's own disk at *device_path* (an
        OS-native physical-disk path), as the machine's installer would - or,
        onto a disk that already holds that install, only its boot menu
        (``menu_only``) or only image ``image`` from ``from_iso``, that image's
        own install ISO.  Only meaningful when ``flash_targets`` names a second
        place."""
        raise NotImplementedError(
            f"{self.display} does not install an image onto a disk.")

    def make_read_card_pipeline(self, device_path, image_path,
                                log_cb, phase_cb, progress_cb, done_cb):
        r"""Build the read-card pipeline (raw-copy a whole card into a file).

        Only meaningful when ``capabilities.read_card_image`` is True.
        ``device_path`` is an OS-native physical-disk path
        (``\\.\PHYSICALDRIVEn`` / ``/dev/sdX``); ``image_path`` is the ``.raw``
        to create.  Unlike the other factories this has a real default: a
        sector-for-sector card dump is identical for every plugin, so plugins
        only override it if their medium needs something else.
        """
        return ReadCardPipeline(device_path, image_path,
                                log_cb, phase_cb, progress_cb, done_cb)

    def open_for_card_logs(self, source, keyfile=None):
        """*source* (a drive in a reader, or an image of one) opened for
        :mod:`core.card_logs`; *keyfile* is what :meth:`card_logs_keyfile` gave."""
        from .partition_image import PartitionImage
        return PartitionImage(source, logical=True)

    def card_logs_keyfile(self, project=""):
        """The path of the key file that opens this maker's encrypted cards, or None."""
        return None

    def slot_keep_dirs(self, assets_dir):
        """Top-level folders of *assets_dir* the Replace tabs list although
        the Extract leaves them out of its baseline on purpose (derived
        copies Write still repacks, e.g. CGC's decoded DCS sounds).

        With a baseline, the slot scans skip every folder the extract never
        wrote into, so a folder of the user's own files kept in the project
        is not listed as slots (PAD-1193, core.checksums.slot_dir_filter).
        Default: none."""
        return ()

    def audio_slot_dirs(self, assets_dir):
        """Subdirectories of *assets_dir* that hold replaceable audio slots.

        Drives the Replace-Audio tab's scan when ``capabilities.replace_audio``
        is set.  Return ``None`` (the default) to scan the whole extract for
        loose .wav/.ogg — correct for JJP / Spooky / AP / PB / DP.  Plugins
        whose audio lives in a specific edit surface override this so the slot
        list shows only files Write can repack (CGC: the decoded ``<bnk>/``
        dirs; BoF: the ``_EDITABLE ASSETS`` folder), not unrelated decode
        derivatives elsewhere in the tree.
        """
        return None

    def audio_slot_exts(self, assets_dir):
        """Audio extensions the Replace-Audio tab should surface as slots.

        Return ``None`` (default) to use both ``.wav`` and ``.ogg``.  Override
        to narrow it when a plugin's Write can only repack some formats — BoF
        returns ``(".wav",)`` because its editable-folder re-import handles
        ``.wav`` but not ``.ogg`` yet, so surfacing ``.ogg`` slots would invite
        dead-end edits that silently vanish at Write.
        """
        return None

    def audio_length_note(self) -> str:
        """One-line guidance for the Replace-Audio tab: does a replacement
        need to match the original track's length?

        Default: length is flexible (most engines play the file as-is), so
        trimming usually isn't needed.  Plugins whose Write *forces* a length
        match (JJP) or whose engine is explicitly length-agnostic (Dutch
        Pinball) override this with a more specific message.
        """
        return ("Replacements play at their own length — trimming usually "
                "isn't needed. Tick “Trim / pad” below only if a "
                "track sounds cut off or mistimed in-game.")

    def audio_forces_length_match(self, assets_dir=None) -> bool:
        """Whether this plugin's Write ALWAYS trims/pads replacements to the
        original slot length, regardless of the "Trim / pad" checkbox.

        When True, the GUI forces the checkbox on and disables it (the toggle
        would be misleading otherwise).  Used by JJP and Spike 2, whose Write
        step matches every track to its original slot length unconditionally.

        *assets_dir* (the scanned extract folder, or None before one is
        loaded) lets a plugin answer per-extract when the constraint depends
        on the game: CGC's Pulp Fiction stores audio in fixed-length JPS bank
        slots (forced), while its WPC remakes store loose .wav the engine
        plays at any length (a free choice).  Default False."""
        return False

    def audio_room(self, assets_dir, assigned, levels, stop):
        """The room the changed sounds leave in the game's sound memory, for
        the note beside the Replace-Audio tab's status, or ``None`` when the
        maker has no such limit (the default).

        *assigned* (``{rel path: replacement file}``) are the picks not yet
        written into the project, *levels* the per-sound loudness offsets in
        dB.  Runs off the UI thread; ``stop()`` turns true when the answer is
        no longer wanted.  Returns ``{"text", "kind", "head", "lines"}``:
        the note, its colour (``""``, ``"warn"`` or ``"err"``) and what its
        tooltip says.
        """
        return None

    def audio_grows(self, assets_dir=None) -> bool:
        """PAD-2161: whether this plugin's Write plays a longer replacement at
        its own length by default, even though the slot's length is forced
        (:meth:`audio_forces_length_match`).

        When True the Audio tab shows "Cut to the original's length" (the box
        for every replacement, a right-click tick for one) instead of the
        Trim / pad box, previews a longer replacement whole, and stages it
        untrimmed; the Write cuts only what the project asks to cut (the
        ``audio_cut`` / ``audio_cut_rels`` keys in ``.staged_changes.json``,
        read with :mod:`core.audio_cut`).  Default False."""
        return False

    def audio_slot_grows(self, rel) -> bool:
        """PAD-2712: with :meth:`audio_grows`, whether the sound *rel* (its
        path in the project) can play longer than the original.  False: its
        replacement is always cut to the original's length.  Default True."""
        return True

    def audio_unused(self, assets_dir=None) -> bool:
        """PAD-2685: whether a stock sound of this project can be left out of
        the game (``.staged_changes.json``'s ``audio_unused``, a list of rel
        paths): the build takes its audio out of the card's sound file, so
        other sounds can use the room, and the game plays nothing for it.
        Default False."""
        return False

    def audio_unused_info(self, slots):
        """PAD-2685: what the marked *slots* ``[(rel, seconds, channels)]``
        free on the card, in bytes, and which of a project's sounds can be
        marked: ``(bytes, can_mark)`` with ``can_mark(rel)`` a function."""
        return 0, lambda _rel: False

    def video_slot_dirs(self, assets_dir):
        """Subdirectories of *assets_dir* that hold replaceable video slots.

        Drives the Replace-Video tab's scan when ``capabilities.replace_video``
        is set.  Return ``None`` (the default) to scan the whole extract for
        loose video — correct for JJP.  Plugins override this to keep
        dead-end videos out of the list: Dutch Pinball excludes The Big
        Lebowski's decoded ``_DECODED VIDEOS`` (no .mp4->.cdmd encoder), so a
        TBL extract shows no editable video while an AAIW extract scans the
        whole tree, and Spooky excludes the ``_extracted_assets`` /
        ``_pck_contents`` folders Extract generates (nothing writes a Godot
        derivative back into its container), all but a Unity title's own
        clips in ``_extracted_assets/video`` (PAD-2203).
        """
        return None

    def video_slot_exts(self, assets_dir):
        """Video extensions the Replace-Video tab should surface as slots.

        Return ``None`` (default) to use :data:`core.video.VIDEO_EXTS`.
        Override to narrow it when only some formats round-trip — BoF
        returns ``(".ogv",)`` because Ogg Theora is the one video form it
        ships.  Narrow by *folder* instead wherever the same extension can
        be both a shipped file and a dead-end derivative; an extension
        filter can't tell those apart (see :meth:`video_slot_dirs`).
        """
        return None

    def video_variants_offer(self, assets_dir, rels):
        """Which Replace-Video slots can play one of several clips at random
        in the game (PAD-446): ``{"why": why_none, "slots": {rel: why_not},
        "max": n}`` - why no slot of this project can (``""`` when they can),
        per slot why that one cannot (``""`` when it can), and how many clips a
        slot may have beyond its own.  ``None`` (the default) when the plugin
        has no such thing, and the tab offers nothing.  Called off the UI
        thread: it may open the project's card image."""
        return None

    def build_warnings(self, assets_dir):
        """PAD-2206: plain sentences for edits in *assets_dir* that a build or an emulator run would leave off the
        card (a setting that carries them is off), shown before the user builds.  ``[]`` (the default): none."""
        return []

    def sound_modes_offer(self, assets_dir, rels):
        """Which Replace-Audio slots can have files for other MUSIC MODES that
        an operator setting picks between (PAD-494): ``{"why": why_none,
        "slots": {rel: why_not}, "max": n}`` - why no slot of this project can
        (``""`` when they can), per slot why that one cannot (``""`` when it
        can), and how many modes a project may have. ``None`` (the default)
        when the plugin has no such thing, and the tab offers nothing. Called
        off the UI thread: it may open the project's card image.  PAD-565 adds
        ``"turns_why"`` / ``"turn_slots"`` (files in turn) and PAD-641
        ``"attract_why"``: why the flipper buttons cannot play sounds in
        attract mode on this project's game (``""`` when they can; no key: the
        tab offers no such button)."""
        return None

    def sound_request_uses(self, assets_dir, rels):
        """Which of the game code's sound requests play each Replace-Audio
        slot (PAD-635): ``{rel: [(request number, name), ...]}``, ``[]`` for a
        slot no request plays, the slot left out when this plugin cannot say.
        ``None`` (the default) when the project has no such map at all, and the
        tab shows no Requests column. Called off the UI thread."""
        return None

    def asset_modes(self, assets_dir, rels, cancel=None):
        """Which of the game's own modes use each of the project's sounds and
        clips *rels* (PAD-2288, the Retheme map): ``{"modes": {rel: [mode]},
        "labels": {mode: name}, "unused": {rels the game never plays},
        "note": why there is nothing}``, or ``None`` (the default) when this
        plugin cannot say.  Called off the UI thread."""
        return None

    def game_paths(self, assets_dir):
        """Where the game itself keeps the sounds whose slots are copies in one
        flat folder (PAD-2407): ``{rel: the game's own path}``.  The share
        reel reads voices off its folders.  Empty (the default) when the
        slots already lie in the game's folders.  Called off the UI thread."""
        return {}

    def stock_clips(self, assets_dir, card, rels, out_dir, cancel=None):
        """The game's own versions of the project's clips *rels*, copied off
        the official card image *card* into *out_dir* (PAD-2342, the share
        reel): ``{rel: file}``.  A clip that is not known to be the game's
        own is left out.  Called off the UI thread."""
        return {}

    def find_stock_card(self, assets_dir, folders):
        """A card image in *folders* that :meth:`stock_clips` can read this
        project's clips off, ``""`` when there is none there, or ``None`` (the
        default) when this plugin cannot read clips off a card at all.
        Called off the UI thread."""
        return None

    def mode_name(self, mode):
        """The name of one of :meth:`asset_modes`' modes, or of a mode a line
        of text is marked with."""
        return mode

    def sound_request_why(self, assets_dir):
        """Why :meth:`sound_request_uses` has no map for a project that could
        have one (PAD-635), for the Audio tab to say; ``""`` (the default)
        when there is nothing to say. Called off the UI thread."""
        return ""

    def sound_variant_counts(self, assets_dir, rels):
        """``{rel: n}`` for each Replace-Audio slot whose file is *n* variants of
        one sound one after another, the game playing one of them each time
        (PAD-637: Spike 2 multi-band records); ``{}`` (the default) for none.
        Called off the UI thread."""
        return {}

    def sound_song_parts(self, assets_dir, rels):
        """``{rel: {"pieces": [...], "kept": [...], "music": [...]}}`` (each a list of
        ``(rel, seconds)``) for the Replace-Audio slots *rels* the game plays as one song
        with others (PAD-1542: a replacement for a song's music plays in place of the whole
        song).  ``{}`` (the default) for none.  Called off the UI thread."""
        return {}

    def video_sizes(self, assets_dir, slots_by_rel, assignments):
        """``{rel: (w, h)}`` of the assigned clips that go on the card at
        another size than their slot (Simon, 2026-11-21: "the image rules need
        to apply to the video rules" on every machine; core/video_sizes.py).
        Every other clip is converted to its slot's size."""
        from . import video_sizes
        return video_sizes.sizes_for(self, assets_dir, slots_by_rel,
                                     assignments)

    #: Simon (2026-11-21): a PC-class machine's decoder is not known to PAD;
    #: a bigger clip there goes up to full HD, with the "not tested on this
    #: machine" warning, until a machine says otherwise
    VIDEO_SIZE_LIMIT = (1920, 1080)

    #: what a clip bigger than its slot may do on this machine, one sentence
    #: for the user (None: core/video_sizes.RISK, not tested yet)
    VIDEO_BIGGER_RISK = None

    def video_size_limit(self, assets_dir, rel, slot):
        """``(limit, why, tested)`` for one video slot: the biggest ``(w, h)``
        the machine's decoder plays (None: only the slot's size); *why* the
        slot can't change size (None: it can); *tested*, a bigger clip has
        been seen to play right on a real machine, not only the emulator (a
        new pick's Imported size starts on).  Default: a custom-format slot (a fixed canvas) can't;
        anything else up to :attr:`VIDEO_SIZE_LIMIT`, untested."""
        from .video_slots import backend_for
        path = getattr(slot, "abs_path", None)
        if path and backend_for(path) is not None:
            return None, ("this clip's format has a fixed canvas: it always "
                          "goes on at the slot's size"), False
        return self.VIDEO_SIZE_LIMIT, None, False

    def video_frame_cost(self):
        """A function ``(w, h) -> memory``: what one decoded frame of a clip
        takes of the machine's video memory, for the Video tab's "Best size
        for every clip" (core/video_sizes.best_size).  None (the default):
        not known, and the button is not offered."""
        return None

    #: a clip ``video_players`` doesn't list is shown at its slot's size (True), or at a size PAD can't tell (False)
    VIDEO_UNLISTED_SLOT_SIZE = True

    def video_players(self, assets_dir):
        """``{clip name: (box w, box h, biggest zoom)}`` of the players the
        project's scenes play clips in (the Video tab's Current column), or
        None (the default) where every clip goes on at its slot's size."""
        return None

    def video_pins_byte_size(self, assets_dir=None) -> bool:
        """Whether this plugin's Write may hold a replacement clip to the
        original's exact byte length.

        When True, the staging re-encode is given that length as a byte
        budget, so a clip bound for a fixed-size slot is encoded once instead
        of being encoded to the slot's shape and then re-encoded again by the
        build's fit — two generations of loss for one replacement.  Only
        consulted when the user is also matching the slot's duration, since
        the budget is only meaningful for a clip of the slot's own length
        (see :func:`core.video_slots.stage_replacements`).

        Answering True costs nothing when the size turns out not to be pinned:
        the budget only sets the encoder's bitrate, and the build still fits
        whatever it is handed.  Default False.
        """
        return False

    def video_length_note(self) -> str:
        """One-line guidance for the Replace-Video tab: does a replacement
        need to match the original clip's length?

        Default: length is flexible (most engines play the file as-is), so
        trimming usually isn't needed.  Plugins whose engine is sensitive to
        clip length override this.
        """
        return ("Replacements play at their own length — trimming usually "
                "isn't needed. Tick “Trim / pad” below only if a clip looks "
                "cut off or mistimed in-game.")

    def image_slot_dirs(self, assets_dir):
        """Subdirectories of *assets_dir* that hold replaceable image slots.

        Drives the Replace-Image tab's scan when ``capabilities.replace_image``
        is set.  Return ``None`` (the default) to scan the whole extract for
        loose images.  Override to keep dead-end images out of the list (e.g.
        derived/decoded image folders a plugin's Write can't repack).
        """
        return None

    def animation_frames(self, assets_dir):
        """``{rel: core.flipbooks.Frame}``: every picture of the project that
        is one frame of an animation, for the Images tab (PAD-2499).  Called
        often, so it caches; the first call may read the whole project and is
        made off the UI thread.  Default: none.
        """
        return {}

    def dot_shades(self):
        """How many shades the game's dot-matrix display has when a clip can
        become one of its animations (:mod:`core.dot_clip`, PAD-2781), or 0
        (the default): no such display, or its frames can't be written.
        """
        return 0

    def dot_shades_of(self, assets_dir, name):
        """:meth:`dot_shades` of the animation called *name*, for a game that
        has some in fewer shades than others."""
        return self.dot_shades()

    def dot_pace(self, assets_dir, name):
        """``(pictures a second, known)`` of the animation called *name*
        (:meth:`animation_frames`): *known* is False for a likely guess.
        """
        return 20.0, False

    def dot_room(self, assets_dir, rels, pics, others=None):
        """How many of the new pictures *pics* the game can hold as they are
        in the places of *rels*: ``{"exact", "away", "left"}`` (away: put in
        free space elsewhere, left: the bytes still free there), or None
        when that can't be told (the default).  *others*: ``{rel: file}`` of
        the replacements other pictures have, which need room too.
        """
        return None

    def dot_done(self):
        """The window that asked :meth:`dot_room` is closed."""

    def decoded_image_dirs(self, assets_dir):
        """Top-level folders of *assets_dir* whose pictures Extract decodes
        out of a packed file, so the checksum baseline has no entry for them.

        The Images tab must not call those pictures foreign or changed just
        for being missing from the baseline: they count as changed only
        once a replacement leaves its pristine copy in ``.orig/``.  Write
        finds edits there itself, by decoding the packed file again.
        Default: none (PAD-2158).
        """
        return ()

    def image_slot_exts(self, assets_dir):
        """Image extensions the Replace-Image tab should surface as slots.

        Return ``None`` (default) to use :data:`core.image.IMAGE_EXTS`.
        Override to narrow it when only some formats round-trip.
        """
        return None

    def image_note(self) -> str:
        """One-line guidance for the Replace-Image tab.

        Default: replacements are scaled to the original's pixel dimensions.
        Plugins whose Write constrains the file further (e.g. a size-neutral
        in-place patch) override this.
        """
        return ("Replacements are scaled to the original image's pixel "
                "dimensions. Pick your extracted folder, assign an image to a "
                "slot, then build the update on the Write tab.")

    #: Title of the confirm :meth:`source_note` is shown in.  Override with
    #: the name of the thing being warned about (Stern: "Multi-boot card").
    source_note_title: str = "About this image"

    def source_note(self, path) -> str:
        """Something about the source image itself the user must be told
        BEFORE an Extract or a Build runs against it, or ``""``.

        Not an error and not a refusal: the run is valid, but it covers less
        of *path* than the file's name suggests, and finding that out an hour
        later costs the user the hour.  The App shows it as a confirm before
        it starts either job; the plugin's pipeline logs the same facts.  Runs
        on the Tk thread on a button press, so it must stay a cheap
        metadata-level probe (Stern's is the multi-boot image count).
        """
        return ""

    def stock_translations(self, assets_dir, lang) -> dict:
        """``{English: translated}``: the translations the game in *assets_dir* already carries in *lang* ("de", "fr",
        "es", "it").  Nothing is known by default (PAD-2336)."""
        return {}

    def text_fitter(self, assets_dir):
        """What tells whether other words fit where the game draws a line: an object with
        ``check(path, original, words, stand_ins)`` -> ``{"words", "state", "size"}``, as
        :class:`..plugins.stern.text_fit.Fitter`.  None (the default) when the boxes are not known (PAD-2336)."""
        return None

    def game_words(self, assets_dir):
        """What Translate has to know of this project's text lines: see :class:`.translate.GameWords` (PAD-2402)."""
        from .translate import GameWords
        return GameWords()

    def set_text_size(self, assets_dir, path, original, percent) -> None:
        """Draw the line *original* of scene *path* at *percent* of its size (PAD-2336)."""

    def audio_export_supported(self, path) -> bool:
        """Whether extracting *path* yields audio assets the
        transcribe pipeline can act on.

        Drives the per-game visibility of the Auto-transcribe controls
        and the "Extract audio" phase.  Default: tied to the static
        sound-naming capabilities (path-independent): ``transcribe``, and
        since PAD-2126 ``music_id`` and ``audio_duration_names`` too, so a
        maker with Auto-name music but no call-out naming (Spooky) shows it.
        Williams overrides this — only DCS-era ROMs have decodable audio.
        """
        caps = self.capabilities
        return bool(caps.transcribe or getattr(caps, "music_id", False)
                    or getattr(caps, "audio_duration_names", False))

    def decode_dmd_applies(self, input_path) -> bool:
        """Whether the optional "decode DMD" checkbox applies to *input_path*.

        Default: tied to the static ``decode_dmd`` capability.  Multi-game
        plugins override this to hide the control for games it doesn't apply
        to (Dutch Pinball: TBL only, not the AAIW disk image).
        """
        return self.capabilities.decode_dmd

    def chain_deltas_applies(self, input_path) -> bool:
        """Whether the optional "merge updates" picker applies to *input_path*.

        Default: tied to the static ``chain_deltas`` capability.  Overridden
        by multi-game plugins (Dutch Pinball: TBL only).
        """
        return self.capabilities.chain_deltas

    def decode_dmd_label_for(self, input_path) -> str:
        """Checkbox label for the optional video-processing toggle.

        Default returns the static :attr:`decode_dmd_label`.  Multi-game
        plugins override this so the toggle reads correctly per input (Dutch
        Pinball: a dot-matrix shader for TBL, a ProRes->MP4 convert for AAIW).
        """
        return self.decode_dmd_label

    # ------------------------------------------------------------------
    # Misc UI hints — override if you want non-default phrasing.
    # ------------------------------------------------------------------

    def extract_input_help(self) -> str:
        return f"Select a {self.display} input file."

    def write_install_help(self) -> Optional[str]:
        """Optional 'How to install' text shown beneath the Write button."""
        return None

    @property
    def updates_from_usb(self) -> bool:
        """True when the machines update from a file on a USB stick, which
        puts "Copy to USB stick" on the Write tab.  A maker that overrides
        :meth:`usb_update` has it; one whose eras differ (Stern) says which
        era does (PAD-2511)."""
        return type(self).usb_update is not Manufacturer.usb_update

    def usb_update(self, output_path, original_path):
        """How the update built at *output_path* goes onto a USB stick for
        the machine: a :class:`~..core.usb_update.UsbUpdate` (PAD-2365).

        *original_path* is the update the project came from ("" when there is
        none).  A maker whose machines update from a stick overrides this
        (see :attr:`updates_from_usb`); an update that can't go on one comes
        back with ``why`` set, and None means there is nothing to offer.
        """
        return None

    # NOTE: the Write tab used to lead with per-manufacturer wording hooks
    # (write_intro / build_write_description / direct_write_description);
    # all of that guidance moved into the "?" tips window (feedback batches
    # 4 + 8), so the hooks are gone.


# ---------------------------------------------------------------------------
# Registry storage
# ---------------------------------------------------------------------------

_REGISTRY: List[Manufacturer] = []


def register_manufacturer(mfr: Manufacturer):
    if any(m.key == mfr.key for m in _REGISTRY):
        return  # idempotent — plugin re-imports during tests are fine
    _REGISTRY.append(mfr)


def all_manufacturers() -> List[Manufacturer]:
    """Return every registered manufacturer sorted alphabetically by display
    name (so the GUI dropdown order is stable and easy to scan)."""
    return sorted(_REGISTRY, key=lambda m: m.display.lower())


def get_manufacturer(key: str) -> Optional[Manufacturer]:
    for m in _REGISTRY:
        if m.key == key:
            return m
    return None


def load_plugins():
    """Import every plugin module so each can call register_manufacturer()."""
    for module_name in _PLUGIN_MODULES:
        try:
            mod = importlib.import_module(module_name)
            register = getattr(mod, "register", None)
            if register:
                register()
        except Exception as e:
            # A broken plugin shouldn't take down the whole app.
            # The first-time setup may have missing optional deps.
            print(f"Warning: failed to load plugin {module_name}: {e}")


def detect_manufacturer(path):
    """Walk registered manufacturers, return the first that claims *path*.

    Returns ``(manufacturer, game)`` or ``(None, None)``.
    """
    for m in _REGISTRY:
        try:
            game = m.detect(path)
        except Exception:
            continue
        if game:
            return m, game
    return None, None
