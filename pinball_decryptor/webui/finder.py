"""Find anything (Ctrl+K, PAD-2546): the box's Python half. The rows are webui/find_index.py's, the box is static/js/core/find.js.

A project is read once, on a worker, when the box is first opened on it, and again when its files changed. What is held is
one snapshot that is swapped, never changed in place, so a search answers on the web thread without waiting for the app.
"""
import collections
import logging
import os
import threading
import time

from . import find_index as F
from .rpc import RpcError, rpc

log = logging.getLogger(__name__)

NS = "find"
#: an older reading is made again when the box opens: files can be put in the folder outside the app
STALE_S = 600
#: the app's own time between two parts of the settings tabs' work
STEP_MS = 20
GONE = "That one is not in the project any more. The list is being read again."

#: entries: what is searched; which: the (project, maker) they are of
Snap = collections.namedtuple("Snap", "which entries stamp at")


class Finder:
    ns = NS

    def __init__(self, window):
        self.window, self.ctx = window, window.ctx
        self._snap = None                                   # the project's files and text
        self._settings = ()                                 # the settings tabs' rows, read again at every open
        self._dirty = False
        self._job = 0                                       # the newest reading; an older one's rows are dropped
        self._reading = None                                # what the running reading is of
        self._parts = None                                  # that work, while it goes on
        self._woken = None                                  # the project the settings tabs were last brought up to date for
        self.ctx.store.set(NS, building=False, built=0)

    # ---- what is open --------------------------------------------------------------------------
    def _which(self):
        mfr = self.window.current_mfr
        project = (self.window.write_assets_var.get() or "").strip()
        if mfr is None or not project or not os.path.isdir(project):
            return None
        return os.path.normcase(os.path.abspath(project)), mfr.key, project

    def _tab(self, ns):
        """The tab's service when this maker has the tab."""
        try:
            svc = self.window.service(ns)
        except AttributeError:
            return None
        return svc if getattr(svc, "_visible", False) else None

    def project_changed(self):
        """The project's files were changed by the app: the next opening reads them again."""
        self._dirty = True

    # ---- the page ------------------------------------------------------------------------------
    @rpc
    def open(self):
        """The box opened: the settings as they are now, and the project's files unless they are in already. Returns the
        settings the page itself matches (``{tab, key, label, more}``), so they are found in the language on screen too."""
        which = self._which()
        self._wake(which)
        self._settings = tuple(self._rows(self._defaults)) if which else ()
        self._open_project(which)
        # these need no project: another maker's options are kept with the game
        rows = [*self._rows(self._service), *self._rows(self._options)]
        self._say()
        return rows

    def _wake(self, which):
        """The settings tabs work out what they offer when they are first shown (PAD-1546). The box offers it before
        that, so they do it here, once for each project, a part at a time and after the files are in: side by side
        they hold each other up. The machine's own settings are read on the tab's worker, which tells
        :meth:`settings_read`."""
        if self._woken == which and not self._dirty:
            if self._parts is None:
                self._read_card()
            return
        self._woken = which
        self._parts = self._catch_up()
        self.ctx.loop.after(STEP_MS, self._step, self._parts)

    def _read_card(self):
        svc = self._tab("defaults")
        if svc is not None and self._which():
            self._rows(svc.read_card)

    def _catch_up(self):
        while self._reading is not None:
            yield "files"
        svc = self._tab("playopts")
        if svc is not None and not svc.shown():
            yield from svc.publish_parts()
        svc = self._tab("network")
        if svc is not None and not svc.shown():
            svc.publish(every=True)
        self._read_card()

    def _step(self, parts):
        """One part of it, then the app's other work: a project's first takes seconds, and the box is in use."""
        if parts is not self._parts:
            return                                          # another project's since
        try:
            next(parts)
        except StopIteration:
            self._parts = None
        except Exception:                                   # noqa: BLE001 - what the tabs know already can still be found
            log.exception("find: catching up")
            self._parts = None
        if self._parts is None:
            self._say()
        else:
            self.ctx.loop.after(STEP_MS, self._step, parts)

    def settings_read(self):
        """The Default settings tab has read (or failed to read) the machine's settings."""
        self._settings = tuple(self._rows(self._defaults)) if self._which() else ()
        self._say()

    def _say(self):
        """The box's spinner, and a new number that makes it ask again."""
        svc = self._tab("defaults")
        self.ctx.store.set(NS, building=self._reading is not None or self._parts is not None or bool(svc is not None and svc._busy),
                           built=(self.ctx.store.get(NS, "built") or 0) + 1)

    def _open_project(self, which):
        if which is None:
            self._snap, self._reading = None, None
            self._job += 1
            return
        stamp, snap = F.stamp(which[2]), self._snap
        if snap is not None and snap.which != which:
            snap = self._snap = None                        # another project's rows are never offered
        if self._reading == (which, stamp) and not self._dirty:
            return
        if snap is None or self._dirty or snap.stamp != stamp or time.monotonic() - snap.at > STALE_S:
            self._read(which, stamp)

    @rpc(loop=False)
    def search(self, query):
        snap, settings = self._snap, self._settings
        rows = settings + (snap.entries if snap is not None else ())
        return [{"kind": g["kind"], "total": g["total"], "hits": [
            {"kind": e.kind, "tab": e.tab, "key": e.key, "label": e.label[:300], "detail": e.detail[:300]}
            for e in g["hits"]]} for g in F.search(rows, query)]

    @rpc
    def leave(self):
        """Closes the pages that cover the tabs (Getting started, My machines, Custom games)."""
        for name, close in (("getting_started", "getting_started_close"), ("machines", "machines_close"),
                            ("games", "games_close")):
            if (self.ctx.store.get("shellx", name) or {}).get("open"):
                self.ctx.registry.call("shellx." + close)
        return True

    @rpc
    def go(self, kind, key):
        """Open the row's tab with the row picked and in view."""
        svc = self._tab(F.TABS.get(kind, "defaults"))
        which = self._which()
        if svc is None or which is None:
            raise RpcError(GONE)
        if kind in ("audio", "video", "image") and not os.path.isfile(os.path.join(which[2], *key.split("/"))):
            self._missing()
        self.leave()
        if kind == "text":
            ok = svc.reveal_text_row(key)
        elif kind == "setting":
            ok = svc.reveal_setting(key)
        else:
            ok = getattr(svc, "reveal_%s_slot" % kind)(key)
        if ok is False:
            self._missing()
        return True

    def _missing(self):
        self._dirty = True
        self.open()
        raise RpcError(GONE)

    # ---- reading -------------------------------------------------------------------------------
    @staticmethod
    def _rows(read):
        try:
            return list(read() or ())
        except Exception:                                   # noqa: BLE001 - one tab's rows; everything else still counts
            log.exception("find: %s", read.__name__)
            return []

    def _defaults(self):
        """The machine's own settings, once the Default settings tab has read them."""
        svc = self._tab("defaults")
        if svc is None:
            return
        rows = list(getattr(svc, "_all_rows", None) or ())
        rows += [r for r in svc.get("form") or () if r.get("type") == "row"]    # a maker with no list of them all
        seen = set()
        for r in rows:
            if r["name"] not in seen:
                seen.add(r["name"])
                num = "0x%02X" % r["id"] if isinstance(r.get("id"), int) else ""
                yield F.entry("setting", "defaults", r["name"], r["label"], "", "%s %s" % (r["name"], num))

    def _service(self):
        svc = self._tab("svcmenu")
        project = svc._project() if svc else ""
        if not project:
            return
        from ..plugins.stern import mode_project as MP
        card = MP.project_card(project)
        if card is None or not card.game_dir:               # the tab could only say that it does not know the game
            return
        for r in svc._settings(project):
            yield {"tab": "svcmenu", "key": r["key"], "label": r["name"], "more": ""}

    def _options(self):
        for ns in ("titleopts", "pagemenu"):
            svc = self._tab(ns)
            if svc is None:
                continue
            svc.publish()
            for o in svc.get("options") or () if ns == "titleopts" or svc.get("page") else ():
                label = o["name"] if ns == "titleopts" else o.get("rows")
                if label:
                    yield {"tab": ns, "key": o["key"], "label": label, "more": "%s %s" % (o["name"], o.get("does") or "")}

    def _read(self, which, stamp):
        self._job += 1
        self._dirty = False
        self._reading = (which, stamp)
        mfr = self.window.current_mfr
        kinds = [(kind, read) for kind, read in F.FILES if self._tab(F.TABS[kind]) is not None]
        self.ctx.store.set(NS, building=True)
        threading.Thread(target=self._work, args=(self._job, which, stamp, mfr, kinds), daemon=True,
                         name="find-index").start()

    def _work(self, job, which, stamp, mfr, kinds):
        entries = []
        for kind, read in kinds:
            if job != self._job:
                return
            try:
                entries.extend(read(which[2], mfr))
            except Exception:                               # noqa: BLE001 - the other kinds can still be found
                log.exception("find: %s", kind)
            self.ctx.loop.post(self._landed, job, Snap(which, tuple(entries), stamp, time.monotonic()), False)
        self.ctx.loop.post(self._landed, job, Snap(which, tuple(entries), stamp, time.monotonic()), True)

    def _landed(self, job, snap, last):
        if job != self._job:
            return
        # a second reading of the same project shows once it is whole: the first one's rows stay until then
        if last or self._snap is None or not self._whole:
            self._snap, self._whole = snap, last
        if last:
            self._reading = None
        self._say()

    _whole = False
