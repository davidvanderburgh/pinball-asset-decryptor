"""Spooky Pinball manufacturer plugin."""

import os

from ...core.registry import (Capabilities, Game, InputSpec, Manufacturer,
                              PartitionImages, Prerequisite)
from ...core.usb_update import UsbUpdate, pick_name
from .formats import GENERATED_DIRS, card_update_game, detect_game as _detect_game
from .games import GAME_DB, P3_GAMES, PINHECK_INSTALL, USB_NAMING_BY_FORMAT
from .pipeline import ExtractPipeline, WritePipeline


# Total Nuclear Annihilation ships .pkg files encrypted with an AES-256
# key that hasn't been recovered yet.  Every other Spooky title is
# decryptable in some form (.pkg with a known key, plain tar.gz, or via
# the Clonezilla restore image route).
_UNSUPPORTED_REASONS = {
    "total_nuclear": "AES-256-CBC key unknown - no Clonezilla image available either",
}

_GAMES = tuple(sorted(
    (Game(
        key=k,
        display=info["display"],
        manufacturer_key="spooky",
        supported=(k not in _UNSUPPORTED_REASONS),
        unsupported_reason=_UNSUPPORTED_REASONS.get(k, ""),
    ) for k, info in GAME_DB.items()),
    key=lambda g: g.display.lower(),
))



# PAD-2134: why a pinHeck game has no attract flipper sounds
PINHECK_NO_ATTRACT = ("This game reads its flipper buttons in a way PAD cannot follow in attract mode, so it cannot "
                      "play sounds on them there.")

_SAVED_CARDS = {}


