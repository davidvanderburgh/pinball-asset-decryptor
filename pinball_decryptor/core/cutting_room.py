"""PAD-2667 Cutting room: parts of films, recorded clips and pictures put after each other as one clip.

A *recipe* is ``{"v": 1, "parts": [part, ...]}``, and a part::

    {"id", "source", "kind": "clip" | "picture", "start", "end",     seconds of the source; a picture starts at 0
     "box": (x, y, width, height) as fractions, or None for the whole picture,
     "sound": bool, "join": "cut" | "fade", "fade": seconds,         how this part follows the one before it
     "words": {"text", "place", "size", "color"}}

A fade lies over the end of one part and the start of the next, so it makes the clip shorter by its own length.  Every
length is a whole number of the slot's frames: :func:`lengths` is all there is to that, and
``webui/static/js/core/cutroom.js`` is the same in the page.

The clip is made in one go from the sources (:func:`render`), for the window's preview and for the slot alike.  It is
saved in the project's "Cutting room" folder; an index there keeps the recipe of every clip, and of the work not used yet
for each slot, so that it can be opened and changed again.
"""

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
from types import SimpleNamespace

from . import clip_cut, film_draft, film_picture, still_clip, video
from .atomic_file import write_json_atomic
from .checksums import CUTTING_ROOM_DIR

INDEX = ".rooms.json"
MOST = 20                       # parts in one clip
SHORTEST = clip_cut.SHORTEST    # seconds of a part
LONGEST_PICTURE = 600.0
FADES = (0.1, 5.0)              # seconds, the shortest and the longest
FADE = 0.5
PLACES = ("top", "middle", "bottom")
SIZES = {"small": 0.075, "medium": 0.12, "large": 0.19}     # the letters' size, of the picture's height
_LEAST = {"small": 10, "medium": 14, "large": 20}           # and in pixels, for a dot matrix
LETTERS = 80
PREVIEW = (640, 480)            # pixels the preview fits in
SCENE_OF = 120.0                # seconds: a longer clip is shown a stretch at a time
AROUND = 30.0                   # seconds shown on either side of a part of one
RATE = 48000

RoomError = clip_cut.CutError
offered = clip_cut.offered


# ------------------------------------------------------------------ the sources
_known = {}
_lock = threading.Lock()


def _stamp(path):
    st = os.stat(path)
    return "%d-%d" % (st.st_size, st.st_mtime_ns)


def _matrix(path, high):
    """The matrix the colors of the clip *path* are stored with, by its own word or by what players take it for."""
    r = subprocess.run([clip_cut._ffmpeg(), "-hide_banner", "-nostdin", "-i", path], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60, creationflags=video._CREATE_FLAGS)
    line = next((ln for ln in r.stderr.decode("utf-8", "replace").splitlines() if "Video:" in ln), "")
    said = re.search(r"yuv\w*\(([^)]*)\)", line)
    for word in (said.group(1).split(",") if said else ()):
        word = word.strip().split("/")[0]
        if word in ("bt709", "bt2020nc", "bt2020c"):
            return word[:6]
        if word in ("smpte170m", "bt470bg", "fcc"):
            return "smpte170m"
    return "bt709" if high >= 720 else "smpte170m"


def read(path):
    """What there is to know of the film, clip or picture *path*: ``{"kind", "w", "h", "seconds", "sound", "alpha", "hdr",
    "matrix", "ver"}``, or a :class:`RoomError`.  A picture has no seconds of its own: 0."""
    path = os.path.abspath(path)
    try:
        ver = _stamp(path)
    except OSError:
        raise RoomError("%s is not there any more." % os.path.basename(path)) from None
    with _lock:
        got = _known.get(path)
    if got and got["ver"] == ver:
        return dict(got)
    if still_clip.is_picture(path):
        try:
            im = still_clip.read(path)
        except still_clip.StillError as e:
            raise RoomError(str(e)) from e
        got = {"kind": "picture", "w": im.size[0], "h": im.size[1], "seconds": 0.0, "sound": False,
               "alpha": im.getchannel("A").getextrema()[0] < 255, "hdr": "", "matrix": "", "ver": ver}
    else:
        size = clip_cut.read(path)
        info = video.detect_video_info(path)
        clear = bool(info is not None and info.has_alpha)
        hdr = "" if clear else film_picture.hdr_kind(path)
        got = {"kind": "clip", **size, "sound": bool(info is not None and info.has_audio), "alpha": clear,
               "hdr": hdr if hdr and film_picture.can_convert() else "",
               "matrix": _matrix(path, info.height if info is not None else size["h"]), "ver": ver}
    with _lock:
        _known[path] = got
    return dict(got)


