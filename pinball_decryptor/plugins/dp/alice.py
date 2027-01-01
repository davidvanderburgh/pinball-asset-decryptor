"""Write for Alice's Adventures in Wonderland (PAD-2516): an update zip for the machine's own USB updater.

The game comes as a whole-disk installer, but its start script runs /opt/update.sh first.  That takes the last ``*.zip``
on the stick, unpacks it on the stick, copies ``update/pinball/*`` over ``/opt`` (rsync -r: files are added or replaced,
none removed) and deletes the zip.  Nothing is signed.  So an update holds the changed files of ``/opt/assets/alice``,
the modes' library beside the game program, and the start script that loads it.  The script runs from the next power-up
on, because the update is installed by the old one.
"""

import hashlib
import json
import os
import re
import shutil
import zipfile

from ...core.checksums import modified_files, read_checksums
from ...core.pipeline_base import BasePipeline, PipelineError
from ...core.progress_plan import WRITE_STEPS
from ...core.tar_utils import format_size
from .aaiw import KEPT

ON_CARD = "update/pinball/"
ASSETS = ON_CARD + "assets/alice/"
#: where the machine keeps them (games.py asset_subtree)
ON_DISK = "opt/assets/alice/"
#: the machine's own files a project keeps beside the assets: read for the modes, never written back as they are
OPT = "opt"

#: what the extract noted about the project (pipeline.BUILD_META)
MOVIES = "converted_movies"
AGAIN = "This project was made before PAD could write this game. Extract the disk image again, then write."
#: update.sh hands the name to unzip without quotes, so it can have no space in it
NAME = r"[A-Za-z0-9._-]+\.zip"


class Refused(ValueError):
    """Why this project cannot be written, in plain words."""


def _mk():
    from .. import proc_modes
    return proc_modes.maker("dp").rules_mk()


def is_project(folder):
    """Whether *folder* is an extract of Alice's Adventures in Wonderland."""
    return bool(folder) and os.path.isdir(folder) and bool(_mk().label_for_extract(folder))


def is_update(path):
    """Whether *path* is an update zip for this game."""
    if not str(path or "").lower().endswith(".zip") or not os.path.isfile(path):
        return False
    try:
        with zipfile.ZipFile(path) as z:
            return ON_CARD + "run.sh" in z.namelist()
    except (OSError, zipfile.BadZipFile):
        return False


def stick_name(path):
    """The file's name as the machine's updater can take it."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.splitext(os.path.basename(path or ""))[0]).strip("-.")
    return (stem or "alice-update") + ".zip"


def note_movies(project, names):
    """Remember the movies Extract turned from .mov into .mp4: the game asks for the .mov."""
    from .pipeline import BUILD_META
    with open(os.path.join(project, BUILD_META), "w", encoding="utf-8") as f:
        json.dump({MOVIES: sorted(names)}, f)


def _start_script(project):
    try:
        with open(os.path.join(project, *KEPT[1].split("/")), "rb") as f:
            return f.read()
    except OSError:
        raise Refused(AGAIN) from None


def check_project(project):
    """Refused when the modes cannot go on the machine this project came from."""
    mk = _mk()
    if not os.path.isfile(os.path.join(project, *KEPT[0].split("/"))):
        raise Refused(AGAIN)
    try:
        mk.check_program(os.path.join(project, *KEPT[0].split("/")), mk.load_port(mk.LABEL))
        mk.run_sh(_start_script(project))
    except mk.Refused as e:
        said = str(e)
        raise Refused(said[:1].upper() + said[1:] + ("" if said.endswith(".") else ".")) from None


def changed_files(project):
    """``({asset: path}, [converted movies that were changed])`` against the extract's own list of files."""
    from .pipeline import read_build_meta
    baseline = read_checksums(project)
    if not baseline:
        raise Refused("PAD has no list of this project's own files. Extract the disk image again first.")
    converted = set((read_build_meta(project) or {}).get(MOVIES) or ())
    changed, movies = {}, []
    for rel in modified_files(project, {rel: was for rel, was in baseline.items()
                                        if rel.replace("\\", "/").split("/")[0] != OPT and not rel.startswith(".")}):
        rel = rel.replace("\\", "/")
        path = os.path.join(project, *rel.split("/"))
        if rel in converted:
            movies.append(rel)
        else:
            changed[rel] = path
    return changed, sorted(movies)


def _member(name, mode):
    info = zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0))
    info.create_system, info.external_attr = 3, (0o100000 | mode) << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    return info


def write_zip(out, changed, script, library=None, tick=None, feed=b""):
    """The update zip at *out*: *changed* assets, the start *script*, the modes' *library* and the score feed's settings
    (*feed*, which go with every library: an update cannot delete the ones an earlier one left)."""
    part = out + ".part"
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            for i, (rel, path) in enumerate(sorted(changed.items())):
                info = _member(ASSETS + rel, 0o644)
                info.file_size = os.path.getsize(path)
                with open(path, "rb") as src, z.open(info, "w") as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
                if tick:
                    tick(i + 1, len(changed), rel)
            if library:
                mk = _mk()
                z.writestr(_member(ON_CARD + mk.ON_CARD, 0o755), library)
                z.writestr(_member(ON_CARD + mk.FEED_ON_CARD, 0o644), feed or mk.FEED_OFF)
            z.writestr(_member(ON_CARD + "run.sh", 0o755), script)
        os.replace(part, out)
    finally:
        if os.path.exists(part):
            os.remove(part)


