# -*- coding: utf-8 -*-
"""padapiav.py - PAD's modes on American Pinball's newer titles (Hot Wheels, Galactic Tank Force, Barry-O's BBQ).

Those games are Python on procgame like the older ones, but nothing they show or play goes through procgame: the
game sends lines of JSON to ``apiav``, AP's own player, through ``game.av_controller``.  This module stands in for the
parts of procgame padmodes_proc.py uses there:

  DMD         Frame, FrameLayer, GroupedLayer, MovieLayer, Animation: the names of procgame.dmd, but a frame keeps
              WHAT was drawn (boxes, texts, pictures, clips) instead of pixels
  Screen      a mode's layer as objects of the player's; only what changed is sent
  Font        a font of the game's, measured from its file (the player never answers a question)
  Sound       game.sound with the older procgame's names, and the mode's own files as Sound objects of the player's

What the player does was measured on all three titles' own players (PAD-2375):
  - Hot Wheels' older one ignores a Rectangle's ``alpha``; a colour of eight digits (RRGGBBAA) is see-through on all.
  - A colour ending in 00, which should be invisible, is drawn solid (BBQ's): such a box is not sent at all.
  - Deleting an Image there takes the file's texture away from every other Image of the file.  So nothing but a clip is
    ever deleted: an object no longer needed is hidden (``enabled``) and used again.
  - width and height stretch an Image, a Video or a Rectangle; a Text's x, y are the top left of its line.

Python 2.7 to 3.14: Hot Wheels and BBQ run on older Pythons than Tank.  Staged beside padmodes_proc.py in pad/.
"""
import json
import os
import random
import re
import struct
import sys
import time

PY2 = sys.version_info[0] < 3
_HERE = os.path.dirname(os.path.abspath(__file__))
#: over everything of the game's own (its high score entry is at 500,000)
Z = {"runtime": 900000, "page": 920000, "attract": 940000}
_JOINED = []            # [[av_controller, Player]]: the game's, once


def _str(s):
    return s.encode("utf-8") if PY2 and not isinstance(s, str) else s


def on(game):
    """The game's Player when it draws through apiav, else None.  Its framework makes an ``av_controller`` on
    Oktoberfest too, which draws itself: the sound controller says it, apiav's own beside AVController or procgame's."""
    av = getattr(game, "av_controller", None)
    if av is None or not callable(getattr(av, "send", None)) or \
            type(getattr(game, "sound", None)).__module__ != type(av).__module__:
        return None
    if not _JOINED or _JOINED[0][0] is not av:
        _JOINED[:] = [[av, Player(game, av)]]
    return _JOINED[0][1]


def current():
    """The Player already joined, else None (for code with no game at hand)."""
    return _JOINED[0][1] if _JOINED else None


#: PAD-2492: the stand-in of a framework that has no procgame.dmd at all (dp's: padmodes_dp.py sets it)
USE = None


def dmd_of(game):
    """procgame's dmd module, or the stand-in on an apiav or dp title."""
    if USE is not None:
        return USE
    if on(game) is not None:
        return DMD
    from procgame import dmd
    return dmd


def drawing(mode, on):
    """PAD-2369: between True and False the layer *mode* sets on its way to a finished one stay here. The player would
    take a clip that is not in every one of them down and start it again, each draw, and falls behind."""
    d = mode.__dict__
    d["_pad_drawing"] = on
    if on:
        d["_pad_shown"] = d.get("_pad_layer")
    elif mode.layer is not d.get("_pad_shown"):
        layer = mode.layer
        d["_pad_layer"] = d["_pad_shown"]           # what the player shows now: nothing after it is a change too
        mode.layer = layer


def mode_class(game, cls, where):
    """*cls* (one of PAD's modes); on an apiav title its ``layer`` goes to the player each time it is set."""
    p = on(game)
    if p is None:
        return cls

    def get(self):
        return self.__dict__.get("_pad_layer")

    def put(self, layer):
        if layer is None and self.__dict__.get("_pad_layer") is None:
            return
        self.__dict__["_pad_layer"] = layer
        if not self.__dict__.get("_pad_drawing"):
            p.screen.show(where, layer)
    cls.layer = property(get, put)
    return cls


