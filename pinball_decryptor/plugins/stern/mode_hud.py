"""A mode's HUD pieces at the glass's EDGES, the way Stern lays out a battle (hud-layers).

David, 2026-09-26: "for persistant mode elements, can we add that feedback to the ui edges? (like how
the timers are displayed for example). it would be cool to show a gauge of like how many spikes for
anguirus in the ui while it's active (but out of the way) ... the modes need to blend in and look like
they were made by Stern."

What Stern does, read off Godzilla's own scenes (docs/plans/hud-layers.md):

* a battle's scene (the Ebirah battle's ``99cd5ccc/49ac2e40``) is TEXT over the battle's clip: three
  counters across the top (a label, a big value, a sub-label; columns at x 17.6 / 573.6 / 1123.6, 200 px
  wide), the battle's title above the score panel (y 444) and an instruction line under it (y 538), in
  the game's two fonts - GameFont_Primary, white with a black outline, and GameFont_Secondary, an orange
  gradient with a black outline;
* the running timers are badges on the LEFT edge of the slide-outs scene ``32e6ae28`` (BATTLE, DOUBLE
  SCORING, TESLA): a 210x102 panel with a green LED label and a dark number window, a glowing icon disc
  over its left end, the seconds in GameFont_Primary, stacked at y 267 / 376 / 485.

So a mode's HUD is ONE Sprite group in ``32e6ae28`` (drawn over a clip the backdrop puts in the city's
place, and over the city itself), ``PadMode_<slug>_Hud``, whose children the mode shows and writes by
name (:func:`hud_names`):

* ``_Title`` and ``_Line`` - the battle's title and instruction line;
* ``_C1`` .. ``_C3`` ``_Label`` / ``_Value`` / ``_Sub`` - the three counters;
* ``_Award`` and ``_AwardSub`` - a big line for a moment (a jackpot, a head severed);
* ``_Timer`` - the badge (``_Timer_Panel``, ``_Timer_Icon``) and its seconds (``_Timer_Num``), in the
  stock BATTLE badge's slot; or, when the timer spec names ``words`` (PAD-1801: a waiting video mode's
  VIDEO MODE), those words on one or two lines in the number box (``_Timer_Words``) and no number; it sits
  (y 267) under the counters; ``_Timer2`` the same badge one slot down (y 376),
  shown instead while one of the game's battles has its BATTLE badge up (PAD-347: a mode keeps running
  beside the game's own, its words aside);
* ``_Gauge`` - a label and N pips on the right edge, each an ``_On`` and an ``_Off`` picture
  (``_G1_On`` ...): ANGUIRUS's spikes, a meltdown's temperature. Or (kind ``bar``, PAD-416) a meter in the
  stock POWERUP meter's manner at the glass's top-right corner: a frame, N slices of liquid (the pips) and
  the tube's glass, its words beside it (GODZILLA ANGRY's RAGE).

The texts use the game's own font, carried into the HUD scene from the battle scene
(:func:`scene_write.carried_game_font`); the badge's panel is the stock BATTLE panel with the mode's own
label lettered in that same font; nothing here uses a desktop font, so a card built on any OS looks the
same. Everything is authored VISIBLE, as every screen is (scene_write's hazard): the mode hides it.
"""
from __future__ import annotations

import math
import struct

import numpy as np

from . import dds as _dds
from . import scene_write as SW

#: where the battle scene with the game's fonts sits on a Godzilla card (its first library entry is
#: the Font: HelveticaNeueBlack with GameFont_Primary 30/41/47 px and GameFont_Secondary 71/88 px)
GAME_FONT_SCENE = ("assets/lcd/auto_loaded/99cd5ccc01720c43f3d3bc1ccecd9cb40ae3f7e4/"
                   "49ac2e4041ae16eb56b2cf5484936ce1f6f271dd/scene.radium")
#: the carried font's ids start this far past the profile's first free id, and its library key
FONT_BASE_GAP = 0x1000
FONT_KEY = 20                        # 32e6ae28's library keys are 1..19
FONT_CLASS = 3                       # 32e6ae28 registers Font as class 3

GLASS_W, GLASS_H = 1360, 768
COUNTER_X = (17.6, 573.6, 1123.6)
TIMER_DY = 0.0                       # our badge sits in the stock BATTLE badge's slot, under the counters
TIMER2_DY = 109.0                    # PAD-347: its second slot, the next one down (y 376), while a battle runs
GAUGE_X = 1262.0                     # the pips' left edge on the right side of the glass


class HudError(ValueError):
    """The HUD cannot be built as asked; the message is a sentence."""


