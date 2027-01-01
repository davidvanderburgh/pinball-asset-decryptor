"""American Pinball manufacturer plugin."""

import os
import re

from ...core.registry import (Capabilities, Game, InputSpec, Manufacturer,
                              Prerequisite)
from ...core.usb_update import UsbUpdate, pick_name
from .formats import detect_game as _detect_game
from .games import GAME_DB
from .pipeline import ExtractPipeline, WritePipeline


_GAMES = tuple(sorted(
    (Game(key=k, display=info["display"], manufacturer_key="ap")
     for k, info in GAME_DB.items()),
    key=lambda g: g.display.lower(),
))


class AmericanPinballManufacturer(Manufacturer):
    key = "ap"
    display = "American Pinball"
    games = _GAMES
    capabilities = Capabilities(
        card_logs=True,             # PAD-2734
        # parity: an update .pkg is an encrypted ZIP of game files, with no
        # partitions inside, so there is no Partition Explorer (PAD-2426)
        extract=True, write=True, modpack=True, apply_delta=False, iso=False,
        mod_transfer=True,
        replace_audio=True,
        transcribe=True,  # PAD-2360: the words as each sound's comment
        # PAD-2361: Auto-name music.  Legends of Valhalla plays released
        # tracks; the other games' music is original and gets no name.
        music_id=True,
        audio_level_offset=True, audio_level_at_staging=True,  # PAD-2124
        # Multi-boot (PAD-2374): one gamecode .pkg carries several versions of a game
        # and a boot menu (tools/ap_emu/mkapmulti.py)
        multiboot=True,
        # PAD-2119: the Video Modes tab; its Make the machine's files puts the mode in the game-code package
        # (core/video_mode/deliver.py).
        video_modes=True,
        # AP re-zips the whole game tree on Write with no extension filter, so
        # any loose video clip (LCD attract / mode footage) round-trips the
        # same way audio does.  The tab self-empties for games that ship none.
        replace_video=True,
        # Images tab (PAD-2158): the package's pictures (assets/dmd, the
        # service-menu images, the playfield art) are loose PNG/JPG files the
        # same whole-tree re-zip puts back.
        replace_image=True,
        # PAD-2159: the Text tab, on the screens' definitions and the game's
        # Python (plugins/ap/ap_text.py); Write zips the files back as they
        # are, so a line may grow
        replace_text=True,
        translate=True,
        # PAD-2127: "Check card…" and "Best quality…" on the Video tab read
        # the clips straight out of the .pkg (extract_videos).
        video_quality_report=True,
        video_source_search=True,
        # Emulate tab: any title from its .pkg on the game's own
        # FakePinPROC (tools/ap_emu).
        emulate_ap=True,
        # PAD-2160: the Scenes tab's loading screen and text styles
        # (core/ap_screens.py), and the apiav titles' screens (core/ap_defs.py).
        ap_screens=True,
        animated_pictures=True,
        # PAD-2140: the Default Settings tab edits the package's
        # game_default_settings / game_default_data templates
        settings_editor=True,
        # PAD-2155: custom modes inside the game's procgame (tools/proc_modes)
        ap_modes=True,
    )
    input_spec = InputSpec(
        label="American Pinball game files",
        extensions=(".pkg",),
    )
    # AP .pkg flow: Extract = Detect → Decrypt → Checksums → Done.
    # Write     = Detect → Scan → Repack → Done.
    extract_phases = ("Detect", "Decrypt", "Checksums", "Done")
    write_phases = ("Detect", "Scan", "Repack", "Done")
    # Pure-Python: pycryptodome (AES) + stdlib zipfile.  No external tools.
    prerequisites = (
        Prerequisite(name="faster-whisper", where="host",
                     probe="python:faster_whisper",
                     reason="Auto-name call-outs: the spoken words as each "
                            "sound's comment",
                     install_hint="pip install faster-whisper"),
    )

    def detect(self, path):
        gf = _detect_game(path)
        if gf is None:
            return None
        info = GAME_DB.get(gf.game_key) if gf.game_key else None
        display = info["display"] if info else gf.game_name
        return Game(key=gf.game_key or "ap_pkg", display=display,
                    manufacturer_key="ap", notes=gf.notes)

    def make_extract_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb):
        return ExtractPipeline(
            input_path, output_dir,
            log_cb, phase_cb, progress_cb, done_cb)

    def extract_videos(self, image_path, out_dir, log=None, progress=None,
                       cancel=None):
        """The .pkg's clips only, decrypted in place (PAD-2127): the ZIP's
        directory and its video members, not the whole archive."""
        import zipfile
        from ...core.image_videos import extract_zip_videos
        from .crypto import AesPkgReader
        with AesPkgReader(image_path) as raw:
            if raw.read(4) != b"PK\x03\x04":
                raise ValueError("%s isn't an American Pinball package (wrong "
                                 "key or a damaged file)."
                                 % os.path.basename(image_path))
            raw.seek(0)
            with zipfile.ZipFile(raw) as zf:
                return extract_zip_videos(zf, out_dir, log=log,
                                          progress=progress, cancel=cancel)

    def ensure_text_manifest(self, assets_dir, log_cb=None):
        from . import ap_text
        return ap_text.ensure_manifest(assets_dir, log_cb)

    def make_write_pipeline(self, original_path, assets_dir, output_path,
                            log_cb, phase_cb, progress_cb, done_cb):
        return WritePipeline(
            original_path, assets_dir, output_path,
            log_cb, phase_cb, progress_cb, done_cb)

    def plays_project(self, original_path):
        return None                 # PAD-2770: pipeline.py WritePipeline._hand_over

    def extract_input_help(self):
        return ("Extract an American Pinball '*-gamecode_*.pkg' update file "
                "(Houdini, Oktoberfest, Hot Wheels, Legends of Valhalla, "
                "Galactic Tank Force, Barry-O's BBQ). The package is an "
                "AES-256-CBC encrypted ZIP of the P-ROC game tree.")

    def usb_update(self, output_path, original_path):
        name = (pick_name(r"[a-z0-9]+-gamecode_\d\d\.\d\d\.\d\d[a-z]?\.pkg", output_path, original_path)
                or os.path.basename(output_path))
        # the machine's codeupdate takes any file whose name starts with its
        # game's "<code>-gamecode" (or -inc-gamecode), and stops with an
        # error when there are two
        code = re.match(r"([a-z0-9]+)-(?:inc-)?gamecode", name, re.I)
        return UsbUpdate(
            output_path, name, takes="%s-(inc-)?gamecode.*" % (code.group(1) if code else "[a-z0-9]+"), alone=True,
            like="" if code else "houdini-gamecode_21.10.25.pkg",
            steps=("Plug the stick into the machine.",
                   "Open the coin door and pick CODE UPDATE in the menu.",
                   "The machine unpacks the update and restarts by itself."))

    def sound_modes_offer(self, assets_dir, rels):
        # PAD-2358: music modes and the sound options, kept with the title's modes (plugins/mode_extras.py)
        from .. import mode_extras
        return mode_extras.sounds_offer("ap", assets_dir, rels)

    def video_variants_offer(self, assets_dir, rels):
        from .. import mode_extras
        return mode_extras.clips_offer("ap", assets_dir, rels)

    def animation_frames(self, assets_dir):
        from ...core import ap_flipbooks
        return ap_flipbooks.frames_of(assets_dir)

    def write_install_help(self):
        return ("1. Copy the output .pkg to a USB drive formatted FAT32.\n"
                "2. Name it like the original ('<game>-gamecode_YY.MM.DD.pkg').\n"
                "3. Insert the USB drive and run CODE UPDATE from the coin-door "
                "menu.\n"
                "4. The machine decrypts, unzips, and reboots into the new code.")


# My machines (PAD-2128): an American Pinball machine is the game code it
# runs, and AP's updates page says when a newer build is out.
from ...core import machine_kinds as _machine_kinds  # noqa: E402
from . import machine_info as _machine_info  # noqa: E402
_machine_kinds.register(
    "ap", "American Pinball", _machine_info.identify, _machine_info.titles(),
    _machine_info.version_words, "game code",
    [("American Pinball game code", "*.pkg")],
    "an American Pinball game code .pkg", "ap-pkg",
    stock=_machine_info.STOCK,
    page=_machine_info.PAGE, parse=_machine_info.parse_code_page,
    page_words="American Pinball's updates page")

# My machines' Get button (PAD-2446)
from ...core import maker_downloads as _maker_downloads  # noqa: E402
_maker_downloads.register("ap", _machine_info.parse_code_files,
                          _machine_info.HOSTS)
