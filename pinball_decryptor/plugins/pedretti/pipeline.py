"""Extract / Write for the Funhouse 2.0 kit's ``.code`` updates (PAD-2105).

Extract unpacks the update's tree as it is, except the sound packs: each
``update/<pack>.pspack`` is decoded into ``sound packs/<pack>/`` as plain OGG
files (``voice/``, ``sfx/``, ``jingle/``, ``music/``) for the Audio tab.

Write builds a patch update the way the kit's own 1.1 update is built: a
gzip tar holding only the files it changes, which the board unpacks over the
installed game.  A changed sound goes in as its rebuilt
``update/<pack>.pspack``, rebuilt from the original update's copy so
everything else in it stays byte for byte.  A changed clip or picture
(PAD-2163) goes in as itself, with the game program
``update/pinball/pinterface``: the game checks its assets against hashes
written in that program when it starts, so Write writes the new files'
hashes in (``assetcheck``).  Fonts and the font sheets stay as they are.
"""

import io
import os
import shutil
import tarfile
import zlib

from ...core import default_settings as DS
from ...core import pad_temp
from ...core.checksums import generate_checksums, modified_files, read_checksums
from ...core.image_videos import extract_tar_videos
from ...core.pipeline_base import BasePipeline, PipelineError
from ...core.progress_plan import WRITE_STEPS
from ...core.tar_utils import format_size, safe_member, truncation_hint
from . import assetcheck, pspack
from .formats import GAME_DISPLAY, NAME_PREFIX, is_code_update, pack_members

#: where Extract puts the decoded sound packs, one folder per pack
SOUNDS_DIR = "sound packs"

#: the game program, which holds the asset checks (``assetcheck``)
PROGRAM = "update/pinball/pinterface"
#: the game's assets in the update tree
ASSETS = "update/pinball/assets/fh2/"
#: folders of clips (``.mp4``) and of pictures (``.png``) Write can put back.
#: ``emulation/`` holds the display's segment pictures, and in 1.1 a
#: background clip.  ``generated_fonts/`` and ``fonts/`` are left out: their
#: pictures are cut up by a ``.sprites`` index, and two of those share one
#: check.
CLIP_DIRS = ("videos", "emulation")
PICTURE_DIRS = ("pictures", "emulation")


def asset_kind(rel):
    """``"clip"`` or ``"picture"`` for a project file Write can put back
    with the game's check updated, else ``None``."""
    if not rel.startswith(ASSETS):
        return None
    top = rel[len(ASSETS):].split("/", 1)[0]
    low = rel.lower()
    if low.endswith(".mp4") and top in CLIP_DIRS:
        return "clip"
    if low.endswith(".png") and top in PICTURE_DIRS:
        return "picture"
    return None


def updates_beside(path, skip=()):
    """The other Funhouse 2.0 updates in *path*'s folder, but for *skip*."""
    here = os.path.dirname(os.path.abspath(path))
    skip = {os.path.normcase(os.path.abspath(p)) for p in (path, *skip)}
    try:
        names = os.listdir(here)
    except OSError:
        return []
    paths = [os.path.join(here, fn) for fn in names
             if fn.lower().startswith(NAME_PREFIX)]
    return [p for p in paths
            if os.path.normcase(p) not in skip and is_code_update(p)]


def extract_videos(code_path, out_dir, log=None, progress=None, cancel=None):
    """Only the clips of the update at *code_path*, at the paths Extract
    gives them (PAD-2362) -> how many.  The sound packs aren't decoded."""
    try:
        with tarfile.open(code_path, "r|gz") as tar:
            return extract_tar_videos(tar, out_dir, log=log,
                                      progress=progress, cancel=cancel)
    except (tarfile.TarError, EOFError, zlib.error) as e:
        raise ValueError(truncation_hint(code_path, e,
                                         "Download the update again."))


