"""The animations of American Pinball's games, from the card's own asset lists (PAD-2499).

Two generations, and a game can carry both:

* Houdini, Oktoberfest and Legends of Valhalla list them in ``config/asset_list*.yaml``: an ``Animations:`` item
  names numbered pictures under ``assets/dmd`` (``bonus/bonus_%03d.png``, counted from 0 until one is missing) and
  how many ticks each stays up.
* Hot Wheels, Galactic Tank Force and Barry O's BBQ Challenge draw with apiav: an ``Image`` in ``assets/defs/*.json``
  names its pictures under ``assets/screen``.

Both run at 30 ticks a second.
"""
from __future__ import annotations

import glob
import logging
import os
import re
import threading

from . import ap_defs, ap_screens, flipbooks

log = logging.getLogger(__name__)

TICKS = 30.0
#: ticks a picture stays up when the list doesn't say (procgame's AssetManager; apiav)
YAML_TICKS, JSON_TICKS = 2, 1

_NUMBERED = re.compile(r"%0?\d*d")
_DIGITS = re.compile(r"\d+")
#: no list on any card names more pictures than this for one animation
_MAX = 20000

_CACHE = {}
_LOCK = threading.Lock()


def _pictures(folder):
    """Every file under *folder*, as paths relative to it."""
    out = set()
    for root, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        rel = os.path.relpath(root, folder).replace(os.sep, "/")
        rel = "" if rel == "." else rel + "/"
        out.update(rel + n for n in names)
    return out


def _numbered(pattern, have):
    """The pictures *pattern* counts to, from 0 to the first one missing."""
    out = []
    try:
        while len(out) < _MAX and pattern % len(out) in have:
            out.append(pattern % len(out))
    except (TypeError, ValueError):
        return []                               # another % sign in the name
    return out


def _clean(path):
    return os.path.normpath(path).replace("\\", "/")


def _ticks(v, default):
    ok = isinstance(v, (int, float)) and not isinstance(v, bool)
    return v if ok and 0 < v < 1e6 else default


def _yaml_anims(game, rel):
    media = os.path.join(game, "assets", "dmd")
    lists = glob.glob(os.path.join(glob.escape(game), "config", "asset_list*.yaml"))
    if not lists or not os.path.isdir(media):
        return
    have = _pictures(media)
    # "asset_list copy.yaml" (Houdini) is a leftover: the real lists speak first
    for path in sorted(lists, key=lambda p: (" " in os.path.basename(p), p)):
        try:
            root = ap_screens.YamlDoc(path).root
        except Exception as exc:                # noqa: BLE001 - one odd list must not hide the rest
            log.info("animations in %s not read: %s", path, exc)
            continue
        node = root.node("Animations") if isinstance(root, ap_screens.Map) else None
        for item in node.items if isinstance(node, ap_screens.Seq) else ():
            if not isinstance(item, ap_screens.Map):
                continue
            got = {k: v[1].value for k, v in item.entries.items() if isinstance(v[1], ap_screens.Scalar)}
            name = got.get("file")
            if not isinstance(name, str) or not _NUMBERED.search(name):
                continue
            t = _ticks(got.get("frame_time"), YAML_TICKS)
            yield flipbooks.Anim(rel(path), str(got.get("key") or os.path.basename(os.path.dirname(name))), TICKS,
                                 got.get("repeatAnim") is True,
                                 [(rel(os.path.join(media, p)), t) for p in _numbered(_clean(name), have)])


def _json_anims(assets, game, rel):
    try:
        project = ap_defs.DefsProject(assets, game)
    except ap_defs.DefsError:
        return                                  # an older game: no assets/defs
    except Exception as exc:                    # noqa: BLE001 - as above
        log.info("animations of %s not read: %s", game, exc)
        return
    have = _pictures(project.media)
    for df in project.files:
        if df.error:
            log.info("animations in %s not read: %s", df.rel, df.error)
        for kind, obj in df.entries():
            if kind != "Image":
                continue
            got = ap_defs.plain(obj)
            names = got.get("pathnames") or got.get("pathname")
            if isinstance(names, str):
                names = _numbered(_clean(names), have) if _NUMBERED.search(names) else []
            elif isinstance(names, list) and all(isinstance(n, str) for n in names):
                # a list of different pictures to pick from is no animation: only numbered ones are
                if len({_DIGITS.sub("#", n) for n in names}) != 1:
                    continue
                names = [_clean(n) for n in names]
            else:
                continue
            order = got.get("frameSequence")
            if isinstance(order, list) and order and all(type(i) is int for i in order):
                names = [names[i] for i in order if 0 <= i < len(names)]
            t = _ticks(got.get("framesPerImage"), JSON_TICKS)
            # ids are ".sparks" inside the screen the file describes: "car_collecting sparks"
            own = got.get("id") if isinstance(got.get("id"), str) else ""
            stem = os.path.splitext(os.path.basename(df.rel))[0]
            if own.startswith("."):
                own = "" if own[1:] == stem else "%s %s" % (stem, own[1:])
            name = own.strip() or stem
            yield flipbooks.Anim(df.rel, name, TICKS,
                                 got.get("loop") is True,
                                 [(rel(os.path.join(project.media, n)), t) for n in names if n in have])


def frames_of(assets_dir):
    """``{rel: flipbooks.Frame}`` of the extracted card in *assets_dir*, cached."""
    game = ap_screens.find_game(assets_dir)
    if not game:
        return {}
    lists = glob.glob(os.path.join(glob.escape(game), "config", "asset_list*.yaml"))
    lists += glob.glob(os.path.join(glob.escape(game), "assets", "defs", "**", "*.json"), recursive=True)
    stamp = []
    for p in sorted(lists):
        try:
            stamp.append((p, os.stat(p).st_mtime_ns))
        except OSError:
            pass
    key = os.path.normcase(os.path.abspath(assets_dir))

    def rel(path):
        return os.path.relpath(path, assets_dir).replace("\\", "/")

    with _LOCK:
        got = _CACHE.get(key)
        if got and got[0] == stamp:
            return got[1]
        out = flipbooks.frames_from(list(_yaml_anims(game, rel)) + list(_json_anims(assets_dir, game, rel)))
        _CACHE[key] = (stamp, out)
    return out
