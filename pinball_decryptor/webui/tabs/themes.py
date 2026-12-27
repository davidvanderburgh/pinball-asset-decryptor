"""The Themes tab (Simon, 2026-12-16): every theme of the project, what each holds, its music and its video look.

Simon: "Themes should have its own tab, it should pick from an existing music mode in that tab. The service menu item
simply chooses a theme. In the tab we expose how many themes and what each contains. The video look should leverage
the colour profile setup - no independent controls, in the tab (like with scenes) have a side callout for the colour
profiling - same code."

A theme (plugins/stern/scene_variants.py, "image sets" in the code) is theme 1, the project as it is, and up to seven
more, each holding only what differs: pictures and their colours (made on the Images tab with the theme picked), a
video look (a colour profile over every clip, edited here in the Colors bar, the Scenes tab's side panel) and a music
mode (one of the project's, chosen here). The operator picks the theme in the game's service menu (Image Set).

The themes themselves are the image sets service's (ns ``imgsets``: names, add, rename, move, remove), so the pickers
on the Images and Scenes tabs stay in step; this tab reads them and adds what each theme holds.
"""
import logging
import os
from ...core import theme_dates
from .base import TabService, rpc


class ThemesService(TabService):
    ns = "themes"
    key = "Themes"
    label = "Themes"

    def __init__(self, window):
        super().__init__(window)
        self.set(on=False, project="", themes=[], music=[], most=8, edit=0, enabled=False, why="")

    # -- the project ---------------------------------------------------------
    def _sets(self):
        return self.window.service("imgsets")

    def _project(self):
        sets = self._sets()
        try:
            return sets._project() if sets is not None and sets._offered() else ""
        except Exception:                               # noqa: BLE001
            return ""

    _asked = (None, {})

    def _cannot(self, project):
        """What this game's themes can't change, and why; worked out once for a project (it reads the whole folder)."""
        from ...plugins import mode_themes as MT
        key = (getattr(self.mfr, "key", ""), project)
        if self._asked[0] != key:
            self._asked = (key, {k: v for k, v in MT.project_refusals(self.mfr, project).items() if v})
        return self._asked[1]

    def publish(self, why=""):
        from ...core import colour_profile as cp, staged_changes
        from ...plugins.stern import scene_variants as SV
        project = self._project()
        if not project:
            self.set(on=False, project="", themes=[], music=[], edit=0, enabled=False, why=why)
            return
        side = staged_changes.peek(project) or {}
        raw = side.get(SV.STAGED_KEY) if isinstance(side.get(SV.STAGED_KEY), dict) else {}
        names = SV.set_names(project)
        colours = SV.theme_colour_rels(side)
        scenes = {}
        for sets in (raw.get("scenes") or {}).values():
            for k in (sets or {}) if isinstance(sets, dict) else ():
                if str(k).isdigit():
                    scenes[int(k)] = scenes.get(int(k), 0) + 1
        music = SV.music_modes(project)
        themes = []
        dates = {n: SV.dates_of(project, n) for n in range(2, len(names) + 1)}         # PAD-2550
        dates = {n: d for n, d in dates.items() if d}
        over = theme_dates.clashes(dates)
        for n, name in enumerate(names, 1):
            pictures = len(SV.set_pictures(project, n)) if n > 1 else 0
            own = cp.own_profile(project, "videos", SV.video_key(n))
            look = SV.video_look(project, n, side)
            m = SV.music_of(project, n)
            themes.append({
                "n": n, "name": name,
                "pictures": pictures,
                "clips": len(SV.set_clips(project, n)) if n > 1 else 0,     # Simon (2026-12-16): its own videos
                "missing": self._missing(project, n),                      # Simon: "GOOD" or how many are gone
                **dict(zip(("saved", "saved_to"), self._saved(project, n, side))),
                "colours": len(colours.get(n) or ()),
                "scenes": scenes.get(n, 0),
                "video_on": SV.video_switched(project, n, side),
                "video_own": own is not None,
                "video_name": (look.label() if look is not None else (own.label() if own is not None else "")),
                "video_shows": look is not None,
                "music": m if 1 <= m <= len(music) else 0,
                "dates": dates.get(n),
                "dates_over": [names[k - 1] for k in over.get(n) or ()],    # worn instead of it on some of its days
            })
        edit = int(self.get("edit", 0) or 0)
        if edit > len(names):
            edit = 0
        # Simon (2026-12-16): the THEMES row picks the theme on the machine (IMAGE SET the pictures only)
        try:
            from ...plugins.stern import service_menu as SM
            ticked = SM.on_keys(project)
        except Exception:                               # noqa: BLE001
            ticked = set()
        from ...plugins import mode_themes as MT
        self.set(include=self._include())
        self.set(on=True, project=project, enabled=SV.themes_on(project), themes=themes, music=music,
                 most=SV.MAX_SETS, edit=edit, why=why,
                 rows={"themes": "themes" in ticked, "image_set": "image_set" in ticked},
                 page=MT.by_page(self.mfr), can_date=theme_dates.offered(self.mfr),
                 no=self._cannot(project))

    # ---- Simon (2026-12-16): save a theme, load one ----------------------------------------------------------------
    @staticmethod
    def _saved(project, n, side):
        from ...plugins.stern import theme_file as TF
        return TF.saved(project, n, side)

    @staticmethod
    def _missing(project, n):
        from ...plugins.stern import theme_file as TF
        try:
            return TF.missing(project, n)
        except Exception:                               # noqa: BLE001 - none known then
            return []

    #: Simon (2026-12-16): "three ticks - graphics, video, audio please" - which files go inside a saved theme
    INCLUDE = {"pictures": True, "videos": False, "music": False}

    def _include(self):
        got = dict(self.INCLUDE)
        got.update({k: bool(v) for k, v in (self.get("include") or {}).items() if k in got})
        return got

    @rpc
    def set_include(self, kind, on):
        if kind not in self.INCLUDE:
            return False
        got = self._include()
        got[kind] = bool(on)
        self.set(include=got)
        return True

    @rpc
    def save_theme(self, n):
        """Theme *n* into a theme file the person names."""
        from ...plugins.stern import theme_file as TF
        project = self._project()
        names = SV_names(project)
        n = int(n)
        if not project or not 1 <= n <= len(names):
            return False
        path = self.window.ask_save("theme_file", "Save theme %d (%s)" % (n, names[n - 1]),
                                    initialfile=TF._safe(names[n - 1]) + TF.EXT, defaultextension=TF.EXT,
                                    filetypes=[("Theme", "*" + TF.EXT), ("All files", "*.*")])
        if not path:
            return False
        try:
            man = TF.save(project, n, path, **self._include())
        except (OSError, TF.ThemeFileError) as e:
            self.publish(why="The theme was not saved: %s." % e)
            return False
        TF.remember(project, n, path if path.lower().endswith(TF.EXT) else path + TF.EXT)
        self.publish()
        self.log("Themes: saved theme %d (%s) to %s - %d picture(s), %d video(s)%s%s%s%s." % (
            n, names[n - 1], path, len(man["pictures"]), len(man["clips"]),
            ", %d edited scene(s)" % len(man["scenes"]) if man.get("scenes") else "",
            ", a video look" if man.get("look") else "", ", music" if man.get("music") else "",
            (" - inside: %s" % ", ".join(k for k, v in man["inside"].items() if v)) if any(man["inside"].values())
            else " - every file by where it is"), "success")
        return True

    @rpc
    def load_pick(self):
        """The theme file to load, and what loading it as a new theme would meet (:func:`.theme_file.check`)."""
        from ...plugins.stern import theme_file as TF
        project = self._project()
        if not project:
            return None
        path = self.window.ask_open("theme_file", "Load a theme", [("Theme", "*" + TF.EXT), ("All files", "*.*")])
        if not path:
            return None
        try:
            info = TF.check(project, path)
        except (OSError, TF.ThemeFileError) as e:
            self.publish(why="The theme was not loaded: %s." % e)
            return None
        self._loading = path
        info["path"] = path
        info["names"] = SV_names(project)
        return info

    @rpc
    def load_check(self, into=0):
        """What loading the picked file into theme *into* (0: a new one) would meet."""
        from ...plugins.stern import theme_file as TF
        path = getattr(self, "_loading", None)
        if not path:
            return None
        info = TF.check(self._project(), path, into=int(into or 0))
        info["path"] = path
        return info

    @rpc
    def load_apply(self, into=0, answers=None):
        """Load the picked file (into theme *into*, 0: a new one), each conflict as *answers* says."""
        from ...plugins.stern import theme_file as TF
        path = getattr(self, "_loading", None)
        project = self._project()
        if not path or not project:
            return None
        try:
            got = TF.load(project, path, into=int(into or 0), answers=answers or {})
        except (OSError, TF.ThemeFileError) as e:
            self.publish(why="The theme was not loaded: %s." % e)
            return None
        except Exception as e:                          # noqa: BLE001 - a theme the project cannot take
            self.publish(why="The theme was not loaded: %s." % e)
            return None
        self._loading = None
        try:
            TF.remember(project, got["n"], path)        # as the file holds it: not to be saved again yet
        except Exception:                               # noqa: BLE001
            pass
        # Simon: "loaded into images and video as well as the theme tab" - the tabs that show a theme re-read it
        sets = self._sets()
        cur = sets.current() if sets is not None else 1
        for ns in ("images", "video", "text_scenes"):
            svc = self.window.service(ns)
            hook = getattr(svc, "on_image_set", None)
            if hook is not None:
                try:
                    hook(cur)
                except Exception:                       # noqa: BLE001 - one tab's trouble never stops the load
                    logging.getLogger(__name__).exception("on_image_set %s", ns)
        self.log("Themes: loaded %s as theme %d (%s): %d part(s) set, %d skipped, %d file(s) missing." % (
            os.path.basename(path), got["n"], got["name"], len(got["done"]), len(got["skipped"]),
            len(got["missing"])), "success" if not got["missing"] else "warning")
        self._changed()
        return got

    @rpc
    def reveal(self, path):
        """Simon: "take the user to the file location in explorer" - the file where it is, else its folder."""
        from ..shellx_common import reveal_in_file_manager
        if not path:
            return False
        target = path
        while target and not os.path.exists(target):
            up = os.path.dirname(target)
            if up == target:
                return False
            target = up
        reveal_in_file_manager(target)
        return True

    def _tick_row(self, on=True):
        """THEMES on the card or off it, through the Service menu tab's own switch."""
        try:
            svc = self.window.service("svcmenu")
            return bool(svc.set_row("themes", bool(on)))
        except Exception:                               # noqa: BLE001
            logging.getLogger(__name__).exception("themes row")
            return False

    @rpc
    def tick_row(self, on=True):
        got = self._tick_row(on)
        self.publish()
        return got

    def _do(self, fn, *args):
        from ...plugins.stern import scene_variants as SV
        project = self._project()
        if not project:
            self.publish()
            return {"ok": False, "why": "Open a Stern Spike 2 or Spike 3 project first."}
        try:
            got = fn(project, *args)
        except SV.SceneVariantError as e:
            why = str(e)
            self.publish(why=why[:1].upper() + why[1:] + ".")
            return {"ok": False, "why": self.get("why")}
        self._changed()
        return {"ok": True, "n": got}

    def _changed(self):
        """The themes changed: this tab, the pickers on Images and Scenes, the Write tab's list."""
        sets = self._sets()
        if sets is not None:
            try:
                sets.publish()
            except Exception:                           # noqa: BLE001
                pass
        self.publish()

    # -- the page's calls ----------------------------------------------------
    @rpc
    def set_enabled(self, on):
        """Themes on for the project (the same switch as the Images tab's Advanced "Themes")."""
        from ...plugins.stern import scene_variants as SV
        got = self._do(SV.set_themes_on, bool(on))
        if on and got.get("ok"):
            self._tick_row(True)                        # Simon (2026-12-16): themes on - the THEMES row goes on the card
            self.publish()
        return got

    @rpc
    def add(self, name=""):
        from ...plugins.stern import scene_variants as SV
        got = self._do(SV.add_set, name)
        if got.get("ok"):
            self.set(edit=0)
        return got

    @rpc
    def rename(self, n, name):
        from ...plugins.stern import scene_variants as SV
        return self._do(SV.rename_set, int(n), name)

    @rpc
    def move(self, n, to):
        sets = self._sets()
        got = sets.move(n, to) if sets is not None else {"ok": False}
        self.publish()
        return got

    @rpc
    def remove(self, n):
        sets = self._sets()
        got = sets.remove(n) if sets is not None else {"ok": False}
        if got.get("ok"):
            self.set(edit=0)                            # (remove_set renumbers the looks and the music too)
        self.publish()
        return got

    @rpc
    def set_music(self, n, m):
        """Theme *n* plays music mode *m* (0: the Music Mode row decides, as without themes)."""
        from ...plugins.stern import scene_variants as SV
        return self._do(SV.set_music, int(n), int(m or 0))

    @rpc
    def set_dates(self, n, start, end):
        """Theme *n* is worn by itself from *start* to *end* ("MM-DD") every year (PAD-2550; "": never)."""
        from ...plugins.stern import scene_variants as SV
        return self._do(SV.set_dates, int(n), {"from": start, "to": end} if start else None)

    @rpc
    def set_video(self, n, on):
        """Theme *n*'s video look on or off (the Colors bar's switch for it)."""
        from ...plugins.stern import scene_variants as SV
        got = self._do(SV.set_video_on, int(n), bool(on))
        if got.get("ok") and on:
            self.set(edit=int(n))
        return got

    @rpc
    def edit(self, n):
        """The theme whose video look the Colors bar shows (0: none)."""
        n = int(n or 0)
        self.set(edit=n if 0 <= n <= len(self.get("themes") or []) else 0)
        return self.get("edit")

    @rpc
    def pictures(self, n):
        """Show theme *n* on the Images tab (the page then opens it)."""
        sets = self._sets()
        if sets is not None:
            sets.pick(int(n))
        return True

    @rpc
    def refresh(self):
        self.publish()
        return True

    # -- the shell's events --------------------------------------------------
    def on_project(self, folder):
        self.set(edit=0)
        self.publish()

    def on_manufacturer(self, mfr):
        # the Video tab's "Video looks" button is for a maker with themes only
        from ...plugins import mode_themes as MT
        self.set(stern=MT.offered(mfr))
        self.publish()

    def on_show(self):
        self.publish()

    def reload_assets_tabs(self):
        self.publish()



def SV_names(project):
    from ...plugins.stern import scene_variants as SV
    return SV.set_names(project) if project else []


TAB = ThemesService
