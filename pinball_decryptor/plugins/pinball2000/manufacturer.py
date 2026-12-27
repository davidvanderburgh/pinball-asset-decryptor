"""Pinball 2000 (Williams, 1999) maker entry: the sounds of Revenge From Mars
and Star Wars Episode I, from the dumps of the sound board's chips."""

import os

from ...core.registry import (Capabilities, Game, InputSpec, Manufacturer,
                              Prerequisite)
from . import chips
from .pipeline import (AUDIO_DIR, EXTRACT_PHASES, WRITE_PHASES,
                       ExtractPipeline, RevertPipeline, WritePipeline)

KEY = "pinball2000"


class Pinball2000Manufacturer(Manufacturer):
    key = KEY
    display = "Williams Pinball 2000"
    games = tuple(Game(key=k, display=name, manufacturer_key=KEY)
                  for k, name in chips.GAMES.items())
    capabilities = Capabilities(
        # parity: sounds only.  The pictures, films and words are in the CPU
        # board's ROMs, in formats of their own that nothing here reads.
        # parity: chip dumps hold no partitions, so no Partition Explorer.
        extract=True, write=True, modpack=True, apply_delta=False, iso=False,
        replace_audio=True, audio_level_offset=True,
        transcribe=True,
        # tools/p2k_emu runs the whole machine from its chip dumps.
        emulate_pinball2000=True,
    )
    input_spec = InputSpec(label="Pinball 2000 sound chips",
                           extensions=(".zip", ".rom", ".bin"))
    extract_input_label = "Sound chip file"
    extract_phases = EXTRACT_PHASES
    write_phases = WRITE_PHASES
    prerequisites = (
        Prerequisite(name="faster-whisper", where="host",
                     probe="python:faster_whisper",
                     reason="Auto-name call-outs: the spoken words as each "
                            "sound's comment",
                     install_hint="pip install faster-whisper"),
    )

    def detect(self, path):
        try:
            found = chips.read(path)
        except (chips.ChipError, OSError):
            return None
        return Game(key=found.game, display=found.display,
                    manufacturer_key=KEY)

    def make_extract_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb):
        return ExtractPipeline(input_path, output_dir, log_cb, phase_cb,
                               progress_cb, done_cb)

    def make_write_pipeline(self, original_path, assets_dir, output_path,
                            log_cb, phase_cb, progress_cb, done_cb):
        return WritePipeline(original_path, assets_dir, output_path, log_cb,
                             phase_cb, progress_cb, done_cb)

    def make_revert_pipeline(self, source, assets_dir, rels, log_cb, phase_cb,
                             progress_cb, done_cb, is_device=False,
                             partition_override=None):
        return RevertPipeline(source, assets_dir, rels, log_cb, phase_cb,
                              progress_cb, done_cb)

    def write_output_ext(self):
        return ".zip"

    def audio_slot_dirs(self, assets_dir):
        return [os.path.join(assets_dir, AUDIO_DIR)]

    def audio_slot_exts(self, assets_dir):
        return (".wav",)

    def audio_forces_length_match(self, assets_dir=None):
        return True

    def audio_length_note(self):
        return ("Every sound keeps its original length. A longer replacement "
                "is cut, and a shorter one ends in silence.")

    def extract_input_help(self):
        return ("Pick a zip with the dumps of the sound board's chips: U109, "
                "U110 and the 1 MB flash. Or pick one of the dumps, and the "
                "others in its folder are read too. The flash is optional.")

    def write_install_help(self):
        return ("Writes a zip with your chip files in it, changed sounds "
                "included, ready to burn. The log names the chips that "
                "changed. A game update rewrites the flash, so sounds changed "
                "in the flash are lost when you update the game.")
