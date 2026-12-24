"""The Scenes tab (PAD-251): every scene of the card, drawn as the machine draws it, and the
scene editor.  It used to be a floating window over the other tabs; it is a page of its own
now, like Modes.

The scenes' state and calls stay where they always were, in the Text tab's
:class:`~..text_scenes.TextScenesService` (namespace ``text_scenes``): the Images, Text, Video
and Fonts jumps ("Show in Scenes…", "Scenes…") open it there and it brings this tab forward.
This service only says which project the page shows and keeps it in step with the project
folder.  The page is ``static/js/tabs/scenes.js``.

PAD-2160: a game made with Godot (Barrels of Fun, Looney Tunes, Stern Spike 3 Pokemon) has its
scenes in the Godot project the Extract tab recovers; those open in :mod:`..godot_scenes`
instead (``kind`` "godot", the state under ``godot``).
"""

import os

from ..ap_screens import ApScreens
from ..godot_scenes import GodotScenes
from ..rpc import rpc
from .base import TabService


class ScenesTab(TabService):
    ns = "scenes"
    key = "Scenes"

    def __init__(self, window):
        super().__init__(window)
        self._folder_var = None
        self.godot = GodotScenes(self)
        self.ap = ApScreens(self)
        self.set(folder="", empty="", kind="", godot={"on": False}, ap={"on": False})

    def forget_project(self):
        """PAD-2343: the project goes back to an earlier state: nothing held here may be shown or written again."""
        self.godot.close()
        self.godot.undo.clear()
        self.ap.close()

    def _scenes(self):
        text = self.window.service("text")
        return getattr(text, "scenes", None)

    def _assets(self):
        text = self.window.service("text")
        try:
            return (text._assets_path() or "").strip() if text is not None else ""
        except Exception:                                # noqa: BLE001
            return ""

    def _showing(self):
        return self.ctx.store.get("shell", "tab") == self.ns

    def _hook_folder(self):
        """The project folder is the Extract tab's (``write_assets_var``); a new one while this
        page shows (the Project menu) opens its scenes."""
        var = getattr(self.window, "write_assets_var", None)
        if var is None or var is self._folder_var:
            return
        self._folder_var = var
        try:
            var.trace_add("write", lambda *_a: self.ctx.loop.post(self._folder_changed))
        except Exception:                                # noqa: BLE001
            pass

    def _folder_changed(self):
        if self._showing():
            self.show_project()

    def show_project(self):
        """Open the scenes of the current project folder (nothing is re-read when it is the one
        already showing)."""
        self._hook_folder()
        svc = self._scenes()
        assets = self._assets()
        # PAD-2160: a Godot game's scenes (and Spike 3 Pokemon's, which has no Stern scene trees)
        # PAD-2160: American Pinball's loading screen, text styles and screen files
        if self.cap("ap_screens"):
            if assets and os.path.isdir(assets) and self.ap.open(assets):
                self.set(empty="", folder=assets, kind="ap")
                return True
            self.set(empty=("apiav" if self.ap.kind == "apiav" else "no_ap")
                     if assets and os.path.isdir(assets) else "no_project",
                     folder="", kind="ap", maker="ap")
            return False
        if self.cap("godot_scenes") or self.cap("scenes"):
            if assets and os.path.isdir(assets) and self.godot.open(assets):
                self.set(empty="", folder=assets, kind="godot")
                return True
            if not self.cap("scenes"):
                self.set(empty="no_godot" if assets and os.path.isdir(assets) else "no_project",
                         folder="", kind="godot", maker=getattr(self.mfr, "key", "") or "")
                return False
        self.set(kind="")
        if svc is None:
            self.set(empty="unavailable", folder="")
            return False
        if not assets or not os.path.isdir(assets):
            self.set(empty="no_project", folder="")
            return False
        self.set(empty="", folder=assets)
        if svc.is_open() and os.path.normcase(os.path.abspath(svc.assets_dir)) == \
                os.path.normcase(os.path.abspath(assets)):
            # the same project: redraw the scene, since another tab may have changed a
            # picture or a font since it was drawn (DragonRR: "auto update")
            svc.refresh_view()
            return True
        opened = bool(svc.open(assets))
        # PAD-513: the Text tab's scan reads the card again for a project read by an older
        # build (the boxes the game fills in); opening Scenes first starts it too
        text = self.window.service("text")
        if opened and text is not None and not _same(getattr(text, "_text_scan_dir", ""), assets):
            try:
                text._maybe_rescan()
            except Exception:                            # noqa: BLE001
                pass
        return opened

    # -- the Godot scenes (PAD-2160) ----------------------------------------
    @rpc
    def g_project(self, i):
        self.godot.pick_project(i)

    @rpc
    def g_scene(self, rel):
        self.godot.pick_scene(rel)

    @rpc
    def g_select(self, path):
        self.godot.select(path)

    @rpc
    def g_wipe(self, on):
        self.godot.set_wipe(on)

    @rpc
    def g_fan(self, on):
        return self.godot.fan_out(on)

    @rpc
    def g_move(self, path, dx, dy):
        return self.godot.move(path, dx, dy)

    @rpc
    def g_box(self, path, x, y, w, h):
        return self.godot.set_box(path, x, y, w, h)

    @rpc
    def g_colour(self, path, hex_rgb, alpha=None):
        return self.godot.set_colour(path, hex_rgb, alpha)

    @rpc
    def g_tint(self, path, hex_rgb, alpha=None):
        return self.godot.set_tint(path, hex_rgb, alpha)

    @rpc
    def g_visible(self, path, on):
        return self.godot.set_visible(path, on)

    @rpc
    def g_text(self, path, value):
        return self.godot.set_text(path, value)

    @rpc
    def g_undo(self):
        return self.godot.undo_last()

    @rpc
    def g_revert(self):
        return self.godot.revert()

    # -- American Pinball (webui/ap_screens.py) -----------------------------
    @rpc
    def a_page(self, page):
        self.ap.pick_page(page)

    @rpc
    def a_select(self, path):
        self.ap.select(path)

    @rpc
    def a_wipe(self, on):
        self.ap.set_wipe(on)

    @rpc
    def a_fan(self, on):
        return self.ap.fan_out(on)

    @rpc
    def a_move(self, path, dx, dy):
        return self.ap.move(path, dx, dy)

    @rpc
    def a_box(self, path, x, y, w, h):
        return self.ap.set_box(path, x, y, w, h)

    @rpc
    def a_colour(self, path, hex_rgb):
        return self.ap.set_colour(path, hex_rgb)

    @rpc
    def a_file(self, rel):
        self.ap.pick_file(rel)

    @rpc
    def a_icolour(self, path, which, hex_rgb):
        return self.ap.set_item_colour(path, which, hex_rgb)

    @rpc
    def a_style(self, key, field, value):
        return self.ap.set_style(key, field, value)

    @rpc
    def a_undo(self):
        return self.ap.undo_last()

    @rpc
    def a_revert(self):
        return self.ap.revert()

    # -- hooks -------------------------------------------------------------
    def refresh_after_revert(self):
        """PAD-569: Reset… closed the scenes (their undo could put back what it reset); the
        page shows them again, as they are now."""
        if self._showing():
            self.show_project()

    def on_show(self):
        self.show_project()

    def on_manufacturer(self, mfr):
        # the Text tab closed the scenes of the previous manufacturer; if this page stays
        # the selected one it opens the scenes again
        self.set(folder="", empty="", kind="")
        self.godot.close()
        self.ap.close()
        if getattr(self, "_visible", False):
            self.ctx.loop.post(self._folder_changed)


def _same(a, b):
    return bool(a) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


TAB = ScenesTab
