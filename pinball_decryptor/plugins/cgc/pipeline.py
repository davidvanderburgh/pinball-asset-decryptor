"""Extract + Write pipelines for CGC `.img` installer files.

Both pipelines walk three layers of nested disk images:

    installer.img --[MBR]-> P3 (ext4) --[debugfs dump]-> emmc.img
    emmc.img      --[MBR]-> P2 (ext4) --[debugfs rdump]-> assets

Extract goes top->bottom and writes asset files to the user's output dir.
Write reverses the chain: replaces files in P2 with debugfs `-w`, writes
the modified emmc.img back into installer P3, then patches the modified
P3 bytes back into the original installer.img -- giving a USB-flashable
installer.img with the user's audio/binary/logo changes baked in.

We never re-create the .img from scratch -- it'd lose the FAT16 boot
partition's uBoot binaries.  We only patch the bytes inside the existing
ext4 partitions, preserving everything else byte-for-byte.

All ext4-aware work happens in the executor (WSL on Windows, native on
Linux and macOS) since Python has no in-tree ext4 writer.
"""

import hashlib
import json
import os
import posixpath
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zipfile

from ...core.checksums import (CHECKSUMS_FILE, NON_ASSET_DIRS,
                               TRACKING_SIDECARS, generate_checksums,
                               is_other_extract,
                               md5_file, read_checksums)
from ...core import build_record, hashcache, runtime
from ...core.extract_feed import NO_FEED
from ...core.executor import CommandError, create_executor, run_code
from ...core.card_map import card_kw
from ...core.pipeline_base import BasePipeline, PipelineError
from ...core.progress_plan import WRITE_STEPS
from ...core.project_carrier import NAME as CARRIED
from ...core.elevated_flash import flash_image_with_privileges
from ...core.rawdevice import (SKIP_VERIFY_LOG, FlashCancelled, FlashError,
                              RawDeviceFile, _disk_offline_for_write,
                              _locked_volumes, format_size, is_device_path,
                              system_disk_refusal)
from ...core import staged_originals
from ...core.staged_originals import ORIG_DIR
from ...core.transcribe import CALLOUTS_CSV
from ..williams import wpc_extract
from .wpc_pictures import PICTURES_DIR as _PICTURES_DIR
from .formats import (detect_game, find_card_layout, find_data_partition,
                      find_game_partition, is_img_file, open_card,
                      read_mbr_partitions)
from .games import GAME_DB, asset_subtrees
from . import mapped_edit as ME
from . import mods as M
from . import remote_access as RA
from . import video_modes as VM
from ...core import pad_temp


# CGC's WPC remakes (MM/AFM/MB) ship the original Williams WPC ROM
# inside their assets.  We decode that ROM into PNG scenes + MP4
# animations + font sheets just like the Williams plugin -- the
# data is identical bytes.  Rendered at pixel_size=15 each 128x32
# DMD becomes a 1920x480 PNG, matching the LCD-backbox width on
# the actual CGC cabinet (the original 128x32 DMD area letterboxed
# in a 1920x1080 panel).  The colorization layer is real-time GPU
# code in emumm and is *not* shipped as data, so the output stays
# monochrome amber -- same look as the original Williams DMD.
CGC_DMD_PIXEL_SIZE = 15

# Subdir under the CGC output folder that holds derived DMD assets.
# Kept separate from the eMMC asset mirror so the Write pipeline
# can ignore it -- it has no counterpart inside the inner ext4.
DMD_SUBDIR = "dmd"

# Subdir under the CGC output folder that holds decoded DCS audio
# (Cactus Canyon).  Like ``dmd/`` it's a derived asset excluded from the
# checksum baseline + Write diff: the WAVs are decoded from the s*.rom
# DCS sound ROMs and don't correspond to any path inside the inner ext4.
# DCS *repack* (edited WAVs -> ROMs via DCSEncoder) is future work, so for
# now the decoded audio is listen/transcribe-only and must never be
# written back as loose files.
DCS_SUBDIR = "dcs_audio"

# Name of the throwaway zip handed to DCSExplorer for Cactus Canyon's DCS
# ROMs.  The basename MUST match ``^cc_\d.*`` -- DCSExplorer's ROM loader
# only applies its Cactus-Canyon special case (s7.rom's internal signature
# is factory-mislabeled "U6") when the zip is named like a PinMAME cc_*
# romset; any other name silently drops s7.rom and loses ~90 samples.
# See docs/CC_REVISITED_RE.md and DCSDecoderZipLoader.cpp.
_DCS_ZIP_NAME = "cc_113.zip"

# DCS sound ROMs inside Cactus Canyon's ccdata/rom/ are named s2.rom..s7.rom.
# (cc_g11.* is the WPC-95 game CPU ROM, not a DCS sound ROM -- excluded.)
_DCS_ROM_RE = re.compile(r"^s\d+\.rom$", re.IGNORECASE)

# Cactus Canyon's other decoded surfaces (top-level output subdirs):
#   new_audio/    -- every sound the game plays, decoded from ccdata/usb.so
#   display_art/  -- the 2044 colour images decoded from ccdata/cgc.so
NEW_AUDIO_SUBDIR = "new_audio"
# Room Write leaves free on Cactus Canyon's game partition when a longer
# new_audio sound grows ccdata/usb.so (PAD-919, WritePipeline._fit_cc_bank).
CC_BANK_HEADROOM = 16 * 1024 * 1024
ART_SUBDIR = "display_art"
VIDEO_SUBDIR = "videos"

# All derived/decoded output subdirs.  Excluded from the checksum baseline and
# pruned from the Write diff -- they're decoded from eMMC files (the s*.rom DCS
# ROMs, usb.so, cgc.so, the WPC ROM) and don't correspond to inner-ext4 paths,
# so they must never be written back as loose files.  (Repack of each format
# back into its source blob is separate, future work.)
_DERIVED_SUBDIRS = (DMD_SUBDIR, DCS_SUBDIR, NEW_AUDIO_SUBDIR, ART_SUBDIR,
                    VIDEO_SUBDIR)


# Path of emmc.img inside the installer's P3 ext4 partition.  Same for
# every CGC title we've inspected -- package.dat hardcodes it.
EMMC_INNER_PATH = "/emmc.img"     # a card whose layout could not be read

# Subtree under the staging dir where we keep extracted partition images.
# Lives on the executor side (in WSL: /var/tmp/cgc_stage_<pid>/).


def _stage_dir_for(run_id, game_key=None):
    """Return an executor-side staging path; safe for parallel runs.

    Staged under ``/var/tmp`` (not ``/tmp``): the big titles peak at 20+ GiB of
    intermediate images, and on WSL configs where systemd mounts ``/tmp`` as a
    RAM-backed ``tmpfs`` (sized to ~half of RAM) that staging truncates the
    moment it exceeds RAM -- and no amount of resizing the WSL *disk* can grow a
    ``tmpfs`` (RTS: 15 GiB ext4 root, but ``/tmp`` was a 7.58 GiB tmpfs).
    ``/var/tmp`` is always on the persistent ext4 disk, so staging there uses
    real (and resizable) disk space.

    The game key is folded into the name (``cgc_stage_<game>_<pid>``) so a
    crashed run's leftover staging is attributable per-game in the WSL
    disk-management view (:mod:`core.wsl_disk`).  Omitted -> legacy
    ``cgc_stage_<pid>`` form, still recognised by the scanner.
    """
    if game_key:
        return f"/var/tmp/cgc_stage_{game_key}_{run_id}"
    return f"/var/tmp/cgc_stage_{run_id}"


# ---------------------------------------------------------------------------
# Extract pipeline
# ---------------------------------------------------------------------------