class Player(object):
    def __init__(self, game, av):
        self.game, self.av, self._defs, self._fonts, self._sound = game, av, None, None, None
        self.screen = Screen(self.send)

    def send(self, lines):
        self.av.send("".join(json.dumps(x, sort_keys=True) + "\r\n" for x in lines))

    @property
    def defs(self):
        if self._defs is None:
            self._defs = Defs(assets_dir(os.path.dirname(_HERE)))
        return self._defs

    @property
    def fonts(self):
        if self._fonts is None:
            self._fonts = self.defs.make_fonts()
        return self._fonts

    @property
    def sound(self):
        snd = self.game.sound
        if self._sound is None or self._sound.sc is not snd:
            self._sound = Sound(snd, self)
        return self._sound


# ============================================================================ the game's own definitions
def assets_dir(base):
    """The assets folder (the one with defs/screens.json) in the machine folder or one below it, or ''."""
    here = [base] + [os.path.join(base, d) for d in sorted(os.listdir(base))] if os.path.isdir(base) else []
    for d in here:
        a = os.path.join(d, "assets")
        if os.path.isfile(os.path.join(a, "defs", "screens.json")):
            return a
    return ""


_ENTRY = re.compile(r'"(SoundSet|Sound|Font|Style)"\s*:\s*(?=\{)')
_NOTE = re.compile(r"(?m)^[ \t]*#.*$")


class Defs(object):
    """assets/defs: the game's fonts, sounds, styles and screen size.  JSON with # comment lines, several a file."""

    def __init__(self, assets):
        self.assets = assets
        self.size = (1920, 1080)
        self.fonts, self.sounds, self.styles = {}, {}, {}
        self.sets = {}                                   # a sound of several recordings, one of them heard a time
        into = {"Sound": self.sounds, "Font": self.fonts, "Style": self.styles, "SoundSet": self.sets}
        dec = json.JSONDecoder(strict=False)
        for d, dirs, files in os.walk(os.path.join(assets, "defs") if assets else os.devnull):
            dirs.sort()
            for fn in sorted(files):
                if not fn.endswith(".json"):
                    continue
                try:
                    with open(os.path.join(d, fn), "rb") as f:
                        text = _NOTE.sub("", f.read().decode("utf-8", "replace"))
                except (IOError, OSError):
                    continue
                if fn == "screens.json":
                    self._screen(text)
                for hit in _ENTRY.finditer(text):
                    try:
                        e = dec.raw_decode(text, hit.end())[0]
                    except ValueError:
                        continue
                    key = _str(e.get("id") or "")
                    if key and key[0] != ".":            # ".x" is said of the object it stands in
                        into[hit.group(1)][key] = e

    def _screen(self, text):
        m = re.search(r'"main"\s*:\s*(\{[^{}]*\})', text)
        try:
            e = json.loads(m.group(1))
            self.size = (int(e["width"]), int(e["height"]))
        except (AttributeError, KeyError, TypeError, ValueError):
            pass

    def path(self, name):
        for d in ("screen", "", "sound", "sounds", "audio"):
            p = os.path.join(self.assets, d, name)
            if os.path.isfile(p):
                return p
        return ""

    def group(self, e, deep=0):
        """The channel group an entry plays on, its own or its style's."""
        if e.get("channelGroup"):
            return _str(e["channelGroup"])
        up = e.get("style")
        st = self.styles.get(_str(up)) if isinstance(up, type(u"")) else None
        return self.group(st, deep + 1) if st is not None and deep < 6 else ""

    def kind(self, key):
        """'music', 'speech' or 'fx'."""
        e = self.sounds.get(key) or {}
        g = (self.group(e) or _str(e.get("style") or "") if not isinstance(e.get("style"), list) else self.group(e)).lower()
        return "music" if "music" in g else "speech" if "speech" in g or "voice" in g else "fx"

    def sound_paths(self):
        """{key: its file in the assets folder}, the first of a sound with several."""
        out = {}
        for k, e in self.sounds.items():
            p = e.get("pathname")
            p = p[0] if isinstance(p, list) and p else p
            if isinstance(p, type(u"")) and self.path(_str(p)):
                out[k] = os.path.relpath(self.path(_str(p)), self.assets).replace(os.sep, "/")
        return out

    def recordings(self, key, deep=0):
        """Every file a sound can play, through the sets it names and the sets those name."""
        e = self.sounds.get(key) or self.sets.get(key) or {}

        def flat(v):
            return [y for x in v for y in flat(x)] if isinstance(v, list) else [_str(v)] if isinstance(v, type(u"")) else []
        out = flat(e.get("pathname"))
        for k in flat(e.get("soundSet")) if deep < 6 else ():
            out += self.recordings(k, deep + 1)
        return out

    def make_fonts(self):
        """{name: Font}: one a font file, named as the game does without the size at the end ("hw_bold_140" and
        "hw_bold_60" are "hw_bold"); the game's own names work too.  "default" is the file it uses most."""
        by, out = {}, {}
        for k in sorted(self.fonts):
            p = self.path(_str(self.fonts[k].get("pathname") or ""))
            if p:
                by.setdefault(p, []).append(k)
        used = {}
        for p in sorted(by):
            stems = [re.sub(r"(_\d+)+$", "", k) or k for k in by[p]]
            name = max(sorted(set(stems)), key=stems.count)
            if name in used or name == "default":
                name = by[p][0]
            f = used[name] = Font(name, p)
            for k in by[p]:
                out.setdefault(k, f)
        out.update(used)
        self.font_names = sorted(used)
        if by:
            most = max(sorted(by), key=lambda p: len(by[p]))
            out["default"] = [f for f in used.values() if f.path == most][0]
        return out


