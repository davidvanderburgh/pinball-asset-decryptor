"""Williams (WPC-era) manufacturer plugin."""

import os

from ...core.registry import (Capabilities, Game, InputSpec, Manufacturer,
                              Prerequisite)
from ...core.transcribe import TranscribePipeline
from .capture_pipeline import (
    COMBINED_PHASES, CapturePipeline, StaticPlusCapturePipeline)
from . import dcs_chips, dcs_pipeline, wpc_art, wpc_images, wpc_project
from .capture_pipeline import PHASES as CAPTURE_PHASES
from .formats import detect_game, is_williams_zip
from .games import GAME_DB
from .pipeline import PHASES, ExtractPipeline


_GAMES = tuple(sorted(
    (Game(key=k, display=info["display"], manufacturer_key="williams")
     for k, info in GAME_DB.items()),
    key=lambda g: g.display.lower(),
))


class WilliamsManufacturer(Manufacturer):
    key = "williams"
    display = "Williams"
    games = _GAMES
    capabilities = Capabilities(
        # Write puts sounds back on the DCS sound chips (PAD-2668), and
        # pictures and words in the game ROM (PAD-2782).
        # parity: the game with an older sound board (up to 1993) plays its
        # music on a synthesizer chip, so it has no sound files to replace.
        extract=True, write=True, modpack=True,
        apply_delta=False, iso=False,
        replace_audio=True, audio_level_offset=True,
        replace_image=True, replace_text=True,
        # parity: the operator settings' defaults are only mapped for the
        # three games Chicago Gaming remade, so there is no Default Settings
        # tab (PAD-2424)
        # Runtime-capture pipeline via libpinmame (BSD-3-Clause).
        # The GUI surfaces this as a "Use PinMAME runtime capture"
        # toggle on the Extract tab — when checked, the same input
        # zip + output folder feed into a libpinmame-driven session
        # that emits per-cinematic MP4s with synced audio.
        capture=True,
        # Auto-transcribe: faster-whisper over the extracted WAVs
        # (DCS sound tracks + capture audio slices) -> callouts.csv.
        transcribe=True,
    )
    input_spec = InputSpec(
        label="Williams MAME ROM zips",
        extensions=(".zip",),
    )
    extract_phases = PHASES
    write_phases = dcs_pipeline.WRITE_PHASES
    capture_phases = CAPTURE_PHASES
    # Combined phases used when capture mode is toggled on (the
    # capture is now ADDITIVE — static extract still runs, capture
    # runs on top).  GUI phase indicator switches to this set when
    # the user ticks "Use PinMAME runtime capture".
    combined_phases = COMBINED_PHASES
    transcribe_renames = True
    transcribe_phases = ("Load model", "Transcribe", "Rename", "Write CSV")
    prerequisites = (
        Prerequisite(
            name="ffmpeg", where="host",
            probe="ffmpeg -version",
            reason="Encoding extracted DMD frames into MP4 videos.",
            install_hint=(
                "winget install Gyan.FFmpeg  (Windows)\n"
                "brew install ffmpeg          (macOS)\n"
                "apt-get install ffmpeg       (Linux)")),
        # faster-whisper drives the Auto-transcribe checkbox.  Probed
        # via an in-process import so the check reflects the Python
        # the app actually runs on.  ~75 MB tiny.en model downloads
        # on first transcribe-run and is cached in the user's HF cache.
        Prerequisite(
            name="faster-whisper", where="host",
            probe="python:faster_whisper",
            reason="Auto-transcribe extracted audio to callouts.csv.",
            install_hint="pip install faster-whisper"),
        # libpinmame is optional — only needed for the runtime-
        # capture path.  We don't list it as a prereq because the
        # GUI shows missing prereqs in red; libpinmame missing should
        # only matter when the capture mode is actually invoked.
        # The capture pipeline itself surfaces a clean install hint
        # when the user tries to use it without libpinmame.
    )

    def detect(self, path):
        if not is_williams_zip(path):
            return None
        key = detect_game(path)
        if key is None:
            return None
        info = GAME_DB[key]
        return Game(
            key=key, display=info["display"],
            manufacturer_key="williams",
            notes=f"{info['platform']}, {info['year']}")

    def make_extract_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb):
        return ExtractPipeline(
            input_path, output_dir,
            log_cb, phase_cb, progress_cb, done_cb)

    def make_write_pipeline(self, original_path, assets_dir, output_path,
                            log_cb, phase_cb, progress_cb, done_cb):
        return dcs_pipeline.WritePipeline(
            original_path, assets_dir, output_path, log_cb, phase_cb,
            progress_cb, done_cb)

    def make_revert_pipeline(self, source, assets_dir, rels, log_cb, phase_cb,
                             progress_cb, done_cb, is_device=False,
                             partition_override=None):
        return dcs_pipeline.RevertPipeline(
            source, assets_dir, rels, log_cb, phase_cb, progress_cb, done_cb)

    def write_output_ext(self):
        return ".zip"

    def audio_slot_dirs(self, assets_dir):
        # sounds/track_*.wav are mixes of several sounds: nothing can be put
        # back from them
        return [os.path.join(assets_dir, *rel.split("/"))
                for rel in dcs_pipeline.audio_folders(assets_dir)]

    def audio_slot_exts(self, assets_dir):
        return (".wav",)

    def audio_forces_length_match(self, assets_dir=None):
        return True

    def audio_length_note(self):
        return ("Every sound keeps its original length. A longer replacement "
                "is cut, and a shorter one ends in silence.")

    def audio_room(self, assets_dir, assigned, levels, stop):
        return dcs_pipeline.room(assets_dir, assigned, levels, stop)

    # -- pictures and words (PAD-2782) --------------------------------------

    def image_slot_dirs(self, assets_dir):
        # dmd_scenes/, animations/ and fonts/ are big views of the same
        # pictures: nothing can be put back from them
        return (wpc_project.picture_dirs(assets_dir)
                or [os.path.join(assets_dir, wpc_project.PICTURES_DIR)])

    def game_words(self, assets_dir):
        from ..cgc.rom_words import RomWords        # the remakes run the same ROMs
        return RomWords()

    def image_slot_exts(self, assets_dir):
        return (".png",)

    def image_note(self):
        return ("The display shows 4 shades of one color, and some pictures "
                "only 2. A replacement is scaled to the original's size and "
                "its grays go to the nearest shade. A few pictures may show "
                "their two middle shades swapped on the machine. Write names "
                "any picture the game ROM has no room for.")

    def animation_frames(self, assets_dir):
        return wpc_images.frames_of(wpc_project.homes(assets_dir))

    def dot_shades(self):
        return 4

    def dot_shades_of(self, assets_dir, name):
        return wpc_images.shades_of(wpc_project.homes(assets_dir), name)

    def dot_pace(self, assets_dir, name):
        return wpc_art.PACE, False

    def dot_room(self, assets_dir, rels, pics, others=None):
        return wpc_images.room_for(wpc_project.homes(assets_dir), rels, pics,
                                   others)

    text_can_grow = False

    def ensure_text_manifest(self, assets_dir, log_cb=None):
        from ...core import text_manifest
        if os.path.isfile(text_manifest.manifest_path(assets_dir)):
            return True
        return wpc_project.extract_text(
            assets_dir, log_cb or (lambda *_a, **_k: None)) > 0

    def write_install_help(self):
        return ("Writes a zip of the game's ROMs with your changes in it. The "
                "log names the chips that changed. Burn those and swap them: "
                "the game ROM on the CPU board for pictures and words, the "
                "sound ROMs on the sound board for sounds. Sounds work for "
                "games with the DCS sound board (1993 to 1998), except "
                "Indiana Jones, Judge Dredd and Star Trek: The Next "
                "Generation.")

    def make_capture_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb,
                              **kwargs):
        """Build the runtime-capture pipeline.

        ``kwargs["also_run_static"]`` controls whether the static
        asset extractor runs alongside (default True, since most
        users want both halves):

          * True  → :class:`StaticPlusCapturePipeline` — static then
                    capture, into the same output folder.
          * False → :class:`CapturePipeline` alone — capture only,
                    no static asset bitmaps emitted.
        """
        also_static = kwargs.get("also_run_static", True)
        duration = kwargs.get("duration_seconds", 180.0)
        simulate = kwargs.get("simulate_gameplay", True)
        frame_cb = kwargs.get("frame_cb")
        capture_ready_cb = kwargs.get("capture_ready_cb")
        if also_static:
            return StaticPlusCapturePipeline(
                input_path, output_dir,
                log_cb, phase_cb, progress_cb, done_cb,
                duration_seconds=duration,
                simulate_gameplay=simulate,
                frame_cb=frame_cb,
                capture_ready_cb=capture_ready_cb,
            )
        return CapturePipeline(
            input_path, output_dir,
            log_cb, phase_cb, progress_cb, done_cb,
            duration_seconds=duration,
            simulate_gameplay=simulate,
            frame_cb=frame_cb,
            capture_ready_cb=capture_ready_cb,
        )

    def make_transcribe_pipeline(self, assets_dir,
                                 log_cb, phase_cb, progress_cb, done_cb,
                                 rename_after=False, model_size="tiny.en"):
        return TranscribePipeline(
            assets_dir, log_cb, phase_cb, progress_cb, done_cb,
            rename_after=rename_after, model_size=model_size)

    def audio_export_supported(self, path):
        """Only DCS-era games have statically decodable audio; pre-DCS
        YM2151 titles (Fish Tales, White Water, ...) do not, so the
        Auto-transcribe controls and the "Extract audio" phase are
        hidden for them."""
        from . import dcs_decode
        if not is_williams_zip(path):
            return False
        if dcs_chips.has_dcs(path):
            return True
        # Runs on the UI thread, so it never downloads the decoder
        # (PAD-1606).  Not fetched yet: assume DCS; the extract fetches
        # it and skips the audio phase for a pre-DCS game.
        if (dcs_decode._dcs_explorer_path is None
                and dcs_decode._fetch_allowed()
                and dcs_decode.find_dcs_explorer(fetch=False) is None):
            return True
        return dcs_decode.is_dcs_rom(path, fetch=False)

    def extract_input_help(self):
        return ("Pick a MAME-format ROM zip — e.g. `ft_l5.zip` "
                "(Fish Tales), `afm_113b.zip` (Attack From Mars).  "
                "Static mode extracts raw asset bitmaps from the ROM "
                "(sprites, font glyphs, splash screens), and for "
                "DCS-era games (1993+) decodes every sound track to "
                "sounds/ and every single sound to audio/, where you "
                "can replace them.  pictures/ holds every picture at one "
                "pixel a dot, and the Text tab the words on the display: "
                "you can change both.  Capture mode (checkbox below) spawns "
                "PinMAME, records composed cinematics + DCS audio "
                "during attract mode, and emits per-cinematic MP4s.  "
                "Tick Auto-transcribe to also emit a callouts.csv "
                "naming each extracted WAV by its spoken text.")
