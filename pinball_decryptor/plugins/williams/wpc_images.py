"""The pictures of a WPC game as PNGs: out of the game ROM, and changed ones back into it (PAD-2782).

:mod:`.wpc_art` reads and writes the ROM; this is the files around it, for the Williams games and for Chicago Gaming's
remakes of them.  A *home* is ``(folder, rom)``: the project folder of one game's PNGs (``/``-separated) and the path
of the ROM they came from, as the game shipped it.

* One PNG a picture, one pixel a dot, in grey: ``pic0012-0013.png`` is the picture of entries 12 and 13 of the
  graphics table (four shades: 0, 85, 170, 255), ``pic0012.png`` of entry 12 alone (two: 0 and 255) and
  ``anim003/frame000.png`` a frame of animation 3.
* Write takes the PNGs that differ from the extract, fits each to its picture's size and its grey to the nearest shade.
  One that needs more room than the ROM has is named in the log and the game keeps its own.
"""

import os
import re

import numpy as np

from ...core import checksums
from ...core.longpath import ext as _lp
from . import wpc_art

_NAME = re.compile(r"(?:^|/)((?:pic\d{4}(?:-\d{4})?)|(?:anim\d{3}/frame\d{3}(?:-\d{3})?))\.png$", re.IGNORECASE)

_frames = {}


def name_of(rel):
    """The picture's name (:mod:`.wpc_art`) in the path *rel* of its PNG, or None."""
    m = _NAME.search(rel.replace("\\", "/"))
    return m.group(1).lower() if m else None


def _path(project, folder, name):
    return os.path.join(project, *(folder + "/" + name + ".png").split("/"))