class ExtractPipeline(BasePipeline):
    """Extract assets from a CGC installer `.img`.

    Phase 0: Detect the game.
    Phase 1: Extract installer P3 -> staging, dump emmc.img out of it.
    Phase 2: Extract emmc.img P2 -> staging, rdump asset subtree to output.
    Phase 3: Generate baseline checksums + done.
    """

    PLAN_KIND = "cgc-extract"
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Reading the card image", 60),
        ("Reading the game", 60),
        ("Decoding the game data", 120),
        ("Taking checksums", 15),
    )

    def __init__(self, img_path, output_dir,
                 log_cb, phase_cb, progress_cb, done_cb,
                 decode_dmd=False):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.img_path = img_path
        self.output_dir = output_dir
        self.executor = create_executor()
        # Optional WPC DMD decode (experimental, extract-only).  Wired
        # to the "Decode DMD scenes" checkbox on the Extract tab.
        # Default OFF -- the render is slow (a few minutes) and the
        # output PNGs/MP4s aren't writable back to the eMMC.
        self.decode_dmd = decode_dmd

    def _exec_to_host(self, exec_path):
        """Inverse of ``executor.to_exec_path`` for our staging paths.

        A staging directory written on the WSL side is reachable from Windows
        at ``\\\\wsl.localhost\\<distro>\\<unix path>`` - and THE DISTRO HAS TO
        BE THE ONE THE EXECUTOR ACTUALLY RAN IN.  It asks
        :func:`core.runtime.wsl_distro` for that, exactly as
        :mod:`core.clonezilla` does for the ISO share, and for the same reason.

        ★ IT DID NOT, AND THAT BROKE EVERY CGC EXTRACT ON A MACHINE WITH OUR
        RUNTIME.  This guessed - it took the first name ``wsl -l -q`` printed -
        which agreed with the executor for as long as the executor also used
        the machine's default distro.  Once the executor moved into our own
        Linux, the two halves of one phase looked at two machines: `debugfs
        rdump` staged the whole game into PAD-Runtime (the long step, up to
        1800 s), and then this built a path into Ubuntu, where the directory
        does not exist.  ``_copy_tree_into`` raises "Source staging dir
        missing", naming a path the user can go and confirm is not there, which
        points them at the wrong Linux - and the ``finally`` deletes the stage,
        so a retry pays the whole cost again.

        The old guess stays as the fallback for a machine with no runtime,
        where it is what it always was.  Both answers are cached together: a
        run must not change its mind halfway through.
        """
        if not exec_path.startswith("/"):
            return exec_path
        # Windows/WSL: \\wsl.localhost\Distro\<unix-path>
        import sys
        if sys.platform != "win32":
            return exec_path
        if not hasattr(self, "_wsl_distro"):
            self._wsl_distro = (runtime.wsl_distro()
                                or _detect_wsl_distro() or "Ubuntu")
        return rf"\\wsl.localhost\{self._wsl_distro}{exec_path.replace('/', os.sep)}"

    def _run(self):
        self._set_phase(0)
        self._log("Detecting the game...", "info")
        if not is_img_file(self.img_path):
            raise PipelineError("Detect",
                f"Not a CGC installer .img: {os.path.basename(self.img_path)}\n"
                f"Expected a raw MBR-partitioned disk image (.img) shipped by "
                f"Chicago Gaming Company.")
        game_key = detect_game(self.img_path)
        if game_key is None:
            raise PipelineError("Detect",
                f"No Chicago Gaming game found in "
                f"{os.path.basename(self.img_path)}.\n\n"
                f"PAD reads Medieval Madness, Attack From Mars, Monster "
                f"Bash, Pulp Fiction and Cactus Canyon. If this is one of "
                f"them, the copy may be incomplete: download it or save the "
                f"card again.")
        info = GAME_DB[game_key]
        self._log(f"Game detected: {info['display']}", "success")
        self._log(f"  Platform: {info['platform']}", "info")
        self._check_cancel()

        _verify_executor_tools(self.executor)

        os.makedirs(self.output_dir, exist_ok=True)
        self.feed.begin()

        # Which kind of card it is, read from what its partitions hold: CGC's
        # installer (emmc.img inside its data partition) or a card that boots
        # the game straight from its own partition (PAD-2220: Cactus Canyon
        # 1.1.7 by Lyman Sheats). Pure Python, no executor calls.
        layout = _card_layout(self.img_path, game_key)
        data_part = layout["part"]
        direct = layout["kind"] == "direct"
        emmc_path = layout.get("emmc_path") or EMMC_INNER_PATH
        p_name = _part_name(layout)
        if direct:
            self._log(
                f"  Game partition at sector {data_part['start_lba']} "
                f"({data_part['size_bytes'] / (1024 ** 3):.2f} GiB ext4): this "
                f"card boots the game directly, with no CGC installer.",
                "info")
        else:
            self._log(
                f"  Installer {p_name} at sector {data_part['start_lba']} "
                f"({data_part['size_bytes'] / (1024 ** 3):.2f} GiB ext4)",
                "info")

        self._set_phase(1)
        run_id = os.getpid()
        stage = _stage_dir_for(run_id, game_key)
        img_exec = self.executor.to_exec_path(self.img_path)
        p3_exec = f"{stage}/p3.img"
        emmc_exec = f"{stage}/emmc.img"
        inner_exec = f"{stage}/inner.img"

        try:
            if direct:
                self._log("Extracting the game partition...", "info")
                self._progress(0, 100, "dd game partition")
                self.executor.run(f"mkdir -p {stage} && rm -f {inner_exec}",
                                  timeout=30)
                self.executor.run(
                    _dd_range(img_exec, inner_exec, data_part['start_bytes'],
                              data_part['size_bytes']),
                    timeout=_dd_timeout(data_part['size_bytes']),
                )
                self._set_phase(2)
            else:
                self._log(f"Extracting installer data partition "
                          f"({p_name})...", "info")
                self._progress(0, 100, f"dd {p_name}")
                self.executor.run(f"mkdir -p {stage} && rm -f {p3_exec}",
                                  timeout=30)
                # Byte-exact copy (_dd_range): a partition whose size
                # isn't a whole number of MiB (Pulp Fiction P3 = 4607.998 MiB) would
                # otherwise lose its sub-MiB tail to whole-MiB rounding, leaving an
                # ext4 image shorter than its superblock declares ("likely corrupt"
                # per e2fsck). Harmless for a read-only extract, but the same
                # rounding in Write corrupts the round-tripped filesystem.
                self.executor.run(
                    _dd_range(img_exec, p3_exec, data_part['start_bytes'],
                              data_part['size_bytes']),
                    timeout=_dd_timeout(data_part['size_bytes']),
                )
                self._progress(50, 100, "dump emmc.img")
                self._log(f"Dumping emmc.img from {p_name}...", "info")
                self.executor.run(
                    f"debugfs -R 'dump {emmc_path} {emmc_exec}' "
                    f"{p3_exec} 2>&1",
                    timeout=900,
                )
                # debugfs exits 0 when the file isn't there, so look before
                # measuring it: a card without emmc.img used to end in a raw
                # "wc: No such file" traceback (PAD-2220).
                emmc_size = int(self.executor.run(
                    f"if [ -f {emmc_exec} ]; then {_size_cmd(emmc_exec)}; "
                    f"else echo 0; fi", timeout=10).strip() or "0")
                if emmc_size <= 0:
                    raise PipelineError("Extract",
                        "The card's installer partition has no emmc.img, or "
                        "it is empty, so there is no game to extract. The "
                        "image may be damaged or not a CGC card.")
                self._log(
                    f"  emmc.img: {emmc_size / (1024 ** 3):.2f} GiB",
                    "info")
                # p3.img is fully consumed now (emmc.img has been dumped out
                # of it) -- free it before staging inner.img so the peak
                # footprint is emmc.img+inner.img, not p3.img+emmc.img+inner.img.
                # P3 is the largest layer (3-9 GiB), so dropping it here is what
                # keeps the WSL /tmp filesystem from filling on the bigger titles
                # (Pulp Fiction).
                self.executor.run(f"rm -f {p3_exec}", timeout=30)
                self._progress(100, 100, "")
                self._check_cancel()

                self._set_phase(2)
                self._log("Locating inner game partition (emmc.img P2)...",
                          "info")
                # find_game_partition uses local file - we need to read the MBR
                # of the emmc.img.  Since it lives in WSL we have to copy just
                # the first 512 bytes back to host... or stat via executor.
                # Easier: read the partition table on the executor side.
                mbr_hex = self.executor.run(
                    f"xxd -s 446 -l 64 -c 64 -p {emmc_exec}", timeout=10).strip()
                inner_part = _parse_mbr_for_linux(mbr_hex)
                self._log(
                    f"  emmc P2 at sector {inner_part['start_lba']} "
                    f"({inner_part['size_bytes'] / (1024 ** 3):.2f} GiB ext4)",
                    "info")

                self._log("Extracting inner game partition...", "info")
                self._progress(0, 100, "dd inner")
                self.executor.run(
                    _dd_range(emmc_exec, inner_exec, inner_part['start_bytes'],
                              inner_part['size_bytes']),
                    timeout=_dd_timeout(inner_part['size_bytes']),
                )
                # emmc.img is consumed too now -- the rest of Extract only reads
                # inner.img (rdump of the asset subtree).  Free it so the rdump
                # staging peak is inner.img+assets, not emmc.img+inner.img+assets.
                self.executor.run(f"rm -f {emmc_exec}", timeout=30)
            self._progress(50, 100, "rdump assets")
            game_root = layout.get("root") or _game_root(
                self.executor, inner_exec, info, "Extract")
            self._log(
                f"Dumping {game_root!r} to staging...",
                "info")

            # rdump into a no-space staging path on the executor side.
            # debugfs's mini-parser splits args on whitespace and doesn't
            # honor double-quoted paths reliably, so if the user picks an
            # output folder with a space in it (e.g. ".../afm cgc"),
            # rdumping straight to that path drops every file silently.
            # Stage to /tmp first, then copy with Python (which handles
            # spaces fine).
            rdump_stage_exec = f"{stage}/rdump_out"
            self.executor.run(
                f"rm -rf {rdump_stage_exec} && mkdir -p {rdump_stage_exec}",
                timeout=30)
            rdump_out = self.executor.run(
                f"debugfs -R 'rdump {game_root} "
                f"{rdump_stage_exec}' {inner_exec} 2>&1",
                timeout=1800,
            )
            # rdump keeps the card's permissions, and Monster Bash's rom
            # folder is its owner's alone (0700): read from Windows it looked
            # empty, so projects came out without the game's ROM (PAD-2424).
            self.executor.run(f"chmod -R u+rwX,a+rX {rdump_stage_exec}",
                              timeout=120)
            # debugfs returns 0 even when rdump fails; verify at least
            # one file landed.
            subtree_basename = game_root.rsplit("/", 1)[-1]
            file_count_str = self.executor.run(
                f"find {rdump_stage_exec}/{subtree_basename} -type f 2>/dev/null "
                f"| wc -l", timeout=60).strip()
            try:
                file_count = int(file_count_str)
            except ValueError:
                file_count = 0
            if file_count == 0:
                raise PipelineError("Extract",
                    f"debugfs rdump produced no files. Output:\n{rdump_out}")
            self._log(f"  Staged {file_count} file(s).", "info")

            # Guard against silent truncation: debugfs rdump exits 0 even
            # when it runs out of staging-disk space mid-copy, leaving
            # individual files truncated or 0-byte (this is what produced
            # an "empty" pfspeech.bnk and a missing uncensored-speech
            # folder). Compare every file in the title's data directory
            # against its true on-disk (inode) size and abort if any came
            # up short, so the user gets a clear disk-space error instead
            # of a quietly-incomplete extraction.
            src_data = f"{game_root}/{info['data_dir']}"
            staged_data = (f"{rdump_stage_exec}/{subtree_basename}/"
                           f"{info['data_dir']}")
            short = _verify_staged_sizes(
                self.executor, inner_exec, src_data, staged_data)
            if short:
                detail = "\n".join(
                    f"    {n}: staged "
                    f"{got if got >= 0 else 'MISSING'} of {sz:,} bytes"
                    for n, sz, got in short)
                raise PipelineError("Extract",
                    "Some asset files were truncated or dropped during "
                    "extraction — the staging disk ran out of space. Free "
                    "up disk space on the staging drive and re-run "
                    "Extract.\nAffected files:\n" + detail)

            self._log("Copying assets to output folder...", "info")
            host_stage = self._exec_to_host(rdump_stage_exec)
            host_nested = os.path.join(host_stage, subtree_basename)
            _copy_tree_into(host_nested, self.output_dir,
                            log_cb=self._log,
                            progress_cb=self._progress,
                            # with sounds or clips still to be decoded in
                            # phase 3, the tabs open once those are there too
                            feed=(NO_FEED if self.decode_dmd or game_key in
                                  ("pulp_fiction", "cactus_canyon")
                                  else self.feed))

            self._progress(100, 100, "")
            self._check_cancel()

        finally:
            # Best-effort cleanup of executor-side stage.
            try:
                self.executor.run(f"rm -rf {stage}", timeout=30)
            except Exception:
                pass

        self._finish(info, game_key, direct)

    def _finish(self, info, game_key, direct):
        """Phases 3 and 4, once the game's files are in the project folder."""
        # Decode game data (phase 3) -- per-title post-step:
        #   * Pulp Fiction: explode each `.bnk` JPS sound bank into its
        #     constituent WAVs + manifest.json so users can hear and
        #     selectively replace individual sounds.  The .bnk stays in
        #     place (Write pipeline will re-pack from the exploded
        #     subdir).
        #   * MM/AFM/MB (WPC remakes): if the user opted in via the
        #     "Decode DMD scenes (experimental)" checkbox, decode every
        #     scene + animation + font from the bundled Williams ROM
        #     into the dmd/ subdir.  Default OFF since the render is
        #     slow and the output is extract-only (not written back).
        self._set_phase(3)
        dmd_results = None
        dcs_track_count = 0
        cc_counts = None
        if game_key == "pulp_fiction":
            self._explode_jps_banks()
        elif game_key == "cactus_canyon":
            dcs_track_count = self._extract_dcs_audio(info)
            new_audio = self._extract_usb_audio(info)
            art = self._extract_art(info)
            cc_counts = {"new_audio": new_audio, "art": art, "videos": 0}
            # Optional: render the display-art animation sequences to MP4 with
            # the colour dot-matrix shader (wired to the "Decode DMD scenes"
            # checkbox; off by default — slow, needs ffmpeg).
            if self.decode_dmd and art:
                cc_counts["videos"] = self._render_cc_videos()
        elif self.decode_dmd:
            dmd_results = self._extract_dmd_assets(info)
        else:
            self._log(
                "DMD scene decode skipped (experimental — tick the "
                "\"Decode DMD scenes\" checkbox on the Extract tab to "
                "enable).", "info")

        # PAD-2782: the same ROM's pictures for the Images tab, one pixel a
        # dot; these Write does put back.  In the baseline, so before it.
        from . import wpc_pictures
        pictures = wpc_pictures.extract(self.output_dir, self._log,
                                        self._progress, self._check_cancel)

        self._set_phase(4)
        self._log("Generating baseline checksums...", "info")
        # Skip the dmd/ subtree -- its files are derived from the WPC
        # ROM, don't correspond to any path inside the eMMC ext4, and
        # would otherwise be diff'd as "new files" by the Write
        # pipeline and uselessly written into the inner partition.
        n = generate_checksums(
            self.output_dir, log_cb=self._log, progress_cb=self._progress,
            exclude_dirs=set(_DERIVED_SUBDIRS))
        # PAD-2159: the WPC ROM's display text for the Text tab (after the
        # baseline, so text/ is never listed in it)
        from . import wpc_text
        wpc_text.extract_text(self.output_dir, self._log)

        dmd_help = ""
        if pictures:
            dmd_help = (
                f"\nPictures:       {pictures}"
                f"\n  {wpc_pictures.PICTURES_DIR}/*.png — every picture and "
                f"animation frame of the dot-matrix display, one pixel a dot. "
                f"Change them on the Images tab and Write puts them in the "
                f"game.")
        if dmd_results is not None:
            dmd_help += (
                f"\nDMD scenes:     {dmd_results['scenes']}"
                f"\nAnimations:     {dmd_results['animations']}"
                f"\nFonts:          {dmd_results['fonts']}"
                f"\n\n  dmd/dmd_scenes/scene_*.png — every still bitmap "
                f"(jackpot splashes, mode-start screens, status panels), "
                f"rendered at 1920x480 to match the LCD width."
                f"\n  dmd/animations/anim_*.mp4 — the game cinematics that "
                f"play on the LCD during attract mode and feature shots."
                f"\n  dmd/fonts/font_*.png — DMD glyph atlases.\n  "
                f"Note: the CGC LCD colorization is applied in real time "
                f"by emumm and is not shipped as data, so these renders "
                f"are the underlying amber-DMD output.")

        dcs_help = ""
        if dcs_track_count:
            dcs_help = (
                f"\nDCS streams:    {dcs_track_count}"
                f"\n  {DCS_SUBDIR}/st_*.wav — the 1998 Williams sound ROMs "
                f"(s2-s7.rom), one WAV per stream, for reference. The remake "
                f"does not play them. To change a sound, edit it in "
                f"{NEW_AUDIO_SUBDIR}/. Tick Auto-transcribe to map spoken "
                f"lines to text.")
        if cc_counts:
            if cc_counts.get("new_audio"):
                dcs_help += (
                    f"\n\nNew audio:      {cc_counts['new_audio']}"
                    f"\n  {NEW_AUDIO_SUBDIR}/*.wav — every sound the game plays: "
                    f"music, speech and effects, from usb.so. Edit a WAV and "
                    f"Write packs it back. A longer sound plays to its end.")
                import glob
                go = glob.glob(os.path.join(
                    glob.escape(os.path.join(self.output_dir,
                                             NEW_AUDIO_SUBDIR)),
                    "*_mu_GameOverMusic.wav"))
                if go:
                    dcs_help += (
                        f"\n  {os.path.basename(go[0])} is the music at the "
                        f"end of a game. It starts as the Gold Mine "
                        f"Multiball song, so you can change either one "
                        f"alone.")
            if cc_counts.get("art"):
                dcs_help += (
                    f"\n\nDisplay art:    {cc_counts['art']}"
                    f"\n  {ART_SUBDIR}/*.png — the color LCD images from "
                    f"cgc.so (RGB565). Edit a PNG (keep its dimensions) and "
                    f"Write re-packs cgc.so.")
            if cc_counts.get("videos"):
                dcs_help += (
                    f"\n\nAnimations:     {cc_counts['videos']}"
                    f"\n  {VIDEO_SUBDIR}/*.mp4 — display-art animation "
                    f"sequences rendered with the DMD shader (extract-only "
                    f"preview).")

        self._log("Done.", "success")
        cc_edit_help = ("" if not cc_counts else
            f"\n\nTo mod Cactus Canyon, edit files under "
            f"{NEW_AUDIO_SUBDIR}/ or {ART_SUBDIR}/ (or any logo), then use "
            f"the Write tab. Write packs the edits back into the game's "
            f"files.")
        self._done(True,
            f"{info['display']} assets extracted.\n\n"
            f"Output: {self.output_dir}\n"
            f"Files:  {n}"
            f"{dmd_help}{dcs_help}"
            f"{cc_edit_help if cc_counts else ''}\n\n"
            f"Modify any audio (.wav / .bnk), ROM, or logo files, then use "
            f"the Write tab to build a new "
            f"{'card image' if direct else 'installer.img'}.")

    def _extract_dmd_assets(self, info):
        """Decode the WPC ROM bundled inside the CGC assets into PNG
        scenes + MP4 animations + font sheets under ``output_dir/dmd/``.

        Searches under ``<data_dir>/`` for a WPC-sized .rom file --
        each title parks the ROM somewhere different:

          MM  → appdata/rom/mm_10.rom        (clean WPC layout)
          AFM → afmdata/rom/afm_113b.rom
          MB  → mbdata/xMB_G11.rom           (no rom/ subdir, x-prefix
                                              CGC-specific filename)

        We walk the whole data_dir, take every ``.rom`` file whose size
        matches a known WPC bank (256 KB, 512 KB, or 1 MB), and pick
        the largest -- mirrors the Williams formats.list_game_roms
        fallback so we cope with any future CGC title that re-arranges
        the directory layout.

        Returns the result dict from the decoder, or ``None`` if no
        WPC-shaped ROM was found.
        """
        WPC_ROM_SIZES = {0x40000, 0x80000, 0x100000}
        data_dir = os.path.join(self.output_dir, info["data_dir"])
        if not os.path.isdir(data_dir):
            self._log(
                f"  No {info['data_dir']}/ directory found — "
                f"skipping DMD scene extraction.", "warning")
            return None
        candidates = []
        for dirpath, _, filenames in os.walk(data_dir):
            for fn in filenames:
                if not fn.lower().endswith(".rom"):
                    continue
                abs_p = os.path.join(dirpath, fn)
                try:
                    sz = os.path.getsize(abs_p)
                except OSError:
                    continue
                if sz in WPC_ROM_SIZES:
                    candidates.append((sz, abs_p))
        if not candidates:
            self._log(
                f"  No WPC-sized .rom file under {info['data_dir']}/ — "
                f"skipping DMD scene extraction.", "warning")
            return None
        candidates.sort(reverse=True)  # largest first
        rom_path = candidates[0][1]
        rom_name = os.path.relpath(rom_path, self.output_dir).replace(
            "\\", "/")
        self._log(f"Decoding WPC ROM: {rom_name}", "info")
        with open(rom_path, "rb") as f:
            rom_bytes = f.read()
        dmd_out = os.path.join(self.output_dir, DMD_SUBDIR)
        try:
            return wpc_extract.extract_dmd_assets(
                rom_bytes,
                dmd_out,
                pixel_size=CGC_DMD_PIXEL_SIZE,
                source_label=rom_name,
                log_cb=self._log,
                progress_cb=self._progress,
                check_cancel=self._check_cancel,
            )
        except wpc_extract.WpcDecodeError as e:
            self._log(f"  DMD decode failed: {e}", "warning")
            return None

    def _explode_jps_banks(self):
        """Extract each .bnk under the assets dir into a sibling subdir
        of decoded WAVs + manifest.json.

        Layout after:
            data/
              pfsndui.bnk
              pfsndui/
                pfsndui_sound_000.wav
                ...
                pfsndui.manifest.json
              pfsndfx.bnk
              pfsndfx/
                ...
        """
        from .jps_bnk import extract_bnk
        bnks = []
        for dirpath, _, filenames in os.walk(self.output_dir):
            for fn in filenames:
                if fn.lower().endswith(".bnk"):
                    bnks.append(os.path.join(dirpath, fn))
        if not bnks:
            return
        self._log(f"Decoding {len(bnks)} JPS sound bank(s) to WAV...",
                  "info")
        total_buffers = 0
        failed = []
        for i, bnk_path in enumerate(sorted(bnks)):
            self._check_cancel()
            stem = os.path.splitext(os.path.basename(bnk_path))[0]
            name = os.path.basename(bnk_path)
            target_dir = os.path.join(os.path.dirname(bnk_path), stem)
            # Guard: a 0-byte .bnk never made it through extraction (the
            # debugfs rdump / copy silently truncates files when the
            # staging disk fills). Decoding it would emit a near-empty
            # manifest and no WAVs, which looks like a successful run.
            # Flag it loudly instead.
            size = os.path.getsize(bnk_path)
            if size == 0:
                self._log(
                    f"  {name}: EMPTY (0 bytes) — this bank did not extract. "
                    f"The staging disk likely ran out of space mid-copy. "
                    f"Free disk space and re-run Extract to recover its "
                    f"sounds.", "error")
                failed.append(name)
                self._progress(i + 1, len(bnks), f"{stem} (FAILED)")
                continue
            try:
                contents = extract_bnk(bnk_path, target_dir)
            except Exception as e:
                self._log(f"  {name}: decode failed ({e})", "error")
                failed.append(name)
                self._progress(i + 1, len(bnks), f"{stem} (FAILED)")
                continue
            n = len(contents.buffers)
            # Guard: a non-empty bank that yields zero sound buffers is
            # truncated or in an unrecognized format. extract_bnk still
            # writes an (empty) manifest and no WAVs — surface that as an
            # error rather than letting it pass as "0 sound(s)".
            if n == 0:
                self._log(
                    f"  {name}: decoded 0 sounds from {size:,} bytes — the "
                    f"bank is truncated or in an unrecognized format. No "
                    f"WAVs were written. Re-run Extract (with free disk "
                    f"space) to recover its sounds.", "error")
                failed.append(name)
                self._progress(i + 1, len(bnks), f"{stem} (FAILED)")
                continue
            dur_min = sum(b.duration_seconds for b in contents.buffers) / 60
            self._log(
                f"  {name}: "
                f"{n} sound(s), {dur_min:.1f} min audio "
                f"-> {os.path.basename(target_dir)}/",
                "info")
            total_buffers += n
            self._progress(i + 1, len(bnks),
                           f"{stem} ({n} sounds)")
        self._log(f"  Total: {total_buffers} sounds across "
                  f"{len(bnks)} bank(s).", "success")
        if failed:
            self._log(
                f"  WARNING: {len(failed)} sound bank(s) did not decode: "
                f"{', '.join(failed)}. Their sounds are MISSING from this "
                f"extraction. This is almost always caused by the staging "
                f"disk filling up during a Pulp Fiction extract (it is the "
                f"largest title) — free up disk space and run Extract again.",
                "error")

    def _extract_dcs_audio(self, info):
        """Decode Cactus Canyon's original Williams DCS audio (the 1998 Bally
        sound ROMs ``<data_dir>/rom/s2..s7.rom``) into addressable per-stream
        WAVs under ``output_dir/dcs_audio/`` via :mod:`.cc_dcs` (DCSExplorer).

        Streams (not "tracks") are the editable unit: DCSEncoder's repack
        replaces audio by stream address, and each stream filename carries that
        address.  Output is excluded from the Write baseline; edits are
        re-encoded back into the ROMs by ``_repack_modified_cc_assets`` at
        Write time.  Returns the stream count (0 if ROMs/decoder absent)."""
        from . import cc_dcs
        from ..williams import dcs_decode

        rom_dir = os.path.join(self.output_dir, info["data_dir"], "rom")
        if not os.path.isdir(rom_dir):
            self._log("  This version has no 1998 sound ROMs, so there is no "
                      "dcs_audio folder. Its sounds are in new_audio.",
                      "info")
            return 0
        if dcs_decode.find_dcs_explorer(
                log=lambda m: self._log(m, "info")) is None:
            self._log("  DCS audio decode skipped: "
                      + (dcs_decode._tool_problem
                         or dcs_decode.missing_tool_message("DCSExplorer")),
                      "warning")
            return 0
        self._check_cancel()
        self._log("Decoding original DCS audio (s2-s7.rom) to streams...",
                  "info")
        out = os.path.join(self.output_dir, DCS_SUBDIR)
        try:
            n = cc_dcs.extract_streams(rom_dir, out, log_cb=self._log)
        except Exception as e:
            self._log(f"  DCS audio extraction error: {e}", "warning")
            return 0
        if n == 0:
            self._log("  No DCS streams produced — skipped.", "info")
            return 0
        self._log(f"  {n} DCS stream(s) -> {DCS_SUBDIR}/", "success")
        return n

    def _extract_usb_audio(self, info):
        """Decode Cactus Canyon's NEW audio (CGC's added music/speech/SFX)
        from the encrypted ``ccdata/usb.so`` bank into WAVs under
        ``output_dir/new_audio/``.  Extract-only (excluded from the Write
        baseline).  Returns the number of WAVs written (0 if absent/failed)."""
        from . import cc_usb_audio
        usb_path = os.path.join(self.output_dir, info["data_dir"], "usb.so")
        if not os.path.isfile(usb_path):
            self._log(f"  No {info['data_dir']}/usb.so — skipping new-audio "
                      f"decode.", "info")
            return 0
        self._check_cancel()
        self._log("Decoding new audio (usb.so)...", "info")
        out = os.path.join(self.output_dir, NEW_AUDIO_SUBDIR)
        # PAD-2099: a pin Write can patch gets the end-of-game music as a
        # WAV of its own, so it can differ from Gold Mine Multiball's song.
        game_over = False
        pin_path = os.path.join(self.output_dir, "pin")
        if os.path.isfile(pin_path):
            with open(pin_path, "rb") as f:
                game_over = bool(cc_usb_audio.game_over_patch_state(f.read()))
            if not game_over:
                # PAD-2100: say why there is no end-of-game WAV, instead of
                # leaving the user to look for a file that never comes.
                self._log("  This game version's end-of-game music can't be "
                          "given its own file, so it stays the Gold Mine "
                          "Multiball song.", "warning")
        try:
            n = cc_usb_audio.extract_usb_audio(
                usb_path, out, log_cb=self._log, progress_cb=self._progress,
                game_over=game_over)
        except ImportError:
            self._log("  numpy not available — skipping new-audio decode "
                      "(install numpy to enable usb.so audio export).",
                      "warning")
            return 0
        except cc_usb_audio.UsbAudioError as e:
            self._log(f"  usb.so not the expected audio bank ({e}) — skipped.",
                      "warning")
            return 0
        except Exception as e:
            self._log(f"  new-audio decode error: {e}", "warning")
            return 0
        self._log(f"  {n} new-audio track(s) -> {NEW_AUDIO_SUBDIR}/",
                  "success")
        return n

    def _extract_art(self, info):
        """Decode Cactus Canyon's colour display art from the obfuscated
        ``ccdata/cgc.so`` archive (indexed by the ``cc_art`` table inside the
        extracted ``pin`` binary) into PNGs under ``output_dir/display_art/``.
        Extract-only.  Returns the number of PNGs written (0 if absent/failed)."""
        from . import cc_art
        cgc_path = os.path.join(self.output_dir, info["data_dir"], "cgc.so")
        pin_path = os.path.join(self.output_dir, "pin")
        if not os.path.isfile(cgc_path):
            self._log(f"  No {info['data_dir']}/cgc.so — skipping art decode.",
                      "info")
            return 0
        if not os.path.isfile(pin_path):
            self._log("  No pin binary in extract — can't read the art index; "
                      "skipping art decode.", "warning")
            return 0
        self._check_cancel()
        self._log("Decoding color display art (cgc.so)...", "info")
        out = os.path.join(self.output_dir, ART_SUBDIR)
        try:
            n = cc_art.extract_art(
                cgc_path, pin_path, out,
                log_cb=self._log, progress_cb=self._progress)
        except ImportError:
            self._log("  numpy/Pillow not available — skipping art decode.",
                      "warning")
            return 0
        except cc_art.ArtError as e:
            self._log(f"  cgc.so not the expected art archive ({e}) — skipped.",
                      "warning")
            return 0
        except Exception as e:
            self._log(f"  art decode error: {e}", "warning")
            return 0
        self._log(f"  {n} image(s) -> {ART_SUBDIR}/", "success")
        return n

    def _render_cc_videos(self):
        """Group the decoded ``display_art/`` frames into animation sequences
        and render each to an MP4 under ``output_dir/videos/`` with the colour
        dot-matrix shader (same look as the other CGC/DP videos).  Optional;
        needs ffmpeg.  Returns the number of MP4s written."""
        from . import cc_video
        art_dir = os.path.join(self.output_dir, ART_SUBDIR)
        if not os.path.isdir(art_dir):
            return 0
        self._check_cancel()
        self._log("Rendering display-art animations to MP4 (DMD shader)...",
                  "info")
        out = os.path.join(self.output_dir, VIDEO_SUBDIR)
        try:
            n = cc_video.render_animations(
                art_dir, out, log_cb=self._log, progress_cb=self._progress)
        except Exception as e:
            self._log(f"  video render error: {e}", "warning")
            return 0
        if n == 0:
            self._log("  No animation videos produced (ffmpeg missing or no "
                      "multi-frame sequences).", "info")
        else:
            self._log(f"  {n} animation video(s) -> {VIDEO_SUBDIR}/", "success")
        return n


# ---------------------------------------------------------------------------
# Write pipeline
# ---------------------------------------------------------------------------

#: The rules a build record is written by (PAD-2332).  Raise it when a change
#: to the writer would put different bytes on the card for the same edits, so
#: a build made by the old rules is built whole once instead of updated.
BUILD_RULES = 1
#: ``maker`` in the build record, so no other maker's writer updates a CGC card.
BUILD_MAKER = "cgc"


def build_update_reason(original_img, assets_dir, output_img):
    """``None`` when the build at *output_img* can be updated in place with
    the project's current edits, else one sentence saying why not."""
    rec = build_record.read(output_img)
    why = build_record.update_reason(rec, original_img, output_img,
                                     assets_dir, BUILD_RULES)
    if why is None and (rec.get("maker") != BUILD_MAKER
                        or not isinstance(rec.get("delta"), list)):
        why = "it is not a build of this game"
    return why


class _HeldClock:
    """An executor whose e2fsprogs all read the same time (PAD-2332), so the
    same edits make the same bytes whenever they are built."""

    def __init__(self, executor, seconds):
        self._executor = executor
        self._head = (f"export E2FSPROGS_FAKE_TIME={int(seconds)} "
                      f"E2FSCK_TIME={int(seconds)}; ")

    def run(self, bash_cmd, timeout=120):
        return self._executor.run(self._head + bash_cmd, timeout=timeout)

    def __getattr__(self, name):
        return getattr(self._executor, name)


