"""Chicago Gaming Company manufacturer plugin."""

import os
import sys

from ...core.ext4_grow import with_bundled_debugfs
from ...core.registry import (Capabilities, Game, InputSpec, Manufacturer,
                              PartitionImages, Prerequisite)
from .formats import EMMC_PATHS, detect_game
from .games import GAME_DB
from ...core.transcribe import TranscribePipeline
from .pipeline import (DirectExtractPipeline, DirectWritePipeline,
                       ExtractPipeline, FlashImagePipeline, WritePipeline)


_GAMES = tuple(sorted(
    (Game(key=k, display=info["display"], manufacturer_key="cgc")
     for k, info in GAME_DB.items()),
    key=lambda g: g.display.lower(),
))


class CGCManufacturer(Manufacturer):
    key = "cgc"
    display = "Chicago Gaming Company"
    games = _GAMES
    # The machine itself runs from the storage on its board, which can't be pulled
    card_logs_help = ("Saves the system logs on a Chicago Gaming card into one small zip file. They show how the card started "
                      "and installed. A machine that runs from the storage on its board keeps its logs there, not on the "
                      "card: use Save the logs on the Network tab for those. Nothing on the card changes.")
    capabilities = Capabilities(
        card_logs=True,             # PAD-2734
        extract=True, write=True, modpack=True, apply_delta=False, iso=False,
        mod_transfer=True,
        transcribe=True,
        # PAD-2361: Auto-name music.  Pulp Fiction plays shortened cuts of
        # real songs (Jungle Boogie, You Never Can Tell) as pfmusic_sound_nnn.
        music_id=True,
        # PAD-2119: the Video Modes tab; Write builds the project's video modes into the card
        # (plugins/cgc/video_modes.py, PAD-1676).
        video_modes=True,
        # PAD-2382: the Emulate tab (tools/cgc_emu, tools/cgcpf_emu)
        emulate_cgc=True,
        # PAD-2514: the Multi-boot tab, several versions of a remake on one installer card (tools/cgc_emu/mkcgcmulti.py)
        multiboot=True,
        # PAD-2162: custom modes, hosted in the remake's game program and put in by Write
        # PAD-2424: the Default Settings tab, plugins/cgc/settings.py
        settings_editor=True,
        cgc_modes=True,
        # WPC remakes (MM/AFM/MB) ship the original Williams ROM --
        # surfaces a "Decode DMD scenes (experimental)" checkbox that
        # decodes scenes/animations/fonts into output_dir/dmd/.
        # Default OFF; output is extract-only (not written back).
        decode_dmd=True,
        # Replace-Audio tab: WPC remakes (MM/AFM/MB) expose loose .wav;
        # Pulp Fiction exposes the decoded Wwise <bnk>/ WAVs.  Both are
        # plain .wav in the extract — Write's _repack_modified_jps_bnks
        # re-encodes edited bank WAVs back into the .bnk, and loose WAVs
        # write straight back.  Default whole-tree scan is correct (the
        # extract-only dmd/ render holds no audio).
        replace_audio=True,
        # PAD-2158: pictures.  Cactus Canyon's colour LCD art is decoded from
        # cgc.so to display_art/NNNN_*.png, and Write re-encodes an edited
        # one back into cgc.so (cc_art.repack_art); a loose picture in the
        # game partition ships as it is.  Two kinds can't go back, and Write
        # says so when one was edited: an RLE-packed sprite (re-encoding
        # changes its length, which would move every later frame and the
        # offsets the pin program holds), and a picture of another size.
        # The DMD scenes and fonts in dmd/ are decoded from the WPC ROM for
        # viewing only, so image_slot_dirs() leaves them out.  The same
        # pictures at one pixel a dot, in dmd_pictures/, go back into that
        # ROM (wpc_pictures, PAD-2782).
        replace_image=True,
        # PAD-2159: the Text tab.  Medieval Madness, Attack from Mars and
        # Monster Bash show the Williams ROM's own strings, edited in place
        # (wpc_text): a 16-bit pointer with no page byte can't follow a
        # longer line, so none may grow.  Cactus Canyon's lines are in its
        # ARM program, also in place (pin_text), and so are Pulp Fiction's
        # (its service and test screens; its in-play words are pictures).
        replace_text=True,
        translate=True,
        audio_level_offset=True, audio_level_at_staging=True,  # PAD-2124
        # Leveling lands exactly for every sound the games play: the loose
        # WAVs, the .bnk banks and Cactus Canyon's new_audio/ (usb.so, PCM).
        # The one exception is Cactus Canyon's dcs_audio/ streams: the
        # external DCSEncoder is lossy and measured them 2-3 LU under what
        # they were staged at, and nothing corrects that after encoding. It
        # does not matter in play: the remake never opens the sound ROMs
        # (PAD-2095), and Write already warns that those edits go unheard.
        # Flash a built installer .img straight onto the card / USB drive from
        # the GUI -- a dd-style whole-image write, so users don't need a
        # separate imaging tool (Etcher / Rufus / Win32DiskImager).  Same
        # generic core.rawdevice path Stern uses, with a size guard.
        flash_image=True,
        # PAD-2504: Extract from, and Write to, the card in the reader
        direct_ssd=True,
        # PAD-2386: Cactus Canyon is only sold on a card, so the app can save
        # one; and the game sits in an image inside the image (emmc.img),
        # which the Partition Explorer opens as partitions of its own.
        read_card_image=True,
        partition_explorer=True,
    )
    card_image_ext = ".img"         # what detect_game and Extract take
    partition_images = PartitionImages(
        extensions=(".img", ".raw"),
        noun="card image", label="CGC installer and card images",
        field="Card Image", hint="An installer image or a saved card (.img)",
        sub="Browse a Chicago Gaming installer image or a saved Cactus Canyon "
            "card: see the game's files, preview pictures and text, and "
            "extract any file or folder.",
    )

    def version_layout(self, assets_dir):
        """The bank sounds and DMD pictures are only numbered; Cactus Canyon's own sounds and pictures have
        their name behind the number."""
        from ...core.version_pairing import Layout
        return Layout(self.key, numbered=r"data/.*_sound_\d+\.wav$|dcs_audio/|dmd/",
                      counted=r"(new_audio|display_art)/",
                      made_dirs=("new_audio", "display_art", "videos", "dcs_audio", "dmd",
                                 "dmd_pictures"))

    def open_partition_image(self, path):
        from ...core.partition_image import PartitionImage
        return PartitionImage(path, images_inside=EMMC_PATHS)

    def image_slot_dirs(self, assets_dir):
        """The game partition's own folders plus display_art/; never the
        folders Extract decodes for viewing (dmd/, dcs/, videos/...) or the
        project's own (.orig, mods, modes, build), which Write never ships."""
        from ...core.checksums import NON_ASSET_DIRS
        from ...core.staged_originals import ORIG_DIR
        from . import mods as M
        from . import video_modes as VM
        from .pipeline import ART_SUBDIR, _DERIVED_SUBDIRS
        skip = ((set(_DERIVED_SUBDIRS) - {ART_SUBDIR}) | {ORIG_DIR, "build"}
                | set(NON_ASSET_DIRS) | {M.MODS_DIR, VM.MODES_DIR})
        try:
            names = sorted(os.listdir(assets_dir))
        except OSError:
            return None
        roots = [os.path.join(assets_dir, n) for n in names
                 if n not in skip and not n.startswith(".")
                 and os.path.isdir(os.path.join(assets_dir, n))]
        # an empty list would mean "scan everything"; a missing folder
        # lists nothing
        return roots or [os.path.join(assets_dir, ART_SUBDIR)]

    # -- the WPC remakes' display pictures (PAD-2782) -----------------------
    # parity: Cactus Canyon and Pulp Fiction have no Williams ROM to draw from,
    # so for them wpc_pictures.homes() is empty and these say nothing.

    def image_note(self):
        return ("Replacements are scaled to the original picture's size. On "
                "Medieval Madness, Attack from Mars and Monster Bash, "
                "the dot-matrix pictures have 4 shades of one color, and "
                "some of them only 2. A few may "
                "show their two middle shades swapped on the machine. Write "
                "names any of them the game has no room for.")

    def animation_frames(self, assets_dir):
        from ..williams import wpc_images
        from . import wpc_pictures
        return wpc_images.frames_of(wpc_pictures.homes(assets_dir))

    def dot_shades(self):
        return 4

    def dot_shades_of(self, assets_dir, name):
        from ..williams import wpc_images
        from . import wpc_pictures
        return wpc_images.shades_of(wpc_pictures.homes(assets_dir), name)

    def dot_pace(self, assets_dir, name):
        from ..williams import wpc_art
        return wpc_art.PACE, False

    def dot_room(self, assets_dir, rels, pics, others=None):
        from ..williams import wpc_images
        from . import wpc_pictures
        return wpc_images.room_for(wpc_pictures.homes(assets_dir), rels, pics,
                                   others)

    def decoded_image_dirs(self, assets_dir):
        """display_art/ is decoded from cgc.so and left out of the baseline;
        Write finds edited pictures by decoding cgc.so again (cc_art)."""
        from .pipeline import ART_SUBDIR
        return (ART_SUBDIR,)

    input_spec = InputSpec(
        label="CGC installer images",
        extensions=(".img",),
    )
    extract_phases = ("Detect", "Outer image", "Inner image",
                      "Decode game data", "Checksums")
    write_phases = ("Detect", "Stage partitions", "Patch", "Write image")
    direct_ssd_extract_phases = ("Detect", "Find the game", "Copy files",
                                 "Decode game data", "Checksums")
    direct_ssd_write_phases = ("Detect", "Stage partitions", "Patch",
                               "Write card", "Check card")
    direct_ssd_decode_dmd = True
    direct_ssd_default_settings = True
    extract_iso_label = "From card image"
    extract_ssd_label = "From card"
    write_iso_label = "Build card image"
    write_ssd_label = "Write to card"
    write_direct_button = "Write to card"
    flash_phases = ("Check card", "Write image", "Verify card", "Flush")
    flash_skip_verify = True
    flash_full_check = "card"
    transcribe_renames = True
    transcribe_phases = ("Load model", "Transcribe", "Rename", "Write CSV")
    # Flash-dialog wording.  CGC installs from a microSD card or a USB drive
    # (depends on the cabinet), so the noun covers both; the picker still
    # biases toward small removable media.
    direct_medium_noun = "SD card or USB drive"
    direct_target_kind = "sd_card"
    direct_safety_text = (
        "⚠ Power the machine off before taking the card or drive out, and "
        "save an image of the original before you write to it.")
    flash_safety_text = (
        "⚠ This writes the WHOLE drive — pick the right one, it is erased "
        "completely. Power the machine off and keep a backup of the original "
        "card/drive before flashing.")

    def write_output_ext(self):
        # CGC builds a whole installer disk image the user flashes to a card /
        # USB drive; ".img" is the extension their imaging tools expect, so a
        # user-typed build name can never come out extensionless.
        return ".img"

    # "Card diagnostics…" (gui.diagnose_dialog, gated on this attribute):
    # after a failed on-machine install (SHELL ERROR), the installer leaves
    # its copy log (procstat.txt) on the card's ext4 rootfs, which users
    # can't read on Windows.  This reads it back through core.rawdevice --
    # read-only, no WSL.
    def diagnose_card(self, device_path, log=None):
        from .diagnose import diagnose_installer_card
        return diagnose_installer_card(device_path, log=log)

    diagnose_card_help = (
        "Reads the installer's own log off a card after a failed install "
        "(e.g. \"SHELL ERROR\" on the machine) and checks the install "
        "payload is intact. Read-only — the card is not changed.")

    # Duplicate-sound grouping (Replace Audio tab's "Group duplicates" +
    # per-slot "Apply to all copies", both gated on this attribute):
    # Pulp Fiction ships the same recording at multiple bank slots
    # (pfspeechBEEPD mirrors pfspeech; some lines repeat in pfsndui/pfsndfx),
    # so replacing one copy can still leave the stock take audible on the
    # machine.  This decodes every bank slot and groups byte-identical audio.
    def find_duplicate_sounds(self, assets_dir, log=None):
        from .dup_sounds import scan_duplicate_sounds
        return scan_duplicate_sounds(assets_dir, log=log)
    # CGC's nested-disk-image extraction needs ext4 read/write tooling.
    # All work runs in the executor: WSL on Windows, the machine itself on
    # macOS and Linux.  So the rows are "native" - they were "wsl", which is
    # "n/a" on a Mac, so a Mac without e2fsprogs showed nothing missing and
    # then failed the extract with "Missing tool: debugfs ... Install in WSL"
    # (PAD-571).  debugfs is looked for where Homebrew (keg-only), MacPorts
    # and Debian (/sbin, off a user's PATH) keep it, as the executor does,
    # and first in the macOS app itself, which ships its own (PAD-573).
    prerequisites = (
        Prerequisite(name="debugfs", where="native",
                     probe=with_bundled_debugfs(
                         "command -v debugfs || "
                         "test -x /opt/homebrew/opt/e2fsprogs/sbin/debugfs || "
                         "test -x /usr/local/opt/e2fsprogs/sbin/debugfs || "
                         "test -x /opt/local/sbin/debugfs || "
                         "test -x /usr/sbin/debugfs || test -x /sbin/debugfs"),
                     reason="ext4 read/write on installer P3 + emmc.img P2",
                     install_hint=(
                         "brew install e2fsprogs  (macOS)"
                         if sys.platform == "darwin" else
                         "apt-get install e2fsprogs (in WSL)"
                         if sys.platform == "win32" else
                         "sudo apt install e2fsprogs  (Debian/Ubuntu)"),
                     mac_pkg="e2fsprogs"),
        # Every Mac has xxd (/usr/bin/xxd, from vim).
        Prerequisite(name="xxd", where="native",
                     probe="command -v xxd",
                     reason="Reading the inner emmc.img MBR partition table",
                     install_hint=(
                         "apt-get install xxd (in WSL)"
                         if sys.platform == "win32" else
                         "sudo apt install xxd  (Debian/Ubuntu)")),
        # faster-whisper drives the Auto-transcribe checkbox.  Probed
        # via an in-process import so the check reflects the actual
        # Python the app is running on (sys.executable), not whatever
        # `python` happens to be on PATH.  ~75 MB model is downloaded
        # on first transcribe-run and cached in the user's HF cache.
        Prerequisite(name="faster-whisper", where="host",
                     probe="python:faster_whisper",
                     reason="Auto-transcribe samples to callouts.csv",
                     install_hint="pip install faster-whisper"),
        # Needed by the optional "Decode DMD scenes" pass to assemble MP4s:
        # the WPC-remake animation MP4s (MM/AFM/MB) and Cactus Canyon's
        # display-art animation videos.
        Prerequisite(name="ffmpeg", where="host",
                     probe="ffmpeg -version",
                     reason="Assemble decoded DMD / display-art frames into "
                            "MP4 animations (optional)",
                     install_hint=(
                         "winget install Gyan.FFmpeg  (Windows)\n"
                         "brew install ffmpeg          (macOS)\n"
                         "apt-get install ffmpeg       (Linux)")),
    )

    def detect(self, path):
        key = detect_game(path)
        if key is None:
            return None
        info = GAME_DB[key]
        return Game(key=key, display=info["display"],
                    manufacturer_key="cgc")

    def slot_keep_dirs(self, assets_dir):
        # The decoded DCS sounds (dcs_audio/, new_audio/) and the other
        # derived renders are left out of the baseline on purpose, yet
        # Write repacks the sounds: the Replace tabs keep listing them.
        from .pipeline import _DERIVED_SUBDIRS
        return tuple(_DERIVED_SUBDIRS)

    def audio_forces_length_match(self, assets_dir=None):
        # Pulp Fiction stores audio in JPS ``.bnk`` banks, so the Audio tab's
        # "Trim / pad" choice doesn't apply: each replacement keeps its own
        # length (audio_grows) unless "Cut to the original's length" is
        # ticked.  The WPC remakes (MM/AFM/MB) store loose ``.wav`` files the
        # engine plays at whatever length they are, so trimming stays a free
        # choice there.  We tell them apart by the bank files, so this only
        # kicks in once a Pulp Fiction extract is scanned.
        return self._has_banks(assets_dir)

    def audio_grows(self, assets_dir=None):
        # PAD-2161: Write rewrites a bank's sound list (each sound's length
        # and position) so a replacement plays at its own length.  The one
        # buffer whose list entry doesn't read as expected (a RIFF clip in
        # pfsndfx) is fitted instead, and the build log says so.
        return self._has_banks(assets_dir)

    @staticmethod
    def _has_banks(assets_dir):
        if not assets_dir:
            return False
        import glob
        return bool(glob.glob(os.path.join(assets_dir, "data", "*.bnk")))

    def audio_length_note(self):
        return ("Pulp Fiction plays each replacement at its own length, "
                "unless you tick Cut to the original's length. If the card "
                "runs out of room, the longer sounds are cut to their "
                "original length and the build log names each one. "
                "The remakes of Medieval Madness, Attack From Mars and "
                "Monster Bash play loose .wav files at their own length. "
                "Cactus Canyon plays its music, speech and effects at full "
                "length while the card has room: about 20 MB, or around "
                "3.5 minutes of sound in all. Past that, longer sounds are "
                "cut to their original length and the build log names "
                "each one.")

    def decode_dmd_applies(self, input_path):
        # MM/AFM/MB: decode the bundled Williams WPC ROM to PNG scenes + MP4s.
        # Cactus Canyon: render the cgc.so display-art animation sequences to
        # MP4 with the colour dot-matrix shader.  Pulp Fiction has neither, so
        # the checkbox stays hidden for it.
        return detect_game(input_path) in (
            "mm_remake", "afm_remake", "mb_remake", "cactus_canyon")

    def decode_dmd_label_for(self, input_path):
        if detect_game(input_path) == "cactus_canyon":
            return ("Render display-art animations to MP4 "
                    "(DMD shader, experimental, needs ffmpeg)")
        return self.decode_dmd_label

    def make_extract_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb,
                              **kwargs):
        return ExtractPipeline(
            input_path, output_dir,
            log_cb, phase_cb, progress_cb, done_cb,
            decode_dmd=bool(kwargs.get("decode_dmd", False)))

    # PAD-2159: the ROM lines are edited in place, never longer (wpc_text)
    text_can_grow = False
    text_empty_hint = "Extract the game again to read its text."

    def game_words(self, assets_dir):
        from .rom_words import RomWords
        return RomWords()

    def ensure_text_manifest(self, assets_dir, log_cb=None):
        from . import wpc_text
        return wpc_text.ensure_manifest(assets_dir, log_cb)

    def make_write_pipeline(self, original_path, assets_dir, output_path,
                            log_cb, phase_cb, progress_cb, done_cb,
                            update=None, update_from=None):
        return WritePipeline(
            original_path, assets_dir, output_path,
            log_cb, phase_cb, progress_cb, done_cb,
            update=update, update_from=update_from)

    # PAD-2332: a build is the original plus the bytes that changed, so the
    # next one can write just the difference onto it.
    def supports_build_update(self):
        return True

    def build_update_reason(self, original_path, assets_dir, output_path):
        from .pipeline import build_update_reason
        return build_update_reason(original_path, assets_dir, output_path)

    def make_direct_ssd_extract_pipeline(self, device_path, output_dir,
                                         log_cb, phase_cb, progress_cb,
                                         done_cb, **kwargs):
        return DirectExtractPipeline(device_path, output_dir, log_cb,
                                     phase_cb, progress_cb, done_cb, **kwargs)

    def make_direct_ssd_write_pipeline(self, device_path, assets_dir,
                                       log_cb, phase_cb, progress_cb,
                                       done_cb, **kwargs):
        return DirectWritePipeline(device_path, assets_dir, log_cb, phase_cb,
                                   progress_cb, done_cb, **kwargs)

    def make_flash_pipeline(self, image_path, device_path,
                            log_cb, phase_cb, progress_cb, done_cb,
                            verify=True, full_check=False):
        return FlashImagePipeline(
            image_path, device_path, log_cb, phase_cb, progress_cb, done_cb,
            verify=verify, full_check=full_check)

    def make_transcribe_pipeline(self, assets_dir,
                                 log_cb, phase_cb, progress_cb, done_cb,
                                 rename_after=False, model_size="tiny.en"):
        return TranscribePipeline(
            assets_dir, log_cb, phase_cb, progress_cb, done_cb,
            rename_after=rename_after, model_size=model_size)

    def extract_input_help(self):
        return ("Extract a Chicago Gaming Company installer `.img` "
                "(Medieval Madness Remake, Attack From Mars Remake, "
                "Monster Bash Remake, Pulp Fiction, Cactus Canyon). "
                "Cactus Canyon is only sold on a microSD card: put it in a "
                "reader and pick From card. Its original DCS sound ROMs are decoded "
                "to WAV under dcs_audio/ via DCSExplorer. "
                "On Windows this needs WSL2 with e2fsprogs (debugfs). "
                "Note: CGC games render all video in real time (no .mp4 "
                "files to mod); the extracted folder contains the "
                "moddable audio (.wav for the WPC remakes, Wwise .bnk "
                "for Pulp Fiction), the WPC ROM where applicable, and "
                "the boot logo bitmap. Tick the Auto-transcribe checkbox "
                "before Extract to also emit a callouts.csv mapping each "
                "WAV to its spoken text (requires the faster-whisper "
                "prereq -- install via the Install Prerequisites step). "
                "Tick the \"Decode DMD scenes\" checkbox to also decode "
                "the bundled Williams WPC ROM into PNG scenes + MP4 "
                "animations under `dmd/` -- experimental, extract-only "
                "(the renders aren't written back to the installer), "
                "rendered at 1920x480 in the original amber-DMD look "
                "(CGC's runtime LCD colorization is not shipped as data "
                "and so isn't applied to these renders).")

    def write_install_help(self):
        return ("Card in this computer's reader:\n"
                "Pick Write to card as the destination. The app changes the "
                "game on the card itself, so there is no image to flash. Then "
                "put the card back in the machine and power on.\n\n"
                "Medieval Madness / Attack From Mars / Monster Bash / Pulp "
                "Fiction:\n"
                "Flash the whole output .img to your machine's installer "
                "medium with Rufus, Etcher, or `dd` (the whole drive/card — "
                "it's a bootable disk image, not a single file). Which medium "
                "depends on your unit: older cabinets boot the installer from "
                "a USB drive in the BeagleBone Black's USB port, while many "
                "machines install from a microSD card instead (if yours runs "
                "off a microSD, use that slot — there is no USB step). With "
                "the machine powered off, insert the drive/card, power on, and "
                "the installer auto-runs and writes the modified image to the "
                "internal eMMC, then reboots into the new build. Keep a backup "
                "of the untouched card/drive first.\n\n"
                "Cactus Canyon (microSD master — no USB installer):\n"
                "1. Flash the output .img to a microSD card (the whole card) "
                "with Rufus / Etcher / `dd` / Win32DiskImager — it is the "
                "master/installer card, not a USB image.\n"
                "2. With the machine powered off, swap the card into the "
                "BeagleBone Black's microSD slot.\n"
                "3. Power on. The on-card installer auto-copies the modified "
                "image to the internal eMMC, then you reseat the original "
                "card / reboot into the new build (keep a backup of the "
                "untouched card first).")


# My machines (PAD-2128): a Chicago Gaming machine is the card image it runs,
# and CGC's code-update article says when a newer image is out.
from ...core import machine_kinds as _machine_kinds  # noqa: E402
from . import machine_info as _machine_info  # noqa: E402
_machine_kinds.register(
    "cgc", "Chicago Gaming", _machine_info.identify, _machine_info.titles(),
    _machine_info.version_words, "card image",
    [("Chicago Gaming card images", "*.img")],
    "a Chicago Gaming card image", "cgc-img",
    page=_machine_info.PAGE, parse=_machine_info.parse_code_page,
    page_words="Chicago Gaming's code-update page")

# My machines' Get button (PAD-2446)
from ...core import maker_downloads as _maker_downloads  # noqa: E402
_maker_downloads.register("cgc", _machine_info.parse_code_files,
                          _machine_info.HOSTS, holds=".img",
                          name=_machine_info.image_name)
