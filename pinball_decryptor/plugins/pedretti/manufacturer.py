"""Pedretti Gaming manufacturer plugin (PAD-2105, PAD-2106).

The Funhouse 2.0 "Rudy's Nightmare" kit: its update file's sound packs are
decoded to plain OGG files, any of them can be swapped on the Audio tab, and
Write builds a small update carrying only the changed packs.  Its clips and
pictures can be swapped too (PAD-2163): Write writes their new hashes into
the game program, which checks them when it starts (``assetcheck``).

Tales of the Arabian Nights Remake (PAD-2106): its update zip's sounds and
display pictures are decoded to WAV and PNG files (``totan.py``), and Write
builds a full update zip with the changed ones in it.  Its display text
is edited in place in its program on the Text tab (``pp_text``, PAD-2159).
"""

import os

from ...core.registry import (Capabilities, Game, InputSpec, Manufacturer,
                              Prerequisite)
from ...core.usb_update import UsbUpdate
from .formats import (GAME_DISPLAY, GAME_KEY, TOTAN_DISPLAY, TOTAN_KEY, is_patch,
                      is_code_update, is_totan_update, totan_name_for, totan_root,
                      update_name_for)
from .pipeline import (ASSETS, CLIP_DIRS as FH2_CLIP_DIRS,
                       PICTURE_DIRS as FH2_PICTURE_DIRS, SOUNDS_DIR,
                       ExtractPipeline, WritePipeline)
from . import pipeline as _fh2
from .totan import (PICTURES_DIR, SOUNDS_DIR as TOTAN_SOUNDS_DIR,
                    TotanExtractPipeline, TotanWritePipeline)


def _fh2_dirs(assets_dir, names):
    root = os.path.join(assets_dir, *ASSETS.rstrip("/").split("/"))
    return [os.path.join(root, n) for n in names]


