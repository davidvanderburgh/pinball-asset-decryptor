"""The Scenes tab for a game made with Godot (PAD-2160): Barrels of Fun,
Spooky's Looney Tunes, Stern Spike 3 Pokemon.

It lays out the text scenes of the project's recovered Godot project
(``<assets>/godot_project``, the Extract tab's "Godot project" box): pick a
scene, click an item, move it, resize it, recolour or hide it.  Each change is
saved to the scene file at once, as the Godot editor would; Write compiles the
changed scenes back into the game.  The scene logic is
:mod:`..core.godot_scenes`; the page is ``static/js/tabs/godot_scenes.js``.

State goes to the Scenes tab's namespace under ``godot``.
"""

import hashlib
import logging
import os
import tempfile

from ..core import godot_scenes as G
from .scene_fan import SceneFan

log = logging.getLogger(__name__)

_UNDO = 60


class GodotScenes:
    def __init__(self, tab):
        self.tab = tab
        self.assets = ""
        self.projects = []
        self.project = ""
        self.scene = None
        self.sel = ""
        self.undo = {}                 # (project, rel) -> [text, ...]
        self.mark = {"seq": 0, "keys": []}
        self.cache = {}
        self.renders = 0
        self.error = ""
        self.wipe = False              # PAD-2298: the page shows the original too
        self._orig_img = ""
        self.fan = SceneFan(lambda fn, *a: tab.window.ctx.loop.post(fn, *a),
                            lambda _fan, _busy: self._push(),
                            lambda text: tab.toast(text, "info"), "fan")

    # -- state ---------------------------------------------------------------
    def _push(self, **extra):
        s = self.scene
        st = {
            "on": True,
            "projects": [os.path.basename(p) if p != os.path.join(self.assets, G.PROJECT_DIR)
                         else "" for p in self.projects],
            "project": self.projects.index(self.project) if self.project in self.projects else 0,
            "scenes": self._scenes,
            "rel": s.rel if s else "",
            "nodes": [s.info(n) for n in s.nodes] if s else [],
            "sel": self.sel,
            "img": self._img if s else "",
            "orig_img": self._orig_img if s else "",
            "origin": list(self._origin) if s else [0, 0],
            "size": list(self._size) if s else [0, 0],
            "screen": list(s.viewport) if s else [0, 0],
            "undo_mark": self.mark,
            "undo": len(self.undo.get((self.project, s.rel), ())) if s else 0,
            "changed": bool(s and G.original_text(self.project, s.rel) not in (None, s.text)),
            "error": self.error,
            "fan": self.fan.fan,
            "fan_busy": self.fan.busy,
        }
        st.update(extra)
        self.tab.set(godot=st)

    def close(self):
        self.assets = ""
        self.projects = []
        self.project = ""
        self.scene = None
        self.sel = ""
        self.cache = {}
        self.fan.clear()
        self.tab.set(godot={"on": False})

    def is_for(self, assets):
        return bool(self.assets) and os.path.normcase(os.path.abspath(self.assets)) == \
            os.path.normcase(os.path.abspath(assets))

    def open(self, assets):
        """Open the Godot scenes of project folder *assets*; False when it has
        no recovered Godot project."""
        projects = G.find_projects(assets) if assets and os.path.isdir(assets) else []
        if not projects:
            self.close()
            return False
        if self.is_for(assets) and self.project in projects:
            self.projects = projects
            self._refresh_list()
            if self.scene is not None:
                try:
                    self._load(self.scene.rel, keep_sel=True)
                except Exception:                        # noqa: BLE001
                    self.scene = None
            self._push()
            return True
        self.assets = assets
        self.projects = projects
        self.project = projects[0]
        self.scene = None
        self.sel = ""
        self.cache = {}
        self._refresh_list()
        first = self._scenes[0]["rel"] if self._scenes else ""
        if first:
            self._load(first)
        self._push()
        return True

    def _refresh_list(self):
        self._scenes = G.list_scenes(self.project) if self.project else []

    def _load(self, rel, keep_sel=False):
        self.error = ""
        self.scene = G.Scene(self.project, rel)
        if not keep_sel or self.sel not in self.scene.by_path:
            self.sel = ""
        self._render()

    def _render(self):
        s = self.scene
        self.fan.clear()
        orig, area = None, s.bounds()
        if self.wipe:
            try:
                orig = G.OriginalScene(self.project, s.rel, self.assets)
                area = G.union(area, orig.bounds())
                orig = orig.render(self.cache, area=area)
            except Exception as e:                       # noqa: BLE001 - the scene itself still shows
                log.warning("Godot scenes: no original of %s: %s", s.rel, e)
                orig, area = None, s.bounds()
        img = s.render(self.cache, area=area)
        self._origin = area[:2]
        self._size = img.size
        folder = self._folder()
        key = hashlib.md5((self.project + "|" + s.rel).encode("utf-8")).hexdigest()[:12]
        self.renders += 1
        # a new name each time, so the page never shows a cached picture
        for fn in os.listdir(folder):
            if fn.startswith(key + "_"):
                try:
                    os.remove(os.path.join(folder, fn))
                except OSError:
                    pass
        path = os.path.join(folder, "%s_%d.png" % (key, self.renders))
        img.convert("RGB").save(path, optimize=False, compress_level=1)
        self._img = path
        self._orig_img = ""
        if orig is not None:
            self._orig_img = path[:-4] + "o.png"
            orig.convert("RGB").save(self._orig_img, optimize=False, compress_level=1)

    @staticmethod
    def _folder():
        folder = os.path.join(tempfile.gettempdir(), "pad_godot_scenes")
        os.makedirs(folder, exist_ok=True)
        return folder

    # -- calls ---------------------------------------------------------------
    def fan_out(self, on):
        """Draw every item by itself, for the page to spread apart (PAD-2354); *on* False
        folds it."""
        s = self.scene
        if not on or s is None:
            self.fan.clear()
            return bool(not on)
        project, rel, cache = self.project, s.rel, dict(self.cache)
        area = tuple(self._origin) + tuple(self._size)

        def draw():
            # the scene as saved, read again: the one being edited stays with the UI thread
            scene = G.Scene(project, rel)
            back, layers = scene.render_layers(cache, area)
            return back, layers, {n.path: n.name for n in scene.nodes}

        self.fan.start(self._folder(), draw)
        return True

    def set_wipe(self, on):
        """Draw the scene as it came off the card too, for the wipe."""
        if bool(on) == self.wipe:
            return
        self.wipe = bool(on)
        if self.scene is not None:
            self._render()
            self._push()

    def pick_project(self, i):
        i = int(i)
        if 0 <= i < len(self.projects) and self.projects[i] != self.project:
            self.project = self.projects[i]
            self.scene = None
            self.sel = ""
            self._refresh_list()
            if self._scenes:
                self._load(self._scenes[0]["rel"])
        self._push()

    def pick_scene(self, rel):
        try:
            self._load(rel)
        except (OSError, G.SceneError) as e:
            self.error = str(e)
        self._push()

    def select(self, path):
        self.sel = path or ""
        self._push()

    def _edit(self, fn, *args):
        s = self.scene
        if s is None:
            return False
        before = s.text
        try:
            fn(*args)
        except G.SceneError as e:
            s.text = before
            s._parse()
            self.tab.toast(str(e), "warn")
            return False
        if s.text == before:
            return True
        stack = self.undo.setdefault((self.project, s.rel), [])
        stack.append(before)
        del stack[:-_UNDO]
        s.save()
        self._after_change()
        return True

    def _after_change(self):
        s = self.scene
        self._render()
        for r in self._scenes:
            if r["rel"] == s.rel:
                r["changed"] = G.original_text(self.project, s.rel) not in (None, s.text)
        self._push()

    def move(self, path, dx, dy):
        return self._edit(self.scene.move, path, float(dx), float(dy)) if self.scene else False

    def set_box(self, path, x, y, w, h):
        return self._edit(self.scene.set_box, path, float(x), float(y), float(w), float(h)) \
            if self.scene else False

    def set_colour(self, path, hex_rgb, alpha=None):
        return self._edit(self.scene.set_colour, path, hex_rgb, alpha) if self.scene else False

    def set_tint(self, path, hex_rgb, alpha=None):
        return self._edit(self.scene.set_tint, path, hex_rgb, alpha) if self.scene else False

    def set_visible(self, path, on):
        return self._edit(self.scene.set_visible, path, bool(on)) if self.scene else False

    def set_text(self, path, value):
        return self._edit(self.scene.set_text, path, str(value)) if self.scene else False

    def undo_last(self):
        s = self.scene
        stack = self.undo.get((self.project, s.rel)) if s else None
        if not stack:
            return False
        was = {n.path: s.info(n) for n in s.nodes}
        s.text = stack.pop()
        s._parse()
        s.save()
        self.mark = {"seq": self.mark["seq"] + 1,          # PAD-2618: the items it changed, for the page to show
                     "keys": [n.path for n in s.nodes if was.get(n.path) != s.info(n)]}
        self._after_change()
        return True

    def revert(self):
        """The scene back as Extract recovered it (the undo keeps what it was)."""
        s = self.scene
        if s is None:
            return False
        orig = G.original_text(self.project, s.rel)
        if orig is None or orig == s.text:
            return False
        self.undo.setdefault((self.project, s.rel), []).append(s.text)
        s.text = orig
        s._parse()
        s.save()
        self._after_change()
        return True