class WritePipeline(BasePipeline):
    """Rebuild a CGC card `.img` with modified assets baked in.

    Phase 0: Detect game, diff modified files against baseline.
    Phase 1: Stage the partitions' bookkeeping (:mod:`.mapped_edit`).
    Phase 2: debugfs -w write each modified file into the game partition's
             stage, check it, and work out which bytes of the card changed.
    Phase 3: Copy the original to the output and write those bytes, or, onto
             the last build of the same project (PAD-2332), only them.

    A card that can't be edited that way goes the long way instead
    (:meth:`_run_staged`): copy, carry each partition out, edit, carry back.

    *update*: ``None`` updates the last build when that is possible, ``True``
    is the user asking for it, ``False`` always builds from the original.
    *update_from* is a build to copy to the output first and update there.
    """

    PLAN_KIND = "cgc-write"
    PLAN_BEFORE = WRITE_STEPS
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Opening the card image", 30),
        ("Putting your files in", 30),
        ("Writing the image", 120),
    )

    #: the original's game partition, while a mapped edit is under way
    _card_reader = None
    #: inode numbers of the files this build wrote; None when nobody is counting
    _written_inodes = None
    _stage_exec = None
    #: PAD-2383: the remote access and network this project asks for
    #: (remote_access.plan), and the build's Send record while it is made
    _remote = None
    _send = None
    _exec_to_host = ExtractPipeline._exec_to_host

    def __init__(self, original_img, assets_dir, output_img,
                 log_cb, phase_cb, progress_cb, done_cb,
                 update=None, update_from=None):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.original_img = original_img
        self.assets_dir = assets_dir
        self.output_img = output_img
        self.update = update
        self.update_from = update_from
        # PAD-2424: {"settings": {row: value}, "high_scores": {}} from the
        # Default Settings tab (app._hand_default_settings)
        self.default_settings = None
        self._defaults_dir = None
        self.executor = create_executor()

    def _bake_defaults(self):
        """PAD-2424: ``{rel: file}``, the game program with the Default
        Settings tab's values in it, in a temp folder: the project's own
        program is left as it is."""
        want = (self.default_settings or {}).get("settings")
        if not want:
            return {}
        from . import settings as cgc_settings
        self._log("Writing the default settings...", "info")
        try:
            n, files = cgc_settings.bake(self.assets_dir, want, {}, self._log,
                                         card=self.original_img)
        except (OSError, ValueError) as e:
            self._log("  ! Couldn't write the default settings (%s); the "
                      "build keeps the game's own." % e, "warning")
            self.default_settings = None    # not in this build (app._on_done)
            return {}
        if not files:
            return {}
        self._log("Default settings: %d put into the game program" % n,
                  "success")
        self._defaults_dir = pad_temp.mkdtemp(prefix="pad_cgc_defaults_")
        out = {}
        for rel, data in files.items():
            out[rel] = os.path.join(self._defaults_dir, *rel.split("/"))
            os.makedirs(os.path.dirname(out[rel]), exist_ok=True)
            with open(out[rel], "wb") as f:
                f.write(data)
            own = os.path.join(self.assets_dir, *rel.split("/"))
            if os.path.isfile(own):      # else it came from the card
                shutil.copymode(own, out[rel])
        return out

    def _put_custom_modes(self):
        """PAD-2162: the title's custom modes (the Modes tab) into the project's pad_mods/pad_rules.so/ and
        launch.sh; the mod build below compiles them. With no modes, an earlier build's files go."""
        from .. import padrules_modes as RM
        M = RM.maker("cgm")
        mk = M.mk()
        label = M.label_for_extract(self.assets_dir)
        mode_dir = port = None
        if label:
            folder = M.title_dir(label, seed=False)
            if os.path.isdir(folder) and any(fn.endswith(".mode") for fn in os.listdir(folder)):
                mode_dir, port = folder, M.load_port(label)
        try:
            mk.refresh(self.assets_dir, mode_dir, port, log=self._log,
                       card_rom=lambda p: staged_originals.pristine_path(self.assets_dir, p))
        except mk.Refused as e:
            raise PipelineError("Write", f"{e}. Nothing was written; the "
                                f"original image is unchanged.")

    def _run(self):
        try:
            self._run_build()
        finally:
            if self._defaults_dir:
                shutil.rmtree(self._defaults_dir, ignore_errors=True)
                self._defaults_dir = None

    def _say_no_changes(self):
        self._log(
            "  No modified files found -- output will be a byte-for-byte "
            "copy of the original .img (useful as a smoke test).", "info")

    def _collect(self):
        """Phase 0: ``(info, game key, changed files, mods to compile)`` of
        this project, and which kind of card the source is."""
        self._set_phase(0)
        self._log("Detecting game...", "info")
        game_key = detect_game(self.original_img)
        if game_key is None:
            raise PipelineError("Detect",
                f"Cannot identify CGC game from: "
                f"{os.path.basename(self.original_img)}.")
        info = GAME_DB[game_key]
        self._log(f"Game: {info['display']}", "success")

        if not os.path.isdir(self.assets_dir):
            raise PipelineError("Detect",
                f"Assets folder not found: {self.assets_dir}")

        baseline = read_checksums(self.assets_dir)
        if not baseline:
            raise PipelineError("Scan",
                f"No baseline checksums found in:\n  {self.assets_dir}\n\n"
                f"Run the Extract tab first to create them.")

        # PAD-1676: the project's video mode, built into pad_mods/ (and its
        # preload line into launch.sh) before anything is compared.
        try:
            VM.refresh(self.assets_dir, log=self._log)
        except VM.CGCVideoModeError as e:
            raise PipelineError("Write", f"{e} Nothing was written; the "
                                f"original image is unchanged.")
        # PAD-2162: the project's custom modes, built into pad_mods/ (and their
        # preload line into launch.sh) the same way; none clears an earlier build's.
        self._put_custom_modes()
        # PAD-2782, PAD-2159: the Images tab's display pictures and then the
        # Text tab's edits into the game ROM, before the diff
        from . import wpc_pictures, wpc_text
        try:
            n_pics, rebuilt = wpc_pictures.apply(self.assets_dir, self._log)
        except (OSError, ValueError) as e:
            raise PipelineError("Pictures", f"{e}. Nothing was written; the "
                                f"original image is unchanged.")
        if n_pics:
            self._log(f"Pictures: {n_pics} put into the game ROM", "success")
        try:
            n_text = wpc_text.apply_text_edits(self.assets_dir, self._log,
                                               rebuilt)
        except (OSError, ValueError) as e:
            raise PipelineError("Text", f"{e}. Nothing was written; the "
                                f"original image is unchanged.")
        if n_text:
            self._log(f"Text: {n_text} line(s) put into the game program",
                      "success")
        changed, missing = _diff_assets(self.assets_dir, baseline,
                                        log=self._log)
        changed.update(self._bake_defaults())
        # PAD-877: C under pad_mods/ is built for the machine in phase 3,
        # against the card's own libraries; its library ships like any file.
        mod_plan = M.mod_sources(self.assets_dir)
        for target in sorted(mod_plan):
            if target in changed:
                self._log(f"  {target} is built from {M.MODS_DIR}/ -- the "
                          f"copy in the project folder is not used.",
                          "warning")
            changed[target] = os.path.join(
                self.assets_dir, "build", M.MODS_DIR, *target.split("/"))
        # PAD-2383: remote access (the Network tab) and the network the score
        # feed needs; a build of only these is a build with changes.
        try:
            self._remote = RA.plan(self.assets_dir)
        except RA.RemoteAccessError as e:
            raise PipelineError("Write", f"{e} Nothing was written; the "
                                f"original image is unchanged.")
        if not changed and self._remote:
            self._log("  No modified files found: only the network settings "
                      "change.", "info")
        elif not changed:
            self._say_no_changes()
        else:
            self._log(f"  {len(changed)} modified file(s):", "info")
            for rel in sorted(changed)[:25]:
                self._log(f"    {rel}", "info")
            if len(changed) > 25:
                self._log(f"    ... and {len(changed) - 25} more", "info")
        if missing:
            self._log(
                f"  {len(missing)} file(s) listed in baseline but missing on "
                f"disk -- ignored.", "info")

        _verify_executor_tools(self.executor)
        self._check_cancel()

        # Which kind of card this is (PAD-2220): CGC's installer, or a card
        # that boots the game straight from its own partition. Read from the
        # source before the long copy, so an unknown card stops at once.
        self._layout = _card_layout(self.original_img, game_key)
        try:
            # an installer card does not say its folder; most titles only have
            # one, and RA.apply checks again once the partition is read
            subs = asset_subtrees(info)
            RA.check_root(self._remote, self._layout.get("root")
                          or (subs[0] if len(subs) == 1 else None))
        except RA.RemoteAccessError as e:
            raise PipelineError("Write", f"{e} Nothing was written; the "
                                f"original image is unchanged.")

        return info, game_key, changed, mod_plan

    def _run_build(self):
        info, game_key, changed, mod_plan = self._collect()
        if self.update_from and self.update is not False:
            self._copy_last_build()
        same_file = (os.path.abspath(self.original_img)
                     == os.path.abspath(self.output_img))
        try:
            if same_file:
                raise ME.Unsupported("the output is the original itself")
            self._run_mapped(info, game_key, changed, mod_plan)
        except ME.Unsupported as e:
            self._log(f"Building the long way, through a copy of each "
                      f"partition: {e}.", "info")
            self._card_reader = None
            build_record.remove(self.output_img)
            self._run_staged(info, game_key, changed, mod_plan)
        RA.finish_record(self, self._send)

        if not changed and not self._remote:
            self._log("Done (no changes applied).", "success")
            kind = ("card" if self._layout["kind"] == "direct"
                    else "installer")
            self._done(True,
                f"{info['display']} {kind} rebuilt (no modifications).\n\n"
                f"Output: {self.output_img}")
            return

        self._log("Done.", "success")
        what = f"{len(changed)} modification(s)"
        if RA.asks_for_network(self._remote):
            config = self._remote["config"]
            what += (" and remote access on" if config and config["enabled"]
                     else " and the network on for the score feed")
        if self._layout["kind"] == "direct":
            self._done(True,
                f"{info['display']} card rebuilt with "
                f"{what}.\n\n"
                f"Output: {self.output_img}\n\n"
                f"This card boots the game directly, with no installer step. "
                f"Write the whole image to the machine's card: the "
                f"\"Build / flash SD card...\" button on this Write tab does "
                f"it (run the app as Administrator), or use Etcher, Rufus (DD "
                f"mode) or Win32DiskImager. Keep a copy of the card you "
                f"took out first.")
            return
        self._done(True,
            f"{info['display']} installer rebuilt with "
            f"{what}.\n\n"
            f"Output: {self.output_img}\n\n"
            f"Flash the whole image to your machine's installer medium -- a "
            f"USB drive or a microSD card, depending on the unit (some CGC "
            f"machines install from a microSD master card, not USB). Easiest: "
            f"use the \"Build / flash SD card...\" button on this "
            f"Write tab (run the app as Administrator). You can also use "
            f"Etcher / Rufus (DD mode) / Win32DiskImager. Insert it with the "
            f"machine powered off, power on, and follow CGC's on-screen "
            f"installer prompt. Keep a backup of the untouched card/drive "
            f"first.")

    def _copy_last_build(self):
        """Put the build at ``update_from`` at the output, a new file, with its
        record, so only what changed since is then written.  Anything that
        stops the copy but the user's Cancel builds from the original."""
        src, dst = self.update_from, self.output_img
        if os.path.exists(dst):
            self._log(f"{dst} already exists, so {os.path.basename(src)} is "
                      f"not copied over it.", "warning")
            return
        self._log(f"Copying the last build, {src}, to "
                  f"{os.path.basename(dst)}. Only what changed since it was "
                  f"built is then written, and {os.path.basename(src)} is "
                  f"kept as it is.", "info")
        os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
        try:
            build_record.copy_build(
                src, dst, progress=lambda d, t: self._progress(
                    d, t, f"{d >> 20} of {t >> 20} MB"),
                cancel=self._check_cancel)
        except PipelineError:
            raise
        except Exception as e:  # noqa: BLE001 - the original is the fallback
            self._log(f"The last build could not be copied to the new name "
                      f"({e}); building from the original instead.", "warning")
            self.update = False
            return
        self.update = True

    def _last_delta(self):
        """What the build at the output wrote on the card, as its record has
        it, when this build may update it; else None, and the log says why."""
        if self.update is False:
            return None
        rec = build_record.read(self.output_img)
        why = build_update_reason(self.original_img, self.assets_dir,
                                  self.output_img)
        if why is None:
            return rec["delta"]
        if self.update or rec:
            self._log(f"Building from the original rather than updating the "
                      f"build already at {self.output_img}: {why}.",
                      "warning" if self.update else "info")
        return None

    def _run_mapped(self, info, game_key, changed, mod_plan):
        """Build as the original plus the bytes that change (PAD-2332).

        Everything is worked out and checked before the output is touched, so
        a build that is refused leaves the last one as it was.  Raises
        :class:`mapped_edit.Unsupported`, also before the output is touched,
        for a card that has to be built the long way."""
        last = self._last_delta()
        stock = build_record.file_stamp(self.original_img)
        work, drop_work = self._edit_folder(changed)
        executor = self.executor
        try:
            if changed or self._remote:
                with open(self.original_img, "rb") as f:
                    delta = self._plan_delta(f, stock["size"], work, info,
                                             game_key, changed, mod_plan)
            else:
                delta = ME.Delta()
            self.executor = executor
            self._card_reader = None
            self._check_cancel()
            self._set_phase(3)
            self._write_delta(delta, last, stock, game_key,
                              bool(changed or self._remote))
        finally:
            self.executor = executor
            self._card_reader = None
            drop_work()

    def _edit_folder(self, changed):
        """Where the partitions' stand-ins go: ``(host folder, drop it)``.

        On Windows that is WSL's own disk, reached from here through its
        network share.  The Linux tools do the editing, and their small
        writes to a Windows drive are some twenty times slower: 24 to 40 s
        for one 230 MB sound bank, on every build.  Without the room there,
        or without the share, the app's temporary folder does."""
        self._stage_exec = None
        executor = self.executor
        if sys.platform == "win32" and (changed or self._remote):
            stage = f"/var/tmp/cgc_edit_{os.getpid()}_{os.urandom(4).hex()}"
            carried = self.carry.packed() if self.carry else None
            # a code mod's library is not built yet (_build_mods, later): it is small
            need = 1024 + (sum(os.path.getsize(p) for p in changed.values()
                               if os.path.isfile(p))
                           + (os.path.getsize(carried) if carried else 0)
                           ) // (1024 * 1024)

            def drop():
                try:
                    executor.run(f"rm -rf {stage}", timeout=120)
                except (CommandError, OSError, subprocess.SubprocessError):
                    pass
            try:
                # and what a build that was killed left behind a day ago
                free = executor.run(
                    "find /var/tmp -maxdepth 1 -name 'cgc_edit_*' "
                    "-mmin +1440 -exec rm -rf {} + ; "
                    f"mkdir {stage} && chmod 777 {stage} && "
                    f"df -Pm {stage} | tail -1 | tr -s ' ' | cut -d' ' -f4",
                    timeout=60)
                host = self._exec_to_host(stage)
                if int(free.split()[-1]) >= need and os.path.isdir(host):
                    self._stage_exec = stage
                    return host, drop
            except (CommandError, OSError, ValueError, IndexError,
                    subprocess.SubprocessError):
                pass
            drop()
        work = pad_temp.mkdtemp(prefix="pad_cgc_edit_")
        return work, lambda: shutil.rmtree(work, ignore_errors=True)

    def _stage_path(self, tools, path):
        """What the Linux tools call the stand-in at *path*."""
        if self._stage_exec:
            return f"{self._stage_exec}/{os.path.basename(path)}"
        return tools.to_exec_path(path)

    def _plan_delta(self, f, size, work, info, game_key, changed, mod_plan):
        """Edit the game partition on a stage; returns the card's changes."""
        tools = self.executor
        self._set_phase(1)
        part = self._layout["part"]
        inner = ME.whole(f, size).part(part["start_bytes"],
                                       part["size_bytes"])
        parts = []
        label = "game partition"
        if self._layout["kind"] != "direct":
            self._log("Reading the installer's data partition...", "info")
            p3 = ME.Stage(inner, os.path.join(work, "p3.img"),
                          self._check_cancel)
            # CGC ships every installer with P3's journal DIRTY.  The machine
            # would replay it at the first mount of /data, so retire it here
            # (the long way round does the same).
            self.executor = _HeldClock(tools, p3.before.clock)
            self._replay_stale_journal(self._stage_path(tools, p3.path),
                                       "installer data partition "
                                       f"({_part_name(self._layout)})")
            emmc = self._map_emmc(p3)
            tidied = p3.scan()
            # PAD-2482: beside emmc.img, never inside it - the machine copies
            # emmc.img whole onto its own drive
            self._carry_onto(self._stage_path(tools, p3.path),
                             "installer data partition")
            parts.append((p3.path, p3.changes(tidied)))
            try:
                part = _parse_mbr_for_linux(emmc.read_at(446, 64).hex())
            except ValueError as e:
                raise PipelineError("Stage partitions",
                    f"The installer's emmc.img holds no game partition "
                    f"({e}). The original image is unchanged.")
            inner = emmc.part(part["start_bytes"], part["size_bytes"])
            label = "inner game partition"
        self._log("Reading the game partition...", "info")
        game = ME.Stage(inner, os.path.join(work, "game.img"),
                        self._check_cancel)
        self.executor = _HeldClock(tools, game.before.clock)
        game_exec = self._stage_path(tools, game.path)
        self._replay_stale_journal(game_exec, label)
        tidied = game.scan()

        self._set_phase(2)
        self._card_reader = game.before.reader
        self._written_inodes = set()
        self._edit_game_partition(game_exec, info, game_key, changed,
                                  mod_plan)
        self._log("Working out what changes on the card...", "info")
        parts.append((game.path, game.changes(tidied, self._written_inodes)))
        return ME.Delta(parts, self._check_cancel)

    #: work with an emmc.img that has holes.  A build has a longer way round
    #: that fills them; a card written in place has not.
    _EMMC_HOLES = False

    def _map_emmc(self, p3):
        """The card's ``emmc.img`` as it lies on it: a :class:`mapped_edit.MappedFile`
        over the card.  Its place must be the same before and after the
        journal of the partition it lies on was replayed."""
        from ..stern.ext4 import Ext4Error
        from .formats import _ext4_lookup
        found = []
        with open(p3.path, "rb") as f:
            for reader in (p3.before.reader,
                           ME.Ext4Reader(f, 0, p3.src.size)):
                try:
                    ino = _ext4_lookup(
                        reader, self._layout.get("emmc_path")
                        or EMMC_INNER_PATH)
                    node = reader.read_inode(ino) if ino else None
                    size = node["size"] if node else 0
                    runs = reader._runs_flagged(node) if size else []
                    found.append((size, runs,
                                  reader.mapped_ranges(node) if size else []))
                except (Ext4Error, OSError, ValueError, struct.error) as e:
                    raise ME.Unsupported(f"its emmc.img could not be read "
                                         f"({e})")
        size, runs, ranges = found[1]
        self._check_emmc_size(size)
        if found[0] != found[1]:
            raise ME.Unsupported("its emmc.img moves when the partition it "
                                 "is on is repaired")
        if any(unwritten for _l, _p, _n, unwritten in runs):
            raise ME.Unsupported("part of its emmc.img was never written")
        pieces = []
        for at, off, n in ranges:
            for disk, length in p3.src.pieces(off, n):
                pieces.append((at, disk, length))
                at += length
        return ME.MappedFile(p3.src.f, pieces, size, self._EMMC_HOLES)

    def _write_delta(self, delta, last, stock, game_key, modified):
        """Phase 3: the output, whole or updated, its check and its record."""
        out = self.output_img
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        recorded = build_record.mark_building(out)
        if not recorded:
            last = None
        mb = 1024 * 1024
        if last is None:
            self._log(f"Copying {os.path.basename(self.original_img)} -> "
                      f"{os.path.basename(out)}...", "info")
            started = []

            def copied(done, total, text=""):
                started.append(1)
                self._check_cancel()
                self._progress(done, total, text)
            try:
                _copy_with_progress(self.original_img, out, stock["size"],
                                    copied)
            except BaseException:
                if started:
                    # part of a card is no card: take it away again
                    build_record.remove(out)
                    try:
                        os.remove(out)
                    except OSError:
                        pass
                raise
        else:
            self._log(f"Updating the last build, {os.path.basename(out)}: "
                      f"only what changed since is written.", "info")
        try:
            n = delta.apply(
                self.original_img, out, last or (),
                lambda d, t: (self._check_cancel(), self._progress(
                    d, t, f"{d / mb:.0f} of {t / mb:.0f} MB")))
        except BaseException:
            # Half old, half new: complete-looking, flashable, and broken.
            build_record.remove(out)
            self._quarantine_output()
            raise
        self._log(f"  {n / mb:.1f} MB of changes written.", "info")
        try:
            self._final_output_verify(expect_clean_journal=modified)
        except PipelineError:
            build_record.remove(out)
            raise
        if not recorded:
            return
        # Last of all: from here on the next build may update this one.
        from ... import __version__
        try:
            build_record.write(out, {
                "version": build_record.BUILD_MANIFEST_VERSION,
                "app": __version__,
                "rules": BUILD_RULES,
                "maker": BUILD_MAKER,
                "game": game_key,
                "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "complete": True,
                "stock": stock,
                "output": build_record.file_stamp(out),
                "assets": os.path.abspath(self.assets_dir),
                "delta": delta.ranges,
            })
        except OSError as e:
            build_record.remove(out)
            self._log(f"The build's record could not be written ({e}), so "
                      f"the next build starts from the original.", "warning")

    def _carry_onto(self, part_exec, check=""):
        """Put the project for PAD in the top folder of the partition at
        *part_exec*, in place of an earlier build's (PAD-2482).  *check* names
        the partition when nothing after this checks its filesystem.  A project
        that can't go on is said in the log; the build is as good without."""
        if self.carry is None:
            return
        img = shlex.quote(part_exec)
        at = "/" + CARRIED

        def dbg(command, write=False, timeout=60):
            return self.executor.run(
                f"debugfs {'-w ' if write else ''}-R {shlex.quote(command)} "
                f"{img} 2>&1", timeout=timeout)
        touched = False
        if re.search(r"\bInode:\s*\d+", self._inner_stat(part_exec, at)):
            dbg(f"rm {at}", True)
            touched = True
        stats = dbg("stats")
        free = re.search(r"^Free blocks:\s*(\d+)", stats, re.M)
        bsize = re.search(r"^Block size:\s*(\d+)", stats, re.M)
        if not (free and bsize):
            self._log("The project was not put on the card for PAD: its free "
                      "space could not be read.", "warning")
            return
        path = self.carry.packed(room=max(
            0, int(free.group(1)) * int(bsize.group(1)) - CC_BANK_HEADROOM))
        if path:
            touched = True
            src = _quote_dbg(self.executor.to_exec_path(path))
            dbg(f"write {src} {at}", True, 1800)
            said = self._inner_stat(part_exec, at)
            size = re.search(r"\bSize:\s*(\d+)", said)
            if not size or int(size.group(1)) != os.path.getsize(path):
                dbg(f"rm {at}", True)
                self._log("The project was not put on the card for PAD: it "
                          "did not land whole.", "warning")
            else:
                node = re.search(r"\bInode:\s*(\d+)", said)
                if node and self._written_inodes is not None:
                    self._written_inodes.add(int(node.group(1)))
        if touched and check:
            self._verify_partition_fs(part_exec, check)

    def _edit_game_partition(self, inner_exec, info, game_key, changed,
                             mod_plan):
        """Phase 2: put every changed file into the game partition staged at
        *inner_exec* and check it, without touching the output."""
        inner_root = self._layout.get("root") or _game_root(
            self.executor, inner_exec, info, "Write")
        card_dir = pad_temp.mkdtemp(prefix="pad_cgc_libs_")
        try:
            self._build_mods(inner_exec, mod_plan, changed, card_dir)
            self._check_programs(inner_exec, changed, card_dir, inner_root)
        finally:
            shutil.rmtree(card_dir, ignore_errors=True)
        if game_key == "cactus_canyon":
            self._fit_cc_bank(inner_exec, changed, inner_root)
        else:
            self._fit_jps_banks(inner_exec, changed, inner_root)
        self._log("Writing modified files into inner ext4 via debugfs...",
                  "info")
        self._write_modified_files(inner_exec, changed, inner_root)
        try:
            modes = RA.modes_wanted(game_key, changed)
            written = (RA.apply(self, inner_exec, self._remote, game_key,
                                changed, inner_root, modes)
                       if self._remote or modes is not None else [])
            self._send = RA.collect_record(self, inner_exec, self._remote,
                                           game_key, changed, inner_root,
                                           written)
        except RA.RemoteAccessError as e:
            raise PipelineError("Write", f"{e} The build was stopped; the "
                                f"original image is unchanged.")

        if self._layout["kind"] == "direct":
            self._carry_onto(inner_exec)                # PAD-2482

        # The mods were just written with debugfs -w, which exits 0 even
        # when it damages the filesystem it is editing, and this is the one
        # the game boots from.
        self._verify_partition_fs(
            inner_exec, "game partition" if self._layout["kind"] == "direct"
            else "inner game partition (emmc P2)")

    def _card_file(self, inner_exec, path, dest, timeout=600):
        """Copy the card's own file *path* out of the game partition to *dest*
        on this computer.  A mapped edit reads the ORIGINAL: its stage has no
        file data."""
        if self._card_reader is None:
            dump = shlex.quote(
                f"dump {_quote_dbg(path)} "
                f"{_quote_dbg(self.executor.to_exec_path(dest))}")
            self.executor.run(
                f"debugfs -R {dump} {shlex.quote(inner_exec)} 2>&1",
                timeout=timeout)
            return
        m = re.search(r"\bInode:\s*(\d+)", self._inner_stat(inner_exec, path))
        if m:
            r = self._card_reader
            r.extract_file(r.read_inode(int(m.group(1))), dest)

    def _run_staged(self, info, game_key, changed, mod_plan):
        """The long way: copy the card, carry the partitions out, edit, and
        carry them back.  For a card :mod:`.mapped_edit` can't work on."""
        self._set_phase(1)
        os.makedirs(os.path.dirname(self.output_img) or ".", exist_ok=True)
        if os.path.abspath(self.original_img) != os.path.abspath(
                self.output_img):
            self._log(
                f"Copying {os.path.basename(self.original_img)} -> "
                f"{os.path.basename(self.output_img)}...", "info")
            size = os.path.getsize(self.original_img)
            _copy_with_progress(self.original_img, self.output_img,
                                size, self._progress)
        self._check_cancel()

        if not changed and not self._remote:
            # Even a verbatim copy must hold a real payload: this path runs no
            # other guard, so a source whose emmc.img is empty (RTS's recurring
            # 0-byte/2023 payload, copied straight through) would otherwise
            # ship a card the machine SHELL-ERRORs on.
            self._final_output_verify()
            return

        # Stage the nested partitions on the executor side.
        data_part = self._layout["part"]
        direct = self._layout["kind"] == "direct"
        emmc_path = self._layout.get("emmc_path") or EMMC_INNER_PATH
        p_name = _part_name(self._layout)
        run_id = os.getpid()
        stage = _stage_dir_for(run_id, game_key)
        out_exec = self.executor.to_exec_path(self.output_img)
        p3_exec = f"{stage}/p3.img"
        emmc_exec = f"{stage}/emmc.img"
        inner_exec = f"{stage}/inner.img"

        try:
            self.executor.run(f"mkdir -p {stage} && rm -f {p3_exec} "
                              f"{emmc_exec} {inner_exec}", timeout=30)

            if direct:
                self._log("Extracting the game partition from output .img...",
                          "info")
                self.executor.run(
                    _dd_range(out_exec, inner_exec, data_part['start_bytes'],
                              data_part['size_bytes']),
                    timeout=_dd_timeout(data_part['size_bytes']),
                )
                # The game partition is the one we edit and the one the
                # machine mounts: retire any armed journal before debugfs.
                self._replay_stale_journal(inner_exec, "game partition")
                inner_part = data_part
            else:
                self._log(f"Extracting installer {p_name} from output "
                          f".img...", "info")
                # Byte-exact (_dd_range) — see the matching note in
                # Extract. Whole-MiB rounding here dropped P3's sub-MiB tail
                # (Pulp Fiction P3 = 4607.998 MiB), so the round-tripped ext4 came
                # out shorter than its superblock and the machine froze mounting
                # /data at power-up.
                self.executor.run(
                    _dd_range(out_exec, p3_exec, data_part['start_bytes'],
                              data_part['size_bytes']),
                    timeout=_dd_timeout(data_part['size_bytes']),
                )
                # CGC ships every installer with P3's journal DIRTY (the factory
                # pulled the card without unmounting; `needs_recovery` is set and
                # ~64 MB of stale 2024 transactions are pending).  All our edits
                # below go through debugfs, which bypasses the journal -- so on a
                # stock-derived P3 the machine's kernel would replay those stale
                # factory transactions OVER our modifications at its first mount
                # of /data, reverting /emmc.img's inode to a deleted 0-byte
                # factory placeholder ("SHELL ERROR", dcfldd has nothing to copy).
                # Replay + retire the journal here, BEFORE any debugfs touches the
                # filesystem, so the machine finds nothing to replay.
                self._replay_stale_journal(
                    p3_exec, f"installer data partition ({p_name})")
                self.executor.run(
                    f"debugfs -R 'dump {emmc_path} {emmc_exec}' "
                    f"{p3_exec} 2>&1", timeout=900)
                # Sanity-floor the dumped payload BEFORE we build on it.  If the
                # source .img's emmc.img is empty/truncated (RTS's Pulp Fiction
                # card shipped a 0-byte emmc.img carried straight from a bad
                # source), the dump is empty too -- and the later staged-vs-
                # repacked size guard can't catch it (0 == 0 passes).  A real
                # payload is 0.7-4 GB; anything under 256 MB is broken.  Abort loudly
                # here rather than flash a card the machine SHELL-ERRORs on.
                self._verify_dumped_emmc(emmc_exec)
                mbr_hex = self.executor.run(
                    f"xxd -s 446 -l 64 -c 64 -p {emmc_exec}", timeout=10).strip()
                inner_part = _parse_mbr_for_linux(mbr_hex)
                self.executor.run(
                    _dd_range(emmc_exec, inner_exec, inner_part['start_bytes'],
                              inner_part['size_bytes']),
                    timeout=_dd_timeout(inner_part['size_bytes']),
                )
                # Stock inner game filesystems ship clean today, but this is the
                # other fs we edit with journal-bypassing debugfs -- same replay
                # hazard as P3 if any title/version ever ships it dirty.
                self._replay_stale_journal(inner_exec, "inner game partition")

            self._set_phase(2)
            self._edit_game_partition(inner_exec, info, game_key, changed,
                                      mod_plan)
            self._set_phase(3)

            if direct:
                self._log("Writing the game partition back into the output "
                          ".img...", "info")
                try:
                    self.executor.run(
                        _dd_range(inner_exec, out_exec, 0,
                                  data_part['size_bytes'],
                                  seek=data_part['start_bytes']),
                        timeout=_dd_timeout(data_part['size_bytes'], 1800))
                except Exception:
                    # A partial write-back leaves a flashable, broken card.
                    self._quarantine_output()
                    raise
            else:
                self._log("Re-packing emmc.img (inner P2 -> emmc.img)...", "info")
                # Byte-exact seek/count so the inner ext4's sub-MiB tail isn't
                # dropped (same rounding trap as the extract dd's above).
                self.executor.run(
                    _dd_range(inner_exec, emmc_exec, 0, inner_part['size_bytes'],
                              seek=inner_part['start_bytes']),
                    timeout=_dd_timeout(inner_part['size_bytes']))

                self._log(f"Re-packing installer {p_name} (emmc.img into "
                          f"it)...", "info")
                emmc_meta = _parse_inode_meta(
                    self._inner_stat(p3_exec, emmc_path))
                self.executor.run(
                    f"debugfs -w -R 'rm {emmc_path}' {p3_exec} 2>&1 "
                    f"|| true", timeout=120)
                self.executor.run(
                    f"debugfs -w -R 'write {emmc_exec} {emmc_path}' "
                    f"{p3_exec} 2>&1", timeout=900)
                self._restore_meta(p3_exec, emmc_path, emmc_meta,
                                   _parse_inode_meta(
                                       self._inner_stat(p3_exec, emmc_path)))

                # debugfs `write` exits 0 even when it never created the file or
                # ran P3 out of space partway.  e2fsck below can't catch that
                # either: a missing or truncated-but-consistent emmc.img is a
                # CLEAN filesystem.  On the machine it is exactly what the
                # installer's `dcfldd if=/data/emmc.img` copy trips over as a
                # "SHELL ERROR", so check presence + exact byte size here.
                self._verify_repacked_emmc(p3_exec, emmc_exec, emmc_path)
                self._carry_onto(p3_exec)               # PAD-2482

                # Guard the unguarded debugfs re-pack: a P3 ext4 that ends up
                # short or inconsistent makes the machine hang mounting /data at
                # power-up (a dead freeze before pinstall even draws — RTS's Pulp
                # Fiction card). debugfs exits 0 on such damage, so verify the
                # re-packed P3 read-only and abort loudly rather than shipping an
                # image the on-machine kernel can't mount.
                self._verify_partition_fs(
                    p3_exec, f"installer data partition ({p_name})")

                self._log(f"Re-packing installer .img ({p_name} into "
                          f"output)...", "info")
                try:
                    self.executor.run(
                        _dd_range(p3_exec, out_exec, 0, data_part['size_bytes'],
                                  seek=data_part['start_bytes']),
                        timeout=_dd_timeout(data_part['size_bytes'], 1800))
                except Exception:
                    # A failed/partial write-back leaves the output half-stock,
                    # half-modified: complete-looking, flashable, and broken.
                    self._quarantine_output()
                    raise

        finally:
            try:
                self.executor.run(f"rm -rf {stage}", timeout=30)
            except Exception:
                pass

        # Final backstop: read the finished output's payload back and confirm
        # it's real, whatever happened upstream (a bad source, a stale mount,
        # a partial write).  Same check the no-op path runs, plus the
        # armed-journal refusal that only applies to modified builds.
        self._final_output_verify(expect_clean_journal=True)

    def _fit_cc_bank(self, inner_exec, changed, inner_root):
        """Cut Cactus Canyon's longer sounds back if the card has no room.

        The repack pre-step let each new_audio sound keep its own length, so
        ccdata/usb.so grows with a longer one (PAD-919).  The game partition
        it lives on is CGC's Debian root, shipped nearly full (cc113: 37 MB
        free, already inside root's reserve), and it is also where the
        machine keeps its logs and settings - so the bank may only grow
        while :data:`CC_BANK_HEADROOM` stays free.  Past that, the bank is
        rebuilt from the card's own usb.so with every replacement fitted to
        its original slot, as Write always did before, and each cut is named
        in the log.
        """
        rel = "ccdata/usb.so"
        host = changed.get(rel)
        if not host or not os.path.isfile(host):
            return
        root = inner_root.rstrip("/")

        def card_size(r):
            m = re.search(r"\bSize:\s*(\d+)",
                          self._inner_stat(inner_exec, f"{root}/{r}"))
            return int(m.group(1)) if m else 0

        grow = os.path.getsize(host) - card_size(rel)
        if grow <= 0:
            return
        others = sum(max(0, os.path.getsize(p) - card_size(r))
                     for r, p in changed.items() if r != rel)
        stats = self.executor.run(
            f"debugfs -R stats {shlex.quote(inner_exec)} 2>&1", timeout=60)
        free = re.search(r"^Free blocks:\s*(\d+)", stats, re.M)
        bsize = re.search(r"^Block size:\s*(\d+)", stats, re.M)
        if not (free and bsize):
            raise PipelineError("Write",
                f"Could not read the game partition's free space "
                f"(debugfs stats):\n{stats.strip()[:400]}")
        free = int(free.group(1)) * int(bsize.group(1))
        mb = 1024 * 1024
        if grow + others + CC_BANK_HEADROOM <= free:
            self._log(
                f"  Cactus Canyon's sound bank grows by {grow / mb:.1f} MB "
                f"for the longer sounds; {(free - grow - others) / mb:.1f} "
                f"MB of the card's game partition stays free.", "info")
            return
        from . import cc_usb_audio
        card = pad_temp.mkdtemp(prefix="pad_cc_usb_")
        try:
            card_usb = os.path.join(card, "usb.so")
            self._card_file(inner_exec, f"{root}/{rel}", card_usb)
            summary = cc_usb_audio.repack_usb(
                card_usb, os.path.join(self.assets_dir, NEW_AUDIO_SUBDIR),
                host, fit=True)
            # Every sound is back to the card's lengths, so the card's own
            # scripts time them (PAD-2095).  The bank has no end-of-game
            # record now, so pin ends the game on the Gold Mine song again
            # (PAD-2099).
            pin_host = changed.get("pin")
            if pin_host and os.path.isfile(pin_host):
                try:
                    cc_usb_audio.set_game_over_music(pin_host, False)
                except cc_usb_audio.UsbAudioError:
                    pass
            i2c_host = changed.get("ccdata/i2c.so")
            if i2c_host:
                self._card_file(inner_exec, f"{root}/ccdata/i2c.so", i2c_host)
        finally:
            shutil.rmtree(card, ignore_errors=True)
        self._log(
            f"  The longer sounds need {grow / mb:.1f} MB more on the card, "
            f"but its game partition has {free / mb:.1f} MB free and "
            f"{CC_BANK_HEADROOM // mb} MB of that must stay free for the "
            f"machine. Each was cut to its original length instead:",
            "warning")
        for name, was, now in summary["cut"]:
            self._log(f"    {NEW_AUDIO_SUBDIR}/{name}: {now:.1f} s cut to "
                      f"{was:.1f} s", "warning")
        if summary.get("game_over_dropped"):
            self._log("    The end of the game plays the Gold Mine Multiball "
                      "song again, as there is no room for its own music.",
                      "warning")
        self._log("  Shorter files fit: about 10 s of sound per MB.",
                  "warning")

    def _fit_jps_banks(self, inner_exec, changed, inner_root):
        """Cut Pulp Fiction's longer sounds back if the card has no room.

        The repack pre-step let each replacement keep its own length, so a
        ``data/*.bnk`` grows with a longer one (PAD-2161).  Like Cactus
        Canyon's bank, it may only grow while :data:`CC_BANK_HEADROOM` of
        the game partition stays free.  Past that, every grown bank is
        rebuilt from the card's own copy with each replacement fitted to its
        original length, and each cut is named in the log.
        """
        from .jps_bnk import repack_bnk
        root = inner_root.rstrip("/")

        def card_size(r):
            m = re.search(r"\bSize:\s*(\d+)",
                          self._inner_stat(inner_exec, f"{root}/{r}"))
            return int(m.group(1)) if m else 0

        sizes = {r: card_size(r) for r in changed}
        banks = [r for r, p in changed.items()
                 if r.lower().endswith(".bnk") and os.path.isfile(p)
                 and os.path.getsize(p) > sizes[r]
                 and os.path.isdir(p[:-4])]
        if not banks:
            return
        grow = sum(max(0, os.path.getsize(p) - sizes[r])
                   for r, p in changed.items() if os.path.isfile(p))
        stats = self.executor.run(
            f"debugfs -R stats {shlex.quote(inner_exec)} 2>&1", timeout=60)
        free = re.search(r"^Free blocks:\s*(\d+)", stats, re.M)
        bsize = re.search(r"^Block size:\s*(\d+)", stats, re.M)
        if not (free and bsize):
            raise PipelineError("Write",
                f"Could not read the game partition's free space "
                f"(debugfs stats):\n{stats.strip()[:400]}")
        free = int(free.group(1)) * int(bsize.group(1))
        mb = 1024 * 1024
        if grow + CC_BANK_HEADROOM <= free:
            self._log(
                f"  The sound banks grow by {grow / mb:.1f} MB for the "
                f"longer sounds; {(free - grow) / mb:.1f} MB of the card's "
                f"game partition stays free.", "info")
            return
        self._log(
            f"  The longer sounds need {grow / mb:.1f} MB more on the card, "
            f"but its game partition has {free / mb:.1f} MB free and "
            f"{CC_BANK_HEADROOM // mb} MB of that must stay free for the "
            f"machine. Each was cut to its original length instead.",
            "warning")
        card = pad_temp.mkdtemp(prefix="pad_pf_bnk_")
        try:
            for rel in banks:
                host = changed[rel]
                card_bnk = os.path.join(card, os.path.basename(host))
                self._card_file(inner_exec, f"{root}/{rel}", card_bnk)
                summary = repack_bnk(card_bnk, host[:-4], host)
                for note in summary.get("clamp_notes", []):
                    self._log(f"    {rel}: {note}", "warning")
        finally:
            shutil.rmtree(card, ignore_errors=True)

    def _inner_stat(self, inner_exec, path):
        cmd = shlex.quote(f"stat {_quote_dbg(path)}")
        return self.executor.run(
            f"debugfs -R {cmd} {shlex.quote(inner_exec)} 2>&1", timeout=60)

    def _dump_card_lib(self, inner_exec, name, dirs, host_dir):
        """Copy the library *name* the machine would load out of the game
        filesystem into *host_dir*: the first of *dirs* that has it, its
        symlinks followed inside the image.  Returns the host path, or None
        when no folder has it."""
        for d in dirs:
            path = f"{d.rstrip('/')}/{name}"
            for _hop in range(8):
                out = self._inner_stat(inner_exec, path)
                m = re.search(r"\bType:\s*(\w+)", out)
                if not m or "not found" in out.lower():
                    break
                if m.group(1) == "symlink":
                    link = re.search(r'Fast link dest:\s*"([^"]*)"', out)
                    if not link:
                        break
                    path = posixpath.normpath(posixpath.join(
                        posixpath.dirname(path), link.group(1)))
                    continue
                if m.group(1) != "regular":
                    break
                sub = os.path.join(host_dir, str(len(os.listdir(host_dir))))
                os.makedirs(sub)
                dest = os.path.join(sub, name)
                self._card_file(inner_exec, path, dest, timeout=120)
                if os.path.isfile(dest) and os.path.getsize(dest):
                    return dest
                break
        return None

    def _build_mods(self, inner_exec, plan, changed, card_dir):
        """Compile the project's ``pad_mods/`` C for the machine (PAD-877),
        linked against the glibc on the card being written, so a mod can ask
        for nothing the machine does not have."""
        if not plan:
            return
        self._log(f"Building {len(plan)} code mod(s) from {M.MODS_DIR}/ "
                  f"against the machine's own libraries...", "info")
        try:
            self.executor.run(f"command -v {M.CROSS_CC} >/dev/null",
                              timeout=10)
        except CommandError:
            raise PipelineError("Write",
                f"Building {M.MODS_DIR}/ needs the ARM cross compiler "
                f"({M.CROSS_CC}), which is not installed. "
                f"{_cross_cc_hint()} Nothing was written; the original "
                f"image is unchanged.")
        x = self.executor.to_exec_path
        libs = []
        for name in M.LINK_LIBS:
            got = self._dump_card_lib(inner_exec, name, M.LIB_DIRS, card_dir)
            if got:
                libs.append(x(got))
            elif name == "libc.so.6":
                raise PipelineError("Write",
                    f"The game filesystem has no libc.so.6 to build "
                    f"{M.MODS_DIR}/ against. Nothing was written; the "
                    f"original image is unchanged.")
        compat = os.path.join(card_dir, "pad_libc_compat.c")
        with open(compat, "w", encoding="utf-8", newline="\n") as f:
            f.write(M.COMPAT_SOURCE)
        mods_root = os.path.join(self.assets_dir, M.MODS_DIR)
        for target, sources in sorted(plan.items()):
            self._check_cancel()
            out = changed[target]
            os.makedirs(os.path.dirname(out), exist_ok=True)
            if os.path.exists(out):
                os.remove(out)
            incs = []
            dirs = [os.path.dirname(s) for s in sources]
            # a library folder keeps its headers in include/ (the custom modes)
            dirs += [d for d in (os.path.join(d, "include") for d in dirs)
                     if os.path.isdir(d)]
            for d in dirs + [mods_root]:
                if x(d) not in incs:
                    incs.append(x(d))
            cmd = M.compile_command(M.CROSS_CC, x(out),
                                    [x(s) for s in sources] + [x(compat)],
                                    incs, libs)
            try:
                said = self.executor.run(cmd, timeout=300)
            except CommandError as e:
                raise PipelineError("Write",
                    f"{target} did not build from {M.MODS_DIR}/ (a function "
                    f"the machine's glibc does not have shows up as an "
                    f"\"undefined reference\"). Nothing was written; the "
                    f"original image is unchanged.\n\n"
                    f"{(e.output or '').strip()[-1500:]}")
            if not os.path.isfile(out):
                raise PipelineError("Write",
                    f"{target} did not build (no library was written): "
                    f"{(said or '').strip()[-600:]}")
            for line in (said or "").strip().splitlines()[-10:]:
                self._log(f"    {line}", "info")
            self._log(f"  built {target} ({os.path.getsize(out):,} bytes)",
                      "success")

    def _check_programs(self, inner_exec, changed, card_dir, inner_root):
        """Refuse a program or library the machine cannot load (PAD-877):
        not 32-bit hard-float ARM, or asking a library for a symbol version
        the card's copy of it does not define -- a modern gcc's
        ``dlsym@GLIBC_2.34`` against the machine's glibc 2.13.  Preloaded at
        boot that is a dead PID 1 and a boot loop, so it never ships."""
        elfs = {rel: p for rel, p in changed.items() if M.is_elf(p)}
        if not elfs:
            return
        self._log(f"Checking {len(elfs)} program(s) and librar(ies) against "
                  f"the machine's own libraries...", "info")
        shipped = {rel.rsplit("/", 1)[-1]: p for rel, p in changed.items()}
        root = inner_root.rstrip("/")
        found = {}
        problems = []
        for rel, path in sorted(elfs.items()):
            self._check_cancel()
            try:
                info = M.read_elf_file(path)
            except (OSError, M.ElfError) as e:
                problems.append(f"{rel} could not be read as a program ({e}).")
                continue
            here = posixpath.dirname(f"{root}/{rel}")
            dirs = [p.replace("${ORIGIN}", here).replace("$ORIGIN", here)
                    for p in info["runpath"]]
            dirs = tuple(dirs + [here] + list(M.LIB_DIRS))
            card_libs = {}
            for lib in sorted(set(info["needed"]) | set(info["verneed"])):
                if lib in shipped and M.is_elf(shipped[lib]):
                    host = shipped[lib]
                else:
                    if (lib, dirs) not in found:
                        found[(lib, dirs)] = self._dump_card_lib(
                            inner_exec, lib, dirs, card_dir)
                    host = found[(lib, dirs)]
                try:
                    card_libs[lib] = M.read_elf_file(host) if host else None
                except (OSError, M.ElfError):
                    card_libs[lib] = None
                if card_libs[lib] is None:
                    self._log(f"  {rel} needs {lib}, which is not in the "
                              f"machine's library folders -- not checked "
                              f"(the game may load it from a folder of its "
                              f"own).", "warning")
            why = M.check_elf(rel, info, card_libs)
            if why:
                problems += why
                continue
            top = M.newest([v for vs in info["verneed"].values() for v in vs])
            self._log(f"  {rel}: 32-bit ARM"
                      + (f", asks for up to {top} -- the machine has it"
                         if top else ""), "success")
        if problems:
            raise PipelineError("Write",
                "This build would not run on the machine:\n\n"
                + "\n\n".join(problems)
                + "\n\nNothing was written; the original image is "
                  "unchanged.")

    def _make_inner_dirs(self, inner_exec, inner_root, changed):
        """Create every folder a modified file needs inside the inner ext4.

        debugfs ``write`` cannot create a parent directory: a brand-new file
        in a folder the game does not have (``custom_modes/mod.c``,
        ``lib/custom.so``) never lands and the post-write verify aborts the
        build.  Walk each file's folders from the asset root down, ``mkdir``
        the missing ones and give each the owner of the folder it sits in
        (debugfs makes them root's), so a new folder looks like its
        siblings to the game's own user.
        """
        img_q = shlex.quote(inner_exec)

        def stat(path):
            cmd = shlex.quote(f"stat {_quote_dbg(path)}")
            return self.executor.run(f"debugfs -R {cmd} {img_q} 2>&1",
                                     timeout=60)

        root = inner_root.rstrip("/")
        seen = set()
        for rel in sorted(changed):
            parent = root
            for part in rel.split("/")[:-1]:
                path = f"{parent}/{part}"
                if path not in seen:
                    seen.add(path)
                    if "not found" in stat(path).lower():
                        self._mkdir_inner(img_q, path, stat(parent or "/"))
                        if "not found" in stat(path).lower():
                            raise PipelineError("Write",
                                f"Could not create the folder {path} inside "
                                f"the game filesystem for {rel}. The build "
                                f"was aborted; the original image is "
                                f"unchanged.")
                parent = path

    def _mkdir_inner(self, img_q, path, parent_stat):
        self._log(f"  + folder {path}", "info")
        self.executor.run(
            f"debugfs -w -R {shlex.quote(f'mkdir {_quote_dbg(path)}')} "
            f"{img_q} 2>&1", timeout=60)
        m = re.search(r"\bUser:\s*(\d+)\s+Group:\s*(\d+)", parent_stat)
        if m:
            for field, value in (("uid", m.group(1)), ("gid", m.group(2))):
                sif = shlex.quote(f"sif {_quote_dbg(path)} {field} {value}")
                self.executor.run(f"debugfs -w -R {sif} {img_q} 2>&1",
                                  timeout=60)

    def _write_modified_files(self, inner_exec, changed,
                              inner_root_to_assets_root):
        """Replace each modified file inside the inner ext4 via debugfs -w.

        ``changed`` is ``{rel_path_under_assets_dir: abs_host_path}``.
        The corresponding path inside the ext4 is
        ``inner_root_to_assets_root + "/" + rel``.
        """
        total = len(changed)
        self._make_inner_dirs(inner_exec, inner_root_to_assets_root, changed)
        # The mode/owner each file must land with (PAD-886): _wanted_meta.
        want_meta = {}
        for i, (rel, abs_host) in enumerate(sorted(changed.items())):
            self._check_cancel()
            inner_path = f"{inner_root_to_assets_root.rstrip('/')}/{rel}"
            src_exec = self.executor.to_exec_path(abs_host)
            self._progress(i, total, rel)
            self._log(f"  -> {inner_path}", "info")
            # Need rm + write as TWO separate -R invocations -- debugfs's
            # -R takes one command per flag; ';' inside the string is
            # treated as a literal char, not a separator, so 'rm X; write
            # Y Z' would feed rm three args and print a usage error.
            # We still want rm to be best-effort (a brand-new file under
            # an existing dir is allowed), so the failure-tolerant pass
            # is the rm; the write is the must-succeed step.
            #
            # shlex.quote the WHOLE debugfs command (and the image path) for
            # the shell.  ``_quote_dbg`` double-quotes the inner path so
            # debugfs groups spaces, but the command itself still has to reach
            # the shell as one token -- and a filename with an apostrophe
            # (e.g. "S0315_C6 We'll blow ... Martians.wav", common in
            # transcribe-named callouts) would otherwise close a naive outer
            # 'rm "..."' early ("unexpected EOF while looking for matching '").
            img_q = shlex.quote(inner_exec)
            want_meta[rel] = self._wanted_meta(inner_exec, inner_path,
                                               abs_host)
            rm_cmd = shlex.quote(f"rm {_quote_dbg(inner_path)}")
            self.executor.run(
                f"debugfs -w -R {rm_cmd} {img_q} "
                f"2>&1 | grep -vE '^debugfs |^$' || true",
                timeout=120,
            )
            try:
                write_cmd = shlex.quote(
                    f"write {_quote_dbg(src_exec)} {_quote_dbg(inner_path)}")
                out = self.executor.run(
                    f"debugfs -w -R {write_cmd} {img_q} 2>&1 "
                    f"| grep -vE '^debugfs |^$' || true",
                    timeout=600,
                )
            except CommandError as e:
                raise PipelineError("Write",
                    f"debugfs write failed for {rel}: {e.output}")
            failed = re.search(r"^write: *(.+)$", out, re.M)
            if failed:
                # It leaves an inode of the FULL size with the missing blocks
                # as holes, so the size check below passes, and so does
                # e2fsck: only this line says the file was cut short.
                raise PipelineError("Write",
                    f"{rel} did not fit on the card: debugfs could not write "
                    f"all of it ({failed.group(1).strip()}). Use a smaller "
                    f"file, or put another file back to the original. The "
                    f"build was aborted; the original image is unchanged.")
            if out.strip():
                # debugfs write echoes "Allocated N blocks ..." -- noisy
                # but informative; surface as info-level.
                self._log(f"    {out.strip()}", "info")
        self._progress(total, total, "")

        # debugfs exits 0 even when a write failed or ran out of space, and
        # the `|| true` above (needed for the grep) makes the shell agree --
        # so a dropped or truncated file would otherwise ship inside a
        # "verified" image (e2fsck can't see it: a missing file is a clean
        # filesystem).  Stat every file we just wrote and require its exact
        # source byte size.
        self._log("Verifying written files inside inner ext4...", "info")
        for rel, abs_host in sorted(changed.items()):
            inner_path = f"{inner_root_to_assets_root.rstrip('/')}/{rel}"
            want = os.path.getsize(abs_host)
            stat_cmd = shlex.quote(f"stat {_quote_dbg(inner_path)}")
            out = self.executor.run(
                f"debugfs -R {stat_cmd} {shlex.quote(inner_exec)} 2>&1",
                timeout=60)
            m = re.search(r"\bSize:\s*(\d+)", out)
            got = int(m.group(1)) if m else None
            if got != want:
                # Two different faults share this check, and naming the
                # wrong one sends the user resizing a partition that was
                # never full.  No inode at all + "not found" from debugfs
                # means the path is not in the image: its folder was made
                # above, so debugfs `write` itself refused the file.  A
                # short inode is the real out-of-space signature.
                if got is None and "not found" in out.lower():
                    cause = (f"There is no {inner_path} inside the game "
                             f"filesystem: debugfs did not create it, so "
                             f"the file was never written. This is not "
                             f"the partition running out of space.")
                else:
                    cause = ("debugfs reported success but the file is "
                             "missing or truncated -- often the game "
                             "partition ran out of free space.")
                raise PipelineError("Write",
                    f"{rel} did not land inside the game filesystem "
                    f"(expected {want:,} bytes, "
                    f"got {f'{got:,}' if got is not None else 'NO FILE'}). "
                    f"{cause} The build was aborted; the original "
                    f"image is "
                    f"unchanged.\n\ndebugfs stat output:\n{out.strip()}")
            node = re.search(r"\bInode:\s*(\d+)", out)
            if node and self._written_inodes is not None:
                self._written_inodes.add(int(node.group(1)))
            self._restore_meta(inner_exec, inner_path, want_meta.get(rel),
                               _parse_inode_meta(out))

    def _wanted_meta(self, inner_exec, inner_path, abs_host):
        """(perms, uid, gid) the file at *inner_path* must keep once written.

        debugfs ``write`` builds a brand-new inode and takes its mode off the
        HOST file -- 0664 for anything PAD extracted, since debugfs ``dump``
        ignores the inode's own mode.  An edited ``service.sh`` or ``pin``
        then lands non-executable, init.sh (PID 1) gets EACCES running it,
        exits, and the machine kernel-panics in a boot loop (PAD-886).  So a
        replaced file keeps the mode and owner of the one it replaces; a new
        file takes its folder's owner, and is executable when it is a
        program (an ELF or a ``#!`` script).
        """
        meta = _parse_inode_meta(self._inner_stat(inner_exec, inner_path))
        if meta:
            return meta
        parent = _parse_inode_meta(self._inner_stat(
            inner_exec, posixpath.dirname(inner_path) or "/"))
        uid, gid = parent[1:] if parent else (0, 0)
        return (0o755 if _is_program(abs_host) else 0o644, uid, gid)

    def _restore_meta(self, inner_exec, inner_path, want, got):
        """Set the fields of *want* that *got* (the written inode) lacks, in
        one debugfs run, and refuse the build if the mode still is not
        right: a game program the machine cannot run is a boot loop."""
        if not want:
            return
        perms, uid, gid = want
        # sif wants the full mode word, file-type bits included.
        fields = [(f, v) for f, v, idx in
                  (("mode", f"0{0o100000 | perms:o}", 0),
                   ("uid", str(uid), 1), ("gid", str(gid), 2))
                  if not got or got[idx] != want[idx]]
        if not fields:
            return
        q = _quote_dbg(inner_path)
        script = " ".join(shlex.quote(f"sif {q} {f} {v}") for f, v in fields)
        self.executor.run(
            f"printf '%s\\n' {script} | debugfs -w -f - "
            f"{shlex.quote(inner_exec)} 2>&1", timeout=60)
        out = self._inner_stat(inner_exec, inner_path)
        now = _parse_inode_meta(out)
        if not now or now[0] != perms:
            raise PipelineError("Write",
                f"{inner_path} was written but its permissions could not be "
                f"set back to {perms:04o}, so the machine could not run it. "
                f"The build was aborted; the original image is "
                f"unchanged.\n\ndebugfs stat output:\n{out.strip()}")

    # A real CGC install payload (emmc.img) is 0.7-4 GB; anything under this
    # is an empty/truncated payload the machine can't install.
    _MIN_PLAUSIBLE_EMMC = 256 * 1024 * 1024

    def _final_output_verify(self, expect_clean_journal=False):
        """Run the final payload verify; quarantine the output on refusal.

        The final checks can only refuse the output AFTER the file has been
        fully written, so "The build was aborted; do not flash this image"
        used to leave a complete-looking, flashable .img sitting at the
        output path -- with all the user's mods inside, indistinguishable
        from a good build by eye.  Rename it out of harm's way and say so in
        the error itself.
        """
        try:
            self._verify_output_payload(
                expect_clean_journal=expect_clean_journal)
        except PipelineError as e:
            raise PipelineError(e.phase, e.message + self._quarantine_output())

    def _quarantine_output(self):
        """Rename a rejected output .img to ``*.REJECTED.img``.

        Makes the "do not flash this image" refusal stick: the flash button
        refuses ``.REJECTED`` names (see :class:`FlashImagePipeline`), and the
        name itself warns anyone reaching for Etcher/Rufus.  Returns a note to
        append to the error message ("" when nothing was renamed).
        """
        if os.path.abspath(self.original_img) == os.path.abspath(
                self.output_img):
            # In-place build: never rename the user's source image.
            return ""
        base, ext = os.path.splitext(self.output_img)
        target = f"{base}.REJECTED{ext or '.img'}"
        try:
            os.replace(self.output_img, target)
        except OSError as e:
            self._log(
                f"Could not rename the rejected output ({e}). Do NOT flash "
                f"{os.path.basename(self.output_img)}.", "error")
            return ""
        self._log(
            f"Rejected output renamed to {os.path.basename(target)} so it "
            f"can't be flashed by mistake.", "error")
        return (f"\n\nThe unusable output file was renamed to "
                f"{os.path.basename(target)} so it can't be flashed by "
                f"mistake.")

    def _verify_output_payload(self, expect_clean_journal=False):
        """Read the FINISHED output .img's ``/emmc.img`` back and abort if it's
        empty/truncated -- the last line of defence before the user flashes.

        This runs on BOTH build paths, including the no-op/verbatim-copy path
        that otherwise has no guard at all.  It is what finally catches RTS's
        recurring 0-byte payload: a source .img whose ``emmc.img`` is empty
        (his was 0 bytes, dated 2023) gets copied straight through, and the
        machine then SHELL-ERRORs because ``dcfldd`` has nothing to copy.
        Reads only the inode (cheap, pure-Python ext4 -- no WSL), so it works
        even after the executor staging is gone.

        With ``expect_clean_journal`` (the modified-build path), also read
        P3's superblock and refuse to ship an armed ext4 journal
        (``needs_recovery``): the machine's first mount would replay stale
        factory transactions over this build's debugfs edits and revert the
        payload to a 0-byte inode -- the proven SHELL ERROR mechanism.  The
        no-op path keeps stock bytes (armed journal and all), which is
        exactly what a factory card ships and installs fine.
        """
        from ..stern.ext4 import Ext4Error, Ext4Reader
        layout = getattr(self, "_layout", None)
        if layout is None:
            try:
                layout = _card_layout(self.output_img,
                                      detect_game(self.output_img))
            except PipelineError:
                layout = {"kind": "installer", "part": None}
        if layout["kind"] == "direct":
            return self._verify_output_game_partition(
                layout, expect_clean_journal)
        self._log("Verifying finished payload (output emmc.img)...", "info")
        recover_armed = None
        try:
            data_part = layout["part"] or find_data_partition(self.output_img)
            with open(self.output_img, "rb") as f:
                if expect_clean_journal:
                    f.seek(data_part["start_bytes"] + 1024)
                    sb = f.read(1024)
                    # s_magic @0x38, s_feature_incompat @0x60;
                    # EXT3_FEATURE_INCOMPAT_RECOVER = 0x0004.
                    if sb[0x38:0x3A] == b"\x53\xEF":
                        incompat = struct.unpack("<I", sb[0x60:0x64])[0]
                        recover_armed = bool(incompat & 0x0004)
                r = Ext4Reader(f, data_part["start_bytes"],
                               data_part["size_bytes"])
                ino = 2
                for part in (layout.get("emmc_path")
                             or EMMC_INNER_PATH).strip("/").split("/"):
                    found = None
                    for name, child, _ft in r._iter_dir(r.read_inode(ino)):
                        if name == part:
                            found = child
                            break
                    if found is None:
                        ino = None
                        break
                    ino = found
                size = r.read_inode(ino)["size"] if ino else 0
        except (Ext4Error, OSError, ValueError) as e:
            # Don't false-abort a good build over a read hiccup; the modified
            # path's own guards already covered the re-pack.
            self._log(f"  (payload verify skipped: {e})", "info")
            return
        if recover_armed:
            raise PipelineError("Verify",
                f"The finished installer's data partition still has an "
                f"armed ext4 journal (needs_recovery). At first mount the "
                f"machine would replay stale factory transactions over this "
                f"build's modifications, reverting the payload (SHELL "
                f"ERROR). The build was aborted; do not flash this image.")
        if size < self._MIN_PLAUSIBLE_EMMC:
            raise PipelineError("Verify",
                f"The finished installer holds an empty or truncated emmc.img "
                f"payload ({size:,} bytes; a real one is 0.7 to 4 GB). The machine "
                f"would reject it with a SHELL ERROR -- its copy step has "
                f"nothing to write. This almost always means the ORIGINAL "
                f".img you built from already has an empty payload: run Card "
                f"diagnostics on that exact source file to confirm, then "
                f"re-image it from a known-good installer. The build was "
                f"aborted; nothing was flashed.")
        self._log(
            f"  Output payload OK ({size / 1024 ** 3:.2f} GiB emmc.img).",
            "success")

    def _verify_output_game_partition(self, layout, expect_clean_journal):
        """The finished-output check for a card that boots the game from its
        own partition (PAD-2220): no emmc.img to measure, so read the game
        partition back and make sure it still holds the game, and, on a
        modified build, that its ext4 journal is not armed (the machine would
        replay it over this build's debugfs edits at first mount)."""
        from ..stern.ext4 import Ext4Error, Ext4Reader
        from .formats import _ext4_lookup
        self._log("Verifying finished game partition...", "info")
        part = layout["part"]
        try:
            with open(self.output_img, "rb") as f:
                f.seek(part["start_bytes"] + 1024)
                sb = f.read(1024)
                armed = (sb[0x38:0x3A] == b"\x53\xEF" and bool(
                    struct.unpack("<I", sb[0x60:0x64])[0] & 0x0004))
                r = Ext4Reader(f, part["start_bytes"], part["size_bytes"])
                found = _ext4_lookup(r, layout.get("game_path") or "/")
        except (Ext4Error, OSError, ValueError) as e:
            self._log(f"  (game partition verify skipped: {e})", "info")
            return
        if expect_clean_journal and armed:
            raise PipelineError("Verify",
                "The finished card's game partition still has an armed ext4 "
                "journal (needs_recovery). At first start the machine would "
                "replay it over this build's changes. The build was stopped; "
                "do not flash this image.")
        if not found:
            raise PipelineError("Verify",
                f"The finished card's game partition no longer holds "
                f"{layout.get('game_path')}, so the machine would not start "
                f"the game. The build was stopped; do not flash this image.")
        self._log(
            f"  Output game partition OK "
            f"({part['size_bytes'] / 1024 ** 3:.2f} GiB).", "success")

    def _verify_dumped_emmc(self, emmc_exec):
        """Reject an empty/truncated emmc.img dumped out of the source P3.

        A bad source .img (RTS's Pulp Fiction card carried a 0-byte emmc.img)
        makes the dump empty; building on it ships a payload the machine's
        installer can't copy ("SHELL ERROR"), and the staged-vs-repacked guard
        downstream compares 0 == 0 and misses it.  Catch it at the source.
        """
        self._check_emmc_size(int(self.executor.run(
            _size_cmd(emmc_exec), timeout=10).strip() or "0"))

    def _check_emmc_size(self, size):
        if size < self._MIN_PLAUSIBLE_EMMC:
            raise PipelineError("Stage partitions",
                f"The source installer image holds an empty or truncated "
                f"emmc.img payload ({size:,} bytes; a real payload is "
                f"0.7 to 4 GB). Building from it would produce a card the machine "
                f"rejects with a SHELL ERROR (nothing to copy). The build was "
                f"aborted; the original image is unchanged.\n\nThis almost "
                f"always means the ORIGINAL .img you selected is itself bad — "
                f"re-check or re-image your source installer, then rebuild.")

    def _verify_repacked_emmc(self, p3_exec, emmc_exec,
                              emmc_path=EMMC_INNER_PATH):
        """Check that *emmc_path* inside the re-packed P3 exists and matches
        the staged emmc.img byte-for-byte in size.

        The on-machine installer (pinstall) has no checksum of its payload --
        it just forks ``dcfldd if=/data/emmc.img of=/dev/mmcblk1`` and shows
        "SHELL ERROR" if that exits nonzero.  A missing emmc.img fails the
        install instantly; a short one silently bricks the eMMC contents.
        Neither is visible to ``e2fsck`` (both leave a consistent filesystem),
        so compare the inode size debugfs reports against the staged source.
        """
        self._log("Verifying the re-packed emmc.img...", "info")
        want = int(self.executor.run(
            _size_cmd(emmc_exec), timeout=10).strip())
        out = self.executor.run(
            f"debugfs -R 'stat {emmc_path}' {shlex.quote(p3_exec)} "
            f"2>&1", timeout=60)
        m = re.search(r"\bSize:\s*(\d+)", out)
        got = int(m.group(1)) if m else None
        if got != want:
            raise PipelineError("Write",
                f"The re-packed installer data partition holds a bad "
                f"emmc.img (expected {want:,} bytes, "
                f"got {f'{got:,}' if got is not None else 'NO FILE'}) -- "
                f"on the machine this fails the install with a SHELL ERROR "
                f"or a corrupt eMMC. The build was aborted; the original "
                f"image is unchanged.\n\ndebugfs stat output:\n{out.strip()}")

    def _replay_stale_journal(self, image_exec, label):
        """Replay a stale ext4 journal and tidy the source BEFORE debugfs edits.

        CGC masters their installer partitions by yanking the card without a
        clean unmount, so stock images ship with ``needs_recovery`` set and
        the factory's final transactions still pending in the journal.  On a
        stock card that replay is a harmless no-op (the on-disk state already
        matches), which is why factory installs work.  But debugfs bypasses
        the journal entirely: if we modify the filesystem and ship the stale
        journal armed, the machine's kernel replays the FACTORY transactions
        over OUR metadata at first mount -- on Pulp Fiction that reverts
        /emmc.img to a deleted 0-byte factory placeholder inode and the
        install dies with a SHELL ERROR (proven on two real machines; both
        failed cards showed the identical reverted inode, 0 bytes / 2023-06-28).
        Neither ``e2fsck -fn`` (which skips journal recovery) nor our
        pure-Python ext4 reader (which ignores journals) can see this armed
        state, so it must be defused here, not detected later.

        The same unclean unmount can also leave the source with a kernel
        orphan list (a file deleted while still open; ``First orphan inode``
        in the superblock) and no armed journal.  The kernel would tidy that
        at mount, but ``e2fsck -fn`` reports it as errors (exit 4), so the
        strict check after our edits failed on damage that was in the source
        all along (PAD-874).  Check the source read-only first and let
        ``e2fsck -fy`` tidy anything it finds BEFORE debugfs edits it, so
        the post-edit check only ever sees what our edits did.
        """
        out = self.executor.run(
            f"dumpe2fs -h {shlex.quote(image_exec)} 2>&1", timeout=60)
        if "needs_recovery" in out:
            self._log(
                f"  {label}: factory journal left armed (needs_recovery) -- "
                f"replaying it now so the machine can't replay it over the "
                f"modifications.", "info")
        else:
            # Not while armed: -fn skips journal recovery, so an armed fs
            # reads as inconsistent until the replay below.
            if self._fsck_readonly_rc(image_exec)[0] == 0:
                return
            orphans = ("orphan list left by an unclean unmount"
                       if "First orphan inode" in out
                       else "inconsistencies")
            self._log(
                f"  {label}: the source filesystem has {orphans} -- "
                f"tidying it with e2fsck before writing the modifications.",
                "info")
        rc, body = run_code(
            self.executor, f"e2fsck -fy {shlex.quote(image_exec)} 2>&1", 900)
        # 0 = clean after replay (stock images), 1 = e2fsck corrected
        # something.  Anything else means the source fs is genuinely damaged.
        if rc not in (0, 1):
            raise PipelineError("Stage partitions",
                f"Repairing the {label} before editing failed (e2fsck exit "
                f"{rc}) -- the source image's filesystem is damaged and can't "
                f"be built on. If this source .img was produced by an older "
                f"version of this app, rebuild from a factory installer "
                f"image.\n\ne2fsck output:\n{body}")
        if rc == 1:
            # A line for every inode it looked at says nothing more than a few do.
            lines = body.splitlines()
            if len(lines) > 12:
                body = "\n".join(lines[:6] + [f"... {len(lines) - 12} more lines ..."] + lines[-6:])
            self._log(
                f"  {label}: e2fsck corrected inconsistencies before the "
                f"edits (an unclean unmount, or a source .img built by an older app "
                f"version). Downstream payload checks will confirm the "
                f"result.\n{body}", "info")
        check = self.executor.run(
            f"dumpe2fs -h {shlex.quote(image_exec)} 2>&1", timeout=60)
        if "needs_recovery" in check:
            raise PipelineError("Stage partitions",
                f"The {label}'s journal is still marked needs_recovery after "
                f"replay -- refusing to build an image the machine would "
                f"corrupt at first mount.")
        rc, body = self._fsck_readonly_rc(image_exec)
        if rc != 0:
            raise PipelineError("Stage partitions",
                f"The source image's {label} still fails its filesystem "
                f"check after e2fsck repaired it (exit {rc}) -- it is too "
                f"damaged to build on. Rebuild from a factory installer "
                f"image.\n\ne2fsck output:\n{body}")

    def _fsck_readonly_rc(self, image_exec):
        """``e2fsck -fn`` an image; return (exit code, output)."""
        return run_code(
            self.executor, f"e2fsck -fn {shlex.quote(image_exec)} 2>&1", 900)

    def _verify_partition_fs(self, image_exec, label):
        """Read-only e2fsck of a re-packed ext4 partition image; abort on any
        inconsistency.

        The nested debugfs re-pack exits 0 even when it leaves the filesystem
        short or damaged, so without this check a corrupt build ships silently
        and only surfaces as a frozen machine.  ``e2fsck -fn`` makes no changes
        and returns 0 only for a clean filesystem; any other code (short image,
        bad superblock, unresolved inconsistency) means the image must not be
        flashed.
        """
        self._log(f"Verifying {label} filesystem...", "info")
        rc, body = self._fsck_readonly_rc(image_exec)
        if rc != 0:
            raise PipelineError("Write",
                f"The re-packed {label} failed its filesystem check — the "
                f"rebuilt installer would freeze the machine at power-up "
                f"(a corrupt ext4 the on-machine kernel can't mount). The "
                f"build was aborted; the original image is unchanged.\n\n"
                f"e2fsck output:\n{body}")
        # e2fsck -fn deliberately SKIPS journal recovery, so it returns 0 even
        # when the journal is still armed with stale factory transactions the
        # machine would replay over this build's edits.  The replay step
        # upstream should have retired it; fail loudly if any path forgot.
        feats = self.executor.run(
            f"dumpe2fs -h {shlex.quote(image_exec)} 2>&1", timeout=60)
        if "needs_recovery" in feats:
            raise PipelineError("Write",
                f"The re-packed {label} still has an armed ext4 journal "
                f"(needs_recovery). The machine would replay stale factory "
                f"transactions over the modifications at first mount and the "
                f"install would fail with a SHELL ERROR. The build was "
                f"aborted; the original image is unchanged.")


