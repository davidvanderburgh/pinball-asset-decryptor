"""PAD-2507: where a mode's title, value and timer go on Spike 3's display.

On Spike 2 a mode's screen is a graft in the game's HUD scene and the Scenes editor lays it out in numbers
(:data:`.mode_assets.LAYOUT_KEYS`). On Spike 3 the runtime draws it (:mod:`.mode_drawn`), so it is laid out as the
other makers' mode screens are (PAD-2367, ``core/screen_layout.py``): boxes ``"x y w h"``, ``panel_at`` in percent of
the display, ``title_at`` / ``value_at`` / ``timer_at`` in percent of the panel. They live beside the numbers in the
mode's ``screen_layout`` (``info_layout`` and ``points_layout`` take ``panel_at`` alone: their one line of words), so
a project keeps both and each platform reads its own.

:func:`boxes_of` says where everything is now and :func:`place` moves it; the build and the editor both use them. A
layout with no box leaves the screen exactly as it was.

numpy and Pillow load where they are used: the Modes tab imports this module as the app starts (PAD-797)."""
from . import mode_assets as MA
from . import mode_project as MP
from ...core import screen_layout as SL

STAGE_W, STAGE_H = SL.GEOMETRY["spike3"]["size"]
KEYS = ("panel_at", "title_at", "value_at", "timer_at")
WORDS_PX = 44.0                      # pad_mode_runtime.c DRAWN_WORDS_PX: the words' size at scale 1
TITLE_AT = (4.69, 17.6, 90.62, 57.5)  # where panel_art letters the title, on its 640x160 panel
TIMER_AT = (37.5, 150.0, 25.0, 27.5)  # a timer's place when it is first shown: under the value
TIMER_PART = "Timer"


def clean_boxes(layout):
    """``{key: [x, y, w, h]}``: the boxes of a ``screen_layout`` that read."""
    out = {}
    for k in KEYS:
        v = layout.get(k) if isinstance(layout, dict) else None
        b = SL.parse_box(v) if isinstance(v, str) else None
        if b:
            out[k] = SL.clamp_box(b)
    return out


def problems(layout):
    """Why a ``screen_layout``'s boxes cannot be built, as sentences."""
    boxes = clean_boxes(layout)
    return ["its screen layout's %s is %r, not four numbers (x y width height)" % (k, layout[k])
            for k in KEYS if layout.get(k) not in (None, "") and k not in boxes]


def panel_of(spec):
    """``(title, panel colour, title colour)`` of the panel the app makes for *spec*, or None (a picture of its own, or
    words alone: no title to place)."""
    if spec.screen_art or getattr(spec, "screen_style", "") == "words":
        return None
    return (getattr(spec, "screen_title", "") or spec.name, spec.panel_color, spec.title_color)


def has_clock(project, slug, spec):
    """The app knows the mode's seconds left: a form or blocks mode with a clock. A mode written in C keeps its own."""
    if isinstance(spec, MP.ModeSpec):
        return int(spec.seconds or 0) > 0 and spec.game_modes != "own_game"
    from . import block_modes as BM
    return BM.has_clock(project, slug)


def timer_path(slug):
    """The path the mode's code finds its timer's words by (pad_mode_runtime.c drawn_node)."""
    return "%s.%s" % (MP.asset_names(slug)["screen_node"], timer_name(slug))


def timer_name(slug):
    return "%s_%s" % (MP.asset_names(slug)["screen_node"], TIMER_PART)


def _px(box, panel):
    """A box in percent of *panel* (pixels) as pixels."""
    x, y, w, h = panel
    return [x + box[0] * w / 100.0, y + box[1] * h / 100.0, box[2] * w / 100.0, box[3] * h / 100.0]


def _pct(px, panel):
    x, y, w, h = panel
    return [round((px[0] - x) * 100.0 / w, 2), round((px[1] - y) * 100.0 / h, 2),
            round(px[2] * 100.0 / w, 2), round(px[3] * 100.0 / h, 2)]


