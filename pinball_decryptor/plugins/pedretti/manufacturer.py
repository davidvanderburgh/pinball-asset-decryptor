"""Pedretti Gaming manufacturer plugin (PAD-2105, PAD-2106).

The Funhouse 2.0 "Rudy's Nightmare" kit: its update file's sound packs are
decoded to plain OGG files, any of them can be swapped on the Audio tab, and
Write builds a small update carrying only the changed packs.

Tales of the Arabian Nights Remake (PAD-2106): its update zip's sounds and
display pictures are decoded to WAV and PNG files (``totan.py``), and Write
builds a full update zip with the changed ones in it.
"""

import os

from ...core.registry import Capabilities, Game, InputSpec, Manufacturer
from .formats import (GAME_DISPLAY, GAME_KEY, TOTAN_DISPLAY, TOTAN_KEY,
                      is_code_update, is_totan_update, totan_name_for,
                      update_name_for)
from .pipeline import SOUNDS_DIR, ExtractPipeline, WritePipeline
from .totan import (PICTURES_DIR, SOUNDS_DIR as TOTAN_SOUNDS_DIR,
                    TotanExtractPipeline, TotanWritePipeline)


class PedrettiManufacturer(Manufacturer):
    key = "pedretti"
    display = "Pedretti Gaming"
    games = (Game(key=GAME_KEY, display=GAME_DISPLAY,
                  manufacturer_key="pedretti"),
             Game(key=TOTAN_KEY, display=TOTAN_DISPLAY,
                  manufacturer_key="pedretti"))
    capabilities = Capabilities(
        extract=True, write=True, modpack=True, apply_delta=False,
        iso=False, replace_audio=True,
        audio_level_offset=True, audio_level_at_staging=True,  # PAD-2124
        # No Text tab (PAD-2159).  Funhouse 2.0's game checks its files,
        # so its Write takes sounds only.  TOTAN Remake's words are in its
        # aarch64 ``update/pp``, which reaches them through adrp/add pairs
        # rather than stored pointers (Cactus Canyon's ARM ``pin`` editor,
        # cgc/pin_text, can't find them), and no TOTAN update has been on
        # hand to build and prove an editor for it against.
        # TOTAN Remake's display pictures (Funhouse 2.0 has none to swap:
        # image_slot_dirs finds no pictures folder in its projects)
        replace_image=True)
    input_spec = InputSpec(
        label="Pedretti Gaming update files",
        extensions=(".code", ".zip"),
    )
    # the Extract tab's input row: one name for both games' files
    extract_input_label = "Update file"
    extract_phases = ("Detect", "Unpack", "Sounds", "Pictures", "Checksums",
                      "Done")
    write_phases = ("Detect", "Scan", "Repack", "Done")
    # Pure Python: gzip + tar, zip, the PinSound pack format and CGC's
    # sound and picture files.
    prerequisites = ()

    def detect(self, path):
        if is_code_update(path):
            return Game(key=GAME_KEY, display=GAME_DISPLAY,
                        manufacturer_key="pedretti")
        if is_totan_update(path):
            return Game(key=TOTAN_KEY, display=TOTAN_DISPLAY,
                        manufacturer_key="pedretti")
        return None

    def make_extract_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb):
        cls = (TotanExtractPipeline if is_totan_update(input_path)
               else ExtractPipeline)
        return cls(input_path, output_dir,
                   log_cb, phase_cb, progress_cb, done_cb)

    def make_write_pipeline(self, original_path, assets_dir, output_path,
                            log_cb, phase_cb, progress_cb, done_cb):
        cls = (TotanWritePipeline if is_totan_update(original_path)
               else WritePipeline)
        return cls(original_path, assets_dir, output_path,
                   log_cb, phase_cb, progress_cb, done_cb)

    def write_name_for(self, original_path, name):
        if is_totan_update(original_path):
            return totan_name_for(name)
        return update_name_for(name)

    def audio_slot_dirs(self, assets_dir):
        # Only the decoded sounds: Write can put those back.  The few loose
        # sounds in a Funhouse 2.0 update tree are the PinSound board's own.
        totan = os.path.join(assets_dir, TOTAN_SOUNDS_DIR)
        if os.path.isdir(totan):
            return [totan]
        return [os.path.join(assets_dir, SOUNDS_DIR)]

    def image_slot_dirs(self, assets_dir):
        # TOTAN Remake's decoded display pictures; a Funhouse 2.0 project
        # has no such folder, so its Images tab lists nothing.
        return [os.path.join(assets_dir, PICTURES_DIR)]

    def image_slot_exts(self, assets_dir):
        return (".png",)

    def image_note(self):
        return ("A new picture is scaled to the old one's size. Its "
                "see-through parts stay see-through on the display.")

    def audio_length_note(self):
        return ("A new sound plays at its own length, so it doesn't need to "
                "match the old one.")

    def extract_input_help(self):
        return ("Extract a Funhouse 2.0 (Rudy's Nightmare) update file "
                "(`pinball-fh2-10.code`). Its sounds come out as OGG files "
                "you can swap.\n\n"
                "Or extract a Tales of the Arabian Nights Remake update zip "
                "from Pedretti's support site. Its sounds come out as WAV "
                "files and its display pictures as PNG files, and you can "
                "swap any of them.")

    def write_install_help(self):
        return ("Funhouse 2.0:\n"
                "1. Copy the output .code file to the root of the kit's "
                "USB stick, as with the kit's own updates.\n"
                "2. Put the stick back in the PinSound board and turn the "
                "machine on.\n"
                "3. When the update finishes, keep the stick in and turn the "
                "machine off and on again.\n\n"
                "Tales of the Arabian Nights Remake:\n"
                "1. Unzip the output .zip and copy its update folder to an "
                "empty USB drive.\n"
                "2. Plug the drive into the USB cable inside the coin door.\n"
                "3. In the menu, pick 2026 REMAKE MENU, then NETWORK, then "
                "UPDATE FROM USB DRIVE.")


# My machines (PAD-2128): a Pedretti machine is the update it runs, and
# Pedretti's help desk says when newer TOTAN code is out.
from ...core import machine_kinds as _machine_kinds  # noqa: E402
from . import machine_info as _machine_info  # noqa: E402
_machine_kinds.register(
    "pedretti", "Pedretti Gaming", _machine_info.identify,
    _machine_info.titles(), _machine_info.version_words, "update file",
    [("Pedretti updates", "*.code *.zip")],
    "a Pedretti .code or TOTAN .zip update", "pedretti-file",
    page=_machine_info.PAGE, parse=_machine_info.parse_code_page,
    page_words="Pedretti's update articles")