# ---------------------------------------------------------------------------
# Flash-image pipeline
# ---------------------------------------------------------------------------

def _open_game(f, layout):
    """``(reader, inode)`` of the game folder on the open card *f*, read in
    place: no copy of the card is made and no Linux tool runs (PAD-2504)."""
    from ..stern.ext4 import Ext4Error
    from .formats import _ext4_lookup, game_partition_of
    part = layout["part"]
    if not f.size:
        raise PipelineError("Detect", "The card's size couldn't be read. Try "
                            "another reader.")
    src = ME.whole(f, f.size).part(part["start_bytes"], part["size_bytes"])
    try:
        if layout["kind"] != "direct":
            outer = ME.Ext4Reader(src, 0, src.size)
            ino = _ext4_lookup(outer, layout.get("emmc_path")
                               or EMMC_INNER_PATH)
            if not ino:
                raise ValueError("its installer has no emmc.img")
            node = outer.read_inode(ino)
            if any(u for *_r, u in outer._runs_flagged(node)):
                raise ValueError("part of its emmc.img was never written")
            pieces = []
            for at, off, n in outer.mapped_ranges(node):
                for disk, length in src.pieces(off, n):
                    pieces.append((at, disk, length))
                    at += length
            emmc = ME.MappedFile(f, pieces, node["size"], holes=True)
            game = game_partition_of(emmc.read_at(0, 512))
            src = emmc.part(game["start_bytes"], game["size_bytes"])
        reader = ME.Ext4Reader(src, 0, src.size)
        for root in ([layout["root"]] if layout.get("root")
                     else asset_subtrees(layout["info"])):
            if _ext4_lookup(reader, f"{root}/{layout['info']['data_dir']}"):
                return reader, _ext4_lookup(reader, root)
    except (Ext4Error, ME.Unsupported, ValueError, KeyError, TypeError,
            struct.error) as e:
        raise PipelineError("Detect", f"This card can't be read in place: "
                            f"{e}. Press Save card as image... and use the "
                            f"saved file instead.")
    raise PipelineError("Detect", f"This card has no "
                        f"{layout['info']['display']} game folder. It may be "
                        f"damaged.")