_STAGE = (0.0, 0.0, float(STAGE_W), float(STAGE_H))


def on_display(box, panel):
    """A box in percent of *panel* (itself in percent of the display) in percent of the display."""
    return _pct(_px(box, _px(panel, _STAGE)), _STAGE)


def in_panel(box, panel):
    """:func:`on_display` the other way."""
    return _pct(_px(box, _STAGE), _px(panel, _STAGE))


def rgba(colour):
    """A ``#rrggbb`` as the 0-1 numbers a screen's words carry."""
    return tuple(c / 255.0 for c in MA._rgb(colour)) + (1.0,)


def _panel_px(s):
    import numpy as np
    h, w = np.asarray(s["art_rgba"]).shape[:2]
    k = float(s.get("scale", 1.0))
    return [float(s.get("x", 360.0)), float(s.get("y", 200.0)), w * k, h * k]


def _words_px(s):
    """Where a screen's words are drawn now, pixels: as wide as its picture, as tall as their size, their middle where
    drawn_publish puts it."""
    import numpy as np
    h, w = np.asarray(s["art_rgba"]).shape[:2]
    k, ws = float(s.get("scale", 1.0)), float(s.get("words_scale", 1.0))
    wx, wy = s["words_at"] if s.get("words_at") is not None else (20.0, h + 50.0)
    cx = float(s.get("x", 360.0)) + (wx + w * ws / 2.0) * k
    mid = float(s.get("y", 200.0)) + wy * k
    size = WORDS_PX * ws * k
    return [cx - w * k / 2.0, mid - size / 2.0, w * k, size]


def boxes_of(screen, layout=None, titled=False):
    """Every element's box for *screen* (laid out by its numbers, not by its boxes) with *layout*'s boxes over them:
    ``{key: (box, set by the layout)}``. ``title_at`` only when *titled* (the app letters the title)."""
    given = clean_boxes(layout)
    now = _panel_px(screen)
    out = {"panel_at": (given.get("panel_at") or _pct(now, _STAGE), "panel_at" in given)}
    if titled:
        out["title_at"] = (given.get("title_at") or list(TITLE_AT), "title_at" in given)
    out["value_at"] = (given.get("value_at") or _pct(_words_px(screen), now), "value_at" in given)
    out["timer_at"] = (given.get("timer_at") or list(TIMER_AT), "timer_at" in given)
    return out


def line_box(screen, layout=None):
    """The one box of a line of words (the line under a mode's name, its scored shots): ``(box, set)``."""
    given = clean_boxes(layout).get("panel_at")
    return given or _pct(_words_px(screen), _STAGE), bool(given)


def _put_words(s, px):
    """*s*'s words centred in *px* (pixels), as tall as it, shrunk when a line is wider than it."""
    import numpy as np
    h, w = np.asarray(s["art_rgba"]).shape[:2]
    k = float(s.get("scale", 1.0))
    ws = px[3] / WORDS_PX / k
    s["words_scale"] = ws
    s["words_at"] = ((px[0] + px[2] / 2.0 - float(s.get("x", 360.0))) / k - w * ws / 2.0,
                     (px[1] + px[3] / 2.0 - float(s.get("y", 200.0))) / k)
    s["words_fit"] = px[2] / k


def place_line(screen, layout):
    """*screen*, a line of words alone, in *layout*'s ``panel_at``."""
    box, given = line_box(screen, layout)
    if not given:
        return screen
    out = dict(screen)
    _put_words(out, _px(box, _STAGE))
    return out


def _panel(size, colours):
    """The app's panel with no title at *size*: :func:`.mode_assets.panel_art`'s, its corners and edge to its size."""
    from PIL import Image, ImageDraw
    w, h = size
    f = min(max(min(w / 640.0, h / 160.0), 0.25), 2.0)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    e = max(1, int(round(4 * f)))
    if w > 2 * e + 2 and h > 2 * e + 2:
        ImageDraw.Draw(img).rounded_rectangle(
            (e, e, w - e - 1, h - e - 1), radius=int(round(28 * f)), fill=MA._rgb(colours[0]) + (235,),
            outline=MA._rgb(colours[1]) + (255,), width=max(1, int(round(8 * f))))
    return img


