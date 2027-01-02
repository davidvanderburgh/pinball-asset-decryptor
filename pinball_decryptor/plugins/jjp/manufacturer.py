"""Jersey Jack Pinball manufacturer plugin.

Wraps the upstream JJP standalone (dongle-free) pipelines into the
unified manufacturer contract.  Two flows are exposed:

  * ISO-based — Extract / Write / Mod Pack on a Clonezilla ``.iso``.
    Uses the StandaloneDecryptPipeline / StandaloneModPipeline.

  * Direct-SSD — Extract / Write directly against a physically
    connected game SSD.  Uses DirectSSDDecryptPipeline /
    DirectSSDModPipeline.  The GUI toggles between the two via a
    radio button group on the Extract and Write tabs.

The dongle-bearing pipelines are still not exposed — they require
physical HASP hardware that's a thin layer of users.
"""

import os
import shutil

from ...core.ext4_grow import LOOP_PROBE
from ...core.registry import (Capabilities, Game, InputSpec, Manufacturer,
                              PartitionImages, Prerequisite)
from . import config, multiiso, usbstick
from .games import GAME_DB, detect_iso_game
from .pipeline import (DecryptionPipeline, DirectSSDDecryptPipeline,
                       DirectSSDModPipeline, StandaloneDecryptPipeline,
                       StandaloneModPipeline)


_GAMES = tuple(sorted(
    (Game(key=k, display=info["display"], manufacturer_key="jjp")
     for k, info in GAME_DB.items()),
    key=lambda g: g.display.lower(),
))


def _find_fl_dat(candidate_dirs):
    """Locate ``fl_decrypted.dat`` in any of the given folders.

    The JJP Decrypt phase writes ``fl_decrypted.dat`` (the
    file-list metadata — filler sizes + CRC32 per file) into its
    output folder; the Write phase needs that metadata to forge
    checksums that pass the game's integrity check.  The standalone
    decryptor searched several folders (output, modify_input,
    write_input); for the unified app we look in whatever folder
    the GUI hands us (the assets folder for Write, the output folder
    for Extract).  Returns the first match or None.
    """
    for d in candidate_dirs:
        if not d:
            continue
        candidate = os.path.join(d, "fl_decrypted.dat")
        if os.path.isfile(candidate):
            return candidate
    return None


# ---------------------------------------------------------------------------
# Constructor adapters
# ---------------------------------------------------------------------------
# The upstream pipelines take an extra ``fl_dat_path`` (cached file list).
# We pass ``None`` so they auto-scan the mounted partition — slower on the
# first run but works without any pre-cached state.

#: PAD-2135: a clip outside the game's assets (the machine's own files) plays as it is
MC_SYSTEM = "This clip is one of the machine's own files, not the game's, so it always plays as it is."
MS_SYSTEM = "This sound is one of the machine's own files, not the game's, so it always plays as it is."


class _ExtractWrapper(StandaloneDecryptPipeline):
    def __init__(self, image_path, output_dir,
                 log_cb, phase_cb, progress_cb, done_cb,
                 extract_graphics=True, extract_sounds=True,
                 full_dump=False, videos_only=False):
        super().__init__(
            image_path=image_path,
            output_path=output_dir,
            fl_dat_path=None,
            log_cb=log_cb, phase_cb=phase_cb,
            progress_cb=progress_cb, done_cb=done_cb,
            extract_graphics=extract_graphics,
            extract_sounds=extract_sounds,
            full_dump=full_dump,
            videos_only=videos_only,
        )


