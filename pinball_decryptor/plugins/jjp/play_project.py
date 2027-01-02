"""PAD-2785: the open project on the Jersey Jack emulator with no Write.

The Write's own steps (``pipeline.StandaloneModPipeline``) find what changed and encrypt it, with the originals read
out of the game the emulator keeps unpacked.  What they would put in the ISO goes into a ``core.lay_over.LayOver``
instead, and the rig lays that over its read-only copy of the game (``tools/jjp_emu/layer.py``).

The rig keeps what was laid over, so a later start makes only the files that are not there yet: each has a key, a word
for everything it was made from (:func:`file_key`).  Custom modes and default settings play the way the Modes tab's
Try it plays them: the title's folder, and the program that runs it.
"""

import hashlib
import json
import logging
import os
import re
import shutil
import uuid

from ... import __version__
from ...core import pad_temp
from .executor import CommandError, RigExecutor

log = logging.getLogger(__name__)


def file_keys(pipe):
    """``{rel: key}`` for the project's changed files: the same word again means the same file in the game."""
    st = os.stat(pipe.image_path)
    with open(pipe.fl_dat_path, "rb") if pipe.fl_dat_path else open(os.devnull, "rb") as f:
        listed = hashlib.sha256(f.read()).hexdigest()
    same = (__version__, st.st_size, st.st_mtime_ns, listed, os.path.normcase(os.path.abspath(pipe.assets_folder)))
    return {rel: file_key(same, rel, path, rel in pipe.keep_full_length_paths) for rel, path in pipe.changed_files}


def file_key(same, rel, path, full_length):
    st = os.stat(path)
    return hashlib.sha256(json.dumps([*same, rel, st.st_size, st.st_mtime_ns, bool(full_length)])
                          .encode("utf-8", "surrogatepass")).hexdigest()


def run(pipe):
    """The pipeline's ``run`` for the emulator.  Ends with ``on_done``, as a Write does."""
    from . import pipeline as P
    pipe._run_name, pipe._run_again = "in this start", "start it again"
    pipe._title_linux = pipe.executor           # the modes are built where the Modes tab builds them
    try:
        pipe._phase_scan()
        pipe._check_cancel()
        pipe._title_gather()
        pipe._check_cancel()
        if pipe.changed_files:
            _files(pipe, P)
        if pipe._title_label:
            _title(pipe)
        if pipe._title_left_out:
            pipe.lay_over.notes.append(pipe._title_left_out)
        pipe._check_cancel()
        pipe._succeeded = True
        pipe.on_done(True, "")
    except P.PipelineError as e:
        pipe.on_done(False, str(e).replace("[%s] " % e.phase, "", 1))
    except Exception as e:                              # noqa: BLE001 - said on the tab, as a Write says it
        log.exception("preparing the project for the emulator")
        pipe.on_done(False, str(e))
    finally:
        pipe._drop_held_files()


def _files(pipe, P):
    """The changed files: the ones the rig still has are kept, the rest are made now."""
    lay = pipe.lay_over
    pipe._lay_keys = file_keys(pipe)
    there = {key: rel for rel, key in lay.have.items() if key}
    todo = []
    for rel, path in pipe.changed_files:
        at = there.get(pipe._lay_keys[rel])
        if at is None:
            todo.append((rel, path))
        else:
            lay.keep(at, pipe._lay_keys[rel])
    if todo:
        everything, pipe.changed_files = pipe.changed_files, todo
        say = pipe.log
        # a Write's line for every step of every file is too much beside a start
        pipe.log = lambda text, level="info": say(text, level) if level in ("error", "warning") else None
        try:
            _open_kept(pipe, P)
            pipe._phase_encrypt_standalone()
        except P.PipelineError as e:
            if e.phase != "Encrypt" or not (lay.keeps or pipe._title_label) or not pipe.fl_dat_path:
                raise                                   # else each file left out is in the log, and the rest plays
        finally:
            pipe.log, pipe.changed_files = say, everything
            tmp = getattr(pipe, "_debugfs_tmp", "")
            if tmp:
                try:
                    pipe.executor.run("rm -rf '%s'" % tmp, timeout=60)
                except CommandError:
                    pass
    lay.changed = len(lay.keeps) + len(lay.puts)
    left = len(pipe.changed_files) - lay.changed
    if left:
        lay.notes.append("%d changed file%s left out. The log says why."
                         % (left, " is" if left == 1 else "s are"))


def _open_kept(pipe, P):
    """Point the Write's reads at the game the emulator keeps unpacked.  It is only read: every write of the pipeline
    goes into the LayOver, and ``_lay_guard`` refuses the rest."""
    # the same Linux as the emulator: the app may build in one of its own
    pipe.executor = P._install_robust_run_host(RigExecutor())
    try:
        out = pipe.executor.run(pipe._kept_game_cmd("path"), timeout=60)
    except CommandError as e:
        out = e.output
    m = re.search(r"^Kept: (/.+)$", out or "", re.M)
    if not m:
        raise P.PipelineError("Extract", "the emulator's unpacked copy of the game is not there")
    pipe._wsl_img = m.group(1).strip()
    pipe._debugfs_tmp = "/var/tmp/jjp_debugfs_%s" % uuid.uuid4().hex[:8]       # what is read goes through here
    pipe.executor.run("mkdir -p '%s'" % pipe._debugfs_tmp, timeout=30)
    pipe._find_game_name()


def _title(pipe):
    """The title's custom modes, sounds and default settings, by the Modes tab's Try it route."""
    from ...core import staged_modes
    from ...webui import multiboot_core as MC
    from ...webui import multiboot_root
    from . import custom_modes as CM
    lay, label = pipe.lay_over, pipe._title_label
    repo = multiboot_root.root_repo_dir(MC.rig_repo_dir())

    def tool(args):
        import shlex
        last = ""
        cmd = "cd %s && python3 -u %s 2>&1" % (shlex.quote(MC.wsl(repo)), " ".join(shlex.quote(a) for a in args))
        try:
            for line in pipe._title_linux.stream(cmd, timeout=900):
                last = line.strip() or last
                pipe._check_cancel()
        except CommandError:
            pipe._check_cancel()
            return last or "no answer"
        return ""

    _modes, problems = CM.check(label)
    if problems:
        return pipe._title_refuse("Open the Modes tab and fix this first: %s" % problems[0])
    if CM.code_stale(label) and staged_modes.staged(CM, label):
        pipe.log("Building your modes...", "info")
        why = tool(CM.code_args(label, MC.wsl))
        if why:
            return pipe._title_refuse("The app could not build them: %s" % why)
    runtime = CM.runtime_path(pipe.image_path)
    if not os.path.isfile(runtime):
        pipe.log("Building the part that plays them (once for this ISO)...", "info")
        os.makedirs(os.path.dirname(runtime), exist_ok=True)
        why = tool(CM.runtime_args(pipe.image_path, runtime, MC.wsl))
        if why or not os.path.isfile(runtime):
            return pipe._title_refuse("The app could not build the part that plays them: %s" % (why or "no answer"))
    scratch = pad_temp.mkdtemp(prefix="pad_jjp_title_")
    lay.at_end.append(lambda: shutil.rmtree(scratch, ignore_errors=True))
    lay.modes_dir = staged_modes.pack_folder(CM, label, scratch, project=pipe.assets_folder,
                                             cancel=lambda: pipe.cancelled)
    lay.modes_so = runtime
    lay.notes.append("with %s." % pipe._title_words)
