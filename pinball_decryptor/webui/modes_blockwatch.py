"""The Modes tab's part of watching a Blocks mode run (PAD-2338): Try it's build with probes in it, the helper that
stays beside the game for as long as the run is live, and Pause / Step / Resume.

The page reads one key, ``watch`` (None = nothing to watch): :meth:`core.block_watch.Watch.state` of the open mode. The
helper is the emulator's own ``blkwatch.py``, one process a run; its lines come in on a thread and are told to the page
on the UI loop, at most every :data:`SHOW_MS`.

Stern's Try it follows its run itself, so its helper is started once the run is live. The other makers' Try it hands
the start to their Emulate tab (PAD-2392): :meth:`BlockWatchMixin._watch_begin` starts the helper with the run's number,
and it says ``{"live": true}`` when that run's game is up."""
import json
import os
import socket
import subprocess
import sys
import threading
import time

from ..core import block_watch as BW
from ..plugins.stern import block_modes as BM
from ..plugins.stern import mode_tryit as MT
from .modes_liveblocks import keep_base
from .tabs.base import rpc

SHOW_MS = 80
#: the page states of the makers whose Modes page is not Stern's; the one on screen is "on"
OTHER_PAGES = ("jjp", "spk", "pb", "bof", "apm", "dpm", "s1m", "cgm", "pgm")
AGAIN_S = 5.0           # a helper that went away by itself is started again no sooner than this


def rig_helper(rig, run, script="blkwatch.sh", **kw):
    """The command of *rig*'s watch helper (its emulate_*_core module) for the run *run*: as root inside WSL, since the
    game there is another user's; on Linux and in the Mac's container the ordinary command already is the right one."""
    return (rig.rig_cmd_root if sys.platform == "win32" else rig.rig_cmd)(script, run, **kw)


