"""Stern Pinball manufacturer plugin (Spike 2 audio extract + replace).

The Spike 2 audio codec is fully reverse-engineered: every cat-0 sound decodes
from ``image.bin`` + ``game_real`` alone, and new audio re-encodes back in
bit-exact (size-neutral), mono and stereo, across all 32 codec scale-variants.
The engine drives the game firmware in an emulator (unicorn) to recover each
sound's per-position keystream, then inverts it analytically.

Audio here is NOT loose files inside the extract — it is packed/encoded inside
``image.bin`` — so this plugin uses a custom Extract (image.bin -> per-sound
.wav) + Write/Direct-SSD (edited .wav -> re-encode -> patch image.bin), not the
generic loose-file ``replace_audio`` tab (which only repacks .wav/.ogg the
normal Write copies verbatim).
"""

import os
import re
import sys

from ...core.ext4_grow import LOOP_PROBE, with_bundled_debugfs
from ...core.registry import (Capabilities, Game, InputSpec, Manufacturer,
                              PartitionImages, Prerequisite)
from ...core.transcribe import TranscribePipeline
from ...core.usb_update import UsbUpdate
from ...core.musicid import MusicIdPipeline
from ..pinmame_classic import capture as _wscapture
from ..pinmame_classic import sound_pipeline as _wssounds
from ..pinmame_classic.formats import detect_game as _ws_detect
from ..pinmame_classic.games import GAME_DB as _PMC_GAME_DB
from ..pinmame_classic import sam as _sam
from ..pinmame_classic.sam import identify as _sam_identify
from ..pinmame_classic.sam_games import SAM_GAME_DB as _SAM_DB
from .formats import (detect_game, detect_spike1_game, display_for_key,
                      spike1_display_for_key)
from .games import GAME_DB, SPIKE1_GAME_DB
from .pipeline import (SamExtractPipeline, SamExtractPlusCapturePipeline,
                       SamRevertPipeline, SamWritePipeline,
                       Spike1ExtractPipeline, Spike1RevertPipeline,
                       Spike1WritePipeline, SternDirectSsdExtractPipeline,
                       SternDirectSsdWritePipeline, SternExtractPipeline,
                       SternFlashImagePipeline, SternRevertPipeline,
                       SternWritePipeline)
from . import whitestar_score_feed
from . import spike3 as _spike3
from . import spike3_spk as _spike3_spk
from . import spike3_extract as _spike3_extract
from .spike3_extract import Spike3ExtractPipeline
from .spike3_spk import Spike3SpkExtractPipeline
from . import spike2_spk as _spike2_spk
from .spike2_spk import Spike2SpkExtractPipeline
from .spike3_games import SPIKE3_DB, spike3_key_for_path, spike3_display

# Stern handles four hardware eras under one picker entry:
#   * "spike2"    — the modern SD-card games (image.bin audio + ext4 assets),
#                   the full extract / write / replace / Direct-SD surface.
#   * "spike1"    — the 2015-2016 DMD generation (WrestleMania … Ghostbusters):
#                   same image.bin idea but plaintext master directory and raw
#                   PCM sounds; audio extract + write (see spike1.py).
#   * "whitestar" — the classic 1999-2006 MAME-ROM games (Monopoly, Elvis,
#                   LOTR, Sopranos, etc.), shared with the PinMAME-capture
#                   pipeline the Data East / Sega entries use; capture-only.
#   * "sam"       — the 2006-2014 S.A.M. games (Mustang, Metallica, Tron,
#                   AC/DC, ...): one .bin code update per game, which is also
#                   the PinMAME ROM, so the same capture, the input matched by
#                   checksum (pinmame_classic/sam.py); capture-only.
# detect() reports the era of the loaded file; the GUI re-applies the
# capability-dependent layout when it changes (default era = spike2, so the
# Spike 2 flow is unchanged until a Spike 1 .iso / MAME .zip is loaded).
_WHITESTAR_DB = {k: v for k, v in _PMC_GAME_DB.items()
                 if v["manufacturer"] == "Stern"}


def _whitestar_name(path):
    """The Whitestar game of a ROM zip, or None."""
    key = _ws_detect(path, _WHITESTAR_DB)
    return _WHITESTAR_DB[key]["display"] if key else None


def _rom_file(path):
    """A PinMAME input (a Whitestar / SAM zip, or a SAM .bin / .ebi), not
    an SD card: the card probes must never open one.  A SAM update is at
    most 128 MB where a Spike card is gigabytes, so a size check tells a
    SAM .bin from a card image named .bin without reading it."""
    low = path.lower()
    if low.endswith(".zip"):
        return True
    if not low.endswith(_sam.EXTENSIONS):
        return False
    try:
        return os.path.getsize(path) <= _sam.MAX_BIN_SIZE
    except OSError:
        return False


def _sam_update_name(path):
    """The name a SAM update has on the USB stick: the file's own, or the one
    inside a zip; "" when there is none (PAD-2511)."""
    if path and path.lower().endswith(".zip"):
        m = _sam_identify(path)
        path = m.member if m else ""
    stem, ext = os.path.splitext(os.path.basename(path or ""))
    if not stem:
        return ""
    # a romset's .ebi is the same bytes; the game's own backups end in .BIN
    return stem + (ext if ext.lower() == ".bin" else ".bin")


def _sam_info(path):
    """Image-Info sections for a SAM game file: which version PinMAME
    matched it to (a Whitestar zip gets none, like before)."""
    m = _sam_identify(path)
    if m is None:
        return []
    rows = [("System", "Stern S.A.M.")]
    if m.runnable:
        rows.append(("Version", m.title))
        rows.append(("PinMAME romset", m.romset))
        rows.append(("Match", "checksum matches PinMAME's copy" if m.exact
                     else "not PinMAME's copy of any version; runs as the "
                          "version of the same size"))
    else:
        rows.append(("Version", "one PinMAME doesn't have, so it can't "
                                "be run"))
    if m.member:
        rows.append(("Game file", m.member))
    return [("Firmware", rows)]


def _card_print(path):
    """A Stern card's fingerprint for project lineage (PAD-427); ``None``
    for a file that isn't one (a Whitestar or SAM ROM)."""
    if _rom_file(path):
        return None
    from .stock_prints import card_print, spike1_card_print
    if detect_spike1_game(path) is not None:
        return spike1_card_print(path)  # parity: dispatch, a Spike 1 card keeps its game on another partition
    return card_print(path)


def _judge_print(info):
    """A remembered card print, by the stock table this version ships."""
    # parity: the stock table holds Stern's releases, so another maker's print has nothing to be judged by
    if info.get("manufacturer") not in (None, "", "stern"):
        return info
    from .stock_prints import judge_print
    return judge_print(info)


def _spike2_off_stock(assets_dir):
    """What a Spike project's extract holds that the official card
    doesn't (PAD-427), as ``(words, files)``; ``None`` without a record."""
    from .stock_prints import off_stock_words, project_off_stock
    got = project_off_stock(assets_dir)
    return None if got is None else (off_stock_words(got), got["files"])


from ...core import lineage as _lineage  # noqa: E402
_lineage.register_printer(_card_print)
_lineage.register_judge(_judge_print)
_lineage.register_off_stock(_spike2_off_stock)

# the Select card tab's Existing extraction box checks a name-and-size match by content
from ...core import existing_extract as _existing  # noqa: E402
from .stock_prints import card_matches_project as _card_matches  # noqa: E402
_existing.register_contents_check(_card_matches)

# My machines' daily game-code check (PAD-783): Stern's public page
from ...core import code_watch as _code_watch  # noqa: E402
from .machine_info import GAME_CODE_PAGE as _GAME_CODE_PAGE  # noqa: E402
from .machine_info import parse_game_code_page as _parse_game_code_page  # noqa: E402
_code_watch.register_source("stern", _GAME_CODE_PAGE, _parse_game_code_page,
                            page_words="Stern's game-code page")


def _spike2_release(sidx):
    from .machine_info import known_release_keys, release_info
    return release_info(sidx, known_release_keys())


from ...core import machines as _machines  # noqa: E402
from .machine_info import short_version as _short_version  # noqa: E402
_machines.register_kind(
    "stern", "Stern", _spike2_release, _short_version, "card image",
    [("Stern card images", "*.raw *.img *.bin *.iso")],
    "a Stern Spike 1, Spike 2 or Spike 3 card image (.raw, .img or .iso of the SD card)")

# My machines' Get button (PAD-2443): Stern's two pages have a reader of their own (.stern_downloads)
from ...core import maker_downloads as _maker_downloads  # noqa: E402
_maker_downloads.register("stern")

_SPIKE2_GAMES = tuple(
    Game(key=k, display=info["display"], manufacturer_key="stern",
         era="spike2")
    for k, info in GAME_DB.items())
_SPIKE1_GAMES = tuple(
    Game(key=k, display=info["display"], manufacturer_key="stern",
         era="spike1")
    for k, info in SPIKE1_GAME_DB.items())
_WHITESTAR_GAMES = tuple(sorted(
    (Game(key=k, display=v["display"], manufacturer_key="stern",
          notes=f"Whitestar {v['year']}", era="whitestar")
     for k, v in _WHITESTAR_DB.items()),
    key=lambda g: g.display.lower()))
_SAM_GAMES = tuple(sorted(
    (Game(key=k, display=v["display"], manufacturer_key="stern",
          notes=f"SAM {v['year']}", era="sam")
     for k, v in _SAM_DB.items()),
    key=lambda g: g.display.lower()))
_SPIKE3_GAMES = tuple(
    Game(key=k, display=v["display"], manufacturer_key="stern",
         notes="Spike 3", era="spike3",
         supported=v.get("supported", True),
         unsupported_reason=v.get("reason", ""))
    for k, v in SPIKE3_DB.items())
_GAMES = (_SPIKE2_GAMES + _SPIKE1_GAMES + _WHITESTAR_GAMES + _SAM_GAMES
          + _SPIKE3_GAMES)

# Spike 3 (Pi-4 secure-boot era): the SD card's game partition is LUKS2-
# encrypted over Spike 2's own asset tree.  Extract decrypts it on the fly
# and runs the Spike 2 extractors over it (spike3_card.GamesVolume), every
# sound decoded from image.bin to a WAV (PAD-1077); PAD-1186: the Replace
# tabs work on that project as on Spike 2's, and Write puts the edits back
# on a copy of the card through the volume's own encryption
# (spike3_write.py) - the boot partition is never touched, so nothing needs
# signing.  See spike3_card.py / spike3_extract.py / spike3_write.py.
_SPIKE3_CAPS = Capabilities(
    extract=True,
    extract_categories=_spike3_extract.CATEGORIES,
    write=True,
    replace_audio=True,
    replace_video=True,
    replace_image=True,
    scenes=True,
    animated_pictures=True,
    replace_text=True,
    translate=True,
    # PAD-1090: the Emulate tab runs a Spike 3 card on the Spike 3 rig
    # (tools/spike3_emu/s3launch.sh), with the virtual playfield beside it
    emulate=True,
    # PAD-1244: the sounds decode to Spike 2's audio/idxNNNN.wav and
    # music_catNN_NNNN.wav, so Extract's Auto-transcribe (faster-whisper
    # names the callouts) and Auto-name music run on them unchanged.
    # Extract itself names the ones the game's Sound Test menu names first
    # (spike3_requests), and Auto-transcribe skips named files.
    transcribe=True,
    music_id=True,
    # PAD-1263: several Spike 3 card images on one card with a boot menu
    # (the Multi-boot tab's "s3" platform, tools/spike3_emu/mks3multi.py)
    multiboot=True,
    # PAD-1586: the Mod Pack tab (export / import), its Move Your Mods
    # section (transfer, one-click port, What's new) and the Partition
    # Explorer.  A Spike 3 project is laid out as Spike 2's (the same
    # .staged_changes.json, text/strings.tsv, audio/idxNNNN.wav and
    # checksum baseline), so the folder-to-folder code is shared; the port
    # extracts and writes with the era's own pipelines.  The explorer
    # unlocks the card's LUKS2 partitions with its key and browses them
    # read-only (explorer.CardImage._scan_spike3).
    modpack=True,
    mod_transfer=True,
    partition_explorer=True,
    # PAD-1998: the Modes tab and the tabs that ride the mode runtime (Attract,
    # Video Modes, Play Options, Service Menu, Expression Lights).  Each already
    # reads a Spike 3 card (its 64-bit program, the 64-bit runtime mode64.so,
    # Try it on the Spike 3 rig) and spike3_write puts their work on the card
    # (spike3_modes), but with no ``modes`` here the app hid every one of them
    # the moment a Spike 3 card was picked.
    modes=True,
    # PAD-1998: the Default Settings tab.  It reads the 64-bit program's settings
    # and high-score board; a build bakes them in through the encrypted games
    # volume (spike3_settings).  The 32-bit-only patches (menu widening, coin
    # door, final wizard, topper, start volume) stay Spike 2's.
    settings_editor=True,
    # PAD-1998: an SD card in the reader.  Extract reads it in place through the
    # unlocked games volume; "Save card as image" copies it to a file; the card
    # line names its game when the user's key opens it.  Writing in place onto
    # the card stays off (direct_ssd_write): a Spike 3 Write builds an image
    # that Build / flash puts on the card.
    direct_ssd=True,
    identify_card=True,
    read_card_image=True,
    card_logs=True,                 # PAD-2734: read through the user's key
    # PAD-1998: Build / flash writes a finished Spike 3 image onto an SD card.
    # The flash is a plain sector copy with no Spike card check
    # (SternFlashImagePipeline); the Spike 2 options (keep the card's data,
    # menu-only, network settings) are off for this era (the properties below).
    flash_image=True,
    # PAD-1998: the Replace Audio tab's Level column, profiles and balancing.
    # spike3_write levels each replacement to the stock sound it replaces
    # (engine._fit_level, as Spike 2) with the build-wide offset and the
    # clip's own Level on top.
    audio_level_offset=True,
    # PAD-1998: the Video tab's quality report and source search read the
    # clips off the unlocked games volume (engine.open_card_reader).
    video_quality_report=True,
    video_source_search=True,
    # PAD-1998: the Extract tab's length-prefixed sound names
    # (spike3_sound.wav_name), as on Spike 2.
    audio_duration_names=True,
)