# ---- the game's font, read from a scene's first library entry ----------------------------------------
class GameFont:
    """Glyphs of one scene's first-entry Font: ``sizes[variant] = [(size id, px, {char: glyph})]``,
    ``pages[texture id] = RGBA array``. A glyph is (w, h, x offset, y offset, advance, pad, uv)."""

    def __init__(self, data):
        _k, (_a, cls_end), self.face, self.end, w = SW._walk_font(data, 9, variants=True)
        self.sizes, self.pages = {}, {}
        o = cls_end + 4                                   # the Font's own id
        o += 4                                            # its key
        o += 8 + struct.unpack_from("<Q", data, o)[0]     # name
        o += 8 + struct.unpack_from("<Q", data, o)[0]     # face
        o += 2
        o += 8 + 2 * struct.unpack_from("<Q", data, o)[0]
        o = self._sizes(data, o, "")
        nv = struct.unpack_from("<Q", data, o)[0]
        o += 8
        for _ in range(nv):
            n = struct.unpack_from("<Q", data, o)[0]
            name = data[o + 8:o + 8 + n].decode("latin1")
            o = self._sizes(data, o + 8 + n, name)
        if o != self.end:
            raise HudError("the game font's glyph walk ended at 0x%x, not 0x%x" % (o, self.end))

    def _sizes(self, d, o, variant):
        n = struct.unpack_from("<Q", d, o)[0]
        o += 8
        for _ in range(n):
            _mk, sid, _key = struct.unpack_from("<3I", d, o)
            px = struct.unpack_from("<f", d, o + 12)[0]
            o += 25
            glyphs = {}
            ng = struct.unpack_from("<Q", d, o)[0]
            o += 8
            for _g in range(ng):
                ch = struct.unpack_from("<H", d, o)[0]
                m = struct.unpack_from("<7f", d, o + 6)
                uv = struct.unpack_from("<4f", d, o + 35)
                page = struct.unpack_from("<I", d, o + 51)[0]
                o += 55
                if page & SW.FLAG:
                    tw, th, fmt = struct.unpack_from("<3I", d, o)
                    sl = struct.unpack_from("<Q", d, o + 12)[0]
                    ln = struct.unpack_from("<I", d, o + 20 + sl)[0]
                    blob = d[o + 24 + sl:o + 24 + sl + ln]
                    dec = _dds.decode_bc3 if fmt == SW.BC3 else _dds.decode_bc1
                    self.pages[page & ~SW.FLAG] = np.asarray(dec(blob, tw, th), dtype=np.uint8)
                    o += 24 + sl + ln
                    page &= ~SW.FLAG
                o += 8 + 6 * struct.unpack_from("<Q", d, o)[0]
                glyphs[ch] = (m, uv, page)
            self.sizes.setdefault(variant, []).append((sid & ~SW.FLAG, px, glyphs))
        return o

    def size(self, variant, px):
        """The size of ``variant`` nearest ``px``: (size id, px, glyphs)."""
        if variant not in self.sizes:
            raise HudError("the game font has no %s" % variant)
        return min(self.sizes[variant], key=lambda s: abs(s[1] - px))

    def render(self, text, variant, px, scale=1.0, tint=(255, 255, 255)):
        """``text`` in the game's own lettering, as an RGBA array (ink tinted, the outline kept)."""
        _sid, _px, glyphs = self.size(variant, px)
        pen, ink = 0.0, []
        for ch in text:
            g = glyphs.get(ord(ch)) or glyphs.get(ord(ch.upper()))
            if g is None:
                pen += px * 0.3
                continue
            m, uv, page = g
            gw, gh, xo, yo, adv, _z, pad = m
            if page in self.pages and gw > 1:
                ink.append((pen + xo - pad, -yo - pad, gw + 2 * pad, gh + 2 * pad, uv, page))
            pen += adv
        if not ink:
            raise HudError("nothing of %r is in the game font" % text)
        top = min(y for _x, y, _w, _h, _u, _p in ink)
        bot = max(y + h for _x, y, _w, h, _u, _p in ink)
        left = min(x for x, _y, _w, _h, _u, _p in ink)
        right = max(x + w for x, _y, w, _h, _u, _p in ink)
        from PIL import Image
        W = int(math.ceil((right - left) * scale)) + 2
        H = int(math.ceil((bot - top) * scale)) + 2
        out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        for x, y, w, h, uv, page in ink:
            pg = self.pages[page]
            ph, pw = pg.shape[:2]
            crop = pg[int(uv[1] * ph):int(math.ceil(uv[3] * ph)), int(uv[0] * pw):int(math.ceil(uv[2] * pw))]
            if not crop.size:
                continue
            im = Image.fromarray(crop, "RGBA").resize((max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
                                                      Image.LANCZOS)
            out.alpha_composite(im, (int(round((x - left) * scale)) + 1, int(round((y - top) * scale)) + 1))
        a = np.asarray(out, dtype=np.float32)
        lum = a[..., :3].max(axis=2, keepdims=True) / 255.0            # white ink, black outline
        a[..., :3] = lum * np.asarray(tint, dtype=np.float32)
        return np.clip(a, 0, 255).astype(np.uint8)


# ---- art ---------------------------------------------------------------------------------------------
def _pil(a):
    from PIL import Image
    return Image.fromarray(np.asarray(a, dtype=np.uint8), "RGBA")


def _pad4(a):
    """An RGBA array grown to sides that are multiples of 4 (BC3), transparent."""
    h, w = a.shape[:2]
    H, W = (h + 3) // 4 * 4, (w + 3) // 4 * 4
    if (H, W) == (h, w):
        return a
    out = np.zeros((H, W, 4), dtype=np.uint8)
    out[:h, :w] = a
    return out


# ---- the game's textures are PREMULTIPLIED (PAD-416) ---------------------------------------------------------
# A half-transparent pixel of the game's own carries its colour already multiplied by its alpha (the BATTLE badge:
# 96% of its half-transparent pixels have no channel above their alpha; a font page 100%), and the engine draws
# them so: colour + what is behind x (1 - alpha). A picture of ours with plain alpha was drawn far too bright where
# it fades - the gauge pips' soft glow came out as solid blocks of colour round each pip ("filling up with the
# colors outside the meter ... looks like a glitch", David), a glass's faint shine as white bars. So our art is
# drawn with plain alpha (PIL's alpha_composite), stock art read back to plain alpha (straight_alpha), and every
# Bitmap premultiplied as it is encoded (_bitmap_node).
def straight_alpha(a):
    """A premultiplied RGBA array (the game's) as plain alpha."""
    a = np.asarray(a, dtype=np.uint8).copy()
    al = a[..., 3:4].astype(np.float32)
    rgb = np.where(al > 0, a[..., :3].astype(np.float32) * 255.0 / np.maximum(al, 1.0), 0.0)
    a[..., :3] = np.clip(np.round(rgb), 0, 255).astype(np.uint8)
    return a


def premultiplied(a):
    """A plain-alpha RGBA array as the game draws its own: each channel times its alpha."""
    a = np.asarray(a, dtype=np.uint8).copy()
    a[..., :3] = np.round(a[..., :3].astype(np.float32) * a[..., 3:4].astype(np.float32) / 255.0).astype(np.uint8)
    return a


def stock_badge(hud_data):
    """(panel, disc) RGBA arrays of the stock BATTLE badge in ``32e6ae28`` (its first two textures)."""
    from .engine import parse_radium_images
    imgs = parse_radium_images(hud_data)
    if len(imgs) < 2:
        raise HudError("the HUD scene has no badge textures")
    out = []
    for im in imgs[:2]:
        raw = hud_data[im["data_off"]:im["data_off"] + im["length"]]
        dec = _dds.decode_bc3 if im["fmt"] == SW.BC3 else _dds.decode_bc1
        out.append(straight_alpha(np.asarray(dec(raw, im["tex_w"], im["tex_h"]), dtype=np.uint8)))
    if out[0].shape[:2] != (90, 94) or out[1].shape[:2] != (104, 212):
        raise HudError("the HUD scene's first textures are not the BATTLE badge (%s, %s)"
                       % (out[0].shape[:2], out[1].shape[:2]))
    return out[1], out[0]


#: the panel's LED label window (panel px) and its dark stripe colours
LABEL_BOX = (72, 7, 165, 26)


def badge_panel(panel, font, label):
    """The stock panel with ``label`` (one or two words) lettered in green in its LED window."""
    from PIL import Image, ImageFilter
    a = panel.copy()
    x0, y0, x1, y1 = LABEL_BOX
    win = a[y0:y1, x0:x1].astype(np.float32)
    dark = np.array([10, 30, 26], dtype=np.float32)
    stripes = np.where((np.arange(y1 - y0) % 2)[:, None, None] == 0, dark, dark * 0.7)
    win[..., :3] = stripes
    a[y0:y1, x0:x1] = win.astype(np.uint8)
    words = label.upper().split()
    lines = [label.upper()] if len(label) <= 10 or len(words) == 1 else [" ".join(words[:len(words) // 2 + len(words) % 2]),
                                                                            " ".join(words[len(words) // 2 + len(words) % 2:])]
    im = _pil(a)
    box_w, box_h = x1 - x0 - 4, y1 - y0 - 2
    rows = []
    for ln in lines:
        g = font.render(ln, "GameFont_Primary", 41, tint=(40, 255, 60))
        rows.append(_pil(g))
    total_h = sum(r.height for r in rows)
    s = min(box_w / max(r.width for r in rows), box_h / total_h)
    y = y0 + 1 + (box_h - total_h * s) / 2
    for r in rows:
        rr = r.resize((max(1, int(r.width * s)), max(1, int(r.height * s))), Image.LANCZOS)
        glow = rr.filter(ImageFilter.GaussianBlur(1.2))
        gx = int(x0 + 2 + (box_w - rr.width) / 2)
        im.alpha_composite(glow, (gx, int(y)))
        im.alpha_composite(rr, (gx, int(y)))
        y += rr.height
    return _pad4(np.asarray(im))


#: PAD-733: the badge's number box (the timer badge's ``_Num`` text at (68.6, 295.4), its box 18..98 x -2..67.2), where
#: the READY picture goes
READY_X, READY_Y, READY_W, READY_H = 86.6, 293.4, 80, 69


def badge_ready(font, words):
    """PAD-733 (David: "Ideally the HUD indicator would show which shot to hit in small text where the number was"):
    ``words`` (the shot that starts the mode) in white in the game's lettering, one or two lines fitted to the badge's
    number box, on clear - the progress panel shows it in place of the 0."""
    from PIL import Image
    w = words.upper().split()
    lines = [" ".join(w)] if len(w) == 1 else [" ".join(w[:len(w) // 2 + len(w) % 2]), " ".join(w[len(w) // 2 + len(w) % 2:])]
    rows = [_pil(font.render(ln, "GameFont_Primary", 41)) for ln in lines]
    total_h = sum(r.height for r in rows) + 4 * (len(rows) - 1)
    s = min(1.0, (READY_W - 4) / max(r.width for r in rows), (READY_H - 6) / total_h)
    im = Image.new("RGBA", (READY_W, READY_H), (0, 0, 0, 0))
    y = (READY_H - total_h * s) / 2
    for r in rows:
        rr = r.resize((max(1, int(r.width * s)), max(1, int(r.height * s))), Image.LANCZOS)
        im.alpha_composite(rr, (int((READY_W - rr.width) / 2), int(y)))
        y += rr.height + 4 * s
    return _pad4(np.asarray(im))


def badge_disc(disc, icon):
    """The stock glowing disc with its silhouette replaced by ``icon`` (an L array, 255 = ink)."""
    a = disc.astype(np.float32).copy()
    h, w = a.shape[:2]
    cy, cx = 46.0, 46.5
    yy, xx = np.mgrid[0:h, 0:w]
    r = np.hypot(xx - cx, yy - cy)
    inside = r <= 24.5
    face = np.array([246, 226, 150], dtype=np.float32)
    rim = np.array([222, 182, 84], dtype=np.float32)
    t = np.clip(r / 24.5, 0, 1)[..., None]
    fill = face * (1 - t ** 3) + rim * t ** 3
    a[inside, :3] = fill[inside]
    a[inside, 3] = 255
    ic = np.asarray(icon, dtype=np.float32) / 255.0
    ih, iw = ic.shape
    oy, ox = int(cy - ih / 2), int(cx - iw / 2)
    sub = a[oy:oy + ih, ox:ox + iw]
    m = ic[..., None] * inside[oy:oy + ih, ox:ox + iw, None]
    sub[..., :3] = sub[..., :3] * (1 - m) + np.array([22, 16, 8], dtype=np.float32) * m
    return _pad4(np.clip(a, 0, 255).astype(np.uint8))


def _canvas(n=4 * 44):
    from PIL import Image, ImageDraw
    im = Image.new("L", (n, n), 0)
    return im, ImageDraw.Draw(im), n


def _done(im, size=44):
    from PIL import Image
    return np.asarray(im.resize((size, size), Image.LANCZOS))


def icon(kind):
    """A 44x44 silhouette (L array) for a badge disc: bolt, ghidorah, oxygen, maser, xilien, anguirus,
    radiation, rage, crystal, snowflake, rose, claw, or a letter. A card's own picture: :func:`icon_picture`."""
    im, d, n = _canvas()
    c = n / 2
    if kind == "radiation":
        d.ellipse((c - 14, c - 14, c + 14, c + 14), fill=255)
        for k in range(3):
            a0 = -90 + 120 * k - 30
            d.pieslice((c - 78, c - 78, c + 78, c + 78), a0, a0 + 60, fill=255)
            d.pieslice((c - 26, c - 26, c + 26, c + 26), a0 - 2, a0 + 62, fill=0)
        d.ellipse((c - 14, c - 14, c + 14, c + 14), fill=255)
    elif kind == "bolt":                                        # King Ghidorah's gravity beams
        d.polygon([(c + 10, 8), (c - 50, c + 10), (c - 6, c + 10), (c - 26, n - 8), (c + 52, c - 18),
                   (c + 8, c - 18), (c + 34, 8)], fill=255)
    elif kind == "ghidorah":
        for dx, top in ((-46, 26), (0, 10), (46, 26)):          # three necks, three heads
            pts = [(c + dx * t - 10 * math.sin(t * 3.1), n - 28 - (n - 28 - top) * t) for t in np.linspace(0, 1, 24)]
            d.line(pts, fill=255, width=18)
            hx, hy = pts[-1]
            d.polygon([(hx - 16, hy + 6), (hx + 20, hy - 4), (hx + 26, hy + 8), (hx - 10, hy + 18)], fill=255)
            d.polygon([(hx - 12, hy - 2), (hx - 4, hy - 22), (hx + 2, hy - 2)], fill=255)
        d.polygon([(c - 70, n - 70), (c - 16, n - 40), (c + 16, n - 40), (c + 70, n - 70), (c + 40, n - 14),
                   (c - 40, n - 14)], fill=255)
    elif kind == "oxygen":
        d.rounded_rectangle((c - 26, c - 60, c + 26, c + 60), radius=24, fill=255)
        d.rectangle((c - 34, c - 14, c + 34, c + 14), fill=255)
        for bx, by, br in ((c + 46, c - 50, 10), (c + 58, c - 18, 7), (c + 44, c + 20, 5)):
            d.ellipse((bx - br, by - br, bx + br, by + br), fill=255)
        d.rectangle((c - 12, c - 40, c + 12, c + 40), fill=0)
    elif kind == "maser":
        d.chord((c - 66, c - 76, c + 34, c + 24), 150, 330, fill=255)
        d.line((c - 16, c - 26, c + 60, c - 70), fill=255, width=8)
        d.polygon([(c - 22, c - 4), (c + 6, c - 4), (c + 22, c + 50), (c - 38, c + 50)], fill=255)
        d.rectangle((c - 60, c + 50, c + 40, c + 66), fill=255)
    elif kind == "xilien":
        d.line((c - 58, c - 58, c + 58, c + 58), fill=255, width=34)
        d.line((c + 58, c - 58, c - 58, c + 58), fill=255, width=34)
    elif kind == "anguirus":
        d.pieslice((c - 70, c - 20, c + 70, c + 100), 180, 360, fill=255)
        for k in range(7):
            a = math.radians(180 + 15 + k * 25)
            bx, by = c + 70 * math.cos(a), c + 40 + 60 * math.sin(a)
            tx, ty = c + 92 * math.cos(a), c + 40 + 84 * math.sin(a)
            nx, ny = -math.sin(a) * 12, math.cos(a) * 12
            d.polygon([(bx - nx, by - ny), (tx, ty), (bx + nx, by + ny)], fill=255)
    elif kind == "rage":                                        # PAD-379: a flame, his rage
        def flame(cx, base, h, w):
            pts = []
            for t in np.linspace(0, 1, 28):                    # the right edge up to the tip, curling over
                pts.append((cx + w * math.sin(math.pi * (1 - t)) * (1 - t) ** 0.6 + 10 * t, base - h * t))
            for t in np.linspace(1, 0, 28):                    # the left edge back down
                pts.append((cx - w * math.sin(math.pi * (1 - t)) * (1 - t) ** 0.4 + 10 * t * t, base - h * t))
            d.polygon(pts, fill=255)
        flame(c - 36, n - 12, 104, 30)
        flame(c + 36, n - 12, 104, 30)
        flame(c, n - 8, 150, 44)
        d.ellipse((c - 18, n - 70, c + 18, n - 22), fill=0)
    elif kind == "crystal":                                     # PAD-379: SpaceGodzilla's crystal towers
        for dx, h, w in ((-44, 96, 22), (0, 140, 28), (44, 110, 22)):
            base = n - 14
            d.polygon([(c + dx - w, base), (c + dx - w, base - h + w), (c + dx, base - h), (c + dx + w, base - h + w),
                       (c + dx + w, base)], fill=255)
            d.line((c + dx, base - h + 8, c + dx, base - 6), fill=0, width=5)
    elif kind == "snowflake":                                   # PAD-379: Kiryu's ABSOLUTE ZERO
        for k in range(6):
            a = math.radians(k * 60)
            ex, ey = c + 78 * math.cos(a), c + 78 * math.sin(a)
            d.line((c, c, ex, ey), fill=255, width=12)
            for t, br in ((0.5, 26), (0.78, 18)):
                bx, by = c + 78 * t * math.cos(a), c + 78 * t * math.sin(a)
                for s in (-1, 1):
                    b2 = a + s * math.radians(50)
                    d.line((bx, by, bx + br * math.cos(b2), by + br * math.sin(b2)), fill=255, width=9)
        d.ellipse((c - 16, c - 16, c + 16, c + 16), fill=255)
    elif kind == "rose":                                        # PAD-379: Biollante's rose
        d.line((c, c + 10, c - 6, n - 6), fill=255, width=12)
        d.ellipse((c - 54, c + 30, c - 8, c + 56), fill=255)       # a leaf
        for k in range(5):
            a = math.radians(-90 + k * 72)
            px, py = c + 34 * math.cos(a), c - 22 + 34 * math.sin(a)
            d.ellipse((px - 30, py - 30, px + 30, py + 30), fill=255)
        d.ellipse((c - 22, c - 44, c + 22, c), fill=0)
        d.arc((c - 16, c - 38, c + 16, c - 6), 0, 300, fill=255, width=8)
    elif kind == "claw":                                        # PAD-379: a Destoroyah aggregate's pincer
        d.ellipse((c - 78, c - 60, c + 38, c + 60), fill=255)    # the claw
        d.pieslice((c - 110, c - 92, c + 70, c + 92), 158, 202, fill=0)   # its open jaws
        d.ellipse((c - 30, c - 12, c - 6, c + 12), fill=0)       # the hinge of the bite
        d.polygon([(c + 20, c - 26), (c + 86, c - 14), (c + 86, c + 14), (c + 20, c + 26)], fill=255)   # the arm
    else:
        from PIL import ImageFont
        d.rectangle((0, 0, 0, 0), fill=0)
        d.text((c - 30, c - 50), str(kind)[:1], fill=255, font=ImageFont.load_default())
    return _done(im)


def icon_picture(path):
    """A 44x44 silhouette (L array) from a mode's own picture (PAD-690: mode_assets.BADGE_ICON_FILE in its folder):
    its alpha where it has one, else its brightness, fitted into the square on its longer side."""
    from PIL import Image
    im = Image.open(path)
    im = im.getchannel("A") if "A" in im.getbands() else im.convert("L")
    w, h = im.size
    k = 44.0 / max(w, h)
    im = im.resize((max(1, int(round(w * k))), max(1, int(round(h * k)))), Image.LANCZOS)
    out = Image.new("L", (44, 44), 0)
    out.paste(im, ((44 - im.width) // 2, (44 - im.height) // 2))
    return np.asarray(out)


def badge_icon(spec, timer):
    """A badge's icon: the mode's own picture (``icon_file``), else the drawn icon unique_icons picked, else the
    one its timer names."""
    if spec.get("icon_file"):
        try:
            return icon_picture(spec["icon_file"])
        except (OSError, ValueError) as e:
            raise HudError("%s cannot be read as a badge icon: %s" % (spec["icon_file"], e))
    return icon(spec.get("badge_icon") or timer.get("icon") or "xilien")


def gauge_pips(kind, n, colours):
    """[(on RGBA, off RGBA)] for ``n`` pips of a gauge: "spike" (ANGUIRUS), "segment" (a thermometer
    or a draining value: bottom to top), "diamond". ``colours`` = [(r, g, b)] per pip, cycled."""
    from PIL import Image, ImageDraw, ImageFilter
    out = []
    for i in range(n):
        col = tuple(int(c) for c in colours[i % len(colours)])
        if kind == "spike":
            W, H = 72, 72
            shape = [(8, 66), (36, 4), (64, 66)]
        elif kind == "segment":
            W, H = 88, 20
            shape = None
        else:
            W, H = 44, 44
            shape = [(22, 2), (42, 22), (22, 42), (2, 22)]
        pads = 10
        big = Image.new("RGBA", (W + 2 * pads, H + 2 * pads), (0, 0, 0, 0))
        on, off = big.copy(), big.copy()
        for img, lit in ((on, True), (off, False)):
            mask = Image.new("L", img.size, 0)
            md = ImageDraw.Draw(mask)
            if shape is None:
                md.rounded_rectangle((pads, pads, pads + W - 1, pads + H - 1), radius=6, fill=255)
            else:
                md.polygon([(x + pads, y + pads) for x, y in shape], fill=255)
            if lit:
                # PAD-416: a tight glow - a wide one made a lit pip look bigger than its unlit outline, its colour
                # spilling past the gauge (David: "filling up with the colors outside the meter ... looks like a
                # glitch")
                glow = Image.new("RGBA", img.size, col + (0,))
                glow.putalpha(mask.filter(ImageFilter.GaussianBlur(2)).point(lambda v: int(v * 0.4)))
                img.alpha_composite(glow)
                body = Image.new("RGBA", img.size, tuple(min(255, int(c * 0.55 + 115)) for c in col) + (255,))
                grad = Image.linear_gradient("L").resize(img.size).point(lambda v: 255 - v // 2)
                core = Image.composite(body, Image.new("RGBA", img.size, col + (255,)), grad)
                core.putalpha(mask)
                img.alpha_composite(core)
            else:
                dim = Image.new("RGBA", img.size, (38, 32, 30, 230))
                dim.putalpha(mask.point(lambda v: int(v * 0.85)))
                img.alpha_composite(dim)
            edge = mask.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v > 40 else 0)
            black = Image.new("RGBA", img.size, (0, 0, 0, 255))
            black.putalpha(edge)
            img.alpha_composite(black)
        out.append((_pad4(np.asarray(on)), _pad4(np.asarray(off))))
    return out


# ---- PAD-416: a "bar" gauge, a meter in the manner of the stock POWERUP meter --------------------------------
#: David, 2026-10-06, on GODZILLA ANGRY's RAGE pips down the right edge: "can we make this meter look more stock like
#: the meter in the top left? It can still say Rage somehow, but it shouldn't cycle 1/5 over and over again. the whole
#: meter should be 100% towards the mode". The stock meter (GODZILLA POWERUP, the glass's top-left corner) is a metal
#: frame holding the feature's icon in a diamond and a glass tube in cells that a liquid fills from the left, its
#: words beside it. It is no picture of any scene on the card (every auto- and demand-loaded scene's textures were
#: searched, PAD-416), so this draws one in its manner - not a stock pixel - for the glass's top-right corner, its
#: words to its left as the stock meter's are to its right. The liquid is ``count`` slices, each a Sprite the mode
#: shows (the gauge's pips), between the tube's dark inside (the frame) and its glass (drawn over them).
BAR_W, BAR_H = 286, 78                  # the frame (the stock one is 284 x 76 on the glass)
BAR_X, BAR_Y = 1066.0, 8.0              # its place: the top-right corner, as the stock one is in the top-left
BAR_TUBE = (80, 22, 266, 56)            # the tube's inside, frame px
BAR_CELLS = 5                           # rings: a cell a level
BAR_SLICES_MAX = 40


def _ss(w, h, k=4):
    from PIL import Image
    return Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0)), k


def _down(im, w, h):
    from PIL import Image
    return im.resize((w, h), Image.LANCZOS)


def _vgrad(w, h, top, bottom):
    t = np.linspace(0.0, 1.0, h)[:, None, None]
    a = np.asarray(top, dtype=np.float32) * (1 - t) + np.asarray(bottom, dtype=np.float32) * t
    return np.repeat(a, w, axis=1)


def bar_frame(icon_l, k=4):
    """The meter's frame (RGBA, BAR_W x BAR_H): metal, a dark recess, the icon in a diamond, the tube's inside."""
    from PIL import Image, ImageDraw
    W, H = BAR_W * k, BAR_H * k
    im, _ = _ss(BAR_W, BAR_H, k)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), radius=13 * k, fill=255)
    metal = _vgrad(W, H, (176, 174, 146, 255), (88, 86, 68, 255)).astype(np.uint8)
    base = Image.fromarray(metal, "RGBA")
    base.putalpha(mask)
    im.alpha_composite(base)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, W - 1, H - 1), radius=13 * k, outline=(28, 28, 22, 255), width=2 * k)
    d.rounded_rectangle((3 * k, 3 * k, W - 1 - 3 * k, H - 1 - 3 * k), radius=10 * k, outline=(214, 212, 182, 150),
                        width=k)                                                     # the bevel's light edge
    side = _vgrad(12 * k, H - 8 * k, (214, 212, 186, 255), (120, 118, 96, 255)).astype(np.uint8)
    sm = Image.new("L", (12 * k, H - 8 * k), 0)
    ImageDraw.Draw(sm).rounded_rectangle((0, 0, 12 * k - 1, H - 8 * k - 1), radius=5 * k, fill=255)
    si = Image.fromarray(side, "RGBA")
    si.putalpha(sm)
    im.alpha_composite(si, (W - 16 * k, 4 * k))                                  # the frame's lit right side
    d.rounded_rectangle((9 * k, 9 * k, W - 1 - 21 * k, H - 1 - 9 * k), radius=5 * k, fill=(22, 20, 16, 255),
                        outline=(58, 56, 44, 255), width=k)                          # the recess
    d.line((12 * k, 11 * k, W - 24 * k, 11 * k), fill=(92, 22, 12, 255), width=2 * k)   # its dark red top band
    # the icon's window and its diamond
    d.rectangle((14 * k, 14 * k, 66 * k, 63 * k), fill=(6, 6, 6, 255))
    cx, cy, r = 40 * k, 38.5 * k, 23 * k
    d.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=(255, 128, 0, 255))
    r2 = r - 3 * k
    d.polygon([(cx, cy - r2), (cx + r2, cy), (cx, cy + r2), (cx - r2, cy)], fill=(214, 28, 18, 255))
    r3 = r2 - 2.5 * k
    d.polygon([(cx, cy - r3), (cx + r3, cy), (cx, cy + r3), (cx - r3, cy)], fill=(10, 8, 8, 255))
    ic = Image.fromarray(np.asarray(icon_l, dtype=np.uint8), "L").resize((int(30 * k), int(30 * k)), Image.LANCZOS)
    fire = _vgrad(ic.width, ic.height, (255, 236, 90, 255), (255, 60, 10, 255)).astype(np.uint8)
    fi = Image.fromarray(fire, "RGBA")
    fi.putalpha(ic)
    im.alpha_composite(fi, (int(cx - ic.width / 2), int(cy - ic.height / 2)))
    # the tube's inside
    x0, y0, x1, y1 = (v * k for v in BAR_TUBE)
    d.rounded_rectangle((x0 - 3 * k, y0 - 3 * k, x1 + 3 * k, y1 + 3 * k), radius=(y1 - y0) // 2 + 3 * k,
                        fill=(4, 4, 6, 255), outline=(120, 120, 112, 255), width=k)
    shade = _vgrad(x1 - x0, y1 - y0, (34, 30, 34, 255), (6, 6, 8, 255)).astype(np.uint8)
    tm = Image.new("L", (x1 - x0, y1 - y0), 0)
    ImageDraw.Draw(tm).rounded_rectangle((0, 0, x1 - x0 - 1, y1 - y0 - 1), radius=(y1 - y0) // 2, fill=255)
    ts = Image.fromarray(shade, "RGBA")
    ts.putalpha(tm)
    im.alpha_composite(ts, (x0, y0))
    return np.asarray(_down(im, BAR_W, BAR_H))


def bar_glass(k=4):
    """What is drawn over the liquid (RGBA, BAR_W x BAR_H): the cells' rings and the glass's shine."""
    from PIL import Image, ImageDraw
    W, H = BAR_W * k, BAR_H * k
    im, _ = _ss(BAR_W, BAR_H, k)
    d = ImageDraw.Draw(im)
    x0, y0, x1, y1 = (v * k for v in BAR_TUBE)
    cw = (x1 - x0) / BAR_CELLS
    for c in range(1, BAR_CELLS):
        x = x0 + c * cw
        d.arc((x - 5 * k, y0 + k, x + 5 * k, y1 - k), -78, 78, fill=(236, 236, 236, 235), width=int(1.6 * k))
        d.arc((x - 6 * k, y0 + k, x + 4 * k, y1 - k), -70, 70, fill=(40, 40, 44, 160), width=k)
    d.arc((x1 - 9 * k, y0, x1 + 3 * k, y1), -82, 82, fill=(238, 238, 238, 240), width=2 * k)   # the far end
    shine = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shine)
    sd.rounded_rectangle((x0 + 8 * k, y0 + 3 * k, x1 - 10 * k, y0 + 9 * k), radius=3 * k, fill=(255, 255, 255, 70))
    sd.rounded_rectangle((x0 + 12 * k, y1 - 6 * k, x1 - 14 * k, y1 - 4 * k), radius=k, fill=(255, 255, 255, 26))
    im.alpha_composite(shine)
    return np.asarray(_down(im, BAR_W, BAR_H))


def bar_liquid(colours, k=4):
    """The tube full (RGBA, the tube's size): ``colours`` along it, from its empty end, shaded round."""
    from PIL import Image, ImageDraw
    x0, y0, x1, y1 = BAR_TUBE
    w, h = x1 - x0, y1 - y0
    cols = np.asarray(colours or [(220, 20, 20)], dtype=np.float32)
    t = np.linspace(0.0, 1.0, w * k)
    pos = t * (len(cols) - 1)
    i0 = np.floor(pos).astype(int)
    i1 = np.minimum(i0 + 1, len(cols) - 1)
    f = (pos - i0)[:, None]
    along = cols[i0] * (1 - f) + cols[i1] * f                                       # (w*k, 3)
    yy = np.linspace(0.0, 1.0, h * k)
    lum = 0.45 + 0.55 * np.sin(np.pi * np.clip(yy * 1.05, 0, 1)) ** 0.7              # round: dark edges
    spec = np.exp(-((yy - 0.28) / 0.08) ** 2) * 0.55                                 # a highlight along its top
    rgb = along[None, :, :] * lum[:, None, None] + 255.0 * spec[:, None, None]
    a = np.dstack([np.clip(rgb, 0, 255), np.full((h * k, w * k), 255.0)]).astype(np.uint8)
    im = Image.fromarray(a, "RGBA")
    m = Image.new("L", im.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius=im.height // 2, fill=255)
    im.putalpha(m)
    return np.asarray(_down(im, w, h))


def bar_slices(colours, n):
    """[(RGBA, x)] the liquid in ``n`` slices left to right (x: the slice's left edge in the tube)."""
    liquid = bar_liquid(colours)
    w = liquid.shape[1]
    edges = [round(i * w / n) for i in range(n + 1)]
    return [(_pad4(np.ascontiguousarray(liquid[:, edges[i]:edges[i + 1]])), edges[i]) for i in range(n)]


# ---- the scene nodes -----------------------------------------------------------------------------------
def hud_names(slug):
    """What a mode finds by name, keyed by role (the kit's struct kit_hud reads the same)."""
    g = "PadMode_%s_Hud" % slug
    names = {"group": g}
    for role in ("Title", "Line", "Award", "AwardSub", "Timer", "Timer_Num", "Timer2", "Timer2_Num", "Gauge",
                 "Gauge_Label"):
        names[role] = "%s_%s" % (g, role)
    return names


class _Ids:
    def __init__(self, first):
        self.n = first

    def take(self, k=1):
        v = list(range(self.n, self.n + k))
        self.n += k
        return v


def _text_node(p, ids, name, words, font, x, y, ltrb, rgba=(1.0, 1.0, 1.0, 1.0), flags=(0, 0), tail=None,
               scale=1.0):
    sid, variant = font
    pn, po = ids.take(2)
    t_flag, t_u32 = (0, 0) if tail is None else tail
    body = SW.text_body(p.symbol["text"], ltrb, rgba, words, sid, variant, 1, (2.0, 0.0), t_flag, t_u32,
                        flags=flags)
    return SW.node(SW.FLAG | pn, name, 1, [(1, 1)], [(1, SW.matrix(sx=scale, sy=scale, tx=x, ty=y))],
                   [(1, p.poly["text"], SW.FLAG | po, body)])


def _bitmap_node(p, ids, name, rgba, x, y, textures):
    """A Bitmap node; the same pixels already used in this HUD are referenced, not copied. ``rgba`` is plain
    alpha; it goes on the card premultiplied, as the game's own pictures are (PAD-416)."""
    a = premultiplied(rgba)
    h, w = a.shape[:2]
    key = (w, h, a.tobytes())
    pn, po = ids.take(2)
    if key in textures:
        tex = SW.texture_ref(textures[key])
    else:
        tid = ids.take()[0]
        textures[key] = tid
        tex = SW.texture_new(tid, w, h, _dds.encode_bc3(a))
    return SW.node(SW.FLAG | pn, name, 1, [(1, 1)], [(1, SW.matrix(tx=x, ty=y))],
                   [(1, p.poly["bitmap"], SW.FLAG | po, SW.bitmap_body(p.symbol["bitmap"], w, h, tex))])


def _group_node(p, ids, name, kids, x=0.0, y=0.0, scale=1.0):
    pn, po = ids.take(2)
    return SW.node(SW.FLAG | pn, name, 1, [(1, 1)], [(1, SW.matrix(sx=scale, sy=scale, tx=x, ty=y))],
                   [(1, p.poly["sprite"], SW.FLAG | po, SW.sprite_body(p.symbol["sprite"], kids))])


def hud_group(p, ids, slug, spec, fonts, art, textures):
    """The Sprite group ``PadMode_<slug>_Hud`` (bytes). ``spec`` (from a mode's assets.json "hud"):
    ``title``, ``line``, ``counters`` ([label, value, sub] x up to 3), ``timer`` (``label``, ``icon``),
    ``gauge`` (``label``, ``kind``, ``count``, ``colours``). ``fonts[variant][k]`` = (size id, variant)
    of the carried font, sizes in px order; ``art`` = {"panel", "disc"} stock badge arrays and the
    game font (``art["font"]``)."""
    names = hud_names(slug)
    g = names["group"]
    prim = lambda k: fonts["GameFont_Primary"][k]           # noqa: E731
    sec = lambda k: fonts["GameFont_Secondary"][k]          # noqa: E731
    kids = []
    title = spec.get("title") or spec.get("name") or slug.upper()
    kids.append(_text_node(p, ids, names["Title"], title, sec(0), 325.9, 444.0, (-245.9, 27.6, 954.1, 102.8),
                           flags=(1, 0)))
    kids.append(_text_node(p, ids, names["Line"], spec.get("line") or " ", prim(2), 325.9, 538.1,
                           (-245.9, -2.0, 954.1, 49.5), flags=(1, 0)))
    for k, c in enumerate((spec.get("counters") or [])[:3]):
        x = COUNTER_X[k]
        label, value, sub = (list(c) + ["", "", ""])[:3]
        kids.append(_text_node(p, ids, "%s_C%d_Label" % (g, k + 1), label or " ", prim(1), x, 103.8,
                               (-2.0, -2.0, 198.0, 43.5)))
        kids.append(_text_node(p, ids, "%s_C%d_Value" % (g, k + 1), value or "0", sec(1), x, 140.1,
                               (-2.0, -2.0, 198.0, 90.9)))
        kids.append(_text_node(p, ids, "%s_C%d_Sub" % (g, k + 1), sub or " ", prim(0), x, 223.9,
                               (-2.0, -2.0, 198.0, 31.6)))
    kids.append(_text_node(p, ids, names["Award"], spec.get("award") or " ", sec(1), 325.9, 262.0,
                           (-245.9, -2.0, 954.1, 90.9)))
    kids.append(_text_node(p, ids, names["AwardSub"], " ", prim(2), 325.9, 356.0, (-245.9, -2.0, 954.1, 49.5)))
    timer = spec.get("timer")
    if timer:
        panel = badge_panel(art["panel"], art["font"], timer.get("label") or title)
        disc = badge_disc(art["disc"], badge_icon(spec, timer))
        words = (timer.get("words") or "").strip()
        tk = [_bitmap_node(p, ids, names["Timer"] + "_Panel", panel, -21.0, 267.0, textures),
              _bitmap_node(p, ids, names["Timer"] + "_Icon", disc, 0.0, 281.8, textures),
              _text_node(p, ids, names["Timer_Num"], " " if words else "00", (p.font[0], p.font[1]), 68.6, 295.4,
                         (18.0, -2.0, 98.0, 67.2), tail=tuple(p.text_tail))]
        if words:                                  # PAD-1801: words in the number box in place of the seconds
            tk.append(_bitmap_node(p, ids, names["Timer"] + "_Words", badge_ready(art["font"], words), READY_X,
                                   READY_Y, textures))
        kids.append(_group_node(p, ids, names["Timer"], tk, 0.0, TIMER_DY))
        tk2 = [_bitmap_node(p, ids, names["Timer2"] + "_Panel", panel, -21.0, 267.0, textures),
               _bitmap_node(p, ids, names["Timer2"] + "_Icon", disc, 0.0, 281.8, textures),
               _text_node(p, ids, names["Timer2_Num"], "00", (p.font[0], p.font[1]), 68.6, 295.4,
                          (18.0, -2.0, 98.0, 67.2), tail=tuple(p.text_tail))]
        kids.append(_group_node(p, ids, names["Timer2"], tk2, 0.0, TIMER2_DY))
    gauge = spec.get("gauge")
    if gauge and (gauge.get("kind") or "spike") == "bar":
        kids.append(_group_node(p, ids, names["Gauge"], bar_gauge(p, ids, g, gauge, sec, textures)))
    elif gauge:
        n = max(1, min(12, int(gauge.get("count") or 3)))
        kind = gauge.get("kind") or "spike"
        cols = [tuple(c) for c in (gauge.get("colours") or [(255, 120, 0)])]
        pips = gauge_pips(kind, n, cols)
        gk = [_text_node(p, ids, names["Gauge_Label"], gauge.get("label") or " ", prim(0), 1160.0, 300.0,
                         (-2.0, -2.0, 198.0, 31.6))]
        ph = pips[0][0].shape[0]
        step = ph - (18 if kind == "segment" else 14)
        top = 338.0                                  # under the right counter and the gauge's label
        for i, (on, off) in enumerate(pips):
            # a segment gauge fills from the BOTTOM: pip 1 is the lowest
            y = top + (n - 1 - i) * step if kind == "segment" else top + i * step
            x = GAUGE_X + 49.0 - on.shape[1] / 2.0
            # each picture its own Sprite group: only a Sprite can be shown and hidden by the mode
            gk.append(_group_node(p, ids, "%s_G%d_Off" % (g, i + 1),
                                  [_bitmap_node(p, ids, "%s_G%d_OffArt" % (g, i + 1), off, 0.0, 0.0, textures)], x, y))
            gk.append(_group_node(p, ids, "%s_G%d_On" % (g, i + 1),
                                  [_bitmap_node(p, ids, "%s_G%d_OnArt" % (g, i + 1), on, 0.0, 0.0, textures)], x, y))
        kids.append(_group_node(p, ids, names["Gauge"], gk))
    return _group_node(p, ids, g, kids)


def bar_gauge(p, ids, g, gauge, sec, textures):
    """The ``_Gauge`` group's children for kind ``bar`` (PAD-416): the frame, ``count`` (up to 40) slices of
    liquid as the pips (``_G<k>_On``; each ``_Off`` an empty picture: the tube's own dark shows), the glass over
    them, and the words to the frame's left - ``words`` (["GODZILLA", "RAGE"]) and the label under them, which
    the mode writes (its percent)."""
    n = max(1, min(BAR_SLICES_MAX, int(gauge.get("count") or 20)))
    cols = [tuple(c) for c in (gauge.get("colours") or [(150, 0, 0), (230, 20, 10), (255, 90, 0), (255, 170, 20)])]
    blank = np.zeros((4, 4, 4), dtype=np.uint8)
    tx, ty = BAR_X + BAR_TUBE[0], BAR_Y + BAR_TUBE[1]
    gk = [_bitmap_node(p, ids, g + "_Gauge_Frame", _pad4(bar_frame(icon(gauge.get("icon") or "rage"))), BAR_X, BAR_Y,
                       textures)]
    for i, (sl, x) in enumerate(bar_slices(cols, n)):
        gk.append(_group_node(p, ids, "%s_G%d_Off" % (g, i + 1),
                              [_bitmap_node(p, ids, "%s_G%d_OffArt" % (g, i + 1), blank, 0.0, 0.0, textures)], tx + x, ty))
        gk.append(_group_node(p, ids, "%s_G%d_On" % (g, i + 1),
                              [_bitmap_node(p, ids, "%s_G%d_OnArt" % (g, i + 1), sl, 0.0, 0.0, textures)], tx + x, ty))
    gk.append(_bitmap_node(p, ids, g + "_Gauge_Glass", _pad4(bar_glass()), BAR_X, BAR_Y, textures))
    # the words, three lines centred to the frame's left as the stock meter's are to its right
    s, cx = 0.4, BAR_X - 78.0                         # the stock meter's words are about 22 px high
    words = list(gauge.get("words") or ["GODZILLA", "RAGE"])[:2]
    for k, w in enumerate(words):
        gk.append(_text_node(p, ids, "%s_Gauge_Word%d" % (g, k + 1), w, sec(0), cx, BAR_Y - 1.0 + 27.0 * k,
                             (-230.0, -2.0, 230.0, 80.0), flags=(1, 0), scale=s))
    gk.append(_text_node(p, ids, "%s_Gauge_Label" % g, gauge.get("label") or " ", sec(0), cx,
                         BAR_Y - 1.0 + 27.0 * len(words), (-230.0, -2.0, 230.0, 80.0), flags=(1, 0), scale=s))
    return gk


#: PAD-680: the pack's progress panel - a column of badges at the right edge under the stock rage meter, each the
#: badge a mode's timer wears (its panel lettered with its label, its icon disc) with the shots it still needs as the
#: number (David: "make it an image like we do for when the mode timer is running and it just countdowns the shots
#: needed, with a logo for King Kong or something on it ... that way we can show a handful of them at the same
#: time"). Each slot holds every mode's badge, hidden; the kit shows one and writes the slot's number
#: (intricate_kit.h, kit_prog_tick). PAD-690: PROGRESS_SLOTS slots (fewer with fewer modes), the badges scaled so
#: the column fills PROGRESS_Y to PROGRESS_BOTTOM, right-aligned at the glass's edge; the newest progress on top,
#: the oldest dropping off (David, on 13 slots at a third of a badge: "way too tiny ... make them large so they are
#: more legible" - one column of 7). The panel is down during the game's battles, as before.
PROGRESS_GROUP = "PadMode_Progress"
PROGRESS_SLOTS = 7                   # the kit's KIT_PROG_SLOTS (16) is the most it looks for; it uses those there are
PROGRESS_Y, PROGRESS_BOTTOM, PROGRESS_DY = 90.0, 596.0, TIMER2_DY     # under the rage meter, over PLAYER 1..
PROGRESS_RIGHT = GLASS_W - 4.0


def progress_layout(n, panel_w):
    """(scale, x, [y per slot]) of ``n`` slot groups: a badge PROGRESS_DY tall at scale 1 (its panel ``panel_w``
    wide, at x -21 and y 267 in its group), as large as fits, never larger than the timer's own."""
    n = max(1, n)
    s = min(1.0, (PROGRESS_BOTTOM - PROGRESS_Y) / (n * PROGRESS_DY))
    x = PROGRESS_RIGHT - s * (panel_w - 21.0)
    return s, x, [PROGRESS_Y - 267.0 * s + PROGRESS_DY * s * k for k in range(n)]


def progress_group(p, ids, huds, art, textures):
    """The Sprite group ``PadMode_Progress`` (bytes): a slot group ``_S<k>`` per mode (PROGRESS_SLOTS at most), each
    with a badge group ``_S<k>_<slug>`` (panel + icon, and PAD-733 ``_Ready``: the shot that starts it, when the
    spec names one - shown at 0 in the number's place) a mode and the slot's number text ``_S<k>_Num``. A badge's
    geometry is the timer badge's (hud_group): the panel at (-21, 267), the icon at (0, 281.8), the number at
    (68.6, 295.4) in its group; the slot scales it (progress_layout)."""
    badges = {}
    for slug, spec in huds:
        spec = spec or {}
        timer = spec.get("timer") or spec.get("badge") or {}          # PAD-690: a mode with no timer names its badge
        title = spec.get("title") or spec.get("name") or slug.upper()
        ready = spec.get("ready")                                     # PAD-733: the shot that starts it, at 0
        badges[slug] = (badge_panel(art["panel"], art["font"], timer.get("label") or title),
                        badge_disc(art["disc"], badge_icon(spec, timer)),
                        badge_ready(art["font"], ready) if ready else None)
    n = min(len(badges), PROGRESS_SLOTS)
    scale, x, ys = progress_layout(n, art["panel"].shape[1])
    slots = []
    for k in range(n):
        sk = "%s_S%d" % (PROGRESS_GROUP, k + 1)
        kids = [_group_node(p, ids, "%s_%s" % (sk, slug), [
                    _bitmap_node(p, ids, "%s_%s_Panel" % (sk, slug), panel, -21.0, 267.0, textures),
                    _bitmap_node(p, ids, "%s_%s_Icon" % (sk, slug), disc, 0.0, 281.8, textures)]
                    # a group around the picture, as a gauge's pips are: the game finds a group by its path, not a
                    # Bitmap (v33 on the rig: a bare picture was never found, never hidden, and showed at 7)
                    + ([_group_node(p, ids, "%s_%s_Ready" % (sk, slug), [
                        _bitmap_node(p, ids, "%s_%s_ReadyArt" % (sk, slug), ready, READY_X, READY_Y, textures)])]
                       if ready is not None else []))
                for slug, (panel, disc, ready) in badges.items()]
        kids.append(_text_node(p, ids, sk + "_Num", "00", (p.font[0], p.font[1]), 68.6, 295.4,
                               (18.0, -2.0, 98.0, 67.2), tail=tuple(p.text_tail)))
        slots.append(_group_node(p, ids, sk, kids, x, ys[k], scale))
    return _group_node(p, ids, PROGRESS_GROUP, slots)


#: PAD-690: the drawn icons, in the order a mode with none (or one another mode of the card took first) is given
#: the next free one
ICONS = ("xilien", "radiation", "bolt", "ghidorah", "oxygen", "maser", "anguirus", "rage", "crystal", "snowflake",
         "rose", "claw")


def unique_icons(huds):
    """``huds`` with no two modes' badges alike (David, PAD-690: "make sure that each one has a unique icon
    too"): a mode with its own picture (``icon_file``) wears it; one naming a drawn icon keeps it unless an earlier
    mode has it; one naming none, or a taken one, gets the next free drawn icon (when one is left). The pick goes in
    the spec's ``badge_icon``, which the running timer's badge and the progress panel's both wear."""
    used, out = set(), []
    for slug, spec in huds:
        spec = dict(spec or {})
        if not spec.get("icon_file"):
            want = (spec.get("timer") or spec.get("badge") or {}).get("icon")
            if not want or want in used:
                want = next((k for k in ICONS if k not in used), want or "xilien")
            used.add(want)
            spec["badge_icon"] = want
        out.append((slug, spec))
    return out


def build_huds(p, data, huds, font_scene):
    """(library entry, [group bytes], {slug: hud_names}) for ``huds`` = [(slug, spec)] in the profiled
    scene ``data`` (``p`` its profile, rebased when ``data`` has grown): the game font carried from
    ``font_scene`` (the bytes of :data:`GAME_FONT_SCENE`), one HUD group per mode and (PAD-680) the pack's
    progress panel. Called by :func:`scene_write.add_screens`, which splices them in with the screens and
    clips in one pass."""
    if not p.scene_id.startswith("32e6ae28"):
        raise HudError("a mode's HUD goes in Godzilla's slide-outs scene 32e6ae28, not %s" % p.label)
    base = p.first_free_id + FONT_BASE_GAP
    entry, sizes = SW.carried_game_font(font_scene, FONT_CLASS, FONT_KEY, base)
    fonts = {v: [(sid, v) for sid, _px in sorted(s, key=lambda t: t[1])] for v, s in sizes.items()}
    if len(fonts.get("GameFont_Primary", ())) < 3 or len(fonts.get("GameFont_Secondary", ())) < 2:
        raise HudError("the battle scene's font does not have the sizes a HUD uses")
    panel, disc = stock_badge(data)
    art = {"panel": panel, "disc": disc, "font": GameFont(font_scene)}
    ids = _Ids(base + 0x800)
    textures, groups, names = {}, [], {}
    huds = unique_icons(huds)
    for slug, spec in huds:
        name = hud_names(slug)["group"]
        if SW.string(name) in data:
            raise HudError("the HUD scene already has %s" % name)
        groups.append(hud_group(p, ids, slug, spec or {}, fonts, art, textures))
        names[slug] = hud_names(slug)
    panel = [(slug, spec) for slug, spec in huds if (spec or {}).get("progress", True)]   # PAD-1801: not a video mode
    if panel and SW.string(PROGRESS_GROUP) not in data:
        groups.append(progress_group(p, ids, panel, art, textures))
    # No byte search for the ids (a screen's seven are checked that way): two thousand FLAG|id words
    # meet the textures' random bytes. The profile's first_free_id is above every id the file uses,
    # and ours start FONT_BASE_GAP past it, clear of the screens' (7 each) and a graft's.
    if ids.n - p.first_free_id > 0x10000:
        raise HudError("the HUD takes too many object ids")
    return entry, groups, names