# ============================================================================ fonts
class Font(object):
    def __init__(self, name, path):
        self.name, self.path, self._t = name, path, None

    def pad_size(self, text, size):
        """(width, height) of a line of *text* at *size*, as the player draws it."""
        if self._t is None:
            try:
                self._t = _truetype(self.path)
            except Exception:
                self._t = (1000, 1200, {}, [600])
        upem, high, cmap, adv = self._t
        w = 0
        for c in text.decode("utf-8", "replace") if PY2 and isinstance(text, str) else text:
            g = cmap.get(ord(c), 0)
            w += adv[g if g < len(adv) else -1]
        return int(w * size / float(upem) + 0.999), int(high * size / float(upem) + 0.999)

    def draw(self, frame, text, x, y, color, _bg=None, font_size=10):
        w, h = self.pad_size(text, font_size)
        frame.prims.append({"kind": "Text", "x": x, "y": y, "w": w, "h": h, "text": text, "font": self.path,
                            "size": int(font_size), "color": tuple(color[:3])})


def _truetype(path):
    """(units an em, line height, {code: glyph}, [advance]) of a .ttf or .otf."""
    with open(path, "rb") as f:
        d = f.read()
    at = struct.unpack_from(">I", d, 12)[0] if d[:4] == b"ttcf" else 0
    tab = {}
    for i in range(struct.unpack_from(">H", d, at + 4)[0]):
        tag, _c, off, _n = struct.unpack_from(">4sIII", d, at + 12 + 16 * i)
        tab[tag] = off
    upem = struct.unpack_from(">H", d, tab[b"head"] + 18)[0]
    up, down = struct.unpack_from(">hh", d, tab[b"hhea"] + 4)
    n = struct.unpack_from(">H", d, tab[b"hhea"] + 34)[0]
    adv = [struct.unpack_from(">H", d, tab[b"hmtx"] + 4 * i)[0] for i in range(n)]
    best = None
    for i in range(struct.unpack_from(">H", d, tab[b"cmap"] + 2)[0]):
        plat, enc, off = struct.unpack_from(">HHI", d, tab[b"cmap"] + 4 + 8 * i)
        o = tab[b"cmap"] + off
        fmt = struct.unpack_from(">H", d, o)[0]
        if fmt in (4, 12) and (plat, enc) in ((3, 1), (3, 10), (0, 3), (0, 4), (0, 1), (0, 0), (3, 0)):
            if best is None or fmt > best[0]:
                best = (fmt, o, (plat, enc) == (3, 0))
    cmap = {}
    if best is not None and best[0] == 12:
        o = best[1]
        for i in range(struct.unpack_from(">I", d, o + 12)[0]):
            a, b, g = struct.unpack_from(">III", d, o + 16 + 12 * i)
            for c in range(a, min(b, a + 0xFFFF) + 1):
                cmap[c] = g + c - a
    elif best is not None:
        o = best[1]
        s = struct.unpack_from(">H", d, o + 6)[0] // 2
        for i in range(s):
            end = struct.unpack_from(">H", d, o + 14 + 2 * i)[0]
            start = struct.unpack_from(">H", d, o + 16 + 2 * s + 2 * i)[0]
            delta = struct.unpack_from(">H", d, o + 16 + 4 * s + 2 * i)[0]
            ro = o + 16 + 6 * s + 2 * i
            r = struct.unpack_from(">H", d, ro)[0]
            for c in range(start, min(end, 0xFFFE) + 1):
                g = c
                if r:
                    g = struct.unpack_from(">H", d, ro + r + 2 * (c - start))[0]
                    if not g:
                        continue
                cmap[c & 0xFF if best[2] else c] = (g + delta) & 0xFFFF
    return upem, up - down, cmap, adv