# ------------------------------------------------------------------ the recipe
def _number(value, otherwise):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return otherwise
    return value if math.isfinite(value) else otherwise


def clean(recipe, slot, facts):
    """*recipe*, as the page or the index has it, made whole for the size *slot*: every key there and every value one that
    works.  *facts(source)* is what :func:`read` says of a source, or None for one that is not there now: such a part is
    left as it is."""
    out, used = [], set()
    parts = recipe.get("parts") if isinstance(recipe, dict) else None
    for part in parts if isinstance(parts, (list, tuple)) else ():
        if not isinstance(part, dict) or not isinstance(part.get("source"), str) or not part["source"] or len(out) >= MOST:
            continue
        ident = part.get("id") if isinstance(part.get("id"), int) and part["id"] > 0 and part["id"] not in used else (
            max([p["id"] for p in out] + [_number(p.get("id"), 0) for p in parts if isinstance(p, dict)] + [0]) + 1)
        used.add(int(ident))
        about = facts(part["source"])
        kind = about["kind"] if about else "picture" if part.get("kind") == "picture" else "clip"
        start, end = max(0.0, _number(part.get("start"), 0.0)), _number(part.get("end"), 0.0)
        if kind == "picture":
            start, end = 0.0, min(LONGEST_PICTURE, max(SHORTEST, end - start))
        else:
            most = about["seconds"] if about else math.inf
            start = max(0.0, min(start, most - SHORTEST))
            end = min(most, max(end, start + SHORTEST))
        box = part.get("box")
        if box is not None:
            try:
                box = [float(v) for v in box]
                good = len(box) == 4 and all(map(math.isfinite, box)) and 0 < box[2] <= 1.0001 and 0 < box[3] <= 1.0001
            except (TypeError, ValueError):
                good = False
            if good:
                w, h = min(1.0, box[2]), min(1.0, box[3])
                box = [max(0.0, min(box[0], 1 - w)), max(0.0, min(box[1], 1 - h)), w, h]
            if about and not (good and clip_cut.fits(box, (about["w"], about["h"]), slot)):
                box = list(clip_cut.largest_box((about["w"], about["h"]), slot))
            elif not good:
                box = [0.0, 0.0, 1.0, 1.0]
        words = part.get("words") if isinstance(part.get("words"), dict) else {}
        color = words.get("color")
        out.append({
            "id": int(ident), "source": part["source"], "kind": kind, "start": round(start, 4), "end": round(end, 4), "box": box,
            "sound": bool(part.get("sound", True)), "join": "fade" if part.get("join") == "fade" else "cut",
            "fade": round(max(FADES[0], min(FADES[1], _number(part.get("fade"), FADE))), 3),
            "words": {"text": " ".join(str(words.get("text") or "").split())[:LETTERS],
                      "place": words.get("place") if words.get("place") in PLACES else "bottom",
                      "size": words.get("size") if words.get("size") in SIZES else "medium",
                      "color": color.lower() if isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color) else "#ffffff"}})
    return {"v": 1, "parts": out}


def lengths(parts, rate):
    """``(frames of each part, frames of the fade into each part, frames in all)`` at *rate* frames a second.  Two fades
    never meet inside a part: the second is made shorter, down to a cut."""
    whole = lambda seconds: int(math.floor(seconds * float(rate) + 0.5))        # noqa: E731 - as the page's Math.round
    long = [max(1, whole(p["end"] - p["start"])) for p in parts]
    fades = [0] * len(parts)
    for i in range(1, len(parts)):
        if parts[i]["join"] == "fade":
            fades[i] = max(0, min(whole(parts[i]["fade"]), long[i - 1] - 1 - fades[i - 1], long[i] - 1))
    return long, fades, sum(long) - sum(fades)


def new_parts(sources, facts, slot, room, first_id=1):
    """A part for each of *sources* as it is when it is just added: as large as its slot allows, and together as long as
    the *room* (seconds) that is left."""
    each = room / len(sources) if room / max(1, len(sources)) >= 0.5 else 3.0
    out = []
    for i, source in enumerate(sources):
        about = facts[source]
        long = each if about["kind"] == "picture" else min(each, about["seconds"])
        out.append({"id": first_id + i, "source": source, "start": 0.0, "end": long,
                    "box": list(clip_cut.largest_box((about["w"], about["h"]), slot))})
    return out