class SocketHelper:
    """PAD-2392: the helper of a game that runs in a process of this computer (a pinHeck game's window,
    tools/pinheck_emu/blockwatch.py): it is asked over a socket, and used here as a helper's process is. *where*: the
    file it writes its port to; *run*: the run it must be."""

    def __init__(self, where, run, wait_s=1800.0):
        self.where, self.run, self.wait_s = where, run, wait_s
        self.sock = None
        self.over = threading.Event()
        self.done = threading.Event()
        self.stdout = self._lines()
        self.stdin = self

    def _port(self):
        try:
            with open(self.where, encoding="utf-8") as f:
                d = json.load(f)
            return int(d["port"]) if d.get("run") == self.run else 0
        except (OSError, ValueError, KeyError, TypeError):
            return 0

    def _lines(self):
        try:
            t0 = time.monotonic()
            while self.sock is None:
                port = self._port()
                if port:
                    try:
                        self.sock = socket.create_connection(("127.0.0.1", port), 5)
                    except OSError:
                        pass
                if self.sock is None and (self.over.wait(0.25) or time.monotonic() - t0 > self.wait_s):
                    return
            self.sock.settimeout(None)
            self.sock.sendall((self.run + "\n").encode())
            if self.over.is_set():
                return
            with self.sock.makefile("r", encoding="utf-8", errors="replace") as f:
                yield from f
        except OSError:
            pass                                            # the game's window was closed
        finally:
            if self.sock is not None:
                self.sock.close()
            self.done.set()

    def write(self, text):
        if self.sock is None:
            raise OSError("the game is not up yet")
        self.sock.sendall(text.encode())

    def flush(self):
        pass

    def close(self):
        self.over.set()
        if self.sock is not None:
            try:
                self.sock.shutdown(socket.SHUT_WR)          # the game lets go of a pause, then ends this
            except OSError:
                pass

    def wait(self, timeout=None):
        if not self.done.wait(timeout):
            raise subprocess.TimeoutExpired("the game's window", timeout)

    def kill(self):
        if self.sock is not None:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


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
        #: PAD-2392: another maker's run: its page state's key, its title, its Watched and the helper's command
        self._watch_other = None
        self._watch_live = False                # whether that run's game is up
        self._watch_s3 = None                   # PAD-2392: the watched modes of a Spike 3 card's run
        self.set(watch=None)

    # ---- the build ----------------------------------------------------------------------
    def _watch_build(self, project, codes, stage, arch="arm"):
        """The stage's mode object with probes in the blocks modes; ``{slug: ...}`` when it was made, else None and the
        stage is as it was: a mode that cannot be watched still plays."""
        from ..plugins.stern import block_watch as SBW
        try:
            sources, modes = SBW.watched_sources(project, codes, self._tryit_base, self._trial_modes(project))
        except Exception as e:                                  # noqa: BLE001
            self._say("Try it: the running blocks will not light up: %s" % e)
            return None
        if not modes:
            return None
        made = os.path.join(stage, "watched_" + MT.OBJECT_NAME)
        # parity: only the Spike 2 rig hands a change to the game that is up (tryit.sh live); Spike 3's has no such step
        live = arch == "arm"
        ok, out = self._run(self.compile_cmd(made, sources, **({"live": True} if live else {"arch": arch})),
                            cancel=self._tryit_cancelled)
        if ok:
            try:
                os.replace(made, os.path.join(stage, MT.OBJECT_NAME))
                if live:
                    self._live_blocks_built(keep_base(stage, self._tryit_base), modes)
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
        s3 = self._s3_slot() if self._watch_s3 and self._tryit["state"] == "live" else None
        if s3 is not None:                      # parity: dispatch, Spike 3 has its own helper
            modes = self._watch_s3
        if self._watch_other is not None and not modes:
            self._watch_show()
            return
        if modes is not self._watch_modes:
            self._watch_stop()
        if not modes:
            return
        if self._watch_proc is None and time.monotonic() - self._watch_tried > AGAIN_S:
            self._watch_tried = time.monotonic()
            self._watch_modes = modes
            self._watch = BW.Watch(modes)
            self._watch_gen += 1
            if s3 is None:                      # parity: dispatch, each era has its own helper
                cmd = self._rig_cmd("modes/tryit.sh", "watch")
            else:
                from .emulate_rig import spike3_watch_cmd
                cmd = spike3_watch_cmd(s3)
            threading.Thread(target=self._watch_run, args=(self._watch_gen, cmd),
                             daemon=True, name="modes-watch").start()
        self._watch_show()                                      # another mode may be open by now

    def _s3_slot(self):
        """The rig a Spike 3 run is on, None when the run is not one."""
        return getattr(self._emu(), "_s3_slot", None)

    def _watch_begin(self, page, label, watched, cmd, clocks=None):
        """PAD-2392: another maker's Try it was handed over: the helper waits for that run and stays with it. *page*:
        its page state's key, *watched*: the :class:`core.block_watch.Watched` its build was made with, *cmd*: the
        helper's command, or a function that gives a :class:`SocketHelper`.
        *clocks*: ``{file: seconds}`` its modes started with (PAD-2665)."""
        self._watch_stop()
        for name in watched.left_out:
            self._say("Try it: %s plays, but its running blocks will not light up: it is too big to watch" % name)
        if not watched.modes:
            return
        self._watch_other = {"page": page, "label": label, "watched": watched, "cmd": cmd, "clocks": clocks}
        self._watch = BW.Watch(watched.modes)
        self._watch_gen += 1
        threading.Thread(target=self._watch_run, args=(self._watch_gen, cmd), daemon=True, name="modes-watch").start()

    def _watch_over(self, gen):
        """That run's helper has ended, so the run has."""
        if gen == self._watch_gen and self._watch_other is not None:
            self._watch_stop()

    def _watch_run(self, gen, cmd):
        """The helper's thread: started, read until it ends."""
        from .modes_tryit import no_rig
        popen = self._watch_popen
        if popen is None and no_rig():
            return
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        try:
            proc = cmd() if callable(cmd) else (popen or subprocess.Popen)(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                               stderr=subprocess.DEVNULL, text=True,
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
        self.ctx.loop.post(self._watch_over, gen)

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
        self._watch = self._watch_modes = self._watch_other = None
        self._watch_live = False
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
                report = json.loads(line)
                if isinstance(report, dict) and report.get("live"):
                    self._watch_live = new = True
                    continue
                if isinstance(report, dict) and "took" in report:       # PAD-2746
                    self._change_took(report)
                    continue
                new = self._watch.feed(report) or new
            except ValueError:                  # what WSL itself prints around a command
                continue
        if new:
            self._watch_show()
        self.ctx.loop.after(SHOW_MS, self._watch_take, gen)

    # ---- the page -----------------------------------------------------------------------
    def _watch_shown(self):
        """The open mode of the maker whose run is watched: ``(its slug, its program)``, or ``(None, None)``."""
        run = self._watch_other
        if run is None:
            slug, program = self._watch_open
            stern = not any((self.get(k) or {}).get("on") for k in OTHER_PAGES)
            return (slug, program) if stern and slug == self._code_slug else (None, None)
        st = self.get(run["page"]) or {}
        if not self._watch_live or not st.get("on") or st.get("label") != run["label"] or st.get("kind") != "blocks" or not st.get("open"):
            return None, None
        watched = run["watched"]
        slug = next((k for k, f in watched.files.items() if f == st["open"]), st["open"])
        raw = (st.get("blocks") or {}).get("program")
        if raw is not run.get("raw") or raw is None:
            run["raw"], run["program"] = raw, watched.normalize(raw or {})
        return slug, run["program"]

    def _watch_show(self):
        """The page's ``watch``: the open mode's, when it is made of blocks and a watched run is live."""
        slug, program = self._watch_shown()
        now = None
        if self._watch is not None and slug:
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
        slug = self._watch_shown()[0]
        if self._watch is not None and slug in self._watch.modes and self._watch_ask("step " + slug):
            self._watch.stepping = True
            self._watch_show()

    @rpc
    def watch_resume(self):
        """The strip's Resume."""
        if self._watch is not None and self._watch_ask("resume"):
            self._watch.stepping = False
            self._watch_show()