# ============================================================================ procgame.dmd's names
class Frame(object):
    """What was drawn, in order.  A picture is a frame with one Image."""

    def __init__(self, width, height):
        self.width, self.height, self.prims = int(width), int(height), []

    def fill_rect(self, x, y, w, h, c):
        self.prims.append({"kind": "Rectangle", "x": x, "y": y, "w": w, "h": h,
                           "color": tuple(c) + (255,) * (4 - len(c))})

    def copy(self):
        f = Frame(self.width, self.height)
        f.prims = [dict(p) for p in self.prims]
        return f

    def scale(self, _new, w, h):
        kx, ky = float(w) / max(1, self.width), float(h) / max(1, self.height)
        for p in self.prims:
            p.update(x=p["x"] * kx, y=p["y"] * ky, w=p["w"] * kx, h=p["h"] * ky)
            if "size" in p:
                p["size"] = max(1, int(p["size"] * min(kx, ky)))
        self.width, self.height = int(w), int(h)


class Layer(object):
    """The game reads a mode's layer itself (Hot Wheels logs every one's ``enabled`` when its modes change), so
    this has every field procgame's own Layer has, at the same defaults."""
    opaque, enabled, composite_op, transition, blendmode, alpha, tag = False, True, "copy", None, None, None, None
    target_x = target_y = target_x_offset = target_y_offset = container_x_offset = container_y_offset = 0
    scale_x = scale_y = container_x_scale = container_y_scale = 1

    def __init__(self, opaque=False):
        self.opaque, self.x, self.y = opaque, 0, 0

    def reset(self):
        pass

    def next_frame(self):
        return None

    def composite_next(self, target):
        return None

    def set_target_position(self, x, y):
        self.x, self.y = x, y

    def drawn(self):
        return []

    def prims(self):
        """The layer's draws, where they are on what it stands on."""
        if not self.enabled:
            return []
        return [dict(p, x=p["x"] + self.x, y=p["y"] + self.y) for p in self.drawn()]


class FrameLayer(Layer):
    def __init__(self, opaque=False, frame=None):
        Layer.__init__(self, opaque)
        self.frame = frame

    def drawn(self):
        return self.frame.prims if self.frame is not None else []


