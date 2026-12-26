"""PAD-2152: a mode's screens DRAWN on Spike 3.

Spike 3 draws its display through Godot, and of its titles only Star Wars ELG 1.10's HUD scene has been measured to
take a grafted screen (PAD-1284). Everywhere else a mode's screen, info line, meters, fades and menus go into one
picture set beside mode.so (:data:`SET`), which the runtime draws over the game's display with the picture layer, as
PAD-2015 draws the co-op cards. ``screens.cfg`` (:data:`CFG`) names the set and places every screen on the 1360x768
stage, laid out as :func:`.scene_write.screen` lays out a grafted one, so the modes' code finds, shows and words
them as it would a scene's nodes (pad_mode_runtime.c "drawn screens"):

* ``screens @modes.padgfx`` - the "hud" scene a mode asks for is this set;
* ``drawn <node>=<picture> <x> <y> <words x> <words y> <words scale> <scale> <store> [#rrggbb]`` - a screen
  (positions in tenths of a pixel, scales in thousandths), then ``drawn_words <words>`` - the words it starts with;
  With ``words_fit`` (PAD-2507) a last number, the widest its words may be in tenths: a longer line is drawn smaller;
* ``drawn_text <screen> <name> <middle x> <middle y> <size> <widest> [#rrggbb]`` - a second line of words ON a screen
  (PAD-2507, its timer), blank until the mode's code writes it, drawn while its screen is shown;
* ``drawn_layer <screen> <node>=<sheet> <x> <y> <stretch x> <stretch y> <sx> <sy> <sw> <sh>`` - a picture ON a
  screen (a meter's level, a fade's step, a menu row's highlight), drawn while its screen is shown, cut from one sheet
  a screen (the runtime has 256 pictures in all).

Pictures alike are kept once (every clear strip, a colour's meter levels). Every picture is premultiplied as the
game blends a scene's (PAD-416), so the set flags them so and stores them as they are."""
import hashlib

import numpy as np

SET = "modes.padgfx"
CFG = "screens.cfg"
FONT_PX = 48
SHEET_SIDE = 4096          # Spike 3's GPU takes this a side
EDGE = 2                   # each layer's edge pixels repeated around it on its sheet: a stretched layer (a fade's
#                            8x8 over the glass) samples its own colour at its edge, never its neighbour's
NAME_MAX = 63              # the runtime's node names (struct drawn_scr's name)
PICTURES_MAX = 200         # of the runtime's 256 (GFX_PICS): room for the co-op cards' set and a mode's own pictures
SET_MAX = 96 << 20         # the runtime's GFX_FILE_MAX
WORDS_MAX = 95


class DrawnError(ValueError):
    """The modes' screens cannot be drawn; the message says why."""


def _hex(rgba):
    if not rgba:
        return ""
    r, g, b = (max(0, min(255, int(round(float(v) * 255)))) for v in tuple(rgba)[:3])
    return "#%02x%02x%02x" % (r, g, b)


def _extruded(a, e=EDGE):
    return np.pad(a, ((e, e), (e, e), (0, 0)), mode="edge")


def _sheets(layers):
    """A screen's layers packed down sheets (each layer with its edges repeated): ``[(sheet array, [(layer, sx, sy,
    w, h)])]``."""
    out, rows, y, width = [], [], 0, 0
    for lay in layers:
        a = np.asarray(lay["rgba"], dtype=np.uint8)
        h, w = a.shape[:2]
        if w + 2 * EDGE > SHEET_SIDE or h + 2 * EDGE > SHEET_SIDE:
            raise DrawnError("the picture %s is %dx%d, larger than the display can draw" % (lay["name"], w, h))
        if rows and y + h + 2 * EDGE > SHEET_SIDE:
            out.append((rows, width, y))
            rows, y, width = [], 0, 0
        rows.append((lay, _extruded(a), y))
        y += h + 2 * EDGE
        width = max(width, w + 2 * EDGE)
    if rows:
        out.append((rows, width, y))
    sheets = []
    for rows, width, height in out:
        sheet = np.zeros((height, width, 4), dtype=np.uint8)
        parts = []
        for lay, a, at in rows:
            sheet[at:at + a.shape[0], :a.shape[1]] = a
            parts.append((lay, EDGE, at + EDGE, a.shape[1] - 2 * EDGE, a.shape[0] - 2 * EDGE))
        sheets.append((sheet, parts))
    return sheets


def _num(v, k):
    return int(round(float(v) * k))


