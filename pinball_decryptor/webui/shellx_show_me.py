"""Show me (PAD-2606): the Python half of a guided walk through the real
controls, started from a task of the Getting started page.

The walk itself is the page's (``static/js/core/walk.js`` draws it,
``static/js/core/walk_steps.js`` has the steps).  It presses nothing: the user
does, on their own project.  What it needs from here is what the app looked
like when it began, so that leaving half way can put it back:

* ``show_me_begin``   closes the page and remembers the tab, the paths and
  every replacement and text edit there was;
* ``show_me_changed`` says what the user picked since;
* ``show_me_leave``   goes back to where the walk began and, when asked to,
  puts back what was picked since, and nothing older;
* ``show_me_end``     the walk was finished: everything stays.
"""

import logging
import os

from .rpc import rpc

log = logging.getLogger(__name__)

#: The boxes a walk asks for a file or a folder in: (tab, key).  An Emulate
#: tab names its own after what that maker ships.
PATHS = (("extract", "source"), ("extract", "input"), ("extract", "output"), ("modpack", "port_imgs"))
EMULATE_KEYS = ("card", "pkg", "fun", "file", "img", "iso")

#: Where each Replace tab keeps its picks ({file in the project: the user's
#: file}) and the folder they are for.
PICKS = {"audio": "_assign", "video": "_assign", "images": "_assignments"}


