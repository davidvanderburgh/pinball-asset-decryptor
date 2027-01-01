"""Pinball Brothers manufacturer plugin."""

import os

from ...core.registry import (Capabilities, Game, InputSpec, Manufacturer,
                              PartitionImages, Prerequisite)
from ...core.usb_update import UsbUpdate
from .formats import (detect_game, detect_iso_game, is_iso_file, is_upd_file,
                      update_name_for)
from .games import GAME_DB
from .pipeline import (ExtractPipeline, IsoExtractPipeline, WritePipeline,
                       apply_delta, is_patch)


_GAMES = tuple(sorted(
    (Game(key=k, display=info["display"], manufacturer_key="pb")
     for k, info in GAME_DB.items()),
    key=lambda g: g.display.lower(),
))


class PBManufacturer(Manufacturer):
    key = "pb"
    display = "Pinball Brothers"
    games = _GAMES
    capabilities = Capabilities(
        card_logs=True,             # PAD-2734
        # PAD-2426: the ISOs are Clonezilla backups of the game disk
        partition_explorer=True,
        extract=True, write=True, modpack=True, apply_delta=True, iso=True,
        mod_transfer=True,
        replace_audio=True,
        transcribe=True,  # PAD-2360: the words as each sound's comment
        audio_level_offset=True, audio_level_at_staging=True,  # PAD-2124
        # Multi-boot (PAD-2374): one .upd carries several versions of Alien, ABBA or
        # Queen and a boot menu (tools/pbio_emu/mkpbmulti.py)
        multiboot=True,
        # PB re-archives the tar member-by-member with no extension filter, so
        # a loose video clip round-trips like audio does.  The tab self-empties
        # for games that ship none.
        replace_video=True,
        # PAD-2158: the pictures are loose .png files the programs load from
        # disk (Queen's media/pics/service menu art, UI sprites), re-archived
        # by the same member-by-member repack.
        replace_image=True,
        # PAD-2127: "Check card…" and "Best quality…" on the Video tab: a
        # .upd's clips stream out of its tarball, an ISO's come out of the
        # usual game-folder extract (extract_videos).
        video_quality_report=True,
        video_source_search=True,
        # PAD-1732: the lines on screen are C strings inside vidprog/pinprog
        # (plugins/pb/text.py); edited in place, so never longer
        replace_text=True,
        translate=True,
        # Predator (PAD-271): its two programs run in the app's Linux on an
        # emulated FAST Neuron (tools/pb_emu); Alien, ABBA and Queen on PB's
        # own emulated I/O board (tools/pbio_emu, PAD-315, PAD-326).
        emulate_pb=True,
        # PAD-2032: custom modes on every PB title (tools/pb_modes)
        pb_modes=True,
        # PAD-2140: factory defaults + high-score names compiled into pinprog
        # (plugins/pb/settings.py)
        settings_editor=True,
    )
    text_can_grow = False
    # PAD-1734: a line both programs hold (ADJUSTMENTS, TESTS, the champion
    # titles) is the name they pass each other: edited together
    text_rows_linked = True
    input_spec = InputSpec(
        label="PB game files",
        extensions=(".upd", ".iso"),
    )
    partition_images = PartitionImages(
        extensions=(".iso", ".img", ".raw"),
        noun="game file", label="PB game ISOs and disk images",
        field="Game File", hint="A game ISO, or a disk image (.img, .raw)",
        sub="Browse a Pinball Brothers game ISO or a disk image: see its "
            "partitions and files, preview pictures and text, and extract "
            "any file or folder.",
    )
    # PB .upd extraction is pure stdlib (gzip+tar).  The optional .iso
    # path needs WSL + e2fsprogs/debugfs for Alien/Queen Clonezilla.
    prerequisites = (
        Prerequisite(name="faster-whisper", where="host",
                     probe="python:faster_whisper",
                     reason="Auto-name call-outs: the spoken words as each "
                            "sound's comment",
                     install_hint="pip install faster-whisper"),
        Prerequisite(name="debugfs", where="wsl",
                     probe="command -v debugfs",
                     reason="Alien/Queen Clonezilla .iso extraction",
                     install_hint="apt-get install e2fsprogs (in WSL)"),
    )

    def open_partition_image(self, path):
        from ...core.clonezilla_image import BackupImage
        return BackupImage(path, read_only="")

    def detect(self, path):
        path_lower = path.lower()
        if path_lower.endswith(".iso"):
            key = detect_iso_game(path)
        else:
            key = detect_game(path)
        if key is None:
            return None
        info = GAME_DB[key]
        notes = "Clonezilla ISO" if path_lower.endswith(".iso") else ""
        return Game(key=key, display=info["display"],
                    manufacturer_key="pb", notes=notes)

    def make_extract_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb):
        if input_path.lower().endswith(".iso"):
            return IsoExtractPipeline(
                input_path, output_dir,
                log_cb, phase_cb, progress_cb, done_cb)
        return ExtractPipeline(
            input_path, output_dir,
            log_cb, phase_cb, progress_cb, done_cb)

    def extract_videos(self, image_path, out_dir, log=None, progress=None,
                       cancel=None):
        """A .upd's clips only, at their tar paths (PAD-2127); an ISO's
        read straight out of the backup inside it, under the folders its
        Extract makes (PAD-2453)."""
        if image_path.lower().endswith(".iso"):
            from ...core.image_videos import (clips_or_extract,
                                              extract_backup_videos)
            cbs = dict(log=log, progress=progress, cancel=cancel)
            iso = (GAME_DB.get(detect_iso_game(image_path)) or {}).get("iso")
            trees = (iso or {}).get("subtrees", ["/game", "/opt/game"])
            return clips_or_extract(
                lambda: extract_backup_videos(
                    image_path, [(t, t.rsplit("/", 1)[-1]) for t in trees],
                    out_dir, **cbs),
                lambda: super(PBManufacturer, self)
                .extract_videos(image_path, out_dir, **cbs),
                out_dir, log)
        import gzip
        import tarfile
        from ...core.image_videos import extract_tar_videos
        # through GzipFile: tarfile's "r|gz" stops at the first gzip piece, and a multi-boot has several
        with gzip.open(image_path) as g, tarfile.open(fileobj=g, mode="r|") as tf:
            return extract_tar_videos(tf, out_dir, log=log,
                                      progress=progress, cancel=cancel)

    def video_variants_offer(self, assets_dir, rels):
        # PAD-2135: random clips, kept with the title's modes (plugins/mode_clips.py); padvm_pbio.so picks one
        # each time the game's video player opens the clip
        from .. import mode_clips as MC
        return MC.offer(rels)

    def sound_modes_offer(self, assets_dir, rels):
        # PAD-2134: music modes and the sound options, kept with the title's modes (plugins/mode_sounds.py);
        # padvm_pbio.so swaps the sound the game plays
        from .. import mode_sounds as MS
        from . import custom_modes as CM
        label = CM.label_for_sounds(rels)
        port = CM.load_port(label) if label else None
        return MS.offer(rels, "" if label else MS.NO_TITLE, port=port, project=assets_dir,
                        picks="the MUSIC MODE row on PAD's settings page (hold both flipper buttons)")

    def plays_project(self, original_path):
        return None                 # PAD-2770: pipeline.py WritePipeline._hand_over

    def make_write_pipeline(self, original_path, assets_dir, output_path,
                            log_cb, phase_cb, progress_cb, done_cb):
        return WritePipeline(
            original_path, assets_dir, output_path,
            log_cb, phase_cb, progress_cb, done_cb)

    def write_name_for(self, original_path, name):
        # PAD-1731: a Clonezilla .iso can't be rebuilt, so its extract builds
        # a .upd game update carrying the changed files
        if not (original_path or "").lower().endswith(".iso"):
            return name
        return update_name_for(name, detect_iso_game(original_path))

    def patch_only(self, path, assets_dir=""):
        return "an older version" if is_patch(path) else ""

    def apply_delta(self, assets_dir, delta_path,
                    log_cb=None, progress_cb=None):
        return apply_delta(assets_dir, delta_path,
                           log_cb=log_cb, progress_cb=progress_cb)

    def game_words(self, assets_dir):
        from .text import ProgramWords
        return ProgramWords()

    def ensure_text_manifest(self, assets_dir, log_cb=None):
        # PAD-1732: projects extracted before the Text tab came to PB
        from .text import ensure_manifest
        return ensure_manifest(assets_dir, log_cb)

    def extract_input_help(self):
        return ("Extract a Pinball Brothers `.upd` update file, or a "
                "Clonezilla `.iso` (Alien / Queen).")

    def usb_update(self, output_path, original_path):
        name = os.path.basename(output_path)
        if not name.lower().startswith("pb"):
            name = update_name_for(name, detect_game(output_path))
        return UsbUpdate(
            output_path, name, takes=r"pb.*\.upd",
            steps=("Turn the machine on and plug the stick in.",
                   "Open the coin door, pick GAME UPDATE in the menu and press ENTER.",
                   "The machine restarts by itself when the update is done."))

    def write_install_help(self):
        return ("1. Copy the output .upd file to a USB drive formatted FAT32.\n"
                "2. With the machine running, insert the USB drive.\n"
                "3. From the coin door menu, select GAME UPDATE and press ENTER.\n"
                "4. The machine reboots automatically when the update finishes.")


# My machines (PAD-2128): a Pinball Brothers machine is the update or
# installer it runs.  PAD-2449: its newer code is on the maker's help desk.
from ...core import machine_kinds as _machine_kinds  # noqa: E402
from ...core import maker_downloads as _maker_downloads  # noqa: E402
from . import machine_info as _machine_info  # noqa: E402
_machine_kinds.register(
    "pb", "Pinball Brothers", _machine_info.identify, _machine_info.titles(),
    _machine_info.version_words, "update file",
    [("Pinball Brothers updates", "*.upd *.iso")],
    "a Pinball Brothers .upd update or installer", "pb-file",
    page=_machine_info.DESK, parse=_machine_info.parse_code_page,
    pages=_machine_info.PAGES, page_words="Pinball Brothers' help-desk pages",
    build_of=_machine_info.name_version)
_maker_downloads.register("pb", hosts=_machine_info.HOSTS,
                          find=_machine_info.find, patches=True)
