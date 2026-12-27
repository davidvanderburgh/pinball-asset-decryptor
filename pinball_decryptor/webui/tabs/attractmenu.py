"""The Attract menu tab (Simon, 2026-12-14).

Simon: "this is not really a "Practice Menu" anymore is it. It is an Attract Menu and like the service menu lets give
it it's own tab above service menu. All settings for it should be in there including countdown".

The menu both flipper buttons open in attract (CHOOSE YOUR MODE OF PLAY): how long it waits (its countdown and the
service menu's MENU COUNTDOWN row, plugins/stern/start_menu.py), and its PRACTICE folders - their layout on a map,
the menu style, the controls, the List's size, colours and help lines (plugins/stern/practice_menu.py). The settings
were on two Play options pages; their reading and saving stay the Play options service's (the project and the Modes
service are its), this tab shows them and asks it to save."""

import os

from ...core.one_look import one_look
from .base import TabService, rpc


class AttractMenuTab(TabService):
    ns = "attractmenu"
    key = "Start Menu"                                  # Simon (2026-12-16): "we rename ours to Start Menu"
    label = "Start menu"
    group = "Make"
    icon = "list"

    def __init__(self, window):
        super().__init__(window)
        self._read_cards = set()                            # the renamed cards read (or being read) for their game
        self.set(project="", practice={}, startmenu={}, game_text={}, left_out=[],
                 none_why="Open or extract a Stern Spike 2 or Spike 3 card project first (Extract tab): the menu is the project's.")

    # ---- Simon (2026-12-23: "pop a box up ... Add a check box for each to never show this again but add the facility to
    # turn it back on somewhere"): the two welcome tips (startmenu_tips.js), kept app-wide
    TIPS = ("map", "preview")

    def _show_tips(self):
        self.set(tips={k: self._pref("startmenu_tip_" + k, bool) is not False for k in self.TIPS})

    @rpc
    def set_tip(self, key, on):
        """Show the welcome tip *key* (None: both) or never again."""
        for k in self.TIPS:
            if key in (None, k):
                self._remember_pref("startmenu_tip_" + k, bool(on))
        self._show_tips()
        return True

    def _po(self):
        return self.window.service("playopts")

    def _project(self):
        po = self._po()
        try:
            return po._project() if po is not None else ""
        except Exception:                                   # noqa: BLE001 - no project yet
            return ""

    @one_look()                                             # PAD-2581: the project's card and ports found once
    def publish(self):
        self._show_tips()
        po = self._po()
        project = self._project()
        if po is None or not project:
            self.set(project="", practice={}, startmenu={}, game_text={}, left_out=[])
            return
        self._read_card(project)
        links = self._links(project)
        from ...plugins.stern import start_menu as SM
        self.set(left_out=SM.left_out(project, every=True))          # PAD-2371: what a Spike 3 build leaves out
        self.set(project=project, practice=po._practice(project, links.get("challenges")),
                 startmenu=po._start_menu(project), game_text=self._game_text(project), links=links)

    def _read_card(self, project):
        """Simon (2026-12-22): a renamed card's file name does not say its game, so the menu showed STANDARD alone until
        another tab had read the card: its own index is read once, off the UI loop (it opens the image), then the tab
        is drawn again."""
        import threading
        from ...plugins.stern import mode_project as MP
        try:
            card = MP.project_card(project)
            image = card.image if card is not None and not card.game_dir else ""
        except Exception:                                   # noqa: BLE001 - no card recorded: nothing to read
            return
        if not image or image in self._read_cards or MP.probed_card_title(image) is not None:
            return
        self._read_cards.add(image)
        work = threading.Thread(target=MP.probe_card_title, args=(image,), daemon=True, name="startmenu-card-probe")

        def wait():
            if work.is_alive():
                self.ctx.loop.after(250, wait)
            elif self.shown():
                self.publish()
        work.start()
        self.ctx.loop.after(250, wait)

    # ---- Simon (2026-12-16: "The new work we are doing should read from anything existing in the attract area"): what
    # other tabs set that touches this menu - the Attract tab's flipper code and its clips (PAD-1746), its hidden
    # screens / Replace (PAD-1407) and the modes' challenge champions (PAD-660), the Audio tab's attract flipper sounds
    # (PAD-641) and the Modes tab's modes that are challenges of their own on this menu (PAD-615, folders PAD-1715)
    def _links(self, project):
        out = {"code": None, "sounds": 0, "hidden": 0, "replaced": False, "champions": True, "challenges": []}
        try:
            from ...plugins.stern import attract_items as AI
            rec = AI.load(project)
            if rec.code and rec.code_items:
                out["code"] = {"words": AI.code_words(rec.code), "items": len(rec.code_items)}
            out["hidden"] = len(rec.hidden)
            out["champions"] = bool(rec.champions)
            at = self.window.service("attract")
            if at is not None and out["hidden"]:
                out["replaced"] = bool(at.get("replaced"))
        except Exception:                                   # noqa: BLE001 - unreadable: nothing told
            pass
        try:
            from ...plugins.stern import sound_modes as SMo
            out["sounds"] = len(SMo.load(project).attract or [])
        except Exception:                                   # noqa: BLE001
            pass
        out["challenges"] = self._own_challenges(project)
        return out

    def _own_challenges(self, project):
        """``[{name, folder}]`` - the project's modes that add a challenge of their own to this menu (the folder a blocks
        mode names, "" at the top)."""
        out = []
        ms = self.window.service("modes")
        if ms is None:
            return out
        try:
            from ...plugins.stern import block_modes as BM
            for _slug, spec in sorted((getattr(ms, "_found", None) or {}).items()):
                if ms._is_own_challenge(spec):
                    out.append({"name": spec.name.strip().upper(), "folder": ""})
            for slug, name in ms._blocks_modes():
                try:
                    program = BM.load(project, slug)
                except (OSError, ValueError):
                    continue
                for sc in program.get("scripts") or []:
                    hat = sc.get("hat") or {}
                    if hat.get("kind") == "challenge" and hat.get("challenge") == BM.CHALLENGE_NEW:
                        out.append({"name": str(program.get("name") or name).strip().upper(),
                                    "folder": BM.challenge_folder(hat).upper()})
                        break
        except Exception:                                   # noqa: BLE001 - the Modes tab not ready: none told
            return out
        return out

    def _after(self, ok):
        self.publish()
        return ok

    # ---- the countdown (start_menu.py)
    @rpc
    def set_start_menu(self, count):
        """The start menu's countdown: seconds, or None for the game's own."""
        po = self._po()
        return self._after(bool(po is not None and po.set_start_menu(count)))

    @rpc
    def set_start_menu_row(self, on, key=None):
        """MENU COUNTDOWN (or *key*: CUSTOM START MENUS) on the card or not: the Service menu tab's own row switch."""
        po = self._po()
        return self._after(bool(po is not None and po.set_start_menu_row(on, key)))

    @rpc
    def set_start_menus(self, on):
        """Simon (2026-12-17): the custom start menus on or off for the card."""
        po = self._po()
        return self._after(bool(po is not None and po.set_start_menus(on)))

    # ---- Simon (2026-12-18: "Let the player add their own colour schemes with save and load options"): the List's
    # colours kept under a name of the user's (every project offers them), removed, saved to a file, loaded from one
    def _colors_now(self):
        from ...plugins.stern import practice_menu as PM
        project = self._project()
        cols = PM.options(project)["colors"] if project else {}
        return {k: cols.get(k, d) for k, d, _w in PM.COLORS}

    @rpc
    def keep_scheme(self, name):
        """The List's colours now, kept as the user's own scheme *name*."""
        from ...plugins.stern import practice_menu as PM
        if not PM._scheme_name(name):
            self.toast("Give the colors a name first.", "error")
            return False
        key = PM.save_own_scheme(name, self._colors_now())
        if key is None:
            self.toast("PAD already has a scheme of that name. Pick another name.", "error")
            return False
        self.toast("Kept the colors as %s." % PM._scheme_name(name), "success")
        self._after(True)
        return key                                      # (the page shows it picked)

    @rpc
    def remove_scheme(self, key):
        from ...plugins.stern import practice_menu as PM
        return self._after(PM.remove_own_scheme(key))

    @rpc
    def save_scheme_file(self, name=""):
        """The List's colours now, to a file to share."""
        import json
        from ...plugins.stern import practice_menu as PM
        name = PM._scheme_name(name) or "My colors"
        path = self.window.ask_save("startmenu_colors", "Save the start menu colors", initialfile="%s.json" % name,
                                    defaultextension=".json", filetypes=[("Start menu colors", "*.json"), ("All files", "*.*")])
        if not path:
            return False
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(PM.scheme_file(name, self._colors_now()), f, indent=1)
        except OSError as e:
            self.toast("Could not save the colors: %s" % e, "error")
            return False
        self.toast("Saved %s" % os.path.basename(path), "success")
        return True

    @rpc
    def load_scheme_file(self):
        """Colors saved before: used on this project's menu now, and kept with the user's own schemes."""
        import json
        from ...plugins.stern import practice_menu as PM
        path = self.window.ask_open("startmenu_colors", "Load start menu colors",
                                    filetypes=[("Start menu colors", "*.json"), ("All files", "*.*")])
        if not path:
            return False
        try:
            with open(path, encoding="utf-8") as f:
                got = PM.read_scheme_file(json.load(f))
        except (OSError, ValueError) as e:
            self.toast("Could not read the colors: %s" % e, "error")
            return False
        if not got:
            self.toast("That file is not a start menu color scheme.", "error")
            return False
        name, cols = got
        if PM.save_own_scheme(name, cols) is None:      # a name PAD's own scheme has: kept under another
            PM.save_own_scheme(name + " (loaded)", cols)
        po = self._po()
        own = {k: v for (k, d, _w) in PM.COLORS for v in [cols[k]] if v != d}
        ok = bool(po is not None and po.set_practice_options({"colors": own}))
        if ok:
            self.toast("Loaded the colors %s." % name, "success")
        return self._after(ok)

    # ---- the PRACTICE folders (practice_menu.py)
    @rpc
    def set_practice_layout(self, folders):
        """Simon's example layout on the card (True), or the plain menu (GAME MODES and FLIPPER TECHNIQUES)."""
        po = self._po()
        return self._after(bool(po is not None and po.set_practice_layout(folders)))

    @rpc
    def set_practice_options(self, changes):
        """The menu style, the controls and the List's size and colours (a change that leaves no way back is refused)."""
        po = self._po()
        return self._after(bool(po is not None and po.set_practice_options(changes)))

    @rpc
    def set_practice_tree(self, tree, unused=None):
        """The layout as the map left it, and its Not used list when given."""
        po = self._po()
        return self._after(bool(po is not None and po.set_practice_tree(tree, unused)))

    # ---- Simon (2026-12-14: "don't hard code any changes to them, maintain current functionality but wherever possible
    # expose the ability to do whatever the user wants"): a co-op entry to Not used and back is co-op's own grid
    # (Play options > Co-op & Teams): its group's styles off, then the ones it had put back
    @rpc
    def set_coop_shown(self, key, on):
        """Show (*on*) or hide the co-op entry *key* by co-op's own grid."""
        from ...core import staged_changes
        from ...plugins.stern import coop_play as CP
        from ...plugins.stern import practice_menu as PMn
        project = self._project()
        group = next((g for k, _n, g in PMn.COOP_KINDS if k == key), None)
        if not project or not group or not CP.load(project):
            return False
        mask = CP.load_grid(project)
        data = staged_changes.load(project)
        pm = dict(data.get(PMn.STAGED_KEY)) if isinstance(data.get(PMn.STAGED_KEY), dict) else {}
        was = dict(pm.get("coop_was") or {})
        if on:
            for st in (was.pop(group, None) or list(CP.STYLES_DEFAULT)):
                if st in CP.STYLES_DEFAULT:
                    CP.save_grid(project, group, st, True)
        else:
            was[group] = [st for st in CP.STYLES_DEFAULT if mask & CP.grid_bit(group, st)]
            for st in CP.STYLES_DEFAULT:
                CP.save_grid(project, group, st, False)
        data = staged_changes.load(project)                 # save_grid wrote co-op's part: ours on top of it
        pm = dict(data.get(PMn.STAGED_KEY)) if isinstance(data.get(PMn.STAGED_KEY), dict) else pm
        if was:
            pm["coop_was"] = was
        else:
            pm.pop("coop_was", None)
        if pm:
            data[PMn.STAGED_KEY] = pm
        staged_changes.save(project, data)
        po = self._po()
        if po is not None:
            po.publish()
        self.publish()
        return True

    # Simon (2026-12-15: "ALL of the original boxes that were grey are not draggable"): one of co-op's styles dragged
    # to Not used and back - its cell in co-op's own grid (the same as Play options > Co-op & Teams)
    @rpc
    def set_style_shown(self, group, style, on):
        """Switch *style* of co-op's *group* (standard, coop, teams, challenge) on or off in co-op's grid."""
        from ...plugins.stern import coop_play as CP
        project = self._project()
        if not project or group not in CP.GRID_GROUPS or style not in CP.STYLES_DEFAULT or not CP.load(project):
            return False
        if not on and (group, style) in CP.GRID_ALWAYS:
            return False
        CP.save_grid(project, group, style, bool(on))
        po = self._po()
        if po is not None:
            po.publish()
        self.publish()
        return True

    # ---- Simon (2026-12-14: "this is all editable in the service menu preview"): the game's own lines on its start
    # menu (CHOOSE YOUR MODE OF PLAY, STANDARD, NORMAL PLAY, the hint ...) are the Text tab's rows: a change made on the
    # screen is that tab's replacement, for every row with those words, as the Text tab's own Apply does
    GAME_LINES = ("CHOOSE YOUR MODE OF PLAY", "STANDARD", "COMPETITION", "CHALLENGE", "NORMAL PLAY",
                  "ALL RANDOMNESS REMOVED", "USE FLIPPERS TO CHANGE / START TO SELECT")

    def _text_rows(self, project):
        """The Text tab's rows for *project* (its own list when it has this project's open, so its next save keeps
        ours), and that tab when it is the one holding them."""
        from ...core import text_manifest
        tt = self.window.service("text")
        try:
            if tt is not None and tt._text_rows and os.path.normcase(os.path.abspath(tt._text_scan_dir or "")) \
                    == os.path.normcase(os.path.abspath(project)):
                return tt._text_rows, tt
        except Exception:                                   # noqa: BLE001 - its list unreadable: the file's
            pass
        return text_manifest.load(project), None

    def _game_text(self, project):
        """``{original: {"now": the words shown, "most": the most characters}}`` for :data:`GAME_LINES` the Text tab has
        rows for."""
        from .. import text_rules as R
        rows, _tt = self._text_rows(project)
        out = {}
        for line in self.GAME_LINES:
            mine = [r for r in rows if r.get("original") == line and not R.row_part(r)]
            if not mine:
                continue
            rep = next((r.get("replacement") for r in mine if r.get("replacement")), "")
            out[line] = {"now": rep or line, "most": max(1, min(R.row_budget(r) for r in mine))}
        return out

    @rpc
    def set_game_text(self, original, new):
        """One of the game's own start-menu lines changed on the screen: the Text tab's replacement for every row with
        those words (blank or the same words: back to the game's)."""
        import os as _os
        from .. import text_rules as R
        from ...core import text_manifest
        project = self._project()
        if not project or original not in self.GAME_LINES:
            return False
        new = " ".join(str(new or "").split()).upper()
        eff = "" if not new or new == original else new
        rows, tt = self._text_rows(project)
        mine = [r for r in rows if r.get("original") == original and not R.row_part(r)]
        if not mine:
            self.toast("The Text tab has no row for \"%s\" in this project." % original, "error")
            return False
        too = [r for r in mine if eff and R.row_len(r, eff) > R.row_budget(r)]
        if too:
            self.toast(R.too_long_message(too[0], eff), "error")
            return False
        if tt is not None:
            tt._set_replacements([(r, eff) for r in mine])
        else:
            for r in mine:
                r["replacement"] = eff
            text_manifest.save(project, rows)
        self.publish()
        return True

    # ---- Simon (2026-12-14: "The preview doesn't really look like it does on the table"): the game's own start menu,
    # drawn by PAD with the words the machine shows at this step (plugins/stern/start_screen.py)
    @rpc
    def screen_picture(self, words):
        """A data URL of the start menu as the game draws it with *words* (entry, sub, hint, count, dim); None when PAD
        can't draw this game's (the page then draws its own)."""
        project = self._project()
        if not project or not isinstance(words, dict):
            return None
        from ...plugins.stern import start_screen as SS
        from ...plugins.stern import practice_menu as PM
        at = PM.options(project).get("pos", {}).get("help") or (0, 0)
        return SS.picture(project, entry=str(words.get("entry") or ""), sub=str(words.get("sub") or ""),
                          hint=str(words.get("hint") or ""), count=str(words.get("count") or ""),
                          dim=bool(words.get("dim")), title=str(words.get("title") or ""),
                          dim_pct=PM.options(project).get("dim", PM.DIM_DEFAULT),
                          help_text=str(words.get("help") or ""), help_at=tuple(at))

    # ---- Simon (2026-12-18: "allow the user to move and reposition all items on the preview screen and have that
    # reflected in the actual game"): where each line of the start menu is, and moving one
    @rpc
    def screen_parts(self):
        """The game's own lines (start_screen.parts) and PAD's own (the help line, the List panel) with their offsets."""
        project = self._project()
        if not project:
            return None
        from ...plugins.stern import start_screen as SS
        from ...plugins.stern import practice_menu as PM
        got = SS.parts(project)
        if got is None:
            return None
        got["pad"] = PM.options(project).get("pos", {})
        return got

    @rpc
    def move_part(self, node, dx, dy):
        """A game line *node* (a number), or PAD's "help" / "list", moved to (dx, dy) from where it starts."""
        project = self._project()
        if not project:
            return False
        dx, dy = float(dx), float(dy)
        if node in ("help", "list", "bar"):
            from ...plugins.stern import practice_menu as PM
            pos = dict(PM.options(project).get("pos", {}))
            pos[node] = [round(dx), round(dy)]
            po = self._po()
            return self._after(bool(po is not None and po.set_practice_options({"pos": pos})))
        from ...plugins.stern import start_screen as SS
        ok = SS.move_part(project, int(node), dx, dy)
        return self._after(ok)

    # ---- Simon (2026-12-14: "we MUST be as consistent as possible across as many areas as possible"): the Service menu
    # tab's Save layout / Load layout / Clear, for this menu
    LAYOUT_FILE_KIND = "pad-attract-menu-layout"

    @rpc
    def clear_layout(self):
        """No folders: every PRACTICE folder taken off the map (PAD's own folders then sit at the end of PRACTICE)."""
        po = self._po()
        return self._after(bool(po is not None and po.set_practice_tree([])))

    @rpc
    def save_layout(self):
        """The menu as it is, to a file: the PRACTICE folders, their help lines, the style and the countdown."""
        import json
        import os
        from ...plugins.stern import practice_menu as PMn
        from ...plugins.stern import start_menu as SMn
        project = self._project()
        if not project:
            return False
        path = self.window.ask_save("attractmenu_layout", "Save the start menu layout",
                                    initialfile="Start menu layout.json", defaultextension=".json",
                                    filetypes=[("Start menu layout", "*.json"), ("All files", "*.*")])
        if not path:
            return False
        tree = PMn.load(project)
        out = {"kind": self.LAYOUT_FILE_KIND, "version": 1, "v": PMn.LAYOUT_V,     # v: the tree is the whole menu
               PMn.TOUR_KEY: PMn.TOUR_SEEN,
               "tree": tree if tree is not None else PMn.clean(PMn.PLAIN), "options": PMn.options(project),
               "unused": PMn.load_unused(project),
               "countdown": SMn.load(project).get("count")}
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(out, f, indent=1)
        except OSError as e:
            self.toast("Could not save the layout: %s" % e, "error")
            return False
        self.toast("Saved %s" % os.path.basename(path), "success")
        return True

    @rpc
    def load_layout(self):
        """A layout saved before, onto this project."""
        import json
        import os
        from ...plugins.stern import practice_menu as PMn
        from ...plugins.stern import start_menu as SMn
        project = self._project()
        if not project:
            return False
        path = self.window.ask_open("attractmenu_layout", "Load a start menu layout",
                                    filetypes=[("Start menu layout", "*.json"), ("All files", "*.*")])
        if not path:
            return False
        try:
            with open(path, encoding="utf-8") as f:
                st = json.load(f)
        except (OSError, ValueError) as e:
            self.toast("Could not read the layout: %s" % e, "error")
            return False
        if not isinstance(st, dict) or st.get("kind") != self.LAYOUT_FILE_KIND or not isinstance(st.get("tree"), list):
            self.toast("That file is not a start menu layout.", "error")
            return False
        try:
            # PR #101 review: the whole file is read before anything is kept (a damaged one changes nothing), and a
            # menu saved whole goes back as it was - PAD's folders alone get the game's own entries put round them
            opts = st["options"] if isinstance(st.get("options"), dict) else {}
            unused = st["unused"] if isinstance(st.get("unused"), list) else []
            if st.get("v") == PMn.LAYOUT_V or PMn.has_own_entries(st["tree"]) or PMn.has_own_entries(unused):
                tree, unused = PMn.clean(st["tree"]), PMn.clean(unused)
                tree, unused = PMn.with_tournament(project, tree, unused, st.get(PMn.TOUR_KEY) == PMn.TOUR_SEEN)
            else:
                tree, unused = PMn.takeover_tree(project, dict(opts, v=None, tree=st["tree"], unused=unused))
            opts = {k: v for k, v in PMn.clean_options(opts).items() if k in PMn.OPTION_KEYS and k in opts}
            count = st.get("countdown")
            if not isinstance(count, int) or isinstance(count, bool):
                count = None
            elif not SMn.COUNT_MIN <= count <= SMn.COUNT_MAX:
                raise ValueError("The countdown is %d to %d seconds." % (SMn.COUNT_MIN, SMn.COUNT_MAX))
            PMn.save(project, tree, unused, from_map=True)
            if opts:
                PMn.save_options(project, **opts)
            if "countdown" in st:
                SMn.save(project, count)
        except Exception as e:                              # noqa: BLE001 - a damaged file, told
            self.toast("Could not load the layout: %s" % e, "error")
            return False
        self.publish()
        self.toast("Loaded %s" % os.path.basename(path), "success")
        return True

    def on_show(self):
        self.publish()

    def on_project(self, folder):
        if self.shown():
            self.publish()

    def on_manufacturer(self, mfr):
        if self.shown():
            self.publish()


TAB = AttractMenuTab