# ------------------------------------------------------------------ the words
def title(words, size):
    """The line of *words* on a clear picture of *size*, or None when there is none.  Words too long for the picture are
    made smaller."""
    from PIL import Image, ImageDraw

    from . import video_paint
    text = words["text"]
    if not text:
        return None
    w, h = size
    px = max(round(h * SIZES[words["size"]]), min(_LEAST[words["size"]], round(h * 0.65)))
    room = w * 0.94
    while True:
        font = video_paint.font(px, text)
        edge = max(1, round(px * 0.07))
        left, top, right, bottom = font.getbbox(text, stroke_width=edge)
        if right - left <= room or px <= 5:
            break
        px = max(5, min(px - 1, int(px * room / (right - left))))
    rgb = tuple(int(words["color"][i:i + 2], 16) for i in (1, 3, 5))
    dark = rgb[0] * .3 + rgb[1] * .59 + rgb[2] * .11 < 70
    ascent, descent = font.getmetrics()                      # not the letters' own height: "ace" and "Ape" sit on one line
    line, gap = ascent + descent, h * 0.05
    y = {"top": gap, "middle": (h - line) / 2, "bottom": h - gap - line}[words["place"]]
    im = Image.new("RGBA", size, (*rgb, 0))
    ImageDraw.Draw(im).text((round((w - (right - left)) / 2 - left), round(y)), text, font=font, fill=(*rgb, 255),
                            stroke_width=edge, stroke_fill=(255, 255, 255, 255) if dark else (0, 0, 0, 255))
    return im


# ------------------------------------------------------------------ the clip
def small_size(size):
    """*size* made to fit the preview."""
    k = min(1.0, PREVIEW[0] / size[0], PREVIEW[1] / size[1])
    return tuple(max(2, round(n * k / 2) * 2) for n in size)


def _shape(parts, facts, slot, fps):
    first = facts[parts[0]["source"]]
    w, h, rate, _n = still_clip.shape(slot, fps, 1, (first["w"], first["h"]))
    return (w, h), rate


def _part_chain(part, about, size, rate, n, matrix, clear, quick):
    """The filters that make *n* frames of *size* of one source."""
    w, h = size
    pixels = "yuva444p" if clear else "yuv444p"
    has_alpha = about["alpha"]
    chain = []
    if about["kind"] == "clip":
        chain += ["setpts=PTS-STARTPTS", clip_cut._SQUARE.replace("lanczos", "bilinear") if quick else clip_cut._SQUARE]
        # every pixel with its own color, so that the box can start on any of them
        chain.append("format=%s" % ("yuva444p" if has_alpha else "yuv444p10le" if about["hdr"] else "yuv444p"))
    came = "in_color_matrix=%s:" % about["matrix"] if about["kind"] == "clip" and not about["hdr"] else ""
    to = "flags=%s:%sout_color_matrix=%s:out_range=tv" % ("fast_bilinear" if quick else "lanczos+accurate_rnd", came, matrix)
    if part["box"] is None:
        chain += film_picture.to_sdr(about["hdr"], "yuv444p")
        chain += ["scale=%d:%d:force_original_aspect_ratio=decrease:%s" % (w, h, to), "format=%s" % (
            "yuva444p" if clear or has_alpha else "yuv444p"), "pad=%d:%d:-1:-1:color=black@%d" % (w, h, 0 if clear else 1)]
    else:
        x, y, bw, bh = clip_cut._pixels(part["box"], (about["w"], about["h"]))
        chain.append("crop=%d:%d:%d:%d" % (bw, bh, x, y))
        chain += film_picture.to_sdr(about["hdr"], "yuv444p")
        chain.append("scale=%d:%d:%s" % (w, h, to))
    if has_alpha and not clear:
        chain += ["format=yuva444p", "premultiply=inplace=1"]        # on black, and not what lies under the clear parts
    r = "%d/%d" % (rate.numerator, rate.denominator)
    return chain + ["format=%s" % pixels, "setsar=1", "fps=%s:start_time=0" % r,
                    "settb=%d/%d" % (rate.denominator, rate.numerator), "tpad=stop_mode=clone:stop=%d" % n,
                    "trim=end_frame=%d" % n, "setpts=N"]


