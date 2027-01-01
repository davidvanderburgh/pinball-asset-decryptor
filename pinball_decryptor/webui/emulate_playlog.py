"""The Sound and video log on every maker's Emulate tab but Stern Spike 2 and 3's (PAD-2754).

The window, its page and the rows' shape are :mod:`.emulate_log`'s. What differs is where the rows
come from: the rig's launcher is asked for the log (``PAD_PLAYLOG=1``), a hook in the game writes
``played.jsonl`` in the rig's folder, ``tools/ap_emu/playtail.py`` follows it beside the game, and
this keeps what it says in ``played_<tab>_<slot>.jsonl`` beside the volume file, on the app's clock.
:class:`..core.play_log.MakerLog` reads that, with the maker's own resolver for the names.

A tab has the log when its class names its maker in ``PLAYLOG``. It is carried by
:class:`.emulate_jjp_common.RigTabMixin`, which every one of those tabs is built on.
"""

import functools
import importlib
import importlib.util
import json
import logging
import os
import subprocess
import threading
import time

from ..core import play_log
from .emulate_log import EmulateLogMixin, LogWindow

log = logging.getLogger(__name__)

#: the tabs the log page may be opened for (its address names one)
TABS = ("emulate", "emulate_ap", "emulate_bof", "emulate_cgc", "emulate_dp", "emulate_jjp", "emulate_pb",
        "emulate_pedretti", "emulate_pinball2000", "emulate_sam", "emulate_spike1", "emulate_spooky")
#: a tab's own name for the game file it starts
GAME_PATHS = ("pkg_path", "fun_path", "file_path", "iso_path", "card_path", "zip_path", "img_path")


def resolver_for(spec, project):
    """The names of maker *spec* on *project*: its plugin's ``play_names.Names``, or plain file matching."""
    from ..core.registry import get_manufacturer
    key, _sep, mod = (spec or "").partition(":")
    cls, name = play_log.Files, "pinball_decryptor.plugins.%s.%s" % (key, mod or "play_names")
    try:
        if key and importlib.util.find_spec(name) is not None:
            cls = importlib.import_module(name).Names
        return cls(project, get_manufacturer(key))
    except Exception:                                      # noqa: BLE001
        log.exception("the sound and video log's names (%s)", spec)
    return play_log.Files(project)


class Keep:
    """Follows the helper beside the game and keeps its lines in the app's file (a thread of its own)."""

    def __init__(self, proc, path):
        self.proc, self.path = proc, path
        self.run, self.n = self._last()
        self.over = False

    def _last(self):
        """Which line of which run the file ends with: an app started again goes on from there."""
        run, n = None, 0
        try:
            with open(self.path, encoding="utf-8") as f:
                for line in f:
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if "run" in ev:
                        run, n = ev["run"], int(ev.get("n") or 0)
        except OSError:
            pass
        return run, n

    def line(self, raw, now=None):
        try:
            ev = json.loads(raw.decode("utf-8", "replace"))
            ago = float(ev.pop("ago", 0) or 0)
        except (ValueError, TypeError, AttributeError):
            return
        mode = "a"
        if "run" in ev:
            if ev["run"] == self.run:
                if int(ev.get("n") or 0) <= self.n:
                    return
            elif self.run is not None:
                mode = "w"                                 # another run of the game: the list starts over
            self.run, self.n = ev["run"], int(ev.get("n") or 0)
        ev["t"] = round((time.time() if now is None else now) - ago, 3)
        if self.over:
            return
        if mode == "w":
            # a reader sees a new run by a shorter file, so the old one goes before the new one grows
            try:
                os.remove(self.path)
            except OSError:
                pass
        with open(self.path, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(ev) + "\n")

    def work(self, done):
        try:
            for raw in iter(self.proc.stdout.readline, b""):
                self.line(raw)
        except (OSError, ValueError):
            pass
        done(self)

    def stop(self):
        """Never waits: the helper ends when its input does."""
        self.over = True
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        threading.Thread(target=self._reap, daemon=True).start()

    def _reap(self):
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()