class ShowMeMixin:
    """Mixed into the ``shellx`` service."""

    _show_me = None

    # -- what there is now ---------------------------------------------------
    def _sm_store(self, ns, key):
        return self.ctx.store.get(ns, key)

    def _sm_paths(self):
        out = {}
        for ns, key in PATHS:
            out[(ns, key)] = self._sm_store(ns, key) or ""
        for svc in self.window.tabs:
            if str(svc.ns).startswith("emulate"):
                for key in EMULATE_KEYS:
                    v = self._sm_store(svc.ns, key)
                    if isinstance(v, str):
                        out[(svc.ns, key)] = v
        return out

    def _sm_picks(self, ns):
        """``(folder, busy, picks)`` of a Replace tab.  A theme's own picks
        are keyed ``(theme, file)``."""
        svc = self.window.service(ns)
        if svc is None:
            return "", False, {}
        busy = bool(self._sm_store(ns, "scanning"))
        if ns == "text":
            return (getattr(svc, "_text_scan_dir", "") or "", busy,
                    {i: r["replacement"] for i, r in enumerate(getattr(svc, "_text_rows", None) or ())
                     if r.get("replacement")})
        folder = getattr(svc, "_scan_dir", "") or ""
        picks = dict(getattr(svc, PICKS[ns], None) or {})
        if ns != "audio" and folder:
            for (n, rel), path in self._sm_theme_picks(ns, folder).items():
                picks[(n, rel)] = path
        return folder, busy, picks

    @staticmethod
    def _sm_theme_picks(ns, folder):
        from ..plugins.stern import scene_variants as SV
        out = {}
        try:
            names = (SV.load(folder) or {}).get("names") or []
            read = SV.set_clips if ns == "video" else SV.set_pictures
            for n in range(2, len(names) + 1):
                for rel, path in read(folder, n).items():
                    out[(n, rel)] = path
        except Exception:                               # noqa: BLE001
            log.exception("show me: themes")
        return out

    def _sm_games(self):
        """The rows of the Multi-boot list."""
        return len(self._sm_store("multiboot", "rows") or [])

    def _sm_picked(self):
        """{tab: {what: what it was before, None = nothing}} of the picks made
        since the walk began.  A tab whose project opened or is still being
        listed since then has nothing picked yet: what it holds now is where
        the count starts."""
        sm, out = self._show_me, {}
        for ns in ("audio", "video", "images", "text"):
            folder, busy, now = self._sm_picks(ns)
            was = sm["picks"].get(ns)
            if was is None or was[1] or busy or was[0] != folder:
                sm["picks"][ns] = (folder, busy, now)
                continue
            diff = {k: was[2].get(k) for k in set(was[2]) | set(now) if was[2].get(k) != now.get(k)}
            if diff:
                out[ns] = diff
        return out

    # -- the page's calls ------------------------------------------------------
    @rpc
    def show_me_begin(self):
        """A walk starts: close the page, remember how things are."""
        if self._gs_open:
            self._gs_open = False
            self._gs_publish()
        shell = self.ctx.store.get
        last = shell("shell", "last_run") or {}
        self._show_me = {
            "view": shell("shell", "view"), "tab": shell("shell", "tab"),
            "mfr": (shell("shell", "mfr") or {}).get("key"),
            "runs": int(last.get("n") or 0),
            "paths": self._sm_paths(), "games": self._sm_games(),
            "flash": bool(self._sm_store("write", "flash_dlg")),
            "mb": bool(self._sm_store("multiboot", "dlg")),
            "picks": {ns: self._sm_picks(ns) for ns in ("audio", "video", "images", "text")}}
        return True

    @rpc
    def show_me_changed(self):
        """How many of each the user picked since the walk began:
        ``{"audio": 0, "video": 1, ..., "paths": 0, "games": 0}``."""
        if self._show_me is None:
            return {}
        picked = self._sm_picked()
        out = {ns: len(picked.get(ns, ())) for ns in ("audio", "video", "images", "text")}
        out["paths"] = len(self._sm_paths_changed())
        out["games"] = max(0, self._sm_games() - self._show_me["games"])
        return out

    def _sm_ran(self):
        """Did a run end or start since the walk began?  Then the paths
        belong to a project that is really there."""
        last = self.ctx.store.get("shell", "last_run") or {}
        return self.window.is_running() or int(last.get("n") or 0) != self._show_me["runs"]

    def _sm_paths_changed(self):
        if self._sm_ran():
            return {}
        now = self._sm_paths()
        return {k: v for k, v in self._show_me["paths"].items() if now.get(k, "") != v}

    @rpc
    def show_me_end(self):
        """The walk was finished: what it did stays."""
        self._show_me = None
        return True

    @rpc
    def show_me_leave(self, put_back=False):
        """Left half way: the tab it began on, no dialog the walk opened,
        and with *put_back* the picks as they were.  A run is never
        stopped."""
        sm = self._show_me
        if sm is None:
            return False
        running = self.window.is_running()
        if put_back:
            for ns, was in self._sm_picked().items():
                try:
                    self._sm_restore(ns, was)
                except Exception:                       # noqa: BLE001
                    log.exception("show me: put back %s", ns)
            self._sm_restore_games(sm["games"])
        if not running:
            if not sm["flash"] and self._sm_store("write", "flash_dlg"):
                self._sm_call("write", "flash_close")
            if not sm["mb"] and self._sm_store("multiboot", "dlg") == "build":
                self._sm_call("multiboot", "build_cancel")
        if put_back:
            self._sm_restore_paths(self._sm_paths_changed())
        self._show_me = None
        mfr = (self.ctx.store.get("shell", "mfr") or {}).get("key")
        if sm["view"] == "picker":
            if not running:
                self.window.back_to_picker()
        elif sm["mfr"] == mfr and sm["tab"] and sm["tab"] != self.ctx.store.get("shell", "tab"):
            self.window.select_tab(sm["tab"])
        return True

    # -- putting back ------------------------------------------------------------
    def _sm_call(self, ns, name, *args):
        try:
            return getattr(self.window.service(ns), name)(*args)
        except Exception:                               # noqa: BLE001
            log.exception("show me: %s.%s", ns, name)
            return None

    def _sm_restore(self, ns, was):
        svc = self.window.service(ns)
        if ns == "text":
            rows = svc._text_rows
            for i, old in was.items():
                rows[i]["replacement"] = old or ""
            svc._save_text_manifest()
            svc._refresh_list(changed=list(was))
            if svc._current in was:
                svc.select(svc._current)
            return
        themed = {k: v for k, v in was.items() if isinstance(k, tuple)}
        plain = {k: v for k, v in was.items() if not isinstance(k, tuple)}
        gone = [rel for rel, old in plain.items() if not old]
        if gone:
            (svc._clear_replacement_picks if ns == "images" else svc._clear_picks)(gone)
        older = {rel: old for rel, old in plain.items() if old}
        if older:
            getattr(svc, PICKS[ns]).update(older)
            if ns == "video":
                svc._save_staged()
            else:
                svc._save_staged_changes()
            (svc._refresh_image_list if ns == "images" else svc._refresh_list)()
        if themed:
            from ..plugins.stern import scene_variants as SV
            put = SV.set_clip if ns == "video" else SV.set_picture
            for (n, rel), old in themed.items():
                put(svc._scan_dir, n, rel, old)
            svc.on_image_set(svc._video_theme() if ns == "video" else svc._image_set())

    def _sm_restore_games(self, n):
        while self._sm_games() > n:
            before = self._sm_games()
            self._sm_call("multiboot", "row_action", before - 1, "del")
            if self._sm_games() >= before:
                return

    def _sm_restore_paths(self, was):
        if ("extract", "source") in was:
            self._sm_call("extract", "set_source", was.pop(("extract", "source")))
        for (ns, key), old in was.items():
            try:
                self.window.set(ns, key, old)
            except Exception:                           # noqa: BLE001
                log.exception("show me: put back %s.%s", ns, key)
        folder = was.get(("extract", "output"))
        cb = self.window.cb.get("on_project_folder_picked")
        if folder and cb is not None and os.path.isdir(folder):
            cb(folder)