class _WriteWrapper(StandaloneModPipeline):
    """Adapter for the JJP write pipeline.

    The upstream pipeline writes ``<assets_folder>/<iso_name>_modified.iso``
    and exposes no parameter to redirect that.  We intercept ``done_cb``
    on success and move the produced ISO to the user's chosen
    ``output_path`` (across drives if necessary), so the unified GUI's
    Output Folder field actually does something.
    """

    #: the file goes to the chosen folder after the pipeline is done, on another drive perhaps
    PLAN_AFTER = (("save", "Saving the file to your folder", 10),)
    PLAN_ENDS_LATE = True

    def __init__(self, original_path, assets_dir, output_path,
                 log_cb, phase_cb, progress_cb, done_cb,
                 keep_full_length_paths=None):
        self._target_output_path = output_path
        self._user_log_cb = log_cb
        self._user_done_cb = done_cb
        super().__init__(
            image_path=original_path,
            assets_folder=assets_dir,
            # The Encrypt pass NEEDS fl_decrypted.dat (filler sizes +
            # CRC32 per file) to forge checksums that pass the game's
            # integrity check — without it the standalone Write bails
            # with "no fl_decrypted.dat is available".  The standalone
            # Decrypt always writes one into the assets folder, so look
            # for it there (mirrors make_direct_ssd_write_pipeline).
            fl_dat_path=_find_fl_dat([assets_dir]),
            log_cb=log_cb, phase_cb=phase_cb,
            progress_cb=progress_cb,
            done_cb=self._intercept_done,
            keep_full_length_paths=keep_full_length_paths,
        )

    def _last_build(self):
        # the last build was moved to the chosen folder
        target = self._target_output_path
        if target and os.path.isfile(target):
            return target
        return super()._last_build()

    def _intercept_done(self, success, summary):
        if not success or self.lay_over is not None:    # PAD-2785: for the emulator no file is built
            self._user_done_cb(success, summary)
            return
        self.plan_step("save")
        new_summary = self._move_output(summary)
        # the ISO built is a revision of the project (PAD-787, My machines)
        target = self._target_output_path
        built = target if target and os.path.isfile(target) else \
            getattr(self, "_output_iso_path", None)
        if built and os.path.isfile(built):
            from ...core import lineage
            lineage.note_built(self.image_path, self.assets_folder, built,
                               self._user_log_cb)
        self.end_plan(True)
        self._user_done_cb(True, new_summary)

    def _move_output(self, original_summary):
        """Move the JJP-produced ISO to the user-chosen output path.

        Returns an updated summary string mentioning the final location.
        Logs an error and returns the original summary if the move fails;
        the user can still find the ISO in the assets folder.
        """
        # Upstream writes to <assets_folder>/<iso_basename>_modified.iso —
        # see ModPipeline._build_iso (line ~2484).  The pipeline also stashes
        # the host-side path on `_output_iso_path` once it's written; prefer
        # that when present, fall back to reconstructing it.
        produced = getattr(self, "_output_iso_path", None)
        if not produced:
            iso_basename = os.path.splitext(
                os.path.basename(self.image_path))[0]
            produced = os.path.join(
                self.assets_folder, f"{iso_basename}_modified.iso")

        target = self._target_output_path
        if not target:
            return original_summary
        if os.path.abspath(produced) == os.path.abspath(target):
            return original_summary
        if not os.path.isfile(produced):
            self._user_log_cb(
                f"Expected output ISO not found at {produced} — leaving "
                f"summary as-is.", "error")
            return original_summary

        try:
            os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
            if os.path.exists(target):
                os.remove(target)
            # shutil.move handles cross-drive moves on Windows where
            # os.rename would raise OSError(EXDEV).
            shutil.move(produced, target)
            # PAD-1587: the build's Send record goes with it
            from .remote_access import move_record
            move_record(produced, target)
            self._user_log_cb(
                f"Moved output ISO to: {target}", "success")
            return f"{original_summary}\n\nFinal output: {target}"
        except OSError as e:
            self._user_log_cb(
                f"Could not move output to {target}: {e}\n"
                f"The ISO is still available at: {produced}", "error")
            return original_summary


# ---------------------------------------------------------------------------
# Manufacturer
# ---------------------------------------------------------------------------

