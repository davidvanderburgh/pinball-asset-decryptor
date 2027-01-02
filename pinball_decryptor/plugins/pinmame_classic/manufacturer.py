"""Data East / Sega / Capcom manufacturer plugins (classic DMD era).

Data East / Sega / Stern are one hardware lineage that all run in
PinMAME; this plugin family follows the Williams model (MAME ROM zip
in).  Data East is the first brand entry.  The :data:`games.GAME_DB`
catalogue (auto-generated from PinMAME's ``degames.c``) also carries the
early Sega-on-DE-hardware titles; each brand entry exposes only its own
``manufacturer`` slice, so they land under separate picker cards.
"""

import os

from ...core.registry import (Capabilities, Game, InputSpec, Manufacturer,
                               Prerequisite, register_manufacturer)
from . import capcom_write as _capcom_write
from . import capture as _capture, sound_pipeline as _sounds
from .formats import detect_game
from .games import GAME_DB


def _slice(brand):
    """The {key: info} sub-catalogue for one manufacturer brand."""
    return {k: v for k, v in GAME_DB.items() if v["manufacturer"] == brand}


class _ClassicManufacturer(Manufacturer):
    """Shared behaviour for the PinMAME classic-DMD brand entries.

    These games store their DMD animations *compressed* in the DMD ROM
    (decodable only by the emulated firmware, see ``docs/DE_DMD_RE.md``),
    so the pictures are **capture-only**: libpinmame runs the game in attract
    mode and records the decoded 4-shade DMD animations + audio.  There is
    no static-decode path (raw ROM bytes hit the compressed regions and
    decode to static), so this is a capture-primary plugin (``extract``
    is False) and the GUI hides the "Basic extract" toggle, unless the brand
    can read its sound chips (:class:`_ChipSoundsManufacturer`, PAD-2712).
    """

    brand = ""               # the GAME_DB ``manufacturer`` value to expose
    badge = "EXTRACT ONLY"   # consistent with Williams (the other PinMAME plugin)
    beta = True
    # No Images tab (PAD-2158): the ROM draws every display frame in code,
    # so there is no picture file to swap.
    # parity: nothing here writes the game ROM, where the settings are, so
    # there is no Default Settings tab (PAD-2424)
    capabilities = Capabilities(extract=False, capture=True)
    extract_phases = _capture.PHASES
    capture_phases = _capture.PHASES
    prerequisites = (
        Prerequisite(
            name="ffmpeg", where="host", probe="ffmpeg -version",
            reason="Rendering the captured DMD animations into MP4s.",
            install_hint=(
                "winget install Gyan.FFmpeg  (Windows)\n"
                "brew install ffmpeg          (macOS)\n"
                "apt-get install ffmpeg       (Linux)")),
    )

    #: the capture pipeline class this brand runs
    pipeline_class = _capture.CapturePipeline

    def _catalogue(self):
        """{key: info} for this brand's games."""
        return _slice(self.brand)

    def __init__(self):
        self._game_db = self._catalogue()
        self.games = tuple(sorted(
            (Game(key=k, display=v["display"], manufacturer_key=self.key,
                  notes=f"{v['year']}, {v['dmd']} DMD")
             for k, v in self._game_db.items()),
            key=lambda g: g.display.lower()))

    def detect(self, path):
        key = detect_game(path, self._game_db)
        if key is None:
            return None
        info = self._game_db[key]
        return Game(
            key=key, display=info["display"], manufacturer_key=self.key,
            notes=f"{info['manufacturer']} {info['year']}, {info['dmd']} DMD")

    def make_capture_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb,
                              **kwargs):
        return self.pipeline_class(
            input_path, output_dir,
            log_cb, phase_cb, progress_cb, done_cb,
            game_db=self._game_db,
            duration_seconds=kwargs.get("duration_seconds", 180.0),
            frame_cb=kwargs.get("frame_cb"),
            # No switch-matrix diagnostic: these games are captured in
            # attract mode only (no WPC-style switch poking), so the
            # "Generic WPC" matrix would just be confusing.
            capture_ready_cb=None)

    def extract_input_help(self):
        return (f"Pick a MAME-format ROM zip for a {self.display} DMD "
                "game (named by its romset, e.g. `apollo13.zip`, "
                "`gldneye.zip`, `lw3_208.zip`).  Extract runs the game in "
                "attract mode (libpinmame) and records the DMD animations "
                "+ audio as the firmware renders them — the only way to "
                "get these games' compressed DMD animations.")