class PedrettiManufacturer(Manufacturer):
    key = "pedretti"
    display = "Pedretti Gaming"
    games = (Game(key=GAME_KEY, display=GAME_DISPLAY,
                  manufacturer_key="pedretti"),
             Game(key=TOTAN_KEY, display=TOTAN_DISPLAY,
                  manufacturer_key="pedretti"))
    logs_medium_noun = "SD card"        # PAD-2734: a Raspberry Pi's
    logs_target_kind = "sd_card"
    capabilities = Capabilities(
        card_logs=True,             # PAD-2734
        # parity: the updates are archives of game files, with no partitions
        # inside, so there is no Partition Explorer (PAD-2426)
        extract=True, write=True, modpack=True, apply_delta=False,
        mod_transfer=True,
        iso=False, replace_audio=True, settings_editor=True,
        audio_level_offset=True, audio_level_at_staging=True,  # PAD-2124
        # PAD-2425: the words as each sound's comment.  Funhouse 2.0's Write
        # finds a sound by its path in the pack, so no file is renamed.
        transcribe=True,
        # parity: no Auto-name music (PAD-2435).  Tried on both games: AcoustID
        # knew none of Funhouse 2.0's 48 long sounds, and Arabian Nights' longest
        # sound is 14 s, too short to look up.
        music_id=False,
        # PAD-2159: the Text tab, for TOTAN Remake only.  Its words are C
        # strings in its aarch64 program update/pp, edited in place
        # (pp_text), so none may grow.  Funhouse 2.0's words are drawn from
        # font sheets, not strings.
        replace_text=True,
        translate=True,
        # TOTAN Remake's decoded display pictures, and Funhouse 2.0's own
        # PNG pictures (PAD-2163)
        replace_image=True,
        # PAD-2163: Funhouse 2.0's MP4 clips.  TOTAN Remake has none: its
        # update holds no video file, its display is drawn from dtt.so
        # pictures.
        replace_video=True,
        # PAD-2362: the Video tab's "Check image..." and its source search
        # read Funhouse 2.0's clips through extract_videos().
        video_quality_report=True, video_source_search=True,
        # PAD-2384: custom modes inside TOTAN Remake's game program, put in by
        # Write (tools/pedretti_emu/modes)
        # PAD-2510: tools/pedretti_emu runs Arabian Nights from its update zip.
        # parity: Funhouse 2.0 is left out, its program needs the PinSound board's own Linux, which its updates lack
        emulate_pedretti=True,
        # PAD-2510: Write puts the project's video mode into TOTAN Remake's game program (video_modes.py).
        # parity: Funhouse 2.0 is left out, its own program draws with SDL and the player needs a z5 game's dots
        video_modes=True,
        ped_feed=True,              # PAD-2736
        pedretti_modes=True)  # TOTAN Remake and Funhouse 2.0 (PAD-2516), each its own rules host
    input_spec = InputSpec(
        label="Pedretti Gaming update files",
        extensions=(".code", ".zip"),
    )
    # the Extract tab's input row: one name for both games' files
    extract_input_label = "Update file"
    extract_phases = ("Detect", "Unpack", "Sounds", "Pictures", "Checksums",
                      "Done")
    write_phases = ("Detect", "Scan", "Repack", "Done")
    # Extract and Write are pure Python: gzip + tar, zip, the PinSound pack
    # format and CGC's sound and picture files.
    prerequisites = (
        Prerequisite(name="faster-whisper", where="host",
                     probe="python:faster_whisper",
                     reason="Auto-name call-outs: the spoken words as each "
                            "sound's comment",
                     install_hint="pip install faster-whisper"),
    )

    def patch_only(self, path, assets_dir=""):
        return "the full update (pinball-fh2-10.code)" if is_patch(path) else ""

    def version_layout(self, assets_dir):
        """Totan's sounds and pictures have their name behind a number."""
        import os
        from ...core.version_pairing import Layout
        packed = os.path.isfile(os.path.join(assets_dir, "sounds", "manifest.json"))
        return Layout(self.key, counted=r"(sounds|pictures)/" if packed else "")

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

    def plays_project(self, original_path):
        if original_path and not is_totan_update(original_path):    # parity: Funhouse 2.0's updates leave out its Linux
            return "the emulator can't run this game"
        return None                 # PAD-2770: totan.py TotanWritePipeline._hand_over

    def extract_videos(self, image_path, out_dir, log=None, progress=None,
                       cancel=None):
        """The update's clips only (PAD-2362); TOTAN Remake has none."""
        if is_totan_update(image_path):
            return 0
        self._need_fh2(image_path)
        return _fh2.extract_videos(image_path, out_dir, log, progress, cancel)

    def extract_stock_videos(self, image_path, out_dir, built=None, log=None,
                             progress=None, cancel=None):
        if is_totan_update(image_path):
            return 0
        self._need_fh2(image_path)
        return _fh2.extract_stock_videos(image_path, out_dir, built, log,
                                         progress, cancel)

    @staticmethod
    def _need_fh2(path):
        if not is_code_update(path):
            raise ValueError(f"{os.path.basename(path)} is not a Funhouse "
                             f"2.0 update file.")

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
        # TOTAN Remake's decoded display pictures, or Funhouse 2.0's
        # pictures, all but its font sheets (PAD-2163).
        totan = os.path.join(assets_dir, PICTURES_DIR)
        if os.path.isdir(totan):
            return [totan]
        return _fh2_dirs(assets_dir, FH2_PICTURE_DIRS)

    def video_slot_dirs(self, assets_dir):
        # Funhouse 2.0's clips (PAD-2163).  A TOTAN Remake project has no
        # Funhouse folders, so its Clips tab lists nothing: that game ships
        # no clips at all.
        return _fh2_dirs(assets_dir, FH2_CLIP_DIRS)

    def video_slot_exts(self, assets_dir):
        return (".mp4",)

    def video_length_note(self):
        return ("A new clip plays where the old one did. Keep it about as "
                "long, in case the game times the scene to the old clip.")

    def image_slot_exts(self, assets_dir):
        return (".png",)

    def image_note(self):
        return ("A new picture is scaled to the old one's size. Its "
                "see-through parts stay see-through on the display.")

    def audio_length_note(self):
        return ("A new sound plays at its own length, so it doesn't need to "
                "match the old one.")

    # PAD-2159: TOTAN's lines are edited in place in update/pp (pp_text)
    text_can_grow = False
    text_empty_hint = ("Extract a Tales of the Arabian Nights Remake update "
                       "to edit its text. Funhouse 2.0 has no text to edit "
                       "here.")

    def game_words(self, assets_dir):
        from .pp_text import ProgramWords
        return ProgramWords()

    def ensure_text_manifest(self, assets_dir, log_cb=None):
        from . import pp_text
        return pp_text.ensure_manifest(assets_dir, log_cb)

    def extract_input_help(self):
        return ("Extract a Funhouse 2.0 (Rudy's Nightmare) update file "
                "(`pinball-fh2-10.code`). Its sounds come out as OGG files, "
                "and you can swap them, its clips and its pictures.\n\n"
                "Or extract a Tales of the Arabian Nights Remake update zip "
                "from Pedretti's support site. Its sounds come out as WAV "
                "files and its display pictures as PNG files, and you can "
                "swap any of them.")

    def usb_update(self, output_path, original_path):
        root = totan_root(output_path)
        if root is not None:
            return UsbUpdate(
                output_path, "update", folder="update", unpack=root + "update/",
                steps=("Plug the stick into the USB cable inside the coin door.",
                       "In the menu, pick 2026 REMAKE MENU, then NETWORK, then UPDATE FROM USB DRIVE."))
        return UsbUpdate(
            output_path, update_name_for(os.path.basename(output_path)),
            takes=r"pinball-fh2-[a-z0-9_-]+\.code", like="pinball-fh2-1010_1.code",
            steps=("Use the kit's own USB stick. Put it back in the PinSound board and turn the machine on.",
                   "When the update is done, leave the stick in and turn the machine off and on again."))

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