def _card_game(device_path):
    """The game key of the card in the reader, or a plain refusal."""
    if not is_device_path(device_path):
        raise PipelineError("Detect", "Pick the card in the reader, not a "
                            "file.")
    try:
        key = detect_game(device_path)
    except OSError as e:
        raise PipelineError("Detect", f"The card couldn't be read: {e}\n\n"
                            f"Check that it is pushed in, then press Refresh "
                            f"and pick it again.")
    if key is None:
        raise PipelineError("Detect",
            "No Chicago Gaming game found on this card.\n\n"
            "PAD reads Medieval Madness, Attack From Mars, Monster Bash, "
            "Pulp Fiction and Cactus Canyon. Check that you picked the right "
            "drive.")
    return key


class DirectExtractPipeline(ExtractPipeline):
    """PAD-2504: Extract from the card in the reader.  The card is only read,
    and only the game's own folder of it (some 300 to 600 MB)."""

    PLAN_KIND = "cgc-sd-extract"
    PLAN_PHASES = (
        ("Checking the card", 2),
        ("Finding the game", 10),
        ("Copying the files", 120),
        ("Decoding the game data", 120),
        ("Taking checksums", 15),
    )

    def __init__(self, device_path, output_dir,
                 log_cb, phase_cb, progress_cb, done_cb,
                 partition_override=None, decode_dmd=False, **_kwargs):
        super().__init__(device_path, output_dir, log_cb, phase_cb,
                         progress_cb, done_cb, decode_dmd=decode_dmd)

    def _run(self):
        self._set_phase(0)
        self._log("Detecting the game on the card...", "info")
        game_key = _card_game(self.img_path)
        info = GAME_DB[game_key]
        self._log(f"Game detected: {info['display']}", "success")
        self._check_cancel()
        os.makedirs(self.output_dir, exist_ok=True)
        self.feed.begin()
        layout = dict(_card_layout(self.img_path, game_key), info=info)
        self._set_phase(1)
        self._log("Finding the game's files on the card...", "info")
        with open_card(self.img_path) as f:
            reader, root = _open_game(f, layout)
            entries = list(reader.iter_tree(root))
            files = [(rel, node) for rel, kind, _i, node in entries
                     if kind == "file"]
            total = sum(node["size"] for _r, node in files)
            self._log(f"  {len(files)} file(s), {total / 1024 ** 2:.0f} MB.",
                      "info")
            self._set_phase(2)
            self._log("Copying the game's files off the card...", "info")
            self._copy_files(reader, entries, files, total,
                             # as the image Extract: with sounds still to be
                             # decoded, the tabs open once those are there
                             NO_FEED if self.decode_dmd or game_key in
                             ("pulp_fiction", "cactus_canyon") else self.feed)
        self._check_cancel()
        self._finish(info, game_key, layout["kind"] == "direct")

    def _copy_files(self, reader, entries, files, total, feed):
        for rel, kind, _ino, _node in entries:
            if kind == "dir":
                os.makedirs(os.path.join(self.output_dir, *rel.split("/")),
                            exist_ok=True)
        def host(rel):
            return rel.replace("/", os.sep)
        feed.plan((host(rel), node["size"]) for rel, node in files)
        done = 0
        for rel, node in feed.in_order(files, rel=lambda e: host(e[0])):
            self._check_cancel()
            dst = os.path.join(self.output_dir, *rel.split("/"))
            if os.path.exists(dst):
                self._log(f"  Skipping (exists in output): {rel}", "info")
                feed.landed(host(rel))
            else:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                part = dst + ".pad-part"    # a stopped copy is no game file
                try:
                    reader.extract_file(node, part)
                    if os.path.getsize(part) != node["size"]:
                        raise PipelineError("Extract",
                            f"{rel} did not come off the card whole. Try the "
                            f"card in another reader.")
                    os.replace(part, dst)
                finally:
                    if os.path.exists(part):
                        os.remove(part)
                feed.landed(host(rel), final=True)
            done += node["size"]
            self._progress(done, max(total, 1), rel)


