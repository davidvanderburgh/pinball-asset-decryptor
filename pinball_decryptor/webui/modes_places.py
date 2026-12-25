"""PAD-2367: the Modes tab's screen layout editor on the pages of Spooky, Pinball Brothers, Barrels of Fun, American
Pinball and Dutch Pinball: the same editor as JJP's (static/js/tabs/modes_layout.js over core/screen_layout.py), on
each runtime's own places.

:func:`places` makes the page mixin a maker's Modes page adds: ``<ns>_place``, ``<ns>_place_many``,
``<ns>_panel_word`` and ``<ns>_backdrop_browse`` for the page to call, and ``_<ns>_layout`` for its state. JJP's page
keeps its own (webui/modes_jjp.py): it also moves the parts of the game's own screen.
"""
from ..core import screen_layout as SL
from .rpc import rpc


def layout(api, label, fn="", extra=()):
    """The editor's screens for a title: the open mode's and every mode's; {} where the title's runtime places
    nothing (its form shows the panel words alone)."""
    port = api.load_port(label) or {} if label else {}
    geo = SL.geometry(port)
    if not geo or "panel_at" not in api.title_form(port):
        return {}
    folder, title = api.title_dir(label), dict(api.read_title(label))
    out = {"size": list(geo["size"]), "backdrops": SL.backdrops(folder, extra),
           "title_mode": SL.mode_screen({}, title, folder, scope="title", defaults=api.DEFAULTS, geo=geo)}
    if fn:
        form = dict(api.read_mode(label, fn))
        out["mode"] = SL.mode_screen(form, title, folder, defaults=api.DEFAULTS, geo=geo)
        if (form.get("progress") or "").strip():
            out["progress"] = SL.progress_board(form, folder)
    return out


def places(ns, api):
    """The mixin for the page whose calls start ``ns``; *api*() is the maker's custom_modes."""
    def attr(self, name):
        return getattr(self, "_%s_%s" % (ns, name))

    def _layout(self):
        return layout(api(), attr(self, "label"), attr(self, "file"), attr(self, "recall")("layout_backdrops") or ())

    def _set(self, scope, key, value):
        return getattr(self, ns + "_set")(("title:" if scope == "title" else "") + key, value)

    def place(self, scope, key, box):
        """A box dragged in the layout editor: ``key`` of the open mode, or of title.cfg (``scope`` "title"), set to
        ``box`` ([x, y, w, h], % of its parent); None puts the default place back. ``progress#<i>`` is progress line
        i's own box."""
        label = attr(self, "need")()
        b = SL.clamp_box(box) if box is not None else None
        if key.startswith("progress#"):
            if scope != "mode" or not attr(self, "file"):
                raise ValueError("no mode open")
            old = api().read_mode(label, attr(self, "file")).get("progress")
            return _set(self, scope, "progress", SL.progress_with_box(old, int(key[9:]), b))
        if key not in SL.MODE_KEYS + ("progress_at",):
            raise ValueError("not a place the layout editor sets: %s" % key)
        return _set(self, scope, key, SL.box_text(b) if b else "")

    def place_many(self, scope, items):
        for key, box in items:
            place(self, scope, key, box)

    def panel_word(self, scope, word):
        """A panel place picked in the editor: the panel goes there, its own box taken away."""
        if word not in SL.PANEL_PLACES and word != "none":
            raise ValueError("no panel place %s" % word)
        _set(self, scope, "panel_at", "")
        return _set(self, scope, "panel", word)

    def backdrop_browse(self):
        """A picture or video from anywhere to lay out over, remembered for the title; its path returned."""
        attr(self, "need")()
        p = self.window.ask_open(ns + "_layout_backdrop", "Pick a picture or video to lay out over",
                                 filetypes=[("Pictures and videos",
                                             " ".join("*" + e for e in SL.PICTURE_EXTS + SL.VIDEO_EXTS)),
                                            ("All files", "*.*")])
        if not p:
            return ""
        have = [x for x in (attr(self, "recall")("layout_backdrops") or []) if x != p]
        attr(self, "remember")("layout_backdrops", [p] + have[:7])
        attr(self, "publish")(layout=_layout(self))
        return p

    return type("PlacesMixin_" + ns, (), {
        "_%s_layout" % ns: _layout, ns + "_place": rpc(place), ns + "_place_many": rpc(place_many),
        ns + "_panel_word": rpc(panel_word), ns + "_backdrop_browse": rpc(backdrop_browse)})