class JJPManufacturer(Manufacturer):
    key = "jjp"
    display = "Jersey Jack Pinball"
    games = _GAMES
    capabilities = Capabilities(
        card_logs=True,             # PAD-2734
        # PAD-2426: a game ISO is a Clonezilla backup of the game disk
        partition_explorer=True,
        extract=True, write=True, modpack=True, apply_delta=False, iso=True,
        mod_transfer=True,
        # No Text tab (PAD-2159): the game program is a native ELF sealed by
        # Sentinel LDK, string literals included, so its words can't be
        # found or patched; edata holds pictures, clips, sounds and fonts,
        # and the words in pictures are on the Images tab already.  (The
        # Godfather's .rtf files are artists' layout notes, never drawn.)
        # PAD-2127: the Video tab's "Check image..." quality report and its
        # source search read this maker's clips through extract_videos().
        video_quality_report=True, video_source_search=True,
        # Direct-SSD: read/write against the game SSD directly (no
        # ISO intermediate).  Surfaces the "From ISO / From SSD"
        # radio on the Extract + Write tabs.
        direct_ssd=True,
        # PAD-1350: the Modes tab's JJP editor (webui/modes_jjp.py) - custom
        # modes for every title whose port report can run them, built into
        # the title's install ISO (tools/jjp_emu/mkjjpmodes.py build).
        jjp_modes=True,
        # Multi-boot (item 118): the Multi-boot tab with its JJP backend -
        # two install ISOs of the same game code become ONE install stick
        # with a boot menu (tools/jjp_emu/mkjjpmulti.py; the menu is the
        # same code selector the Stern card carries, built for the JJP
        # root).  The tab hands the ISO to this plugin's own stick maker and
        # to the Emulate JJP tab.
        multiboot=True,
        # Dongle-decrypt: run the game under an LD_PRELOAD shim that drives
        # the game's OWN decryption via the plugged-in HASP dongle.  Surfaces
        # the advanced "Decrypt using the game's HASP dongle" checkbox on the
        # Extract tab — the escape hatch for a title whose encryption isn't
        # reverse-engineered yet (e.g. Sonic), provided the matching dongle is
        # present.  Windows/WSL only.
        dongle_extract=True,
        # Per-category Extract filters: surfaces Graphics / Sounds /
        # File System checkboxes on the Extract tab.  Maps to the
        # standalone pipeline's extract_graphics / extract_sounds /
        # full_dump knobs.
        asset_filters=True,
        replace_audio=True,
        # PAD-2402: Translate speaks the callouts. Its other half needs a Text
        # tab, and there is none: parity: the game program holds the words, and
        # it is sealed by the USB key.
        translate=True,
        transcribe=True,  # PAD-2360: the words as each sound's comment
        # PAD-2140: the Default Settings tab - read from a boot of the game on
        # the Emulate tab, carried to the machine by PAD's modes runtime
        # (plugins/jjp/settings.py).
        settings_editor=True,
        audio_level_offset=True, audio_level_at_staging=True,  # PAD-2124
        # The list of replacements that keep their own length, handed to the
        # Write as keep_full_length_names.  PAD-2161: every replacement keeps
        # it by default (audio_grows) and the Audio tab's "Cut to the
        # original's length" takes one out of the list; this flag is what
        # carries the list to the pipeline.  fl.dat has no size field and the
        # encryptor forges CRCs for any size, so a longer file validates and
        # boots.  Sonic-era images (asset scheme 3) are the exception: they pin
        # every file's byte count, so there a sound is fitted into the
        # original's slot whatever the list says.
        audio_keep_length_override=True,
        # JJP ships loose video containers (.webm/.mp4/.mov/.avi) that the
        # generic changed-file repack re-encrypts like any other asset, so a
        # swapped clip round-trips with no special handling.
        replace_video=True,
        # PAD-1612: the pictures are loose files too (graphics/, ecoredata/),
        # so the Replace Images tab stages a pick over the extracted file and
        # the same changed-file repack re-encrypts it.  On a Sonic-era image
        # the slot's byte size is pinned; the encrypt step pads a PNG or JPEG
        # onto it, squeezing it first when it came out bigger.  No scenes:
        # JJP's pictures are not laid out in scene trees the app can read.
        replace_image=True,
        # "Flash" surface — for JJP this is NOT a dd write: the machine
        # boots the stick's own Clonezilla live system (syslinux or EFI),
        # which runs the installer from its FAT volume, so a raw-imaged
        # (Etcher/dd) stick fails with "Failed to mount USB stick" (a tester's
        # Sonic report).  make_flash_pipeline formats the stick FAT32/MBR
        # and copies the ISO's files onto it — the working procedure,
        # in-app.  The flash_* wording attrs below relabel the shared
        # button/dialog accordingly.
        flash_image=True,
        # Emulate tab — run the game itself on this PC (gui/jjp_emulate_tab.py,
        # rig in tools/jjp_emu).  Unlike every other capability here this one
        # does not act on the image in the Input box: it mounts a game ISO read
        # only and runs the real binary against it.  Needs the purple Sentinel
        # USB key, which is not a check but the AES key the game's code is
        # encrypted with, so there is no dongle-free path.
        emulate_jjp=True,
    )
    input_spec = InputSpec(
        label="JJP game ISOs",
        extensions=(".iso",),
    )
    partition_images = PartitionImages(
        extensions=(".iso", ".img", ".raw"),
        noun="game file", label="JJP game ISOs and disk images",
        field="Game File", hint="A game ISO, or a disk image (.img, .raw)",
        sub="Browse a JJP game ISO or a disk image: see its partitions and "
            "files, preview pictures and text, and extract any file or "
            "folder.",
    )
    # JJP standalone flows — see jjp/config.py STANDALONE_PHASES /
    # STANDALONE_MOD_PHASES.  Mod has 7 phases vs. the unified 4-step
    # default; declaring them explicitly avoids silent overflow.
    extract_phases = ("Extract", "Mount", "Decrypt", "Cleanup")
    write_phases = ("Scan", "Extract", "Prepare", "Encrypt", "Convert",
                    "Build ISO", "Cleanup")
    # Direct-SSD flows — see jjp/config.py DIRECT_SSD_PHASES /
    # DIRECT_SSD_MOD_PHASES.  The ISO extract + build phases are
    # gone since we're reading/writing the SSD directly.
    direct_ssd_extract_phases = tuple(config.DIRECT_SSD_PHASES)
    direct_ssd_write_phases = tuple(config.DIRECT_SSD_MOD_PHASES)
    # USB-stick prep flow (the "flash" surface) — see usbstick.py.
    flash_phases = usbstick.PHASES
    flash_full_check = "stick"
    # Item 123: the same ISO STRAIGHT ONTO THE GAME'S SSD in a dock on this PC - the
    # flash dialog's second place for it.  The install is what the machine's own
    # installer would do, run from here (tools/jjp_emu/mkjjpmulti.py install): no
    # stick, no security key.  The stick stays first: it is what every tester has.
    install_to_disk_phases = tuple(config.RESTORE_TO_SSD_PHASES)
    flash_targets = (
        ("stick", "a USB install stick (the machine installs from it)", "usb_stick"),
        ("disk", "the game's SSD in a dock on this PC (installed here; no stick, no key)", "ssd"),
    )
    # The shared Build / flash button + dialog read dd-flavoured by
    # default (Stern/CGC); JJP's operation is a format-and-copy, so every
    # user-facing word says so.
    flash_button_text = "Build / make USB install stick…"
    flash_button_tip = (
        "Build a modified ISO and/or turn it into a USB install stick — "
        "tick both in the dialog for one step. The stick is formatted "
        "FAT32 and the ISO's files are copied onto it (a JJP machine "
        "cannot read a raw Etcher/dd-imaged stick). Formatting erases "
        "the stick and needs Administrator.")
    flash_medium_noun = "USB stick"
    # the stick is formatted and the ISO's files copied on, so the dialog
    # names the printed stick size that holds them (PAD-1314)
    flash_size_class = True
    # USB install sticks are small removable media, and the pick is a
    # FORMAT target: the strict usb_stick kind never auto-selects a drive
    # that looks like an SSD/HDD (the game SSD / backup disks) and leaves
    # the selection empty rather than guess (David).
    flash_target_kind = "usb_stick"
    # "Target USB stick:" clips in the dialog's 12-char label column (David).
    flash_target_label = "Target USB:"
    flash_safety_text = (
        "⚠ Making an install stick ERASES the USB stick completely. Pick "
        "the right drive — never the game SSD or a backup disk.")
    flash_dialog_title = "Build / make USB install stick"
    flash_header = "Build an ISO and/or turn one into a USB install stick"
    flash_section_label = ("Prepare the USB stick (format FAT32 + copy the "
                           "installer files)")
    flash_action_word = "make stick"
    flash_confirm_verb = ("format it FAT32, then copy the installer's "
                          "files onto it")
    flash_image_filetypes = (("JJP install ISO", "*.iso"),
                             ("All files", "*.*"))
    # Dongle-decrypt flow — the original dongle-bearing pipeline (Extract /
    # Mount / Chroot / Dongle / Compile / Decrypt / Copy / Cleanup).
    dongle_extract_phases = tuple(config.PHASES)
    # JJP runs entirely through the executor (WSL on Windows, Docker on
    # macOS).  Six WSL-side tools cover the standalone Decrypt + Mod
    # flows.
    prerequisites = (
        Prerequisite(name="faster-whisper", where="host",
                     probe="python:faster_whisper",
                     reason="Auto-name call-outs: the spoken words as each "
                            "sound's comment",
                     install_hint="pip install faster-whisper"),
        # Not "is WSL there" but "can WSL hand out a loop device" — every
        # JJP flow loop-mounts the ext4 image it pulls out of the .iso, and
        # a WSL 1 distro answers as root while owning zero loop devices.
        # Without this chip the strip went all-green on such a machine and
        # the only feedback was a mount error twenty minutes into an extract
        # (PAD-45).  Same probe the pipeline's own gate and the Stern write
        # path use, so the indicator can't disagree with either.
        Prerequisite(name="WSL2", where="wsl", probe=LOOP_PROBE,
                     reason="Loop-mounting the game image extracted "
                            "from the .iso",
                     install_hint=(
                         "wsl --install -d Ubuntu  "
                         "(admin PowerShell, then reboot)\n"
                         "Installed, but a loop-device error? Look at the "
                         "distro before changing anything:\n"
                         "wsl -l -v\n"
                         "VERSION 1 has no loop devices and cannot mount "
                         "game images: wsl --set-version <name> 2\n"
                         "VERSION 2 already: it is not a version problem "
                         "— wsl --shutdown, then Re-check")),
        Prerequisite(name="partclone", where="wsl",
                     probe="command -v partclone.ext4",
                     reason="ISO partition extraction",
                     install_hint="apt-get install partclone (in WSL)"),
        Prerequisite(name="debugfs", where="wsl",
                     probe="command -v debugfs",
                     reason="ext4 filesystem extraction",
                     install_hint="apt-get install e2fsprogs (in WSL)"),
        Prerequisite(name="xorriso", where="wsl",
                     probe="command -v xorriso",
                     reason="ISO rebuild for Write pipeline",
                     install_hint="apt-get install xorriso (in WSL)"),
        Prerequisite(name="pigz", where="wsl",
                     probe="command -v pigz",
                     reason="Parallel gzip - speeds up large image work",
                     install_hint="apt-get install pigz (in WSL)"),
        Prerequisite(name="ffmpeg", where="wsl",
                     probe="command -v ffmpeg",
                     reason="Audio processing for Write pipeline",
                     install_hint="apt-get install ffmpeg (in WSL)"),
    )

    def version_layout(self, assets_dir):
        """Its settings are read from a boot of the game, not from a project folder: they go over by name."""
        from ...core.version_pairing import Layout
        return Layout()

    def open_partition_image(self, path):
        from ...core.clonezilla_image import BackupImage
        return BackupImage(path, read_only=(
            "JJP game files are encrypted and checked, so they can't be "
            "replaced here. You can browse and extract them."))

    def audio_length_note(self):
        return ("Each replacement plays at its own length, longer or shorter "
                "than the original. Tick Cut to the original's length to fit "
                "longer ones to the sound they replace. On Sonic-era games "
                "every sound keeps its original length, because the game "
                "stores each one at a fixed size.")

    def audio_forces_length_match(self, assets_dir=None):
        # The slot's length is not a free choice on JJP: the Trim / pad box is
        # hidden, and audio_grows() decides instead (full length unless cut).
        return True

    def audio_grows(self, assets_dir=None):
        # PAD-2161: a longer replacement plays whole by default.  Which image
        # scheme the card uses (Sonic-era pins sizes) is only known at the
        # Write, which fits the sound there and says so in the log.
        return True

    def video_variants_offer(self, assets_dir, rels):
        # PAD-2135: random clips, kept with the title's modes (plugins/mode_clips.py); jjpmodes.so picks one
        # each time the game opens the clip
        from .. import mode_clips as MC
        return MC.offer(rels, "", lambda rel: MC_SYSTEM if rel.startswith("system/") else "")

    def sound_modes_offer(self, assets_dir, rels):
        # PAD-2134: music modes and the sound options, kept with the title's modes (plugins/mode_sounds.py);
        # jjpmodes.so swaps the sound the game plays
        from .. import mode_sounds as MS
        from . import custom_modes as CM
        label = CM.label_for_sounds(rels)
        port = CM.load_port(label) if label else None
        why = "" if label else MS.NO_TITLE
        return MS.offer(rels, why, lambda rel: MS_SYSTEM if rel.startswith("system/") else "", port=port,
                        project=assets_dir, picks="the MUSIC MODE row on the machine's CUSTOM CODE page")

    def video_size_limit(self, assets_dir, rel, slot):
        """Simon (2026-11-21): a bigger clip is offered (untested); a
        ``.ogv`` / ``.avi`` slot must already be the exact size.  A Sonic-era
        card then fits the clip to the stock clip's bytes at the Write."""
        if os.path.splitext(rel or "")[1].lower() in (".ogv", ".avi"):
            return None, ("a .ogv or .avi clip must be the slot's exact size "
                          "on this machine"), False
        return super().video_size_limit(assets_dir, rel, slot)

    def image_slot_dirs(self, assets_dir):
        # PAD-1612: every folder the extract wrote game assets into
        # (graphics/, ecoredata/, ...), not system/: the File System dump is
        # the machine's own OS (icons, themes), not the game's pictures.
        try:
            names = sorted(os.listdir(assets_dir))
        except OSError:
            return None
        from ...core.checksums import NON_ASSET_DIRS     # PAD's own folders: merged and shared files, builds
        roots = [os.path.join(assets_dir, n) for n in names
                 if not n.startswith(".") and n.lower() != "system" and n not in NON_ASSET_DIRS
                 and os.path.isdir(os.path.join(assets_dir, n))]
        return roots or None

    def image_note(self):
        return ("Replacements are scaled to the original picture's size in "
                "pixels. Assign a picture to a slot, then build the install "
                "ISO on the Write tab. On Sonic-era games every file keeps "
                "its byte size: a picture that comes out bigger is "
                "compressed to fit.")

    def video_pins_byte_size(self, assets_dir=None):
        # Sonic-era images (asset scheme 3) hold every clip to its original
        # byte length, and which scheme an image uses is only knowable once
        # the image itself is open — long after this staging step runs.  So
        # answer for the stricter case: with the duration already matched, the
        # budget is the slot's own bitrate, which is a sane encode target on
        # the older images too, and there the build ignores size anyway.
        return True

    def detect(self, path):
        if not path.lower().endswith(".iso"):
            return None
        key, display = detect_iso_game(path)
        if key is None:
            return None
        return Game(key=key, display=display, manufacturer_key="jjp")

    def make_extract_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb,
                              extract_graphics=True, extract_sounds=True,
                              full_dump=False):
        return _ExtractWrapper(input_path, output_dir,
                               log_cb, phase_cb, progress_cb, done_cb,
                               extract_graphics=extract_graphics,
                               extract_sounds=extract_sounds,
                               full_dump=full_dump)

    def extract_videos(self, image_path, out_dir, log=None, progress=None,
                       cancel=None):
        """Decrypt only the install ISO's video clips (PAD-2127)."""
        from ...core.image_videos import run_extract
        return run_extract(
            lambda *cbs: _ExtractWrapper(image_path, out_dir, *cbs,
                                         videos_only=True),
            log=log, progress=progress, cancel=cancel)

    def make_dongle_extract_pipeline(self, input_path, output_dir,
                                     log_cb, phase_cb, progress_cb, done_cb,
                                     dev_capture=False):
        """Dongle-bearing extract: run the game under the LD_PRELOAD shim so it
        decrypts its own assets via the plugged-in HASP dongle.

        This is the escape hatch for a JJP title whose asset encryption isn't
        reverse-engineered yet (e.g. Sonic): because the shim calls the game's
        OWN decryption, it works regardless of how the cipher changed, as long
        as the matching dongle is present.  ``dev_capture`` additionally dumps
        the game's crypto routine + keystream samples for developer analysis
        (the "Help the developer" button).
        """
        p = DecryptionPipeline(input_path, output_dir,
                               log_cb, phase_cb, progress_cb, done_cb)
        p.dev_capture = bool(dev_capture)
        return p

    def plays_project(self, original):
        """PAD-2785: the emulator plays the open project over its install ISO."""
        if not original or original.lower().endswith(".iso"):
            return None
        return "the emulator runs install ISOs only"

    def make_write_pipeline(self, original_path, assets_dir, output_path,
                            log_cb, phase_cb, progress_cb, done_cb,
                            keep_full_length_names=None):
        return _WriteWrapper(original_path, assets_dir, output_path,
                             log_cb, phase_cb, progress_cb, done_cb,
                             keep_full_length_paths=keep_full_length_names)

    source_note_title = "Multi-boot ISO"

    def source_note(self, path):
        # PAD-2698: a multi-boot ISO holds two games and Extract and Build work on the first
        return multiiso.note_for_path(path)

    def make_flash_pipeline(self, image_path, device_path,
                            log_cb, phase_cb, progress_cb, done_cb,
                            full_check=False):
        # NOT a dd write: format the stick FAT32/MBR + copy the ISO's files
        # (the only stick layout a JJP machine can read — see usbstick.py).
        return usbstick.UsbStickPreparePipeline(
            image_path, device_path, log_cb, phase_cb, progress_cb, done_cb,
            write_all=full_check)

    def make_install_to_disk_pipeline(self, image_path, device_path,
                                      log_cb, phase_cb, progress_cb, done_cb,
                                      menu_only=False, image=None, from_iso=None):
        # The ISO onto the disk as the machine's installer would put it - or
        # only its menu, or only one image from that image's own ISO (item
        # 124) - see RestoreToSSDPipeline (tools/jjp_emu/mkjjpmulti.py install).
        from .pipeline import RestoreToSSDPipeline
        return RestoreToSSDPipeline(image_path, device_path,
                                    log_cb, phase_cb, progress_cb, done_cb,
                                    menu_only=menu_only, image=image, from_iso=from_iso)

    def write_output_ext(self):
        # A JJP build is always a Clonezilla-derived install ISO; pinning
        # the extension keeps the File Name box (and the Build / make USB
        # stick dialog's Build-to path) from producing an extensionless or
        # mis-suffixed file.
        return ".iso"

    def make_direct_ssd_extract_pipeline(
            self, device_path, output_dir,
            log_cb, phase_cb, progress_cb, done_cb,
            partition_override=None,
            extract_graphics=True, extract_sounds=True,
            full_dump=False):
        # If a prior Decrypt put fl_decrypted.dat in the output
        # folder, reuse it — the upstream scan-for-filler-sizes pass
        # is slow on first run and skippable when we already have
        # the file list.  None falls back to auto-scan.
        return DirectSSDDecryptPipeline(
            device_path=device_path, output_path=output_dir,
            fl_dat_path=_find_fl_dat([output_dir]),
            log_cb=log_cb, phase_cb=phase_cb,
            progress_cb=progress_cb, done_cb=done_cb,
            partition_override=partition_override,
            extract_graphics=extract_graphics,
            extract_sounds=extract_sounds,
            full_dump=full_dump)

    def make_direct_ssd_write_pipeline(
            self, device_path, assets_dir,
            log_cb, phase_cb, progress_cb, done_cb,
            partition_override=None, keep_full_length_names=None):
        # The Direct-SSD encrypt pass NEEDS fl_decrypted.dat — without
        # the file-list metadata (filler sizes + CRC32) it can't
        # forge checksums that pass the game's integrity check, so
        # it bails with "no fl_decrypted.dat is available" rather
        # than producing a broken SSD.  Look for it in the user's
        # assets folder; the standalone Decrypt always writes one
        # there.
        return DirectSSDModPipeline(
            device_path=device_path, assets_folder=assets_dir,
            fl_dat_path=_find_fl_dat([assets_dir]),
            log_cb=log_cb, phase_cb=phase_cb,
            progress_cb=progress_cb, done_cb=done_cb,
            partition_override=partition_override,
            keep_full_length_paths=keep_full_length_names)

    def extract_input_help(self):
        return ("Decrypt a Jersey Jack Pinball game ISO (Wonka, Guns N' "
                "Roses, Hobbit, Godfather, Avatar, Sonic the Hedgehog, "
                "Wizard of Oz, Pirates, Toy Story 4, Dialed In, Harry "
                "Potter). Requires WSL2 (Windows) / Docker (macOS) with "
                "partclone, debugfs, xorriso.")

    def write_install_help(self):
        return ("1. \"Build / make USB install stick…\" builds the modified "
                "ISO and prepares the stick in one step: the stick is "
                "formatted FAT32 and the ISO's files are copied onto it.\n"
                "2. Preparing a stick by hand instead? Use Rufus in ISO "
                "Image mode (Windows) or copy the ISO's files onto a "
                "FAT32/MBR stick (macOS/Linux). Do NOT raw-write the ISO "
                "with balenaEtcher or dd -- the machine cannot read a "
                "raw-imaged stick and shows 'Failed to mount USB stick'.\n"
                "3. Plug the stick into a USB port on the computer in the "
                "backbox and turn the game on; the installer runs by itself. "
                "(The cabinet's front USB slot works too, but on some machines "
                "it is 30x slower: a minute on the Restore menu, hours to "
                "install.)")


# My machines (PAD-787): a JJP machine is the full-install ISO it was
# installed from, fingerprinted for project lineage, and JJP's per-title
# support pages say when a newer ISO is out.
from ...core import code_watch as _code_watch  # noqa: E402
from ...core import lineage as _lineage  # noqa: E402
from ...core import machines as _machines  # noqa: E402
from . import machine_info as _machine_info  # noqa: E402
_lineage.register_printer(_machine_info.iso_print)
_machines.register_kind(
    "jjp", "JJP", _machine_info.release_info, _machine_info.version_words,
    "install ISO", [("JJP full-install ISOs", "*.iso")],
    "a Jersey Jack full-install ISO")
_code_watch.register_source(
    "jjp", _machine_info.SUPPORT_PAGE, _machine_info.parse_support_page,
    pages=_machine_info.PAGES, page_words="JJP's support pages")

# My machines' Get button (PAD-2446)
from ...core import maker_downloads as _maker_downloads  # noqa: E402
_maker_downloads.register("jjp", _machine_info.parse_code_files,
                          _machine_info.HOSTS)