def plan(screens):
    """``(cfg text, [(picture name, RGBA array)])`` for *screens* (:func:`.mode_assets.build`'s list, in the order
    they draw: the fades first, the menus last). Raises :class:`DrawnError`."""
    pics, seen = [], {}

    def picture(a):
        a = np.ascontiguousarray(np.asarray(a, dtype=np.uint8))
        key = (a.shape, hashlib.sha1(a.tobytes()).digest())
        if key not in seen:
            seen[key] = "p%d" % len(pics)
            pics.append((seen[key], a))
        return seen[key]

    lines = ["screens @%s" % SET]
    names = set()
    for s in screens:
        name = str(s["name"])
        if len(name) > NAME_MAX:
            raise DrawnError("the screen %s has a name longer than %d letters - give the mode a shorter folder name"
                             % (name, NAME_MAX))
        if name in names:
            continue
        names.add(name)
        art = np.asarray(s["art_rgba"], dtype=np.uint8)
        h = int(art.shape[0])
        wx, wy = s.get("words_at") if s.get("words_at") is not None else (20.0, h + 50.0)
        ws = float(s.get("words_scale", 1.0)) if s.get("words_name") else 0.0
        colour = _hex(s.get("words_rgba")) if ws else ""
        fit = " %d" % max(1, _num(s["words_fit"], 10)) if ws and s.get("words_fit") else ""
        lines.append("drawn %s=%s %d %d %d %d %d %d 1000%s%s" % (
            name, picture(art), _num(s.get("x", 360.0), 10), _num(s.get("y", 200.0), 10), _num(wx, 10), _num(wy, 10),
            _num(ws, 1000), _num(s.get("scale", 1.0), 1000), " " + colour if colour else "", fit))
        words = " ".join(str(s.get("words") or "").split())[:WORDS_MAX]
        if ws and words:
            lines.append("drawn_words " + words)
        for t in s.get("texts") or ():
            if len(str(t["name"])) > NAME_MAX:
                raise DrawnError("the timer %s has a name longer than %d letters - give the mode a shorter folder name"
                                 % (t["name"], NAME_MAX))
            colour = _hex(t.get("rgba"))
            lines.append("drawn_text %s %s %d %d %d %d%s" % (
                name, t["name"], _num(t["x"], 10), _num(t["y"], 10), max(1, _num(t["size"], 10)),
                max(1, _num(t["fit"], 10)), " " + colour if colour else ""))
        for sheet, parts in _sheets(s.get("layers") or ()):
            sheet_name = picture(sheet)
            for lay, sx, sy, w, hh in parts:
                if len(str(lay["name"])) > NAME_MAX:
                    raise DrawnError("the picture %s has a name longer than %d letters - give the mode a shorter "
                                     "folder name" % (lay["name"], NAME_MAX))
                lines.append("drawn_layer %s %s=%s %d %d %d %d %d %d %d %d" % (
                    name, lay["name"], sheet_name, _num(lay.get("x", 0.0), 10), _num(lay.get("y", 0.0), 10),
                    _num(lay.get("sx", 1.0), 1000), _num(lay.get("sy", 1.0), 1000), sx, sy, w, hh))
    if len(pics) > PICTURES_MAX:
        raise DrawnError("the modes' screens are %d different pictures, more than the %d the display can hold - "
                         "use fewer meters, fades or menus" % (len(pics), PICTURES_MAX))
    size = sum(int(a.size) for _n, a in pics)
    if size > SET_MAX - (4 << 20):
        raise DrawnError("the modes' screens are %.0f MB of pictures, more than the %d MB the display can hold - use "
                         "smaller pictures" % (size / 1e6, SET_MAX >> 20))
    return "".join(ln + "\n" for ln in lines), pics


def font():
    """The words' font for the set (the first face of :data:`.video_mode_build.PROMPT_FACES` that loads, else
    PIL's own)."""
    import os
    from . import gfx_set
    from . import video_mode_build as VMB
    for face in [f for f in VMB.PROMPT_FACES if os.path.isfile(f)] + [None]:
        try:
            return gfx_set.ttf_font(face, FONT_PX, name="modes")
        except Exception:                                    # noqa: BLE001 - a face that does not load: the next
            continue
    return None


def write(screens, folder):
    """The set and ``screens.cfg`` for *screens* into *folder*: ``[(name beside mode.so, path)]``. Raises
    :class:`DrawnError`."""
    import os
    from PIL import Image
    from . import gfx_set
    text, pics = plan(screens)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, SET)
    f = font()
    try:
        gfx_set.write(path, [(n, Image.fromarray(a, "RGBA")) for n, a in pics], fonts=[f] if f else (),
                      premultiplied=True, as_is=True, max_side=SHEET_SIDE)
    except (ValueError, OSError) as e:
        raise DrawnError("the modes' screens' pictures: %s" % e) from None
    cfg = os.path.join(folder, CFG)
    with open(cfg, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return [(SET, path), (CFG, cfg)]