class GroupedLayer(Layer):
    def __init__(self, width, height, layers=None, opaque=False):
        Layer.__init__(self, opaque)
        self.layers = list(layers or [])

    def drawn(self):
        return [p for x in self.layers if x is not None for p in x.prims()]


class MovieLayer(Layer):
    """A clip the player plays by itself.  frame_pointer is told by the clock from when it is first shown."""
    RATE = 30.0

    def __init__(self, opaque=False, hold=True, repeat=False, movie_file_path=""):
        Layer.__init__(self, opaque)
        self.path, self.hold, self.repeat, self.since = movie_file_path, hold, repeat, 0.0
        w, h, self.secs = movie_facts(movie_file_path)
        self.width, self.height = w or 1280, h or 720
        self.frame_count = int(self.secs * self.RATE)

    def get_width(self):
        return self.width

    def get_height(self):
        return self.height

    @property
    def frame_pointer(self):
        return int((time.time() - self.since) * self.RATE) if self.since else 0

    def drawn(self):
        self.since = self.since or time.time()
        return [{"kind": "Video", "x": 0, "y": 0, "w": self.width, "h": self.height, "path": self.path,
                 "loop": bool(self.repeat), "hold": bool(self.hold)}]


class Animation(object):
    def __init__(self):
        self.frames = []

    def load(self, path):
        w, h = picture_size(path)
        f = Frame(w, h)
        f.prims.append({"kind": "Image", "x": 0, "y": 0, "w": w, "h": h, "path": path})
        self.frames = [f]
        return self


def fit_layer(inner, w, h):
    """A clip at w x h: the player scales it."""
    inner.width, inner.height = int(w), int(h)
    return inner


class DMD(object):
    """In place of the module procgame.dmd."""
    Frame, Layer, FrameLayer, GroupedLayer, MovieLayer, Animation = Frame, Layer, FrameLayer, GroupedLayer, MovieLayer, Animation
    fit_layer = staticmethod(fit_layer)