class _ChipSoundsManufacturer(_ClassicManufacturer):
    """Data East / Sega: every sound is read from the sound chips and put
    back on them (:mod:`.sound_pipeline`, PAD-2712).  The first games' older
    sound board makes its music on a synthesizer chip, so those only get the
    capture."""

    badge = ""
    # parity: nothing here writes the game ROM, where the settings, the text
    # and the display's pictures are (PAD-2424, PAD-2159, PAD-2158)
    capabilities = Capabilities(
        extract=True, capture=True, write=True, modpack=True,
        apply_delta=False, iso=False, replace_audio=True,
        audio_level_offset=True, emulate_sam=True)
    extract_phases = _sounds.EXTRACT_PHASES
    combined_phases = _sounds.COMBINED_PHASES
    write_phases = _sounds.WRITE_PHASES
    write_build_button = "Build ROM zip"
    capture_basic_label = _sounds.BASIC_LABEL
    # attract mode only: no switch maps to play with
    capture_simulates_gameplay = False

    def _name(self, path):
        game = self.detect(path)
        return game.display if game else None

    def capture_help_text(self, basic, capture):
        return _sounds.capture_help(basic, capture)

    def make_extract_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb,
                              **_ignored):
        return _sounds.ExtractPipeline(
            input_path, output_dir, log_cb, phase_cb, progress_cb, done_cb,
            detect=self._name)

    def make_capture_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb,
                              **kwargs):
        if not kwargs.get("also_run_static"):
            return super().make_capture_pipeline(
                input_path, output_dir, log_cb, phase_cb, progress_cb,
                done_cb, **kwargs)
        return _sounds.ExtractPlusCapturePipeline(
            input_path, output_dir, log_cb, phase_cb, progress_cb, done_cb,
            detect=self._name,
            make_capture=lambda *args: super(
                _ChipSoundsManufacturer, self).make_capture_pipeline(
                    *args, **kwargs))

    def make_write_pipeline(self, original_path, assets_dir, output_path,
                            log_cb, phase_cb, progress_cb, done_cb):
        return _sounds.WritePipeline(
            original_path, assets_dir, output_path, log_cb, phase_cb,
            progress_cb, done_cb, detect=self._name)

    def make_revert_pipeline(self, source, assets_dir, rels, log_cb, phase_cb,
                             progress_cb, done_cb, is_device=False,
                             partition_override=None):
        return _sounds.RevertPipeline(
            source, assets_dir, rels, log_cb, phase_cb, progress_cb, done_cb,
            detect=self._name)

    def write_output_ext(self):
        return ".zip"

    def audio_slot_dirs(self, assets_dir):
        return [os.path.join(assets_dir, *rel.split("/"))
                for rel in _sounds.audio_folders(assets_dir)]

    def audio_slot_exts(self, assets_dir):
        return (".wav",)

    def audio_forces_length_match(self, assets_dir=None):
        return True

    def audio_grows(self, assets_dir=None):
        return True

    def audio_slot_grows(self, rel):
        return _sounds.is_song(rel)

    def audio_length_note(self):
        return _sounds.LENGTH_NOTE

    def audio_room(self, assets_dir, assigned, levels, stop):
        return _sounds.room(assets_dir, assigned, levels, stop)

    def write_install_help(self):
        return _sounds.INSTALL_HELP

    def extract_input_help(self):
        return (f"Pick a MAME-format ROM zip for a {self.display} DMD game "
                "(named by its romset, e.g. `apollo13.zip`, `gldneye.zip`, "
                "`lw3_208.zip`).  Basic extract turns every sound and song "
                "on the sound chips into a WAV.  The PinMAME capture runs "
                "the game in attract mode (libpinmame) and records its DMD "
                "animations + audio.")


class DataEastManufacturer(_ChipSoundsManufacturer):
    key = "data_east"
    display = "Data East"
    brand = "Data East"
    input_spec = InputSpec(
        label="Data East MAME ROM zips", extensions=(".zip",))


class SegaManufacturer(_ChipSoundsManufacturer):
    key = "sega"
    display = "Sega"
    brand = "Sega"
    input_spec = InputSpec(
        label="Sega MAME ROM zips", extensions=(".zip",))


