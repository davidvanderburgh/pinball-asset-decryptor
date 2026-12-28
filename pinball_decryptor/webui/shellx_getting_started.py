"""The Getting started page (PAD-813): short videos and steps for the jobs a
new user comes for.  It opens by itself the first time the app starts (and
at every start while "Show this when the app opens" is ticked), and Getting started
in the top bar brings it back.  That button can be hidden (PAD-2311); the gear
menu's "Getting started…" always opens the page.

State ``shellx.getting_started``: ``open``, ``at_launch``, ``in_bar``, ``flow``, ``tasks``
(each with its video and poster path, for the page's ``mediaUrl``) and
``note``; and ``shellx.bar_names``, the tick for the top bar's other buttons.  The content is :mod:`.getting_started`; the page is
``GettingStarted`` in ``static/js/shell.js``.
"""

import logging
import os

from . import getting_started as GS
from .rpc import rpc

log = logging.getLogger(__name__)

SETTING = "getting_started_at_launch"
BAR_SETTING = "getting_started_in_top_bar"           # absent = shown
NAMES_SETTING = "top_bar_names"                      # PAD-2287: absent = icons whose names slide out
SAVER_SETTING = "screensaver"                         # PAD-2541: absent = off


class GettingStartedMixin:
    """Mixed into the ``shellx`` service."""

    def _gs_init(self):
        settings = getattr(self.app, "_settings", None)
        if not isinstance(settings, dict):
            settings = {}
        self._gs_open = GS.opens_at_launch(settings)
        if self._gs_open and SETTING not in settings:
            # a new user sees it once; the tick brings it back every start
            self._gs_store(SETTING, False)
        self._gs_publish()

    def _gs_store(self, key, value):
        settings = getattr(self.app, "_settings", None)
        if not isinstance(settings, dict):
            return
        settings[key] = bool(value)
        try:
            self.app._save_settings()
        except Exception:                               # noqa: BLE001
            log.exception("save settings (getting started)")

    def _gs_tab(self, tab):
        """The rail tab *tab* is for the open manufacturer, or "".  Every
        maker's Emulate tab has a name of its own (emulate_jjp, emulate_ap)."""
        rail = [t.get("ns") for t in self.ctx.store.get("shell", "tabs") or [] if t.get("visible")]
        if tab == "emulate":
            return next((ns for ns in rail if ns == tab or str(ns).startswith("emulate_")), "")
        return tab if tab in rail else ""

    def _gs_publish(self):
        settings = getattr(self.app, "_settings", None) or {}
        tasks = []
        for t in GS.TASKS:
            video = GS.video_path(t["id"])
            poster = GS.video_path(t["id"], "jpg")
            tasks.append({
                "id": t["id"], "title": t["title"], "tab": t["tab"], "go": t["go"],
                "steps": list(t["steps"]),
                "video": video if os.path.isfile(video) else "",
                "poster": poster if os.path.isfile(poster) else ""})
        self.set(bar_names=bool(settings.get(NAMES_SETTING, False)),
                 screensaver=bool(settings.get(SAVER_SETTING, False)), getting_started={
            "open": bool(self._gs_open),
            "at_launch": bool(settings.get(SETTING, False)),
            "in_bar": bool(settings.get(BAR_SETTING, True)),
            "flow": [{"tab": a, "what": b} for a, b in GS.FLOW],
            "tasks": tasks, "note": GS.NOTE,
            "problems": [{"title": a, "text": b} for a, b in GS.PROBLEMS]})

    @rpc
    def getting_started_open(self):
        self._gs_open = True
        if getattr(self, "_mach_open", False):          # PAD-1585: one page over the app at a time
            self.machines_close()
        if getattr(self, "_games_open", False):
            self.games_close()
        self._gs_publish()
        return True

    @rpc
    def getting_started_close(self):
        self._gs_open = False
        self._gs_publish()
        return True

    @rpc
    def getting_started_at_launch(self, value):
        self._gs_store(SETTING, value)
        self._gs_publish()
        return True

    @rpc
    def top_bar_names(self, value):
        """Keep the names of the top bar's icons out, or let them slide out when pointed at."""
        self._gs_store(NAMES_SETTING, value)
        self._gs_publish()
        return True

    @rpc
    def screensaver(self, value):
        """Show the table that plays itself when the app has been left alone, or never."""
        self._gs_store(SAVER_SETTING, value)
        self._gs_publish()
        return True

    @rpc
    def getting_started_in_bar(self, value):
        """Show or hide the top bar's Getting started button."""
        self._gs_store(BAR_SETTING, value)
        self._gs_publish()
        return True

    @rpc
    def getting_started_guide(self, key):
        """A written guide on GitHub: the first-mod walkthrough or Common
        problems."""
        url = GS.guide_url(key)
        if not url:
            return False
        self.open_link_checked(url, what="the user guide")
        return True

    @rpc
    def getting_started_go(self, task_id):
        """A task's button: close the page and open its tab when the open
        manufacturer has it, else the picker to choose one."""
        task = next((t for t in GS.TASKS if t["id"] == task_id), None)
        self._gs_open = False
        self._gs_publish()
        shell = self.ctx.store.get("shell", "view")
        tab = self._gs_tab(task["tab"]) if task is not None and task["tab"] and shell == "mfr" else ""
        if tab:
            self.window.select_tab(tab)
            return tab
        return ""
