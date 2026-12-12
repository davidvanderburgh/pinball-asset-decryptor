"""Play options: what changes how the game plays or reports and keeps Insider Connected (PAD-1204).

David: the Modes tab's banner says a card with modes sends nothing to Insider Connected, so people reading it took
every tick on that tab to cost them Insider Connected, and the ticks had grown too crammed beside the mode list.
Handicap per player (PAD-1033), Prolonged Competition (PAD-1041), inactivity pausing the timers (PAD-1022) and
phone Wi-Fi QR codes (PAD-1894) change no score, so a card carrying only those stays on Insider Connected: they have a tab of
their own that says so. The score feed (PAD-1204) was here until it moved to the Network tab
(webui/tabs/network.py) with remote access: both only matter on the owner's home network.

The options' state and actions stay the Modes service's (``modes.set_handicap``, ``modes.set_prolonged_comp``,
``modes.set_idle_pause``, ``modes.set_wifi_qr``, the handicap levels dialog): this tab asks it to publish them for
the project and its page draws them from the ``modes`` namespace."""

from .base import TabService, rpc

#: the page's lead and the line that says Insider Connected stays (mode_project.KEEPS_IC_NOTE)
#: (no word of the mode maker: the tab shows on a Spike 2 card whatever the Modes tab's switch says)
INTRO = "Options for how the game itself plays and what it reports. Tick what you want, then Write the card."

#: Simon (2026-12-01): "Use the layout style you mocked up ... Online coop ... would be a sub category of "Play
#: Option"" - the tab's own pages, hung under it in the left column (Mockups/play-options-subtabs.html): key, label,
#: icon. Co-op & Teams holds Nathan Hestley's grid and ALTERNATIVE MODES; the two co-op pages show only with the
#: preview switch that shows co-op play (the Modes tab's)
SUBS = (("handicap", "Handicap", "handicap"), ("coop", "Co-op & Teams", "coop"), ("online", "Online co-op", "online"))
#: ... and the banner, which says Insider Connected keeps working, says what the co-op pages cost (a game played as one
#: of them stays off it; PAD-1443) whenever they are shown
COOP_IC_NOTE = ("Co-op & Teams and Online co-op are the exception: a game played as co-op, a team game or an "
                "Enhanced one stays off Insider Connected.")


class PlayOptionsTab(TabService):
    ns = "playopts"
    key = "Play Options"
    label = "Play options"
    group = "Make"
    icon = "gear"

    def __init__(self, window):
        super().__init__(window)
        from ...plugins.stern import mode_project as MP
        self.set(intro=INTRO, keeps_ic=MP.KEEPS_IC_NOTE, keeps_ic_head=MP.KEEPS_IC_HEAD, project="", sub="", subs=[],
                 online={},
                 none_why="Open or extract a Stern Spike 2 card project first (Extract tab): the options are the "
                          "project's.")

    def _modes(self):
        return self.window.service("modes")

    def publish(self):
        """The three options for the project now, from the Modes service (its state, its actions)."""
        modes = self._modes()
        project = modes.project() if modes is not None else ""
        if modes is not None:
            for name in ("_publish_handicap", "_publish_comp", "_publish_idle", "_publish_wifi_qr", "_publish_access",
                         "_publish_coop"):
                try:
                    getattr(modes, name)(project)
                except Exception:                           # noqa: BLE001 - that option just stays as it was
                    pass
        subs = self._subs(project)
        try:
            sub = self.get("sub") or ""
        except Exception:                                   # noqa: BLE001 - no store yet: the tab itself
            sub = ""
        if sub and sub not in [x["key"] for x in subs]:
            sub = ""
        self.set(project=project, subs=subs, sub=sub, online=self._online(project),
                 coop_ic=COOP_IC_NOTE if any(x["key"] != "handicap" for x in subs) else "")

    def _coop_shown(self):
        try:
            return bool(self.window.modes_preview_on())
        except Exception:                                   # noqa: BLE001 - no co-op pages then
            return False

    def _subs(self, project):
        """The pages under the tab in the left column, each with whether its option is on (the dot)."""
        if not project:
            return []
        modes = self._modes()
        st = (lambda k: modes.get(k)) if modes is not None and hasattr(modes, "get") else (lambda k: None)
        out = []
        for key, label, icon in SUBS:
            if key == "handicap":
                if not st("hand_shown") and not st("diff_shown"):     # PAD-2061: the game difficulty is here too
                    continue
                on = bool(st("hand_on")) or bool(st("diff_on"))
            elif not self._coop_shown() or not st("coop_shown"):
                continue
            elif key == "coop":
                on = bool(st("coop_on"))
            else:
                on = bool(self._online(project).get("on"))
            out.append({"key": key, "label": label, "icon": icon, "on": on})
        return out

    def _online(self, project):
        """The Online co-op page: whether the project posts to an online co-op server (set up on the Network tab) and
        whether the service menu's ONLINE CO-OP row goes on the card."""
        if not project:
            return {}
        try:
            from ...plugins.stern import online_coop as OC
            from ...plugins.stern import service_menu as SM
            st = OC.load(project)
            why = OC.problems(st) if st["on"] else []
            return {"on": bool(st["on"]), "url": st.get("url", ""), "campaign": st.get("campaign", ""),
                    "team": st.get("team", ""), "problem": why[0] if why else "",
                    "row": "online_coop" in SM.on_keys(project), "ready": bool(OC.wanted(project)),
                    "help": OC.MENU_HELP}
        except Exception:                                   # noqa: BLE001 - shown as not set up
            return {}

    @rpc
    def open_sub(self, key):
        """Open one of the tab's own pages ("" the tab itself), from the left column or another tab's link."""
        try:
            self.window.select_tab(self.ns)
        except Exception:                                   # noqa: BLE001 - already open, or no window (tests)
            pass
        self.set(sub=key if key in [k for k, _l, _i in SUBS] else "")
        self.publish()
        return True

    @rpc
    def set_online_row(self, on):
        """ONLINE CO-OP on the card or not: the Service menu tab's own row switch."""
        svc = self.window.service("svcmenu")
        ok = bool(svc is not None and svc.set_row("online_coop", bool(on)))
        self.publish()
        return ok

    def on_show(self):
        self.publish()

    # PAD-1546: behind another tab nothing is read, on_show reads it (at start
    # this was 0.3 s of reading the project's port files before the tabs came up)
    def on_project(self, folder):
        if self.shown():
            self.publish()
        else:                                               # the left column's pages, for any tab (cheap: no reads)
            modes = self._modes()
            self.set(subs=self._subs(modes.project() if modes is not None else ""))

    def on_manufacturer(self, mfr):
        if self.shown():
            self.publish()


TAB = PlayOptionsTab
