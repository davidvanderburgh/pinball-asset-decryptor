"""The Modes tab's part of watching a Blocks mode run (PAD-2338): Try it's build with probes in it, the helper that
stays beside the game for as long as the run is live, and Pause / Step / Resume.

The page reads one key, ``watch`` (None = nothing to watch): :meth:`core.block_watch.Watch.state` of the open mode. The
helper is ``tools/spike2_emu/modes/blkwatch.py``, one process a run; its lines come in on a thread and are told to the
page on the UI loop, at most every :data:`SHOW_MS`."""
import json
import os
import subprocess
import sys
import threading
import time

from ..core import block_watch as BW
from ..plugins.stern import block_modes as BM
from ..plugins.stern import mode_tryit as MT
from .tabs.base import rpc

SHOW_MS = 80
AGAIN_S = 5.0           # a helper that went away by itself is started again no sooner than this


class BlockWatchMixin:
    def _init_blockwatch(self):
        #: a test's stand-in for subprocess.Popen
        self._watch_popen = None
        self._watch = None
        self._watch_modes = None        # what the running helper was started for
        self._watch_proc = None
        self._watch_gen = 0
        self._watch_tried = 0.0
        self._watch_lines = []
        self._watch_due = False
        self._watch_lock = threading.Lock()
        self._watch_open = (None, None)         # the open mode's slug and program, as saved
        self.set(watch=None)

    # ---- the build ----------------------------------------------------------------------
    def _watch_build(self, project, codes, stage):
        """The stage's mode object with probes in the blocks modes; ``{slug: ...}`` when it was made, else None and the
        stage is as it was: a mode that cannot be watched still plays."""
        from ..plugins.stern import block_watch as SBW
        try:
            sources, modes = SBW.watched_sources(project, codes, self._tryit_base)
        except Exception as e:                                  # noqa: BLE001
            self._say("Try it: the running blocks will not light up: %s" % e)
            return None
        if not modes:
            return None
        made = os.path.join(stage, "watched_" + MT.OBJECT_NAME)
        ok, out = self._run(self.compile_cmd(made, sources), cancel=self._tryit_cancelled)
        if ok:
            try:
                os.replace(made, os.path.join(stage, MT.OBJECT_NAME))
                return modes
            except OSError as e:
                out = str(e)
        if not self._tryit_cancelled():
            self._say("Try it: the running blocks will not light up, their build failed: %s" % out[-400:])
        return None

    # ---- the helper beside the game -----------------------------------------------------
    def _watch_follow(self):
        """Each tick, and when a run ends: a helper while a run with watched modes is live, and none otherwise."""
        live = self._tryit_live if self._tryit["state"] == "live" else None
        modes = (live or {}).get("watch")
        if modes is not self._watch_modes:
            self._watch_stop()
        if not modes:
            return
        if self._watch_proc is None and time.monotonic() - self._watch_tried > AGAIN_S:
            self._watch_tried = time.monotonic()
            self._watch_modes = modes
            self._watch = BW.Watch(modes)
            self._watch_gen += 1
            threading.Thread(target=self._watch_run, args=(self._watch_gen,), daemon=True, name="modes-watch").start()
        self._watch_show()                                      # another mode may be open by now

    def _watch_run(self, gen):
        """The helper's thread: started, read until it ends."""
        from .modes_tryit import no_rig
        popen = self._watch_popen
        if popen is None and no_rig():
            return
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        try:
            proc = (popen or subprocess.Popen)(self._rig_cmd("modes/tryit.sh", "watch"), stdin=subprocess.PIPE,
                                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                               encoding="utf-8", errors="replace", creationflags=flags)
        except (OSError, subprocess.SubprocessError) as e:
            self._say("Try it: could not watch the blocks run: %s" % e)
            return
        with self._watch_lock:
            mine = gen == self._watch_gen
            if mine:
                self._watch_proc = proc
        if not mine:
            self._watch_end(proc)
            return
        try:
            for line in proc.stdout:
                self._watch_heard(gen, line)
        except (OSError, ValueError):
            pass
        with self._watch_lock:
            if self._watch_proc is proc:
                self._watch_proc = None
        self._watch_end(proc)

    @staticmethod
    def _watch_end(proc):
        """Its stdin closed: the helper lets a game it paused go on, then ends by itself."""
        try:
            proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            proc.wait(6)
        except subprocess.TimeoutExpired:
            proc.kill()
        except OSError:
            pass

    def _watch_stop(self):
        with self._watch_lock:
            self._watch_gen += 1
            proc, self._watch_proc = self._watch_proc, None
            self._watch_lines, self._watch_due = [], False
        self._watch = self._watch_modes = None
        self._watch_tried = 0.0
        self._watch_show()
        if proc is not None:
            threading.Thread(target=self._watch_end, args=(proc,), daemon=True, name="modes-watch-end").start()

    def _watch_heard(self, gen, line):
        with self._watch_lock:
            if gen != self._watch_gen:
                return
            self._watch_lines.append(line)
            if self._watch_due:
                return
            self._watch_due = True
        self.ctx.loop.post(self._watch_take, gen)

    def _watch_take(self, gen):
        with self._watch_lock:
            if gen != self._watch_gen:
                return
            lines, self._watch_lines = self._watch_lines, []
            if not lines:
                self._watch_due = False
                return
        new = False
        for line in lines:
            try:
                new = self._watch.feed(json.loads(line)) or new
            except ValueError:                  # what WSL itself prints around a command
                continue
        if new:
            self._watch_show()
        self.ctx.loop.after(SHOW_MS, self._watch_take, gen)

    # ---- the page -----------------------------------------------------------------------
    def _watch_show(self):
        """The page's ``watch``: the open mode's, when it is made of blocks and a watched run is live."""
        slug, program = self._watch_open
        now = None
        if self._watch is not None and slug and slug == self._code_slug:
            now = self._watch.state(slug, program) or {"slug": slug, "absent": True}
        if now != self.get("watch"):
            self.set(watch=now)

    def _watch_opened(self, slug, program):
        """Another mode is shown, or the open one was saved: what is told goes by its blocks as they are now."""
        self._watch_open = (slug, BM.normalize(program) if program is not None else None)
        self._watch_show()

    def _watch_ask(self, line):
        proc = self._watch_proc
        if proc is None:
            return False
        try:
            proc.stdin.write(line + "\n")
            proc.stdin.flush()
        except (OSError, ValueError):
            return False
        return True

    @rpc
    def watch_pause(self):
        """The strip's Pause: the whole game is frozen where it is."""
        if self._watch is not None and self._watch_ask("pause"):
            self._watch.stepping = False
            self._watch_show()

    @rpc
    def watch_step(self):
        """The strip's Step: the game goes on until the open mode's next block, and stops before it."""
        slug = self._code_slug
        if self._watch is not None and slug in self._watch.modes and self._watch_ask("step " + slug):
            self._watch.stepping = True
            self._watch_show()

    @rpc
    def watch_resume(self):
        """The strip's Resume."""
        if self._watch is not None and self._watch_ask("resume"):
            self._watch.stepping = False
            self._watch_show()
