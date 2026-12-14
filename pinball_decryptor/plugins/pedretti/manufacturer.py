"""Pedretti Gaming manufacturer plugin (PAD-2105).

The Funhouse 2.0 "Rudy's Nightmare" kit: its update file's sound packs are
decoded to plain OGG files, any of them can be swapped on the Audio tab, and
Write builds a small update carrying only the changed packs.
"""

import os

from ...core.registry import Capabilities, Game, InputSpec, Manufacturer
from .formats import GAME_DISPLAY, GAME_KEY, is_code_update, update_name_for
from .pipeline import SOUNDS_DIR, ExtractPipeline, WritePipeline


class PedrettiManufacturer(Manufacturer):
    key = "pedretti"
    display = "Pedretti Gaming"
    games = (Game(key=GAME_KEY, display=GAME_DISPLAY,
                  manufacturer_key="pedretti"),)
    capabilities = Capabilities(
        extract=True, write=True, modpack=False, apply_delta=False,
        iso=False, replace_audio=True)
    input_spec = InputSpec(
        label="Funhouse 2.0 update files",
        extensions=(".code",),
    )
    extract_phases = ("Detect", "Unpack", "Sounds", "Checksums", "Done")
    write_phases = ("Detect", "Scan", "Repack", "Done")
    # Pure Python: gzip + tar and the PinSound pack format.
    prerequisites = ()

    def detect(self, path):
        if not is_code_update(path):
            return None
        return Game(key=GAME_KEY, display=GAME_DISPLAY,
                    manufacturer_key="pedretti")

    def make_extract_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb):
        return ExtractPipeline(input_path, output_dir,
                               log_cb, phase_cb, progress_cb, done_cb)

    def make_write_pipeline(self, original_path, assets_dir, output_path,
                            log_cb, phase_cb, progress_cb, done_cb):
        return WritePipeline(original_path, assets_dir, output_path,
                             log_cb, phase_cb, progress_cb, done_cb)

    def write_name_for(self, original_path, name):
        return update_name_for(name)

    def audio_slot_dirs(self, assets_dir):
        # Only the decoded packs: Write can put those back.  The few loose
        # sounds in the update tree are the PinSound board's own.
        return [os.path.join(assets_dir, SOUNDS_DIR)]

    def audio_length_note(self):
        return ("A new sound plays at its own length, so it doesn't need to "
                "match the old one.")

    def extract_input_help(self):
        return ("Extract a Funhouse 2.0 (Rudy's Nightmare) update file "
                "(`pinball-fh2-10.code`). Its sounds come out as OGG files "
                "you can swap.")

    def write_install_help(self):
        return ("1. Copy the output .code file to the root of the kit's "
                "USB stick, as with the kit's own updates.\n"
                "2. Put the stick back in the PinSound board and turn the "
                "machine on.\n"
                "3. When the update finishes, keep the stick in and turn the "
                "machine off and on again.")
