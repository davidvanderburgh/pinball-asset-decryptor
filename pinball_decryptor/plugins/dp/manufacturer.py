"""Dutch Pinball manufacturer plugin (The Big Lebowski + Alice in Wonderland)."""

from ...core.registry import (Capabilities, Game, InputSpec, Manufacturer,
                              PartitionImages, Prerequisite)
from ...core.usb_update import UsbUpdate
from . import alice
from .formats import delta_info, detect_game
from .games import GAME_DB
from .pipeline import (AaiwExtractPipeline, DpDirectSsdExtractPipeline,
                       DpDirectSsdWritePipeline, TblExtractPipeline,
                       TblWritePipeline, apply_delta)

_GAMES = tuple(
    Game(key=k, display=info["display"], manufacturer_key="dp")
    for k, info in GAME_DB.items()
)


class DutchPinballManufacturer(Manufacturer):
    key = "dp"
    display = "Dutch Pinball"
    games = _GAMES
    capabilities = Capabilities(
        card_logs=True,             # PAD-2734
        # PAD-2426: the Alice stick holds a Clonezilla backup of the game disk.
        # The Big Lebowski's updates are ZIPs of files, with no partitions
        partition_explorer=True,
        extract=True, write=True, modpack=True, apply_delta=True,
        mod_transfer=True,
        # PAD-2119: the Video Modes tab; its Make the machine's files writes the folder the Multi-boot tab's
        # Video mode row puts in the multi-boot update (core/video_mode/deliver.py).
        video_modes=True,
        decode_dmd=True, chain_deltas=True, direct_ssd=True,
        replace_audio=True,
        transcribe=True,  # PAD-2360: the words as each sound's comment
        # PAD-2435: Auto-name music.  A Big Lebowski machine's drive holds
        # whole released songs; its update .zip has only short clips of the
        # game's own, and Bride of Pinbot 2.0's and Alice's music is original.
        music_id=True,
        audio_level_offset=True, audio_level_at_staging=True,  # PAD-2124
        # AAIW ships loose .mp4 / .mov (ProRes 4444 with alpha) that the
        # Direct-SSD write repacks in place.  TBL's videos are .cdmd with no
        # inverse encoder, so video_slot_dirs() hides its decoded derivatives.
        replace_video=True,
        # Images tab (PAD-2158): AAIW's loose PNGs and TBL's single-frame
        # .cdmd stills (read and written by cdmd's picture codec).  Write
        # puts every changed file back on the card, so both ship.  TBL's
        # multi-frame .cdmd are clips (Videos tab), and the stills Extract
        # decodes under _DECODED VIDEOS are views only.
        replace_image=True,
        # PAD-2159: the Text tab.  TBL and Bride of Pinbot 2.0 are Python
        # games in a PyInstaller program; the rows are the lines their code
        # draws, edited in that program (tbl_text).  Most of their words are
        # pictures, on the Images tab.  AAIW's game is a native program
        # PAD does not edit the words of, so it has none.
        replace_text=True,
        translate=True,
        # PAD-2127: the Video tab's "Check image..." quality report and its
        # source search read this maker's clips through extract_videos().
        video_quality_report=True, video_source_search=True,
        # Emulate tab: The Big Lebowski off a machine's disk image, on the
        # game's own FakePinPROC (tools/dp_emu).
        emulate_dp=True,
        # Multi-boot (PAD-853): one TBL update zip, installed by the machine's
        # own USB update, carries several builds and a boot menu
        # (tools/dp_emu/mkdpmulti.py)
        multiboot=True,
        # Default Settings tab (PAD-2140): The Big Lebowski's factory
        # settings live in the update's database_default.db and its default
        # high-score initials in the attract module (plugins/dp/settings.py)
        settings_editor=True,
        # PAD-2155: custom modes inside the game's procgame (tools/proc_modes); Alice's on the rules engine
        # (PAD-2516, tools/dp_emu/modes)
        dp_modes=True,
    )
    # PAD-2159: AAIW has no text rows (see replace_text)
    text_empty_hint = ("Extract the game again to read its text. Alice in "
                       "Wonderland has no text to edit here.")

    def patch_only(self, path, assets_dir=""):
        import zipfile
        from .formats import delta_info
        if not path.lower().endswith(".zip"):
            return ""
        try:
            _version, bases = delta_info(path)
            with zipfile.ZipFile(path) as zf:
                # every Lebowski release carries the marker: 1.00 to 1.10 hold the whole game all the same (over 800
                # files), 1.15 only 171
                if len(zf.infolist()) >= 400:
                    return ""
        except Exception:                               # noqa: BLE001 - no readable zip: Extract says so
            return ""
        if bases is None:
            return ""
        return "version " + " or ".join(bases) if bases else "an older version"

    def version_layout(self, assets_dir):
        from .settings import VersionLayout
        return VersionLayout(self.key, made_dirs=("_DECODED VIDEOS",))

    def game_words(self, assets_dir):
        from .tbl_text import ProgramWords
        return ProgramWords()

    def ensure_text_manifest(self, assets_dir, log_cb=None):
        from . import tbl_text
        return tbl_text.ensure_manifest(assets_dir, log_cb)

    # Direct-SSD: read/write the game's physical SSD without an .img/.zip.
    direct_ssd_extract_phases = ("Copy from SSD", "Checksums")
    direct_ssd_write_phases = ("Scan", "Write to SSD")
    input_spec = InputSpec(
        label="Dutch Pinball files",
        extensions=(".zip", ".img"),
    )
    partition_images = PartitionImages(
        extensions=(".img", ".raw"),
        noun="disk image", label="Disk images",
        field="Disk Image",
        hint="The Alice in Wonderland .img, or a disk image (.img, .raw)",
        sub="Browse the Alice in Wonderland image or a disk image: see its "
            "partitions and files, preview pictures and text, and extract "
            "any file or folder.",
    )
    # The optional "decode DMD" checkbox toggles the colour dot-matrix shader
    # on TBL's decoded videos.  Off by default; the shader upscales 8x and
    # adds bloom, so it makes the decode noticeably slower.
    decode_dmd_label = ("Apply dot-matrix (DMD) display effect to "
                        "Big Lebowski videos (slower extract)")
    # Guidance shown beside the "updates to merge on top" picker.  Big
    # Lebowski releases are ALL "delta" zips, but the large ones are
    # complete; the user needs to start from a complete base.
    chain_deltas_help = (
        "Big Lebowski downloads are all 'delta' zips, but the large ones "
        "contain everything. Use a COMPLETE base as the Input above — the "
        "newest is v1.10, the ~997 MB download (the variant that installs "
        "'from version 0.58+', NOT the 80 MB 'from 1.01+' file). Then add "
        "the newest delta here (e.g. v1.15) to merge up to the latest — they "
        "are cumulative, so usually one delta is enough.\n"
        "Downloads: dutchpinball.com/the_big_lebowski_pinball_software")
    # Extract: Detect → Extract (unzip + baseline + merge deltas) → Decode
    # (TBL cdmd videos) → Finalize.
    extract_phases = ("Detect", "Extract", "Decode", "Finalize")
    # AAIW's image is read in pure Python (MBR, ext4, partclone, zstd).  WSL2
    # is only the fallback for an image that reader can't open.
    prerequisites = (
        Prerequisite(name="faster-whisper", where="host",
                     probe="python:faster_whisper",
                     reason="Auto-name call-outs: the spoken words as each "
                            "sound's comment",
                     install_hint="pip install faster-whisper"),
        Prerequisite(name="WSL2", where="wsl",
                     probe="echo ok",
                     reason="Alice in Wonderland: a second way to read a .img the "
                            "app can't open by itself",
                     install_hint="wsl --install -d Ubuntu"),
    )

    def open_partition_image(self, path):
        from ...core.clonezilla_image import BackupImage
        return BackupImage(path, read_only="")

    @staticmethod
    def _is_aaiw_input(input_path):
        # AAIW ships as a Clonezilla .img; TBL as a .zip.  The dot-matrix
        # shader and delta-merging are TBL-only, so they must hide for AAIW.
        return bool(input_path) and input_path.lower().endswith(".img")

    def decode_dmd_applies(self, input_path):
        # Both games have an optional video-processing toggle: a dot-matrix
        # shader for TBL, a ProRes->MP4 convert for AAIW.
        return self.capabilities.decode_dmd

    def decode_dmd_label_for(self, input_path):
        if self._is_aaiw_input(input_path):
            return ("Convert ProRes videos to MP4 (playable everywhere; "
                    "slower extract)")
        return self.decode_dmd_label

    def chain_deltas_applies(self, input_path):
        # Delta-merging is TBL-only (AAIW ships a full SSD image).
        return self.capabilities.chain_deltas and not self._is_aaiw_input(input_path)

    def audio_length_note(self):
        # Verified against the assets: each track's only sidecar is a
        # `volume: X` file — no duration / loop-length metadata anywhere — so
        # the engine plays the .wav as-is and loops it. Any length works.
        return ("Dutch Pinball plays tracks at their own length (the engine "
                "loops them), so no trimming is needed — leave “Trim / "
                "pad” off to keep your full song.")

    def video_slot_dirs(self, assets_dir):
        # TBL's only video-extension files are the decoded, non-repackable
        # .mp4s under _DECODED VIDEOS (its real videos are .cdmd, which have
        # no inverse encoder).  Walk every subfolder EXCEPT that one, so a TBL
        # extract surfaces no editable video while AAIW (loose .mp4/.mov under
        # its filesystem tree) scans normally.
        import os
        if not assets_dir or not os.path.isdir(assets_dir):
            return None
        try:
            from .pipeline import DECODED_DIR
        except ImportError:
            DECODED_DIR = "_DECODED VIDEOS"
        from ...core.checksums import NON_ASSET_DIRS     # PAD's own folders: merged and shared files, builds
        roots = [os.path.join(assets_dir, d) for d in os.listdir(assets_dir)
                 if d != DECODED_DIR and d not in NON_ASSET_DIRS
                 and os.path.isdir(os.path.join(assets_dir, d))]
        return roots or None

    def image_slot_dirs(self, assets_dir):
        # Every folder of the card except the stills and clips Extract
        # decodes for viewing (they never go back to the card).  A
        # nonexistent root lists nothing rather than the whole tree.
        import os
        roots = self.video_slot_dirs(assets_dir)
        if roots is None:
            return [os.path.join(assets_dir or "", ".no-pictures")]
        return roots

    def image_slot_exts(self, assets_dir):
        # The Big Lebowski's single-frame .cdmd stills are pictures too.
        from ...core.image import IMAGE_EXTS
        return IMAGE_EXTS + (".cdmd",)

    def sound_modes_offer(self, assets_dir, rels):
        # PAD-2358: music modes and the sound options, kept with the title's modes (plugins/mode_extras.py)
        from .. import mode_extras
        return mode_extras.sounds_offer("dp", assets_dir, rels)

    def video_variants_offer(self, assets_dir, rels):
        from .. import mode_extras
        return mode_extras.clips_offer("dp", assets_dir, rels)

    def video_slot_exts(self, assets_dir):
        # Add The Big Lebowski's native .cdmd colour-DMD clips to the standard
        # video set so they're replaceable (re-encoded back into .cdmd via the
        # registered backend).  AAIW has no .cdmd, so this is harmless there;
        # non-video .cdmd (font glyphs, single-frame stills) are filtered out
        # by the scan because the backend reports them as not-a-video.
        from ...core.video import VIDEO_EXTS
        return VIDEO_EXTS + (".cdmd",)

    def video_length_note(self):
        return ("Dutch Pinball plays clips at their own length, so trimming "
                "usually isn't needed. Big Lebowski .cdmd clips keep the "
                "original's frame count so they stay in sync with their "
                "sound; Alice in Wonderland's .mov clips are ProRes 4444 with "
                "transparency — that alpha channel is kept when your "
                "replacement is re-encoded.")

    def detect(self, path):
        key = detect_game(path)
        if key is None:
            return None
        info = GAME_DB[key]
        notes = ("Clonezilla installer image" if key == "aaiw"
                 else "Software update")
        return Game(key=key, display=info["display"],
                    manufacturer_key="dp", notes=notes)

    def make_extract_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb,
                              decode_dmd=False, deltas=None):
        # `decode_dmd` is the GUI's dot-matrix-shader toggle; `deltas` is the
        # optional list of delta updates to merge on top.  Both apply to TBL
        # only — AAIW ships real video and a full SSD image, so it ignores
        # them.
        if detect_game(input_path) == "aaiw":
            # For AAIW the toggle means "convert ProRes .mov -> H.264 .mp4".
            return AaiwExtractPipeline(
                input_path, output_dir, log_cb, phase_cb, progress_cb, done_cb,
                convert_video=decode_dmd)
        return TblExtractPipeline(
            input_path, output_dir, log_cb, phase_cb, progress_cb, done_cb,
            dmd=decode_dmd, deltas=deltas)

    def extract_videos(self, image_path, out_dir, log=None, progress=None,
                       cancel=None):
        """The clips alone, at the paths Extract gives them (PAD-2453): out
        of The Big Lebowski's update ZIP, or out of the disk backup on
        Alice's stick."""
        from ...core import image_videos as iv
        cbs = dict(log=log, progress=progress, cancel=cancel)
        exts = self.video_slot_exts(out_dir)

        def read():
            if detect_game(image_path) == "aaiw":
                return iv.extract_backup_videos(
                    image_path, [(GAME_DB["aaiw"]["asset_subtree"], ".")],
                    out_dir, exts=exts, **cbs)
            import zipfile
            with zipfile.ZipFile(image_path) as zf:
                # a .cdmd plays for as long as the .wav beside it
                return iv.extract_zip_videos(zf, out_dir, exts=exts,
                                             beside=(".wav",), **cbs)

        return iv.clips_or_extract(
            read,
            lambda: super(DutchPinballManufacturer, self).extract_videos(
                image_path, out_dir, **cbs),
            out_dir, log)

    def plays_project(self, original_path):
        return None                 # PAD-2770: pipeline.py TblWritePipeline._hand_over, alice.py

    def make_write_pipeline(self, original_path, assets_dir, output_path,
                            log_cb, phase_cb, progress_cb, done_cb):
        if detect_game(original_path) == "aaiw" or alice.is_project(assets_dir):     # PAD-2516
            return alice.AliceWritePipeline(original_path, assets_dir, output_path,
                                            log_cb, phase_cb, progress_cb, done_cb)
        return TblWritePipeline(
            original_path, assets_dir, output_path,
            log_cb, phase_cb, progress_cb, done_cb)

    def make_direct_ssd_extract_pipeline(
            self, device_path, output_dir,
            log_cb, phase_cb, progress_cb, done_cb,
            partition_override=None):
        return DpDirectSsdExtractPipeline(
            device_path, output_dir, log_cb, phase_cb, progress_cb, done_cb,
            partition_override=partition_override)

    def make_direct_ssd_write_pipeline(
            self, device_path, assets_dir,
            log_cb, phase_cb, progress_cb, done_cb,
            partition_override=None):
        return DpDirectSsdWritePipeline(
            device_path, assets_dir, log_cb, phase_cb, progress_cb, done_cb,
            partition_override=partition_override)

    def apply_delta(self, assets_dir, delta_path,
                    log_cb=None, progress_cb=None):
        return apply_delta(assets_dir, delta_path,
                           log_cb=log_cb, progress_cb=progress_cb)

    def extract_input_help(self):
        return ("Extract a Big Lebowski update `.zip` (full or delta), or an "
                "Alice's Adventures in Wonderland full-image `.img`.")

    def write_output_ext(self):
        return ".zip"                                   # Alice's too, though its game comes as an .img (PAD-2516)

    def write_name_for(self, original_path, name):
        if detect_game(original_path or "") != "aaiw":
            return name
        return alice.stick_name(name)                   # the machine's updater can't take a space

    def usb_update(self, output_path, original_path):
        if alice.is_update(output_path):
            return UsbUpdate(
                output_path, alice.stick_name(output_path), takes=alice.NAME, like="alice-update.zip", alone=True,
                steps=("Plug the stick into the machine and switch the machine on: it installs the update by itself, "
                       "and removes the file from the stick.",
                       "When the game is up, switch the machine off and on once more. Custom modes start then."))
        if detect_game(output_path) != "tbl":
            return UsbUpdate(output_path, why="This is not an update PAD built for a Dutch Pinball game.")
        # the machine lists TBL-v<digits.dots>.zip and unpacks its <version>/
        # folder, so the name has to say the version that is inside
        version = delta_info(output_path)[0]
        name = _machine_info.update_name(output_path, version)
        prefix = name.split("-")[0]
        return UsbUpdate(
            output_path, name, takes=prefix + r"-v[\d.]+\.zip",
            like="BOP2-v1.21.zip" if prefix == "BOP2" else "TBL-v1.15.zip",
            steps=("Plug the stick into the machine.",
                   "In the service menu, pick Software, then USB Update, and install the new version.",
                   "Then pick the new version in Version Select.",
                   "The list leaves out versions the machine already has. To install %s again, delete the old "
                   "one in Version Select first." % version))



# My machines (PAD-2128): a Dutch Pinball machine is the update or image it
# runs, and each game's page on dutchpinball.com says when a newer build is out.
from ...core import machine_kinds as _machine_kinds  # noqa: E402
from . import machine_info as _machine_info  # noqa: E402
_machine_kinds.register(
    "dp", "Dutch Pinball", _machine_info.identify, _machine_info.titles(),
    _machine_info.version_words, "update file",
    [("Dutch Pinball updates and images", "*.zip *.img")],
    "a Dutch Pinball update .zip or full image", "dp-file",
    stock=_machine_info.STOCK,
    page=_machine_info.HUB, parse=_machine_info.parse_code_page,
    pages=_machine_info.PAGES, page_words="Dutch Pinball's game pages")

# My machines' Get button (PAD-2446)
from ...core import maker_downloads as _maker_downloads  # noqa: E402
_maker_downloads.register("dp", _machine_info.parse_code_files,
                          _machine_info.HOSTS,
                          none={"aaiw": "Dutch Pinball shares this file on another site's web page, "
                                        "so PAD can't download it."})
