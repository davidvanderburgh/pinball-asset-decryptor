"""PAD-2136: the owner's photos, clips and text cards in the attract mode of every maker's games but Stern's.

Stern's attract items (:mod:`...plugins.stern.attract_items`) sit between the game's own attract screens, read off its
program. These makers' runtimes see no such screens: they put a round of the owner's items up, full screen, every
``attract_every`` seconds while the game is in attract. The items are title.cfg lines of the title's mode folder
(the folder the Modes tab works in), and their pictures and clips are files of that folder, so the card's build
carries them as it carries a mode's own pictures:

    attract_item = <picture or clip of the folder> [seconds]
    attract_item = text [seconds] <line>|<line>
    ... sound=<file>                 after the seconds: the sound heard with it (PAD-2836, JJP)
    attract_every = <seconds between rounds>
    attract_champions = off          (the modes' challenge score tables stay out of attract)

The grammar and the limits are the checker's (tools/jjp_emu/mkjjpmodes.py parse_attract_item); every runtime reads
the same lines (tools/jjp_emu/MODES.md "Your photos, clips and text cards in attract").
"""

import os
import re
import shutil
import subprocess
import tempfile

from ...core.film_modes import ENCODE as _FFMPEG      # what a clip is made into when the title can't play it

#: the file name a picked file gets in the folder: the runtimes read a name up to the first space
_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def maker(mfr):
    """The custom modes module of *mfr*'s maker when its games show attract items, or None."""
    caps = getattr(mfr, "capabilities", None)
    if caps is None:
        return None
    if getattr(caps, "jjp_modes", False):
        from . import custom_modes as CM
        return CM
    if getattr(caps, "spooky_modes", False):
        from ..spooky import custom_modes as CM
        return CM
    if getattr(caps, "pb_modes", False):
        from ..pb import custom_modes as CM
        return CM
    for key in ("bof", "ap", "dp"):                     # PAD-2358
        if getattr(caps, key + "_modes", False):
            from .. import mode_extras
            return mode_extras.module(key)
    return None


def is_jjp(CM):
    return CM.__name__.endswith(".jjp.custom_modes")


def grammar(CM):
    """tools/jjp_emu/mkjjpmodes.py: the grammar every maker's checker shares."""
    if is_jjp(CM):
        return CM.mk()
    from . import custom_modes as JCM
    return JCM.mk()


def _checker(CM):
    """The checker the title's folder is checked by: mkjjpmodes (JJP) or mkspkmodes (Spooky, Pinball Brothers)."""
    if is_jjp(CM):
        return CM.mk()
    return CM.ms() if hasattr(CM, "ms") else CM.mk()


def exts(CM, label):
    """{picture_file, video_file: endings} the title's runtime shows."""
    ck = _checker(CM)
    if hasattr(ck, "attract_exts"):
        got = ck.attract_exts(CM.load_port(label) or {})
        return {k: tuple(v) for k, v in got.items()}
    m = grammar(CM).MEDIA_EXTS
    return {k: tuple(m[k]) for k in ("picture_file", "video_file") + (("sound_file",) if has_sounds(CM) else ())}


def why_not(CM, label):
    """Why this title's runtime cannot show attract items (the checker's words), or ""."""
    ck = _checker(CM)
    if not hasattr(ck, "keys_not_here"):
        return ""
    port = CM.load_port(label) or {}
    if port.get("engine") == "padrules":    # Alice's Adventures in Wonderland, on Dutch Pinball's page (PAD-2516)
        # parity: the game program draws its own attract mode, and the rules beside it only have a small message box
        return "%s draws its attract mode by itself, so your pictures and cards can't go in it." % port["title"]
    if "attract_item" not in ck.keys_not_here(port):
        return ""
    return ck._not_here("attract_item", port, "x") or "This game's runtime cannot show attract items."


