"""Extract / Write / ISO-extract pipelines for Pinball Brothers `.upd` files.

PB `.upd` files are plain gzip+tar archives — no encryption.
"""

import os
import re
import shutil
import tarfile
import time

from ...core import clonezilla, pad_temp, remote_send_jjp
from ...core.checksums import (CHECKSUMS_FILE, NON_ASSET_DIRS,
                               TRACKING_SIDECARS,
                               generate_checksums, modified_files,
                               note_extract_files, read_checksums)
from ...core.staged_originals import ORIG_DIR
from ...core.text_manifest import RELDIR as TEXT_DIR
from . import remote_access as pb_remote
from . import text as pb_text

#: project folders that are the app's own, never game files to ship
_NOT_GAME_DIRS = frozenset(NON_ASSET_DIRS | {ORIG_DIR, TEXT_DIR})
from ...core.executor import CommandError, create_executor
from ...core.pipeline_base import BasePipeline, PipelineError
from ...core.progress_plan import WRITE_STEPS
from ...core.tar_utils import format_size, safe_member, truncation_hint
from .formats import (detect_assets_game, detect_game, detect_iso_game,
                      update_name_for)
from .games import GAME_DB


# ---------------------------------------------------------------------------
# Extract pipeline (.upd → folder)
# ---------------------------------------------------------------------------

