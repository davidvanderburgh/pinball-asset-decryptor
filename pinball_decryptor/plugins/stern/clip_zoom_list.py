"""How far each clip is zoomed, every time the game plays it (PAD-2440).

Spike 2 Godzilla plays most clips through one player, and hands it a crop with every clip: the zoom belongs to the
moment, not to the clip. Which crop goes with which clip was read out of the game programs beforehand
(``scripts/make_clip_zooms.py``, several minutes a build) and comes with the app in ``data/clip_zooms.json.xz``::

    {"format": 1, "builds": {"godzilla_le 1.17.0": {clip: [[part of the game, crop, loops], ...]}}}

*crop* is the label the game passes, None when the reading could not tell; *loops* is 1, 0 or None. How far a crop
zooms is not in there: it is read off the project's own scene (:func:`.full_frame.players`)."""
from __future__ import annotations

import json
import lzma
import os

from . import full_frame

DATA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "clip_zooms.json.xz")
DATA_FORMAT = 1
#: the game's screen
SCREEN = (1360, 768)
HEADER = ("Clip", "Card path", "Part of the game", "View", "Zoom", "Picture shown %", "Cut off left %",
          "Cut off right %", "Cut off top %", "Cut off bottom %", "Loops", "Full frame", "Zoom with your settings",
          "Your replacement", "Note")
UNKNOWN = "Not known"
NO_USE = "No use found in the game's program"
NOT_READ = "The app couldn't work out this zoom"
OWN_PLAYER = "On its own screen, always the same size"

_cache = {}


def builds(path=None):
    """``{"<game> <version>": {clip: [[part, crop, loops]]}}``, ``{}`` when the file is missing or unreadable."""
    path = path or DATA_PATH
    try:
        st = os.stat(path)
        key = (st.st_size, st.st_mtime_ns)
        if _cache.get(path, (None,))[0] != key:
            with lzma.open(path, "rt", encoding="utf-8") as f:
                data = json.load(f)
            got = data.get("builds") if data.get("format") == DATA_FORMAT else None
            _cache[path] = (key, got if isinstance(got, dict) else {})
        return _cache[path][1]
    except (OSError, ValueError, EOFError, AttributeError, lzma.LZMAError):
        return {}


def save(entries, path=None):
    """Write *entries* as the data file; the same entries give the same bytes."""
    path = path or DATA_PATH
    raw = json.dumps({"format": DATA_FORMAT, "builds": entries}, sort_keys=True, separators=(",", ":")).encode("utf-8")
    with open(path + ".tmp", "wb") as f:
        f.write(lzma.compress(raw, preset=9 | lzma.PRESET_EXTREME))
    os.replace(path + ".tmp", path)


def _numbers(version):
    return tuple(int(x) for x in str(version or "").replace("_", ".").split(".") if x.isdigit())


def for_card(game, version, path=None):
    """``(version read, {clip: moments})`` for a card: its own version, else the nearest of the same game;
    ``("", {})`` for a game that isn't there."""
    have = {}
    for key, clips in builds(path).items():
        g, _sp, v = key.partition(" ")
        if g == game:
            have[_numbers(v)] = (v, clips)
    if not have:
        return "", {}
    want = _numbers(version)
    if want in have:
        return have[want]

    def far(v):
        return [abs(a - b) for a, b in zip(v + (0,) * 4, want + (0,) * 4)]
    return have[min(sorted(have, reverse=True), key=far)] if want else have[max(have)]


def cut(matrix, base, size=SCREEN):
    """``(zoom, picture shown, left, right, top, bottom)`` of a crop's *matrix* against Normal's *base*, the last
    five as shares of the whole picture."""
    w, h = size
    zx, zy = matrix[0] / base[0], matrix[3] / base[3]
    x, y = matrix[4] - base[4], matrix[5] - base[5]
    left, right = max(0.0, -x) / (w * zx), max(0.0, x + w * zx - w) / (w * zx)
    top, bottom = max(0.0, -y) / (h * zy), max(0.0, y + h * zy - h) / (h * zy)
    return zx, (1 - left - right) * (1 - top - bottom), left, right, top, bottom


def views(assets_dir):
    """``({crop label: cut()}, the shared player's clips)`` of the project's scene."""
    out, clips = {}, set()
    for card, node, _crops, names in full_frame.players(assets_dir):
        clips |= set(names)
        labels = {lab: int(f) for lab, f in full_frame._root_labels(assets_dir, card)}
        tracks = {int(f): m for f, m in node["tr"]}
        base = tracks[labels[full_frame.NORMAL]]
        for lab, f in labels.items():
            if f in tracks:
                out.setdefault(lab, cut(tracks[f], base))
    return out, clips


def _pct(x):
    return "%.1f" % (100 * x + 0.0)


def rows(assets_dir, game, version, clips, ticked=(), whole=False, path=None):
    """The list, :data:`HEADER` first: a row for each clip and moment.

    *clips* is ``[(clip name, card path, your replacement)]``, a mode's own copy of a clip with the clip's name and the
    mode's words after them; *ticked* the names shown full frame, *whole* whether
    all of them are."""
    from .video_sizes import player_zooms
    seen, shared = views(assets_dir)
    read, uses = for_card(game, version, path)
    fixed, ticked = player_zooms(assets_dir), set(ticked)
    other = "" if not read or _numbers(read) == _numbers(version) else \
        "Read from version %s. Your card is %s." % (read, version or "another version")
    out = [HEADER]
    for name, card, mine, *copy in sorted(clips, key=lambda c: (c[0].lower(), c[1])):
        of, mode = copy or (name, "")
        if of not in shared:
            z = fixed.get(name)
            zoom = "%.2f" % z[2] if z else UNKNOWN
            out.append((name, card, "", "", zoom, "", "", "", "", "", "", "No", zoom, mine, OWN_PLAYER if z else NOT_READ))
            continue
        full = whole or name in ticked
        yes = "Yes" if full else "No"
        moments = uses.get(of) or ()
        if copy:                                    # its mode's moment isn't told apart: a zoom all of them share
            crops = {m[1] for m in moments}
            moments = [[mode, crops.pop() if len(crops) == 1 else None, None]]
        if not moments:
            note = NO_USE if uses else "Your card's version has no zoom list"
            out.append((name, card, "", "", UNKNOWN, "", "", "", "", "", "", yes, "1.00" if full else UNKNOWN, mine,
                        note))
        for part, crop, loops in moments:
            got = seen.get(crop) if crop else None
            zoom = "%.2f" % got[0] if got else UNKNOWN
            sides = tuple(_pct(x) for x in got[1:]) if got else ("",) * 5
            out.append((name, card, part, crop or "", zoom) + sides
                       + ({1: "Yes", 0: "No"}.get(loops, ""), yes, "1.00" if full else zoom, mine,
                          "This mode's own copy of %s" % of if copy else
                          other if got else ". ".join(filter(None, (NOT_READ, other)))))
    return out
