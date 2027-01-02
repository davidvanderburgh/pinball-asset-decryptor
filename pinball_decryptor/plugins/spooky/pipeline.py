"""Extract and Write pipelines for all Spooky game formats.

These mirror the Spooky-specific decryption/encryption flow but are wired
into the unified app's :class:`BasePipeline` contract.
"""

import json
import os
import shutil
import struct
import threading
import zipfile

from ...core import project_carrier, zip_patch
from ...core.checksums import generate_checksums, modified_files, read_checksums
from ...core.extract_feed import NO_FEED
from ...core.pipeline_base import BasePipeline as _CoreBasePipeline
from ...core.progress_plan import WRITE_STEPS
from ...core.pipeline_base import PipelineError  # re-exported for callers
from ..ap.crypto import AesPkgReader, AesPkgWriter      # the same container, another key
from .crypto import AES_KEYS, decrypt_aes_pkg
from .formats import (GENERATED_DIRS, GameFile, _scan_for_tar, create_tar, create_tar_gz,
                      detect_game, extract_card, extract_tar_gz,
                      extract_zip, lay_changes, plan_tree)
from .games import (GAME_DB, GODOT_GAMES, GPG_PASSPHRASES, P3_GAMES,
                    PINHECK_INSTALL, UNITY_GAMES, USB_NAMING,
                    USB_NAMING_BY_FORMAT)
from .gpg import (decrypt_gpg_symmetric, encrypt_gpg_symmetric,
                  sign_beetlejuice, strip_gpg_signature)


META_FILE = ".spooky_meta"


# ---------------------------------------------------------------------------
# Spooky-flavored base pipeline
# ---------------------------------------------------------------------------
# The unified BasePipeline uses ``self._log`` / ``self._set_phase`` etc.
# Spooky's pipeline code reads more naturally with short aliases plus a
# threading.Event-based cancel that supports being passed into helpers
# (e.g. p3_video.convert_all_vids).

class _BasePipeline(_CoreBasePipeline):
    PLAN_CALLBACKS = ("phase", "progress", "done")

    def __init__(self, log_cb, phase_cb, progress_cb, done_cb,
                 indeterminate_cb=None):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.log = log_cb
        self.phase = phase_cb
        self.progress = progress_cb
        self.done = done_cb
        self.indeterminate = indeterminate_cb or (lambda desc="": None)
        self._cancelled = threading.Event()

    def cancel(self):
        self._cancelled.set()

    @property
    def cancelled(self):
        return self._cancelled.is_set()

    def run(self):
        self.begin_plan()
        try:
            self._run_phases()
        except Exception as e:
            self.log(f"Error: {e}", "error")
            self.done(False, str(e))


# ---------------------------------------------------------------------------
# Extract pipeline (any Spooky input → folder of decrypted assets)
# ---------------------------------------------------------------------------