def has_sounds(CM):
    """PAD-2836: the maker's runtime plays a sound with an attract item."""
    return is_jjp(CM)       # parity: PAD-2836 the other makers' runtimes play a round of silent items


def has_champions(CM, label):
    """The title's runtime keeps score tables of the modes' challenge games (PAD-2367), so they can stay out of attract."""
    ck = _checker(CM)
    return not hasattr(ck, "keys_not_here") or "attract_champions" not in ck.keys_not_here(CM.load_port(label) or {})


def limits(CM):
    mj = grammar(CM)
    return {"max": mj.ATTRACT_MAX_ITEMS, "lines": mj.ATTRACT_TEXT_LINES, "chars": mj.ATTRACT_LINE_CHARS,
            "seconds_max": mj.ATTRACT_MAX_SECONDS, "every_min": mj.ATTRACT_EVERY[0], "every_max": mj.ATTRACT_EVERY[1],
            "every": mj.ATTRACT_EVERY[2], "picture_seconds": mj.ATTRACT_PICTURE_SECONDS}


def read(CM, label):
    """The title's items, as the page shows them: ``{items: [{kind, file, seconds, text, line, problem, missing,
    sound, sound_file, sound_label, sound_missing}], every, champions}``. ``sound``: "" silent, "own" a clip's own
    track (:func:`own_name`), else the file."""
    mj = grammar(CM)
    t = CM.read_title(label)
    d = CM.title_dir(label)
    ex = exts(CM, label)
    items = []
    for line in (t.get("attract_item") or "").splitlines():
        line = line.strip()
        if not line:
            continue
        problem, it = mj.parse_attract_item(line, ex)
        if it is None:                       # kept as written, said
            word = line.split(" ", 1)[0]
            it = {"kind": "text" if word.lower() == "text" else "picture", "file": "" if word.lower() == "text" else word,
                  "seconds": 0, "lines": [], "sound": ""}
        snd = it["sound"]
        items.append({"kind": it["kind"], "file": it["file"], "seconds": it["seconds"],
                      "text": "\n".join(it["lines"]), "line": line, "problem": problem or "",
                      "missing": bool(it["file"]) and not os.path.isfile(os.path.join(d, it["file"])),
                      "sound": "own" if snd and it["kind"] == "clip" and _stem(snd) == own_name(it["file"]) else snd,
                      "sound_file": snd, "sound_label": re.sub(r"(_attract)?\.\w+$", "", snd),
                      "sound_missing": bool(snd) and not os.path.isfile(os.path.join(d, snd))})
    try:
        every = int((t.get("attract_every") or "").strip() or mj.ATTRACT_EVERY[2])
    except ValueError:
        every = mj.ATTRACT_EVERY[2]
    return {"items": items, "every": every,
            "champions": (t.get("attract_champions") or "on").strip().lower() not in ("off", "no")}


def item_line(it):
    """An item -> its title.cfg value."""
    secs = int(it.get("seconds") or 0)
    snd = " sound=" + it["sound_file"] if it.get("sound_file") else ""
    if it["kind"] == "text":
        lines = [x.strip().replace("|", "/") for x in (it.get("text") or "").splitlines() if x.strip()] or ["?"]
        return "text %d%s %s" % (secs or 6, snd, "|".join(lines))
    if it["kind"] == "picture":
        return ("%s %d" % (it["file"], secs) if secs and secs != 6 else it["file"]) + snd
    return ("%s %d" % (it["file"], secs) if secs else it["file"]) + snd


def write(CM, label, items, every=None, champions=None):
    """Save the items (in order), the time between rounds and the champions switch into title.cfg."""
    mj = grammar(CM)
    t = CM.read_title(label)
    t["attract_item"] = "\n".join(it["line"] if it.get("problem") else item_line(it) for it in items)
    if every is not None:
        every = max(mj.ATTRACT_EVERY[0], min(mj.ATTRACT_EVERY[1], int(every)))
        t["attract_every"] = "" if every == mj.ATTRACT_EVERY[2] else str(every)
    if champions is not None:
        t["attract_champions"] = "" if champions or not has_champions(CM, label) else "off"
    for k in ("attract_item", "attract_every", "attract_champions"):
        if not t.get(k):
            t.pop(k, None)
    CM.write_title(label, t)