class PlayLogMixin(EmulateLogMixin):
    """The other makers' half. ``_plog_new_run`` at Start, ``_plog_sync`` at every status reading,
    ``_plog_stop`` as the app closes."""

    #: the maker's key, or "maker:module" when its names are not in play_names.py; "" for a tab without the log
    PLAYLOG = ""
    #: does any of this tab's games play video clips from files
    PLAYLOG_CLIPS = True

    def _plog_init(self):
        self._elog_init()
        self._elog_win = LogWindow(self.ctx, log_line=self._log, ns=self.ns)
        self._plog_keep = None
        self._plog_retry_at = 0.0
        self._plog_closed = False
        self._plog_old = None
        self.set(play_log=bool(self.PLAYLOG), play_log_clips=self.PLAYLOG_CLIPS)

    def _plog_env(self):
        """What the launcher is told so the game's hook is in."""
        return ["PAD_PLAYLOG=1"] if self.PLAYLOG else []

    def _plog_file(self):
        d, n = self._elog_dir_slot()
        return os.path.join(d, "played_%s_%d.jsonl" % (self.ns, n))

    def _assets(self):
        var = getattr(self.window, "write_assets_var", None)
        try:
            return (var.get() or "").strip() if var is not None else ""
        except Exception:                                  # noqa: BLE001
            return ""

    def _plog_game(self):
        for name in GAME_PATHS:
            get = getattr(self, name, None)
            path = get() if callable(get) else ""
            if path:
                return path
        return ""

    def _plog_cmd(self):
        """The helper beside the running game, whichever rig that is."""
        core, name, kw = self._pad_rig()
        run = core.rig_cmd_root if getattr(self, "_boxed", False) else core.rig_cmd
        return run("../ap_emu/playtail.sh", name, **kw)

    def _plog_open(self):
        return self._popen(self._plog_cmd(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, bufsize=0)

    # -- a run, from Start to its end --------------------------------------
    def _plog_new_run(self):
        """At Start: the last run's rows go, and the list names this one from the project open now."""
        if not self.PLAYLOG:
            return
        self._plog_drop()
        path = self._plog_file()
        for p in (path, os.path.splitext(path)[0] + "_replaced.json"):
            try:
                os.remove(p)
            except OSError:
                pass
        project, game = self._assets(), self._plog_game()
        with self._elog_lock:
            self._plog_old, self._elog = self._elog or self._plog_old, None
        threading.Thread(target=self._plog_replaced, args=(project, game), name="pad-log-replaced",
                         daemon=True).start()

    def _plog_replaced(self, project, game):
        """Which rows are the user's own: this game was built from the project that is open, and the
        file is not the game's own any more. One changed since that build is not in the run."""
        try:
            from ..core import build_record
            built = build_record.project_of(game) if game else ""
            if not project or not built or not os.path.isdir(built) or not os.path.samefile(project, built):
                return
            when = os.stat(game).st_mtime
            rels = {r for r in play_log.replaced_rels(project)
                    if os.stat(os.path.join(project, *r.split("/"))).st_mtime <= when}
            lg = self._elog_get()
            with self._elog_lock:
                if self._elog is lg:
                    lg.set_replaced(rels)
        except Exception:                                  # noqa: BLE001
            log.exception("the sound and video log's replaced files")

    def _plog_sync(self):
        """The helper runs exactly while the game does."""
        if not self.PLAYLOG or self._plog_closed:
            return
        up = bool(getattr(self, "_last_up", False))
        if up and self._plog_keep is None and time.monotonic() >= self._plog_retry_at:
            self._plog_retry_at = time.monotonic() + 5.0
            try:
                path = self._plog_file()
                os.makedirs(os.path.dirname(path), exist_ok=True)
                keep = Keep(self._plog_open(), path)
            except OSError:
                return
            self._plog_keep = keep
            threading.Thread(target=keep.work, args=(functools.partial(self._post, self._plog_gone),),
                             name="pad-log-keep", daemon=True).start()
        elif not up and self._plog_keep is not None:
            self._plog_drop()

    def _plog_gone(self, keep):
        """The helper ended by itself: the next status reading starts it again."""
        if self._plog_keep is keep:
            self._plog_keep = None
            keep.stop()

    def _plog_drop(self):
        keep, self._plog_keep = self._plog_keep, None
        self._plog_retry_at = 0.0
        if keep is not None:
            keep.stop()

    def _plog_stop(self):
        self._plog_closed = True
        self._plog_drop()
        self._elog_win.shutdown()

    def _elog_get(self):
        with self._elog_lock:
            if self._elog is None:
                project = self._assets()
                self._elog = play_log.MakerLog(self._plog_file(), resolver_for(self.PLAYLOG, project), self._plog_old)
                self._plog_old = None
            return self._elog