class ExtractPipeline(BasePipeline):
    """Decompress + untar a `.upd` file into the output directory."""

    PLAN_KIND = "pb-extract"
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Unpacking the game", 30),
        ("Taking checksums", 15),
        ("Finishing", 2),
    )

    def __init__(self, upd_path, output_dir,
                 log_cb, phase_cb, progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.upd_path = upd_path
        self.output_dir = output_dir

    def _run(self):
        self._set_phase(0)
        self._log("Detecting game...", "info")
        game_key = detect_game(self.upd_path)
        if game_key is None:
            raise PipelineError("Detect",
                f"Cannot identify game from: {os.path.basename(self.upd_path)}\n\n"
                f"The file does not match any known PB game layout.\n"
                f"Expected internal paths under one of: "
                f"{', '.join(info['internal_dir'] for info in GAME_DB.values())}.")
        info = GAME_DB[game_key]
        self._log(f"Game detected: {info['display']}", "success")
        self._check_cancel()

        os.makedirs(self.output_dir, exist_ok=True)
        self.feed.begin()

        self._set_phase(1)
        self._log("Extracting archive...", "info")

        try:
            with tarfile.open(self.upd_path, "r:gz") as tar:
                members = tar.getmembers()
                total = len(members)
                self._log(f"  {total} entries found.", "info")
                self.feed.plan((m.name, m.size) for m in members if m.isfile())
                for i, m in enumerate(members):
                    self._check_cancel()
                    safe = safe_member(m, self.output_dir)
                    if safe is None:
                        self._log(f"  Skipping unsafe entry: {m.name}", "error")
                        continue
                    tar.extract(safe, self.output_dir, set_attrs=True)
                    if safe.isfile():
                        self.feed.landed(safe.name, final=True)
                    if i % 25 == 0 or i == total - 1:
                        self._progress(i + 1, total, safe.name)
        except (tarfile.TarError, EOFError) as e:
            raise PipelineError("Extract",
                truncation_hint(self.upd_path, e,
                    "Try re-downloading from Pinball Brothers' support portal:\n"
                    "  https://www.pinballbrothers.com/games/<game>/updates/"))
        except OSError as e:
            msg = str(e)
            if "Compressed file ended" in msg or "unexpected end" in msg.lower():
                raise PipelineError("Extract",
                    truncation_hint(self.upd_path, e,
                        "Try re-downloading from Pinball Brothers' support portal."))
            raise PipelineError("Extract", f"Filesystem error: {e}")

        self._log("Archive extracted.", "success")
        self._check_cancel()

        self._set_phase(2)
        self._log("Generating baseline checksums...", "info")
        n = generate_checksums(
            self.output_dir, log_cb=self._log, progress_cb=self._progress)
        pb_text.extract_text(self.output_dir, self._log)

        self._set_phase(3)
        self._log("Done.", "success")
        self._done(True,
            f"{info['display']} extracted successfully.\n\n"
            f"Output: {self.output_dir}\n"
            f"Files:  {n}")


# ---------------------------------------------------------------------------
# Clonezilla ISO extract pipeline
# ---------------------------------------------------------------------------

class IsoExtractPipeline(BasePipeline):
    """Extract game files from a Pinball Brothers Clonezilla ISO."""

    PLAN_KIND = "pb-iso-extract"
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Reading the restore image", 300),
        ("Taking checksums", 15),
        ("Finishing", 2),
    )

    def __init__(self, iso_path, output_dir,
                 log_cb, phase_cb, progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.iso_path = iso_path
        self.output_dir = output_dir
        self.executor = create_executor()

    def _run(self):
        self._set_phase(0)
        self._log("Detecting game from ISO filename...", "info")
        game_key = detect_iso_game(self.iso_path)
        if game_key is None:
            raise PipelineError("Detect",
                f"Cannot identify game from ISO: "
                f"{os.path.basename(self.iso_path)}\n\n"
                f"Recognized filename hints: alien40, queen.")
        info = GAME_DB[game_key]
        iso_cfg = info.get("iso") or {}
        self._log(f"Game detected: {info['display']}", "success")
        self._check_cancel()

        prereq = clonezilla.check_prerequisites(self.executor)
        missing = [(n, m) for n, ok, m in prereq if not ok]
        if missing:
            lines = "\n".join(f"  {n}: {m}" for n, m in missing)
            raise PipelineError("Detect",
                f"Missing prerequisites:\n{lines}\n\n"
                f"On Windows, install in WSL with:\n"
                f"  wsl -u root apt-get install -y e2fsprogs gzip")

        os.makedirs(self.output_dir, exist_ok=True)
        self.feed.begin()

        self._set_phase(1)
        try:
            clonezilla.extract(
                self.iso_path, self.output_dir, self.executor,
                preferred_partition=iso_cfg.get("partition"),
                subtrees=iso_cfg.get("subtrees", ["/game", "/opt/game"]),
                display_name=info["display"],
                log_cb=self._log, progress_cb=self._progress,
            )
        except RuntimeError as e:
            raise PipelineError("Extract", str(e))
        except CommandError as e:
            raise PipelineError("Extract", f"Executor error: {e}")

        self._check_cancel()

        self._set_phase(2)
        self._log("Generating baseline checksums...", "info")
        n = generate_checksums(
            self.output_dir, log_cb=self._log, progress_cb=self._progress)
        pb_text.extract_text(self.output_dir, self._log)

        self._set_phase(3)
        self._log("Done.", "success")
        self._done(True,
            f"{info['display']} extracted from Clonezilla ISO.\n\n"
            f"Output: {self.output_dir}\n"
            f"Files:  {n}\n\n"
            f"Scoped to the game subtree(s) — system files and symlinks are "
            f"skipped so Windows Explorer can manage the folder cleanly.")


# ---------------------------------------------------------------------------
# Write pipeline (assets folder → .upd)
# ---------------------------------------------------------------------------

def pb_random_clips(pipe, project, card):
    """PAD-2135: the Video tab's random clips into the title's mode folder (plugins/mode_clips.py), where this
    build and the Modes tab's take them to the machine with the custom modes."""
    from .. import mode_clips as MC
    from ..stern import clip_variants as CV
    from . import custom_modes as CM
    from ...core import staged_modes
    want = CV.load(project)
    label = staged_modes.label_for(CM, card, project)
    if not label:
        if want:
            pipe._log("Random clips: the app has no custom-mode runtime for this game's version, so its clips "
                      "play as they are.", "warning")
        return 0
    n = MC.sync(project, CM.title_dir(label, seed=bool(want)), log=lambda m, lv="info": pipe._log(m, lv))
    if n:
        pipe._log("Random clips go in with this build (%s)." % CM.display_name(label), "info")
    return n


def pb_sounds(pipe, project, card):
    """PAD-2134: the Audio tab's music modes and sound options into the title's mode folder (plugins/mode_sounds.py),
    where this build and the Modes tab's take them to the machine with the custom modes."""
    from .. import mode_sounds as MS
    from . import custom_modes as CM
    from ...core import staged_modes
    want = MS.any_wanted(project)
    label = staged_modes.label_for(CM, card, project)
    if not label:
        if want:
            pipe._log("Music modes and sounds: the app has no custom-mode runtime for this game's version, so its "
                      "sounds play as they are.", "warning")
        return 0
    n = MS.sync(project, CM.title_dir(label, seed=want), log=lambda m, lv="info": pipe._log(m, lv))
    if n:
        pipe._log("Music modes and sounds go in with this build (%s)." % CM.display_name(label), "info")
    return n


def pb_themes(pipe, project, card):
    """PAD-2497: the Themes tab's themes into the title's mode folder (plugins/mode_themes.py), where this build and
    the Modes tab's take them to the machine with the custom modes."""
    from .. import mode_themes as MT
    from . import custom_modes as CM
    from ...core import staged_modes
    want = MT.any_wanted(project)
    label = staged_modes.label_for(CM, card, project)
    if not label:
        if want:
            pipe._log("Themes: the app has no custom-mode runtime for this game's version, so it stays on theme 1.",
                      "warning")
        return 0
    n = MT.sync("pb", label, project, CM.title_dir(label, seed=want), log=lambda m, lv="info": pipe._log(m, lv),
                at=theme_path)
    if n:
        pipe._log("Themes go in with this build (%s)." % CM.display_name(label), "info")
    return n


def theme_path(rel):
    """A project's file as the game names it: from its own folder on the card (``game/abba/``), where it runs."""
    return re.sub(r"^game/[^/]+/", "", rel)


class WritePipeline(BasePipeline):
    """Re-pack assets into a new `.upd`, preserving the original layout."""

    PLAN_KIND = "pb-write"
    PLAN_BEFORE = WRITE_STEPS
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Finding what you changed", 10),
        ("Building the update", 60),
        ("Finishing", 2),
    )

    #: PAD-2770: a core.lay_over.LayOver when the changes are for the emulator: nothing is packed
    lay_over = None

    def __init__(self, original_upd, assets_dir, output_upd,
                 log_cb, phase_cb, progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.original_upd = original_upd
        self.assets_dir = assets_dir
        self.output_upd = output_upd
        self._remote = None
        self._sent = {}
        # PAD-2140: {"settings": {row: value}, "high_scores": {label: {...}}}
        # from the Default Settings tab (app._hand_default_settings)
        self.default_settings = None
        # PAD-2359: what _title_modes finds to put in
        self._overlay, self._carries, self._modes_why = [], "", ""

    def _remote_config(self, game_key):
        """PAD-2157: the project's Remote access choice, when this game can
        take it (plugins/pb/remote_access.py)."""
        try:
            config = pb_remote.config_for(self.assets_dir)
        except pb_remote.RemoteAccessError as e:
            raise PipelineError("Scan", str(e))
        return pb_remote.usable(game_key, config, self._log)

    def _send_record(self, game_key, info):
        """The Send record beside the built update, when it has remote
        access on (a Send needs it to reach the machine again)."""
        rec_dir = remote_send_jjp.set_dir(self.output_upd)
        if not (self._remote and self._remote.get("enabled")):
            shutil.rmtree(rec_dir, ignore_errors=True)
            return
        pb_remote.write_send_record(
            self.output_upd, game_key, info["internal_dir"], self._sent,
            self._remote, self.assets_dir, self.original_upd, self._log)

    def _random_clips(self, card):
        try:
            pb_random_clips(self, self.assets_dir, card)
        except Exception as e:                              # noqa: BLE001 - the update still goes
            self._log("Random clips skipped: %s" % e, "warning")
        try:                                                # PAD-2134: and the Audio tab's music modes and sounds
            pb_sounds(self, self.assets_dir, card)
        except Exception as e:                              # noqa: BLE001 - the update still goes
            self._log("Music modes and sounds skipped: %s" % e, "warning")
        try:                                                # PAD-2497: after the music modes, which a theme can pick
            pb_themes(self, self.assets_dir, card)
        except Exception as e:                              # noqa: BLE001 - the update still goes
            self._log("Themes skipped: %s" % e, "warning")

    def _title_modes(self, changed):
        """PAD-2359: the title's custom modes, random clips and sounds, as the members the Modes tab's update has, into
        ``self._overlay`` (``[(member, file or None for a folder, mode)]``). They are stamped for the game program
        this build carries, so text and settings written into it stay. ``self._carries`` says what went in,
        ``self._modes_why`` why nothing did."""
        from ...core import staged_modes, title_buttons
        from . import custom_modes as CM
        from . import video_modes as PV
        self._overlay, self._carries, self._modes_why = [], "", ""
        self._random_clips(self.original_upd)              # PAD-2135
        try:
            label = staged_modes.label_for(CM, self.original_upd, self.assets_dir)
            title_buttons.sync("pb_modes", CM, label, self.assets_dir, log=self._log)      # PAD-2373
            if not label or not staged_modes.anything(CM, label):
                return
            self._log("Adding the custom modes...", "info")
            port, tmp = CM.load_port(label), os.path.join(self._scratch(), "modes")
            os.makedirs(tmp)
            internal = GAME_DB[detect_assets_game(self.assets_dir) or port["game"]]["internal_dir"].strip("/")
            stock = CM.program_of(self.original_upd)
            if stock is None:                           # a restore image, or a delta without the program
                own = os.path.join(self.assets_dir, *internal.split("/"), "pinprog")
                with open(own, "rb") as f:
                    stock = f.read()
            if "%016x" % CM.mk().fnv64(stock) != port["prog_fnv"]:
                raise ValueError("the game program is not %s's own" % CM.display_name(label))
            progs = {}
            for prog in ("pinprog", "vidprog"):
                path = changed.get("%s/%s" % (internal, prog))
                if path:
                    with open(path, "rb") as f:
                        progs[prog] = f.read()
            vm, upd = os.path.join(tmp, "vm"), os.path.join(tmp, "pbmodes.upd")
            cfg = CM.stage(label, vm, folder=staged_modes.pack_folder(CM, label, tmp, log=self._log, project=self.assets_dir, **staged_modes.word_timing(self)))
            CM.retarget(cfg, stock, progs.get("pinprog", stock))
            if CM.is_fast(label):
                PV.write_fast_update(vm, self.original_upd, upd, progs=progs)
            else:
                PV.write_update(vm, port["game"], progs.get("pinprog", stock), upd)
            with tarfile.open(upd, "r:gz") as tf:
                for i, m in enumerate(tf):
                    path = None
                    if m.isfile():
                        path = os.path.join(tmp, "m%05d" % i)
                        with open(path, "wb") as f:
                            shutil.copyfileobj(tf.extractfile(m), f)
                    self._overlay.append((m.name.rstrip("/"), path, m.mode))
            self._carries = staged_modes.carries(CM, label)
            self._log("  %s: %s" % (CM.display_name(label), self._carries), "success")
        except Exception as e:                          # noqa: BLE001 - the update still goes
            self._overlay = []
            self._modes_why = ("Your custom modes, attract items, random clips, themes and sounds are not in this build. "
                               "Fix this first: %s" % e)
            self._log(self._modes_why, "warning")

    def _add_overlay(self, dst, prefix=""):
        """The members :meth:`_title_modes` made, at the end of the open tar *dst*."""
        for name, path, mode in self._overlay:
            m = tarfile.TarInfo(prefix + name)
            m.mode, m.mtime = mode, int(time.time())
            m.uname = m.gname = "root"
            if path is None:
                m.type = tarfile.DIRTYPE
                dst.addfile(m)
                continue
            m.size = os.path.getsize(path)
            with open(path, "rb") as f:
                dst.addfile(m, f)
            self._sent[name] = (path, mode)

    def _also(self):
        """The finish message's lines about the custom modes."""
        return (("Also in it: %s\n" % self._carries) if self._carries else "") + (
            "\n%s\n" % self._modes_why if self._modes_why else "")

    def _run(self):
        self._set_phase(0)
        self._log("Detecting game...", "info")
        if self.original_upd.lower().endswith(".iso"):
            return self._run_from_iso()
        game_key = detect_game(self.original_upd)
        if game_key is None:
            raise PipelineError("Detect",
                f"Cannot identify game from: "
                f"{os.path.basename(self.original_upd)}.")
        info = GAME_DB[game_key]
        self._log(f"Game: {info['display']}", "success")
        self._check_cancel()

        if not os.path.isdir(self.assets_dir):
            raise PipelineError("Detect",
                f"Assets folder not found: {self.assets_dir}")

        self._set_phase(1)
        self._log("Scanning for modified files...", "info")
        baseline = read_checksums(self.assets_dir)
        if not baseline:
            raise PipelineError("Scan",
                f"No baseline checksums found in:\n  {self.assets_dir}\n\n"
                f"Run the Extract tab first to create them.")

        changed = {rel: os.path.join(self.assets_dir, rel)
                   for rel in modified_files(self.assets_dir, baseline)}
        changed = self._with_text(changed)
        self._remote = None if self.lay_over is not None else self._remote_config(game_key)

        if changed:
            self._log(f"  {len(changed)} modified file(s):", "info")
            for rel in sorted(changed)[:25]:
                self._log(f"    {rel}", "info")
            if len(changed) > 25:
                self._log(f"    ... and {len(changed) - 25} more", "info")
        self._title_modes(changed)
        if self.lay_over is not None:
            return self._hand_over(changed, self._find_extra_files({r.replace("\\", "/") for r in baseline}))
        if not changed and not self._overlay:
            self._log("  No modified files found.", "info")
            self._log("  The output `.upd` will be a byte-for-byte rebuild of "
                      "the original (useful as a smoke test).", "info")

        self._check_cancel()

        self._set_phase(2)
        self._log(f"Building {os.path.basename(self.output_upd)}...", "info")
        try:
            os.makedirs(os.path.dirname(self.output_upd) or ".", exist_ok=True)
            self._repack(changed)
            self._send_record(game_key, info)
        except (tarfile.TarError, OSError) as e:
            raise PipelineError("Repack", f"Repack failed: {e}")

        self._check_cancel()

        self._set_phase(3)
        size = os.path.getsize(self.output_upd)
        self._log(f"  Output size: {format_size(size)}", "info")
        self._log("Done.", "success")

        msg = (f"{info['display']} update file built successfully.\n\n"
               f"Output: {self.output_upd}\n"
               f"Modified files: {len(changed)}\n{self._also()}\n"
               f"Copy to a FAT32 USB drive and insert it into the machine "
               f"to install.")
        self._done(True, msg)

    def run(self):
        try:
            return super().run()
        finally:
            tmp = getattr(self, "_text_tmp", None)
            if tmp and self.lay_over is not None:       # the rig reads the files in it: gone when the start is over
                self.lay_over.at_end.append(lambda: shutil.rmtree(tmp, ignore_errors=True))
            elif tmp:
                shutil.rmtree(tmp, ignore_errors=True)

    def _hand_over(self, changed, extras=()):
        """PAD-2770: what the update built otherwise would have that the original has not, into ``self.lay_over``."""
        lay = self.lay_over
        for rel, path in changed.items():
            lay.put(rel, path)
        for rel, path in extras:
            lay.put(rel, path, self._guess_mode(path, rel))
        for name, path, mode in self._overlay:
            if path is None:
                lay.folder_entry(name, mode)
            else:
                lay.put(name, path, mode)
        lay.changed = len(changed)
        if self._modes_why:
            lay.notes.append(self._modes_why)
        self._done(True, "")

    def _with_text(self, changed):
        """PAD-1732: *changed* plus each game program with edited Text-tab
        lines, patched into a scratch copy (the project keeps the original
        program, so its checksum and the next edit start from it)."""
        if pb_text.text_edits(self.assets_dir):
            self._log("Applying text edits...", "info")
            patched = pb_text.patched_programs(
                self.assets_dir, self._scratch(), self._log)
            changed = dict(changed, **patched)
        return self._with_defaults(changed)

    def _scratch(self):
        if not getattr(self, "_text_tmp", None):
            self._text_tmp = pad_temp.mkdtemp(prefix="pad_pbtext_")
        return self._text_tmp

    def _with_defaults(self, changed):
        """PAD-2140: *changed* plus the game program with the Default
        Settings tab's factory defaults and high-score names written in, on
        top of any Text-tab edits (plugins/pb/settings.py)."""
        ds = self.default_settings or {}
        values, names = ds.get("settings") or {}, ds.get("high_scores") or {}
        if not (values or names):
            return changed
        from . import settings as pb_settings
        try:
            n, files = pb_settings.bake(self.assets_dir, values, names,
                                        self._log, programs=changed)
        except (ValueError, OSError) as e:
            self._log("  ! Couldn't write the default settings (%s); the "
                      "build keeps the game's own." % e, "warning")
            self.default_settings = None    # not in this build (app._on_done)
            return changed
        out = dict(changed)
        for rel, data in files.items():
            dst = os.path.join(self._scratch(), "defaults",
                               rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as f:
                f.write(data)
            out[rel] = dst
        return out

    def _changed_files(self):
        """``{rel: abs path}`` of every extracted file that differs from its
        extract-time checksum."""
        baseline = read_checksums(self.assets_dir)
        if not baseline:
            raise PipelineError("Scan",
                f"No baseline checksums found in:\n  {self.assets_dir}\n\n"
                f"Run the Extract tab first to create them.")
        changed = {rel: os.path.join(self.assets_dir, rel)
                   for rel in modified_files(self.assets_dir, baseline)}
        return changed

    def _run_from_iso(self):
        """PAD-1731: Write from a Clonezilla restore .iso extract (Queen,
        Alien).  A restore image can't be rebuilt, but the machine's GAME
        UPDATE installs any ``pb*.upd`` on a USB drive by unpacking it over
        the game (the factory's own delta updates, Queen's pbq0210G.upd, are
        just that: a gzip tar of the changed ``./game/queen/...`` files).  So
        the build is a delta ``.upd`` carrying the changed files alone."""
        game_key = (detect_assets_game(self.assets_dir)
                    or detect_iso_game(self.original_upd))
        if game_key is None:
            raise PipelineError("Detect",
                f"Cannot identify the game of {self.assets_dir}: it holds "
                f"none of the game folders a Pinball Brothers restore image "
                f"has ({', '.join(i['internal_dir'] for i in GAME_DB.values())}).")
        info = GAME_DB[game_key]
        self._log(f"Game: {info['display']} (from a Clonezilla restore "
                  f"image)", "success")
        if not os.path.isdir(self.assets_dir):
            raise PipelineError("Detect",
                f"Assets folder not found: {self.assets_dir}")
        folder, name = os.path.split(self.output_upd)
        self.output_upd = os.path.join(folder, update_name_for(name, game_key))
        self._check_cancel()

        self._set_phase(1)
        self._log("Scanning for modified files...", "info")
        changed = self._with_text(self._changed_files())
        self._remote = None if self.lay_over is not None else self._remote_config(game_key)
        self._title_modes(changed)
        if self.lay_over is not None:
            return self._hand_over(changed)
        if not changed and not self._overlay and self._remote is None:
            raise PipelineError("Scan", self._modes_why or
                "No modified files found: nothing to put in the update.\n\n"
                "Replace some audio, images, text or other files first.")
        self._log(f"  {len(changed)} modified file(s):", "info")
        for rel in sorted(changed)[:25]:
            self._log(f"    {rel}", "info")
        if len(changed) > 25:
            self._log(f"    ... and {len(changed) - 25} more", "info")
        self._check_cancel()

        self._set_phase(2)
        self._log("A restore image can't be rebuilt; building a game update "
                  "(.upd) with the changed files instead.", "info")
        self._log(f"Building {os.path.basename(self.output_upd)}...", "info")
        try:
            os.makedirs(os.path.dirname(self.output_upd) or ".", exist_ok=True)
            self._pack_delta(changed)
            self._send_record(game_key, info)
        except (tarfile.TarError, OSError) as e:
            raise PipelineError("Repack", f"Building the update failed: {e}")
        self._check_cancel()

        self._set_phase(3)
        size = os.path.getsize(self.output_upd)
        self._log(f"  Output size: {format_size(size)}", "info")
        self._log("Done.", "success")
        self._done(True,
            f"{info['display']} update file built successfully.\n\n"
            f"Output: {self.output_upd}\n"
            f"Modified files: {len(changed)}\n{self._also()}\n"
            f"It carries only your changed files; the machine keeps the rest "
            f"of its game. Copy it to a FAT32 USB drive and install it with "
            f"GAME UPDATE in the service menu.")

    def _pack_delta(self, changed):
        """Write ``self.output_upd``: a gzip tar laid out like the factory
        updates (``./``, ``./game/``, ``./game/<title>/...``; root-owned,
        directories 0755) holding the *changed* files."""
        dirs = set()
        for rel in changed:
            parts = rel.replace("\\", "/").split("/")[:-1]
            for n in range(1, len(parts) + 1):
                dirs.add("/".join(parts[:n]))
        tmp = self.output_upd + ".part"
        with tarfile.open(tmp, "w:gz", format=tarfile.GNU_FORMAT) as dst:
            root = tarfile.TarInfo("./")
            root.type, root.mode = tarfile.DIRTYPE, 0o755
            dst.addfile(root)
            for d in sorted(dirs):
                m = tarfile.TarInfo("./" + d + "/")
                m.type, m.mode = tarfile.DIRTYPE, 0o755
                m.mtime = int(os.path.getmtime(os.path.join(self.assets_dir, d)))
                dst.addfile(m)
            items = sorted(changed.items())
            for i, (rel, abs_path) in enumerate(items):
                self._check_cancel()
                m = tarfile.TarInfo("./" + rel.replace("\\", "/"))
                m.size = os.path.getsize(abs_path)
                m.mtime = int(os.path.getmtime(abs_path))
                m.mode = self._guess_mode(abs_path, rel)
                with open(abs_path, "rb") as f:
                    dst.addfile(m, f)
                self._sent[rel.replace("\\", "/")] = (abs_path, m.mode)
                self._progress(i + 1, len(items), rel)
            self._add_overlay(dst, "./")
            pb_remote.add(dst, self._remote, os.path.basename(self.output_upd), self._log)
        if self.carry is not None:
            self.carry.tail(tmp)
        os.replace(tmp, self.output_upd)

    def _repack(self, changed):
        with tarfile.open(self.original_upd, "r:gz") as src:
            members = src.getmembers()
            total = len(members)

            orig_paths = {self._norm_member_name(m.name) for m in members}
            sample_name = members[0].name if members else ""
            name_prefix = "./" if sample_name.startswith("./") else ""
            ours = {name for name, _p, _m in self._overlay}

            with tarfile.open(self.output_upd, "w:gz",
                              format=tarfile.GNU_FORMAT) as dst:
                for i, m in enumerate(members):
                    self._check_cancel()

                    rel = self._norm_member_name(m.name)
                    rel_alt = m.name.replace("\\", "/")
                    if rel.rstrip("/") in ours and not m.isdir():
                        continue                    # the custom modes' own comes last (_add_overlay)

                    if m.isfile() and (rel in changed or rel_alt in changed):
                        new_path = changed.get(rel) or changed.get(rel_alt)
                        new_size = os.path.getsize(new_path)
                        new_m = tarfile.TarInfo(name=m.name)
                        new_m.size = new_size
                        new_m.mtime = int(os.path.getmtime(new_path))
                        new_m.mode = m.mode
                        new_m.uid = m.uid
                        new_m.gid = m.gid
                        new_m.uname = m.uname
                        new_m.gname = m.gname
                        new_m.type = m.type
                        with open(new_path, "rb") as f:
                            dst.addfile(new_m, f)
                        self._sent[rel] = (new_path, m.mode)
                    elif m.isfile():
                        f = src.extractfile(m)
                        if f is None:
                            dst.addfile(m)
                        else:
                            dst.addfile(m, f)
                    else:
                        dst.addfile(m)

                    if i % 25 == 0 or i == total - 1:
                        self._progress(i + 1, total, m.name)

                extras = self._find_extra_files(orig_paths)
                if extras:
                    self._log(f"  {len(extras)} new file(s) on disk not in "
                              f"the original — appending to output.", "info")
                    for j, (rel, abs_path) in enumerate(extras):
                        self._check_cancel()
                        member_name = name_prefix + rel
                        new_m = tarfile.TarInfo(name=member_name)
                        new_m.size = os.path.getsize(abs_path)
                        new_m.mtime = int(os.path.getmtime(abs_path))
                        new_m.mode = self._guess_mode(abs_path, rel)
                        new_m.uid = 0
                        new_m.gid = 0
                        new_m.uname = ""
                        new_m.gname = ""
                        new_m.type = tarfile.REGTYPE
                        with open(abs_path, "rb") as f:
                            dst.addfile(new_m, f)
                        self._sent[rel.replace("\\", "/")] = (abs_path, new_m.mode)
                        if j % 25 == 0 or j == len(extras) - 1:
                            self._progress(j + 1, len(extras),
                                           f"appending: {rel}")
                self._add_overlay(dst, name_prefix)
                pb_remote.add(dst, self._remote,
                              os.path.basename(self.output_upd), self._log)
        if self.carry is not None:
            self.carry.tail(self.output_upd)

    @staticmethod
    def _norm_member_name(name):
        return name.lstrip("./").replace("\\", "/")

    def _find_extra_files(self, original_paths):
        extras = []
        for dirpath, dirnames, filenames in os.walk(self.assets_dir):
            if os.path.samefile(dirpath, self.assets_dir):
                # the Text tab's manifest and the app's own folders
                dirnames[:] = [d for d in dirnames
                               if d not in _NOT_GAME_DIRS]
                # callouts.csv, voices.json ... (PAD-2360)
                filenames = [f for f in filenames
                             if f not in TRACKING_SIDECARS]
            for fn in filenames:
                if fn.startswith("."):
                    continue
                abs_path = os.path.join(dirpath, fn)
                if os.path.islink(abs_path):
                    continue
                rel = (os.path.relpath(abs_path, self.assets_dir)
                       .replace("\\", "/"))
                if rel in original_paths:
                    continue
                extras.append((rel, abs_path))
        extras.sort()
        return extras

    @staticmethod
    def _guess_mode(abs_path, rel):
        basename = os.path.basename(rel).lower()
        if basename in {"pinprog", "vidprog"} or basename.endswith(".sh"):
            return 0o755
        try:
            # Windows answers X_OK for every file: no exec bit to read there
            if os.name != "nt" and os.access(abs_path, os.X_OK):
                return 0o755
        except OSError:
            pass
        return 0o644


# ---------------------------------------------------------------------------
# Apply delta (overlay a delta .upd onto an extracted assets folder)
# ---------------------------------------------------------------------------

def is_patch(path, most=400, big=200 << 20):
    """True when the update *path* is one of the factory's small ones (PAD-2364: ABBA 1.45 holds 25 entries, Queen 2.1G
    57), not a whole game of thousands of files. Reads no further than *most* entries."""
    if not path.lower().endswith(".upd") or os.path.getsize(path) > big:
        return False
    try:
        with tarfile.open(path, "r:gz") as tar:
            for n, _member in enumerate(tar):
                if n >= most:
                    return False
    except (tarfile.TarError, OSError, EOFError):
        return False
    return True


def apply_delta(assets_folder, delta_upd_path,
                log_cb=None, progress_cb=None):
    """Untar a delta `.upd` on top of an extracted assets folder.

    Returns ``(overwritten_count, added_count, total_in_delta)``.
    """
    if not os.path.isdir(assets_folder):
        raise ValueError(f"Assets folder does not exist: {assets_folder}")
    if not os.path.isfile(delta_upd_path):
        raise ValueError(f"Delta file not found: {delta_upd_path}")

    if log_cb:
        log_cb(f"Applying delta: {os.path.basename(delta_upd_path)}", "info")

    overwritten = 0
    added = 0
    total = 0
    wrote = []

    with tarfile.open(delta_upd_path, "r:gz") as tar:
        members = tar.getmembers()
        total = len(members)
        if log_cb:
            log_cb(f"  {total} entries in delta.", "info")
        for i, m in enumerate(members):
            safe = safe_member(m, assets_folder)
            if safe is None:
                if log_cb:
                    log_cb(f"  Skipping unsafe entry: {m.name}", "error")
                continue
            target = os.path.join(assets_folder, safe.name)
            existed = os.path.lexists(target)
            tar.extract(safe, assets_folder, set_attrs=True)
            if safe.isfile():
                wrote.append(safe.name)
                if existed:
                    overwritten += 1
                else:
                    added += 1
            if progress_cb and (i % 25 == 0 or i == total - 1):
                progress_cb(i + 1, total, safe.name)

    # card content the pristine-base baseline does not list: the Replace
    # tabs must keep listing a folder only the delta brings (PAD-1193)
    note_extract_files(assets_folder, wrote)
    # a delta with new programs brings new lines: re-read them (typed
    # replacements of lines still there are kept)
    if any(w.rsplit("/", 1)[-1] in pb_text.PROGRAMS for w in wrote):
        pb_text.extract_text(assets_folder, log_cb)
    if log_cb:
        log_cb(f"Delta applied: {added} new file(s), "
               f"{overwritten} overwritten.", "success")
        log_cb("Baseline checksums left untouched — the delta's changes will "
               "be detected as modifications and included in the next "
               "Build update output.", "info")

    return overwritten, added, total