# ---- PAD-2836: the sound of an item --------------------------------------------------------------------------------

def _stem(name):
    return os.path.splitext(name)[0]


def own_name(clip):
    """The file of the mode folder a clip's own track is kept in, without its ending: team.mp4 -> team_mp4_own."""
    return clip.replace(".", "_")[:140] + "_own"


def own_seconds(CM, items, clip):
    """How much of *clip*'s track is cut: the longest any of the *items* shows it."""
    top = limits(CM)["seconds_max"]
    return max([int(x.get("seconds") or 0) or top for x in items if x["file"] == clip] or [top])


def make_sound(CM, label, src, stem, seconds, ffmpeg=None):
    """The sound of *src* (a sound or a video, its first *seconds*) into the title's mode folder as *stem*.ogg, or
    .flac where this PC's ffmpeg writes no Ogg Vorbis -> (file name, None) or (None, why). Slow: off the UI loop."""
    from ...core import audio
    ffmpeg = ffmpeg or audio.find_ffmpeg()
    if not ffmpeg:
        return None, "Taking the sound out of %s needs ffmpeg, and none was found." % os.path.basename(src)
    ext, codec = ("ogg", ["-c:a", "libvorbis", "-q:a", "6"]) if audio._writes_ogg(ffmpeg) else (
        "flac", ["-c:a", "flac", "-sample_fmt", "s16"])
    d = CM.title_dir(label)
    name = "%s.%s" % (stem, ext)
    fd, part = tempfile.mkstemp(prefix=".attract-", suffix="." + ext, dir=d)
    os.close(fd)
    try:
        r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-map", "0:a:0", "-vn",
                            "-map_metadata", "-1", "-t", str(int(seconds)), "-ac", "2", "-ar", "44100"] + codec + [part],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                           errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0 or not os.path.getsize(part):
            said = (r.stderr or "").strip()
            if "matches no streams" in said:
                return None, "%s has no sound in it." % os.path.basename(src)
            return None, "Could not take the sound out of %s: %s" % (os.path.basename(src), said[-200:])
        os.replace(part, os.path.join(d, name))
    except OSError as e:
        return None, "Could not make the sound of %s: %s" % (os.path.basename(src), e)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return name, None


def make_own(CM, label, clip, seconds, ffmpeg=None):
    """The first *seconds* of a clip's own track, beside it in the mode folder -> (file name, None) or (None, why)."""
    return make_sound(CM, label, os.path.join(CM.title_dir(label), clip), own_name(clip), seconds, ffmpeg)


def make_picked(CM, label, path, ffmpeg=None):
    """A picked sound (or a video's) for an item -> (file name, None) or (None, why)."""
    d = CM.title_dir(label)
    base = (_SAFE.sub("_", _stem(os.path.basename(path))).strip("._") or "sound")[:60] + "_attract"
    stem, n = base, 2
    while any(os.path.exists(os.path.join(d, stem + e)) for e in (".ogg", ".flac")):
        stem, n = "%s_%d_attract" % (base[:-8], n), n + 1
    return make_sound(CM, label, path, stem, limits(CM)["seconds_max"], ffmpeg)


def drop_sound(CM, label, name):
    """Delete a sound :func:`make_sound` made once nothing in the mode folder names it, so it is not sent along."""
    if not name or not re.search(r"_(own|attract)\.(ogg|flac)$", name):
        return
    d = CM.title_dir(label)
    for n in os.listdir(d):
        if n.lower().endswith((".cfg", ".mode", ".stock", ".json", ".c", ".txt")):
            try:
                with open(os.path.join(d, n), encoding="utf-8", errors="replace") as f:
                    if name in f.read():
                        return
            except OSError:
                return
    try:
        os.remove(os.path.join(d, name))
    except OSError:
        pass


