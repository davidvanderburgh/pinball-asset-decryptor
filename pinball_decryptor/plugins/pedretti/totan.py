"""Extract / Write for Tales of the Arabian Nights Remake updates (PAD-2106).

The remake runs CGC's engine (the one in Cactus Canyon Remake's ``pin``) as
``update/pp`` on a Raspberry Pi, with the same encoded files beside it in
``update/andata/``: ``usb.so`` holds every sound (Cactus Canyon's sound bank
format), ``dtt.so`` every display picture (Cactus Canyon's ``cgc.so`` format
under its own magic, with the picture list baked into ``pp``) and ``i2c.so``
the scripts that play the sounds.  So the Cactus Canyon readers and writers
in ``plugins/cgc`` do the work here.

Extract unzips the update's ``update`` folder as it is, then decodes the
sounds into ``sounds/`` (WAV) and the pictures into ``pictures/`` (PNG).

Write rebuilds ``usb.so`` and ``dtt.so`` from the project's own copies with
the changed sounds and pictures in them, moves the sound scripts on when a
sound's length changed, and builds a full update zip shaped like the
official one.  The machine's USB update copies only ``pp`` and
``andata/{dtt,i2c,usb}.so``; the zip carries the whole folder as the
official one does, and ``dtt.so`` must always travel with the ``pp`` whose
picture list matches it.  Any other file changed by hand in
the project's ``update`` folder goes in as it is.

The Text tab's lines are the program's own (``pp_text``, PAD-2159): Write
edits them into ``update/pp`` in place before it looks for changes, so the
edited ``pp`` travels like any other changed file.

Custom modes (the Modes tab, PAD-2384) go inside the ``pp`` of the update
Write builds, for only that file reaches the machine
(``tools/pedretti_emu/modes/mkpedmodes.py``), and so does the project's video
mode (the Video Modes tab, PAD-2510, ``video_modes.py``) and its score feed (the
Network tab, PAD-2736, ``score_feed.py``).  The project's own ``pp`` never holds them.
"""

import os
import shutil
import zipfile

from ...core import default_settings as DS
from ...core import pad_temp
from ...core.checksums import generate_checksums, modified_files, read_checksums
from ...core.pipeline_base import BasePipeline, PipelineError
from ...core.progress_plan import WRITE_STEPS
from ...core.tar_utils import format_size
from .formats import TOTAN_DISPLAY, totan_root

#: where Extract puts the decoded sounds and pictures
SOUNDS_DIR = "sounds"
PICTURES_DIR = "pictures"
UPDATE_DIR = "update"
_USB = "update/andata/usb.so"
_DTT = "update/andata/dtt.so"
_I2C = "update/andata/i2c.so"
_PP = "update/pp"