# Whitestar: every sound is read from the sound chips and put back on them
# (PAD-2712, pinmame_classic/sound_pipeline.py), and the DMD animations are a
# libpinmame attract capture.
# parity: nothing here edits the settings, the text or the display's pictures
# in the game ROM (PAD-2424, PAD-2159, PAD-2158)
_WHITESTAR_CAPS = Capabilities(
    extract=True, capture=True, write=True, modpack=True, replace_audio=True,
    audio_level_offset=True,
    emulate_sam=True,       # PAD-2809: the SAM tab, PinMAME plays both boards
    whitestar_feed=True)    # PAD-2756. parity: a spare pin of the Whitestar driver board; Sega's games use that pin
# SAM has the same libpinmame capture of the DMD animations...
_CAPTURE_ERAS = ("whitestar", "sam")
# ...and, from PAD-582, every sound read straight out of the code update and
# written back: Extract (the Basic box) decodes the game's own sound table to
# WAVs, Replace Audio + Write re-encode edits into their slots in a copy of
# the .bin (sam_audio.py).  PAD-583: the still pictures and font glyphs too
# (sam_images.py) - Extract writes them as PNGs, Replace Images + Write put
# edits back in place.  PAD-584: the DMD animation frames (sam_anim_assets.py)
# - PNGs under animations/, re-encoded into the game's own frame formats on
# Write.
_SAM_CAPS = Capabilities(
    extract=True,
    capture=True,
    emulate_sam=True,       # PAD-2512: the game plays in PinMAME
    sam_feed=True,          # PAD-2756. parity: SAM's own serial plug; the other eras have their own score feeds
    write=True,
    modpack=True,
    mod_transfer=True,
    replace_audio=True,
    replace_image=True,
    dmd_shades=True,
    audio_level_offset=True,
    transcribe=True,
    music_id=True,
    audio_duration_names=True,
    # PAD-2159: the DMD's text lines are strings in the code update
    # (sam_text.py), edited in place
    replace_text=True,
    # PAD-2424: the operator settings' defaults, a table in the code update
    # (sam_adjustments.py); the app writes them into the built file
    settings_editor=True,
    translate=True,
)

# Spike 1: audio, display text and DMD pictures extract + write.  The master
# directory is plaintext and every sound is raw PCM, so no emulator/codec
# prerequisites.
_SPIKE1_CAPS = Capabilities(
    extract=True,
    write=True,
    # PAD-2119: the Video Modes tab; Write grows the card's game program by the
    # project's video mode (plugins/stern/spike1_video_modes.py, PAD-1677).
    video_modes=True,
    # PAD-2162: custom modes, compiled into that same grown program (tools/padvm/s1)
    spike1_modes=True,  # parity: the Spike 1 era's own rules host; Spike 2 and 3 have their own mode makers
    modpack=True,
    mod_transfer=True,
    replace_audio=True,
    audio_level_offset=True,
    # PAD-869: every word on the DMD is a string in the game program (the
    # KISS song names on its song-select screen among them).  Extract lists
    # them in text/strings.tsv, the Replace Text tab edits them, and Write
    # patches them into the card's game ELF in place - a longer line goes in
    # space the ELF already carries (spike1_text.py), so the file keeps its
    # size.
    replace_text=True,
    translate=True,
    # PAD-870: every DMD picture, font glyph and animation frame in
    # image.bin's picture table (S.A.M.'s formats, spike1_images.py):
    # Extract writes them as PNGs, Replace Images + Write re-encode edits in
    # place, or into the free page at the front of image.bin when they
    # outgrow their own bytes.  A display of 16 shades: no Scenes or Color
    # Profile.
    replace_image=True,
    dmd_shades=True,
    flash_image=True,
    # Emulate tab (its OWN flag, era-gated — the Spike 2 ``emulate`` panel is a
    # different rig).  The static armel game now boots and renders its attract
    # to the DMD under tools/spike1_emu, so a tab that shows the running game is
    # worth surfacing (docs/architecture/spike1_emulation.md).  Windows/WSL only.
    emulate_spike1=True,
    # PAD-2514: the Multi-boot tab, several versions of a game on one card (tools/spike1_emu/mks1multi.py)
    multiboot=True,
    # Default Settings tab: preset the game firmware's compiled operator-
    # adjustment DEFAULTS (free play, volume, replay levels, …) inside a card
    # image.  Same model as Spike 2 (settings live in board NVRAM; the card
    # holds the compiled default a fresh flash / factory reset copies in) —
    # decoded/patched by spike1_adjustments over the game ELF, which
    # spike1.read_game_elf / write_game_elf_defaults pull from and write back
    # into the card.  The tab shows the full "all settings" list (Spike 1 has
    # no curated-units / menu-visibility layer yet).
    settings_editor=True,
    # PAD-2385: the game data sits on a *logical* partition; the explorer
    # lists those too (CardImage(logical=True)).
    partition_explorer=True,
    # PAD-2385: the card in a reader: name its game, extract it, save it as an
    # image.  It is only read (see direct_ssd_write); Flash puts a build on it.
    direct_ssd=True,
    identify_card=True,
    read_card_image=True,
    card_logs=True,                 # PAD-2689
    transcribe=True,
    music_id=True,
    audio_duration_names=True,
)
_SPIKE1_PREREQS = (
    Prerequisite(name="numpy", where="host",
                 probe="python:numpy",
                 reason="Audio sample math for the Write's resample / "
                        "loudness fit.",
                 install_hint="pip install numpy"),
    Prerequisite(name="faster-whisper", where="host",
                 probe="python:faster_whisper",
                 reason="Auto-transcribe spoken callouts to name the WAVs.",
                 install_hint="pip install faster-whisper"),
    Prerequisite(name="ffmpeg", where="host",
                 probe="ffmpeg -version",
                 reason="Convert replacement audio to WAV + match sample "
                        "rate (optional).",
                 install_hint=(
                     "winget install Gyan.FFmpeg  (Windows)\n"
                     "brew install ffmpeg          (macOS)\n"
                     "apt-get install ffmpeg       (Linux)")),
)
_WHITESTAR_PREREQS = (
    Prerequisite(name="ffmpeg", where="host", probe="ffmpeg -version",
                 reason="Rendering the captured DMD animations into MP4s.",
                 install_hint=(
                     "winget install Gyan.FFmpeg  (Windows)\n"
                     "brew install ffmpeg          (macOS)\n"
                     "apt-get install ffmpeg       (Linux)")),
)
_MUSIC_FINGERPRINT_PREREQ = Prerequisite(
    name="Music fingerprinting", where="host", probe="music-fingerprint",
    reason="Identify songs with Auto-name music (optional).",
    install_hint=("Install fpcalc (macOS: brew install chromaprint; "
                  "Debian/Ubuntu: apt-get install libchromaprint-tools) "
                  "or an FFmpeg build with the Chromaprint muxer (on "
                  "Windows, the full build: winget install Gyan.FFmpeg, "
                  "not Essentials)."),
    mac_pkg="chromaprint")

_EXT4_GROW_REASON = (
    "Full-size video replacement, longer sounds, the blip-free "
    "callouts, and different-size file swaps in the Partition Explorer: "
    "resizes files inside the card's ext4 partition through the platform's "
    "Linux filesystem path. Without it an oversized replacement clip is "
    "crushed into its stock byte slot instead of going on at full quality, "
    "and a Partition Explorer replacement has to match the original's size "
    "exactly.")
#: Windows only: SD card size (card_size.py) grows the games partition through
#: the same WSL2 loop device (card_size.check_tools), and it is not offered on
#: macOS at all, so only the WSL2 row says so.
_EXT4_GROW_REASON_WIN = _EXT4_GROW_REASON + (
    " SD card size on the Write tab needs it too: without it a build can't "
    "be made for a bigger SD card.")


def _bigger_card_words(platform=None, capital=False):
    """What adds room on the games partition, as the subject of a Spike 2
    note's sentence: the Write tab's SD card size control, or on macOS, which
    doesn't show that control (card_size.supported), the build it makes and
    where this app can make one."""
    if (platform or sys.platform) == "darwin":
        text = ("a build for a bigger SD card, which this app can make on "
                "Windows and Linux,")
    else:
        text = "SD card size on the Write tab"
    return text[0].upper() + text[1:] if capital else text


def _ext4_grow_prereqs(platform):
    """The platform dependency of :mod:`...core.ext4_grow` — what full-size
    video replacement and the blip-free cave ride on.  It became
    load-bearing for AUDIO quality the moment the blip-free cave started
    growing ``game_real``, but was never declared, so the strip said "All
    prerequisites OK" on machines whose every build was quietly falling back
    to the scrap-remains build — a tester burned two hardware tests that way
    (Elvira spinner, 2026-07-30).  Blip-free was opt-in from v0.104.0 and is
    always on again since PAD-523, so every Spike 2 build with a replaced
    sound rides on this once more.  Missing is not fatal (the build still
    degrades gracefully and the completion dialog now says so); declaring it
    makes the gap visible BEFORE a card is built and tested.

    Windows needs a WSL2 distro reachable as root **that can hand out loop
    devices** — the probe is ``ext4_grow.LOOP_PROBE``, the exact capability
    the write path's mount script opens with.  It used to be ``echo ok``
    (mirroring ``WslExecutor.check_available``), which a WSL 1 distro passes
    as root while owning zero loop devices: the strip said OK on a machine
    where every grow failed with a bare losetup error, after the card's
    .sidx had already been rewritten (PAD-13, a 489-video write that shipped
    nothing).  macOS needs e2fsprogs' ``debugfs`` (probed in the app's own
    copy, PAD-573, and the same keg-only locations
    ``ext4_grow._find_e2fsprogs`` searches); native Linux
    takes the same debugfs route since PAD-314 (a loop mount needs root, which a
    desktop app has no terminal to ask sudo for), so it declares e2fsprogs too,
    looked for where Debian keeps it off a user's PATH (/sbin, /usr/sbin)."""
    if platform == "win32":
        return (
            Prerequisite(name="WSL2", where="wsl", probe=LOOP_PROBE,
                         reason=_EXT4_GROW_REASON_WIN,
                         install_hint=(
                             "wsl --install -d Ubuntu  "
                             "(admin PowerShell, then reboot)\n"
                             "Installed, but a loop-device error? Look at "
                             "the distro before changing anything:\n"
                             "wsl -l -v\n"
                             "VERSION 1 has no loop devices and cannot "
                             "mount card images: wsl --set-version <name> 2\n"
                             "VERSION 2 already: it is not a version "
                             "problem — wsl --shutdown, then Re-check")),
        )
    if platform == "darwin":
        return (
            Prerequisite(
                name="e2fsprogs", where="host",
                probe=with_bundled_debugfs(
                    "test -x /opt/homebrew/opt/e2fsprogs/sbin/debugfs || "
                    "test -x /usr/local/opt/e2fsprogs/sbin/debugfs || "
                    "test -x /opt/local/sbin/debugfs || "
                    "command -v debugfs"),
                reason=_EXT4_GROW_REASON,
                install_hint="brew install e2fsprogs",
                mac_pkg="e2fsprogs"),
        )
    if platform.startswith("linux"):                     # PAD-314
        return (
            Prerequisite(
                name="e2fsprogs", where="host",
                probe="command -v debugfs || test -x /sbin/debugfs || "
                      "test -x /usr/sbin/debugfs",
                reason=_EXT4_GROW_REASON,
                install_hint="sudo apt install e2fsprogs  (Debian/Ubuntu; other "
                             "distros: the e2fsprogs package)"),
        )
    return ()


_EXT4_GROW_PREREQS = _ext4_grow_prereqs(sys.platform)


