"""The Scenes tab for American Pinball (PAD-2160).

Two pages, from the card's asset lists (:mod:`..core.ap_screens`):

* Loading screen: the picture the game shows while it starts, drawn as the
  game draws it.  Its progress bar can be dragged, resized and recoloured.
* Text styles: the named styles the game's screens draw their text in, each
  with a sample; fill colour, outline colour and outline width.

Hot Wheels, Galactic Tank Force and BBQ draw their screens with AP's own
player, apiav, from screen files (:mod:`..core.ap_defs`).  For them the page
lists each file's screens; what a screen draws can be moved, resized and
recoloured.

Each change is saved to the file at once; Write puts it on the card.  The page
is ``static/js/tabs/ap_screens.js``; state goes to the Scenes tab's namespace
under ``ap``.
"""

import hashlib
import logging
import os
import tempfile

from ..core import ap_defs as D
from ..core import ap_screens as A
from .scene_fan import SceneFan

log = logging.getLogger(__name__)

_UNDO = 60
BAR = "bar"


def _label(n, a):
    """A name for an item without an id: its words or its picture."""
    t = D.DefsProject.words(a)
    if t:
        return '"%s"' % (t[:24] + ("..." if len(t) > 24 else ""))
    p = a.get("pathname")
    if isinstance(p, str):
        return p.rsplit("/", 1)[-1]
    return n.kind


def _name(n, a):
    """What the page's list calls item *n*."""
    return n.id.rsplit(".", 1)[-1] if n.id else _label(n, a)


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(int(v) for v in rgb[:3])