def _title(canvas, px, title, color):
    """*title* centred in *px* on *canvas*, as large as the box takes."""
    from PIL import Image, ImageDraw
    mask = Image.new("L", canvas.size, 0)
    d = ImageDraw.Draw(mask)
    size = max(6, int(px[3]))
    font = MA._font(size)
    wide = d.textlength(title, font=font)
    if wide > px[2]:
        size = max(6, int(size * px[2] / wide))
        font = MA._font(size)
        wide = d.textlength(title, font=font)
    _l, top, _r, bottom = d.textbbox((0, 0), "H", font=font)
    d.text((px[0] + (px[2] - wide) / 2.0, px[1] + (px[3] - top - bottom) / 2.0), title, font=font, fill=255)
    ink = Image.new("RGBA", canvas.size, MA._rgb(color) + (0,))
    ink.putalpha(mask)
    canvas.alpha_composite(ink)


def _compose(screen, panel, px, title_px):
    """The panel (or the mode's own picture) at *px* and its title at *title_px* as one picture of the display's part
    they cover: ``(array, x, y)``."""
    import numpy as np
    from PIL import Image
    canvas = Image.new("RGBA", (STAGE_W, STAGE_H), (0, 0, 0, 0))
    size = (max(1, int(round(px[2]))), max(1, int(round(px[3]))))
    at = (int(round(px[0])), int(round(px[1])))
    if panel:
        art = _panel(size, panel[1:])
    else:
        art = Image.fromarray(np.asarray(screen["art_rgba"], dtype=np.uint8), "RGBA")
        if art.size != size:
            art = art.resize(size, Image.LANCZOS)
    canvas.paste(art, at)
    if panel and title_px:
        _title(canvas, title_px, panel[0], panel[2])
    box = canvas.getchannel("A").getbbox()
    if not box:                                  # words alone, or all of it off the display
        x, y = min(max(at[0], 0), STAGE_W - 4), min(max(at[1], 0), STAGE_H - 4)
        return np.zeros((4, 4, 4), dtype=np.uint8), float(x), float(y)
    return np.asarray(canvas.crop(box)), float(box[0]), float(box[1])


def place(screen, layout, panel=None, timer=""):
    """*screen* (laid out by its numbers) with its elements in *layout*'s boxes. *panel*: :func:`panel_of`; *timer*:
    its timer's name (:func:`timer_name`), "" for a mode with no clock."""
    given = clean_boxes(layout)
    if not timer:
        given.pop("timer_at", None)
    if not panel:
        given.pop("title_at", None)
    if not given:
        return screen
    boxes = {k: b for k, (b, _set) in boxes_of(
        screen, {k: SL.box_text(b) for k, b in given.items()}, titled=bool(panel)).items()}
    out = dict(screen)
    px = _px(boxes["panel_at"], _STAGE)
    value_px = _px(boxes["value_at"], px)
    if "panel_at" in given or "title_at" in given:
        out["art_rgba"], out["x"], out["y"] = _compose(
            screen, panel, px, _px(boxes["title_at"], px) if panel else None)
        out["scale"] = 1.0
        _put_words(out, value_px)
    elif "value_at" in given:
        _put_words(out, value_px)
    if "timer_at" in given:
        t, k = _px(given["timer_at"], px), float(out.get("scale", 1.0))
        out["texts"] = [dict(name=timer, x=(t[0] + t[2] / 2.0 - float(out["x"])) / k,
                             y=(t[1] + t[3] / 2.0 - float(out["y"])) / k, size=t[3] / k, fit=t[2] / k,
                             rgba=screen.get("words_rgba"))]
    return out