def _safe_rel(name):
    """*name* as a safe relative path inside the extract, or ``None``."""
    rel = name.replace("\\", "/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts or ".." in parts or ":" in parts[0] or rel.startswith("/"):
        return None
    return "/".join(parts)


class TotanExtractPipeline(BasePipeline):
    PLAN_KIND = "pedretti-totan-extract"
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Unpacking the game", 60),
        ("Decoding the sounds", 60),
        ("Decoding the pictures", 60),
        ("Taking checksums", 15),
        ("Finishing", 2),
    )

    def __init__(self, zip_path, output_dir,
                 log_cb, phase_cb, progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.zip_path = zip_path
        self.output_dir = output_dir

    def _run(self):
        self._set_phase(0)
        root = totan_root(self.zip_path)
        if root is None:
            raise PipelineError("Detect",
                f"{os.path.basename(self.zip_path)} is not a Tales of the "
                f"Arabian Nights Remake update.")
        self._log(f"Game: {TOTAN_DISPLAY}", "success")
        os.makedirs(self.output_dir, exist_ok=True)
        self.feed.begin()

        self._set_phase(1)
        self._log("Unpacking the update...", "info")
        try:
            with zipfile.ZipFile(self.zip_path) as z:
                members = [i for i in z.infolist()
                           if i.filename.startswith(root + UPDATE_DIR + "/")
                           and not i.is_dir()]
                for n, info in enumerate(members):
                    self._check_cancel()
                    rel = _safe_rel(info.filename[len(root):])
                    if rel is None:
                        self._log(f"  Skipping unsafe entry: {info.filename}",
                                  "error")
                        continue
                    dest = os.path.join(self.output_dir, *rel.split("/"))
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    with z.open(info) as src, open(dest, "wb") as dst:
                        shutil.copyfileobj(src, dst, 1 << 20)
                    self._progress(n + 1, len(members), rel)
        except (zipfile.BadZipFile, EOFError) as e:
            raise PipelineError("Unpack",
                f"The update zip could not be read ({e}). Download it "
                f"again.")
        except OSError as e:
            raise PipelineError("Unpack", f"Filesystem error: {e}")

        from ..cgc import cc_art, cc_usb_audio
        self._set_phase(2)
        self._log("Decoding the sounds...", "info")
        usb = os.path.join(self.output_dir, *_USB.split("/"))
        try:
            sounds = cc_usb_audio.extract_usb_audio(
                usb, os.path.join(self.output_dir, SOUNDS_DIR),
                log_cb=self._log, progress_cb=self._progress)
        except Exception as e:                       # noqa: BLE001
            raise PipelineError("Sounds",
                f"The sounds in {_USB} could not be read: {e}")
        self._log(f"  {sounds} sounds", "info")
        self.feed.kind_done("audio")

        self._set_phase(3)
        pictures = 0
        dtt = os.path.join(self.output_dir, *_DTT.split("/"))
        pp = os.path.join(self.output_dir, *_PP.split("/"))
        if os.path.isfile(dtt) and os.path.isfile(pp):
            self._log("Decoding the display pictures...", "info")
            try:
                pictures = cc_art.extract_art(
                    dtt, pp, os.path.join(self.output_dir, PICTURES_DIR),
                    log_cb=self._log, progress_cb=self._progress)
            except Exception as e:                   # noqa: BLE001
                raise PipelineError("Pictures",
                    f"The pictures in {_DTT} could not be read: {e}")
            self._log(f"  {pictures} pictures", "info")

        self._set_phase(4)
        self._log("Generating baseline checksums...", "info")
        n = generate_checksums(self.output_dir, log_cb=self._log,
                               progress_cb=self._progress)
        # PAD-2159: the program's display text for the Text tab (after the
        # baseline, so text/ is never listed in it)
        from . import pp_text
        pp_text.extract_text(self.output_dir, self._log)
        self._set_phase(5)
        self._log("Done.", "success")
        self._done(True,
            f"{TOTAN_DISPLAY} extracted.\n\nOutput: {self.output_dir}\n"
            f"Files:  {n}\n\n"
            f"Sounds, in \"{SOUNDS_DIR}\": {sounds}\n"
            f"Display pictures, in \"{PICTURES_DIR}\": {pictures}\n\n"
            f"Swap any of them on the Audio and Images tabs, then Write.")


class TotanWritePipeline(BasePipeline):
    #: PAD-2770: a core.lay_over.LayOver when the changes are for the emulator: nothing is packed
    lay_over = None

    PLAN_KIND = "pedretti-totan-write"
    PLAN_BEFORE = WRITE_STEPS
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Finding what you changed", 10),
        ("Building the update", 60),
        ("Finishing", 2),
    )

    def __init__(self, original_zip, assets_dir, output_zip,
                 log_cb, phase_cb, progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.original_zip = original_zip
        self.assets_dir = assets_dir
        self.output_zip = output_zip
        self.default_settings = None    # the Default Settings tab, PAD-2424

    def _path(self, rel):
        return os.path.join(self.assets_dir, *rel.split("/"))

    def _changed(self):
        baseline = read_checksums(self.assets_dir)
        if not baseline:
            raise PipelineError("Scan",
                f"No baseline checksums found in:\n  {self.assets_dir}\n\n"
                f"Run the Extract tab first to create them.")
        return sorted(rel.replace("\\", "/")
                      for rel in modified_files(self.assets_dir, baseline))

    def _modes(self):
        """What the project adds to the game: ``(maker module, custom modes'
        folder or "", port, video mode's data or b"", score feed's settings or
        b"")``, or None with none of them."""
        from . import score_feed
        from . import video_modes as VM
        from .. import padrules_modes as RM
        M = RM.maker("pgm")
        label = M.label_for_extract(self.assets_dir)
        if not label:
            return None
        mk, folder = M.mk(), M.title_dir(label, seed=False)
        if not mk.has_modes(folder):
            folder = ""
        try:
            _slug, video = VM.pack(self.assets_dir, mk, self._log)
        except VM.VideoModeError as e:
            raise PipelineError("Scan", f"{e}. Nothing was written.")
        feed = score_feed.cfg(self.assets_dir)
        if not (folder or video or feed):
            return None
        return mk, folder, M.load_port(label), video, feed

    def _put_settings(self, new, work):
        """The Default Settings tab's picks, into the game program that goes
        in the update.  The project's own copy stays as it is."""
        from . import settings
        with open(new.get(_PP) or self._path(_PP), "rb") as f:
            data = f.read()
        n, baked = settings.put(_PP, data, self)
        if n:
            path = os.path.join(work, "pp_settings")
            with open(path, "wb") as f:
                f.write(baked)
            new[_PP] = path
        return n

    def _put_modes(self, modes, new, work):
        """The modes into the update's own copy of the game program."""
        mk, folder, port, video, feed = modes
        out = os.path.join(work, "pp")
        try:
            n = mk.build(folder, port, new.get(_PP, self._path(_PP)), out,
                         video, feed)
        except (mk.Refused, OSError) as e:
            raise PipelineError("Repack", f"{e}. Nothing was written.")
        new[_PP] = out
        if n:
            self._log(f"  {n} custom mode(s) put into the game program",
                      "success")
        if video:
            self._log("  The video mode put into the game program", "success")
        if feed:
            self._log("  The score feed put into the game program", "success")
        return n

    def _hand_over(self, new, changed):
        """PAD-2770: what the update built otherwise would have that the original has not, into ``self.lay_over``."""
        for rel, path in new.items():
            self.lay_over.put(rel, path)
        self.lay_over.changed = changed
        self._done(True, "")

    def _run(self):
        self._set_phase(0)
        root = totan_root(self.original_zip)
        if root is None:
            raise PipelineError("Detect",
                f"{os.path.basename(self.original_zip)} is not a Tales of "
                f"the Arabian Nights Remake update.")
        self._log(f"Game: {TOTAN_DISPLAY}", "success")
        for rel in (_USB, _PP):
            if not os.path.isfile(self._path(rel)):
                raise PipelineError("Detect",
                    f"The project has no {rel}. Pick the folder you "
                    f"extracted this update into.")

        self._set_phase(1)
        # PAD-2159: the Text tab's edits into update/pp, before the scan
        from . import pp_text
        try:
            n_text = pp_text.apply_text_edits(self.assets_dir, self._log)
        except (OSError, ValueError) as e:
            raise PipelineError("Scan", f"{e}. Nothing was written.")
        if n_text:
            self._log(f"Text: {n_text} line(s) put into the game program",
                      "success")
        self._log("Scanning for changes...", "info")
        changed = self._changed()
        sounds = [r for r in changed if r.startswith(SOUNDS_DIR + "/")
                  and r.lower().endswith(".wav")]
        pictures = [r for r in changed if r.startswith(PICTURES_DIR + "/")
                    and r.lower().endswith(".png")]
        loose = [r for r in changed if r.startswith(UPDATE_DIR + "/")]
        for label, rels in (("sound", sounds), ("picture", pictures),
                            ("other file", loose)):
            if rels:
                self._log(f"  {len(rels)} changed {label}(s)", "info")
                for r in rels[:25]:
                    self._log(f"    {r}", "info")
        modes = self._modes()
        settings = not DS.is_empty(self.default_settings)
        if self.lay_over is None and not (sounds or pictures or loose or modes or settings):
            raise PipelineError("Scan",
                "Nothing has been changed, so there is nothing to put in an "
                "update. Swap a sound or a picture, edit a line of text, "
                "change a default setting, make a custom mode or a video "
                "mode, or turn on the score feed first.")

        self._set_phase(2)
        work = pad_temp.mkdtemp(prefix="pad_totan_")
        try:
            new = self._rebuild(sounds, pictures, work)
            for rel in loose:
                new.setdefault(rel, self._path(rel))
            n_modes = self._put_modes(modes, new, work) if modes else 0
            n_set = self._put_settings(new, work) if settings else 0
            if self.lay_over is not None:
                return self._hand_over(new, len(changed))
            if not new:
                raise PipelineError("Scan",
                    "No default setting was changed, so there is nothing to "
                    "put in an update. The log has the details.")
            self._log(f"Building {os.path.basename(self.output_zip)}...",
                      "info")
            os.makedirs(os.path.dirname(self.output_zip) or ".",
                        exist_ok=True)
            tmp = self.output_zip + ".part"
            try:
                self._write_zip(root, new, tmp)
                if self.carry is not None:
                    self.carry.member(tmp)              # beside update/, which is all the machine takes
                os.replace(tmp, self.output_zip)
            except (zipfile.BadZipFile, OSError, EOFError) as e:
                raise PipelineError("Repack", f"Repack failed: {e}")
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
        finally:
            if self.lay_over is None:
                shutil.rmtree(work, ignore_errors=True)
            else:                               # the rig reads the files in it: gone when the start is over
                self.lay_over.at_end.append(lambda: shutil.rmtree(work, ignore_errors=True))

        self._set_phase(3)
        size = os.path.getsize(self.output_zip)
        self._log(f"  Output size: {format_size(size)}", "info")
        self._log("Done.", "success")
        self._done(True,
            f"{TOTAN_DISPLAY} update built.\n\n"
            f"Output: {self.output_zip}\n"
            f"Changed sounds: {len(sounds)}\n"
            f"Changed pictures: {len(pictures)}\n"
            f"Changed lines of text: {n_text}\n"
            f"Default settings: {n_set}\n"
            f"Custom modes: {n_modes}\n"
            f"Video mode: {'1' if modes and modes[3] else 'none'}\n"
            f"Score feed: {'on' if modes and modes[4] else 'off'}\n\n"
            f"Unzip it and copy its \"update\" folder to an empty USB drive. "
            f"Then install it from the machine's menu: 2026 REMAKE MENU, "
            f"NETWORK, UPDATE FROM USB DRIVE.")

    def _rebuild(self, sounds, pictures, work):
        """Rebuilt andata files in *work*: ``{update rel: path}``."""
        from ..cgc import cc_art, cc_usb_audio
        new = {}
        if sounds:
            self._log("  Rebuilding the sounds (usb.so)...", "info")
            usb = self._path(_USB)
            out = os.path.join(work, "usb.so")
            try:
                summary = cc_usb_audio.repack_usb(
                    usb, os.path.join(self.assets_dir, SOUNDS_DIR), out,
                    log_cb=self._log)
            except Exception as e:                   # noqa: BLE001
                raise PipelineError("Repack",
                    f"The sounds could not be rebuilt: {e}")
            if summary.get("modified_count", 0) > 0 and os.path.isfile(out):
                for name, was, now in summary.get("longer", ()):
                    self._log(f"  {SOUNDS_DIR}/{name} plays {now:.1f} s "
                              f"(was {was:.1f} s).", "info")
                new[_USB] = out
                self._retime(usb, out, work, new)
        if pictures:
            self._log("  Rebuilding the pictures (dtt.so)...", "info")
            out = os.path.join(work, "dtt.so")
            try:
                summary = cc_art.repack_art(
                    self._path(_DTT), self._path(_PP),
                    os.path.join(self.assets_dir, PICTURES_DIR), out,
                    log_cb=self._log)
            except Exception as e:                   # noqa: BLE001
                raise PipelineError("Repack",
                    f"The pictures could not be rebuilt: {e}")
            if summary.get("modified_count", 0) > 0 and os.path.isfile(out):
                new[_DTT] = out
        if not new and (sounds or pictures):
            raise PipelineError("Repack",
                "The changed files decode to the same sounds and pictures "
                "as before, so there is nothing to put in an update.")
        return new

    def _retime(self, usb_before, usb_after, work, new):
        """Let each sound whose length changed play to its new end: the
        sound scripts in i2c.so wait each sound's old length (as in Cactus
        Canyon, PAD-2095)."""
        from ..cgc import cc_usb_audio
        i2c = self._path(_I2C)
        if not os.path.isfile(i2c):
            return
        changes = cc_usb_audio.frame_changes(
            cc_usb_audio.usb_record_frames(usb_before),
            cc_usb_audio.usb_record_frames(usb_after))
        if not changes:
            return
        out = os.path.join(work, "i2c.so")
        shutil.copyfile(i2c, out)
        try:
            res = cc_usb_audio.retime_scripts_file(out, changes)
        except Exception as e:                       # noqa: BLE001
            self._log(f"  Could not update the game's sound timing ({e}). "
                      f"Longer sounds will stop at their old length.",
                      "warning")
            return
        if res["retimed"]:
            new[_I2C] = out
            self._log(f"  The game now plays {len(res['retimed'])} changed "
                      f"sound(s) to their new length.", "info")
        for rec in res["capped"]:
            self._log(f"  Sound {rec:04d} is longer than the game can wait "
                      f"for (8 min 23 s); it stops there.", "warning")

    def _write_zip(self, root, new, out_path):
        """The original update with the files in *new* swapped in, with
        ``update/`` at the top of the zip."""
        done = set()
        with zipfile.ZipFile(self.original_zip) as src, \
                zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                self._check_cancel()
                if not info.filename.startswith(root + UPDATE_DIR + "/"):
                    continue
                rel = _safe_rel(info.filename[len(root):])
                if rel is None:
                    continue
                if info.is_dir():
                    dst.writestr(rel + "/", b"")
                    continue
                out = zipfile.ZipInfo(rel, date_time=info.date_time)
                out.compress_type = info.compress_type
                out.external_attr = info.external_attr
                out.create_system = info.create_system
                size = (os.path.getsize(new[rel]) if rel in new
                        else info.file_size)
                big = size >= 0x7FFFFFFF
                if rel in new:
                    self._log(f"  {rel} (changed)", "info")
                    with open(new[rel], "rb") as f, \
                            dst.open(out, "w", force_zip64=big) as w:
                        shutil.copyfileobj(f, w, 1 << 20)
                    done.add(rel)
                else:
                    with src.open(info) as r, \
                            dst.open(out, "w", force_zip64=big) as w:
                        shutil.copyfileobj(r, w, 1 << 20)
        missing = set(new) - done
        if missing:
            raise PipelineError("Repack",
                "The original update has no "
                + ", ".join(sorted(missing))
                + ". Write from the same update zip you extracted.")