class ExtractPipeline(_BasePipeline):
    PLAN_KIND = "spooky-extract"
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Unpacking the game", 120),
        ("Taking checksums", 15),
        ("Finishing", 2),
    )

    def __init__(self, input_path, output_dir, log_cb, phase_cb, progress_cb,
                 done_cb, indeterminate_cb=None, convert_vids=False,
                 extract_categories=None, videos_only=False):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb,
                         indeterminate_cb)
        self.input_path = input_path
        self.output_dir = output_dir
        self.game_file = None
        self.convert_vids = convert_vids
        #: PAD-2125: the Extract tab's "Godot project" box (off by default)
        self.godot_project = bool((extract_categories or {}).get("godot"))
        # PAD-2127: just the shipped clips, for the Video tab's quality
        # report and source search -- no Unity / Godot derivatives (never a
        # slot) and no checksums (the folder is thrown away).
        self.videos_only = videos_only
        self._infos = None          # the zip's directory, when the update is one
        self._only = None
        if videos_only:
            from ...core.image_videos import is_video_name
            self._only = is_video_name

    def _run_phases(self):
        # Phase 0: Detect
        self.phase(0)
        self.log("Detecting game format...")

        self.game_file = detect_game(self.input_path)
        if not self.game_file:
            ext = os.path.splitext(self.input_path)[1]
            if ext.lower() == ".img":
                self.done(False, "This card image holds no game the app knows. "
                                 "It opens the SD cards of Rob Zombie, America's "
                                 "Most Haunted, Domino's and Jetsons.")
                return
            self.done(False, f"Unrecognized file format: {ext}")
            return

        fmt = self.game_file.format_type
        if fmt == "clonezilla":
            return self._run_clonezilla()

        self.log(f"Detected: {self.game_file.game_name} "
                 f"({'SD card image' if self.game_file.card_image else self.game_file.ext})",
                 "success")
        if not self.game_file.card_image:
            self.log(f"Format: {fmt}")
        try:
            file_size = os.path.getsize(self.input_path)
            self.log(f"File size: {file_size / (1024**3):.2f} GB")
        except OSError:
            pass

        if fmt == "aes_pkg":
            self._handle_encrypted_unsupported()
            return

        if self.cancelled:
            self.done(False, "Canceled")
            return

        # Phase 1: Decrypt / strip signature
        self.phase(1)
        os.makedirs(self.output_dir, exist_ok=True)
        if not self.videos_only:
            self.feed.begin()

        if fmt in ("rm_pkg", "ac_pkg"):
            self._extract_aes_pkg()
        elif fmt in ("um_pkg", "h78_pkg"):
            self._extract_gpg_symmetric_pkg()
        elif fmt in ("tar_gz", "plain_tar"):
            self._extract_tar_gz()
        elif fmt == "gpg_tar_gz":
            self._extract_gpg_tar_gz()
        elif fmt == "plain_zip":
            self._extract_plain_zip()
        else:
            self.done(False, f"Unknown format type: {fmt}")
            return

        if self.cancelled:
            self.done(False, "Canceled")
            return

        if self.videos_only:
            self.done(True, "Read the clips of %s." % self.game_file.game_name)
            return

        # Engine-specific loose-asset extraction
        if self.game_file.game_name in UNITY_GAMES:
            self._extract_unity_assets_from_output()
        if self.game_file.game_name in GODOT_GAMES:
            self._extract_godot_pck_from_output()
        if self.convert_vids and self.game_file.game_name in P3_GAMES:
            self._convert_p3_vids()

        # Phase 2: Checksums
        self.phase(2)
        self.log("Generating checksums...")
        self.indeterminate("Generating checksums...")
        n = generate_checksums(self.output_dir,
                               log_cb=self.log, progress_cb=self.progress)
        if self._infos:             # PAD-2811: a Write then knows which files it can copy as they are
            zip_patch.note(self.output_dir, read_checksums(self.output_dir), self._infos)
        self._write_meta(self.output_dir)

        # Phase 3: Done
        self.phase(3)
        self._log_summary_from_dir(self.output_dir)
        self.done(True,
            f"Successfully extracted {n} files from "
            f"{self.game_file.game_name} to:\n{self.output_dir}")

    # ------------------------------------------------------------------
    # Format-specific decrypt/extract handlers
    # ------------------------------------------------------------------

    def _handle_encrypted_unsupported(self):
        name = self.game_file.game_name
        self.log(f"This .pkg file ({name}) uses AES-256-CBC encryption "
                 f"with an unknown key.", "error")
        self.done(False,
            f"{name}: AES-256-CBC encrypted with unknown key.\n\n"
            f"This game's encryption key has not been found. "
            f"Use the Clonezilla restore image instead to extract assets.")

    def _archive_feed(self):
        """Who hears about the archive's files as they land.  Nobody on a game
        whose real assets are converted out of them afterwards: the lists
        open once those are there too."""
        name = self.game_file.game_name
        more = (name in UNITY_GAMES or name in GODOT_GAMES
                or (self.convert_vids and name in P3_GAMES))
        return NO_FEED if more or self.videos_only else self.feed

    def _extract_aes_pkg(self):
        fmt = self.game_file.format_type
        key = AES_KEYS[fmt]
        if self.videos_only:
            # Same container as American Pinball's: decrypt the ZIP's
            # directory and its clips in place, not the whole archive.
            self.log("Reading the clips out of the AES-256-CBC package...")
            with AesPkgReader(self.input_path, key) as raw:
                files = extract_zip(raw, self.output_dir,
                                    progress_cb=lambda d, t, n:
                                    self.progress(d, t, n), only=self._only)
            self.log(f"Extracted {len(files)} files", "success")
            return
        self.log("Decrypting AES-256-CBC...")
        temp_zip = os.path.join(self.output_dir, "_temp_decrypted.zip")
        try:
            decrypt_aes_pkg(
                self.input_path, temp_zip, key,
                progress_cb=lambda d, t: self.progress(d, t, "Decrypting..."))
            self.log("Decryption successful - valid ZIP archive", "success")
        except Exception:
            if os.path.exists(temp_zip):
                os.remove(temp_zip)
            raise

        if self.cancelled:
            os.remove(temp_zip)
            self.done(False, "Canceled")
            return

        # We're already in phase 1 (Decrypt); the inline ZIP extract that
        # follows lives within the same logical phase.
        self.log("Extracting ZIP archive...")
        try:
            files = extract_zip(
                temp_zip, self.output_dir,
                progress_cb=lambda d, t, n: self.progress(d, t, n),
                only=self._only, feed=self._archive_feed())
            self.log(f"Extracted {len(files)} files", "success")
            self._note_zip(temp_zip)
        finally:
            os.remove(temp_zip)

    def _extract_gpg_symmetric_pkg(self):
        fmt = self.game_file.format_type
        passphrase = GPG_PASSPHRASES[fmt]
        self.log("Decrypting GPG symmetric (password-encrypted)...")
        temp_tar = os.path.join(self.output_dir, "_temp_decrypted.tar.gz")
        try:
            decrypt_gpg_symmetric(
                self.input_path, temp_tar, passphrase,
                progress_cb=lambda d, t: self.progress(d, t, "Decrypting..."))
            self.log("Decryption successful - valid tar.gz archive", "success")
        except Exception:
            if os.path.exists(temp_tar):
                os.remove(temp_tar)
            raise

        if self.cancelled:
            os.remove(temp_tar)
            self.done(False, "Canceled")
            return

        self.log("Extracting tar.gz archive...")
        try:
            if not self.videos_only:
                self._stash_project(temp_tar)
            files = extract_tar_gz(
                temp_tar, self.output_dir,
                progress_cb=lambda d, t, n: self.progress(d, t, n),
                only=self._only, feed=self._archive_feed())
            self.log(f"Extracted {len(files)} files", "success")
        finally:
            os.remove(temp_tar)

    def _stash_project(self, archive):
        """PAD-2482: the project PAD put in this update, kept aside: only the decrypted archive shows it."""
        from ...core import project_carrier
        from .manufacturer import SpookyManufacturer
        project_carrier.stash(SpookyManufacturer, archive, self.output_dir, self.log)

    def _extract_tar_gz(self):
        self.log("No encryption - extracting archive directly...")
        if self.cancelled:
            self.done(False, "Canceled")
            return
        files = extract_tar_gz(
            self.input_path, self.output_dir,
            progress_cb=lambda d, t, n: self.progress(d, t, n),
                only=self._only, feed=self._archive_feed())
        self.log(f"Extracted {len(files)} files", "success")

    def _extract_gpg_tar_gz(self):
        self.log("Stripping GPG signature...")
        temp_tar = os.path.join(self.output_dir, "_temp_stripped.tar.gz")
        try:
            strip_gpg_signature(
                self.input_path, temp_tar,
                progress_cb=lambda d, t: self.progress(d, t, "Stripping GPG..."))
            self.log("GPG signature stripped", "success")
        except Exception:
            if os.path.exists(temp_tar):
                os.remove(temp_tar)
            raise

        if self.cancelled:
            os.remove(temp_tar)
            self.done(False, "Canceled")
            return

        self.log("Extracting tar.gz archive...")
        try:
            if not self.videos_only:
                self._stash_project(temp_tar)
            files = extract_tar_gz(
                temp_tar, self.output_dir,
                progress_cb=lambda d, t, n: self.progress(d, t, n),
                only=self._only, feed=self._archive_feed())
            self.log(f"Extracted {len(files)} files", "success")
        finally:
            os.remove(temp_tar)

    def _extract_plain_zip(self):
        if self.game_file.card_image:
            self.log("Copying the game's files off the card image...")
            files = extract_card(
                self.input_path, self.output_dir,
                progress_cb=lambda d, t, n: self.progress(d, t, n),
                only=self._only, feed=self._archive_feed(),
                cancelled=lambda: self.cancelled)
            self.log(f"Extracted {len(files)} files", "success")
            return
        self.log("No encryption - extracting ZIP directly...")
        if self.cancelled:
            self.done(False, "Canceled")
            return
        files = extract_zip(
            self.input_path, self.output_dir,
            progress_cb=lambda d, t, n: self.progress(d, t, n),
                only=self._only, feed=self._archive_feed())
        self.log(f"Extracted {len(files)} files", "success")
        self._note_zip(self.input_path)

    def _note_zip(self, path):
        with zipfile.ZipFile(path) as z:
            self._infos = z.infolist()

    # ------------------------------------------------------------------
    # Clonezilla path
    # ------------------------------------------------------------------

    def _run_clonezilla(self):
        from .clonezilla import (PARTITION_GAME_KEY, check_errors,
                                 detect_clonezilla_game, extract_clonezilla,
                                 get_game_key_for_partition)
        from .executor import DockerExecutor, create_executor

        part_key, part_info = detect_clonezilla_game(self.input_path)
        if part_key is None:
            self.done(False,
                f"Cannot identify game from filename: "
                f"{os.path.basename(self.input_path)}\n\n"
                f"Rename the file to include a game name (e.g., 'beetlejuice', "
                f"'evil_dead', 'scooby', 'tcm', 'acnc', 'h78', 'um', 'lt', "
                f"'rick_and_morty').")
            return

        game_key = get_game_key_for_partition(part_key)
        game_display = GAME_DB.get(game_key, {}).get("display", part_key)

        self.log(f"Detected Clonezilla restore image: {game_display}",
                 "success")
        self.log(f"Partition: {part_info['game_partition']} "
                 f"({part_info['compression']})")

        executor = create_executor()
        backend = type(executor).__name__.replace("Executor", "")
        self.log(f"Checking {backend} prerequisites...")
        errors = check_errors(executor)
        if errors:
            for err in errors:
                self.log(f"  Missing: {err}", "error")
            self.done(False,
                f"{backend} prerequisites not met. Clonezilla extraction "
                f"requires partclone and debugfs.\n\n" + "\n".join(errors))
            return
        self.log(f"{backend} prerequisites OK", "success")

        if self.cancelled:
            self.done(False, "Canceled")
            return

        os.makedirs(self.output_dir, exist_ok=True)
        self.feed.begin()
        self.phase(1)
        try:
            extract_clonezilla(
                self.input_path, self.output_dir,
                executor=executor, game_key=part_key,
                progress_cb=lambda s, t, d: self.progress(s, t, d),
                log_cb=self.log,
                indeterminate_cb=lambda desc: self.indeterminate(desc))
        except Exception as e:
            self.done(False, f"Clonezilla extraction failed: {e}")
            return
        finally:
            if isinstance(executor, DockerExecutor):
                executor.stop_container()

        if self.cancelled:
            self.done(False, "Canceled")
            return

        if game_display in UNITY_GAMES:
            self.log("Detected Unity game - extracting loose assets...")
            self._extract_unity_from_dir(self.output_dir)
        if game_display in GODOT_GAMES:
            self.log("Detected Godot game - extracting PCK assets...")
            self._extract_godot_from_dir(self.output_dir)

        self.phase(2)
        self.log("Generating checksums...")
        self.indeterminate("Generating checksums...")
        n = generate_checksums(self.output_dir,
                               log_cb=self.log, progress_cb=self.progress)

        meta = {
            "game": game_display,
            "game_key": game_key,
            "format": "clonezilla",
            "ext": os.path.splitext(self.input_path)[1],
            "source": os.path.basename(self.input_path),
        }
        with open(os.path.join(self.output_dir, META_FILE), "w") as f:
            json.dump(meta, f, indent=2)

        self.phase(3)
        self._log_summary_from_dir(self.output_dir)
        self.done(True,
            f"Successfully extracted {n} files from {game_display} to:\n"
            f"{self.output_dir}")

    # ------------------------------------------------------------------
    # Engine-specific loose-asset extraction
    # ------------------------------------------------------------------

    def _extract_unity_assets_from_output(self):
        from .unity import check_unitypy, extract_unity_assets

        if not check_unitypy():
            self.log("UnityPy not installed - skipping loose asset extraction",
                     "warning")
            self.log("Install with: pip install UnityPy", "warning")
            return

        data_dir = self._find_unity_data_dir(self.output_dir)
        if not data_dir:
            self.log("No Unity main_Data directory found - skipping", "warning")
            return

        self.log(f"Extracting Unity assets from "
                 f"{os.path.relpath(data_dir, self.output_dir)}...")
        assets_dir = os.path.join(self.output_dir, "_extracted_assets")
        try:
            extracted = extract_unity_assets(
                data_dir, assets_dir,
                progress_cb=lambda d, t, n: self.progress(d, t, n),
                log_cb=self.log)
            self.log(f"Extracted {len(extracted)} loose assets "
                     f"(video/audio/textures)", "success")
        except Exception as e:
            self.log(f"Unity extraction error: {e}", "error")
        self._unity_text(self.output_dir)

    def _extract_unity_from_dir(self, output_dir):
        from .unity import check_unitypy, extract_unity_assets

        if not check_unitypy():
            self.log("UnityPy not installed - skipping loose asset extraction",
                     "warning")
            return

        data_dir = self._find_unity_data_dir(output_dir)
        if not data_dir:
            self.log("No Unity main_Data directory found in extracted files",
                     "warning")
            return

        assets_dir = os.path.join(output_dir, "_extracted_assets")
        try:
            extracted = extract_unity_assets(
                data_dir, assets_dir,
                progress_cb=lambda d, t, n: self.progress(d, t, n),
                log_cb=self.log)
            self.log(f"Extracted {len(extracted)} loose assets", "success")
        except Exception as e:
            self.log(f"Unity extraction error: {e}", "error")
        self._unity_text(output_dir)

    def _unity_text(self, output_dir):
        """PAD-2159: the Text tab's lines, from the scenes and the game's
        code (spooky/unity_text)."""
        from . import unity_text
        try:
            unity_text.extract_text(output_dir, self.log)
        except Exception as e:
            self.log(f"Could not read the game's text: {e}", "warning")

    @staticmethod
    def _find_unity_data_dir(root_dir):
        for root, _dirs, files in os.walk(root_dir):
            if os.path.basename(root) == "main_Data":
                if any(f.endswith(".assets") for f in files):
                    return root
        return None

    def _extract_godot_pck_from_output(self):
        from .godot import extract_godot_pck

        binary_path = self._find_godot_binary(self.output_dir)
        if not binary_path:
            self.log("No main.x86_64 found - skipping Godot PCK extraction",
                     "warning")
            return

        try:
            extracted = extract_godot_pck(
                binary_path, self.output_dir,
                progress_cb=lambda d, t, n: self.progress(d, t, n),
                log_cb=self.log)
            self.log(f"Extracted {len(extracted)} Godot assets", "success")
        except Exception as e:
            self.log(f"Godot PCK extraction error: {e}", "error")
        self._godot_project(binary_path, self.output_dir)

    def _extract_godot_from_dir(self, output_dir):
        from .godot import extract_godot_pck

        binary_path = self._find_godot_binary(output_dir)
        if not binary_path:
            self.log("No main.x86_64 found in extracted files", "warning")
            return
        try:
            extracted = extract_godot_pck(
                binary_path, output_dir,
                progress_cb=lambda d, t, n: self.progress(d, t, n),
                log_cb=self.log)
            self.log(f"Extracted {len(extracted)} Godot assets", "success")
        except Exception as e:
            self.log(f"Godot PCK extraction error: {e}", "error")
        self._godot_project(binary_path, output_dir)

    def _godot_project(self, binary_path, output_dir):
        """PAD-2125: the game's Godot pack as a project the Godot editor
        opens, when the Extract tab's box asks for one."""
        if not self.godot_project or self.cancelled:
            return
        from . import godot_project as GPJ
        self.log("Saving the game's Godot screens as a Godot editor "
                 "project...")
        try:
            GPJ.extract(binary_path, output_dir, self.log,
                        progress=lambda d, t, n: self.progress(d, t, n),
                        cancel=lambda: self.cancelled)
        except Exception as e:                            # noqa: BLE001
            self.log(f"Godot project left out: {e}", "warning")
            return
        # PAD-2159: the scenes' and scripts' screen text, for the Text tab
        from ..stern import godot_text
        godot_text.extract_text(output_dir, self.log)

    @staticmethod
    def _find_godot_binary(root_dir):
        for root, _dirs, files in os.walk(root_dir):
            for f in files:
                if f == "main.x86_64":
                    return os.path.join(root, f)
        return None

    def _convert_p3_vids(self):
        from .p3_video import convert_all_vids, find_ffmpeg

        ffmpeg_path = find_ffmpeg()
        if not ffmpeg_path:
            self.log("ffmpeg not found - skipping VID to MP4 conversion",
                     "warning")
            return
        self.log(f"Using ffmpeg: {ffmpeg_path}")

        vid_count = 0
        for root, _dirs, files in os.walk(self.output_dir):
            if "_extracted_assets" in root.split(os.sep):
                continue
            for f in files:
                if f.upper().endswith(".VID"):
                    vid_count += 1

        if vid_count == 0:
            return

        self.log(f"Converting {vid_count} VID files to MP4...")
        generated_dir = os.path.join(self.output_dir, "_extracted_assets")
        converted = convert_all_vids(
            self.output_dir, generated_dir,
            progress_cb=lambda d, t, n: self.progress(d, t, n),
            log_cb=self.log,
            cancel_event=self._cancelled)
        if converted:
            self.log(f"Converted {len(converted)}/{vid_count} VID files",
                     "success")

    # ------------------------------------------------------------------
    # Bookkeeping
    # ------------------------------------------------------------------

    def _write_meta(self, output_dir):
        meta = {
            "game": self.game_file.game_name,
            "game_key": self.game_file.game_key,
            "format": self.game_file.format_type,
            "ext": self.game_file.ext,
            "source": os.path.basename(self.input_path),
        }
        with open(os.path.join(output_dir, META_FILE), "w") as f:
            json.dump(meta, f, indent=2)

    def _log_summary_from_dir(self, output_dir):
        ext_counts = {}
        for root, _dirs, files in os.walk(output_dir):
            for f in files:
                if f.startswith("."):
                    continue
                _, ext = os.path.splitext(f)
                ext = ext.lower()
                if ext:
                    ext_counts[ext] = ext_counts.get(ext, 0) + 1

        if not ext_counts:
            return
        self.log("--- Extracted Content Summary ---")
        for ext, count in sorted(ext_counts.items(), key=lambda x: -x[1])[:15]:
            self.log(f"  {ext}: {count} files")
        if len(ext_counts) > 15:
            self.log(f"  ... and {len(ext_counts) - 15} more types")