#: files the machine itself writes in the game's folder: a card that has been
#: in a machine keeps its own unless the project changed them
_MACHINE_FILES = {"fram.bin", "sam_fram.bin", "samadj.bin",
                  "host_clock_offset.bin", "test_clock.txt", "pad_settings.cfg"}
#: the programs a card's game version is told by
_GAME_PROGRAMS = ("emumm", "pin")
_BUILD_INSTEAD = ("Choose Build card image on the Write tab, then Flash the "
                  "image to the card.")


class DirectWritePipeline(WritePipeline):
    """PAD-2504: put the project on the card in the reader.

    The same work as a build, on the same stand-ins, but the changed bytes go
    onto the card itself and are read back.  The card's own game files are
    compared with the project first, so what an earlier Write put there and
    the project has since dropped goes back to the game's own, and what is
    right already is not written again.  Everything is worked out and checked
    before the first byte is written; from there Cancel waits for the end."""

    PLAN_KIND = "cgc-sd-write"
    PLAN_PHASES = (
        ("Checking the card", 2),
        ("Opening the game", 30),
        ("Putting your files in", 30),
        ("Writing the card", 60),
        ("Checking the card reads back right", 30),
    )

    _EMMC_HOLES = True

    def __init__(self, device_path, assets_dir,
                 log_cb, phase_cb, progress_cb, done_cb,
                 partition_override=None, **_kwargs):
        super().__init__(device_path, assets_dir, None, log_cb, phase_cb,
                         progress_cb, done_cb, update=False)
        self.carry = None

    def _say_no_changes(self):
        self._log("  No modified files found in the project.", "info")

    def _run(self):
        try:
            super()._run()
        except PipelineError as e:
            raise PipelineError(e.phase, re.sub(
                r"\b(the|The) original image is unchanged",
                r"\1 card is unchanged", e.message)) from e

    def _run_build(self):
        device = self.original_img
        why = system_disk_refusal(device)
        if why:
            raise PipelineError("Detect", why)
        _card_game(device)
        info, game_key, changed, mod_plan = self._collect()
        if self._remote:
            raise PipelineError("Write",
                "The network settings can't be put on a card directly. "
                "Nothing was written; the card is unchanged.\n\n"
                + _BUILD_INSTEAD)
        if RA.modes_wanted(game_key, changed):
            raise PipelineError("Write",
                "Pulp Fiction's custom modes can't be put on a card directly. "
                "Nothing was written; the card is unchanged.\n\n"
                + _BUILD_INSTEAD)
        with open_card(device) as f:
            size, first = f.size, f.read(512)
            self._match_card(f, info, game_key, changed, mod_plan)
            if not changed:
                self._log("The card already matches the project.", "success")
                self._done(True, f"This {info['display']} card already "
                                 f"matches your project. Nothing was written.")
                return
            executor = self.executor
            work, drop_work = self._edit_folder(changed)
            try:
                try:
                    delta = self._plan_delta(f, size, work, info, game_key,
                                             changed, mod_plan)
                except ME.Unsupported as e:
                    raise PipelineError("Write",
                        f"This card can't be changed in place: {e}. Nothing "
                        f"was written; the card is unchanged.\n\n"
                        + _BUILD_INSTEAD)
                finally:
                    self.executor = executor
                    self._card_reader = None
                self._check_cancel()
                f.close()
                self._put_on_card(delta, size, first)
            finally:
                drop_work()
        self._log("Done.", "success")
        self._done(True,
            f"{info['display']}: {len(changed)} file(s) written to the card "
            f"and read back.\n\n" + (
                "Put the card in the machine with the power off, then switch "
                "it on." if self._layout["kind"] == "direct" else
                "Put the card in the machine with the power off, switch it "
                "on, and follow the installer on the screen."))

    def _match_card(self, f, info, game_key, changed, mod_plan):
        """Make *changed* what this card needs to match the project."""
        self._log("Comparing the card with the project...", "info")
        reader, root = _open_game(f, dict(self._layout, info=info))
        on_card = {rel: node for rel, kind, _i, node in reader.iter_tree(root)
                   if kind == "file"}
        baseline = {rel.replace("\\", "/"): md5 for rel, md5 in
                    read_checksums(self.assets_dir).items()}
        if not any(rel.startswith(info["data_dir"] + "/") for rel in baseline):
            raise PipelineError("Detect",
                f"This card holds {info['display']}, and the project is of "
                f"another game. Nothing was written.")
        hashes = _Hashes(self.assets_dir)
        total = sum(node["size"] for rel, node in on_card.items()
                    if rel in baseline or rel in changed)
        done, back, same = 0, [], []
        seen_program = False
        for rel, node in sorted(on_card.items()):
            if rel not in baseline and rel not in changed:
                continue
            self._check_cancel()
            digest = hashlib.md5()
            for _at, data in reader.read_file_chunks(node):
                digest.update(data)
                done += len(data)
                self._progress(done, max(total, 1), rel)
            has = digest.hexdigest()
            stock = baseline.get(rel)
            if rel in mod_plan:
                continue                    # not compiled yet: always written
            mine = changed.get(rel)
            wanted = (stock if mine is None else hashes(mine)
                      if mine.startswith(self.assets_dir) else md5_file(mine))
            if rel in _GAME_PROGRAMS and stock:
                seen_program = True
                if has not in (stock, wanted) and not self._is_ours(
                        reader, node, rel, mine):
                    raise PipelineError("Detect",
                        f"This card holds a different version of "
                        f"{info['display']} than the project. Nothing was "
                        f"written.\n\nExtract this card to a new project, or: "
                        + _BUILD_INSTEAD)
            if has == wanted:
                if mine is not None:
                    same.append(rel)
                    del changed[rel]
                continue
            if mine is not None:
                continue
            own = os.path.join(self.assets_dir, *rel.split("/"))
            if not os.path.isfile(own):
                own = _find_renamed_sibling(self.assets_dir, rel)
            name = rel.rsplit("/", 1)[-1]
            if name in _MACHINE_FILES or not own:
                continue
            if (rel.startswith(info["data_dir"] + "/")
                    or rel in _GAME_PROGRAMS or _is_program(own)):
                back.append(rel)
                changed[rel] = own
        if not seen_program:
            raise PipelineError("Detect",
                "PAD can't tell whether this card holds the project's version "
                "of the game. Nothing was written.\n\n" + _BUILD_INSTEAD)
        if same:
            self._log(f"  {len(same)} changed file(s) are on the card "
                      f"already.", "info")
        if back:
            self._log(f"  {len(back)} file(s) from an earlier Write go back "
                      f"to the project's copy:", "info")
            for rel in back[:25]:
                self._log(f"    {rel}", "info")

    def _is_ours(self, reader, node, rel, mine):
        """Whether the card's program is the project's with only the settings
        or text in it changed: those are written in place, a few KB at most.
        ``emumm`` never carries any."""
        if rel != "pin":
            return False
        own = mine or os.path.join(self.assets_dir, rel)
        if not os.path.isfile(own) or os.path.getsize(own) != node["size"]:
            return False
        other = 0
        with open(own, "rb") as f:
            for at, data in reader.read_file_chunks(node):
                f.seek(at)
                ref = f.read(len(data))
                if ref != data:
                    other += sum(a != b for a, b in zip(ref, data))
        return other <= node["size"] // 50

    def _put_on_card(self, delta, size, first):
        """Phases 3 and 4: the changed bytes onto the card, and a check."""
        device, mb = self.original_img, 1024 * 1024
        def moved(what):
            return lambda d, t: self._progress(
                d, max(t, 1), f"{what} {d / mb:.0f} of {t / mb:.0f} MB")
        self._set_phase(3)
        self._log(f"Writing {delta.size / mb:.1f} MB of changes to the card. "
                  f"Leave it in the reader.", "info")
        started = False
        try:
            with _disk_offline_for_write(device, self._log), \
                    _locked_volumes(device, self._log):
                with RawDeviceFile(device, writable=True) as card:
                    if card.size != size or card.read(512) != first:
                        raise PipelineError("Write",
                            "The card in the reader was swapped. Nothing was "
                            "written.")
                    started = True
                    delta.put_on(card, moved("Written"))
                self._set_phase(4)
                self._log("Reading the changes back...", "info")
                with RawDeviceFile(device) as card:
                    wrong = delta.wrong_on(card, moved("Checked"))
        except (OSError, ValueError) as e:
            if not started:
                raise PipelineError("Write", f"The card couldn't be opened "
                                    f"for writing: {e}\n\nNothing was "
                                    f"written.")
            raise PipelineError("Write",
                f"The card stopped taking the changes: {e}\n\nIt holds only "
                f"part of them and may not start. {_BUILD_INSTEAD}")
        if wrong:
            raise PipelineError("Verify",
                f"{len(wrong)} place(s) on the card don't read back as "
                f"written, so it may not start. The card may be worn out: use "
                f"another one. {_BUILD_INSTEAD}")
        self._log("Every change reads back right.", "success")


class FlashImagePipeline(BasePipeline):
    """Flash a built CGC installer ``.img`` straight onto a card / USB drive.

    A dd-style raw block copy (via :func:`core.rawdevice.flash_image_to_device`)
    so users don't need Etcher / Rufus -- the same whole-image write, with a
    built-in "does it fit?" guard, run through the normal status area.  This is
    NOT the nested-ext4 Write above: it writes the *whole* image verbatim, so it
    works for any image the user built or backed up.  The GUI gates it on
    Administrator/root and confirms the destructive write before reaching here."""

    def __init__(self, image_path, device_path,
                 log_cb, phase_cb, progress_cb, done_cb, verify=True,
                 full_check=False):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.image_path = image_path
        self.device_path = device_path
        #: False = the dialog's "Skip verify" was ticked: no read-back
        self.verify = bool(verify)
        #: "Check the whole card" (PAD-2457): read all of it back, not only
        #: what was written
        self.full_check = bool(full_check) and self.verify

    def _run(self):
        self._set_phase(0)  # Check card
        if not is_device_path(self.device_path):
            raise PipelineError(
                "Check card",
                "Flashing needs a physical drive (e.g. \\\\.\\PHYSICALDRIVE2), "
                "not a file path (got %r). Pick the card from the dropdown."
                % self.device_path)
        if not self.image_path or not os.path.isfile(self.image_path):
            raise PipelineError(
                "Check card", "Image file not found: %r" % self.image_path)
        if ".REJECTED" in os.path.basename(self.image_path).upper():
            # A Write that aborts after its output was already written
            # renames the unusable file to *.REJECTED.img (see
            # WritePipeline._quarantine_output).  Such an image looks
            # complete and carries the user's mods, but the build refused it
            # for a reason -- on the machine it fails with a SHELL ERROR or
            # worse.
            raise PipelineError(
                "Check card",
                "This image was refused by its build and renamed to "
                "*.REJECTED.img -- the Write step aborted AFTER writing it "
                "(see that build's error message for why). Flashing it "
                "would produce a card that fails on the machine. Re-run "
                "Write to produce a good image, and flash that instead.")
        self._check_cancel()

        self._set_phase(1)  # Write image
        if not self.verify:
            self._log(SKIP_VERIFY_LOG, "warning")
        try:
            written = flash_image_with_privileges(
                self.image_path, self.device_path,
                log=self._log, progress=self._progress,
                cancel=lambda: self._cancelled, verify=self.verify,
                on_verify_start=lambda: self._set_phase(2),  # Verify card
                **({"full_check": True} if self.full_check else {}),
                **card_kw(self._card_cb))
        except FlashCancelled:
            self._log("Flash canceled -- the card is incomplete and must be "
                      "re-flashed before use.", "error")
            self._check_cancel()   # raises PipelineError("Cancelled", ...)
            return
        except FlashError as e:
            raise PipelineError("Write image", str(e))
        self._check_cancel()

        self._set_phase(3)  # Flush
        self._done(True, "Flashed %s onto the card (%s)."
                   % (format_size(written), self.device_path))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _part_name(layout):
    """The log's short name for a layout's partition: ``P3``, or ``P2`` on a
    card with a single Linux partition."""
    return f"P{(layout.get('part') or {}).get('index', 3)}"