class CapcomManufacturer(_ClassicManufacturer):
    """Capcom (1995-1996), six titles; see :mod:`.capcom`.

    Unlike Data East / Sega, Capcom's sounds can be read straight out of
    the ROMs (:mod:`.capcom_sound`, PAD-1088), so it has a Basic extract
    (every sound to a WAV) beside the PinMAME capture, and Write puts them
    back on the chips (:mod:`.capcom_write`, PAD-2712)."""

    key = "capcom"
    display = "Capcom"
    brand = "Capcom"
    input_spec = InputSpec(
        label="Capcom MAME ROM zips", extensions=(".zip",))
    pipeline_class = _capture.CapcomCapturePipeline
    badge = ""
    # parity: nothing here writes the game ROM, where the settings, the text
    # and the display's pictures are (PAD-2424, PAD-2159, PAD-2158)
    capabilities = Capabilities(
        extract=True, capture=True, write=True, modpack=True,
        apply_delta=False, iso=False, replace_audio=True,
        audio_level_offset=True)
    write_phases = _capcom_write.WRITE_PHASES
    write_build_button = "Build ROM zip"
    extract_phases = _capture.CAPCOM_SOUND_PHASES
    combined_phases = _capture.CAPCOM_COMBINED_PHASES
    capture_basic_label = "Basic extract (every sound, as WAVs)"
    # attract mode only: Capcom has no PinMAME switch maps to play with
    capture_simulates_gameplay = False

    def _catalogue(self):
        from .capcom import CAPCOM_GAME_DB
        return CAPCOM_GAME_DB

    def capture_help_text(self, basic, capture):
        if basic and capture:
            return ("Both: decodes every sound in the sound ROMs to a WAV "
                    "(audio/), then runs the game in attract mode under "
                    "PinMAME and records its DMD animations + audio as "
                    "MP4s, into the same project folder.  Capture requires "
                    "libpinmame.")
        if capture:
            return ("Capture only: runs the game in attract mode under "
                    "PinMAME and records its DMD animations + audio as "
                    "MP4s.  Requires libpinmame.")
        return ("Basic only: decodes every sound in the sound ROMs to a "
                "WAV (audio/), each one whole, with audio/sounds.csv "
                "listing them.  Tick \"Use PinMAME\" too to ALSO record "
                "the DMD animations as they play, as MP4s.")

    def make_extract_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb,
                              **_ignored):
        return _capture.CapcomSoundsPipeline(
            input_path, output_dir, log_cb, phase_cb, progress_cb, done_cb,
            game_db=self._game_db)

    def make_capture_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb,
                              **kwargs):
        if not kwargs.get("also_run_static"):
            return super().make_capture_pipeline(
                input_path, output_dir, log_cb, phase_cb, progress_cb,
                done_cb, **kwargs)
        return _capture.CapcomSoundsPlusCapturePipeline(
            input_path, output_dir, log_cb, phase_cb, progress_cb, done_cb,
            game_db=self._game_db,
            duration_seconds=kwargs.get("duration_seconds", 180.0),
            frame_cb=kwargs.get("frame_cb"), capture_ready_cb=None)

    def _name(self, path):
        game = self.detect(path)
        return game.display if game else None

    def make_write_pipeline(self, original_path, assets_dir, output_path,
                            log_cb, phase_cb, progress_cb, done_cb):
        return _capcom_write.WritePipeline(
            original_path, assets_dir, output_path, log_cb, phase_cb,
            progress_cb, done_cb, detect=self._name)

    def make_revert_pipeline(self, source, assets_dir, rels, log_cb, phase_cb,
                             progress_cb, done_cb, is_device=False,
                             partition_override=None):
        return _capcom_write.RevertPipeline(
            source, assets_dir, rels, log_cb, phase_cb, progress_cb, done_cb,
            detect=self._name)

    def write_output_ext(self):
        return ".zip"

    def audio_slot_dirs(self, assets_dir):
        # not the capture's clips
        return [os.path.join(assets_dir, _capcom_write.AUDIO)]

    def audio_slot_exts(self, assets_dir):
        return (".wav",)

    def audio_forces_length_match(self, assets_dir=None):
        return True

    def audio_length_note(self):
        return _capcom_write.LENGTH_NOTE

    def write_install_help(self):
        return _sounds.INSTALL_HELP

    def extract_input_help(self):
        return ("Pick a MAME-format ROM zip for a Capcom game (e.g. "
                "`bbb109.zip` for Big Bang Bar, `kpb105.zip` for "
                "Kingpin).  Basic extract decodes every sound in the "
                "sound ROMs to a WAV; the PinMAME capture runs the game "
                "in attract mode (libpinmame) and records the DMD "
                "animations + audio as the game draws and plays them.")


def register():
    register_manufacturer(DataEastManufacturer())
    register_manufacturer(SegaManufacturer())
    register_manufacturer(CapcomManufacturer())