def _free_name(d, stem, ext):
    stem = (_SAFE.sub("_", stem).strip("._") or "item")[:60]
    name = "%s.%s" % (stem, ext)
    n = 2
    while os.path.exists(os.path.join(d, name)):
        name = "%s_%d.%s" % (stem, n, ext)
        n += 1
    return name


def kind_of(path, ex=None):
    """``picture`` / ``clip`` for a picked file by its ending, or None."""
    e = path.rsplit(".", 1)[-1].lower() if "." in os.path.basename(path) else ""
    if e in ("png", "jpg", "jpeg", "bmp", "gif", "webp", "tif", "tiff", "tga") or (ex and e in ex["picture_file"]):
        return "picture"
    if e in ("mp4", "mov", "m4v", "mkv", "avi", "webm", "wmv", "mpg", "mpeg", "ogv") or (ex and e in ex["video_file"]):
        return "clip"
    return None


def bring_in(CM, label, path, ffmpeg=None):
    """Copy a picked picture or clip into the title's mode folder, made into a format the title plays when it is not
    one -> (item, None) or (None, why)."""
    ex = exts(CM, label)
    kind = kind_of(path, ex)
    if kind is None:
        return None, "%s is not a picture or a clip" % os.path.basename(path)
    d = CM.title_dir(label)
    stem, e = os.path.splitext(os.path.basename(path))
    e = e.lstrip(".").lower()
    ok = ex["picture_file"] if kind == "picture" else ex["video_file"]
    if not ok:
        return None, "This game cannot show %ss of yours." % kind
    if e in ok:
        name = _free_name(d, stem, e)
        shutil.copyfile(path, os.path.join(d, name))
    elif kind == "picture":
        from PIL import Image
        name = _free_name(d, stem, "png" if "png" in ok else ok[0])
        with Image.open(path) as im:
            im = im.convert("RGBA" if name.endswith(".png") else "RGB")
            im.save(os.path.join(d, name))
    elif "cdmd" in ok:                                  # Dutch Pinball's own format (PAD-2358)
        from ..dp import cdmd
        name = _free_name(d, stem, "cdmd")
        out = os.path.join(d, name)
        why = cdmd.attract_clip(path, out)
        if why:
            if os.path.exists(out):
                os.remove(out)
            return None, "Could not use %s: %s." % (os.path.basename(path), why.rstrip("."))
    else:
        target = next((x for x in ok if x in _FFMPEG), None)
        if target is None:
            return None, "This game cannot show %s" % os.path.basename(path)
        if ffmpeg is None:
            from ...core import audio
            ffmpeg = audio.find_ffmpeg()
        if not ffmpeg:
            return None, "Making %s into a %s clip needs ffmpeg, and none was found." % (os.path.basename(path), target)
        from ...core.video import theora_args
        name = _free_name(d, stem, target)
        out = os.path.join(d, name)
        # PAD-2836: a clip that can be heard keeps its track; silent where this ffmpeg has no encoder for it
        ways = [_FFMPEG[target]]
        if has_sounds(CM):
            ways.insert(0, [a for a in _FFMPEG[target] if a != "-an"])
        for args in ways:
            r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", path] + args
                               + theora_args(ffmpeg, _FFMPEG[target]) + [out],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode == 0:
                break
        if r.returncode != 0 or not os.path.isfile(out):
            if os.path.exists(out):
                os.remove(out)
            return None, "Could not make %s into a %s clip: %s" % (os.path.basename(path), target,
                                                                   (r.stderr or "").strip()[-200:])
    secs = limits(CM)["picture_seconds"] if kind == "picture" else 0
    return {"kind": kind, "file": name, "seconds": secs, "text": ""}, None
