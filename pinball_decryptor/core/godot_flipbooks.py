"""The animations of a Godot 4 game, from its unpacked pack (PAD-2499).

Barrels of Fun's games and Spooky's Looney Tunes are made with Godot 4.  An animation there is a SpriteFrames
resource, on its own or inside a scene, whose frames are single pictures.  Every Extract leaves the raw pack in the
project folder, so this needs no "Godot project" (that box only adds a readable copy).

In the pack a scene or resource is stored as ``.godot/exported/<n>/export-<md5>-<name>.res|.scn``, with
``<its own path>.remap`` pointing there.  An imported picture is ``.godot/imported/<name>-<md5>.ctex``, where md5 is
of its ``res://`` path (Godot's own rule), so a picture's file is known without opening its ``.import``.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import threading

from . import flipbooks, godot_res

log = logging.getLogger(__name__)

_KINDS = (".res", ".scn", ".tres", ".tscn")
_REMAP = re.compile(r'^path="res://([^"]+)"', re.M)
_PICTURES = (".png", ".webp")
#: a resource bigger than this is no list of frames (the largest seen, a whole scene, is 2 MB)
_MAX_BYTES = 64 << 20

_CACHE = {}
_LOCK = threading.Lock()


def _stamp(*dirs):
    out = []
    for d in dirs:
        try:
            out.append(os.stat(d).st_mtime_ns)
        except OSError:
            out.append(None)
    return tuple(out)


def _files(pack):
    """``{file: its own path in the game}`` of every scene and resource under *pack*."""
    files, remaps = {}, {}
    for root, dirs, names in os.walk(pack):
        rel = os.path.relpath(root, pack).replace(os.sep, "/")
        rel = "" if rel == "." else rel + "/"
        dirs[:] = sorted(d for d in dirs if d != "_EDITABLE ASSETS" and rel + d != ".godot/imported")
        for n in names:
            low = n.lower()
            if low.endswith(_KINDS):
                files[rel + n] = rel + n
            elif low.endswith(".remap") and low[:-6].endswith(_KINDS):
                try:
                    with open(os.path.join(root, n), encoding="utf-8", errors="replace") as f:
                        m = _REMAP.search(f.read(4096))
                except OSError:
                    continue
                if m:
                    remaps[m.group(1)] = rel + n[:-6]
    return {f: remaps.get(f, own) for f, own in files.items()}


def _label(own, a, plain):
    """What to call animation *a* of the resource *own*: the node that shows it, or the file's name (its folder's
    for a file called main), and the animation's own name where it says something."""
    base = os.path.splitext(os.path.basename(own))[0]
    if base in ("main", "scene") and "/" in own:
        base = own.split("/")[-2]
    if a.node and a.node.lower() != base.lower() and not re.match(r"^(AnimatedSprite2D|Sprite)\d*$", a.node):
        base += " " + a.node
    return base if plain or a.name in ("", "default") else "%s %s" % (base, a.name)


def imported_name(res_path):
    """``res://a/b.png`` -> ``b.png-<md5>``: how Godot names what it imported from it."""
    return "%s-%s" % (res_path.rsplit("/", 1)[-1], hashlib.md5(res_path.encode("utf-8")).hexdigest())


def read_animations(pack, picture_of):
    """``[flipbooks.Anim, ...]`` of the unpacked game *pack*.  *picture_of*: ``f("res://...")`` -> the project
    file that holds that picture, or None."""
    out = []
    for path, own in sorted(_files(pack).items(), key=lambda kv: kv[1]):
        full = os.path.join(pack, *path.split("/"))
        try:
            if os.path.getsize(full) > _MAX_BYTES:
                continue
            with open(full, "rb") as f:
                data = f.read()
            if data[:4] != b"RSRC":
                continue
            anims = godot_res.animations(data)
        except (OSError, godot_res.ResError) as exc:
            log.info("animations of %s not read: %s", own, exc)
            continue
        for a in anims:
            steps = [(picture_of(p), t) for p, t in a.frames]
            steps = [(r, t) for r, t in steps if r]
            out.append(flipbooks.Anim(own, _label(own, a, len(anims) == 1), a.speed, a.loop, steps))
    return out


def frames_of(assets_dir, pack_rel, pictures_rel, name_of):
    """``{rel: flipbooks.Frame}`` of the Godot game in the project *assets_dir*, cached.

    *pack_rel*: the folder of its raw pack; *pictures_rel*: the folder of its decoded pictures; *name_of*:
    ``f("b.png-<md5>")`` -> that picture's file name there, without the extension."""
    pack, pics = (os.path.join(assets_dir, *r.split("/")) for r in (pack_rel, pictures_rel))
    stamp = _stamp(pack, os.path.join(pack, ".godot", "exported"), pics)
    if stamp[0] is None or stamp[2] is None:
        return {}
    key = os.path.normcase(os.path.abspath(pack))
    with _LOCK:
        got = _CACHE.get(key)
        if got and got[0] == stamp:
            return got[1]
        have = set(os.listdir(pics))

        def picture_of(res_path):
            stem = name_of(imported_name(res_path))
            for ext in _PICTURES:
                if stem + ext in have:
                    return "%s/%s%s" % (pictures_rel, stem, ext)
            return None

        out = flipbooks.frames_from(read_animations(pack, picture_of))
        _CACHE[key] = (stamp, out)
    return out