class SternManufacturer(Manufacturer):
    key = "stern"
    display = "Stern Pinball"
    games = _GAMES
    # Spike 2 modding flow: Extract decodes image.bin -> per-sound .wav; Write
    # re-encodes edited .wav back into image.bin (size-neutral) and patches the
    # image.  The Direct path reads/writes the game SD card directly (Spike 2
    # stores its code + assets on an SD card).  NOTE: the framework names this
    # capability ``direct_ssd`` generically (= "physically-connected drive");
    # for Spike 2 that drive is an SD card, so all UI wording says "SD card".
    # NOTE: ``capabilities`` is an era-aware @property below — this is the
    # Spike-2-era value it returns by default.
    _SPIKE2_CAPS = Capabilities(
        extract=True,
        write=True,
        modpack=True,
        direct_ssd=True,
        # PAD-2336: Translate, on the Text and Audio tabs (the game in your language).
        translate=True,
        # Spike 2 is the era whose Emulate tab is wired: an armhf Linux ELF
        # under qemu-user with every peripheral replaced by an LD_PRELOAD
        # shim.  Spike 1 now has a rig too (tools/spike1_emu, see
        # docs/architecture/spike1_emulation.md) — its static armel binary
        # boots to hardware-init under qemu-user, but its device model needs a
        # privileged host setup, so no GUI tab is surfaced yet (a tab that
        # starts nothing is worse than no tab).
        emulate=True,
        # Item 90: the Multi-boot tab - one SD card, several images, a menu at
        # power-up.  Spike 2 only: the layout (the extra images' partition
        # appended as p7, the selector injected into p2) is this era's.
        multiboot=True,
        # Item 127: the Modes tab - choreograph a mode of our own and play it in
        # the emulator.  Spike 2 only, for the same reason the Emulate tab is:
        # the mode runtime is a preloaded .so against THIS era's game binary,
        # mapped in tools/spike2_emu/modes/MODE_API.md.
        modes=True,
        # Audio is loose per-sound idxNNNN.wav in the extract output, so the
        # per-slot Replace Audio tab works: assignments are staged over those
        # WAVs and the Write pipeline re-encodes the changed ones into image.bin
        # (only the changed ones — Write diffs against .checksums.md5).
        replace_audio=True,
        # …and per slot, a loudness offset for that one replacement: the
        # encoder gains every replacement to the level of the sound it
        # replaces, so without this the only lever is build-wide and music
        # cannot be lifted without lifting the callouts with it.
        audio_level_offset=True,
        # Video is loose H.264 .asset clips copied out to video/ (named from
        # scene.radium).  The Replace Video tab stages a replacement over each,
        # and Write patches it back into the SD-card image IN PLACE via the
        # ext4 file->disk map (size-neutral: the .asset isn't resized, so a
        # replacement is fit to the original's byte size — padded if smaller,
        # re-encoded down if larger, skipped if it still won't fit).
        replace_video=True,
        # Images are loose .png files on the card (UI art); the Replace Image
        # tab stages a replacement scaled to the original's dimensions, and
        # Write patches it back in place the same size-neutral way as video.
        replace_image=True,
        # ...laid out in the card's scene trees: the Scenes tab
        scenes=True,
        animated_pictures=True,
        # Flash a pre-built SD-card image (.img/.raw) straight onto a card from
        # the GUI — a dd-style whole-image write, so users no longer need a
        # separate imaging tool (and the built-in size guard refuses an image
        # too big for the card, the failure a tester hit externally).
        flash_image=True,
        # …and the other direction: save the whole card to a .raw image file, so
        # a stock card can be backed up before modding and two dumps of the same
        # card can be diffed on the Compare tab (a tester wanted to see where
        # the machine stores a setting he changed on the machine itself).
        read_card_image=True,
        card_logs=True,             # PAD-2689
        # …and, on the same row, tell the user WHICH GAME the card he just
        # plugged in is, without copying anything (PAD-191).  Spike 2 keeps
        # every asset under a folder named for the model, so the card names
        # itself — see identify_card below.
        identify_card=True,
        # On-screen LCD text lives in the .radium scene files; Extract pulls the
        # editable display strings out to text/strings.tsv, the Replace Text tab
        # lets the user edit them, and Write patches every matching occurrence
        # back into its radium in place (size-neutral: a replacement is padded
        # to the original's byte length, and one that's longer is rejected).
        replace_text=True,
        # Mod transfer: Stern ships frequent code updates that re-lay-out the
        # card, so the Mod Pack tab's "Transfer Mods to New Version" section lets
        # a user carry their Replace edits from an old extract to a new one
        # (audio matched by sound content, since idxNNNN indices can shift).
        mod_transfer=True,
        # Partition Explorer: browse a raw card image's partitions + ext4 tree
        # read-only and extract files/folders — pull radium/.sh files out of an
        # old modded card or dump folders to diff vs stock (a tester).
        partition_explorer=True,
        # Settings editor: decode the game firmware's compiled operator-
        # adjustment defaults (free play, volume, pricing, …) and preset them
        # for a fresh-flash / factory-reset machine (a tester).
        settings_editor=True,
        # Compare: diff two card images — releases, or mod vs stock — by the
        # cards' own validation digests + firmware tables, no Extract needed
        # (a tester's wish list).
        compare=True,
        # Video quality report: Spike 2 clips live in fixed-size .asset slots a
        # size-neutral Write squeezes a big replacement into, and the "it will
        # look very blocky" warning that says so is a build-time log line.  A
        # tester rebuilding editions for a year wanted to ask the question of a
        # FINISHED card instead — engine.card_video_quality reads every clip's
        # moov off the image in seconds and reports the ones under the bar.
        video_quality_report=True,
        # Best quality from sources: with the room a bigger SD card gives,
        # every replaced clip can be re-encoded from its own file at constant
        # quality; source_find recovers which files those were from a built
        # card by content, for a project that never recorded them.
        video_source_search=True,
        # Auto-transcribe: TMNT is full of spoken callouts; faster-whisper
        # (+VAD, which skips the music/SFX beds) renames voice WAVs by their
        # spoken text, keeping the idx prefix so Write still round-trips.
        transcribe=True,
        # Music ID: the jukebox song->index binding is unrecoverable from the
        # firmware (it lives in runtime game-rule logic), but band pins play
        # commercial recordings — so identify each full music track online via
        # AcoustID + MusicBrainz and name it by song (preferring the pin's band).
        music_id=True,
        # Length-prefix names: Spike 2 sounds are named only by master-dir
        # index, and indexes shift between firmware versions — a play-length
        # prefix gives users a sort key that survives updates (a tester).
        audio_duration_names=True,
        # Per-type Extract checkboxes (default all on): audio decode is the slow
        # part (~minutes) and images now include hundreds of scene textures, so
        # let the user skip categories they don't need for a faster extract.
        extract_categories=(("audio", "Audio"), ("video", "Video"),
                            ("images", "Images"), ("text", "Text")),
    )
    # Accepts Spike 2 / Spike 1 SD-card images, SAM code updates (.bin, bare
    # or zipped) AND classic Whitestar MAME ROM zips; detect() routes by
    # signature + extension and reports the era.
    input_spec = InputSpec(
        label="Stern SD-card image (Spike 2 / Spike 1), SAM code update "
              "(.bin or .zip) or MAME ROM zip (Whitestar)",
        extensions=(".img", ".bin", ".raw", ".iso", ".zip", ".ebi", ".spk"),
    )
    partition_images = PartitionImages(
        extensions=(".raw", ".img", ".bin"),
        noun="card image", label="Card image", field="Card Image",
        hint="A card image: .raw, .img or .bin",
        sub="Browse a card image: see its partitions and files, preview "
            "pictures, fonts and text, extract any file or folder, and "
            "right-click a file to replace it with your own.",
        find=True,
    )

    def version_layout(self, assets_dir):
        # parity: dispatch, Spike 2 and 3 pair by what is inside the card (core.mod_transfer)
        if self._era not in ("sam", "spike1"):
            return None
        from .spike1_adjustments import CardLayout
        return CardLayout(numbered=r"(audio|images|animations)/")

    def open_partition_image(self, path):
        from .explorer import CardImage
        return CardImage(path, logical=True)

    _SPIKE2_EXTRACT_PHASES = ("Detect", "Locate partitions", "Extract images",
                              "Extract video", "Decode audio", "Checksums")
    _SPIKE1_EXTRACT_PHASES = Spike1ExtractPipeline.PHASES
    _SPIKE2_WRITE_PHASES = ("Detect", "Stage", "Re-encode", "Patch image")
    _SPIKE1_WRITE_PHASES = Spike1WritePipeline.PHASES
    transcribe_renames = True
    transcribe_phases = ("Load model", "Transcribe", "Rename", "Write CSV")
    music_id_phases = ("Scan", "Identify", "Write CSV")
    # PAD-2126: Write finds a renamed sound by the idx number kept in its
    # name, so Auto-name music renames each song file it titles.
    music_id_renames = True
    # Direct-SD extract drives the same engine phases as the file Extract (its
    # phase indices 2-5 must line up), with phase 0/1 reworded for the card.
    _SPIKE2_DIRECT_PHASES = ("Read SD card", "Locate partitions",
                             "Extract images", "Extract video",
                             "Decode audio", "Checksums")

    @property
    def direct_ssd_extract_phases(self):
        # PAD-1998: a Spike 3 card in the reader is read by the Spike 3 extractor
        # parity: dispatch, each era has its own extractor for a card in the reader
        if getattr(self, "_era", "") == "spike3":
            return tuple(Spike3ExtractPipeline.PHASES)
        # parity: dispatch, each era has its own extractor for a card in the reader
        if getattr(self, "_era", "") == "spike1":
            return tuple(Spike1ExtractPipeline.PHASES)
        return self._SPIKE2_DIRECT_PHASES
    direct_ssd_write_phases = ("Scan", "Re-encode audio", "Write to SD card")
    flash_phases = ("Check card", "Write image", "Verify card", "Flush")
    flash_skip_verify = True
    flash_full_check = "card"

    #: ...and the same four for a MENU-ONLY write, named for what they really
    #: do there: the check is "is this the card this image was flashed from",
    #: and the write is one partition, not the image.
    #: PAD-1998: none of these three on Spike 3, whose card (LUKS2 partitions, a GPT of
    #: its own) has no Spike 2 menu partition, /data or network files to carry over.
    @property
    def menu_flash_phases(self):
        # parity: Spike 3 card has no Spike 2 menu partition to write
        return () if self._era == "spike3" else (
            "Check the card", "Write the menu", "Verify", "Flush")

    #: The flash dialog's "Keep the SD card's settings, audits and high
    #: scores" (PAD-736): a whole-image flash that puts the card's own /data
    #: back.  make_flash_pipeline takes ``keep_data=``; no other brand does.
    @property
    def flash_keep_data(self):
        return self._era != "spike3"  # parity: Spike 3 card is encrypted, no Spike 2 /data to keep

    #: PAD-1467 "Keep my network settings": make_flash_pipeline takes ``network_from=``
    @property
    def flash_keep_network(self):
        return self._era in ("spike2", "spike3")  # parity: Spike 1 and SAM cards have no network options to keep

    #: which of the project's network options a card of this era takes (core/network_keep.py)
    @property
    def flash_network_platform(self):
        return "stern-spike3" if self._era == "spike3" else "stern-spike2"  # parity: dispatch, each era has its own options
    # "Revert all changes" fallback: re-derive originals with no .orig snapshot
    # straight from the source card.
    revert_phases = ("Read source", "Restore")
    # The decode/replace engine emulates the ARM game firmware via unicorn.
    _SPIKE2_PREREQS = (
        Prerequisite(name="unicorn", where="host",
                     probe="python:unicorn",
                     reason="Emulates the Spike firmware to recover the audio "
                            "codec keystream (decode + re-encode).",
                     install_hint="pip install unicorn"),
        Prerequisite(name="numpy", where="host",
                     probe="python:numpy",
                     reason="Audio sample math for decode / encode.",
                     install_hint="pip install numpy"),
        Prerequisite(name="capstone", where="host",
                     probe="python:capstone",
                     reason="Locates the codec's companding point to recover "
                            "the keystream when re-encoding replaced audio.",
                     install_hint="pip install capstone"),
        # Platform ext4-grow path (WSL2 / e2fsprogs) — needed by blip-free
        # callouts and full-size video replacement; absent on native Linux
        # (see _ext4_grow_prereqs).
        *_EXT4_GROW_PREREQS,
        # Optional — only the Auto-transcribe action needs it; extract/write
        # work without it.
        Prerequisite(name="faster-whisper", where="host",
                     probe="python:faster_whisper",
                     reason="Auto-transcribe spoken callouts to name the WAVs.",
                     install_hint="pip install faster-whisper"),
        # Optional — Replace Audio/Video swap files already in the game's
        # format (wav/ogg) without it; ffmpeg is only needed to convert other
        # formats (mp3/flac/m4a/mp4...) or match the original's sample rate.
        # The Windows build bundles it (imageio-ffmpeg) and startup puts it on
        # PATH, so this normally shows green out of the box; on Mac/Linux the
        # frozen bundle does too.
        Prerequisite(name="ffmpeg", where="host",
                     probe="ffmpeg -version",
                     reason="Convert replacement audio/video to the game's "
                            "format + match sample rate (optional).",
                     install_hint=(
                         "winget install Gyan.FFmpeg  (Windows)\n"
                         "brew install ffmpeg          (macOS)\n"
                         "apt-get install ffmpeg       (Linux)")),
    )
    # Spike 2 ships on an SD card (not an ISO/SSD), so the source/destination
    # toggle reads in those terms (see Manufacturer defaults).
    extract_iso_label = "From SD-card image"
    extract_ssd_label = "From SD card"
    write_iso_label = "Build SD-card image"
    write_ssd_label = "Write to SD card"
    # ``extract_input_label`` is an era-aware @property below (Spike 2 = raw
    # SD-card image, Whitestar = MAME ROM zip), so the input-field label isn't
    # hardcoded to either medium.
    # No picker-card corner badge: the card spans multiple eras (Spike 2 +
    # Whitestar), so a single "SPIKE 2" pill there would misrepresent it — the
    # working-view header era switcher shows the eras instead.
    # Hardware eras, surfaced as a segmented pill switcher in the working-view
    # header so the user picks the era explicitly (which makes the input field
    # single-mode per era — Card image vs ROM zip — instead of multi-modal).
    # A 3rd tuple element is an optional badge on that era (the
    # header's era menu shows it beside the name) — e.g. "BETA" to mark a
    # preview era.  Spike 3 was one, behind a preview code, until PAD-1440.
    eras = (("spike2", "SPIKE 2"), ("spike3", "SPIKE 3"),
            ("spike1", "SPIKE 1"),
            ("sam", "SAM"), ("whitestar", "WHITESTAR"))
    # Mirror the destination radio so the action button names what it does
    # (the generic "Build update" / "Apply Modifications" don't connect to
    # the SD-card wording above them).
    @property
    def write_build_button(self):
        # SAM builds the game's code update, not a card
        # parity: SAM builds a code update, not a card
        if self._era == "sam":
            return "Build game file"
        # parity: a Whitestar build is a zip of ROM files, not a card
        return "Build ROM zip" if self._era == "whitestar" \
            else "Build SD-card image"

    # The Extract tab's Basic box, for SAM and Whitestar (the Stern eras with
    # both a basic extract and a capture): the sounds, and the capture runs attract
    # mode only.
    @property
    def capture_basic_label(self):
        # parity: dispatch, each era has its own basic extract
        if self._era == "whitestar":
            return _wssounds.BASIC_LABEL
        return "Basic extract (every sound, picture, font and animation frame)"

    capture_simulates_gameplay = False

    def capture_help_text(self, basic, capture):
        # parity: dispatch, each era has its own basic extract
        if self._era == "whitestar":
            return _wssounds.capture_help(basic, capture)
        # parity: only SAM and Whitestar have a basic extract and a capture
        if self._era != "sam":
            return None
        if basic and capture:
            return ("Both: decodes every sound in the game file to a WAV "
                    "(audio/), every still picture and font to a PNG "
                    "(images/) and every DMD animation frame to a PNG "
                    "(animations/), then runs the game in attract mode under "
                    "PinMAME and records its DMD animations + audio as MP4s, "
                    "into the same project folder.  Capture requires "
                    "libpinmame.")
        if capture:
            return ("Capture only: runs the game in attract mode under "
                    "PinMAME and records its DMD animations + audio as MP4s.  "
                    "Most SAM games play no sound in attract mode.  Requires "
                    "libpinmame.")
        return ("Basic only: decodes every sound in the game file to a WAV "
                "(audio/), every still picture and font to a PNG (images/) "
                "and every DMD animation frame to a PNG (animations/), ready "
                "for Replace Audio and Replace Images.  Tick \"Use PinMAME\" "
                "too to ALSO record the animations as they play, as MP4s.")
    write_direct_button = "Write to SD card"
    direct_medium_noun = "SD card"
    # The card is small removable media in a reader — bias the picker away
    # from large backup drives (see core.drives.pick_best_game_ssd).
    direct_target_kind = "sd_card"
    # Spike 1 cards ship (and build) as .iso, so the flash picker must not
    # filter the era's own extension away.
    flash_image_filetypes = (("SD-card image", "*.img *.raw *.bin *.iso"),
                             ("All files", "*.*"))
    direct_safety_text = (
        "⚠ Power off the machine and remove the SD card before connecting "
        "it to this PC. Always keep a backup image of the original card.")
    # Built images get a distinct default name (…-modified.raw) so they can't
    # be mistaken for the stock image in the same folder (a tester 5).  Safe
    # here: the flashed card doesn't care what the image file was called.
    write_output_suffix = "-modified"
    # The only thing Stern's source_note ever reports (PAD-122): a card with a
    # boot menu on it.  Titling the confirm with what it is about beats the
    # base class's "About this image" — the user has to recognise the case
    # from the title bar before reading a word.
    source_note_title = "Multi-boot card"

    # ------------------------------------------------------------------
    # Era-aware surface (Spike 2 SD-card vs Whitestar MAME capture)
    # ------------------------------------------------------------------

    def __init__(self):
        # Default to Spike 2 so the shipped flow is unchanged until a MAME
        # .zip is detected.  ``set_era`` is driven by the GUI off detect().
        self._era = "spike2"

    def set_era(self, era):
        # parity: dispatch, each era has its own name the GUI can set
        self._era = era if era in ("whitestar", "sam", "spike1", "spike3") \
            else "spike2"

    @property
    def current_era(self):
        return self._era

    # USB stick (PAD-2511) ------------------------------------------------
    @property
    def updates_from_usb(self):
        # parity: a Spike build is a whole card and a Whitestar game is ROM chips; only SAM's is a USB update file
        return self._era == "sam"

    def usb_update(self, output_path, original_path):
        """A SAM build is the game's own USB update.  The steps are the
        game's: every SAM code (24 games, 2006-2015) carries the same
        screens, from "SET DIP-SWITCH #8 TO 'ON'" to "UPDATE COMPLETE!".
        The player picks the file by name, so it keeps Stern's own."""
        if (not self.updates_from_usb or output_path.lower().endswith(".zip")
                or not _rom_file(output_path)):
            return None                 # a card My machines downloaded, say
        name = _sam_update_name(original_path) or _sam_update_name(output_path)
        return UsbUpdate(
            output_path, name, picked=True,
            steps=("Turn the game off. In the backbox, set DIP switch 8 on the CPU board to ON, then turn the game on.",
                   "With the UPDT icon lit, press SELECT in the coin door, then plug the stick into the game's USB port.",
                   "Find %s with the < and > buttons and press SELECT." % name,
                   "Leave the game on until it says UPDATE COMPLETE!",
                   "Take the stick out, set DIP switch 8 back to OFF, then turn the game off and on."))

    def video_codecs(self):
        """The codecs the machine's video player decodes (webui
        video_helpers.machine_codecs): Spike 2's i.MX6 VPU plays H.264;
        Spike 3's game opens the Pi 4's HEVC and H.264 decoders itself
        (PAD-1090 stage 5, PAD-1186)."""
        # parity: Spike 3 plays HEVC on a Pi 4, Spike 2's VPU plays H.264 only
        return ("h264", "hevc") if self._era == "spike3" else ("h264",)

    @property
    def VIDEO_BIGGER_RISK(self):
        """Spike 2: see plugins/stern/video_sizes.py."""
        # parity: the decoder memory limit is Spike 2's kernel's; Spike 3 is a Pi 4
        if self._era != "spike2":
            return None
        from . import video_sizes
        return video_sizes.RISK

    @property
    def VIDEO_KEEP_WARNING(self):
        """Spike 2: what the Keep original size tick warns of (plugins/stern/video_sizes.py)."""
        # parity: the sizes and the black screen are Spike 2's; Spike 3 says its own risk (video_sizes.facts)
        if self._era != "spike2":
            return None
        from . import video_sizes
        return video_sizes.KEEP_WARNING

    def video_size_limit(self, assets_dir, rel, slot):
        """Spike 2: the i.MX6's VPU decodes H.264 up to 1920x1088.  Not
        *tested*: it showed right in the emulator, which has no VPU, but a
        real machine froze and went black (PAD-2421, video_sizes.py).  Spike 3: the Pi 4 decodes HEVC up to 4K and
        H.264 up to 1920x1088 (the slot's own codec is kept); not yet tested."""
        # parity: dispatch, each era has its own video decoder limits (Pi 4 vs i.MX6)
        if self._era == "spike3":
            codec = ((getattr(getattr(slot, "info", None), "vcodec", "") or "")
                     .lower())
            return ((4096, 2160) if codec == "hevc" else (1920, 1088)), None, False
        from . import video_sizes
        return video_sizes.DECODER_MAX, None, False

    def video_frame_cost(self):
        """Spike 2: the memory blocks a frame takes (video_sizes.frame_units)."""
        # parity: the sum is the i.MX6 decoder library's own; other boards decode with other libraries
        if self._era != "spike2":
            return None
        from . import video_sizes
        return video_sizes.frame_units

    @property
    def VIDEO_UNLISTED_SLOT_SIZE(self):
        """Spike 3 also plays clips outside its scenes (a Godot pack's), at a size the scenes don't give (PAD-2508)."""
        # parity: only Spike 3 games play clips that no scene holds
        return self._era != "spike3"

    def video_players(self, assets_dir):
        """Spike 2 and Spike 3: the scenes' video players (plugins/stern/video_sizes.py)."""
        from . import video_sizes
        return video_sizes.player_zooms(assets_dir)

    def colour_profile_on_display(self):
        """Spike 2 and Spike 3: the Write patches the game's drawing shaders
        (shader_profile.py), which reach every picture, clip and line of
        text, the user's replacements included.  PAD-2149: Spike 3's 64-bit
        program in place (shader_profile.patch64, spike3_settings.colour)."""
        # parity: only Spike 2 and 3 games draw through the patched shaders
        return self._era in ("spike2", "spike3")

    @property
    def text_can_grow(self):
        """SAM edits its text in place (sam_text.py): never longer."""
        return self._era != "sam"  # parity: SAM edits its text in place, so a line can never grow

    def ensure_text_manifest(self, assets_dir, log_cb=None):
        # PAD-2159: a SAM project extracted before its Text tab
        # parity: only a SAM project made before the Text tab lacks its text list
        if self._era != "sam":
            return False
        from . import sam_text
        return sam_text.ensure_manifest(assets_dir, log_cb)

    def stock_translations(self, assets_dir, lang):
        """PAD-2336: the lines the game itself holds in *lang* (stock_lines.py)."""
        from . import stock_lines
        return stock_lines.stock_lines(assets_dir, lang, self._era)

    def text_fitter(self, assets_dir):
        """PAD-2336: measures lines in the scenes' own boxes and fonts (text_fit.py)."""
        # parity: SAM and Spike 1 draw on a dot display from the game program, without scenes to measure a line in
        if self._era not in ("spike2", "spike3"):
            return None
        from . import text_fit
        return text_fit.Fitter(assets_dir)

    def set_text_size(self, assets_dir, path, original, percent):
        from . import text_layout
        text_layout.set_layout(assets_dir, path, original, size=percent)

    @property
    def capabilities(self):
        # parity: dispatch, each era has its own capability set
        if self._era == "sam":
            return _SAM_CAPS
        if self._era in _CAPTURE_ERAS:
            return _WHITESTAR_CAPS
        # parity: dispatch, each era has its own capability set
        if self._era == "spike1":
            return _SPIKE1_CAPS
        # parity: dispatch, each era has its own capability set
        if self._era == "spike3":
            return _SPIKE3_CAPS
        return self._SPIKE2_CAPS

    @property
    def prerequisites(self):
        if self._era in _CAPTURE_ERAS:
            return _WHITESTAR_PREREQS
        # parity: dispatch, each era has its own tool needs
        if self._era in ("sam", "spike1"):
            return (*_SPIKE1_PREREQS, _MUSIC_FINGERPRINT_PREREQ)
        # parity: dispatch, each era has its own tool needs
        if self._era == "spike3":
            # LUKS decrypt is pure Python over the bundled crypto backend;
            # videos copy out verbatim. The naming tools are optional.
            return (_SPIKE1_PREREQS[1], _MUSIC_FINGERPRINT_PREREQ)
        return (*self._SPIKE2_PREREQS, _MUSIC_FINGERPRINT_PREREQ)

    @property
    def extract_phases(self):
        # parity: dispatch, each era has its own extract phases
        if self._era == "sam":
            return SamExtractPipeline.PHASES
        # parity: dispatch, each era has its own extract phases
        if self._era == "whitestar":
            return _wssounds.EXTRACT_PHASES
        # parity: dispatch, each era has its own extract phases
        if self._era == "spike1":
            return self._SPIKE1_EXTRACT_PHASES
        # parity: dispatch, each era has its own extract phases
        if self._era == "spike3":
            return Spike3ExtractPipeline.PHASES
        return self._SPIKE2_EXTRACT_PHASES

    @property
    def write_phases(self):
        # parity: dispatch, each era has its own write phases
        if self._era == "sam":
            return SamWritePipeline.PHASES
        # parity: dispatch, each era has its own write phases
        if self._era == "whitestar":
            return _wssounds.WRITE_PHASES
        # parity: dispatch, each era has its own write phases
        if self._era == "spike3":
            from .spike3_write import PHASES as _S3_WRITE_PHASES
            return _S3_WRITE_PHASES
        # parity: dispatch, each era has its own write phases
        return self._SPIKE1_WRITE_PHASES if self._era == "spike1" \
            else self._SPIKE2_WRITE_PHASES

    @property
    def capture_phases(self):
        return _wscapture.PHASES

    @property
    def combined_phases(self):
        # Basic + Capture: the sounds, then the capture
        # parity: dispatch, each era has its own phases
        if self._era == "whitestar":
            return _wssounds.COMBINED_PHASES
        # parity: only SAM and Whitestar have a basic extract plus capture
        return SamExtractPlusCapturePipeline.PHASES \
            if self._era == "sam" else ()

    @property
    def extract_input_label(self):
        # The input medium differs by era, so the field label can't say
        # "Card image" universally: Spike 2 loads a raw SD-card image, Whitestar
        # loads a MAME ROM zip.  Reads better than the bare ".img:"/".zip:" the
        # raw extension would otherwise produce.
        # SAM: Stern's .bin code update, bare or in a zip.
        # parity: dispatch, each era has its own input medium (game file, secure image, ROM zip, card image)
        if self._era == "sam":
            return "Game file"
        # parity: dispatch, each era has its own input medium (game file, secure image, ROM zip, card image)
        if self._era == "spike3":
            return "Secure SD-card image"
        # parity: dispatch, each era has its own input medium (game file, secure image, ROM zip, card image)
        return "ROM zip" if self._era == "whitestar" else "Card image"

    def write_output_ext(self):
        # Spike 2 ships on a raw SD-card image, so a built image must be ".raw"
        # for the user's flashing tools (and the app's own re-detect) — regard-
        # less of whether the original was named .img/.bin/.raw.  Spike 1
        # updates ship as ".iso" (still a raw MBR image), so a built Spike 1
        # card keeps that extension.  Whitestar builds a zip of its ROMs.
        # parity: dispatch, each era has its own output file extension
        if self._era == "spike1":
            return ".iso"
        # SAM: the code update itself, which the machine's USB update reads
        # parity: dispatch, each era has its own output file extension
        if self._era == "sam":
            return ".bin"
        # Spike 3 (PAD-1186): a secure SD-card image, raw like Spike 2's
        # parity: dispatch, each era has its own output file extension
        if self._era == "whitestar":
            return ".zip"
        # parity: dispatch, each era has its own output file extension
        return ".raw" if self._era in ("spike2", "spike3") else ""

    def audio_forces_length_match(self, assets_dir=None):
        # Trim / pad is never a user choice on Stern.  Where the era grows
        # (audio_grows) the Audio tab offers "Cut to the original's length"
        # instead; elsewhere (SAM) every sound is fit to its original slot.
        return True

    #: PAD-2161: the eras whose Write plays a longer replacement at its own
    #: length (Spike 2 since PAD-843, Spike 3 since PAD-1186, Spike 1 since
    #: PAD-2161: spike1._grow_image_bin moves image.bin's tail down).
    #: SAM can't, and not for want of trying (PAD-2161, proven in PinMAME):
    #: the file is a fixed-size flash image, and a sample placed in a bank's
    #: erased tail never plays -- even a byte-exact copy of a stock sample,
    #: checksums fixed -- while the same copy inside the sound data does.
    #: Cutting a sample's header count also changes the game's sound flow
    #: (TRON's coin sound dropped out).  So a longer SAM sound could only
    #: take another sound's room, and SAM stays fitted (sam_audio).
    _GROW_ERAS = ("spike1", "spike2", "spike3")

    def audio_grows(self, assets_dir=None):
        # Always on where the era can grow; only the engine-level
        # PAD_STERN_AUDIO_GROW=0 turns it off.
        # parity: Whitestar's songs can grow on the chips (audio_slot_grows)
        if self._era == "whitestar":
            return True
        if os.environ.get("PAD_STERN_AUDIO_GROW") == "0":
            return False
        return self._era in self._GROW_ERAS

    def audio_slot_grows(self, rel):
        # parity: on Whitestar a song can grow, every other sound is fitted
        return self._era != "whitestar" or _wssounds.is_song(rel)

    def audio_slot_dirs(self, assets_dir):
        # parity: dispatch, each era has its own sound folders
        if self._era == "whitestar":
            return [os.path.join(assets_dir, *rel.split("/"))
                    for rel in _wssounds.audio_folders(assets_dir)]
        return super().audio_slot_dirs(assets_dir)

    def audio_room(self, assets_dir, assigned, levels, stop):
        # parity: dispatch, only Whitestar's chips have a room to add up
        if self._era == "whitestar":
            return _wssounds.room(assets_dir, assigned, levels, stop)
        return super().audio_room(assets_dir, assigned, levels, stop)

    def write_install_help(self):
        # parity: only Whitestar's build goes on chips somebody has to burn
        if self._era == "whitestar":
            return whitestar_score_feed.INSTALL_HELP
        return super().write_install_help()

    def audio_unused(self, assets_dir=None):
        if os.environ.get("PAD_STERN_AUDIO_GROW") == "0":
            return False
        # parity: Spike 3 sounds are plain PCM behind 64-bit offsets, so its sound file has no 2 GB
        # ceiling to make room under; Spike 1, SAM and Whitestar sound ROMs are not packed this way
        return self._era == "spike2"

    def audio_unused_info(self, slots):
        from . import unused_sounds as US
        return US.freed_bytes([US.wav_bytes(s, c) for _r, s, c in slots]), US.can_mark

    def audio_length_note(self):
        # The Audio tab shows this only in the Trim / pad checkbox's tooltip,
        # and hides that checkbox wherever audio_forces_length_match() is
        # True, which it always is here.  Kept correct anyway: it is the
        # plugin's own summary of the rule (docs/architecture/stern.md).
        # parity: dispatch, each era has its own audio length rule
        if self._era == "spike1":
            return ("Each replacement plays at its own length, longer or "
                    "shorter than the original, unless you tick Cut to the "
                    "original's length. A longer one makes the game's sound "
                    "file bigger, so it needs that much free room on the "
                    "card.")
        # parity: dispatch, each era has its own audio length rule
        if self._era == "whitestar":
            return _wssounds.LENGTH_NOTE
        # parity: dispatch, each era has its own audio length rule
        if self._era == "sam":
            return ("Each replacement is cut to the original's length, or "
                    "padded with silence if it is shorter. The game file has "
                    "a fixed size, and the game won't play sound stored past "
                    "its own, so there is no room for a longer one.")
        # parity: dispatch, each era has its own audio length rule
        if self._era == "spike3":
            return ("Each replacement plays at its own length, longer or "
                    "shorter than the original (always on), as 16-bit PCM "
                    "at 44.1 kHz with the original's channels: a shorter one "
                    "goes in the original's place, a longer one into new "
                    "space in the sound container, which then goes onto the "
                    "card whole.")
        return ("Each replacement plays at its own length, longer or shorter "
                "than the original (always on): it goes into new space at the "
                "end of the sound bank, on image builds only. A direct-SD "
                "write fits each sound to its original slot length instead "
                "(longer is trimmed, shorter padded with silence). Either way "
                "it is amplitude-limited into the codec's range. "
                "The game can't open a sound bank bigger than about 2 GB; "
                "past that, lengthened sounds go into extra sound banks of "
                "their own beside it (a few the game plays in a way a bank "
                "can't serve stay and are trimmed). Each lengthened sound "
                "also needs room for its whole length on the card's games "
                "partition, shared with full-size videos; a sound past that "
                "is trimmed. %s adds that room."
                % _bigger_card_words(capital=True))

    def video_length_note(self):
        # Spike 2 only (the Replace Video tab is hidden for Spike 1 and
        # Whitestar).  engine._prepare_video_patches: a clip with a live
        # assignment goes on whole through the ext4 driver; only a direct-SD
        # write, a computer that can't grow a file, an assignment whose file
        # has gone from disk, or an in-folder edit with no assignment is
        # fitted to its slot.
        return ("An image build puts each clip assigned here on the card at "
                "full size. The limit is the free room on the card's games "
                "partition, which every full-size clip and lengthened sound "
                "share (a stock 8 GB card can have only a few hundred MB "
                "free), and %s adds room. A clip is squeezed to fit its "
                "original's byte size only on a direct SD write, when this "
                "computer can't write whole files to the card (on Windows "
                "that needs WSL2), or when the file picked for it has since "
                "been moved or deleted; one that still won't fit is skipped. "
                "Tick “Trim / pad” to also match the original length."
                % _bigger_card_words())

    def image_note(self):
        # No inline note — the auto-fit / per-store fitting rules live in the
        # "?" help window (a tester: the tab read as cluttered; the earlier
        # one-line summary went too).  SAM's DMD has its own rules, short
        # enough to say.
        # parity: only SAM has a 16-shade DMD with its own picture rules
        if self._era == "sam":
            return ("The DMD shows 16 shades of one color: a replacement is "
                    "scaled to the original's size and its grays are taken "
                    "to the nearest shade (transparent stays transparent).  "
                    "Build the game file on the Write tab.")
        return ""

    def animation_frames(self, assets_dir):
        # parity: dispatch, the dot-matrix eras' animations are runs of their picture table, not scenes
        if self._era in ("sam", "spike1"):
            from . import dot_anims
            return dot_anims.frames_of(assets_dir, self._era)
        from . import flipbooks
        return flipbooks.frames_of(assets_dir)

    def dot_shades(self):
        # parity: the two eras with a 16-shade dot-matrix display and the same frame format
        return 16 if self._era in ("sam", "spike1") else 0

    def dot_pace(self, assets_dir, name):
        from . import dot_anims
        return dot_anims.pace_of(assets_dir, self._era, name)

    def dot_room(self, assets_dir, rels, pics, others=None):
        from . import dot_anims
        return dot_anims.room_for(assets_dir, self._era, rels, pics, others)

    def dot_done(self):
        from . import dot_anims
        dot_anims.forget_card()

    def image_slot_dirs(self, assets_dir):
        # SAM: the pictures Write puts back (images/), and the decoded
        # animations (animations/, PAD-584) - not the capture's frames
        # parity: dispatch, each era has its own picture folders
        if self._era == "sam":
            return [os.path.join(assets_dir, d)
                    for d in ("images", "animations")]
        return super().image_slot_dirs(assets_dir)

    def detect(self, path):
        # Route by signature + extension: MAME ROM zip => classic Whitestar
        # (capture era); Spike 2 partition shape => spike2; Spike 1 partition
        # shape (Stern's .iso updates, or a card dump) => spike1.  detect()
        # has no side effects (it's also called to probe other manufacturers)
        # — the era it reports on the Game is applied to the live
        # manufacturer by the GUI.
        # Spike 3 .spk package (a .spk.zip Stern publishes) — checked before the
        # Whitestar .zip branch so it isn't mistaken for a MAME ROM zip.  A .spk
        # works for ANY title (fleet key), so it is always "supported".
        # A Spike 2 update package has the same .spk.zip name; its content
        # (an unencrypted SquashFS) says which it is (PAD-1641).
        # parity: dispatch, each era has its own reader (Spike 2 update package)
        if _spike2_spk.is_spike2_spk(path):
            key = _spike2_spk.game_key(path)
            return Game(key=key, display=display_for_key(key, path),
                        manufacturer_key="stern", era="spike2",
                        notes="Spike 2 update package (.spk)")
        if _spike3_spk.is_spk_input(path):
            key = spike3_key_for_path(path)
            return Game(key=key, display=spike3_display(key, path),
                        manufacturer_key="stern", era="spike3",
                        notes="Spike 3 .spk package", supported=True)
        # SAM first: matched by the .bin's checksum, it is certain where
        # the Whitestar ROM-name score is a guess, and a .bin no bigger than
        # SAM's 128 MB ROM can't be a Spike card.
        sam = _sam_identify(path)
        if sam is not None:
            info = _SAM_DB[sam.key]
            return Game(key=sam.key, display=info["display"],
                        manufacturer_key="stern", era="sam",
                        notes=f"SAM {info['year']}, " + (
                            sam.title if sam.exact else
                            f"{info['display']}, a version PinMAME "
                            "doesn't have"))
        if path.lower().endswith(".zip"):
            key = _ws_detect(path, _WHITESTAR_DB)
            if key is None:
                return None
            info = _WHITESTAR_DB[key]
            return Game(key=key, display=info["display"],
                        manufacturer_key="stern", era="whitestar",
                        notes=f"Whitestar {info['year']}, {info['dmd']} DMD")
        # "card image" is the file; a raw device IS the card (PAD-191), and
        # the Image Info report reads better saying which it looked at.
        from ...core.rawdevice import is_device_path
        noun = "card" if is_device_path(path) else "card image"
        # Spike 3 (secure SD image) before Spike 2: its boot/LUKS layout is
        # distinct, and detect_game only matches the Spike 2 signature.
        # parity: dispatch, each era has its own card layout
        if _spike3.is_spike3_card(path):
            key = spike3_key_for_path(path)
            info = SPIKE3_DB.get(key, {})
            return Game(key=key, display=spike3_display(key, path),
                        manufacturer_key="stern", era="spike3",
                        notes="Spike 3 %s" % noun,
                        supported=info.get("supported", True),
                        unsupported_reason=info.get("reason", ""))
        key = detect_game(path)
        if key is not None:
            return Game(key=key, display=display_for_key(key, path),
                        manufacturer_key="stern", era="spike2",
                        notes="Spike 2 %s" % noun)
        key = detect_spike1_game(path)
        if key is not None:
            return Game(key=key, display=spike1_display_for_key(key, path),
                        manufacturer_key="stern", era="spike1",
                        notes="Spike 1 %s" % noun)
        return None

    def title_caption(self, path, game):
        # "Led Zeppelin v1.22 LE", not "Led Zeppelin (Spike 2) — Spike 2 card
        # image": the title bar identifies the game; the era pill already says
        # Spike 2 (feedback batch 20).  Version + edition parse straight off
        # Stern's vendor filename — cheap enough for the Tk thread; a renamed
        # card just shows the bare title.
        # DELIBERATELY the filename, unlike info.resolve_version (which reads
        # the card's own update index and outranks the name).  This runs on the
        # Tk thread on every card pick, and the index costs an ext4 mount plus
        # a directory walk — seconds on a multi-GB card, which is why the Info
        # window probes on a worker with a spinner.  So a relabelled card can
        # show one version here and the true one in Image Info; Image Info is
        # the place that reports it as a fact, and it names the source it used.
        disp = re.sub(r"\s*\((?:Spike [12]|Whitestar[^)]*)\)$", "",
                      game.display)
        # parity: dispatch, each era has its own way of naming the game version
        if game.era == "spike2":
            from .info import version_from_filename
            version, edition = version_from_filename(path)
            if version:
                disp += " v%s" % version
            if edition:
                disp += " %s" % edition
        # parity: dispatch, each era has its own way of naming the game version
        elif game.era == "spike1":
            # Spike 1 updates are named "<TITLE>_<EDITION>-<V>_<vv>[_p].iso"
            # (GOT_LE-1_37.iso -> v1.37 LE); a renamed card shows bare title.
            m = re.match(r"(.+?)-(\d+(?:_\d+)+)", os.path.basename(path))
            if m:
                disp += " v%s" % m.group(2).replace("_", ".")
                em = re.search(r"_(le|pro|se)$", m.group(1).lower())
                if em:
                    disp += " %s" % em.group(1).upper()
        # parity: dispatch, each era has its own way of naming the game version
        elif game.era == "sam" and ", " in game.notes:
            # notes = "SAM 2014, Mustang Limited Edition (V1.45)": the
            # version PinMAME matched names the game fully on its own.
            disp = game.notes.split(", ", 1)[1]
            if not disp.startswith(game.display):
                disp = "%s (%s)" % (game.display, disp)
        # parity: dispatch, each era has its own way of naming the game version
        elif game.era == "whitestar" and game.notes:
            disp += " (%s)" % game.notes
        return disp

    def source_note(self, path):
        # PAD-122: a multi-boot card carries several games and the app edits
        # exactly one of them (see .multiimage).  Said before the Extract or
        # the Build starts, because the alternative is what the tester who
        # asked for it did — mod a multi-boot card for a while and work out
        # from the result that only one image had changed.  Spike 2 cards
        # only; a Whitestar zip or a Spike 1 card has nothing to count.  A raw
        # device skips that gate — detect_game routes on the FILENAME, which
        # \\.\PHYSICALDRIVE2 does not have, and reading the card in a reader
        # is the likeliest way to meet a multi-boot card in the first place.
        from ...core.rawdevice import is_device_path
        if not is_device_path(path) and (
                _rom_file(path) or detect_game(path) is None):
            return ""
        from .multiimage import note_for_path
        try:
            return note_for_path(path)
        except Exception:
            return ""                     # never block a run on the probe

    def open_for_card_logs(self, source, keyfile=None):
        """A Spike 3 card's partitions open with the user's key (PAD-2734)."""
        from .explorer import CardImage
        return CardImage(source, logical=True, keyfile=keyfile)

    def card_logs_keyfile(self, project=""):
        from ...webui.spike3_key import find_keyfile
        return find_keyfile(project=project or None)

    def identify_card(self, path):
        """Which game the card in the reader is — "Godzilla Pro", or a
        multi-boot card's first game and how many others it carries.

        Reads the card's own game folder (:func:`multiimage.card_images`), a
        handful of directory reads with nothing copied: the answer to "i have
        several SD Cards on my desk and like to simply check, what game it
        belongs to" (PAD-191).  A Spike 1 card's game folder is on a logical
        partition, so it has a reader of its own (:func:`.spike1.card_name`).
        """
        from .multiimage import card_images, pretty
        # parity: dispatch, each era has its own card folder reader
        if _spike3.is_spike3_card(path):
            # PAD-1998: its game folders are on the encrypted games volume
            from . import spike3_card
            return spike3_card.identify(path)
        # before the Spike 2 reader, which finds a Spike 1 card's folder too
        if detect_spike1_game(path) is not None:
            from . import spike1
            return spike1.card_name(path) or "Stern Spike 1 card"
        try:
            images = card_images(path)
        except Exception:
            images = []
        if not images:
            return ""
        name = pretty(images[0])
        if len(images) > 1:
            return "%s  (multi-boot card, %d games)" % (name, len(images))
        return name

    def image_info(self, path, assets_dir=None, partial=None):
        # Only the Spike 2 card probe — a Whitestar MAME zip or Spike 1 card
        # gets just the generic File/Detection sections (the Spike 2 probe
        # knows a Spike 2 card's layout only, and a Spike 1 card keeps its
        # game on a logical partition: PAD-2385).  Route on the
        # file, not the era pill, so the Info tab matches whatever image is
        # actually selected.
        if _rom_file(path):
            return _sam_info(path)
        if detect_spike1_game(path) is not None:
            return []
        from .info import card_info
        return card_info(path, partial=partial)

    def card_version(self, path):
        """``(version, exact)`` — the build a card image really is, read
        from its own update index (see info.card_version_probe).  Opens the
        image: call off the UI thread."""
        if _rom_file(path):
            return None, False
        from .info import card_version_probe
        return card_version_probe(path)

    def stock_check(self, path, deep=False):
        """Is the card image at *path* the card Stern released, or one built
        from it?  :func:`stock_prints.check_card`'s verdict dict, or
        ``None`` for a card that has no official record to check against
        (Spike 1, Whitestar).  *deep* hashes every file's bytes (minutes on
        a spinning disk).  Opens the image: call off the UI thread."""
        if _rom_file(path) or detect_spike1_game(path) is not None:
            return None
        from .stock_prints import check_card
        got = check_card(path, deep=deep)
        if got.get("print"):
            # the walk took the card's fingerprint too: projects find their
            # cards by it (PAD-427)
            _lineage.remember_print(path, {
                "print": got["print"], "sidx": got["sidx"],
                "label": got["label"], "board": got["board"],
                "official": got["status"] == "official"})
        return got

    def project_stock(self, assets_dir):
        """``{"status", "label", "text"}``: was the project at *assets_dir*
        extracted from an official Stern card (see
        :func:`stock_prints.check_project`)?  ``None`` when there is
        nothing to go on."""
        from .stock_prints import check_project
        got = check_project(assets_dir)
        return got if got["status"] != "unknown" else None

    def compare_images(self, path_a, path_b, assets_a=None, assets_b=None):
        # Spike 2 cards only — a Whitestar MAME zip has no manifest/firmware
        # to diff, and the Spike 1 comparer isn't built yet, so refuse with a
        # plain explanation instead of a stack.
        if _rom_file(path_a) or _rom_file(path_b):
            return [("Error", [("Compare", "ROM zips and SAM game files "
                                "can't be compared — pick two Spike 2 card "
                                "images.")])]
        if (detect_spike1_game(path_a) is not None
                or detect_spike1_game(path_b) is not None):
            return [("Error", [("Compare", "Spike 1 cards can't be compared "
                                "yet — pick two Spike 2 card images.")])]
        from .compare import compare_cards
        return compare_cards(path_a, path_b, assets_a, assets_b)

    def mode_news(self, raw, project=None, progress=None, cancel=None):
        """Can the project's modes run on the game program of card *raw*?
        One sentence for the Mod Pack tab's What's new (PAD-1388).  A build
        PAD has no port for is worked out here (a few minutes the first time,
        kept after), the same port a Write or Try it would use."""
        from . import port_derive, title_reader
        from .mode_project import list_modes, title_label
        n = 0
        if project:
            try:
                n = len(list_modes(project)[0])
            except Exception:                        # noqa: BLE001
                n = 0
        yours = ("this project's %d mode%s" % (n, "" if n == 1 else "s")
                 if n else "modes")
        from .mode_project import card_arch
        # parity: dispatch, each era has its own mode reader (a64 Spike 3 vs armv7 others)
        if card_arch(raw) == "a64":
            return self._spike3_mode_news(raw, yours)
        try:
            game, version, elf = title_reader.game_program(raw)
        except Exception as e:                       # noqa: BLE001
            return "the game program could not be read (%s)" % e
        label = title_label(game, version)
        pr = port_derive.ensure_port(elf, game, version, progress=progress,
                                     cancel=cancel)
        if not pr.path:
            lacks = ", ".join(pr.missing) or "the game's own hooks"
            return ("%s can't run on %s yet: the app could not place %s in its "
                    "game program." % (yours[0].upper() + yours[1:], label,
                                       lacks))
        if pr.origin == "shipped":
            return "%s run on %s." % (yours[0].upper() + yours[1:], label)
        if port_derive.ran_live(pr.path):
            return ("%s run on %s (worked out on this PC and tried in the "
                    "emulator)." % (yours[0].upper() + yours[1:], label))
        return ("%s can run on %s: the app worked out its new game program on "
                "this PC. Press Try it once on the Modes tab before a Write, "
                "so they have run in the emulator before they go on a card."
                % (yours[0].upper() + yours[1:], label))

    @staticmethod
    def _spike3_mode_news(raw, yours):
        """:meth:`mode_news` for a Spike 3 card (PAD-1586): its game program
        is the 64-bit ARM one, so the answer is whether a Spike 3 port is
        there for its build (ports/spike3, or one worked out on this PC);
        the card's title and version come from its own index, read through
        the card's encryption."""
        from .mode_project import (probe_card_title, profile_for_card,
                                   title_label)
        game, version = probe_card_title(raw)
        if not game:
            return ("the card's game could not be read (is its Spike 3 key "
                    "on this PC?)")
        label = title_label(game, version)
        Yours = yours[0].upper() + yours[1:]
        if profile_for_card(game, version, arch="a64") is None:
            return ("%s can't run on %s yet: the app has no port for that "
                    "Spike 3 build." % (Yours, label))
        return "%s run on %s." % (Yours, label)

    def compare_folders(self, dir_a, dir_b, progress=None, cancel=None):
        # The decoded sounds pair by slot and past the codec's lead-in, the
        # same diff the card report runs on two extracts (PAD-442).
        from ...core.folder_compare import compare_folders
        from .compare import folder_sound_rows, owns_sound
        return compare_folders(
            dir_a, dir_b, special=("Sounds", owns_sound, folder_sound_rows),
            progress=progress, cancel=cancel)

    def video_variants_offer(self, assets_dir, rels):
        # PAD-446: the in-game video banks' clips, on a build whose port gives
        # the runtime a way to hook the game's ask (PAD-723: clip_variants.hook_route)
        from .clip_variants import MAX_EXTRA, offer
        why, slots = offer(assets_dir, rels, probe=True)
        return {"why": why, "slots": slots, "max": MAX_EXTRA}

    def build_warnings(self, assets_dir):
        # PAD-2206: music-mode and audio-profile files the unticked Service menu rows leave off the card
        from .sound_modes import left_off_notes
        out = []
        try:
            out += left_off_notes(assets_dir)
        except Exception:                               # noqa: BLE001 - the note just isn't shown
            pass
        if self.audio_unused(assets_dir):               # PAD-2685: a sound left out that a mode plays
            from .unused_sounds import conflict_notes
            try:
                out += conflict_notes(assets_dir)
            except Exception:                           # noqa: BLE001 - as above
                pass
        return out

    def sound_modes_offer(self, assets_dir, rels):
        # parity: Whitestar has no music modes, attract sounds or jukebox: its game program is not changed
        if self._era == "whitestar":
            return None
        # PAD-494: the sound bank's sounds, on a title the music modes were
        # proven on (sound_modes.PROVEN)
        from .sound_modes import MAX_MODES, offer, offer_attract, offer_shots, offer_turns
        why, slots = offer(assets_dir, rels, probe=True)
        # PAD-565: and which can play files in turn (no menu setting, so more titles)
        twhy, tslots = offer_turns(assets_dir, rels, probe=True)
        # PAD-641: and whether the flipper buttons can play sounds in attract
        out = {"why": why, "slots": slots, "max": MAX_MODES,
               "turns_why": twhy, "turn_slots": tslots,
               "attract_why": offer_attract(assets_dir, probe=True),
               # PAD-945: and whether the game's modes can play sounds on shots
               "shots_why": offer_shots(assets_dir, probe=True)}
        # PAD-685: a jukebox for the song modes, on a title that has them (no key elsewhere)
        from .jukebox import offer as jukebox_offer, pool_rows as jukebox_pools, slot_pools
        jw = jukebox_offer(assets_dir, probe=True)
        if jw is not None:
            out["jukebox_why"] = jw
            out["jukebox_pools"] = jukebox_pools(assets_dir, probe=True)   # PAD-1007
            # PAD-1106: the slots whose music the jukebox plays in place of (the pane plays a song for them)
            out["jukebox_slots"] = slot_pools(assets_dir, rels, probe=True) if not jw else {}
        return out

    def sound_request_uses(self, assets_dir, rels):
        # PAD-635: Extract's sound_requests.tsv, for the decoded idx sounds;
        # a music bank's song (no idx) is left out, not called unplayed
        from .clip_sounds import _IDX_RE, sound_uses
        uses = sound_uses(assets_dir)
        if uses is None:
            return None
        out = {}
        for rel in rels:
            d, _s, name = rel.rpartition("/")
            m = _IDX_RE.search(name) if d == "audio" else None
            if m:
                out[rel] = list(uses.get(int(m.group(1)), ()))
        return out

    def sound_request_why(self, assets_dir):
        from .clip_sounds import sound_uses_why
        return sound_uses_why(assets_dir)

    def asset_modes(self, assets_dir, rels, cancel=None):
        # PAD-2288: which mode plays each clip and sound, off the card's game program
        if not self.capabilities.modes:
            return None
        from .retheme_modes import read
        return read(assets_dir, rels, cancel=cancel)

    def stock_clips(self, assets_dir, card, rels, out_dir, cancel=None):
        # PAD-2342: the original halves of a share reel, off the official card
        if self._era not in ("spike2", "spike3"):  # parity: Spike 1 and older have no release table to check a clip against
            return {}
        from .stock_clips import stock_clips
        return stock_clips(assets_dir, card, rels, out_dir, cancel=cancel)

    def find_stock_card(self, assets_dir, folders):
        if self._era not in ("spike2", "spike3"):  # parity: Spike 1 and older have no release table to check a clip against
            return None
        from .stock_clips import find_stock_card
        return find_stock_card(assets_dir, folders)

    def mode_name(self, mode):
        from .clip_modes import mode_label
        return mode_label(mode)

    def sound_variant_counts(self, assets_dir, rels):
        # PAD-637: Extract's sound_variants.json - the decoded sounds whose
        # file is several variants of one sound, one after another
        from .clip_sounds import _IDX_RE, sound_variants
        got = sound_variants(assets_dir)
        out = {}
        for rel in rels:
            d, _s, name = rel.rpartition("/")
            m = _IDX_RE.search(name) if d == "audio" and got else None
            if m and int(m.group(1)) in got:
                out[rel] = got[int(m.group(1))]
        return out

    def sound_song_parts(self, assets_dir, rels):
        # PAD-1542: Extract's sound_requests.tsv - the songs the game plays in
        # parts, and the pieces a replacement of a song's music leaves out.  The
        # list is drawn before its lengths are read, so the few records a
        # request plays in turn have their headers read here.
        import wave
        from .clip_sounds import _IDX_RE, song_pieces
        rel_of, secs = {}, {}
        for rel in rels:
            d, _s, name = rel.rpartition("/")
            m = _IDX_RE.search(name) if d == "audio" else None
            if m:
                rel_of.setdefault(int(m.group(1)), rel)

        def length(i):
            rel = rel_of.get(i)
            if rel is None:
                return 0.0
            try:
                with wave.open(os.path.join(assets_dir, rel), "rb") as w:
                    secs[rel] = w.getnframes() / float(w.getframerate() or 1)
            except Exception:                           # noqa: BLE001
                secs[rel] = 0.0
            return secs[rel]
        got = song_pieces(assets_dir, length)
        out = {}
        for i, v in got.items():
            if i in rel_of:
                out[rel_of[i]] = {k: [(rel_of[j], secs.get(rel_of[j], 0.0)) for j in v[k]
                                      if j in rel_of] for k in ("pieces", "kept", "music")}
        return out

    def video_quality(self, path, log=None, progress=None, cancel=None):
        # Spike 2 and Spike 3 cards — the clips are ftyp assets on an ext4
        # games partition, which neither a Whitestar ROM zip nor a Spike 1
        # card has.
        if _rom_file(path):
            return []
        if detect_spike1_game(path) is not None:
            return []
        from .engine import card_video_quality
        return card_video_quality(path, log, progress, cancel)

    def find_video_sources(self, card, stock, assets_dir, roots,
                           cache_dir=None, log=None, progress=None,
                           cancel=None):
        for path in (card, stock):
            if _rom_file(path) or detect_spike1_game(path) is not None:
                raise ValueError("Pick Spike 2 or Spike 3 card images: %s isn't one."
                                 % os.path.basename(path))
        from .source_find import find_video_sources
        return find_video_sources(card, stock, assets_dir, roots,
                                  cache_dir=cache_dir, log=log,
                                  progress=progress, cancel=cancel)

    def extract_report_file(self, image_path, ref, out_dir):
        from .compare import extract_ref
        return extract_ref(image_path, ref, out_dir)

    def make_extract_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb,
                              extract_categories=None, duration_names=False):
        # parity: dispatch, each era has its own extract pipeline
        if self._era == "sam":
            return SamExtractPipeline(
                input_path, output_dir, log_cb, phase_cb, progress_cb,
                done_cb, duration_names=duration_names)
        # parity: dispatch, each era has its own extract pipeline
        if self._era == "whitestar":
            return _wssounds.ExtractPipeline(
                input_path, output_dir, log_cb, phase_cb, progress_cb,
                done_cb, detect=_whitestar_name)
        # parity: dispatch, each era has its own extract pipeline
        if self._era == "spike1":
            return Spike1ExtractPipeline(
                input_path, output_dir, log_cb, phase_cb, progress_cb,
                done_cb, extract_categories=extract_categories,
                duration_names=duration_names)
        # parity: dispatch, each era has its own extract pipeline
        if self._era == "spike3":
            # A .spk package vs a secure SD-card image take different front
            # ends (reconstruct+SPKS vs LUKS partition), same asset backend.
            if _spike3_spk.is_spk_input(input_path):
                return Spike3SpkExtractPipeline(
                    input_path, output_dir, log_cb, phase_cb, progress_cb,
                    done_cb, extract_categories=extract_categories,
                    duration_names=duration_names)
            return Spike3ExtractPipeline(
                input_path, output_dir, log_cb, phase_cb, progress_cb,
                done_cb, extract_categories=extract_categories,
                duration_names=duration_names)
        # parity: dispatch, each era has its own extract pipeline
        if _spike2_spk.is_spike2_spk(input_path):
            # Stern's own download: read as the card would be (PAD-1641)
            return Spike2SpkExtractPipeline(
                input_path, output_dir, log_cb, phase_cb, progress_cb,
                done_cb, extract_categories=extract_categories,
                duration_names=duration_names)
        return SternExtractPipeline(
            input_path, output_dir, log_cb, phase_cb, progress_cb, done_cb,
            extract_categories=extract_categories,
            duration_names=duration_names)

    def make_capture_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb,
                              **kwargs):
        # Whitestar / SAM era: libpinmame attract-mode DMD capture (same as
        # the Data East / Sega entries).
        # parity: only SAM and Whitestar are ROM machines the capture can run
        if self._era == "sam":
            cap_kwargs = dict(
                duration_seconds=kwargs.get("duration_seconds", 180.0),
                frame_cb=kwargs.get("frame_cb"), capture_ready_cb=None)
            # Basic ticked too: the sounds first, into the same folder
            if kwargs.get("also_run_static"):
                return SamExtractPlusCapturePipeline(
                    input_path, output_dir, log_cb, phase_cb, progress_cb,
                    done_cb, **cap_kwargs)
            return _wscapture.SamCapturePipeline(
                input_path, output_dir, log_cb, phase_cb, progress_cb,
                done_cb, **cap_kwargs)

        def capture(*args):
            return _wscapture.CapturePipeline(
                *args, game_db=_WHITESTAR_DB,
                duration_seconds=kwargs.get("duration_seconds", 180.0),
                frame_cb=kwargs.get("frame_cb"), capture_ready_cb=None)
        if kwargs.get("also_run_static"):
            return _wssounds.ExtractPlusCapturePipeline(
                input_path, output_dir, log_cb, phase_cb, progress_cb,
                done_cb, detect=_whitestar_name, make_capture=capture)
        return capture(input_path, output_dir, log_cb, phase_cb, progress_cb,
                       done_cb)

    def make_write_pipeline(self, original_path, assets_dir, output_path,
                            log_cb, phase_cb, progress_cb, done_cb,
                            update=None, update_from=None):
        # parity: dispatch, each era has its own write pipeline
        if self._era == "sam":
            return SamWritePipeline(
                original_path, assets_dir, output_path,
                log_cb, phase_cb, progress_cb, done_cb)
        # parity: dispatch, each era has its own write pipeline
        if self._era == "whitestar":
            return _wssounds.WritePipeline(
                original_path, assets_dir, output_path, log_cb, phase_cb,
                progress_cb, done_cb, detect=_whitestar_name,
                cpu_chip=whitestar_score_feed.for_write(assets_dir))
        # parity: dispatch, each era has its own write pipeline
        if self._era == "spike1":
            return Spike1WritePipeline(
                original_path, assets_dir, output_path,
                log_cb, phase_cb, progress_cb, done_cb)
        # parity: dispatch, each era has its own write pipeline
        if self._era == "spike3":
            from .spike3_write import Spike3WritePipeline
            return Spike3WritePipeline(
                original_path, assets_dir, output_path,
                log_cb, phase_cb, progress_cb, done_cb)
        return SternWritePipeline(
            original_path, assets_dir, output_path,
            log_cb, phase_cb, progress_cb, done_cb, update=update,
            update_from=update_from)

    # A Spike 2 build leaves a record beside its output of what it put on the
    # card, and the next build of the same project onto the same file can
    # patch only what changed since (engine.write_image).  The Build button
    # asks these two before its overwrite prompt.
    def supports_build_update(self):
        return self._era == "spike2"  # parity: the card copy is all an update saves: 18 s of a 40 s Spike 3 build

    def build_update_reason(self, original_path, assets_dir, output_path):
        # parity: the card copy is all an update saves: 18 s of a 40 s Spike 3 build
        if self._era != "spike2":
            return super().build_update_reason(original_path, assets_dir,
                                               output_path)
        from . import pipeline as _pipeline
        if _pipeline.engine is None:
            return "the Spike 2 engine is unavailable"
        why = _pipeline.engine.build_update_reason(
            _pipeline.engine.read_build_manifest(output_path),
            original_path, output_path, assets_dir)
        # the SD card size reasons, in the words the Write tab's control uses
        return (_pipeline.card_class_words(why)
                if why and "SD card" in why else why)

    def write_preflight(self, original_path, assets_dir=None,
                        output_path=None, update=None, prereqs=None):
        """The SD card size the build is asked for (card_size.py,
        PAD_STERN_CARD_SIZE): an original that can't grow to it (a multi-boot
        or hand-edited card), or a computer that can't grow one (no resize2fs
        or loop devices in its Linux, macOS), refuses the build here, before
        a replacement is staged.  engine.write_image checks it again; this is
        the check made in time.  The original's own size checks nothing.

        Then PAD-176's room on the games partition, given *assets_dir*: a
        build whose assigned videos can't fit even at the fewest bytes each
        can take on the card (:meth:`_video_floor`) is refused now, in the
        pre-flight's own words, rather than after the hour the staging's
        re-encodes can take.  Only when this computer is known to copy whole
        files (:meth:`_copies_whole_known`), and never on a port
        (card_size.size_fixed), which builds each card at its own size."""
        if self._era == "spike3":  # parity: dispatch, its encrypted card has its own room check
            return self._spike3_preflight(original_path, assets_dir)
        if self._era == "spike1":  # parity: dispatch, its sounds go in one file and its partitions never grow
            return self._spike1_preflight(original_path, assets_dir, prereqs)
        # parity: SAM and Whitestar are ROM machines: a build is one file, with no card partition to run out of
        if self._era != "spike2":
            return None
        why = _spike2_spk.not_a_card_words(original_path)     # PAD-1644
        if why:
            return why
        from . import card_size as _cs
        from .pipeline import card_class_words
        want = _cs.requested()
        grow_to = None
        if want:
            try:
                grow_to = _cs.preflight(original_path, want)
            except _cs.CardSizeError as e:
                return card_class_words(str(e))
            except OSError:
                return None  # an unreadable original: the build says so itself
        if not assets_dir or _cs.size_fixed():
            return None
        # a grow's tools check has just proved the loop devices a copy needs
        if not (grow_to or self._copies_whole_known(prereqs)):
            return None
        try:
            from .pipeline import engine
            clips, maybe, uncounted = self._video_floor(assets_dir, engine)
            if not clips and not maybe:
                return None
            # a build that may update the one at the output is measured there
            # first, as write_image measures it (_SpaceBudget.updating)
            refuse = engine.space_floor(
                original_path, grow_to, output_path,
                updating=bool(output_path and update is not False
                              and engine.read_build_manifest(output_path)))
            # with every unsettled clip at its full size it fits: no probe
            try:
                refuse(clips + [(f, rel, src_n)
                                for f, rel, _s, _y, src_n in maybe])
                return None
            except _cs.WontFit:
                pass
            # a clip set to go on as it is but too big for its slot is
            # converted all the same, to a size nobody knows yet (PAD-2421)
            known, clips = clips, self._without_oversized(assets_dir, clips)
            uncounted += len(known) - len(clips)
            settled = self._settle_floor(maybe)
            # a clip counted short of the file that goes on makes the need
            # a floor: the refusal says so, and names no size as enough
            refuse(clips + settled,
                   uncounted=uncounted + len(maybe) - len(settled))
        except _cs.WontFit as e:
            # the sentence, carrying the refusal: the app offers the SD card
            # size that fits (card_size.bigger_card_offer)
            return _cs.RefusalText(card_class_words(str(e)), e)
        except Exception:  # noqa: BLE001 - the build's own pre-flight decides
            return None
        return None

    def refuses_other_game(self, original_path, assets_dir):
        # parity: another game's card is asked about on the others, Spike 1's numbered sounds would land wrong
        if self._era != "spike1":
            return False
        from . import spike1_room
        return spike1_room.is_other_game(original_path, assets_dir)

    def _spike1_preflight(self, original_path, assets_dir, prereqs=None):
        """PAD-2515: a card with no Spike 1 game on it, another game than the project's, or one the
        project's longer sounds and modes don't fit. ``None`` when it may go on, and when it can't be told.
        The build checks the converted sounds again before it copies the card (spike1._check_card)."""
        from . import spike1_room as room, spike1_video_modes
        from .pipeline import _not_a_card
        try:
            sounds, unmeasured = room.assigned_sounds(assets_dir) if assets_dir else ([], 0)
            try:
                modes = bool(assets_dir and spike1_video_modes.plan(original_path, assets_dir))
            except spike1_video_modes.Spike1VideoModeError:
                modes = False               # the build says why
            why = room.check(original_path, assets_dir, sounds, modes, at_least=bool(unmeasured))
            if not why:
                return None
            if not room.too_big(why):
                return _not_a_card(original_path, why)
            if self._copies_whole_known(prereqs) is False or not room.can_grow():
                return None                 # nothing goes on longer here: the build cuts the sounds
            return why
        except Exception:  # noqa: BLE001 - the build's own check decides
            return None

    def _spike3_preflight(self, original_path, assets_dir):
        """PAD-2509: the bigger SD card the build is asked for, when this card or this computer
        can't do it. Then PAD-2380: the assigned videos, at the fewest bytes each can take, against the room
        on a Spike 3 card's games partition. ``None`` when they fit, and when it can't be
        told (no key for this card: the build says that itself). The build measures every
        file it writes before it copies the card (spike3_write._check_room)."""
        from . import spike3_card_size as _s3cs
        try:
            _s3cs.preflight(original_path, None)
        except _s3cs.CardSizeError as e:
            return str(e)
        except OSError:
            return None  # an unreadable original: the build says so itself
        if not assets_dir:
            return None
        try:
            from . import spike3_card, spike3_room
            from .ext4 import Ext4Reader
            from .pipeline import engine
            clips, maybe, uncounted = self._video_floor(assets_dir, engine)
            if not clips and not maybe:
                return None
            vol = spike3_card.open_games(original_path)
            try:
                reader = Ext4Reader(vol, 0, vol.size)
                sure = [(rel, n) for _f, rel, n in clips]
                # with every unsettled clip at its full size it fits: no probe
                if not spike3_room.check(
                        reader, sure + [(rel, n) for _f, rel, _s, _y, n in maybe],
                        original=original_path):
                    return None
                settled = self._settle_floor(maybe)
                return spike3_room.check(
                    reader, sure + [(rel, n) for _f, rel, n in settled],
                    at_least=bool(uncounted or len(maybe) > len(settled)),
                    original=original_path) or None
            finally:
                vol.close()
        except Exception:  # noqa: BLE001 - the build's own check decides
            return None

    @staticmethod
    def _copies_whole_known(prereqs):
        """Whether this computer copies files onto the card whole, from what
        is known without starting WSL: the prerequisite strip's answers
        (*prereqs*, ``{name: ok}`` for the checks that have finished) for
        the ext4 driver's own rows, as engine._SpaceCheck._copies_whole would
        ask them; macOS asks its e2fsprogs, a lookup on disk.  ``None`` when
        it isn't known (a check still running, native Linux, which declares
        no row)."""
        if sys.platform == "darwin":
            from ...core import ext4_grow
            try:
                return bool(ext4_grow.available()[0])
            except Exception:  # noqa: BLE001 - unknown
                return None
        names = [p.name for p in _EXT4_GROW_PREREQS]
        got = [(prereqs or {}).get(n) for n in names]
        if not names or any(g is None for g in got):
            return None
        return all(got)

    @staticmethod
    def _video_floor(assets_dir, engine):
        """The assigned videos (the project's .staged_changes.json "video"
        map, as engine._SpaceCheck.add_videos reads it) before they are
        staged: ``(clips, maybe, uncounted)``.  *clips* are ``(fname,
        card_rel, bytes)`` for the ones whose size on the card is already
        known: "use my files as-is" copies the file through, so it goes on
        at its own size, and one the Video tab has converted since it was
        last assigned (newer than the file and the assignment, over a slot
        already staged) goes on as that copy or as the user's file, so it
        counts the smaller.  *maybe* are ``(fname, card_rel, file, slot's
        own clip, bytes)`` for an MP4/QuickTime file with nothing converted
        yet: it counts at its own size only once :meth:`_settle_floor` has
        found it goes on as it is.  A file of any other kind is always
        converted, to a size nobody knows yet, and counts nothing; so does a
        file "as-is" can't copy (video_slots.asis_conflict), which the
        staging refuses.  *uncounted* is how many clips count short of the file
        that may go on: the ones counted at nothing that the build converts,
        and the converted ones whose two sizes differ."""
        from ...core import staged_changes as _sc
        from ...core import staged_originals as _so
        from ...core import video as _video
        from ...core import video_slots as _vs
        saved = _sc.load(assets_dir)
        assigned = saved.get("video") or {}
        vid = os.path.join(assets_dir, "video")
        cards = {}
        try:
            with open(os.path.join(vid, engine._VIDEO_MANIFEST), "r",
                      encoding="utf-8") as f:
                for line in f:
                    cols = line.rstrip("\r\n").split("\t")
                    if len(cols) >= 2 and not cols[0].startswith("#"):
                        cards[cols[0]] = cols[1].lstrip("/")
        except OSError:
            return [], [], 0
        try:
            said = os.path.getmtime(os.path.join(assets_dir, _sc.SIDE_CAR))
        except OSError:
            said = None
        asis = saved.get("video_asis_slots") or {}
        clips, maybe, uncounted, copied = [], [], 0, []
        for rel, src in assigned.items():
            fname = rel[len("video/"):] if rel.startswith("video/") else None
            staged = os.path.join(vid, fname or "")
            if (not fname or fname not in cards or not isinstance(src, str)
                    or not os.path.isfile(src) or not os.path.isfile(staged)):
                continue
            n = os.path.getsize(src)
            same_ext = (os.path.splitext(src)[1].lower()
                        == os.path.splitext(fname)[1].lower()
                        and _video.backend_for(staged) is None)
            # "use my files as-is", this clip's or the tab's; unknown = either
            noconv = asis.get(rel, saved.get("video_no_conversion"))
            if noconv:
                copied.append((fname, n, _vs.VideoSlot(
                    rel_path=rel, abs_path=staged, info=None, size=0,
                    stock_path=_so.snapshot_path(assets_dir, rel) or "",
                    ext=os.path.splitext(fname)[1].lower()), src))
                continue
            if _video.isobmff_brand(src) is None:
                uncounted += 1
                continue                # always converted: size unknown
            pristine = _so.snapshot_path(assets_dir, rel)
            conv = None
            if pristine and said is not None:
                t = os.path.getmtime(staged)
                if t >= os.path.getmtime(src) and t >= said:
                    conv = os.path.getsize(staged)
            if noconv is None and not same_ext:
                uncounted += 1          # as it is or converted: not known
                continue
            if conv is not None:
                clips.append((fname, cards[fname], min(n, conv)))
                uncounted += n != conv
            else:
                maybe.append((fname, cards[fname], src, pristine or staged, n))
        for (fname, n, _slot, _src), why in zip(
                copied, _vs.asis_conflicts(c[2:] for c in copied)):
            if why is None:
                clips.append((fname, cards[fname], n))
        return clips, maybe, uncounted

    def _without_oversized(self, assets_dir, clips):
        """The *clips* of :meth:`_video_floor` less the ones "use my files
        as-is" doesn't copy, being bigger than their slot
        (video_sizes.oversized_asis, as the staging asks it)."""
        from concurrent.futures import ThreadPoolExecutor
        from ...core import staged_changes as _sc
        from ...core import video as _video
        from ...core import video_sizes as _vz
        from ...core import video_slots as _vs
        saved = _sc.load(assets_dir)
        picks = {rel: src for rel, src in (saved.get("video") or {}).items()
                 if rel in {"video/" + c[0] for c in clips}}
        slots = {rel: _vs.VideoSlot(
            rel_path=rel, abs_path=os.path.join(assets_dir, *rel.split("/")),
            info=None, size=0, stock_path="",
            ext=os.path.splitext(rel)[1].lower()) for rel in picks}
        if self.VIDEO_BIGGER_RISK:
            # the slot's own size, where no build has kept its first clip
            def look(slot):
                slot.info = _video.detect_video_info(slot.abs_path)
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(look, slots.values()))
        big = set(_vz.oversized_asis(
            self, assets_dir, slots, picks, saved.get("video_asis_slots"),
            bool(saved.get("video_no_conversion")), saved=saved))
        return [c for c in clips if "video/" + c[0] not in big]

    @staticmethod
    def _settle_floor(maybe):
        """The *maybe* clips of :meth:`_video_floor` that go on the card as
        the user's own file (engine._intact_verdict against the slot's own
        clip, a few probes each, side by side), at that file's size.  One
        that doesn't, or can't be told, counts nothing: its converted copy
        isn't made yet."""
        from concurrent.futures import ThreadPoolExecutor
        from ...core import video as _video
        from ...core.audio import find_ffmpeg
        from .pipeline import engine
        out = []
        if not maybe:
            return out
        ffmpeg = find_ffmpeg()
        with ThreadPoolExecutor(max_workers=min(8, len(maybe))) as pool:
            probes = [(m, pool.submit(engine._intact_verdict, m[2], m[3]))
                      for m in maybe]
            for (fname, rel, src, _slot, n), fut in probes:
                try:
                    ok = fut.result()[0]
                except Exception:  # noqa: BLE001 - not settled: nothing
                    continue
                # without ffmpeg only a file of the slot's own kind is
                # staged at all (it is copied), so another can't go on
                if ok and (ffmpeg or _video.container_kind(src)
                           == _video.named_kind(fname)):
                    out.append((fname, rel, n))
        return out

    def card_era(self, path):
        """PAD-1998: ``"spike3"``, ``"spike2"`` or ``"spike1"`` for the SD card in the
        reader at *path* (the eras that read a card in place), else "".  Picking a drive
        switches the app to it, as picking an image file does."""
        # parity: dispatch, each era has its own card reader
        if _spike3.is_spike3_card(path):
            return "spike3"
        # before the Spike 2 reader, which finds a Spike 1 card's folder too
        if detect_spike1_game(path) is not None:
            return "spike1"
        try:
            from .multiimage import card_images
            if card_images(path):
                return "spike2"
        except Exception:                               # noqa: BLE001
            pass
        return ""

    @property
    def direct_ssd_write(self):
        """Whether the Write tab offers writing in place onto the SD card in the
        reader.  Not on Spike 3 (PAD-1998) or Spike 1 (PAD-2385): their Write
        builds an image to flash."""
        # parity: Spike 3 card is encrypted, and a Spike 1 Write rebuilds whole files and may grow them, so no writing in place
        return self._era not in ("spike3", "spike1")

    def make_direct_ssd_extract_pipeline(
            self, device_path, output_dir,
            log_cb, phase_cb, progress_cb, done_cb,
            partition_override=None, extract_categories=None,
            duration_names=False):
        # parity: dispatch, each era has its own extractor for a card in the reader
        if self._era == "spike3":
            # PAD-1998: the Spike 3 extractor reads the card through RawDeviceFile
            return Spike3ExtractPipeline(
                device_path, output_dir, log_cb, phase_cb, progress_cb,
                done_cb, extract_categories=extract_categories,
                duration_names=duration_names)
        # parity: dispatch, each era has its own extractor for a card in the reader
        if self._era == "spike1":
            return Spike1ExtractPipeline(
                device_path, output_dir, log_cb, phase_cb, progress_cb,
                done_cb, extract_categories=extract_categories,
                duration_names=duration_names)
        return SternDirectSsdExtractPipeline(
            device_path, output_dir, log_cb, phase_cb, progress_cb, done_cb,
            partition_override=partition_override,
            extract_categories=extract_categories,
            duration_names=duration_names)

    def make_direct_ssd_write_pipeline(
            self, device_path, assets_dir,
            log_cb, phase_cb, progress_cb, done_cb,
            partition_override=None):
        # parity: Spike 3 card is encrypted, and a Spike 1 Write rebuilds whole files and may grow them, so no writing in place
        if self._era in ("spike3", "spike1"):
            raise ValueError("A %s card is not written in place: build an "
                             "image, then put it on the card with Build / flash."
                             % {"spike3": "Spike 3",
                                "spike1": "Spike 1"}[self._era])
        return SternDirectSsdWritePipeline(
            device_path, assets_dir, log_cb, phase_cb, progress_cb, done_cb,
            partition_override=partition_override)

    def make_flash_pipeline(self, image_path, device_path,
                            log_cb, phase_cb, progress_cb, done_cb,
                            menu_only=False, verify=True, keep_data=False, network_from=None,
                            full_check=False):
        return SternFlashImagePipeline(
            image_path, device_path, log_cb, phase_cb, progress_cb, done_cb,
            menu_only=menu_only, verify=verify, keep_data=keep_data, full_check=full_check,
            network_from=network_from if self.flash_keep_network else None,
            spike3=self._era == "spike3")  # parity: dispatch, a Spike 3 card gets its network options after the flash

    def make_revert_pipeline(self, source, assets_dir, rels,
                             log_cb, phase_cb, progress_cb, done_cb,
                             is_device=False, partition_override=None):
        """Build the fallback pipeline that re-derives pre-snapshot originals
        from the source card (the GUI calls this only for changed files with no
        ``.orig`` snapshot)."""
        # parity: dispatch, each era has its own revert pipeline
        if self._era == "sam":
            return SamRevertPipeline(
                source, assets_dir, rels, log_cb, phase_cb, progress_cb,
                done_cb)
        # parity: dispatch, each era has its own revert pipeline
        if self._era == "whitestar":
            return _wssounds.RevertPipeline(
                source, assets_dir, rels, log_cb, phase_cb, progress_cb,
                done_cb, detect=_whitestar_name)
        # parity: dispatch, each era has its own revert pipeline
        if self._era == "spike1":
            return Spike1RevertPipeline(
                source, assets_dir, rels, log_cb, phase_cb, progress_cb,
                done_cb, is_device=is_device,
                partition_override=partition_override)
        return SternRevertPipeline(
            source, assets_dir, rels, log_cb, phase_cb, progress_cb, done_cb,
            is_device=is_device, partition_override=partition_override)

    def make_transcribe_pipeline(self, assets_dir,
                                 log_cb, phase_cb, progress_cb, done_cb,
                                 rename_after=False, model_size="tiny.en"):
        return TranscribePipeline(
            assets_dir, log_cb, phase_cb, progress_cb, done_cb,
            rename_after=rename_after, model_size=model_size)

    def make_music_id_pipeline(self, assets_dir,
                               log_cb, phase_cb, progress_cb, done_cb,
                               rename_after=False):
        return MusicIdPipeline(
            assets_dir, log_cb, phase_cb, progress_cb, done_cb,
            rename_after=rename_after)

    def extract_input_help(self):
        # parity: dispatch, each era has its own help text
        if self._era == "whitestar":
            return ("Pick a MAME-format ROM zip for a Whitestar game (named "
                    "by its romset, e.g. `lotr.zip`, `simpprty.zip`).  Basic "
                    "extract turns every sound and song on the sound chips "
                    "into a WAV.  The PinMAME capture runs the game in "
                    "attract mode (libpinmame) and records its DMD "
                    "animations + audio.")
        # parity: dispatch, each era has its own help text
        if self._era == "spike3":
            return ("Select a Stern Spike 3 secure SD-card image (.raw) or a "
                    ".spk package. Extract decrypts the games partition, "
                    "decodes its sounds to per-sound WAVs (audio/), named from "
                    "the game's Sound Test menu where it names them, and "
                    "copies out the videos and pictures. Tick Auto-transcribe "
                    "to name the rest of the voice callouts by their spoken "
                    "text.")
        # parity: dispatch, each era has its own help text
        if self._era == "spike1":
            return ("Select a Stern Spike 1 SD-card image — Stern's update "
                    ".iso files are raw card images and work directly. "
                    "Extract decodes every packed sound in image.bin to a "
                    "per-sound WAV (audio/). Tick Auto-transcribe to rename "
                    "voice callouts by their spoken text.")
        return ("Select a Stern Spike 2 SD-card image (raw .img/.bin), or use "
                "the Direct SD option to read the card itself. Extract decodes "
                "its packed audio to per-sound WAVs (audio/) and copies out the "
                "LCD videos (video/). Tick Auto-transcribe to rename voice "
                "callouts by their spoken text.")