def _game_root(executor, inner_exec, info, phase):
    """The folder a game partition staged at *inner_exec* keeps the game in.
    A title whose builds all use one folder has nothing to look up."""
    subs = asset_subtrees(info)
    if len(subs) < 2:
        return subs[0]
    for sub in subs:
        cmd = shlex.quote(f"stat {_quote_dbg(sub + '/' + info['data_dir'])}")
        out = executor.run(f"debugfs -R {cmd} {shlex.quote(inner_exec)} 2>&1",
                           timeout=60)
        if re.search(r"\bInode:\s*\d+", out or ""):
            return sub
    raise PipelineError(phase,
        f"The card's game partition has no {info['display']} game folder "
        f"({' or '.join(subs)}). The image may be damaged or be another "
        f"kind of card.")


def _card_layout(img_path, game_key):
    """:func:`formats.find_card_layout` for the pipelines (PAD-2220).

    A layout the probe could not read falls back to the old rule, the
    highest-LBA Linux partition as CGC's installer data partition. A direct
    card also carries ``game_path``, the game folder its partition must hold.
    A card that is neither kind stops with the probe's plain message."""
    try:
        layout = find_card_layout(img_path, game_key)
    except ValueError as e:
        raise PipelineError("Detect", str(e))
    if layout["kind"] == "unknown":
        return {"kind": "installer", "part": find_data_partition(img_path),
                "emmc_path": EMMC_INNER_PATH}
    if layout["kind"] == "direct":
        info = GAME_DB.get(game_key) or {}
        layout["game_path"] = (f"{layout['root']}/"
                               f"{info.get('data_dir', '')}").rstrip("/")
    return layout


def _parse_mbr_for_linux(hex_str):
    """Parse a 64-byte MBR partition table (hex-encoded) and return the
    first Linux (0x83) entry as a dict matching :func:`read_mbr_partitions`.
    """
    raw = bytes.fromhex(hex_str.replace("\n", "").replace(" ", ""))
    import struct
    for i in range(4):
        entry = raw[i * 16:(i + 1) * 16]
        boot, _, _, _, ptype, _, _, _, start_lba, sectors = struct.unpack(
            "<BBBBBBBBII", entry)
        if ptype == 0x83 and sectors > 0:
            return {
                "index": i + 1,
                "boot": boot == 0x80,
                "type": ptype,
                "start_lba": start_lba,
                "sectors": sectors,
                "start_bytes": start_lba * 512,
                "size_bytes": sectors * 512,
            }
    raise ValueError("No Linux (0x83) partition in MBR table")


def _diff_assets(assets_dir, baseline, log=None):
    """Return ``(changed, missing)``.

    ``changed`` maps **the inner-ext4 relative path** (as it appears in
    the baseline ``.checksums.md5``) to the absolute on-disk path that
    should be written there.  ``missing`` is the list of baseline paths
    we still can't account for after rename detection.

    Rename detection (Option A from the design):
      A baseline file at ``foo/bar.wav`` that's missing on disk gets a
      second-chance lookup for siblings matching ``foo/bar - *.wav`` --
      the convention emitted by ``TranscribePipeline`` when its
      rename-after step runs ("Joust Champion!" -> "S0216_C6 - Joust
      Champion!.wav").  A unique match is treated as a stand-in for
      the original:
        * If its bytes still match the baseline md5, it's unchanged --
          skip it (don't write anything).
        * If the md5 differs, the user has edited the renamed file --
          write the new bytes back to the **original** inner-ext4 path
          so the game engine (which looks up samples by the original
          name) actually picks up the change.

    The rename-aware lookup applies whether the rename happened via
    the chained transcribe step or by hand in Explorer, so users who
    prefer to rename outside our tool aren't penalized.
    """
    # CGC pre-step (Pulp Fiction): if the user edited any WAV inside
    # a `<bnk>/` decoded subdir, rebuild the parent `.bnk` so the
    # baseline-md5 diff below picks up the .bnk as changed.  WAVs
    # under those subdirs are derived assets -- they never go to the
    # eMMC, so we also gather their rel-paths into ``jps_subdir_files``
    # for filtering further down.
    hashes = _Hashes(assets_dir)
    jps_subdir_files = _repack_modified_jps_bnks(assets_dir, baseline, log=log,
                                                 md5_of=hashes)
    # CGC Cactus Canyon pre-step: re-encode any edited decoded assets
    # (dcs_audio/ streams, new_audio/ WAVs, display_art/ PNGs) back into their
    # source eMMC blobs (s*.rom / usb.so / cgc.so) in place, so the baseline
    # md5 diff below picks the blobs up as changed.  No-op when those dirs
    # aren't present (other CGC titles / non-CC extracts).
    _repack_modified_cc_assets(assets_dir, log=log)

    changed = {}
    missing = []
    consumed_on_disk = set()  # rel paths already accounted for by baseline
    for rel, orig_md5 in baseline.items():
        rel_norm = rel.replace("\\", "/")
        # the display pictures are in the game's ROM by now (wpc_pictures)
        if rel_norm.startswith(_PICTURES_DIR + "/"):
            continue
        # Skip baseline entries that live under a `<bnk>/` decoded
        # subdir -- their .bnk parent now reflects any edits.
        if rel_norm in jps_subdir_files:
            consumed_on_disk.add(rel_norm)
            continue
        # Same for anything under the app's own project folders: today's
        # baselines never list them, but an extract from before
        # ``NON_ASSET_DIRS`` existed (v0.43 and older) can -- and a stale
        # `build/<title>.img` entry would hand debugfs a multi-GB image to
        # post into the game partition.
        if rel_norm.split("/", 1)[0] in NON_ASSET_DIRS:
            consumed_on_disk.add(rel_norm)
            continue
        abs_path = os.path.join(assets_dir, rel)
        if os.path.isfile(abs_path):
            consumed_on_disk.add(rel_norm)
            if hashes(abs_path) != orig_md5:
                changed[rel_norm] = abs_path
            continue
        # Original path is gone -- look for a renamed sibling.  But never
        # via a bank-decode subdir: a stale baseline that still holds the
        # pre-rename key ("data/pfmusic/pfmusic_sound_000.wav") would
        # resolve to the renamed WAV and ship it as a standalone asset --
        # a path that doesn't even exist inside the inner ext4 (the .bnk
        # parent carries the edit; the repack already consumed it).
        rel_dir = rel_norm.rsplit("/", 1)[0] + "/" if "/" in rel_norm else ""
        if rel_dir and any(f.startswith(rel_dir) for f in jps_subdir_files):
            consumed_on_disk.add(rel_norm)
            continue
        renamed_abs = _find_renamed_sibling(assets_dir, rel)
        if renamed_abs is None:
            missing.append(rel)
            continue
        renamed_rel = os.path.relpath(
            renamed_abs, assets_dir).replace("\\", "/")
        consumed_on_disk.add(renamed_rel)
        if hashes(renamed_abs) != orig_md5:
            # Edited rename -- write the new bytes to the ORIGINAL
            # inner path so emumm finds them.
            changed[rel_norm] = renamed_abs
        # else: untouched rename, nothing to do for Write.
    # Capture brand-new files too (everything not claimed above).
    # callouts.csv + JPS decoded subdirs (sound_*.wav, manifest.json)
    # are plugin metadata -- the game engine doesn't read them, so don't
    # waste eMMC space shipping them back.  The dmd/ subtree is also
    # plugin-derived (decoded from the WPC ROM by the Extract step) and
    # doesn't correspond to anything inside the inner ext4 -- skip it
    # at the top of os.walk so we don't even hash the thousand+ PNGs.
    #
    # ``.orig/`` is the Replace-tabs' pristine-original snapshot store
    # (core.staged_originals) -- internal revert state, never game data.  It's
    # a dotfolder, but we only skip dot-*files* below (``fn.startswith(".")``),
    # so the dot-*directory* has to be pruned here or its snapshots get written
    # into the eMMC (and a snapshot of an apostrophe-named callout crashes the
    # debugfs write).
    #
    # ``NON_ASSET_DIRS`` (build/, .hydrate/, card_files/, logs/) are the
    # folders the app writes INSIDE the project folder -- our state, never the
    # card's.  ``generate_checksums`` already keeps them out of the baseline,
    # which is exactly what made them land here: unbaselined means "brand-new
    # asset" to the sweep below.  ``logs/project.log`` (the per-project session
    # log, written from the moment the folder is opened) then went to debugfs
    # as a game file -- and since debugfs `write` cannot create the missing
    # parent directory, the file never landed and the post-write verify aborted
    # the whole build ("logs/project.log did not land inside the game
    # filesystem ... expected 13,324 bytes, got NO FILE" -- RTS, v0.152.0 on a
    # project first extracted under v0.43).  build/ is the same trap with worse
    # odds: it is where Write puts its own output, so a second build would post
    # a multi-GB installer image into the game partition.
    # ``pad_mods/`` holds C the Write compiles for the machine (PAD-877): its
    # sources never ship, the libraries built from them do.  ``modes/`` holds
    # the project's video modes (PAD-1676): built into pad_mods/, never shipped.
    _skip_top = (set(_DERIVED_SUBDIRS) | {ORIG_DIR, _PICTURES_DIR}
                 | set(NON_ASSET_DIRS)
                 | {M.MODS_DIR, VM.MODES_DIR})
    # PAD-2159: the Text tab's text/strings.tsv is the app's, not the game's
    # (unless the game ships a text/ folder of its own)
    from ...core.text_manifest import RELDIR as _TEXT_DIR
    if not any(r.replace("\\", "/").startswith(_TEXT_DIR + "/")
               for r in baseline):
        _skip_top.add(_TEXT_DIR)
    # Directories the inner ext4 is known to have -- every directory the
    # baseline lists a file in, plus the assets root.  A new file anywhere
    # else ships too (a mod's own ``custom_modes/mod.c`` or ``lib/custom.so``,
    # PAD-876): WritePipeline._make_inner_dirs creates its folders inside the
    # image first.  Name those files in the log, since no on-screen list
    # shows an unbaselined folder.
    baseline_dirs = {""}
    for rel in baseline:
        rel_norm = rel.replace("\\", "/")
        baseline_dirs.add(rel_norm.rsplit("/", 1)[0] if "/" in rel_norm else "")
    new_dirs = []
    for dirpath, dirnames, filenames in os.walk(assets_dir):
        if os.path.relpath(dirpath, assets_dir).replace("\\", "/") == ".":
            dirnames[:] = [d for d in dirnames if d not in _skip_top]
        # A whole extract dropped inside this one (Extract Both, PAD-211) is
        # another card's files, never new assets of this one.
        dirnames[:] = [d for d in dirnames
                       if not is_other_extract(os.path.join(dirpath, d))]
        for fn in filenames:
            if (fn == CHECKSUMS_FILE
                    or fn in TRACKING_SIDECARS
                    or fn == CALLOUTS_CSV
                    or fn.startswith(".")
                    # repack scratch (ours); a leftover from an interrupted
                    # build must never ship as a "new" 233 MB asset.
                    or fn.endswith(".repack_tmp")):
                continue
            abs_path = os.path.join(dirpath, fn)
            rel = os.path.relpath(abs_path, assets_dir).replace("\\", "/")
            if rel in jps_subdir_files:
                continue
            if rel not in consumed_on_disk:
                parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
                if parent not in baseline_dirs:
                    new_dirs.append(rel)
                changed[rel] = abs_path
    if new_dirs and log:
        log(f"  {len(new_dirs)} new file(s) in a folder the game "
            f"filesystem does not have yet -- the folder is created:", "info")
        for rel in sorted(new_dirs)[:10]:
            log(f"    {rel}", "info")
        if len(new_dirs) > 10:
            log(f"    ... and {len(new_dirs) - 10} more", "info")
    hashes.save()
    return changed, missing


def _guard_stale_jps_extract(subdir_path, bnk_name, assets_dir, edited_wavs):
    """Abort a build whose decoded JPS subdir predates the corrected RIFF
    scanner (manifest ``format`` != ``jps_bnk_v2``).

    Such a subdir's WAV filenames map to different streams than the current
    scanner produces (pfmusic used to expose 24 of 49 streams), so splicing
    them back would scramble the bank.  Only called when the user actually
    edited a WAV in this bank.
    """
    manifest_path = os.path.join(subdir_path, f"{bnk_name}.manifest.json")
    if not os.path.isfile(manifest_path):
        return  # no manifest (hand-made subdir) -- nothing to check
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            fmt = json.load(f).get("format")
    except (OSError, ValueError):
        return  # unreadable -- don't block on a best-effort check
    if fmt == "jps_bnk_v2":
        return
    rels = [os.path.relpath(p, assets_dir) for p in edited_wavs[:6]]
    raise PipelineError(
        "Detect",
        f"The decoded {bnk_name}/ folder was extracted by an older version "
        f"of this app (before the music-bank scanner was corrected), so its "
        f"sound-slot files no longer line up with the game's audio streams. "
        f"Building from it would put your edits on the WRONG tracks.\n\n"
        f"Re-extract this game with the current version, then re-apply your "
        f"audio change(s) and build again. Edited file(s) detected:\n  "
        + "\n  ".join(rels)
        + (f"\n  ... and {len(edited_wavs) - 6} more"
           if len(edited_wavs) > 6 else ""))


class _Hashes:
    """MD5 of a project's files, from the project's own size-and-time cache
    (:mod:`core.hashcache`, filled by the extract) where nothing moved."""

    def __init__(self, assets_dir):
        self._dir = assets_dir
        self._cache = hashcache.load(assets_dir)
        self._had = dict(self._cache)

    def __call__(self, path):
        rel = os.path.relpath(path, self._dir).replace("\\", "/")
        return hashcache.md5_for(path, rel, self._cache) or md5_file(path)

    def save(self):
        if self._cache != self._had:
            hashcache.save(self._dir, self._cache)


#: ``{bank: {"md5": .., "sounds": {sound: [md5, grow]}}}``: the banks a build
#: put edited sounds into, and which.  While a bank still is that file, the
#: same sounds need no second rebuild, and one whose sounds are all stock again
#: needs them put back.  Any other changed bank is one the user replaced.
BANKS_FILE = ".bank_builds.json"