def _graph(parts, facts, size, rate, clear, folder, quick):
    """``(inputs, filter graph, whether there is sound, frames)`` of the ffmpeg run that makes *parts* one clip.  The
    pictures and titles it reads are drawn in *folder*."""
    long, fades, total = lengths(parts, rate)
    matrix = "bt709" if size[1] >= 720 else "smpte170m"      # what a player takes a clip of this size for
    r, tb = "%d/%d" % (rate.numerator, rate.denominator), "%d/%d" % (rate.denominator, rate.numerator)
    loud = any(p["sound"] and facts[p["source"]]["sound"] for p in parts)
    fading = clear and any(fades)
    inputs, graph, count = [], [], 0

    def _input(*args):
        nonlocal count
        inputs.extend(args)
        count += 1
        return count - 1

    def _drawn(im, name, n):
        path = os.path.join(folder, name)
        im.save(path, compress_level=1)
        return _input("-loop", "1", "-framerate", r, "-t", "%.6f" % float((n + 1) / rate), "-i", path)
    for i, (part, n) in enumerate(zip(parts, long)):
        about, source = facts[part["source"]], os.path.abspath(part["source"])
        seconds = float(n / rate)
        if about["kind"] == "picture":
            at = _drawn(still_clip.read(source), "p%d.png" % i, n)
        else:
            reader = video.alpha_reader_args(video.detect_video_info(source)) if about["alpha"] else []
            at = _input(*reader, *(["-skip_loop_filter", "noref"] if quick else []), "-ss", "%.6f" % part["start"],
                        "-t", "%.6f" % (seconds + 0.2), "-i", source)
        chain = _part_chain(part, about, size, rate, n, matrix, clear, quick)
        words = title(part["words"], size)
        pre = ",premultiply=inplace=1" if fading else ""
        if words is None:
            graph.append("[%d:V:0]%s%s[v%d]" % (at, ",".join(chain), pre, i))
        else:
            over = _drawn(words, "t%d.png" % i, n)
            graph += ["[%d:V:0]%s[b%d]" % (at, ",".join(chain), i),
                      "[%d:v]scale=out_color_matrix=%s:out_range=tv,format=yuva444p,settb=%s,setpts=N[t%d]" % (over, matrix, tb, i),
                      "[b%d][t%d]overlay=format=yuv444:shortest=1,format=%s,trim=end_frame=%d,settb=%s,setpts=N%s[v%d]" % (
                          i, i, "yuva444p" if clear else "yuv444p", n, tb, pre, i)]
        if loud:
            much = "atrim=end_sample=%d,asetpts=N/SR/TB[a%d]" % (round(seconds * RATE), i)
            form = "aformat=sample_fmts=fltp:sample_rates=%d:channel_layouts=stereo" % RATE
            if part["sound"] and about["sound"]:
                graph.append("[%d:a:0]aresample=%d:async=1:first_pts=0,%s,apad,%s" % (at, RATE, form, much))
            else:
                graph.append("anullsrc=r=%d:cl=stereo,%s,%s" % (RATE, form, much))
    video_at, audio_at, gone = "v0", "a0", long[0]
    for i in range(1, len(parts)):
        if fades[i]:
            gone -= fades[i]
            graph.append("[%s][v%d]xfade=transition=fade:duration=%.6f:offset=%.6f[x%d]" % (
                video_at, i, float(fades[i] / rate), float(gone / rate), i))
        else:
            # concat gives no frame rate, which a fade after it needs
            graph.append("[%s][v%d]concat=n=2:v=1:a=0,fps=%s:start_time=0,settb=%s,setpts=N[x%d]" % (video_at, i, r, tb, i))
        if loud:
            graph.append("[%s][a%d]%s[y%d]" % (audio_at, i, "acrossfade=ns=%d:c1=qsin:c2=qsin" % round(float(fades[i] / rate) * RATE)
                                               if fades[i] else "concat=n=2:v=0:a=1", i))
        gone += long[i]
        video_at, audio_at = "x%d" % i, "y%d" % i
    last = "unpremultiply=inplace=1" if fading else "null"
    graph.append("[%s]%s[video]" % (video_at, last))
    if loud:
        graph.append("[%s]anull[audio]" % audio_at)
    return inputs, ";".join(graph), loud, total