class AliceWritePipeline(BasePipeline):
    """Changed assets and custom modes -> an update zip for the machine's USB updater."""

    PLAN_KIND = "dp-alice-write"
    PLAN_BEFORE = WRITE_STEPS
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Finding what you changed", 10),
        ("Building the update", 60),
        ("Finishing", 2),
    )

    #: PAD-2770: a core.lay_over.LayOver when the changes are for the emulator: nothing is packed
    lay_over = None

    def __init__(self, original, assets_dir, output_zip, log_cb, phase_cb, progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.original, self.assets_dir, self.output_zip = original, assets_dir, output_zip

    def _library(self):
        """``(the modes' library, what it carries in words, the time zone it needs, the score feed's settings)``, or
        ``(None, "", "", b"")`` with nothing that needs it."""
        from .. import mode_extras, proc_modes
        from ...core import captions, pad_temp, staged_modes
        mod, mk = proc_modes.maker("dp"), _mk()
        mode_extras.sync("dp", mk.LABEL, self.assets_dir, log=self._log)
        if not staged_modes.anything(mod, mk.LABEL):
            return None, "", "", b""
        check_project(self.assets_dir)
        scratch = pad_temp.mkdtemp(prefix="pad_alice_modes_")
        try:
            folder = staged_modes.pack_folder(mod, mk.LABEL, scratch, log=self._log, project=self.assets_dir, **staged_modes.word_timing(self))
            feed = mk.feed_on(folder)                       # PAD-2755: scores and room lights need no custom mode
            if not mk.has_modes(folder) and not captions.on_folder(folder):
                if not feed or staged_modes.beside_feed(folder):
                    self._log("This game takes its other mode options only together with a custom mode, so they were "
                              "left out.", "warning")
                if not feed:
                    return None, "", "", b""
            got = (mk.library(folder, mk.load_port(mk.LABEL), none=feed), staged_modes.carries(mod, mk.LABEL),
                   mk.zone(folder), mk.feed_cfg(folder))
            if self.lay_over is not None:                   # the rig makes the library itself, from the folder
                self.lay_over.modes_dir = os.path.abspath(folder)
            return got
        except mk.Refused as e:
            raise Refused("Open the Modes tab and fix this first: %s" % e) from None
        finally:
            if self.lay_over is not None:
                self.lay_over.at_end.append(lambda: shutil.rmtree(scratch, ignore_errors=True))
            else:
                shutil.rmtree(scratch, ignore_errors=True)

    def _run(self):
        self._set_phase(0)
        if not is_project(self.assets_dir):
            raise PipelineError("Detect", "This folder is not an extract of Alice's Adventures in Wonderland:\n  %s"
                                % self.assets_dir)
        self._log("Game: Alice's Adventures in Wonderland", "success")
        self._set_phase(1)
        self._log("Scanning for modified files...", "info")
        mk = _mk()
        try:
            stock = _start_script(self.assets_dir)
            changed, movies = changed_files(self.assets_dir)
            library, carries, zone, feed = self._library()
            script = mk.run_sh(stock, modes=bool(library), tz=zone)
        except (Refused, mk.Refused) as e:
            raise PipelineError("Scan", str(e)) from None
        for rel in sorted(changed)[:25]:
            self._log("    %s" % rel, "info")
        if len(changed) > 25:
            self._log("    ... and %d more" % (len(changed) - 25), "info")
        left = ""
        if movies:
            left = ("%d changed movie(s) were left out: Extract turned them into MP4, and the game plays only its own "
                    ".mov files. Extract again with \"Convert ProRes videos to MP4\" off and replace them there."
                    % len(movies))
            self._log(left, "warning")
            for rel in movies[:10]:
                self._log("    %s" % rel, "warning")
        self._check_cancel()
        if self.lay_over is not None:
            for rel, path in changed.items():
                self.lay_over.put(ON_DISK + rel, path, 0o644)
            self.lay_over.changed = len(changed)
            if left:
                self.lay_over.notes.append(left)
            return self._done(True, "")

        self._set_phase(2)
        self._log("Building %s..." % os.path.basename(self.output_zip), "info")

        def tick(i, n, rel):
            self._progress(i, n, rel)
            self._check_cancel()
        try:
            os.makedirs(os.path.dirname(self.output_zip) or ".", exist_ok=True)
            write_zip(self.output_zip, changed, script, library, tick, feed)
        except (zipfile.BadZipFile, OSError) as e:
            raise PipelineError("Repack", "Could not write the update: %s" % e) from None

        self._set_phase(3)
        with open(self.output_zip, "rb") as f:
            self._log("  SHA-256: %s" % hashlib.file_digest(f, "sha256").hexdigest(), "info")
        name = stick_name(self.output_zip)
        self._done(True, "The update was built.\n\nOutput: %s (%s)\nModified files: %d\n%s%s\n%s" % (
            self.output_zip, format_size(os.path.getsize(self.output_zip)), len(changed),
            "Modes and extras: %s\n" % carries if carries else "No custom modes: the update takes out any the machine has.\n",
            "\n%s\n" % left if left else "",
            "Put it on a USB stick%s, on its own and not unzipped. Plug the stick into the machine and switch the "
            "machine on. When the update is done, switch it off and on once more.\n\n"
            "The update only replaces the files in it. To get the maker's own files back, install the maker's disk "
            "image." % ("" if name == os.path.basename(self.output_zip) else " as %s" % name)))
