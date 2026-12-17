"""The Scenes tab for American Pinball (PAD-2160).

Two pages, from the card's asset lists (:mod:`..core.ap_screens`):

* Loading screen: the picture the game shows while it starts, drawn as the
  game draws it.  Its progress bar can be dragged, resized and recoloured.
* Text styles: the named styles the game's screens draw their text in, each
  with a sample; fill colour, outline colour and outline width.

Each change is saved to the file at once; Write puts it on the card.  The page
is ``static/js/tabs/ap_screens.js``; state goes to the Scenes tab's namespace
under ``ap``.
"""

import hashlib
import logging
import os
import tempfile

from ..core import ap_screens as A

log = logging.getLogger(__name__)

_UNDO = 60
BAR = "bar"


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
        self.error = ""
        self.kind = ""
        self.renders = 0
        self._img = ""
        self._samples = {}

    # -- state ---------------------------------------------------------------
    def _push(self, **extra):
        p = self.proj
        st = {"on": bool(p), "page": self.page, "sel": self.sel, "undo": len(self.undo),
              "changed": bool(p and p.changed()), "error": self.error}
        if p:
            styles = p.styles()
            st["pages"] = [{"id": "loading", "label": "Loading screen"}] + (
                [{"id": "styles", "label": "Text styles"}] if styles else [])
            if self.page == "loading":
                ld = p.loading()
                x, y, w, h = p.bar_rect(ld)
                st.update({
                    "img": self._img, "origin": [0, 0], "size": list(p.screen), "screen": list(p.screen),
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

    def close(self):
        self.assets = ""
        self.proj = None
        self.sel = ""
        self.undo = []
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
            self.close()
            self.kind = "apiav"
            return False
        if not same:
            self.page, self.sel, self.undo = "loading", "", []
        self.assets, self.proj, self.error = assets, proj, ""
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

    def _render(self):
        p = self.proj
        if p is None:
            return
        try:
            if self.page == "loading":
                self._img = self._fresh("loading", p.render_loading())
            else:
                self._samples = {s["key"]: self._fresh("style_" + s["key"], p.render_style(s["key"]))
                                 for s in p.styles()}
        except Exception as e:                           # noqa: BLE001 - a picture the page can do without
            log.warning("AP screens: could not draw %s: %s", self.page, e)
            self.error = "The preview could not be drawn: %s" % e

    # -- calls ---------------------------------------------------------------
    def pick_page(self, page):
        if page in ("loading", "styles") and page != self.page:
            self.page, self.sel, self.error = page, "", ""
            self._render()
        self._push()

    def select(self, path):
        self.sel = path if path == BAR else ""
        self._push()

    def _edit(self, fn, *args, **kw):
        p = self.proj
        if p is None:
            return False
        snap = p.snapshot()
        try:
            fn(*args, **kw)
        except (A.ApError, ValueError, TypeError) as e:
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

    def move(self, path, dx, dy):
        if path != BAR or self.proj is None:
            return False
        x, y, w, h = self.proj.bar_rect()
        return self._edit(self._set_rect, x + float(dx), y + float(dy), w, h)

    def set_box(self, path, x, y, w, h):
        if path != BAR or self.proj is None:
            return False
        return self._edit(self._set_rect, x, y, w, h)

    def set_colour(self, which, hex_rgb):
        if which not in ("border", "fill") or self.proj is None:
            return False
        return self._edit(self.proj.set_loading, **{"bar_" + which: hex_rgb})

    def set_style(self, key, field, value):
        if self.proj is None or field not in A.STYLE_DEFAULTS:
            return False
        return self._edit(self.proj.set_style, key, **{field: value})

    def undo_last(self):
        if not self.undo or self.proj is None:
            return False
        self.proj.restore(self.undo.pop())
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