def render(parts, facts, slot, fps, path, slot_alpha=False, small=False, cancelled=lambda: False, progress=None):
    """Make *parts* (of a :func:`clean` recipe) one clip in the file *path*: True, or None when *cancelled* said to stop.
    *facts*: :func:`read` of each source.  *slot* and *fps*: the size and the frames a second to make it at.  *small*: the
    preview (an .mp4 or .webm).  *progress* is told how far it is, 0 to 1."""
    if not parts:
        raise RoomError("Add a film, a clip or a picture first.")
    size, rate = _shape(parts, facts, slot, fps)
    if small:
        size = small_size(size)
    clear = not small and slot_alpha and any(facts[p["source"]]["alpha"] for p in parts)
    high = size[1] >= 720
    matrix = "bt709" if high else "smpte170m"
    tags = ["-colorspace", matrix, "-color_primaries", matrix, "-color_trc", matrix, "-color_range", "tv"]
    if clear:
        codecs = ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", "-alpha_bits", "16", *tags,
                  "-c:a", "pcm_s16le"]
    elif path.endswith(".webm"):
        codecs = ["-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8", "-b:v", "1500k", "-g", "12", "-pix_fmt", "yuv420p",
                  "-c:a", "libvorbis"]
    else:
        codecs = ["-c:v", "libx264", *(["-preset", "ultrafast", "-crf", "23", "-g", "12"] if small else ["-preset", "medium", "-crf", "10"]),
                  "-pix_fmt", "yuv420p", *tags, "-c:a", "aac", "-b:a", "128k" if small else "256k", "-movflags", "+faststart"]
    root, ext = os.path.splitext(path)
    part = "%s.%d-%d.part%s" % (root, os.getpid(), threading.get_ident(), ext)
    folder = tempfile.mkdtemp(prefix="pad-cutting-room-")
    try:
        inputs, graph, loud, total = _graph(parts, facts, size, rate, clear, folder, small)
        if cancelled():
            return None
        long = float(total / rate)
        got = clip_cut._run(inputs + ["-filter_complex", graph, "-map", "[video]"] + (["-map", "[audio]"] if loud else [])
                            + ["-map_metadata", "-1", "-frames:v", str(total)] + codecs + [part], cancelled,
                            None if progress is None else lambda t: progress(max(0.0, min(1.0, t / long))))
        if got is None or cancelled():
            return None
        worked, said = got
        # a source that stops half way is held on its last picture; one with no picture there at all gives no frames
        if not worked or abs((video.probe_video_duration(part) or 0) - long) > 0.1 + 2 / float(rate):
            raise RoomError("The clip could not be made.%s" % (" " + said if said else ""))
        os.replace(part, path)
        return True
    except still_clip.StillError as e:
        raise RoomError(str(e)) from e
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        try:
            os.remove(part)
        except OSError:
            pass


def _cached(kind, ext, *key):
    name = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:32]
    folder = film_draft.cache_dir("rooms", kind)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name + ext)
    if os.path.isfile(path):
        os.utime(path)                                      # film_draft.trim_cache drops the longest unused
        return path, True
    return path, False


def preview(parts, facts, slot, fps, fmt="mp4", cancelled=lambda: False):
    """A small copy of the clip that *parts* make, kept on this PC: its path, or None when *cancelled*."""
    path, there = _cached("clips", ".webm" if fmt == "webm" else ".mp4", 1, slot, fps,
                          [[{k: v for k, v in p.items() if k != "id"}, facts[p["source"]]["ver"]] for p in parts])
    return path if there or render(parts, facts, slot, fps, path, small=True, cancelled=cancelled) else None


def pictures(part, about, n, cancelled=lambda: False):
    """*n* small pictures through *part*, for its block in the strip: their paths."""
    box = tuple(part["box"] or (0.0, 0.0, 1.0, 1.0))
    if about["kind"] == "picture":
        return [_flat(part["source"], about, box, film_draft.STILL)] * n
    step = (part["end"] - part["start"]) / n
    got = film_draft.frames(part["source"], [(part["start"] + step * (i + 0.5), box) for i in range(n)], (about["w"], about["h"]),
                            about["hdr"], cancelled, exact=about["seconds"] <= SCENE_OF)
    return [p for p in got if p]


def _flat(source, about, box, room):
    path, there = _cached("pictures", ".jpg", 1, os.path.abspath(source), about["ver"], box, room)
    if not there:
        from PIL import Image
        im = still_clip.read(source)
        x, y, w, h = clip_cut._pixels(box, im.size)
        im = im.crop((x, y, x + w, y + h))
        im.thumbnail(room, Image.LANCZOS)
        base = Image.new("RGBA", im.size, (0, 0, 0, 255))
        base.alpha_composite(im)
        tmp = "%s.%d-%d.tmp" % (path, os.getpid(), threading.get_ident())
        base.convert("RGB").save(tmp, "JPEG", quality=88)
        os.replace(tmp, path)
    return path