def _load_banks(assets_dir):
    try:
        with open(os.path.join(assets_dir, BANKS_FILE),
                  encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_banks(assets_dir, banks):
    try:
        with open(os.path.join(assets_dir, BANKS_FILE), "w",
                  encoding="utf-8") as f:
            json.dump(banks, f, indent=1)
    except OSError:
        pass


def _repack_modified_jps_bnks(assets_dir, baseline=None, log=None,
                              md5_of=md5_file):
    """Find every `<X>.bnk` with a sibling `<X>/` decoded subdir, and
    if any WAV inside has been edited, repack the `.bnk` in-place.

    Returns the set of relative paths (forward-slash, relative to
    *assets_dir*) of every file under any `<X>/` subdir, so the caller
    can exclude them from the assets-to-write set (they're plugin
    decode artifacts, not eMMC payloads).

    ``baseline`` (the extract-time ``.checksums`` map) lets us skip the
    expensive repack for banks whose WAVs are all unchanged: ``repack_bnk``
    decompresses every buffer and rewrites the whole bank, so running it on
    all 6 Pulp Fiction banks (~1000 sounds) unconditionally cost ~2.5 min of
    pegged CPU per build even when a single file changed (RTS's "first 3
    minutes crush my processor").  We gate on the content md5s we already
    have, so a real edit is never missed -- only untouched banks are skipped.

    Raises ``PipelineError`` when the user edited WAV(s) in a bank but the
    repack either failed or could not match those file(s) to a sound slot
    by name -- both used to degrade to a silent "no modifications"
    byte-for-byte build that reported success while dropping the mod.
    """
    from .jps_bnk import repack_bnk
    from ...core.audio_cut import cut_check
    # A replacement keeps its own length unless the user ticked "Cut to the
    # original's length" for it (or for all); the repack rewrites the
    # bank's sound list to match (PAD-2161).  _fit_jps_banks cuts them back
    # if the card hasn't the room.
    cut = cut_check(assets_dir)

    def grow(wav_path):
        return not cut(os.path.relpath(wav_path, assets_dir))

    decoded_subdir_files = set()
    banks = _load_banks(assets_dir)
    for dirpath, dirnames, filenames in os.walk(assets_dir):
        for d in dirnames:
            bnk_sibling = os.path.join(dirpath, d + ".bnk")
            if not os.path.isfile(bnk_sibling):
                continue
            subdir_path = os.path.join(dirpath, d)
            # Collect every file under <X>/ so callers can skip them, and
            # every WAV whose content differs from its baseline md5 (or
            # that isn't in the baseline at all).  We gather the FULL
            # edited set, not just the first hit: it feeds the
            # consumed-check after repack, which is what catches a user
            # edit the repacker failed to match by name.  A transcribed
            # extract renames every WAV ("pfmusic_sound_000 - music.wav"),
            # and before that check existed a rename the resolver didn't
            # understand meant every buffer was preserved verbatim,
            # modified_count == 0, and the build "succeeded" as a
            # byte-for-byte copy -- the user's mod silently vanished.
            edited_wavs = []
            for sub_dirpath, _, sub_files in os.walk(subdir_path):
                for fn in sub_files:
                    abs_p = os.path.join(sub_dirpath, fn)
                    rel = os.path.relpath(
                        abs_p, assets_dir).replace("\\", "/")
                    decoded_subdir_files.add(rel)
                    if baseline is None or not fn.lower().endswith(".wav"):
                        continue
                    base_md5 = baseline.get(rel) or baseline.get(
                        rel.replace("/", "\\"))
                    # A new WAV (not in baseline) or a content change flags
                    # the bank for repack.  Only .wav edits affect the bnk.
                    if base_md5 is None or md5_of(abs_p) != base_md5:
                        edited_wavs.append(abs_p)
            bank_rel = os.path.relpath(
                bnk_sibling, assets_dir).replace("\\", "/")
            sounds = {
                os.path.relpath(p, assets_dir).replace("\\", "/"):
                    [md5_of(p), bool(grow(p))]
                for p in edited_wavs}
            built = banks.get(bank_rel)
            ours = (isinstance(built, dict)
                    and built.get("md5") == md5_of(bnk_sibling))
            if ours and sounds == built.get("sounds"):
                continue
            if baseline is not None and not edited_wavs and not ours:
                # Every WAV matches the extract -- the .bnk is already
                # current, skip the decompress-and-rewrite entirely.
                continue
            # Stale-extract guard: a decoded subdir made before the RIFF
            # scanner was corrected (jps_bnk_v2) has a different, sparser
            # slot->stream mapping (pfmusic exposed 24 of 49 streams, so its
            # sound_001.wav was actually stream 2's audio).  Repacking a v1
            # subdir with the current scanner would splice each old WAV into
            # the WRONG stream and silently scramble the bank.  If the user
            # edited anything in such a subdir, stop and tell them to
            # re-extract.
            if edited_wavs:
                _guard_stale_jps_extract(subdir_path, d, assets_dir,
                                         edited_wavs)
            # A WAV inside changed -- repack the .bnk in-place.  ``repack_bnk``
            # is PCM-diff-aware -- a no-op repack copies the original bytes
            # verbatim, so calling it is safe even if our gate is imprecise.
            tmp_path = bnk_sibling + ".repack_tmp"
            try:
                summary = repack_bnk(bnk_sibling, subdir_path, tmp_path,
                                     grow=grow)
            except Exception as e:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                if edited_wavs:
                    # The user edited WAV(s) in this bank but the repack
                    # blew up -- shipping the unmodified .bnk would be a
                    # silent no-op build, so stop loudly instead.
                    raise PipelineError(
                        "Detect",
                        f"You modified audio in {d}/ but rebuilding "
                        f"{d}.bnk failed, so your change(s) would NOT "
                        f"make it into the update:\n  {e}\n\n"
                        f"Fix the file(s) below (or restore them from the "
                        f"extract) and build again:\n  "
                        + "\n  ".join(os.path.relpath(p, assets_dir)
                                      for p in edited_wavs[:10]))
                # No user edits in this bank (always-repack mode) --
                # the unmodified original is still valid, carry on.
                continue
            # Loud no-op guard: every edited WAV must have been matched to
            # a buffer by the repacker.  An edited file it couldn't
            # resolve (unrecognized rename, stray file) would otherwise
            # be dropped without a trace.
            consumed = {os.path.normcase(b["wav"])
                        for b in summary.get("buffers", []) if b.get("wav")}
            orphans = [p for p in edited_wavs
                       if os.path.normcase(p) not in consumed]
            if orphans:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                rels = [os.path.relpath(p, assets_dir) for p in orphans]
                raise PipelineError(
                    "Detect",
                    f"You modified {len(orphans)} audio file(s) in {d}/ "
                    f"that could not be matched to any sound slot in "
                    f"{d}.bnk, so your change(s) would NOT make it into "
                    f"the update:\n  " + "\n  ".join(rels[:10])
                    + (f"\n  ... and {len(rels) - 10} more"
                       if len(rels) > 10 else "")
                    + f"\n\nEach WAV must keep its extracted name -- "
                    f"'{d}_sound_NNN.wav' or "
                    f"'{d}_sound_NNN - <any text>.wav' (exactly one file "
                    f"per slot).  Rename the file(s) back, or remove "
                    f"stray WAVs that don't belong to this bank, and "
                    f"build again.")
            if summary.get("modified_count", 0) > 0:
                # Surface any length clamp -- a replacement fitted to the
                # stock length is cut or padded, and the user should know
                # their clip was cut rather than think the tool misbehaved.
                if summary.get("grown") and log:
                    n = len(summary["grown"])
                    log(f"  {d}: {n} sound{'s' if n != 1 else ''} keep "
                        f"their own length.", "info")
                for note in summary.get("clamp_notes", []):
                    if log:
                        log(f"  Note: {note}.", "warning")
                # User actually edited something -- replace .bnk.  A failure
                # here (AV/indexer lock on a 233 MB file) must be loud: the
                # unmodified bank would ship (silent no-op build) AND the
                # .repack_tmp left behind would be picked up as a brand-new
                # asset by the diff walk.
                try:
                    os.replace(tmp_path, bnk_sibling)
                except OSError as e:
                    raise PipelineError(
                        "Detect",
                        f"Rebuilt {d}.bnk but could not replace the "
                        f"original file ({e}). Another program (antivirus, "
                        f"indexer, an audio editor) may be holding it open. "
                        f"Close it and build again; your edits were NOT "
                        f"applied.")
            else:
                # Nothing changed -- discard the temp (identical to
                # the original anyway).
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
            if edited_wavs:
                banks[bank_rel] = {"md5": md5_of(bnk_sibling),
                                   "sounds": sounds}
            else:
                banks.pop(bank_rel, None)
    if banks != _load_banks(assets_dir):
        _save_banks(assets_dir, banks)
    return decoded_subdir_files


def _retime_cc_scripts(assets_dir, before, after, log=None):
    """Let Cactus Canyon play each sound whose length changed to its end.

    The game plays every sound from a script in ``ccdata/i2c.so`` that waits
    the stock sound's length before it moves on or loops, so a longer song
    was cut (a music loop started over) at the old length (PAD-2095).  The
    scripts are moved on by each sound's change; a failure leaves them as
    they were and says so.
    """
    from . import cc_usb_audio
    changes = cc_usb_audio.frame_changes(before, after)
    i2c = os.path.join(assets_dir, "ccdata", "i2c.so")
    if not changes or not os.path.isfile(i2c):
        return
    try:
        res = cc_usb_audio.retime_scripts_file(i2c, changes)
    except Exception as e:
        if log:
            log(f"  Could not update the game's sound timing in "
                f"ccdata/i2c.so ({e}). Longer sounds will stop at their "
                f"old length.", "warning")
        return
    if not log:
        return
    if res["retimed"]:
        log(f"  The game now plays {len(res['retimed'])} changed sound(s) "
            f"to their new length before it moves on.", "info")
    for rec in res["capped"]:
        log(f"  Sound {rec:04d} is longer than the game can wait for "
            f"(8 min 23 s); it stops there.", "warning")


def _split_cc_game_over(assets_dir, split, before, after, log=None):
    """Give Cactus Canyon's end of game the music record Write just added.

    The game ends on music command 8, Gold Mine Multiball's song, so the
    two could only change together (PAD-2099).  i2c.so gets a command that
    plays the new record the way command 8 plays the song, then pin's
    end-of-game routine is pointed at it; pin is left alone if the script
    could not be added, so the game never ends on a command with no sound.
    """
    from . import cc_usb_audio
    i2c = os.path.join(assets_dir, "ccdata", "i2c.so")
    pin = os.path.join(assets_dir, "pin")
    rec, gm = split["record"], split["gold_mine"]
    try:
        with open(i2c, "rb") as f:
            data = f.read()
        new = cc_usb_audio.add_game_over_script(
            data, rec, gm, before[gm], after[rec])
        if new != data:
            with open(i2c, "wb") as f:
                f.write(new)
        cc_usb_audio.set_game_over_music(pin, True)
    except Exception as e:
        if log:
            log(f"  Could not give the end of the game its own music ({e}). "
                f"It plays the Gold Mine Multiball song.", "warning")
        return
    if log:
        log(f"  The end of the game now plays {NEW_AUDIO_SUBDIR}/"
            f"{rec:04d}_{cc_usb_audio.GAME_OVER_NAME} instead of the Gold "
            f"Mine Multiball song.", "info")


def _repack_modified_cc_assets(assets_dir, log=None):
    """Re-encode edited Cactus Canyon decoded assets back into their source
    eMMC blobs, in place, so the Write diff picks the blobs up as changed.

    Mirrors ``_repack_modified_jps_bnks``: each repacker is no-op-safe (an
    unedited set reproduces the original bytes / writes nothing), and any
    failure leaves the original blob untouched so Write still ships a valid
    (unmodified) image.  Handles three independent surfaces:

      * ``dcs_audio/`` streams  -> ``ccdata/rom/s2..s7.rom``  (cc_dcs / DCSEncoder)
      * ``new_audio/`` WAVs      -> ``ccdata/usb.so``          (cc_usb_audio)
      * ``display_art/`` PNGs    -> ``ccdata/cgc.so``          (cc_art)
    """
    data_rom = os.path.join(assets_dir, "ccdata", "rom")
    dcs_dir = os.path.join(assets_dir, DCS_SUBDIR)
    usb_so = os.path.join(assets_dir, "ccdata", "usb.so")
    new_audio = os.path.join(assets_dir, NEW_AUDIO_SUBDIR)
    cgc_so = os.path.join(assets_dir, "ccdata", "cgc.so")
    art_dir = os.path.join(assets_dir, ART_SUBDIR)
    pin_bin = os.path.join(assets_dir, "pin")

    # DCS streams -> s*.rom (DCSEncoder; writes the s*.rom set in place).
    if os.path.isdir(data_rom) and os.path.isdir(dcs_dir):
        try:
            from . import cc_dcs
            done = cc_dcs.repack(data_rom, dcs_dir, data_rom, log_cb=log)
            # The remake's program never opens s*.rom (PAD-2095: it plays
            # every sound from usb.so), so an edit here is not heard.
            if log and (done or {}).get("modified_count"):
                log(f"  The remake does not play the sound ROMs, so the "
                    f"{done['modified_count']} sound(s) changed in "
                    f"{DCS_SUBDIR}/ will not be heard. Change the sound in "
                    f"{NEW_AUDIO_SUBDIR}/ instead.", "warning")
        except Exception as e:
            # Said out loud (PAD-919): a blob that could not be rebuilt
            # ships stock, so the user's edits are NOT on the card.
            if log:
                log(f"  Could not rebuild the sound ROMs from {DCS_SUBDIR}/ "
                    f"({str(e).rstrip('.')}); its sounds stay as they were. "
                    f"The remake plays its sounds from {NEW_AUDIO_SUBDIR}/, "
                    f"so change them there.", "warning")

    # new_audio WAVs -> usb.so (re-encrypt).  Each sound keeps its own
    # length (PAD-919); Write fits them back if the card has no room
    # (WritePipeline._fit_cc_bank).
    if os.path.isfile(usb_so) and os.path.isdir(new_audio):
        try:
            from . import cc_usb_audio
            tmp = usb_so + ".repack_tmp"
            summary = cc_usb_audio.repack_usb(usb_so, new_audio, tmp, log_cb=log)
            if summary.get("modified_count", 0) > 0 and os.path.isfile(tmp):
                before = cc_usb_audio.usb_record_frames(usb_so)
                after = cc_usb_audio.usb_record_frames(tmp)
                os.replace(tmp, usb_so)
                if log:
                    for name, was, now in summary["longer"]:
                        log(f"  {NEW_AUDIO_SUBDIR}/{name} plays "
                            f"{now:.1f} s (was {was:.1f} s).", "info")
                if summary.get("game_over"):
                    _split_cc_game_over(assets_dir, summary["game_over"],
                                        before, after, log)
                _retime_cc_scripts(assets_dir, before, after, log)
            elif os.path.exists(tmp):
                os.remove(tmp)
        except Exception as e:
            if log:
                log(f"  Could not rebuild ccdata/usb.so from "
                    f"{NEW_AUDIO_SUBDIR}/ ({e}); its sounds stay as they "
                    f"were.", "warning")
            if os.path.exists(usb_so + ".repack_tmp"):
                try:
                    os.remove(usb_so + ".repack_tmp")
                except OSError:
                    pass

    # display_art PNGs -> cgc.so (re-encode RGB565 + re-obfuscate + CRC).
    if os.path.isfile(cgc_so) and os.path.isdir(art_dir) \
            and os.path.isfile(pin_bin):
        try:
            from . import cc_art
            tmp = cgc_so + ".repack_tmp"
            summary = cc_art.repack_art(cgc_so, pin_bin, art_dir, tmp)
            if summary.get("modified_count", 0) > 0 and os.path.isfile(tmp):
                os.replace(tmp, cgc_so)
            elif os.path.exists(tmp):
                os.remove(tmp)
        except Exception as e:
            if log:
                log(f"  Could not rebuild ccdata/cgc.so from {ART_SUBDIR}/ "
                    f"({e}); its pictures stay as they were.", "warning")
            if os.path.exists(cgc_so + ".repack_tmp"):
                try:
                    os.remove(cgc_so + ".repack_tmp")
                except OSError:
                    pass


def _find_renamed_sibling(assets_dir, baseline_rel):
    """Look for a ``<stem> - *<ext>`` sibling of *baseline_rel* on disk.

    Returns the absolute path of a unique match, or None if zero or
    multiple matches.  Multiple matches are treated as ambiguous --
    we'd rather surface ``baseline_rel`` as missing than guess wrong
    and write the wrong bytes into the inner ext4.
    """
    import glob
    parent_rel, base = os.path.split(baseline_rel)
    stem, ext = os.path.splitext(base)
    parent_abs = os.path.join(assets_dir, parent_rel)
    if not os.path.isdir(parent_abs):
        return None
    # The transcribe rename uses " - " (space dash space) as the
    # separator; be strict about that to avoid matching "S0001-LP.wav"
    # when searching for "S0001".
    pattern = os.path.join(
        glob.escape(parent_abs), f"{glob.escape(stem)} - *{glob.escape(ext)}")
    matches = glob.glob(pattern)
    if len(matches) == 1:
        return matches[0]
    return None


def _copy_tree_into(src_root, dst_root, log_cb=None, progress_cb=None,
                    feed=NO_FEED):
    """Copy the contents of *src_root* into *dst_root*.

    Distinct from shutil.copytree because:
      * dst_root may already exist (Extract creates it).
      * Skips entries that already exist in dst_root, with a warning.

    *feed* lists the files before they are copied, and may ask for one sooner.
    """
    if not os.path.isdir(src_root):
        raise FileNotFoundError(f"Source staging dir missing: {src_root}")
    entries = []

    def unreadable(err):                 # os.walk skips such a folder quietly
        raise err

    for dirpath, dirs, files in os.walk(src_root, onerror=unreadable):
        for d in dirs:
            entries.append((os.path.join(dirpath, d), True))
        for f in files:
            entries.append((os.path.join(dirpath, f), False))
    total = len(entries)

    def rel_of(entry):
        return os.path.relpath(entry[0], src_root)

    feed.plan((rel_of(e), os.path.getsize(e[0])) for e in entries if not e[1])
    for i, (abs_src, is_dir) in enumerate(feed.in_order(entries, rel=rel_of)):
        rel = rel_of((abs_src, is_dir))
        abs_dst = os.path.join(dst_root, rel)
        if is_dir:
            os.makedirs(abs_dst, exist_ok=True)
        else:
            os.makedirs(os.path.dirname(abs_dst), exist_ok=True)
            if os.path.exists(abs_dst):
                if log_cb:
                    log_cb(f"  Skipping (exists in output): {rel}", "info")
                feed.landed(rel)
                continue
            shutil.copyfile(abs_src, abs_dst)
            feed.landed(rel, final=True)
        if progress_cb and (i % 50 == 0 or i == total - 1):
            progress_cb(i + 1, total, rel)


def _verify_staged_sizes(executor, image_exec, src_dir, staged_dir):
    """Compare debugfs source inode sizes against the staged copies for
    every regular file in *src_dir* (one ext4 directory).

    Returns a list of ``(name, source_size, staged_size)`` for any file
    that is missing (``staged_size == -1``) or smaller than its source.
    That short-file signature is exactly what a ``debugfs rdump`` that ran
    out of staging-disk space leaves behind — debugfs still exits 0, but
    individual files come up truncated or 0-byte.

    Best-effort: if the debugfs listing can't be parsed, returns ``[]``
    rather than blocking an otherwise-good extraction. The loud
    per-bank guard in ``_explode_jps_banks`` is the backstop.
    """
    ls_out = executor.run(
        f"debugfs -R 'ls -l {src_dir}' {shlex.quote(image_exec)} 2>/dev/null",
        timeout=120)
    src = {}
    for line in ls_out.splitlines():
        # The name is everything after the time, spaces and all: split on
        # every space, "sound one.wav" came back as "one.wav", which no
        # staged file is called, and the extract aborted as out of space
        # (PAD-571; transcribe names callouts with spaces).
        toks = line.split(None, 8)
        # debugfs `ls -l`: inode mode (type) uid gid size date time name
        # Regular files have a mode field beginning "100" (0100000);
        # directories start "40", symlinks "120" — skip those.
        if len(toks) < 9 or not toks[1].startswith("100"):
            continue
        try:
            src[toks[8]] = int(toks[5])
        except (ValueError, IndexError):
            continue
    if not src:
        return []
    # `wc -c` per file, not GNU find's -printf, which a Mac's find lacks
    # (PAD-571).  Each line is "<size> <dir>/<name>"; the "<n> total" line wc
    # adds for several files has no slash, so it never names a file.
    stat_out = executor.run(
        f"find {staged_dir} -maxdepth 1 -type f -exec wc -c {{}} + "
        f"2>/dev/null", timeout=60)
    staged = {}
    for line in stat_out.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2 and "/" in parts[1]:
            try:
                staged[parts[1].rsplit("/", 1)[1]] = int(parts[0])
            except ValueError:
                pass
    problems = []
    for name, size in sorted(src.items()):
        got = staged.get(name)
        if got is None:
            problems.append((name, size, -1))
        elif got < size:
            problems.append((name, size, got))
    return problems


def _parse_inode_meta(stat_out):
    """(perms, uid, gid) out of a debugfs ``stat`` dump, or None."""
    mode = re.search(r"\bMode:\s*0?([0-7]{3,4})\b", stat_out or "")
    owner = re.search(r"\bUser:\s*(\d+)\s+Group:\s*(\d+)", stat_out or "")
    if not mode or not owner:
        return None
    return (int(mode.group(1), 8), int(owner.group(1)), int(owner.group(2)))


def _is_program(path):
    """An ELF or a ``#!`` script -- a file the machine runs."""
    try:
        with open(path, "rb") as f:
            head = f.read(4)
    except OSError:
        return False
    return head == b"\x7fELF" or head[:2] == b"#!"


def _quote_dbg(p):
    """Quote a path for debugfs -R commands.

    debugfs's mini-parser uses '"..."' for paths with spaces.  Reject
    anything with embedded double-quotes or backticks since we can't
    safely escape them and the inputs are all CGC-typical paths.
    """
    if '"' in p or "`" in p or "$" in p:
        raise ValueError(f"Refusing to pass shell-unsafe path to debugfs: {p}")
    return f'"{p}"'


def _detect_wsl_distro():
    """Return the default WSL distro name, or None if WSL isn't running.

    Cached lookup so we don't shell out repeatedly during file copies.
    """
    if sys.platform != "win32":
        return None
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        out = subprocess.run(
            ["wsl.exe", "-l", "-q"],
            capture_output=True, timeout=10, creationflags=flags,
        ).stdout
        # wsl.exe outputs UTF-16-LE
        if b"\x00" in out:
            out = out.decode("utf-16-le", errors="replace")
        else:
            out = out.decode("utf-8", errors="replace")
        for line in out.splitlines():
            name = line.strip().lstrip("﻿")
            if name and not name.startswith("Windows"):
                return name
    except Exception:
        pass
    return None


def _pow2_dividing(*values, cap=1 << 20):
    """The largest power of two up to *cap* that divides every value."""
    b = cap
    while b > 1 and any(v % b for v in values):
        b >>= 1
    return b


def _dd_timeout(size, floor=900):
    """Seconds to allow a :func:`_dd_range` copy of *size* bytes: at least *floor*, and at
    least one second per MiB. A card image on a slow USB drive or a network share reaches
    Linux at a few MB/s, and a flat 15 minutes failed a 3 GiB partition copied at under
    3.6 MB/s (PAD-2124, Cactus Canyon from D: through WSL at 2 MB/s)."""
    return max(int(floor), int(size or 0) // (1 << 20))


def _dd_range(src, dst, start, size, seek=0):
    """A shell command copying *size* bytes of *src* from byte *start* into
    *dst* at byte *seek*, exactly - partitions are not whole MiB (Pulp
    Fiction's P3 is 4607.998 MiB) and a rounded copy leaves an ext4 shorter
    than its superblock.

    Plain POSIX dd: the bulk in the largest block (up to 1 MiB) both offsets
    allow, then the sub-block tail in a block that fits it.  GNU dd's
    skip_bytes/count_bytes/seek_bytes flags did this in one call, but a
    Mac's dd has no such flags (PAD-571).  ``conv=notrunc``
    keeps the rest of an existing *dst* and is harmless on a new one."""
    def dd(off, bs, n):
        return (f"dd if={shlex.quote(src)} of={shlex.quote(dst)} bs={bs} "
                f"skip={(start + off) // bs} seek={(seek + off) // bs} "
                f"count={n} conv=notrunc")
    bs = _pow2_dividing(start, seek)
    if bs < _DD_STREAM_BELOW and size >= 2 * _MIB:
        return _dd_stream(src, dst, start, size, seek)
    head = size // bs * bs
    cmds = [dd(0, bs, head // bs)] if head else []
    tail = size - head
    if tail:
        tbs = _pow2_dividing(start + head, seek + head, tail)
        cmds.append(dd(head, tbs, tail // tbs))
    return " && ".join(cmds) or "true"


_MIB = 1 << 20
#: Offsets dividing only by blocks smaller than this are copied by
#: :func:`_dd_stream` instead.
_DD_STREAM_BELOW = 64 << 10


def _dd_stream(src, dst, start, size, seek):
    """:func:`_dd_range` for offsets on an odd sector (PAD-2220: Cactus
    Canyon 1.1.7's game partition starts at sector 65537). Moving blocks
    that both offsets divide meant 512-byte blocks, and 2 GiB read from
    /mnt/d 512 bytes at a time took twelve minutes.

    Every dd here shares one open input and one open output, so each starts
    where the one before stopped: the first positions both ends (skip/seek
    in blocks its own offset divides) and copies up to 1 MiB, the next
    copies whole MiBs, the last the tail. Plain POSIX dd still (no GNU
    *_bytes flags, PAD-571), and ``1<>`` opens *dst* without truncating it.
    Every dd carries ``conv=notrunc`` too: uutils dd (Ubuntu 26.04's dd)
    truncates its standard output where it stops writing, which cut off
    whatever followed the partition on the card (PAD-2236)."""
    ib = _pow2_dividing(start)
    ob = _pow2_dividing(seek)
    head = (-start) % _MIB or _MIB          # a multiple of ib, at most 1 MiB
    mid = (size - head) // _MIB
    tail = size - head - mid * _MIB
    cmds = [f"dd ibs={ib} obs={ob} skip={start // ib} seek={seek // ob} "
            f"count={head // ib} conv=notrunc"]
    if mid:
        cmds.append(f"dd bs={_MIB} count={mid} conv=notrunc")
    if tail:
        tb = _pow2_dividing(tail)
        cmds.append(f"dd bs={tb} count={tail // tb} conv=notrunc")
    return (f"( {' && '.join(cmds)} ) < {shlex.quote(src)} "
            f"1<> {shlex.quote(dst)}")


def _size_cmd(path):
    """Shell command printing a file's size in bytes, on GNU and BSD alike
    (``stat -c%s`` is GNU's spelling; a Mac's stat wants ``-f%z``)."""
    return f"wc -c < {shlex.quote(path)}"


#: The executor-side tools the CGC pipelines run, all from e2fsprogs except
#: dd and xxd (which every Mac has).
_EXECUTOR_TOOLS = ("debugfs", "dd", "xxd", "e2fsck", "dumpe2fs")


def _missing_tool_hint(platform=None):
    """How to get the executor's tools on this machine.  It used to say
    "Install in WSL" everywhere, which sent a Mac user looking for a WSL a Mac
    does not have (PAD-571)."""
    p = platform or sys.platform
    if p == "darwin":
        return ("Install e2fsprogs with Homebrew: brew install e2fsprogs\n"
                "(or press Install Missing on the prerequisites strip).")
    if p == "win32":
        return "Install in WSL: apt-get install e2fsprogs xxd coreutils"
    return ("Install them: sudo apt install e2fsprogs xxd  (Debian/Ubuntu; "
            "other distros: the e2fsprogs and xxd packages)")


def _cross_cc_hint(platform=None):
    """How to get the ARM cross compiler a ``pad_mods/`` build needs."""
    p = platform or sys.platform
    if p == "win32":
        return ("Install it in WSL: apt-get install gcc-arm-linux-gnueabihf "
                "(or press Install Missing on the Emulate tab's "
                "prerequisites).")
    if p == "darwin":
        return ("macOS has no packaged ARM Linux cross compiler; build on "
                "Windows or Linux.")
    return ("Install it: sudo apt install gcc-arm-linux-gnueabihf "
            "(Debian/Ubuntu; Arch: arm-linux-gnueabihf-gcc from the AUR).")


def _verify_executor_tools(executor):
    ok, msg = executor.check_available()
    if not ok:
        raise PipelineError("Detect",
            f"Executor not available: {msg}\n\n"
            f"On Windows, install WSL2 via: wsl --install -d Ubuntu")
    for tool in _EXECUTOR_TOOLS:
        try:
            executor.run(f"command -v {tool} >/dev/null", timeout=10)
        except CommandError:
            raise PipelineError("Detect",
                f"Missing tool: {tool}\n\n{_missing_tool_hint()}")


def _copy_with_progress(src, dst, total_bytes, progress_cb,
                        chunk=64 * 1024 * 1024):
    copied = 0
    with open(src, "rb") as r, open(dst, "wb") as w:
        while True:
            buf = r.read(chunk)
            if not buf:
                break
            w.write(buf)
            copied += len(buf)
            progress_cb(min(copied, total_bytes), total_bytes,
                        f"{copied / (1024 ** 3):.2f} / "
                        f"{total_bytes / (1024 ** 3):.2f} GiB")
    progress_cb(total_bytes, total_bytes, "")