def extract_stock_videos(code_path, out_dir, built=None, log=None,
                         progress=None, cancel=None):
    """:func:`extract_videos`, plus the clips the updates beside it add.
    Write carries a kit patch's own files into its build (``_plan_assets``),
    and 1.1 brings a clip 1.0 doesn't have.  A clip *code_path* does have is
    never taken from a neighbour: that one may be a build of the user's."""
    n = extract_videos(code_path, out_dir, log, progress, cancel)
    for path in updates_beside(code_path, (built,) if built else ()):
        tmp = pad_temp.mkdtemp(prefix="pad_fh2_")
        try:
            extract_videos(path, tmp, None, progress, cancel)
            for base, _dirs, files in os.walk(tmp):
                for name in files:
                    src = os.path.join(base, name)
                    dst = os.path.join(out_dir, os.path.relpath(src, tmp))
                    if not os.path.exists(dst):
                        os.makedirs(os.path.dirname(dst), exist_ok=True)
                        shutil.move(src, dst)
                        n += 1
        except ValueError:
            if log:
                log(f"{os.path.basename(path)} could not be read, so it is "
                    f"left out.", "warning")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return n


def _pack_stem(member_name):
    return os.path.splitext(os.path.basename(member_name))[0]


class ExtractPipeline(BasePipeline):
    PLAN_KIND = "pedretti-extract"
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Unpacking the game", 60),
        ("Decoding the sounds", 60),
        ("Decoding the pictures", 10),
        ("Taking checksums", 15),
        ("Finishing", 2),
    )

    def __init__(self, code_path, output_dir,
                 log_cb, phase_cb, progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.code_path = code_path
        self.output_dir = output_dir

    def _run(self):
        self._set_phase(0)
        if not is_code_update(self.code_path):
            raise PipelineError("Detect",
                f"{os.path.basename(self.code_path)} is not a Funhouse 2.0 "
                f"update file.")
        self._log(f"Game: {GAME_DISPLAY}", "success")
        os.makedirs(self.output_dir, exist_ok=True)
        self.feed.begin()

        self._set_phase(1)
        self._log("Unpacking the update...", "info")
        packs = []
        sounds_root = os.path.join(self.output_dir, SOUNDS_DIR)
        try:
            with tarfile.open(self.code_path, "r|gz") as tar:
                for i, m in enumerate(tar):
                    self._check_cancel()
                    if pack_members([m.name]) and m.isfile():
                        # decoded straight from the stream: the pack file
                        # itself is not kept, Write reads it from the update
                        self._set_phase(2)
                        stem = _pack_stem(m.name)
                        self._log(f"Decoding sound pack {stem}...", "info")
                        try:
                            pack = pspack.parse(tar.extractfile(m).read())
                        except pspack.PackError as e:
                            raise PipelineError("Sounds",
                                f"Sound pack {stem} could not be read: {e}")
                        n = pspack.extract(pack,
                                           os.path.join(sounds_root, stem))
                        packs.append((stem, n))
                        self._log(f"  {len(n)} sounds", "info")
                        self._set_phase(1)
                        continue
                    safe = safe_member(m, self.output_dir)
                    if safe is None:
                        self._log(f"  Skipping unsafe entry: {m.name}",
                                  "error")
                        continue
                    tar.extract(safe, self.output_dir, set_attrs=False)
                    if i % 25 == 0:
                        self._progress(i + 1, 0, safe.name)
        except (tarfile.TarError, EOFError) as e:
            raise PipelineError("Unpack",
                truncation_hint(self.code_path, e,
                    "Download the update again."))
        except OSError as e:
            raise PipelineError("Unpack", f"Filesystem error: {e}")

        self.plan_skip(3)
        self._set_phase(4)          # no pictures to decode: phase 3 skipped
        self._log("Generating baseline checksums...", "info")
        n = generate_checksums(self.output_dir, log_cb=self._log,
                               progress_cb=self._progress)
        self._set_phase(5)
        if packs:
            found = "\n".join(f"  {stem}: {len(rels)} sounds"
                              for stem, rels in packs)
            sounds = (f"Sound packs, in \"{SOUNDS_DIR}\":\n{found}\n\n"
                      f"Swap any of them on the Audio tab, then Write.")
        else:
            sounds = ("This update holds no sounds: it is a patch for the "
                      "full update. To swap sounds, extract the full update "
                      "(pinball-fh2-10.code) instead.")
        self._log("Done.", "success")
        self._done(True,
            f"{GAME_DISPLAY} extracted.\n\nOutput: {self.output_dir}\n"
            f"Files:  {n}\n\n{sounds}")


class _Assets:
    """What Write puts in the patch besides the sound packs (PAD-2163)."""

    def __init__(self):
        self.files = {}         # rel -> project path of a changed clip/picture
        self.program = None     # (TarInfo, patched bytes)
        self.program_from = ""  # the update file the program came from
        self.extras = []        # [(TarInfo, bytes)] a newer patch's own files
        self.dirs = {}          # dir name -> TarInfo, from the updates
        self.infos = {}         # rel -> the installed member's TarInfo
        self.unchecked = []     # changed files the game doesn't check
        self.settings = 0       # default settings put in the program
        self.modes = 0          # custom modes put in the program (PAD-2516)


class WritePipeline(BasePipeline):
    PLAN_KIND = "pedretti-write"
    PLAN_BEFORE = WRITE_STEPS
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Finding what you changed", 10),
        ("Building the update", 60),
        ("Finishing", 2),
    )

    def __init__(self, original_code, assets_dir, output_code,
                 log_cb, phase_cb, progress_cb, done_cb):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.original_code = original_code
        self.assets_dir = assets_dir
        self.output_code = output_code
        self.default_settings = None    # the Default Settings tab, PAD-2424

    def _changed(self):
        baseline = read_checksums(self.assets_dir)
        if not baseline:
            raise PipelineError("Scan",
                f"No baseline checksums found in:\n  {self.assets_dir}\n\n"
                f"Run the Extract tab first to create them.")
        return {rel.replace("\\", "/"): os.path.join(self.assets_dir, rel)
                for rel in modified_files(self.assets_dir, baseline)}

    def _modes(self):
        """The project's custom modes: ``(maker module, folder, port)``, or
        None with none made (PAD-2516)."""
        from .. import padrules_modes as RM
        M = RM.maker("pgm")
        label = M.label_for_extract(self.assets_dir)
        if not label:
            return None
        mk, folder = M.mk(), M.title_dir(label, seed=False)
        return (mk, folder, M.load_port(label)) if mk.has_modes(folder) \
            else None

    def _put_modes(self, modes, program):
        """(how many, the game program *program* with the modes in it)."""
        mk, folder, port = modes
        try:
            out = mk.embed(program, mk.data(folder, port), port)
        except (mk.Refused, OSError) as e:
            raise PipelineError("Scan", f"{e}. Nothing was written.")
        n = len([f for f in os.listdir(folder) if f.endswith(".mode")])
        self._log(f"  {n} custom mode(s) put into the game program",
                  "success")
        return n, out

    def _run(self):
        self._set_phase(0)
        if not is_code_update(self.original_code):
            raise PipelineError("Detect",
                f"{os.path.basename(self.original_code)} is not a "
                f"Funhouse 2.0 update file.")
        self._log(f"Game: {GAME_DISPLAY}", "success")

        self._set_phase(1)
        self._log("Scanning for changed sounds, clips and pictures...",
                  "info")
        changed = self._changed()
        by_pack, assets, other = {}, {}, []
        prefix = SOUNDS_DIR + "/"
        for rel, path in sorted(changed.items()):
            if rel.startswith(prefix) and rel.count("/") >= 3:
                stem, _, inner = rel[len(prefix):].partition("/")
                by_pack.setdefault(stem, {})[inner] = path
            elif asset_kind(rel):
                assets[rel] = path
            else:
                other.append(rel)
        if other:
            shown = "\n".join(f"  {r}" for r in other[:10])
            more = (f"\n  ... and {len(other) - 10} more"
                    if len(other) > 10 else "")
            raise PipelineError("Scan",
                "Only sounds, clips and pictures can be changed on this "
                "kit. Put these files back as they were:"
                f"\n{shown}{more}")
        from ..cgc.video_modes import video_slugs
        slugs = video_slugs(self.assets_dir)
        if slugs:
            # parity: Funhouse 2.0's own program draws with SDL; the player draws into a z5 game's dots
            self._log("Funhouse 2.0 can't play video modes, so these are left "
                      f"out of the update: {', '.join(slugs)}", "warning")
        settings = not DS.is_empty(self.default_settings)
        modes = self._modes()
        if not by_pack and not assets and not settings and not modes:
            raise PipelineError("Scan",
                "Nothing has been changed, so there is nothing to put in "
                "an update. Swap a sound, clip or picture, change a default "
                "setting or make a mode first.")
        for stem, sounds in by_pack.items():
            self._log(f"  {stem}: {len(sounds)} changed sound(s)", "info")
            for inner in list(sounds)[:25]:
                self._log(f"    {inner}", "info")
        plan = (self._plan_assets(assets, modes)
                if assets or settings or modes else None)
        if plan and not plan.settings and not assets and not modes:
            if not by_pack:
                raise PipelineError("Scan",
                    "No default setting was changed, so there is nothing to "
                    "put in an update. The log has the details.")
            plan = None                 # sounds alone need no game program

        self._set_phase(2)
        self._log(f"Building {os.path.basename(self.output_code)}...",
                  "info")
        os.makedirs(os.path.dirname(self.output_code) or ".", exist_ok=True)
        tmp = self.output_code + ".part"
        try:
            self._repack(by_pack, tmp, plan)
            if self.carry is not None:
                self.carry.tail(tmp)
            os.replace(tmp, self.output_code)
        except (tarfile.TarError, OSError, EOFError) as e:
            raise PipelineError("Repack", f"Repack failed: {e}")
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

        self._set_phase(3)
        size = os.path.getsize(self.output_code)
        self._log(f"  Output size: {format_size(size)}", "info")
        self._log("Done.", "success")
        lines = []
        n = sum(len(s) for s in by_pack.values())
        if n:
            lines.append(f"Changed sounds: {n}")
        if plan:
            clips = sum(1 for r in plan.files if asset_kind(r) == "clip")
            if clips:
                lines.append(f"Changed clips: {clips}")
            if len(plan.files) - clips:
                lines.append(f"Changed pictures: {len(plan.files) - clips}")
            if plan.settings:
                lines.append(f"Default settings: {plan.settings}")
            if plan.modes:
                lines.append(f"Custom modes: {plan.modes}")
        holds = ("It holds only the changed sound pack"
                 if not plan else
                 "It holds only the changed files, and the game program "
                 "with their new checks written in" if plan.files else
                 "It holds only what you changed, and the game program with "
                 "your modes written in" if plan.modes else
                 "It holds only what you changed, and the game program with "
                 "the new default settings written in")
        prog = (f"\n\nThe game program is the one from "
                f"{plan.program_from}. If the kit runs a newer update, put "
                f"that update file next to "
                f"{os.path.basename(self.original_code)} and Write again."
                if plan else "")
        self._done(True,
            f"{GAME_DISPLAY} update built.\n\n"
            f"Output: {self.output_code}\n" + "\n".join(lines) + "\n\n"
            f"{holds}, so it goes on top of the kit's installed update "
            f"without undoing it. Copy it to the root of the kit's USB "
            f"stick and turn the machine on.{prog}")

    # -- clips and pictures (PAD-2163) -------------------------------------

    def _read_update(self, path, want=None):
        """One pass over the update at *path*: (shas, infos, dirs, program)
        where *shas* maps each asset file to its SHA-256 and *program* is
        (TarInfo, bytes) or None.  With *want* (a patch beside the original)
        every file is read and its bytes kept: ``infos[name] = (TarInfo,
        bytes)``."""
        shas, infos, dirs, program = {}, {}, {}, None
        with tarfile.open(path, "r|gz") as tar:
            for i, m in enumerate(tar):
                self._check_cancel()
                name = m.name.lstrip("./")
                if m.isdir():
                    dirs[name] = m
                    continue
                if not m.isfile() or pack_members([m.name]):
                    continue
                if name == PROGRAM:
                    program = (m, tar.extractfile(m).read())
                    continue
                if name.startswith(ASSETS) or want is not None:
                    data = tar.extractfile(m).read()
                    shas[name] = assetcheck.sha256_hex(data)
                    infos[name] = (m, data if want is not None else None)
                if i % 50 == 0:
                    self._progress(i + 1, 0, name)
        return shas, infos, dirs, program

    def _newer_patches(self):
        """Other kit updates beside the original that carry a game program,
        newest program first."""
        return updates_beside(self.original_code,
                              (self.output_code, self.output_code + ".part"))

    def _plan_assets(self, files, modes=None):
        plan = _Assets()
        plan.files = dict(files)
        for rel in files:
            self._log(f"  {rel}", "info")
        self._log("Reading the game program and its asset checks...", "info")
        try:
            shas, infos, dirs, program = self._read_update(self.original_code)
        except (tarfile.TarError, OSError, EOFError) as e:
            raise PipelineError("Scan",
                truncation_hint(self.original_code, e,
                    "Download the update again."))
        if program is None:
            raise PipelineError("Scan",
                "This update holds no game program, so changed clips, "
                "pictures, default settings and modes can't go in. Extract the "
                "full update (pinball-fh2-10.code) and change them there.")
        base_hashes = assetcheck.hashes(program[1])
        plan.program_from = os.path.basename(self.original_code)

        # The kit runs the newest update it was given.  If one sits beside
        # the original and its program checks the same files, patch that
        # program and carry its other files too, so the kit isn't sent back
        # to an older game.
        best = None
        for path in self._newer_patches():
            try:
                p_shas, p_infos, p_dirs, p_prog = self._read_update(
                    path, want=())
            except (tarfile.TarError, OSError, EOFError):
                continue
            if p_prog is None:
                continue
            if files and assetcheck.hashes(p_prog[1]) != base_hashes:
                self._log(f"  Not using {os.path.basename(path)}: its game "
                          f"program checks other files.", "info")
                continue
            if p_prog[0].mtime <= program[0].mtime:
                continue
            if best is None or p_prog[0].mtime > best[3][0].mtime:
                best = (path, p_shas, p_infos, p_prog, p_dirs)
        if best is not None:
            path, p_shas, p_infos, program, p_dirs = best
            plan.program_from = os.path.basename(path)
            shas.update(p_shas)
            for name, (m, data) in p_infos.items():
                infos[name] = (m, None)
                if name not in files:
                    plan.extras.append((m, data))
            dirs.update(p_dirs)
        self._log(f"  Game program from {plan.program_from}", "info")

        missing = [r for r in files if r not in shas]
        if missing:
            raise PipelineError("Scan",
                "The original update has no file named "
                + ", ".join(missing[:5])
                + ". Write from the same update file you extracted.")
        prog = program[1]
        swaps, refused = {}, []
        for rel, path in sorted(files.items()):
            old, new = shas[rel], assetcheck.sha256_file(path)
            n = assetcheck.checked(prog, old)
            twins = [o for o, s in shas.items() if s == old and o != rel
                     and o not in files]
            if n == 0:
                plan.unchecked.append(rel)
                self._log(f"  {rel}: the game doesn't check this file",
                          "info")
            elif n > 1 or twins or swaps.get(old, new) != new:
                refused.append(rel)
            else:
                swaps[old] = new
        if refused:
            raise PipelineError("Scan",
                "The game checks these files with a check another file "
                "shares, so they can't be changed alone. Put them back as "
                "they were:\n" + "\n".join(f"  {r}" for r in refused))
        try:
            patched = assetcheck.patch_program(prog, swaps)
        except assetcheck.CheckError as e:
            raise PipelineError("Scan", f"The game program can't be "
                                        f"updated: {e}")
        self._log(f"  {len(swaps)} check(s) updated in the game program",
                  "info")
        from . import settings
        plan.settings, patched = settings.put(PROGRAM, patched, self)
        if modes:                   # last: they go behind the program's end
            plan.modes, patched = self._put_modes(modes, patched)
        plan.program = (program[0], patched)
        plan.dirs = dirs
        plan.infos = {name: m for name, (m, _) in infos.items()}
        return plan

    def _repack(self, by_pack, out_path, plan=None):
        done = set()
        with tarfile.open(self.original_code, "r|gz") as src, \
                tarfile.open(out_path, "w:gz",
                             format=tarfile.GNU_FORMAT) as dst:
            for m in src:
                self._check_cancel()
                name = m.name.lstrip("./")
                if name == "update" and m.isdir():
                    dst.addfile(m)          # the tree's root, as the kit's
                    continue
                if not (pack_members([m.name]) and m.isfile()):
                    continue
                stem = _pack_stem(m.name)
                sounds = by_pack.get(stem)
                if not sounds:
                    continue
                self._log(f"  Rebuilding sound pack {stem}...", "info")
                try:
                    pack = pspack.parse(src.extractfile(m).read())
                    new = {}
                    for inner, path in sounds.items():
                        with open(path, "rb") as f:
                            new[inner] = f.read()
                    blob = pspack.build(
                        pack, pspack.sound_replacements(pack, new))
                except pspack.PackError as e:
                    raise PipelineError("Repack",
                        f"Sound pack {stem} could not be rebuilt: {e}")
                info = tarfile.TarInfo(m.name)
                info.size = len(blob)
                info.mode, info.uid, info.gid = m.mode, m.uid, m.gid
                info.uname, info.gname = m.uname, m.gname
                info.mtime = int(max(os.path.getmtime(p)
                                     for p in sounds.values()))

                dst.addfile(info, io.BytesIO(blob))
                done.add(stem)
            if plan is not None:
                self._add_assets(dst, plan)
        missing = set(by_pack) - done
        if missing:
            raise PipelineError("Repack",
                "The original update has no sound pack named "
                + ", ".join(sorted(missing))
                + ". Write from the same update file you extracted.")

    def _add_assets(self, dst, plan):
        """The changed clips and pictures, a newer patch's own files and the
        patched game program, each under its folders, laid out as the
        kit's own updates are (folders 0755, files as the original's)."""
        prog_info, prog = plan.program
        names = ([m.name.lstrip("./") for m, _ in plan.extras]
                 + sorted(plan.files) + [PROGRAM])
        wanted = set()
        for n in names:
            parts = n.split("/")[:-1]
            for i in range(2, len(parts) + 1):      # "update" is already in
                wanted.add("/".join(parts[:i]))
        for d in sorted(wanted, key=lambda d: (d.count("/"), d)):
            info = plan.dirs.get(d)
            if info is None:
                info = tarfile.TarInfo(d)
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                info.uname = info.gname = prog_info.uname
                info.uid, info.gid = prog_info.uid, prog_info.gid
                info.mtime = prog_info.mtime
            dst.addfile(info)
        for m, data in plan.extras:
            dst.addfile(m, io.BytesIO(data))
        for rel in sorted(plan.files):
            path = plan.files[rel]
            src = plan.infos[rel]
            info = tarfile.TarInfo(src.name)
            info.size = os.path.getsize(path)
            info.mode, info.uid, info.gid = src.mode, src.uid, src.gid
            info.uname, info.gname = src.uname, src.gname
            info.mtime = int(os.path.getmtime(path))
            with open(path, "rb") as f:
                dst.addfile(info, f)
        info = tarfile.TarInfo(prog_info.name)
        info.size = len(prog)
        info.mode, info.uid, info.gid = (prog_info.mode, prog_info.uid,
                                         prog_info.gid)
        info.uname, info.gname = prog_info.uname, prog_info.gname
        info.mtime = prog_info.mtime
        dst.addfile(info, io.BytesIO(prog))