def _save(path, px, shades):
    from PIL import Image
    part = path + ".part.png"
    Image.fromarray((px.astype(np.uint16) * 255 // (shades - 1)).astype(np.uint8), "L").save(_lp(part), format="PNG")
    os.replace(_lp(part), _lp(path))


def extract(raw, project, folder, progress=None, cancel=None):
    """Every picture of the ROM *raw* to ``project/folder``.  Returns ``(screens, animation frames)``.  PNGs there of
    pictures this ROM does not have (another version of the game) go."""
    art, made, frames = wpc_art.read_art(raw), set(), 0
    for n, (name, pic) in enumerate(art.pictures.items(), 1):
        if cancel:
            cancel()
        path = _path(project, folder, name)
        if os.path.dirname(path) not in made:
            made.add(os.path.dirname(path))
            os.makedirs(_lp(os.path.dirname(path)), exist_ok=True)
        _save(path, art.pixels(pic), wpc_art.shades(pic))
        frames += "/" in name
        if progress and (n % 64 == 1 or n == len(art.pictures)):
            progress(n, len(art.pictures), "Decoding pictures (%d/%d)" % (n, len(art.pictures)))
    for name, path in _files(project, folder):
        if name not in art.pictures:
            os.remove(_lp(path))
    return len(art.pictures) - frames, frames


def _files(project, folder):
    """``[(picture name, path)]`` of the PNGs in *folder*."""
    out, top = [], os.path.join(project, *folder.split("/"))
    for at, dirs, names in os.walk(_lp(top)):
        dirs.sort()
        below = os.path.relpath(at, _lp(top)).replace(os.sep, "/")
        for n in sorted(names):
            name = name_of(n if below == "." else below + "/" + n)
            if name:
                out.append((name, os.path.join(top, *(name + ".png").split("/"))))
    return out


def changed(project, folder):
    """``{picture name: path}`` of the PNGs that are not as the extract left them.  Without a checksum from the
    extract every one counts: :func:`put` passes over those that look the same."""
    baseline = checksums.read_checksums(project)
    return {name: path for name, path in _files(project, folder)
            if baseline.get(folder + "/" + name + ".png") is None
            or baseline[folder + "/" + name + ".png"] != checksums.md5_file(path)}


def load(path, pic):
    """``(shades [height, width], note)`` of the picture file *path* for *pic*.  *note* says what had to change."""
    from PIL import Image
    with Image.open(_lp(path)) as im:
        im.load()
        rgba = im.convert("RGBA")
    note = ""
    if rgba.size != (pic.width, pic.height):
        note = ", scaled from %dx%d" % rgba.size
        rgba = rgba.resize((pic.width, pic.height), Image.LANCZOS)
    flat = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
    flat.alpha_composite(rgba)
    grey = np.asarray(flat.convert("L")).astype(np.float32)
    return np.rint(grey * (wpc_art.shades(pic) - 1) / 255).astype(np.uint8), note


def put(raw, files, log):
    """The pictures *files* ``{name: path}`` into the ROM *raw*.  ``(new ROM, number written, number left out)``; the
    checksum is the caller's."""
    if not files:
        return raw, 0, 0
    art = wpc_art.read_art(raw)
    edits, notes, left_out = {}, {}, 0
    for name, path in files.items():
        pic = art.pictures.get(name)
        if pic is None:
            log("  ! %s.png: this game file has no such picture, so it is left out." % name, "warning")
            left_out += 1
            continue
        try:
            px, notes[name] = load(path, pic)
        except Exception as e:                              # noqa: BLE001 - whatever Pillow says of a bad file
            log("  ! %s.png could not be read (%s). The game keeps its own picture." % (name, e), "warning")
            left_out += 1
            continue
        if not np.array_equal(px, art.pixels(pic)):
            edits[name] = px
    if not edits:
        return raw, 0, left_out
    log("Changed pictures: %d" % len(edits), "info")
    done = wpc_art.write(art, edits)
    _check(art, done, edits)
    for name in done.written:
        log("  %s.png%s%s" % (name, notes[name], ", moved to free space" if name in done.moved else ""), "info")
    for name, over in sorted(done.over.items()):
        log("  ! %s.png does not fit: the game ROM is %d bytes short. The game keeps its own picture. Fewer dots or "
            "plainer shapes take less room." % (name, over), "warning")
    for name in done.carried:
        log("  ! %s.png is drawn over a changed picture, and there is no room to keep them apart. The change shows in "
            "it too." % name, "warning")
    log("Free space left for pictures: %.1f KB" % (done.left / 1024), "info")
    return done.raw, len(done.written), left_out + len(done.over)


def _check(art, done, edits):
    """Read the new ROM as the game does: the changed planes show what they should, the others what they did."""
    again = wpc_art.reread(art, done.raw)
    want = {n: p.shown for n, p in art.planes.items()}
    loose = {n for name in done.carried for planes in [art.pictures[name].planes] + art.pictures[name].also
             for n in planes}
    for name in done.written:
        pic = art.pictures[name]
        if isinstance(pic.planes[0], wpc_art.Bitmap):
            if not np.array_equal(again.pixels(pic), edits[name]):
                raise wpc_art.ArtError("%s.png did not read back right from the new game ROM." % name)
            continue
        for planes in [pic.planes] + pic.also:
            want.update(zip(planes, (h.tobytes() for h in wpc_art.halves(edits[name], art.order(pic)))))
    for n, shown in want.items():
        if n not in loose and again.planes[n].shown != shown:
            raise wpc_art.ArtError("Picture %d did not read back right from the new game ROM." % n)


def revert(raw, project, folder, rels):
    """Decode the originals of the PNGs *rels* again.  The ones that could be."""
    art, done = wpc_art.read_art(raw), []
    for rel in rels:
        pic = art.pictures.get(name_of(rel) or "")
        if pic is not None:
            path = _path(project, folder, pic.name)
            os.makedirs(_lp(os.path.dirname(path)), exist_ok=True)
            _save(path, art.pixels(pic), wpc_art.shades(pic))
            done.append(rel)
    return done


# -- what the Images tab asks -----------------------------------------------

def _art(rom):
    with open(_lp(rom), "rb") as f:
        return wpc_art.read_art(f.read())


def frames_of(homes):
    """``{path of a PNG in the project: core.flipbooks.Frame}`` of every animation of *homes*."""
    from ...core import flipbooks
    key = []
    for folder, rom in homes:
        try:
            st = os.stat(_lp(rom))
        except OSError:
            continue
        key.append((folder, rom, st.st_mtime_ns, st.st_size))
    key = tuple(key)
    if key not in _frames:
        anims = []
        for folder, rom, _t, _s in key:
            try:
                art = _art(rom)
            except (OSError, wpc_art.ArtError):
                continue
            anims += [flipbooks.Anim(folder + "/" + name, name, wpc_art.PACE, True,
                                     [("%s/%s.png" % (folder, n), 1) for n in names]) for name, names in art.runs]
        _frames.clear()
        _frames[key] = flipbooks.frames_from(anims)
    return _frames[key]


def shades_of(homes, name):
    """How many shades the animation called *name* has: 2 or 4."""
    for folder, rom in homes:
        try:
            art = _art(rom)
        except (OSError, wpc_art.ArtError):
            continue
        for frame in frames_of(homes).values():
            if frame.name == name and frame.rels[0].startswith(folder + "/"):
                return min(wpc_art.shades(art.pictures[name_of(r)]) for r in frame.rels)
    return 4


def room_for(homes, rels, pics, others):
    """:meth:`core.registry.Manufacturer.dot_room` for the animation frames *rels*."""
    home = next(((f, rom) for f, rom in homes if rels and rels[0].startswith(f + "/")), None)
    if home is None:
        return None
    try:
        art = _art(home[1])
    except (OSError, wpc_art.ArtError):
        return None
    edits = {}
    for rel, path in (others or {}).items():
        pic = art.pictures.get(name_of(rel) or "")
        if pic is not None and rel not in rels and rel.startswith(home[0] + "/"):
            try:
                edits[pic.name] = load(path, pic)[0]
            except Exception:                               # noqa: BLE001 - Write says it of a file it can't read
                continue
    mine = set()
    for rel, px in zip(rels, pics):
        pic = art.pictures.get(name_of(rel) or "")
        if pic is not None and px.shape == (pic.height, pic.width):
            edits[pic.name] = np.minimum(px, wpc_art.shades(pic) - 1).astype(np.uint8)
            mine.add(pic.name)
    got = wpc_art.write(art, edits)
    return {"exact": len(pics) - len(mine & set(got.over)), "away": len(mine & set(got.moved)), "left": got.left}