# ---------------------------------------------------------------------------
# Write pipeline (modified assets folder → installable game file)
# ---------------------------------------------------------------------------

class WritePipeline(_BasePipeline):
    PLAN_KIND = "spooky-write"
    PLAN_BEFORE = WRITE_STEPS
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Finding what you changed", 10),
        ("Building the update", 120),
        ("Finishing", 2),
    )

    #: the files remote access adds to the update (PAD-2157), set by run(); None leaves it out
    pad_extras = None
    #: PAD-2770: a core.lay_over.LayOver when the changes are for the emulator: nothing is packed
    lay_over = None

    def __init__(self, original_path, assets_dir, output_path,
                 log_cb, phase_cb, progress_cb, done_cb,
                 indeterminate_cb=None, keep_audio_length=False):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb,
                         indeterminate_cb)
        # Spooky reads format/game from .spooky_meta written by the Extract
        # step; the original is only what a zip's unchanged files are copied
        # from (PAD-2811), and a Write does without it when it must.
        self.original_path = original_path
        self.assets_dir = assets_dir
        self.output_path = output_path
        self.keep_audio_length = keep_audio_length
        self.audio_actions = {}
        #: PAD-1417: the Modes tab's custom modes for this title, packed with the update
        self.pad_modes = None
        #: PAD-2157: the files remote access adds (plugins/spooky/remote_access.py), and its setting
        self.pad_extras = None
        self._remote = None
        #: PAD-2140: {"settings": {row: value}, "high_scores": {label: {...}}}
        #: from the Default Settings tab (app._hand_default_settings)
        self.default_settings = None
        self._baked = {}
        #: {name: file mode} of the zip update just written
        self.package_modes = {}
        #: PAD-2125: {program in the update: rebuilt file} from the Godot project
        self.programs = {}

    def _run_phases(self):
        # Phase 0: Detect
        self.phase(0)

        meta_path = os.path.join(self.assets_dir, META_FILE)
        if not os.path.isfile(meta_path):
            self.done(False,
                f"No {META_FILE} file found in:\n  {self.assets_dir}\n\n"
                f"Run Extract first to extract assets.")
            return
        with open(meta_path) as f:
            meta = json.load(f)

        format_type = meta["format"]
        game_name = meta["game"]
        ext = meta.get("ext", "")
        self.log(f"Game: {game_name} ({ext})")

        if format_type in ("clonezilla", "aes_pkg"):
            self.done(False,
                f"This game format ({format_type}) cannot be re-packaged.\n\n"
                f"You can view and extract the assets, but creating a valid "
                f"update file is not possible for this format.")
            return

        # Phase 1: Scan changes (the unified WRITE_PHASES is
        # ["Detect", "Scan", "Repack", "Cleanup"])
        self.phase(1)
        changed, added, removed = self._scan_changes()
        total_changes = len(changed) + len(added) + len(removed)
        self.pad_modes = self._custom_modes(meta, format_type)
        game_key = next((k for k, v in GAME_DB.items() if v["display"] == game_name), "")
        try:
            from . import remote_access as spooky_remote
            self._remote = None if self.lay_over is not None else spooky_remote.usable(
                game_key, spooky_remote.config_for(self.assets_dir), self.log)
            self.pad_extras = spooky_remote.extras(self.assets_dir, self._remote, game_key, self.log)
        except spooky_remote.RemoteAccessError as e:
            self.done(False, str(e))
            return
        self._baked = self._baked_defaults(format_type)
        total_changes += len(self._baked)
        # PAD-2499: the project is built out of the main.x86_64 on disk, so what the asset
        # folders change in that file goes in first; built before it, the rebuilt program
        # was the one packed and those pictures never reached the machine.
        # (With nothing changed there, a picture an earlier build put in still has to come out.)
        from .godot_project import PROJECT_DIR
        if ((total_changes or self.pad_modes or self.pad_extras
             or os.path.isdir(os.path.join(self.assets_dir, PROJECT_DIR)))
                and not self._write_assets(changed, added, removed, total_changes)):
            return
        work = None
        try:
            work = self._godot_programs(format_type)
        except Exception as e:                            # noqa: BLE001
            self.done(False, f"The Godot project's changes can't go into the "
                             f"update: {e}")
            return
        try:
            if self.lay_over is not None:
                self._hand_over(format_type, total_changes)
                return
            self._write_rest(meta, format_type, game_name, ext, changed, added,
                             total_changes)
        finally:
            if work:
                shutil.rmtree(work, ignore_errors=True)

    def _write_assets(self, changed, added, removed, total_changes):
        """Put the changed sounds and pictures into the game files; False when the run ended here."""
        if total_changes:
            self.log(f"Changes detected: {len(changed)} modified, "
                     f"{len(added)} added, {len(removed)} removed", "success")
        for f in changed[:10]:
            self.log(f"  Modified: {f}")
        for f in added[:10]:
            self.log(f"  Added: {f}")
        for f in removed[:10]:
            self.log(f"  Removed: {f}")
        if total_changes > 30:
            self.log(f"  ... and {total_changes - 30} more")

        if self.cancelled:
            self.done(False, "Canceled")
            return False

        self._process_audio(changed)
        if self.cancelled:
            self.done(False, "Canceled")
            return False
        if not self._process_textures(changed):
            return False
        if self.cancelled:
            self.done(False, "Canceled")
            return False
        return True

    def _godot_programs(self, format_type):
        """PAD-2125: rebuild main.x86_64 from the Godot project's changed
        files into :attr:`programs`; the scratch folder to remove after."""
        from . import godot_project as GPJ
        if not os.path.isdir(os.path.join(self.assets_dir, GPJ.PROJECT_DIR)):
            return None
        from ...core.checksums import read_checksums
        from ...core import pad_temp
        work = pad_temp.mkdtemp(prefix="pad_spooky_godot_")
        try:
            self.programs = GPJ.build_programs(
                self.assets_dir, read_checksums(self.assets_dir), work,
                self.log, cancel=lambda: self.cancelled)
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise
        if self.programs and format_type not in ("tar_gz", "plain_tar"):
            shutil.rmtree(work, ignore_errors=True)
            raise RuntimeError("only a tar update can carry a rebuilt "
                               "main.x86_64")
        return work

    def _hand_over(self, format_type, total_changes):
        """PAD-2770: the changes to the emulator, in place of being packed.  Remote access is for the machine, so it is
        not in them."""
        lay = self.lay_over
        if total_changes or self.programs or self.pad_modes:
            self.phase(2)
            # asked again: putting the sounds and pictures in changed the game's own files
            from ...core.checksums import modified_files, read_checksums
            baseline = read_checksums(self.assets_dir)
            files = {rel.replace("\\", "/") for _full, rel in _scan_for_tar(self.assets_dir)[0]}
            changed = modified_files(self.assets_dir, {r: m for r, m in baseline.items() if r in files})
            changed += [r for r in files if r not in baseline and r.rsplit("/", 1)[-1] != ".DS_Store"]
            zipped = format_type in ("rm_pkg", "ac_pkg", "plain_zip")
            names = ()
            if zipped:
                opened, src = self._original_zip(format_type)
                if src is not None:
                    names = [n for n in src.namelist() if not n.endswith("/")]
                    src.close()
                    opened.close()
            lay_changes(lay, self.assets_dir, changed,
                        [r for r in baseline if r not in files and not r.startswith("godot_project/")],
                        pad_modes=self._modes_beside_defaults() if format_type == "plain_tar" else self.pad_modes,
                        replace=self._baked, swaps=self.programs, zipped=zipped, original=names)
            lay.changed = total_changes + len(self.programs)
        if self.cancelled:
            self.done(False, "Canceled")
            return
        self.phase(3)
        self.done(True, "")

    def _write_rest(self, meta, format_type, game_name, ext, changed, added,
                    total_changes):
        if self.programs:
            self.log("Godot project: main.x86_64 rebuilt with your changes.",
                     "success")
        if total_changes == 0 and self.programs:
            self.log("No other asset changes: the update carries the Godot "
                     "project's changes.")
        elif total_changes == len(self._baked) and self._baked:
            self.log("No asset changes: the update carries your default settings.")
        elif total_changes == 0 and self.pad_modes:
            self.log("No asset changes: the update carries your custom modes alone.")
        elif total_changes == 0 and self.pad_extras:
            self.log("No asset changes: the update carries the remote access setting alone.")
        elif total_changes == 0:
            self.done(False,
                "No changes detected. Modify some files in the assets "
                "folder and try again.")
            return

        if self.cancelled:
            self.done(False, "Canceled")
            return

        # Phase 2: Repack
        self.phase(2)
        if not self._build_output(format_type):
            return
        if self._remote is not None:
            from . import remote_access as spooky_remote
            game_key = next((k for k, v in GAME_DB.items() if v["display"] == game_name), "")
            spooky_remote.write_send_record(self.output_path, self.assets_dir, game_key, changed + added,
                                            self._remote, self.pad_modes, meta.get("source", ""), self.log,
                                            package_modes=self.package_modes)

        if self.cancelled:
            self.done(False, "Canceled")
            return

        # Phase 3: Cleanup / Done
        self.phase(3)
        self.log("--- Installation Instructions ---")
        if game_name in P3_GAMES:
            # onto the game's SD card: see PINHECK_INSTALL
            for line in PINHECK_INSTALL.splitlines()[1:]:
                self.log(line)
            self.done(True,
                f"Successfully packaged modified {game_name} assets to:\n"
                f"{self.output_path}\n\n"
                f"Build / flash SD card on the Write tab puts it on the "
                f"game's SD card.")
            return
        naming = USB_NAMING_BY_FORMAT.get(format_type) or USB_NAMING.get(
            ext, meta.get("source") or os.path.basename(self.output_path))
        self.log(f"1. Copy to USB drive root")
        self.log(f"2. Naming convention: {naming}")
        self.log("3. Insert USB into machine and follow update prompts")

        self.done(True,
            f"Successfully packaged modified {game_name} assets to:\n"
            f"{self.output_path}\n\n"
            f"USB naming: {naming}")

    # ------------------------------------------------------------------
    # Format dispatch
    # ------------------------------------------------------------------

    def _build_output(self, format_type):
        out = self.output_path
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)

        if format_type in ("rm_pkg", "ac_pkg", "plain_zip"):
            return self._build_zip(format_type)
        # parity: the rest are tars.  A tar.gz is one compressed stream with
        # no files in it to copy (create_tar_gz); Looney Tunes' plain tar is
        # not compressed, so its Write only copies as it is.
        if format_type in ("um_pkg", "h78_pkg"):
            return self._build_gpg_symmetric_pkg(format_type)
        if format_type == "tar_gz":
            self.log("Creating tar.gz archive...")
            create_tar_gz(self.assets_dir, out,
                          progress_cb=lambda d, t, n: self.progress(d, t, n),
                          pad_modes=self.pad_modes,
                          swaps=self.programs, extras=self.pad_extras)
            if self.carry is not None:
                self.carry.tail(out)
            self.log(f"Archive created: "
                     f"{os.path.getsize(out) / (1024**3):.2f} GB", "success")
            return True
        if format_type == "plain_tar":
            self.log("Creating tar archive...")
            create_tar(self.assets_dir, out,
                       progress_cb=lambda d, t, n: self.progress(d, t, n),
                       pad_modes=self._modes_beside_defaults(),
                       replace=self._baked, swaps=self.programs, extras=self.pad_extras)
            if self.carry is not None:
                self.carry.tail(out)
            self.log(f"Archive created: "
                     f"{os.path.getsize(out) / (1024**3):.2f} GB", "success")
            return True
        if format_type == "gpg_tar_gz":
            return self._build_gpg_tar_gz()

        self.done(False, f"Cannot re-package format: {format_type}")
        return False

    def _modes_beside_defaults(self):
        """The custom modes as the tar writer takes them, with their
        ``override.cfg`` folded into the default settings' one when both
        carry one (Looney Tunes: one file names every autoload)."""
        from .settings import OVERRIDE_CFG, merge_override
        pm = self.pad_modes
        if not pm or len(pm) < 4 or not self._baked:
            return pm
        mine = [k for k in self._baked
                if k.rsplit("/", 1)[-1] == OVERRIDE_CFG]
        if not mine:
            return pm
        top = []
        for path, data, mode in pm[3]:
            if path.rsplit("/", 1)[-1] == OVERRIDE_CFG:
                text = data.decode("utf-8") if isinstance(data, bytes) \
                    else open(data, encoding="utf-8").read()
                k = mine[0]
                self._baked[k] = merge_override(
                    text, self._baked[k].decode("utf-8")).encode("utf-8")
            else:
                top.append((path, data, mode))
        return tuple(pm[:3]) + (top,) + tuple(pm[4:])

    def _baked_defaults(self, format_type):
        """``{relative path: bytes}`` of the settings templates with the
        Default Settings tab's values written in ({} when none, or for a
        game whose defaults this can't change)."""
        from ...core import default_settings as DS
        want = self.default_settings
        if DS.is_empty(want):
            return {}
        if format_type not in ("rm_pkg", "ac_pkg", "um_pkg", "h78_pkg",
                               "plain_tar"):
            self.log("  This game keeps its factory settings inside the game "
                     "program, so the Default Settings tab's changes are "
                     "not in this update.", "warning")
            self.default_settings = None    # not in this build (app._on_done)
            return {}
        from . import settings
        try:
            _n, files = settings.bake(self.assets_dir, want.get("settings"),
                                      want.get("high_scores"), log=self.log)
        except Exception as e:                          # noqa: BLE001
            self.log("  Couldn't write the default settings (%s); the "
                     "update keeps the game's own." % e, "warning")
            self.default_settings = None    # not in this build (app._on_done)
            return {}
        return files

    def _original_zip(self, format_type):
        """(the original update's file, its zip), decrypted as it is read; (None, None) when it cannot be."""
        if (self.original_path or "").lower().endswith(".img"):
            return None, None                   # a pinHeck SD card: its files were never in a zip
        opened = None
        try:
            key = AES_KEYS.get(format_type)
            opened = AesPkgReader(self.original_path, key) if key else open(self.original_path, "rb")
            return opened, zipfile.ZipFile(opened)
        except (OSError, TypeError, ValueError, struct.error, zipfile.BadZipFile, NotImplementedError) as e:
            if opened is not None:
                opened.close()
            self.log(f"The original update could not be read ({e}), so every file is packed from the project folder.",
                     "warning")
            return None, None

    def _build_zip(self, format_type):
        """A zip update, plain or encrypted, in one pass: unchanged files are copied from the original as they are
        (PAD-2811, as American Pinball's PAD-2768).  False when it was canceled; the file that was there stays."""
        # asked now: putting the sounds and pictures in changed the game's own files
        baseline = read_checksums(self.assets_dir)
        changed = set(modified_files(self.assets_dir, baseline))
        bundle = self.carry.packed() if self.carry is not None else None
        try:
            try:
                self._write_zip(format_type, True, baseline, changed, bundle)
            except zip_patch.SourceError as e:
                self.log(f"The original update is damaged ({e}), so every file is packed from the project folder.",
                         "warning")
                self._write_zip(format_type, False, baseline, changed, bundle)
        except zip_patch.Cancelled:
            self.done(False, "Canceled")
            return False
        self.log(f"Update created: {os.path.getsize(self.output_path) / (1024**3):.2f} GB", "success")
        return True

    def _write_zip(self, format_type, use_original, baseline, changed, bundle):
        def stopped():
            return self.cancelled

        if stopped():
            raise zip_patch.Cancelled
        self.log("Building the update...")
        key = AES_KEYS.get(format_type)
        with (AesPkgWriter(self.output_path, key, pad=b"\0") if key
              else zip_patch.PartialFile(self.output_path)) as out:
            opened, src = self._original_zip(format_type) if use_original else (None, None)
            try:
                same = zip_patch.unchanged(
                    self.assets_dir, baseline, changed, src, stopped,
                    lambda n: self.log(f"  Comparing {n} file(s) with the original update. The next Write skips "
                                       f"this.")) if src else ()
                if stopped():
                    raise zip_patch.Cancelled
                plan = plan_tree(self.assets_dir, src, same, self.pad_modes, self._baked, self.pad_extras)
                self.package_modes = {n: plan.mode(n) for n in plan.namelist()}
                if bundle:
                    plan.put_file(project_carrier.NAME, bundle, 0o644, (2020, 1, 1, 0, 0, 0), stored=True)
                self.log(f"  {plan.copied()} unchanged file(s) copied as they are, {plan.packed()} packed.")
                plan.write(out, lambda d, t, n: self.progress(d, t, n), stopped,
                           spool_dir=os.path.dirname(os.path.abspath(self.output_path)), check=True)
            finally:
                if opened is not None:              # before the new one may take its place
                    src.close()
                    opened.close()

    def _build_gpg_symmetric_pkg(self, format_type):
        passphrase = GPG_PASSPHRASES[format_type]
        self.log("Creating tar.gz archive...")
        temp_tar = self.output_path + ".tmp.tar.gz"
        try:
            create_tar_gz(self.assets_dir, temp_tar,
                          progress_cb=lambda d, t, n: self.progress(d, t, n),
                          pad_modes=self.pad_modes, replace=self._baked, extras=self.pad_extras)
            self.log(f"tar.gz created: "
                     f"{os.path.getsize(temp_tar) / (1024**3):.2f} GB",
                     "success")
            if self.cancelled:
                return False
            if self.carry is not None:
                self.carry.tail(temp_tar)
            self.log("Encrypting with GPG symmetric (AES-256)...")
            encrypt_gpg_symmetric(temp_tar, self.output_path, passphrase,
                                  progress_cb=lambda d, t: self.progress(d, t,
                                                                        "Encrypting..."))
            self.log(f"Encrypted .pkg: "
                     f"{os.path.getsize(self.output_path) / (1024**3):.2f} GB",
                     "success")
        finally:
            if os.path.exists(temp_tar):
                os.remove(temp_tar)
        return True

    def _build_gpg_tar_gz(self):
        self.log("Creating tar.gz archive...")
        temp_tar = self.output_path + ".tmp.tar.gz"
        try:
            create_tar_gz(self.assets_dir, temp_tar,
                          progress_cb=lambda d, t, n: self.progress(d, t, n),
                          pad_modes=self.pad_modes, extras=self.pad_extras)
            self.log(f"tar.gz created: "
                     f"{os.path.getsize(temp_tar) / (1024**3):.2f} GB",
                     "success")
            if self.cancelled:
                return False
            if self.carry is not None:
                self.carry.tail(temp_tar)
            self.log("Wrapping in GPG signed message...")
            self.log("Note: signed with throwaway key - machine will show "
                     "signature warning (operator clicks AGREE to proceed)",
                     "warning")
            sign_beetlejuice(temp_tar, self.output_path,
                             progress_cb=lambda d, t: self.progress(d, t,
                                                                   "Signing..."))
            self.log(f"Signed .beetlejuice: "
                     f"{os.path.getsize(self.output_path) / (1024**3):.2f} GB",
                     "success")
        finally:
            if os.path.exists(temp_tar):
                os.remove(temp_tar)
        return True

    # ------------------------------------------------------------------
    # Change scanner + audio fixup
    # ------------------------------------------------------------------

    def _custom_modes(self, meta, format_type):
        """PAD-1417: the person's custom modes for this title (Modes tab) as Write packs them,
        or None.  Modes with problems stay out, and the log says so, loudly."""
        if format_type not in ("tar_gz", "gpg_tar_gz", "um_pkg", "h78_pkg", "plain_tar", "rm_pkg", "ac_pkg",
                               "plain_zip"):
            return None
        try:
            from . import custom_modes as SM
            from .. import mode_access
            from ...core import title_buttons
            label = SM.label_for_extract(self.assets_dir, meta)
            if not label:
                title_buttons.sync("spooky_modes", SM, "", self.assets_dir, log=self.log)
                return None
            try:                                            # PAD-2135: the Video tab's random clips, beside the modes
                SM.sync_clips(label, self.assets_dir, log=lambda m, lv="info": self.log(m, lv))
            except Exception as e:                          # noqa: BLE001 - the rest still goes
                self.log("Random clips skipped: %s" % e, "warning")
            try:                                            # PAD-2497: the Themes tab's themes
                SM.sync_themes(label, self.assets_dir, log=lambda m, lv="info": self.log(m, lv))
            except Exception as e:                          # noqa: BLE001 - the rest still goes
                self.log("Themes skipped: %s" % e, "warning")
            try:                                            # PAD-2134: the Audio tab's music modes and sounds
                SM.sync_sounds(label, self.assets_dir, log=lambda m, lv="info": self.log(m, lv))
            except Exception as e:                          # noqa: BLE001 - the rest still goes
                self.log("Music modes and sounds skipped: %s" % e, "warning")
            title_buttons.sync("spooky_modes", SM, label, self.assets_dir, log=self.log)   # PAD-2373
            try:                                            # PAD-2370: the spoken scores' and captions' words, as the Modes tab's build
                mode_access.sync(SM.title_dir(label, seed=False), log=self.log, project=self.assets_dir, title=(SM, label),
                                 progress=lambda n, of: self.progress(n, of, "Timing the captions' words…"),
                                 cancel=lambda: self.cancelled)
            except Exception as e:                          # noqa: BLE001 - the rest still goes
                self.log("The words for spoken scores and captions could not be made (%s)." % e, "warning")
            pm = SM.write_pad_modes(label, self.assets_dir)
        except ValueError as e:
            self.log("Your custom modes for this game are NOT in this update - the Modes "
                     "tab's check found problems: %s" % e, "warning")
            return None
        except Exception as e:                              # noqa: BLE001 - assets still go
            self.log("Custom modes skipped: %s" % e, "warning")
            return None
        if pm:
            n = getattr(pm[1], "modes", None)
            if n is None:
                n = sum(1 for rel, _s, _m in pm[0] if rel.endswith(".mode"))
            if n:
                self.log("Custom modes: %d mode(s) from the Modes tab go in, with the runtime; %s"
                         % (n, SM.loads_how(label)), "success")
            from ...core import staged_modes
            extras = staged_modes.title_extras(SM, label)       # PAD-2438
            if extras:
                self.log("Added to this update: %s." % staged_modes.extras_words(extras), "success")
        return pm

    def _process_textures(self, changed_files):
        """PAD-2158: pictures edited on the Images tab go back into the
        game's own files before the tree is packed (Unity: .assets;
        Godot: the PCK inside the game binary)."""
        prefix = "_extracted_assets/textures/"
        edited = [f[len(prefix):] for f in changed_files
                  if f.startswith(prefix) and "/" not in f[len(prefix):]
                  and f.lower().endswith((".png", ".webp"))]
        data_dir = self._game_unity_data_dir()
        if data_dir is None:
            return self._process_godot_textures(edited, changed_files)
        edited = [f for f in edited if f.lower().endswith(".png")]
        from ...core import staged_originals
        rel = os.path.relpath(data_dir, self.assets_dir).replace(os.sep, "/")
        rebuilt = set()
        if edited or any(
                r.startswith(rel + "/") and r.endswith(".assets")
                for r in staged_originals.snapshot_rels(self.assets_dir)):
            from .unity import apply_texture_edits, check_unitypy
            if not check_unitypy():
                self.done(False, "Pictures were changed, but putting them "
                                 "back needs UnityPy, which is not installed.")
                return False
            self.log(f"Putting {len(edited)} picture(s) back into the "
                     f"game...")
            try:
                apply_texture_edits(self.assets_dir, data_dir, edited,
                                    log_cb=self.log, rebuilt=rebuilt)
            except Exception as e:
                self.done(False, f"A picture could not go back into the "
                                 f"game: {e}")
                return False
        if not self._process_unity_videos(changed_files, data_dir, rebuilt):
            return False
        return self._process_unity_text(data_dir, rebuilt)

    def _process_unity_videos(self, changed_files, data_dir, rebuilt):
        """PAD-2203: clips replaced on the Video tab go back into the game
        (unity.apply_video_edits), after the pictures, before the text."""
        from .unity import (PAD_VIDEO_RESOURCE, VIDEOS_DIR,
                            apply_video_edits, check_unitypy)
        prefix = f"_extracted_assets/{VIDEOS_DIR}/"
        edited = sorted(f[len(prefix):] for f in changed_files
                        if f.startswith(prefix))
        if not edited and not os.path.exists(
                os.path.join(data_dir, PAD_VIDEO_RESOURCE)):
            return True
        if edited and not check_unitypy():
            self.done(False, "Videos were changed, but putting them back "
                             "needs UnityPy, which is not installed.")
            return False
        if edited:
            self.log(f"Putting {len(edited)} video(s) back into the game...")
        try:
            apply_video_edits(self.assets_dir, data_dir, edited,
                              log_cb=self.log, rebuilt=rebuilt)
        except Exception as e:
            self.done(False, f"A video could not go back into the game: {e}")
            return False
        return True

    def _process_unity_text(self, data_dir, rebuilt):
        """PAD-2159: the Text tab's lines go into the game's scenes and
        code (spooky/unity_text), on top of the pictures."""
        from ...core import text_manifest
        from ...core import staged_originals
        rel = os.path.relpath(data_dir, self.assets_dir).replace(os.sep, "/")
        try:
            edits = text_manifest.changed(self.assets_dir)
        except (OSError, ValueError):
            edits = {}
        if not rebuilt and not any(k.startswith(rel + "/") for k in edits) \
                and not any(r.startswith(rel + "/") for r in
                            staged_originals.snapshot_rels(self.assets_dir)):
            return True
        from .unity import check_unitypy
        if not check_unitypy():
            self.done(False, "Text was changed, but putting it into the game "
                             "needs UnityPy, which is not installed.")
            return False
        from . import unity_text
        try:
            n = unity_text.apply_text_edits(self.assets_dir, data_dir,
                                            rebuilt=rebuilt, log_cb=self.log)
        except Exception as e:
            self.done(False, f"The text could not go into the game: {e}")
            return False
        if n:
            self.log(f"Text: {n} line(s) put into the game", "success")
        return True

    def _process_godot_textures(self, edited, changed_files=()):
        binary = self._game_godot_binary()
        if binary is None:
            return True
        # PAD-2578: the edited sounds as well; until then a Looney Tunes sound never left the project folder
        prefix = "_extracted_assets/audio/"
        names = [f[len(prefix):] for f in changed_files if f.startswith(prefix)]
        sounds = [n for n in names if n.lower().endswith(".wav")]
        for n in names:
            if n not in sounds:
                self.log(f"{n} is NOT in this update: PAD can put .wav sounds back into this game, "
                         f"not .ogg music yet.", "warning")
        from .godot import apply_pck_texture_edits
        if edited:
            self.log(f"Putting {len(edited)} picture(s) back into the "
                     f"game...")
        if sounds:
            self.log(f"Putting {len(sounds)} sound(s) back into the game...")
        try:
            apply_pck_texture_edits(self.assets_dir, binary, edited,
                                    log_cb=self.log, sounds=sounds)
        except Exception as e:
            self.done(False, f"A picture or sound could not go back into the game: "
                             f"{e}")
            return False
        return True

    def _game_godot_binary(self):
        """The game tree's Godot binary (its PCK holds the pictures), never
        one inside the app's own folders."""
        for root, dirs, files in os.walk(self.assets_dir):
            dirs[:] = [d for d in dirs if not d.startswith(".")
                       and d not in GENERATED_DIRS]
            if "main.x86_64" in files:
                return os.path.join(root, "main.x86_64")
        return None

    def _game_unity_data_dir(self):
        """The game tree's ``main_Data`` (Unity titles), never one inside
        the app's own folders (.orig/ keeps pristine copies)."""
        for root, dirs, files in os.walk(self.assets_dir):
            dirs[:] = [d for d in dirs if not d.startswith(".")
                       and d not in GENERATED_DIRS]
            if (os.path.basename(root) == "main_Data"
                    and any(f.endswith(".assets") for f in files)):
                return root
        return None

    def _scan_changes(self):
        from ...core.checksums import (modified_files, pad_entries_at_root,
                                       read_checksums)

        baseline = read_checksums(self.assets_dir)
        # the app's own folders and sidecars, so the change list says what
        # ships (PAD-2124: the .orig/ stock snapshots listed as "Added")
        skip = pad_entries_at_root(self.assets_dir)

        current = set()
        for root, dirs, files in os.walk(self.assets_dir):
            if os.path.normcase(root) == os.path.normcase(self.assets_dir):
                # the app's own folders and a repository's (PAD-2108) hold no
                # asset; nor does the Godot project (PAD-2125), whose changes
                # go in through main.x86_64
                dirs[:] = [d for d in dirs if d not in skip
                           and d != "godot_project"]
                files = [f for f in files if f not in skip]
            for fname in files:
                if fname.startswith("."):
                    continue
                full = os.path.join(root, fname)
                rel = os.path.relpath(full, self.assets_dir).replace("\\", "/")
                current.add(rel)

        changed = modified_files(
            self.assets_dir,
            {rel: md5 for rel, md5 in baseline.items() if rel in current})

        # the replaced Unity clips' file is the app's own, rebuilt each Write
        added = [f for f in current if f not in baseline
                 and f.rsplit("/", 1)[-1] != "pad_videos.resource"]
        removed = [f for f in baseline if f not in current
                   and not f.startswith("godot_project/")]
        return changed, added, removed

    def _process_audio(self, changed_files):
        from .audio import detect_audio_info

        audio_exts = {".wav", ".ogg"}
        audio_files = [f for f in changed_files
                       if os.path.splitext(f)[1].lower() in audio_exts]
        if not audio_files:
            return

        self.log(f"Processing {len(audio_files)} modified audio file(s)...")
        for i, rel_path in enumerate(audio_files):
            if self.cancelled:
                return
            full_path = os.path.join(self.assets_dir, rel_path)
            if not os.path.isfile(full_path):
                continue
            current_info = detect_audio_info(full_path)
            if current_info is None:
                continue
            actions = []
            if current_info.compressed:
                from .audio import _ffmpeg_convert_wav
                if _ffmpeg_convert_wav(full_path, current_info):
                    actions.append(f"converted {current_info.codec} to PCM")
            if actions:
                self.audio_actions[rel_path] = actions
                self.log(f"  {rel_path}: {'; '.join(actions)}")
            self.progress(i + 1, len(audio_files),
                          f"Audio: {os.path.basename(rel_path)}")

        if self.audio_actions:
            self.log(f"Processed {len(self.audio_actions)} audio file(s)",
                     "success")