def picture_size(path):
    with open(path, "rb") as f:
        d = f.read(32)
        if d[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", d[16:24])
        if d[:3] == b"GIF":
            return struct.unpack("<HH", d[6:10])
        if d[:2] == b"BM":
            w, h = struct.unpack("<ii", d[18:26])
            return w, abs(h)
        if d[:2] == b"\xff\xd8":
            f.seek(2)
            while True:
                b = f.read(4)
                if len(b) < 4 or b[:1] != b"\xff":
                    break
                m, n = struct.unpack(">xBH", b)
                if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                    h, w = struct.unpack(">xHH", f.read(5))
                    return w, h
                f.seek(n - 2, 1)
    raise ValueError("%s is not a picture this game's player shows" % os.path.basename(path))


def movie_facts(path):
    """(width, height, seconds) of an mp4 or mov; zeros where the file does not say."""
    out = [0, 0, 0.0]

    def boxes(f, end):
        while f.tell() + 8 <= end:
            at = f.tell()
            n, kind = struct.unpack(">I4s", f.read(8))
            if n == 1:
                n = struct.unpack(">Q", f.read(8))[0]
            stop = end if n == 0 else at + n
            if stop <= at or stop > end:
                return
            if kind in (b"moov", b"trak"):
                boxes(f, stop)
            elif kind == b"mvhd":
                b = f.read(32)
                scale, n = struct.unpack_from(">IQ", b, 20) if bytearray(b)[0] else struct.unpack_from(">II", b, 12)
                out[2] = n / float(scale or 1)
            elif kind == b"tkhd":
                f.seek(stop - 8)
                w, h = struct.unpack(">II", f.read(8))
                if w and h:
                    out[0], out[1] = w >> 16, h >> 16
            f.seek(stop)
    try:
        with open(path, "rb") as f:
            boxes(f, os.path.getsize(path))
    except (IOError, OSError, struct.error):
        pass
    return tuple(out)


# ============================================================================ the player's screen
class Screen(object):
    """Each owner (the running mode, the settings page, the attract items) shows one layer at a time."""

    def __init__(self, send):
        self.send, self.shown, self.free, self.fonts, self.n = send, {}, {}, {}, 0

    def show(self, owner, layer):
        out, left, now = [], list(self.shown.get(owner, ())), []
        for i, p in enumerate(layer.prims() if layer is not None else ()):
            if p["kind"] == "Rectangle" and len(p["color"]) > 3 and not p["color"][3]:
                continue                                 # nothing to see, and the player draws opacity 00 solid
            want, same = self.attrs(p, out), (p["kind"], p.get("path"))
            want["z"], want["enabled"] = Z.get(owner, Z["runtime"]) + i, True
            o = self.take(left, same) or self.take(self.free.get(same, []), same)
            if o is None:
                self.n += 1
                o = {"id": "pad_%d" % self.n, "same": same, "has": want}
                out.append({p["kind"]: dict(want, id=o["id"], container="main")})
            else:
                new = dict((k, v) for k, v in want.items() if o["has"].get(k) != v)
                if new:
                    o["has"].update(new)
                    out.append({"setAttribute": dict(new, id=o["id"])})
            now.append(o)
        for o in left:
            if o["same"][0] == "Video":                  # it would go on playing, hidden
                out.append({"setAttribute": {"id": o["id"], "deleted": True}})
                continue
            o["has"]["enabled"] = False
            out.append({"setAttribute": {"id": o["id"], "enabled": False}})
            self.free.setdefault(o["same"], []).append(o)
        self.shown[owner] = now
        if out:
            self.send(out)

    @staticmethod
    def take(some, same):
        for i, o in enumerate(some):
            if o["same"] == same:
                return some.pop(i)
        return None

    def attrs(self, p, out):
        a = {"x": int(p["x"]), "y": int(p["y"])}
        if p["kind"] == "Text":
            key = (p["font"], p["size"])
            if key not in self.fonts:
                self.fonts[key] = "pad_font_%d" % (len(self.fonts) + 1)
                out.append({"Font": {"id": self.fonts[key], "type": "TrueType", "pathname": p["font"], "pointSize": p["size"]}})
            a.update(text=p["text"], font=self.fonts[key], textColor="%02X%02X%02X" % p["color"])
            return a
        a.update(width=max(1, int(p["w"])), height=max(1, int(p["h"])))
        if p["kind"] == "Rectangle":
            a["fillColor"] = "%02X%02X%02X%02X" % p["color"]
        else:
            a["pathname"] = p["path"]
            if p["kind"] == "Image":
                a["transparent"] = True
            else:
                a.update(loop=p["loop"], holdLastFrame=p["hold"] and not p["loop"])
        return a


# ============================================================================ sounds
class Sound(object):
    """The game's SoundController with the names padmodes_proc.py uses.  The game's own sounds go through the
    controller; a file of a mode's is a Sound object of the player's, in the game's own style for its kind, so it has
    the game's volume and the music dips under a callout as it does for the game's."""
    pad_apiav = True

    def __init__(self, sc, player):
        self.sc, self.player, self.own, self.playing, self.back, self.refuse = sc, player, {}, None, None, None
        d = player.defs
        kinds = dict((k, d.kind(k)) for k in d.sounds)
        self.sounds = dict((k, {"is_voice": v == "speech", "sound_list": []}) for k, v in kinds.items() if v != "music")
        self.music = dict((k, []) for k, v in kinds.items() if v == "music")
        play = sc.play

        def gated(key, *a, **k):                         # game_sounds: a kind a mode silences is not played
            if self.refuse is not None and key in self.sounds and self.refuse("speech" if self.sounds[key]["is_voice"] else "fx"):
                return None
            return self._play(key, *a, **k)
        self._play = play
        sc.play = gated

    def hear_callouts(self, caps):
        """PAD-2489: each of the game's sounds that has words starts them. The player says neither which of a sound's
        files it picked nor when one ends: a sound with several is split into one a file, the pick is made here, and the
        words stay for the recording's length."""
        play, stop, d = self._play, getattr(self.sc, "stop", None), self.player.defs
        takes, on = {}, {}

        def heard(key, *a, **k):
            e = d.sounds.get(key) or d.sets.get(key) or {}
            files = d.recordings(key)
            words = [caps.find(d.path(f) or f) for f in files]
            if not (caps.row and any(words)):
                return play(key, *a, **k)
            if len(files) == 1:
                caps.say(words[0])
                return play(key, *a, **k)
            i = random.randrange(len(files))
            if (key, i) not in takes:
                takes[key, i] = "pad_take_%d" % (len(takes) + 1)
                one = dict(e, id=takes[key, i], pathname=[files[i]])
                one.pop("soundSet", None)
                self.player.send([{"Sound": one}])
            on[key] = takes[key, i]
            self.player.send([{"setAttribute": {"id": on[key], "play": True}}])
            if words[i]:
                caps.say(words[i])
            return None
        self._play = heard
        if stop is not None:
            def stopped(key, *a, **k):
                if key in on:
                    self.player.send([{"setAttribute": {"id": on.pop(key), "stop": True}}])
                return stop(key, *a, **k)
            self.sc.stop = stopped

    def style(self, kind):
        """What makes a new Sound object play as the game's own of *kind* do."""
        d = self.player.defs
        groups = set(d.group(e) for e in list(d.sounds.values()) + list(d.styles.values()))
        for style, group in {"music": (("music", "musicChannel"),), "speech": (("speech", "speechChannels"),),
                             "fx": (("sfx", "sfxChannels"), ("", "SoundChan5_group"), ("sfx", ""))}[kind]:
            if style and style in d.styles and (not group or d.group(d.styles[style]).startswith(group)):
                return {"style": style}
            if group in groups:
                return {"channelGroup": group}
        return {"channelGroup": {"music": "musicChannels", "speech": "speechChannels", "fx": "sfxChannels"}[kind]}

    def make(self, key, path, kind, **more):
        if key not in self.own:
            self.own[key] = "pad_snd_%d" % (len(self.own) + 1)
            self.player.send([{"Sound": dict(self.style(kind), id=self.own[key], pathname=path, **more)}])
        return self.own[key]

    def register_sound(self, key, path, is_voice=False, **_k):
        self.make(key, path, "speech" if is_voice else "fx")
        self.sounds[key] = {"is_voice": bool(is_voice), "sound_list": []}

    def register_music(self, key, path, **_k):
        self.make(key, path, "music", loop=True)
        self.music[key] = []

    def play(self, key, **k):
        if key in self.own:
            self.player.send([{"setAttribute": {"id": self.own[key], "play": True}}])
            return None
        return self._play(key, **k)              # a mode's pick of the game's sounds is heard whatever game_sounds says
    play_voice = play

    def play_music(self, key, loops=-1, **_k):
        """A mode's music in place of the game's, which stop_music gives back."""
        if key not in self.own:
            return self.sc.play_music(key, loops=loops)
        self.back = getattr(self.sc, "current_music_key", None)
        self.sc.stop_music()
        self.playing = key
        self.player.send([{"setAttribute": {"id": self.own[key], "play": True}}])

    def stop_music(self):
        """-> the game's music that is back, or None."""
        if self.playing is None:
            return self.sc.stop_music()
        self.player.send([{"setAttribute": {"id": self.own[self.playing], "stop": True}}])
        self.playing, back, self.back = None, self.back, None
        now = getattr(self.sc, "current_music_key", None)
        if now or not back:                              # the game began another while ours played
            return now
        self.sc.play_music(back)
        return back

    def say(self, path):
        """A word of the spoken scores."""
        key = "pad_say_" + path
        self.make(key, path, "speech")
        self.play(key)