def whole_picture(source, about):
    """A copy of the picture *source* that a page can show, whatever kind of file it is."""
    return _flat(source, about, (0.0, 0.0, 1.0, 1.0), (1280, 960))


def scene(source, about, start, seconds, fmt="mp4", cancelled=lambda: False):
    """A stretch of the film *source* with its whole picture, to choose a part from."""
    try:
        return film_draft.scene(SimpleNamespace(path=source, size=(about["w"], about["h"]), hdr=about["hdr"]), start, seconds,
                                fmt, cancelled)
    except film_draft.DraftError as e:
        raise RoomError(str(e)) from e


# ------------------------------------------------------------------ the project's folder
_index_lock = threading.Lock()


def _folder(project):
    return os.path.join(project, CUTTING_ROOM_DIR)


def _index(project):
    try:
        with open(os.path.join(_folder(project), INDEX), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        got = {}
    got = got if isinstance(got, dict) else {}
    return {k: dict(got[k]) if isinstance(got.get(k), dict) else {} for k in ("clips", "drafts")}


def _put(project, change):
    with _index_lock:
        index = _index(project)
        change(index)
        os.makedirs(_folder(project), exist_ok=True)
        index["clips"] = {k: v for k, v in index["clips"].items() if os.path.isfile(os.path.join(_folder(project), k))}
        write_json_atomic(os.path.join(_folder(project), INDEX), dict(index, v=1), ensure_ascii=False)


def _kept(project, recipe):
    """*recipe* as it is stored: a source inside the project moves along with it."""
    def one(source):
        try:
            inside = os.path.relpath(source, os.path.abspath(project))
        except ValueError:                                  # on another drive
            return source
        return source if inside.split(os.sep)[0] == os.pardir else inside.replace(os.sep, "/")
    return {"v": 1, "parts": [dict(p, source=one(os.path.abspath(p["source"]))) for p in recipe["parts"]]}


def _back(project, recipe):
    try:
        parts = [dict(p, source=os.path.normpath(os.path.join(project, p["source"]))) for p in recipe["parts"]]
    except (TypeError, KeyError, ValueError):
        return None
    return {"v": 1, "parts": parts} if parts else None


def find(project, path):
    """The recipe of the clip *path* when it was made here for *project*, or None.  Its sources may be gone."""
    here = os.path.normcase(os.path.abspath(path))
    if os.path.dirname(here) != os.path.normcase(os.path.abspath(_folder(project))):
        return None
    return _back(project, _index(project)["clips"].get(os.path.basename(path)))


def draft(project, rel):
    """The work on the slot *rel* that was not used yet, or None."""
    return _back(project, _index(project)["drafts"].get(rel))


def save_draft(project, rel, recipe):
    """Keep the work on the slot *rel*; None, or a recipe with no parts, forgets it."""
    def change(index):
        if recipe and recipe["parts"]:
            index["drafts"][rel] = _kept(project, recipe)
        else:
            index["drafts"].pop(rel, None)
    if (recipe and recipe["parts"]) or os.path.isfile(os.path.join(_folder(project), INDEX)):
        _put(project, change)


def save(recipe, facts, slot, fps, project, name, slot_alpha=False, cancelled=lambda: False, progress=None):
    """Make the clip of *recipe* in *project*'s "Cutting room" folder for the slot called *name*: the new file's path, or
    None when *cancelled* said to stop.  No file that is there already is touched: a slot may be using it."""
    parts = recipe["parts"]
    if not parts:
        raise RoomError("Add a film, a clip or a picture first.")
    clear = slot_alpha and any(facts[p["source"]]["alpha"] for p in parts)
    folder, ext, n = _folder(project), ".mov" if clear else ".mp4", 1
    os.makedirs(folder, exist_ok=True)
    while True:
        path = os.path.join(folder, "%s (joined)%s%s" % (name[:80].rstrip(), "" if n == 1 else " %d" % n, ext))
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except FileExistsError:
            n += 1
    done = False
    try:
        done = render(parts, facts, slot, fps, path, slot_alpha, cancelled=cancelled, progress=progress)
    finally:
        if not done:
            try:
                os.remove(path)
            except OSError:
                pass
    if not done:
        return None
    try:
        _put(project, lambda index: index["clips"].__setitem__(os.path.basename(path), _kept(project, recipe)))
    except OSError:                                         # the clip is saved; only going back to it is lost
        pass
    return path