def _saved_card(path):
    """Whether *path* is a saved card of a pinHeck game, remembered per file (the Write tab asks on every change)."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    stamp = (os.path.abspath(path), st.st_mtime_ns, st.st_size)
    if stamp not in _SAVED_CARDS:
        _SAVED_CARDS.clear()
        _SAVED_CARDS[stamp] = _detect_game(path) is not None
    return _SAVED_CARDS[stamp]


class SpookyManufacturer(Manufacturer):
    key = "spooky"
    display = "Spooky Pinball"
    games = _GAMES
    # PAD-2734: most run from an SSD; the games on an SD card keep no logs
    logs_medium_noun = "SSD or SD card"
    logs_target_kind = "ssd"
    capabilities = Capabilities(
        card_logs=True,             # PAD-2734
        # PAD-2426: the ISOs and most ZIPs are Clonezilla backups, and Rick and
        # Morty is a bare ext4 filesystem
        partition_explorer=True,
        # PAD-2504: Flash makes that card from the update; flash_offered() keeps it to those games, as the rest
        # update from a USB stick
        flash_image=True,
        # PAD-2439: the pinHeck games run from a FAT SD card, which "Save card
        # as image" copies and Extract then opens
        read_card_image=True,
        extract=True, write=True, modpack=True, apply_delta=False, iso=True,
        mod_transfer=True,
        # PAD-2125: Looney Tunes' Godot screens as a Godot editor project
        # (off by default: recovering the pack adds minutes)
        extract_categories=(("godot", "Godot project", False),),
        extract_categories_extra=True,
        # PAD-2159: the Text tab.  Looney Tunes: its Godot scenes and
        # scripts (plugins/stern/godot_text.py).  The Unity titles: the text
        # boxes in their scenes, and the lines their code puts on screen
        # (spooky/unity_text.py).  A scene line may grow; a code line is
        # edited in place, so it is marked fixed.  The pinHeck DMD titles
        # (Rob Zombie, AMH, Domino's, Jetsons) get no rows: their text is
        # drawn by PIC32 firmware Write cannot rebuild.
        replace_text=True,
        translate=True,
        # PAD-2160: the Scenes tab lays out Looney Tunes' Godot scenes
        godot_scenes=True,
        # Looney Tunes (Godot); the other titles' projects have none
        animated_pictures=True,
        replace_audio=True,
        transcribe=True,  # PAD-2360: the words as each sound's comment
        audio_level_offset=True, audio_level_at_staging=True,  # PAD-2124
        # Spooky games ship their video as loose files inside the archive,
        # and Write re-packs the folder as it finds it, so those round-trip
        # as-is (the same loose-file path Replace-Audio already uses).  What
        # doesn't is the engine derivatives Extract generates — see
        # video_slot_dirs().
        replace_video=True,
        # PAD-2158: pictures.  The loose ones a game ships round-trip like
        # its video.  A Unity title's textures live inside its .assets
        # files: Extract writes each out as a PNG under
        # _extracted_assets/textures/ and Write puts an edited one back
        # into its Texture2D (unity.apply_texture_edits).  A Godot title's
        # (Looney Tunes) are .ctex files in the PCK inside main.x86_64,
        # put back by godot.apply_pck_texture_edits.  See
        # image_slot_dirs() for what stays out.
        replace_image=True,
        # PAD-2127: "Check card…" and "Best quality…" on the Video tab read
        # the shipped clips with a clips-only Extract (extract_videos).
        video_quality_report=True,
        video_source_search=True,
        # Emulate tab (PAD-266): run a game's update on this PC against the
        # emulated Warden board in tools/spooky_emu.  Beetlejuice only so
        # far; the tab lists the games it runs.
        emulate_spooky=True,
        # Multi-boot (PAD-980): the Multi-boot tab with its Spooky backend - one
        # update of the title's own kind whose main.x86_64 is a launcher with a
        # boot menu, carrying the stock build whole and the others' differences
        # (tools/spooky_emu/mkspkmulti.py, MULTIBOOT.md).  The Linux titles only:
        # the pinHeck games cannot run a menu (MULTIBOOT.md).
        multiboot=True,
        # Custom modes (PAD-1417): the Modes tab's Spooky editor - mode files PAD's runtime
        # runs inside the Unity, Godot, P-ROC and pinHeck titles (tools/spooky_emu/modes), built into the
        # update.  Not Total Nuclear Annihilation or America's Most Haunted (custom_modes.NO_MODES).
        spooky_modes=True,
        # Default Settings tab (PAD-2140): Rick and Morty and Alice Cooper keep
        # their factory settings and high-score names in SkeletonGame's YAML
        # templates, as American Pinball's games do (plugins/spooky/settings.py).
        settings_editor=True,
        # PAD-2126: Auto-name music.  Rob Zombie's songs come out code-named
        # (SFX/_FZ/ZAA.wav ... ZAJ.wav) and AcoustID knows several of them;
        # Alice Cooper's file names already say the song, so those get no
        # comment (musicid._name_has_title).
        music_id=True,
    )
    input_spec = InputSpec(
        label="Spooky game files",
        extensions=(".pkg", ".ed", ".scooby", ".beetlejuice", ".looney",
                    ".iso", ".zip", ".img"),
    )
    card_image_ext = ".img"
    direct_medium_noun = "SD card"
    direct_target_kind = "sd_card"
    read_card_help = ("Copies the whole card into one .img file: a backup you can extract from or open in the "
                      "Partition Explorer. For Rob Zombie, America's Most Haunted, Domino's and Jetsons, "
                      "which run from an SD card. Nothing on the card changes.")
    # PAD-2504: Build / flash, for the games that run from an SD card
    flash_phases = ("Make card", "Write card", "Verify card", "Flush")
    flash_skip_verify = True
    flash_full_check = "card"
    flash_name_suffix = ""
    write_build_noun = "an update"
    flash_button_tip = ("Builds the update and writes the whole game onto its SD card, or writes an update you "
                        "already have. The card is erased. Windows asks for permission when the write starts.")
    flash_dialog_title = "Build / flash SD card"
    flash_header = "Build an update and/or write one onto the game's SD card"
    flash_section_label = "Write an update onto the SD card"
    flash_safety_text = ("⚠ The whole SD card is erased. Check that you picked the right one, and save a copy of "
                         "the original card first.")
    flash_confirm_verb = "write the game onto it"
    flash_image_filetypes = (("Update ZIP or saved SD card", "*.zip *.img"),
                             ("All files", "*.*"))
    partition_images = PartitionImages(
        extensions=(".iso", ".zip", ".img", ".raw"),
        noun="game file", label="Spooky game ISOs, ZIPs and disk images",
        field="Game File",
        hint="A game ISO or ZIP, or a disk image (.img, .raw)",
        sub="Browse a Spooky game ISO or ZIP, or a disk image: see its "
            "partitions and files, preview pictures and text, and extract "
            "any file or folder.",
    )
    # Spooky flows: Extract = Detect → Decrypt → Checksums → Done.
    # Write     = Detect → Scan → Repack → Done.
    extract_phases = ("Detect", "Decrypt", "Checksums", "Done")
    write_phases = ("Detect", "Scan", "Repack", "Done")
    # Host-side gpg + ffmpeg are used directly via subprocess; the WSL
    # tools are only needed for Clonezilla .iso/.zip extraction.
    prerequisites = (
        Prerequisite(name="faster-whisper", where="host",
                     probe="python:faster_whisper",
                     reason="Auto-name call-outs: the spoken words as each "
                            "sound's comment",
                     install_hint="pip install faster-whisper"),
        Prerequisite(name="gpg", where="host",
                     probe="gpg --version",
                     reason="UM/H78 .pkg decrypt + Beetlejuice signing",
                     install_hint="winget install --id GnuPG.GnuPG"),
        Prerequisite(name="ffmpeg", where="host",
                     probe="ffmpeg -version",
                     reason="Audio resampling + P3 VID-to-MP4 conversion",
                     install_hint="winget install --id Gyan.FFmpeg"),
        Prerequisite(name="partclone", where="wsl",
                     probe="command -v partclone.ext4",
                     reason="Clonezilla restore image extraction",
                     install_hint="apt-get install partclone (in WSL)"),
        Prerequisite(name="debugfs", where="wsl",
                     probe="command -v debugfs",
                     reason="ext4 filesystem extraction",
                     install_hint="apt-get install e2fsprogs (in WSL)"),
        Prerequisite(name="zstd", where="wsl",
                     probe="command -v zstd",
                     reason="zstd-compressed Clonezilla images (BJ, LT)",
                     install_hint="apt-get install zstd python3-zstandard (in WSL)"),
    )

    # PAD-2159: Looney Tunes' text comes from the Godot project, which
    # Extract writes only when its box is ticked
    text_empty_hint = ("Extract again to read the game's text. For Looney "
                       "Tunes, tick Godot project first.")

    def game_words(self, assets_dir):
        from ..stern.godot_text import ScriptWords
        return ScriptWords(assets_dir)

    def open_partition_image(self, path):
        from ...core.clonezilla_image import BackupImage
        return BackupImage(path, read_only="", fat=True)

    def write_name_for(self, original_path, name):
        # PAD-2439: Write builds the game's update ZIP from a saved card too
        stem, ext = os.path.splitext(name)
        if (original_path or "").lower().endswith(".img") and ext.lower() == ".img":
            return stem + ".zip"
        return name

    def ensure_text_manifest(self, assets_dir, log_cb=None):
        from . import unity_text
        if unity_text.find_data_dir(assets_dir):
            return unity_text.ensure_manifest(assets_dir, log_cb)
        from ..stern import godot_text
        return godot_text.ensure_manifest(assets_dir, log_cb)

    def video_variants_offer(self, assets_dir, rels):
        # PAD-2135: random clips, kept with the title's modes (plugins/mode_clips.py); the runtimes of Unity,
        # Godot and Rick and Morty pick one each time the game plays the clip
        from .. import mode_clips as MC
        from . import custom_modes as SM
        try:
            why = SM.clips_refusal(SM.label_for_extract(assets_dir))
        except Exception:                                   # noqa: BLE001 - a project the reader cannot place
            why = SM.CLIPS_NO_TITLE
        return MC.offer(rels, why, _unity_clip_why)

    def sound_modes_offer(self, assets_dir, rels):
        # PAD-2134: music modes and the sound options, kept with the title's modes (plugins/mode_sounds.py);
        # the Unity, Godot and P-ROC runtimes swap the sound the game plays
        from .. import mode_sounds as MS
        from . import custom_modes as SM
        try:
            label = SM.label_for_extract(assets_dir)
        except Exception:                                   # noqa: BLE001 - a project the reader cannot place
            label = ""
        why = SM.sounds_refusal(label)
        port = SM.load_port(label) if label and not why else None
        if port and SM.mk().engine(port) == "pinheck":
            # parity: pinHeck has no operator page and reads its cabinet buttons off a shift register
            o = MS.offer(rels, why, port=port, project=assets_dir,
                         attract_why=PINHECK_NO_ATTRACT,
                         picks="the musicmode line in the title's title.cfg (your first mode unless you change it)")
            o["shot_modes"] = [MS.ANY_MODE] if o.get("shot_modes") else []
            return o
        return MS.offer(rels, why, port=port, project=assets_dir,
                        picks="the MUSIC MODE row on PAD's page of the operator menu")

    def video_slot_dirs(self, assets_dir):
        """Scan the tree the game shipped, not the scratch Extract generated.

        Every video a Spooky game ships is a loose file inside the archive,
        and Write re-packs the folder as it finds it, so all of them
        round-trip: Halloween alone carries 242 loose ``.webm`` under
        ``assets/dmd/animations/``.  What we wrote into the folder on Extract
        (``_extracted_assets/``, the raw PCK dump in ``_pck_contents/``) is
        scoped out, with one exception: a Unity title's own clips
        (``_extracted_assets/video/``, Scooby-Doo's 458 VideoClips), which
        Write puts back through ``unity.apply_video_edits`` (PAD-2203).  The
        Godot / P3 derivatives still have no way back.

        This replaces an extension filter (``.ogv`` only) that had it exactly
        backwards: the only ``.ogv`` in an extract is a *derivative* Godot
        copy, so the filter surfaced the dead ends and hid every shipped
        ``.webm`` — which is why Halloween showed audio slots and no video
        ones at all (PAD-79).
        """
        if not assets_dir or not os.path.isdir(assets_dir):
            return None
        try:
            names = sorted(os.listdir(assets_dir))
        except OSError:
            return None
        if not any(n in GENERATED_DIRS for n in names):
            return None            # nothing of ours in there — scan it all
        roots = self._shipped_dirs(assets_dir, names)
        # PAD-2203: a Unity title's clips live inside its .assets files
        # (Scooby-Doo: 458 of them, none loose).  Extract writes each out
        # under _extracted_assets/video/ and Write puts a replaced one back
        # (unity.apply_video_edits), so those are slots too.
        from . import unity, unity_text
        vid = os.path.join(assets_dir, "_extracted_assets", unity.VIDEOS_DIR)
        if os.path.isdir(vid) and unity.has_video_slots(
                assets_dir, unity_text.find_data_dir(assets_dir)):
            roots.append(vid)
        return roots

    @staticmethod
    def _shipped_dirs(assets_dir, names):
        return [os.path.join(assets_dir, n) for n in names
                if n not in GENERATED_DIRS
                and os.path.isdir(os.path.join(assets_dir, n))]

    def animation_frames(self, assets_dir):
        from ...core import godot_flipbooks
        return godot_flipbooks.frames_of(assets_dir, "_pck_contents", "_extracted_assets/textures", lambda name: name)

    def image_slot_dirs(self, assets_dir):
        """The shipped tree, as for video, plus the textures folder.

        The texture pictures are the one derivative Write feeds back
        (PAD-2158): into their .assets file on a Unity title, into the PCK
        inside main.x86_64 on a Godot one (Looney Tunes).  Everything else
        Extract writes (decoded audio and video, P3 derivatives, the raw
        PCK dump) has no way back, so it stays out of the list.
        """
        if not assets_dir or not os.path.isdir(assets_dir):
            return None
        try:
            names = sorted(os.listdir(assets_dir))
        except OSError:
            return None
        if not any(n in GENERATED_DIRS for n in names):
            return None
        roots = self._shipped_dirs(assets_dir, names)
        from .unity import TEXTURES_DIR
        tex = os.path.join(assets_dir, "_extracted_assets", TEXTURES_DIR)
        if os.path.isdir(tex):
            roots.append(tex)
        # an empty list would mean "scan everything"; a missing folder
        # lists nothing
        return roots or [tex]

    def detect(self, path):
        gf = _detect_game(path)
        if gf is None:
            return None
        # Clonezilla images don't yield a game_key from format detection alone;
        # fall back to the partition-name detector for a friendlier badge.
        if gf.format_type == "clonezilla":
            try:
                from .clonezilla import (PARTITION_GAME_KEY,
                                         detect_clonezilla_game)
            except ImportError:
                return None
            part_key, _ = detect_clonezilla_game(path)
            if part_key is None:
                return None
            game_key = PARTITION_GAME_KEY.get(part_key, part_key)
            info = GAME_DB.get(game_key)
            if info is None:
                return None
            return Game(key=game_key, display=info["display"],
                        manufacturer_key="spooky", notes="Clonezilla image")

        if gf.game_key is None:
            return None
        info = GAME_DB.get(gf.game_key)
        if info is None:
            return None
        notes = ""
        if gf.format_type == "aes_pkg":
            notes = "AES-encrypted (key unknown)"
        return Game(key=gf.game_key, display=info["display"],
                    manufacturer_key="spooky", notes=notes)

    def make_extract_pipeline(self, input_path, output_dir,
                              log_cb, phase_cb, progress_cb, done_cb,
                              extract_categories=None):
        return ExtractPipeline(
            input_path, output_dir,
            log_cb, phase_cb, progress_cb, done_cb,
            extract_categories=extract_categories,
        )

    def extract_videos(self, image_path, out_dir, log=None, progress=None,
                       cancel=None):
        """The Extract with only the shipped clips (PAD-2127)."""
        from ...core.image_videos import run_extract
        return run_extract(
            lambda *cbs: ExtractPipeline(image_path, out_dir, *cbs,
                                         videos_only=True),
            log=log, progress=progress, cancel=cancel)

    def plays_project(self, original_path):
        return None                 # PAD-2770: pipeline.py WritePipeline._hand_over

    def make_write_pipeline(self, original_path, assets_dir, output_path,
                            log_cb, phase_cb, progress_cb, done_cb):
        return WritePipeline(
            original_path, assets_dir, output_path,
            log_cb, phase_cb, progress_cb, done_cb,
        )

    def flash_offered(self, image_path):
        # parity: only the pinHeck games run from an SD card; Spooky's other games update from a USB stick
        ext = os.path.splitext(image_path or "")[1].lower()
        if ext == ".zip":
            return card_update_game(image_path) is not None
        return ext == ".img" and _saved_card(image_path)

    def flash_needs_bytes(self, image_path):
        from .flash import card_bytes
        return card_bytes(image_path)

    def make_flash_pipeline(self, image_path, device_path,
                            log_cb, phase_cb, progress_cb, done_cb, verify=True, full_check=False):
        from .flash import FlashCardPipeline
        return FlashCardPipeline(image_path, device_path, log_cb, phase_cb, progress_cb, done_cb,
                                 verify=verify, full_check=full_check)

    #: the dated names Spooky's machines take, by format or extension:
    #: (pattern, one of Spooky's own)
    _USB_DATED = {
        "rm_pkg": (r"rm-gamecode-\d{8}[a-z]?\.pkg", "rm-gamecode-20220902.pkg"),
        ".ed": (r"v?\d{4}(\.\d\d){2,3}\.ed", "2026.07.15.ed"),
        ".scooby": (r"v?\d{4}(\.\d\d){2,3}\.scooby", "v2025.12.01.09.scooby"),
        ".beetlejuice": (r"v?\d{4}(\.\d\d){2,3}\.beetlejuice", "v2026.09.15.11.beetlejuice"),
        ".looney": (r"v?\d{4}(\.\d\d){2,3}\.looney", "2025.10.08.looney"),
        "tar_gz": (r"tcm-.*\.pkg", "tcm-1_21.pkg"),
    }

    def usb_update(self, output_path, original_path):
        found = _detect_game(output_path)
        if found is None or found.game_key is None:
            found = (_detect_game(original_path) if original_path else None) or found
        if found is None:
            return UsbUpdate(output_path, why="PAD can't tell which game this update is for. Pick the game's own "
                                              "update file on the Extract tab, then try again.")
        if found.game_name in P3_GAMES or found.format_type == "plain_zip":
            return UsbUpdate(output_path, why="This game runs from its own SD card, not a USB stick. Build / flash SD "
                                              "card on the Write tab writes the update onto it.")
        steps = ("Plug the stick into the machine and follow the update on its screen.",)
        exact = USB_NAMING_BY_FORMAT.get(found.format_type)
        if exact and "YYYY" not in exact:
            return UsbUpdate(output_path, exact, steps=steps)
        # Scooby-Doo's game looks for *.scooby; the others are only known by
        # the names Spooky gives them
        names, like = self._USB_DATED.get(found.ext) or self._USB_DATED.get(found.format_type) or ("", "")
        return UsbUpdate(output_path, (pick_name(names, output_path, original_path) if names else "")
                         or os.path.basename(output_path), takes=r".*\.scooby" if found.ext == ".scooby" else names, like=like, steps=steps)

    def extract_input_help(self):
        return ("Extract a Spooky game file (.pkg, .ed, .scooby, "
                ".beetlejuice, .looney), a Clonezilla restore image "
                "(.iso / .zip), or a saved SD card (.img) of Rob Zombie, "
                "America's Most Haunted, Domino's or Jetsons.")

    def write_install_help(self):
        return ("Most games:\n"
                "1. Copy the output file to the root of a USB drive.\n"
                "2. Use the per-game USB naming convention reported in the "
                "log (e.g. rm-gamecode-YYYYMMDD.pkg, vYYYY.MM.DD.HH.scooby).\n"
                "3. Insert USB into the machine and follow on-screen prompts.\n"
                "\n" + PINHECK_INSTALL)


# My machines (PAD-2128): a Spooky machine is the code file or base image it
# runs, and Spooky's game-support page says when a newer build is out.
#: PAD-2203: why a clip stored inside a Unity title's data cannot take random clips
UNITY_CLIP_NO_RANDOM = ("Random clips work only on the game's own clip files. This clip is stored inside the "
                        "game's data, so it takes one replacement.")


def _unity_clip_why(rel):
    """Random clips pick a file each time the game opens one; a Unity
    VideoClip is read out of resources.resource, never opened by name."""
    return UNITY_CLIP_NO_RANDOM if rel.replace("\\", "/").startswith("_extracted_assets/") else ""


from ...core import machine_kinds as _machine_kinds  # noqa: E402
from . import machine_info as _machine_info  # noqa: E402
_machine_kinds.register(
    "spooky", "Spooky Pinball", _machine_info.identify, _machine_info.titles(),
    _machine_info.version_words, "code file",
    [("Spooky code and images",
      "*.pkg *.ed *.scooby *.beetlejuice *.looney *.iso *.zip")],
    "a Spooky code file or base image", "spooky-file",
    stock=_machine_info.STOCK, page=_machine_info.PAGE,
    parse=_machine_info.parse_code_page,
    page_words="Spooky's game-support page")

# My machines' Get button (PAD-2446)
from ...core import maker_downloads as _maker_downloads  # noqa: E402
_maker_downloads.register("spooky", _machine_info.parse_code_files,
                          _machine_info.HOSTS)