class ApScreens:
    def __init__(self, tab):
        self.tab = tab
        self.assets = ""
        self.proj = None
        self.page = "loading"
        self.sel = ""
        self.undo = []
        self.mark = {"seq": 0, "keys": []}
        self.error = ""
        self.kind = ""
        self.renders = 0
        self._img = ""
        self.wipe = False       # PAD-2298: the page shows the original too
        self._orig = None       # the project as it came off the card
        self._orig_img = ""
        self._samples = {}
        self.dfile = ""         # apiav: the screen file shown
        self.items = []         # apiav: [(node, depth)] of the screen shown
        self.fan = SceneFan(lambda fn, *a: tab.window.ctx.loop.post(fn, *a),
                            lambda _fan, _busy: self._push(),
                            lambda text: tab.toast(text, "info"), "fan")

    # -- state ---------------------------------------------------------------
    def _push(self, **extra):
        p = self.proj
        if isinstance(p, D.DefsProject):
            return self._push_defs(**extra)
        st = {"on": bool(p), "page": self.page, "sel": self.sel, "undo": len(self.undo), "undo_mark": self.mark,
              "changed": bool(p and p.changed()), "error": self.error}
        if p:
            styles = p.styles()
            st["pages"] = [{"id": "loading", "label": "Loading screen"}] + (
                [{"id": "styles", "label": "Text styles"}] if styles else [])
            if self.page == "loading":
                ld = p.loading()
                x, y, w, h = p.bar_rect(ld)
                st.update({
                    "img": self._img, "orig_img": self._orig_img, "origin": [0, 0], "size": list(p.screen), "screen": list(p.screen),
                    "pinned": ld["pinned"], "file": ld["file"],
                    "nodes": [{"path": BAR, "name": "Loading bar", "type": "Bar", "box": [x, y, w, h],
                               "shown": True, "movable": True, "resizable": True,
                               "border": _hex(ld["bar_border"]), "fill": _hex(ld["bar_fill"])}],
                })
            else:
                st["styles"] = [{"key": s["key"], "fill": _hex(s["interior_color"]),
                                 "line": _hex(s["line_color"]), "width": s["line_width"],
                                 "img": self._samples.get(s["key"], "")} for s in styles]
                st["file"] = styles[0]["file"] if styles else ""
        st.update(extra)
        self.tab.set(ap=st)

    def _push_defs(self, **extra):
        p = self.proj
        pages = p.pages()
        st = {"on": True, "defs": True, "page": self.page, "sel": self.sel, "undo": len(self.undo), "undo_mark": self.mark,
              "changed": bool(p.changed()), "error": self.error, "file": self.dfile,
              "files": [g["file"] for g in pages],
              "fan": self.fan.fan, "fan_busy": self.fan.busy,
              "pages": [{"id": i, "label": i} for g in pages if g["file"] == self.dfile for i in g["ids"]],
              "broken": ["%s: %s" % b for b in p.broken()]}
        if self.items:
            W, H = p.screens.get(self.items[0][0].screen, D.SCREEN_MAIN)
            nodes = []
            for n, depth in self.items:
                a = p.attrs(n)
                why = p.fixed_reason(n)
                nodes.append({
                    "path": str(n.order), "name": _name(n, a),
                    "type": n.kind, "depth": depth, "box": [round(v) for v in n.box],
                    "exact": [round(float(v), 3) for v in n.box], "shown": True,
                    "movable": not why, "resizable": not why and p.resizable(n), "fixed": why,
                    "colours": {k: _hex(c) for k, (_, c) in p.colours(n).items()},
                    "text": D.DefsProject.words(a)[:80], "picture": a.get("pathname") if isinstance(a.get("pathname"), str) else ""})
            st.update({"img": self._img, "orig_img": self._orig_img, "origin": [0, 0], "size": [W, H], "screen": [W, H], "nodes": nodes})
        st.update(extra)
        self.tab.set(ap=st)

    def close(self):
        self.assets = ""
        self.proj = self._orig = None
        self.sel = ""
        self.undo = []
        self.fan.clear()
        self.tab.set(ap={"on": False})

    def open(self, assets):
        """Open the AP card extracted to *assets*; False when it is not one
        (``kind`` says "apiav" for a title whose screens are apiav's)."""
        self.kind = ""
        same = self.proj is not None and os.path.normcase(os.path.abspath(self.assets)) == \
            os.path.normcase(os.path.abspath(assets))
        try:
            proj = A.ApProject(assets)
        except (A.ApError, OSError) as e:
            log.info("AP screens: %s", e)
            self.close()
            return False
        if proj.apiav:
            # Hot Wheels, Tank, BBQ: their screens are apiav's screen files
            self.kind = "apiav"
            try:
                proj = D.DefsProject(assets, proj.game)
            except (D.DefsError, OSError) as e:
                log.info("AP screens: %s", e)
                self.close()
                return False
            if not same or not isinstance(self.proj, D.DefsProject):
                self.sel, self.undo = "", []
                files = [g["file"] for g in proj.pages()]
                self.dfile = next((f for f in files if f.endswith("/attract.json")), files[0] if files else "")
                self.page = self._first_page(proj)
        elif not same or isinstance(self.proj, D.DefsProject):
            self.page, self.sel, self.undo = "loading", "", []
        self.assets, self.proj, self.error = assets, proj, ""
        self._orig = None
        self._render()
        self._push()
        return True

    def _folder(self):
        f = os.path.join(tempfile.gettempdir(), "pad_ap_screens")
        os.makedirs(f, exist_ok=True)
        return f

    def _fresh(self, stem, img):
        """Save *img* under a new name each time, so the page never shows a
        cached picture."""
        folder = self._folder()
        key = hashlib.md5((self.assets + "|" + stem).encode("utf-8")).hexdigest()[:12]
        for fn in os.listdir(folder):
            if fn.startswith(key + "_"):
                try:
                    os.remove(os.path.join(folder, fn))
                except OSError:
                    pass
        self.renders += 1
        path = os.path.join(folder, "%s_%d.png" % (key, self.renders))
        img.convert("RGB").save(path, optimize=False, compress_level=1)
        return path

    def fan_out(self, on):
        """Draw every item of the screen by itself, for the page to spread apart (PAD-2354);
        *on* False folds it."""
        p = self.proj
        if not on or not isinstance(p, D.DefsProject) or not self.items:
            self.fan.clear()
            return bool(not on)
        assets, game, page, pictures = self.assets, p.game, self.page, dict(p._img_cache)

        def draw():
            # the files as saved, read again: the project being edited stays with the UI thread
            proj = D.DefsProject(assets, game)
            proj._img_cache = pictures                   # decoded for the page already
            back, layers, items = proj.render_layers(page)
            return back, layers, {str(n.order): _name(n, proj.attrs(n)) for n, _ in items}

        self.fan.start(self._folder(), draw)
        return True

    def _first_page(self, p):
        for g in p.pages():
            if g["file"] == self.dfile:
                return g["ids"][0]
        return ""

    def _render_original(self):
        """The same page as it came off the card, for the wipe (PAD-2298)."""
        self._orig_img = ""
        p = self.proj
        if not self.wipe or p is None:
            return
        defs = isinstance(p, D.DefsProject)
        try:
            if self._orig is None:
                self._orig = (D.DefsProject(self.assets, p.game) if defs else A.ApProject(self.assets)).as_original()
            if defs and self.page in self._orig.by_id:
                self._orig_img = self._fresh("orig_defs", self._orig.render(self.page)[0])
            elif not defs and self.page == "loading":
                self._orig_img = self._fresh("orig_loading", self._orig.render_loading())
        except Exception as e:                           # noqa: BLE001 - the page itself still shows
            log.warning("AP screens: no original of %s: %s", self.page, e)

    def set_wipe(self, on):
        if bool(on) == self.wipe:
            return
        self.wipe = bool(on)
        if self.proj is not None:
            self._render_original()
            self._push()

    def _render(self):
        p = self.proj
        if p is None:
            return
        self.fan.clear()
        self._render_original()
        try:
            if isinstance(p, D.DefsProject):
                self.items = []
                if self.page in p.by_id:
                    img, self.items = p.render(self.page)
                    self._img = self._fresh("defs", img)
            elif self.page == "loading":
                self._img = self._fresh("loading", p.render_loading())
            else:
                self._samples = {s["key"]: self._fresh("style_" + s["key"], p.render_style(s["key"]))
                                 for s in p.styles()}
        except Exception as e:                           # noqa: BLE001 - a picture the page can do without
            log.warning("AP screens: could not draw %s: %s", self.page, e)
            self.error = "The preview could not be drawn: %s" % e

    # -- calls ---------------------------------------------------------------
    def pick_page(self, page):
        if isinstance(self.proj, D.DefsProject):
            if page != self.page and page in self.proj.by_id:
                self.page, self.sel, self.error = page, "", ""
                self._render()
            self._push()
            return
        if page in ("loading", "styles") and page != self.page:
            self.page, self.sel, self.error = page, "", ""
            self._render()
        self._push()

    def pick_file(self, rel):
        if isinstance(self.proj, D.DefsProject) and rel != self.dfile:
            self.dfile, self.sel, self.error = rel, "", ""
            self.page = self._first_page(self.proj)
            self._render()
        self._push()

    def select(self, path):
        if isinstance(self.proj, D.DefsProject):
            self.sel = path if self._node(path) is not None else ""
            self._push()
            return
        self.sel = path if path == BAR else ""
        self._push()

    def _edit(self, fn, *args, **kw):
        p = self.proj
        if p is None:
            return False
        snap = p.snapshot()
        try:
            fn(*args, **kw)
        except (A.ApError, D.DefsError, ValueError, TypeError) as e:
            p.restore(snap)
            self.tab.toast(str(e), "warn")
            return False
        if p.snapshot() == snap:
            return True
        self.undo.append(snap)
        del self.undo[:-_UNDO]
        self._render()
        self._push()
        return True

    def _set_rect(self, x, y, w, h):
        p = self.proj
        W, H = p.screen
        w, h = int(max(4, min(float(w), W))), int(max(4, min(float(h), H)))
        if p.pinned:
            # Legends of Valhalla fills its bar 1129 pixels from the left
            # edge whatever the bar's width (seen on the rig: a narrower bar
            # let the fill run out of it), so the width stays the game's own
            # and the bar stays where the whole fill fits on the screen.
            w = p.bar_rect()[2]
            x = max(0, min(int(round(float(x))), W - 2 - A.PINNED_BAR_FILL))
        else:
            x = max(-w // 2, min(int(round(float(x))), W - w // 2))
        y = max(-h // 2, min(int(round(float(y))), H - h // 2))
        # Aim at the middle of the pixel, so rounding the fraction to four
        # places can't move the bar a pixel when the game turns it back.
        vals = {"bar_x_center": (x + w // 2 + 0.5) / W, "bar_width": (w + 0.5) / W,
                "bar_height": (h + 0.5) / H}
        if not p.pinned:
            vals["bar_y_center"] = (y + h // 2 + 0.5) / H
        p.set_loading(**{k: round(min(1.0, max(0.0, v)), 4) for k, v in vals.items()})

    def _node(self, path):
        return next((n for n, _ in self.items if str(n.order) == str(path)), None)

    def _defs_box(self, path, x, y, w=None, h=None):
        p = self.proj
        n = next((m for m in p.nodes if str(m.order) == str(path)), None)
        if n is None:
            raise D.DefsError("that item is gone")
        p.set_box(n, float(x), float(y), None if w is None else float(w), None if h is None else float(h))

    def _defs_colour(self, path, which, hex_rgb):
        p = self.proj
        n = next((m for m in p.nodes if str(m.order) == str(path)), None)
        if n is None:
            raise D.DefsError("that item is gone")
        p.set_colour(n, which, hex_rgb)

    def move(self, path, dx, dy):
        if isinstance(self.proj, D.DefsProject):
            n = self._node(path)
            if n is None:
                return False
            return self._edit(self._defs_box, path, n.box[0] + float(dx), n.box[1] + float(dy))
        if path != BAR or self.proj is None:
            return False
        x, y, w, h = self.proj.bar_rect()
        return self._edit(self._set_rect, x + float(dx), y + float(dy), w, h)

    def set_box(self, path, x, y, w, h):
        if isinstance(self.proj, D.DefsProject):
            return self._edit(self._defs_box, path, x, y, w, h)
        if path != BAR or self.proj is None:
            return False
        return self._edit(self._set_rect, x, y, w, h)

    def set_item_colour(self, path, which, hex_rgb):
        if not isinstance(self.proj, D.DefsProject):
            return False
        return self._edit(self._defs_colour, path, which, hex_rgb)

    def set_colour(self, which, hex_rgb):
        if which not in ("border", "fill") or self.proj is None:
            return False
        return self._edit(self.proj.set_loading, **{"bar_" + which: hex_rgb})

    def set_style(self, key, field, value):
        if self.proj is None or field not in A.STYLE_DEFAULTS:
            return False
        return self._edit(self.proj.set_style, key, **{field: value})

    def _look(self):
        """Every item of every screen as it is: ``{item: what it says}`` (PAD-2618)."""
        p = self.proj
        if isinstance(p, D.DefsProject):
            return {str(n.order): p.attrs(n) for n in p.nodes}
        return dict({BAR: p.loading()}, **{s["key"]: s for s in p.styles()})

    def _show_changed(self, was):
        """Turn to the screen an undo changed, and have the page mark the items."""
        moved = [k for k, v in self._look().items() if was.get(k) != v]
        p = self.proj
        if isinstance(p, D.DefsProject):
            def boxes(n):                            # the containers *n* is in, nearest first
                while n is not None:
                    n = n.parent
                    if n is not None and n.id in p.by_id:
                        yield n
            nodes = [n for n in p.nodes if str(n.order) in moved]
            if nodes and not any(self.page == b.id for n in nodes for b in boxes(n)):
                shown = {(g["file"], i) for g in p.pages() for i in g["ids"]}
                at = next((b for n in nodes for b in boxes(n) if (b.file.rel, b.id) in shown), None)
                if at is not None:
                    self.dfile, self.page, self.sel = at.file.rel, at.id, ""
        elif moved and (BAR in moved) != (self.page == "loading"):
            self.page, self.sel = "loading" if BAR in moved else "styles", ""
        self.mark = {"seq": self.mark["seq"] + 1, "keys": moved}

    def undo_last(self):
        if not self.undo or self.proj is None:
            return False
        was = self._look()
        self.proj.restore(self.undo.pop())
        self._show_changed(was)
        self._render()
        self._push()
        return True

    def revert(self):
        """The files back as Extract left them (Undo brings the changes back)."""
        p = self.proj
        if p is None or not p.changed():
            return False
        self.undo.append(p.snapshot())
        p.revert()
        self._render()
        self._push()
        return True
