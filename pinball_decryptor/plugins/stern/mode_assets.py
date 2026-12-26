"""BUILD a project's modes into the files a card or the emulator needs (item 127).

A project's modes (:mod:`.mode_project`) become, in the game tree's own layout:

* the in-game HUD scene with every mode's screen added (:func:`scene_write.add_screens`),
* the in-game video bank with every mode's clip added (:func:`video_bank.add_clip`), and
  each clip file at the path the bank names,
* one runtime mode file per mode, in slot order - ``mode.cfg``, ``mode1.cfg`` .. - the
  slots ``mode.so`` reads (item 133).

Everything comes from the STOCK scenes handed in, every time, so a build never stacks on a
previous build. A mode's own END SOUND is not built here: it is a record appended to
``image.bin`` (item 130), which joins at the Write step.

Clips are rendered without ffmpeg's drawtext (not every ffmpeg has it): a title card is
drawn with PIL and its frames piped to ffmpeg as raw video, then encoded the way most
stock Godzilla clips are - H.264 Constrained Baseline 3.0, 8-bit 4:2:0, 30 fps, silent.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from ...core.lazy_import import lazy_module

# numpy and PIL load on first use, not with this module (PAD-797)
np = lazy_module("numpy")
Image = lazy_module("PIL.Image")
ImageDraw = lazy_module("PIL.ImageDraw")
ImageFont = lazy_module("PIL.ImageFont")

from . import mode_project as MP
from . import scene_write as SW
from . import video_bank as VB
from ...core import pad_temp

FONTS = (r"C:\Windows\Fonts\arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf")
FPS = 30
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


class ModeAssetError(ValueError):
    """A mode's asset that cannot be built as asked."""


def _rgb(hexcolor):
    return tuple(int(hexcolor[i:i + 2], 16) for i in (1, 3, 5))


def _font(size):
    for path in FONTS:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _fit_font(draw, text, max_w, start):
    size = start
    while size > 12:
        f = _font(size)
        if draw.textlength(text, font=f) <= max_w:
            return f
        size -= 4
    return _font(12)


# ---- the screen's art ------------------------------------------------------------------
def panel_art(title, panel_color="#146e28", title_color="#ffe600", w=640, h=160):
    """The generated screen panel: a rounded panel with the title on it, as RGBA."""
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((4, 4, w - 5, h - 5), radius=28, fill=_rgb(panel_color) + (235,),
                        outline=_rgb(title_color) + (255,), width=8)
    font = _fit_font(d, title, w - 60, 92)
    tw = d.textlength(title, font=font)
    top = (h - (font.size if hasattr(font, "size") else 12)) / 2 - 10
    d.text(((w - tw) / 2, top), title, font=font, fill=_rgb(title_color) + (255,))
    return np.asarray(img)


def load_art(path, max_w=1360, max_h=768):
    """A user's PNG as RGBA, padded to the multiple of 4 BC3 needs."""
    img = Image.open(path).convert("RGBA")
    if img.width > max_w or img.height > max_h:
        img.thumbnail((max_w, max_h))
    w, h = (img.width + 3) // 4 * 4, (img.height + 3) // 4 * 4
    if (w, h) != img.size:
        pad = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        pad.paste(img, (0, 0))
        img = pad
    return np.asarray(img)


def check_picture(src):
    """Raise ``OSError`` / ``ValueError`` unless *src* (a path or a file object) decodes whole: every pixel, not
    just PIL's ``verify()``, which checks a PNG's chunk checksums and never inflates its data (PAD-1192: a PNG
    with damaged image data passed it)."""
    with Image.open(src) as im:
        im.load()


def clean_still(src, out_png):
    """PAD-1192: the picture *src* decoded whole by PIL and saved again at *out_png* as a plain PNG (its first
    frame, RGB or RGBA) - what a looped still (``ffmpeg -loop 1 -i``) is made from. ffmpeg retries a picture it
    cannot decode forever under ``-loop 1`` (its ``-t`` counts frames out, and none come), so a damaged picture hung
    the build with no word; and an animated PNG has no ``-loop`` at all. Raises ``ValueError`` naming the file
    when PIL cannot read it either."""
    try:
        with Image.open(src) as im:
            im.load()
            im = im.convert("RGBA" if ("A" in im.getbands() or "transparency" in im.info) else "RGB")
    except Exception as e:                              # noqa: BLE001 - say which file and why
        raise ValueError("%s is not a picture that reads whole (%s) - open it in an image editor and save it "
                         "again, or pick another" % (os.path.basename(str(src)), e)) from None
    os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
    im.save(out_png, "PNG", compress_level=1)
    return out_png


# ---- the clip -----------------------------------------------------------------------------
def _encode_args(ffmpeg, out):
    return [ffmpeg, "-v", "error", "-y"], ["-c:v", "libx264", "-profile:v", "baseline", "-level", "3.0",
                                           "-pix_fmt", "yuv420p", "-b:v", "2500k", "-g", str(FPS), "-an",
                                           "-movflags", "+faststart",
                                           # Simon (2026-12-04): no hidden personal data (a picked clip's artist,
                                           # date or location tags; core/hidden_data)
                                           "-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact",
                                           "-f", "mp4", out]


def title_frames(title, w, h, seconds, panel_color, title_color):
    """The title card's frames as RGB arrays: the title over the panel colour, with a
    bar in the title colour sweeping across so it reads as video, not a still."""
    base = Image.new("RGB", (w, h), _rgb(panel_color))
    d = ImageDraw.Draw(base)
    font = _fit_font(d, title, int(w * 0.9), max(24, int(h * 0.22)))
    tw = d.textlength(title, font=font)
    bbox = d.textbbox((0, 0), title, font=font)
    th = bbox[3] - bbox[1]
    text_xy = ((w - tw) / 2, (h - th) / 2 - bbox[1])
    bar_w = max(4, w // 22)
    n = max(1, int(round(seconds * FPS)))
    bar = np.array(_rgb(title_color), dtype=np.uint8)
    text_layer = Image.new("L", (w, h), 0)
    ImageDraw.Draw(text_layer).text(text_xy, title, font=font, fill=255,
                                    stroke_width=max(2, h // 96))
    stroke = np.asarray(text_layer) > 0
    fill_layer = Image.new("L", (w, h), 0)
    ImageDraw.Draw(fill_layer).text(text_xy, title, font=font, fill=255)
    fill = np.asarray(fill_layer) > 0
    background = np.asarray(base).copy()
    for i in range(n):
        frame = background.copy()
        x = int(-bar_w + (w + bar_w) * i / max(1, n - 1))
        frame[:, max(0, x):max(0, min(w, x + bar_w))] = bar
        frame[stroke] = 0
        frame[fill] = bar
        yield frame


def render_title_clip(out, title, w, h, seconds, panel_color, title_color, ffmpeg):
    head, tail = _encode_args(ffmpeg, out)
    cmd = head + ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (w, h), "-r", str(FPS),
                  "-i", "-"] + tail
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE,
                            creationflags=_NO_WINDOW)
    try:
        for frame in title_frames(title, w, h, seconds, panel_color, title_color):
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
    except BrokenPipeError:
        pass
    err = proc.stderr.read().decode("utf-8", "replace")
    if proc.wait() != 0 or not os.path.isfile(out):
        raise ModeAssetError("ffmpeg could not encode the title clip: %s" % err.strip()[-300:])


#: PAD-530: a person's own video is kept up to this long. It was 30 s, so a video made as long as its
#: mode ran out mid-mode (Jim-Beam's Bond mode: the clip ended at 30 000 ms and the game's own video
#: played for the rest). 300 s is the longest a mode's clock runs (the Modes tab's seconds).
#: A title card keeps its own 1-30 s, and a cut from a film its own limit (film_cut.MAX_SECONDS).
MODE_CLIP_MAX_SECONDS = 300


def burned_picture(src, ffmpeg):
    """PAD-562: the picture inside black bars burned into a person's own video, ``(w, h, x, y)``
    (:func:`.film_cut.detect_picture`, what From a film leaves out), or None. luvthatapex's
    920x416 Bond video was a 16:9 letterboxed film fitted into 920x416, so its picture sat in
    black on all four sides and the TV showed it small in the middle."""
    from . import film_cut as FC
    try:
        return FC.detect_picture(src, ffmpeg)
    except (FC.FilmCutError, OSError, ValueError):
        return None


def convert_clip(src, out, w, h, ffmpeg, max_seconds=MODE_CLIP_MAX_SECONDS):
    """A user's own video, made into what the bank plays: the bank's size (letterboxed,
    never stretched), 30 fps, silent, and no longer than ``max_seconds``. Black bars burned
    into the video are cut off first (:func:`burned_picture`), so its picture fills the frame."""
    head, tail = _encode_args(ffmpeg, out)
    pic = burned_picture(src, ffmpeg)
    vf = ("%sscale=%d:%d:force_original_aspect_ratio=decrease,pad=%d:%d:(ow-iw)/2:(oh-ih)/2,fps=%d"
          % ("crop=%d:%d:%d:%d," % pic if pic else "", w, h, w, h, FPS))
    cmd = head + ["-i", src, "-t", str(max_seconds), "-vf", vf] + tail
    r = subprocess.run(cmd, capture_output=True, text=True, creationflags=_NO_WINDOW)
    if r.returncode != 0 or not os.path.isfile(out):
        raise ModeAssetError("ffmpeg could not convert %s: %s"
                             % (os.path.basename(src), (r.stderr or "").strip()[-300:]))


# ---- clips made once, side by side, and kept -------------------------------------------------
# A build used to encode its clips one after another, inside the loop that adds each to the video
# bank (6 ffmpeg runs, 4.4 s of a Godzilla Try it, every time). The bank only needs each clip's
# size, so the clips are made first, up to CLIP_WORKERS at once, and each is kept under a digest of
# everything that goes into it (the source video's bytes or the title card's words, colours, length
# and font, the bank's frame size, the encoder and its arguments): a clip made before is copied, not
# encoded again. The bytes are the ones the loop made: the same encoder on the same input.
#: ``PAD_CLIP_CACHE=0``: no clip is kept between builds (they are still made side by side).
CLIP_CACHE_ENV = "PAD_CLIP_CACHE"
CLIP_WORKERS = 4
#: Clips kept at most, and their bytes at most; the least recently used go first. PAD-609: it was
#: 40 clips, and Godzilla's 11 modes make 76 in two batches, so each batch's prune threw out the
#: other's and every build encoded all 76 again (35 s); a mode clip is 1-5 MB.
CLIP_CACHE_KEEP = 1000
CLIP_CACHE_BYTES = 1 << 30
#: Bump when a clip's encode changes in a way its key does not show (2: PAD-562 cuts a video's
#: burned-in bars off).
_CLIP_REV = 2


@dataclass(frozen=True)
class ClipJob:
    """One clip a build puts in the bank: a title card or a person's own video, at the bank's size."""
    kind: str                    # "title" | "file"
    w: int
    h: int
    title: str = ""
    seconds: float = 0.0
    panel_color: str = ""
    title_color: str = ""
    src: str = ""


def clip_cache_dir():
    """Where made clips are kept: the temp dir, under a ``spike2_`` name like the other build
    scratch, so the app's clean-up knows it."""
    return os.path.join(tempfile.gettempdir(), "spike2_clip_cache")


_DIGESTS = {}
_DIGESTS_LOCK = threading.Lock()


def _file_digest(path):
    """sha256 of a file's bytes, worked out once per (path, size, mtime) in this process."""
    st = os.stat(path)
    key = (os.path.normcase(os.path.abspath(path)), st.st_size, st.st_mtime_ns)
    with _DIGESTS_LOCK:
        got = _DIGESTS.get(key)
    if got is None:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 22), b""):
                h.update(chunk)
        got = h.hexdigest()
        with _DIGESTS_LOCK:
            _DIGESTS[key] = got
    return got


def _tool_identity(path):
    try:
        st = os.stat(path)
        return (os.path.normcase(os.path.abspath(path)), st.st_size, st.st_mtime_ns)
    except (OSError, TypeError, ValueError):
        return (str(path),)


def clip_key(job, ffmpeg):
    """The digest a made clip is kept under: everything the encode reads."""
    parts = [_CLIP_REV, job.kind, job.w, job.h, FPS, _encode_args("ffmpeg", "OUT"),
             _tool_identity(ffmpeg)]
    if job.kind == "title":
        font = next((p for p in FONTS if os.path.exists(p)), "")
        parts += [job.title, float(job.seconds), job.panel_color, job.title_color,
                  _tool_identity(font) if font else "default font"]
    else:
        try:
            parts += [_file_digest(job.src), MODE_CLIP_MAX_SECONDS]
        except OSError:
            parts += ["missing", job.src]     # the encode says what is wrong with it
    return hashlib.sha256(repr(parts).encode("utf-8")).hexdigest()


def _encode_clip(job, out, ffmpeg):
    if job.kind == "title":
        render_title_clip(out, job.title, job.w, job.h, job.seconds, job.panel_color,
                          job.title_color, ffmpeg)
    else:
        convert_clip(job.src, out, job.w, job.h, ffmpeg)


def _prune_clip_cache(folder, keep=CLIP_CACHE_KEEP, budget=CLIP_CACHE_BYTES):
    try:
        names = [n for n in os.listdir(folder) if n.endswith(".mp4") and ".tmp" not in n]
        stats = {n: os.stat(os.path.join(folder, n)) for n in names}
        names.sort(key=lambda n: stats[n].st_mtime, reverse=True)
        total = 0
        for i, n in enumerate(names):
            total += stats[n].st_size
            # the newest is always kept, however big
            if i and (i >= keep or total > budget):
                os.remove(os.path.join(folder, n))
    except OSError:
        pass


def make_clips(jobs, ffmpeg, workers=CLIP_WORKERS, progress=None):
    """Make every clip of ``jobs`` (:class:`ClipJob`), those not kept from an earlier build up to
    ``workers`` at a time. Returns ``(made, scratch)``: ``{job: path of its clip}`` and a folder
    the caller removes when done (``None`` when the clips are in the cache). ``progress(done,
    total, words)`` after each clip. Raises the first job's :class:`ModeAssetError`, in job order."""
    jobs = list(dict.fromkeys(jobs))
    if not jobs:
        return {}, None
    keep = os.environ.get(CLIP_CACHE_ENV, "1") != "0"
    folder = scratch = None
    if keep:
        folder = clip_cache_dir()
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            keep = False
    if not keep:
        folder = scratch = pad_temp.mkdtemp(prefix="spike2_clips_")
    made, todo = {}, []
    for job in jobs:
        path = os.path.join(folder, clip_key(job, ffmpeg) + ".mp4")
        if keep and os.path.isfile(path) and os.path.getsize(path) > 0:
            try:
                os.utime(path, None)          # recently used: kept longest
            except OSError:
                pass
            made[job] = path
        else:
            todo.append((job, path))
    done = [len(made)]
    lock = threading.Lock()

    def one(item):
        job, path, alike = item
        tmp = "%s.%d.%d.tmp.mp4" % (path[:-4], os.getpid(), threading.get_ident())
        try:
            _encode_clip(job, tmp, ffmpeg)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        with lock:
            done[0] += alike
            if progress is not None:
                progress(done[0], len(jobs), "Making the modes' clips (%d of %d)..."
                         % (done[0], len(jobs)))
        return path

    # PAD-1030: two clips of the same content (one video under two names, or two files alike) share a cache path;
    # it is made once, or the two encodes race to rename onto it and Windows refuses the second ("Access is denied")
    by_path = {}
    for job, path in todo:
        by_path.setdefault(path, []).append(job)
    if todo:
        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(by_path)))) as pool:
            futures = [(alike, pool.submit(one, (alike[0], path, len(alike)))) for path, alike in by_path.items()]
            first_error = None
            for alike, fut in futures:
                try:
                    path = fut.result()
                except Exception as e:                      # noqa: BLE001
                    if first_error is None:
                        first_error = e
                    continue
                for job in alike:
                    made[job] = path
        if first_error is not None:
            if scratch:
                shutil.rmtree(scratch, ignore_errors=True)
            raise first_error
    if keep:
        _prune_clip_cache(folder)
    return made, scratch


def _place_clip(job, local, made, ffmpeg):
    """Put ``job``'s clip at ``local``: a copy of the one :func:`make_clips` made, or (a job it
    did not make) encoded here."""
    src = made.get(job) if made else None
    if src and os.path.isfile(src):
        shutil.copyfile(src, local)
    else:
        _encode_clip(job, local, ffmpeg)


def _title_job(title, parsed, seconds, panel_color, title_color):
    return ClipJob("title", parsed.width, parsed.height, title=title, seconds=float(seconds),
                   panel_color=panel_color, title_color=title_color)


def _file_job(path, parsed):
    return ClipJob("file", parsed.width, parsed.height, src=path)


def _first_clip_job(project, slug, spec, parsed):
    if spec.clip == "title":
        return _title_job(spec.clip_title or spec.name, parsed, spec.clip_seconds,
                          spec.panel_color, spec.title_color)
    return _file_job(os.path.join(MP.mode_folder(project, slug), spec.clip_file), parsed)


def _second_clip_job(project, slug, spec, parsed):
    """Item 141's second clip as a job, or ``None`` when the mode adds none."""
    kind = (spec.clip_both or {}).get("clip") if isinstance(spec.clip_both, dict) else None
    if spec.clip == "none" or kind not in ("title", "file"):
        return None
    if kind == "title":
        return _title_job(spec.clip_both.get("title") or spec.name, parsed,
                          spec.clip_both.get("seconds", 4.0), spec.panel_color, spec.title_color)
    return _file_job(os.path.join(MP.mode_folder(project, slug), spec.clip_both["file"]), parsed)


def _code_clip_job(project, slug, spec, parsed, f=None):
    """A code mode's clip as a job: ``f`` one of its clips' files (hud-layers: a clip per cue), else
    its start clip."""
    return _file_job(os.path.join(MP.mode_folder(project, slug), f or spec.clip), parsed)


def _code_clip_jobs(project, code_clips, parsed):
    """``[(job, bank name)]`` for every clip of every code mode, in order (hud-layers)."""
    from . import code_modes as CM
    return [(_code_clip_job(project, slug, spec, parsed, f), CM.clip_name(slug, cue))
            for slug, spec in code_clips for cue, f in spec.clip_list()]


#: the HUD scene a code mode's HUD goes in (Godzilla's slide-outs, mode_hud.py)
HUD_SCENE = "32e6ae280ddaec08e203a02289bb39a04968e7b0"


#: PAD-690: a picture of this name in a mode's folder is its badge's icon (any mode, any title with the HUD)
BADGE_ICON_FILE = "badge.png"


def _code_huds(project, code, prof, hud_font):
    """``[(slug, hud spec)]`` of the code modes with a HUD, when this title's HUD scene is Godzilla's
    slide-outs and the card gave the game font's scene (hud-layers). A mode whose folder holds BADGE_ICON_FILE
    wears that picture on its badge (``icon_file``) instead of a drawn icon."""
    if not hud_font or not prof.can("screen") or not (prof.lcd("hud") or "").endswith(HUD_SCENE):
        return []
    out = []
    for slug, c in code or ():
        if not c.hud:
            continue
        spec = dict(c.hud)
        pic = os.path.join(MP.mode_folder(project, slug), BADGE_ICON_FILE) if project else ""
        if pic and os.path.isfile(pic):
            spec["icon_file"] = pic
        out.append((slug, spec))
    return out


# ---- the whole build -----------------------------------------------------------------------
LCD = "assets/lcd/auto_loaded"


@dataclass
class ModeBuild:
    """What a build wrote, as game-tree relative paths under ``out_dir``."""
    out_dir: str
    slots: list = field(default_factory=list)       # [(slot, slug, name)]
    files: list = field(default_factory=list)       # game-tree relative paths written
    mode_files: list = field(default_factory=list)  # runtime mode file names, slot order
    new_files: list = field(default_factory=list)   # of `files`, the ones a stock card lacks
    port: str = ""                                  # "game.port" in padmode/ when the title's port shipped (item 148)
    assets: list = field(default_factory=list)      # PAD-2152: [(padmode name, path)] - the drawn screens' set and screens.cfg


def mode_file_name(slot):
    return "mode.cfg" if slot == 0 else "mode%d.cfg" % slot


def build(project, stock_hud, stock_bank, out_dir, ffmpeg=None, only=None, code=None, prof=None,
          progress=None, stock_font=b"", hud_font=b"", stock_select=b""):
    """Build every mode in ``project`` (or the slugs in ``only``) from the stock scenes.

    ``stock_hud`` / ``stock_bank`` are the stock bytes of the title's HUD scene and video
    bank; ``stock_font`` the card's system scene whose full font a HUD with too few glyphs
    takes for its screens' words (item 164, :func:`.scene_write.carried_font`), or ``b""``. Writes ``out_dir/<game tree path>`` and ``out_dir/padmode/<mode files>``, and
    returns a :class:`ModeBuild`. Refuses - naming every reason - if any mode is invalid.

    ``code`` is the project's CODE modes with their own assets (``[(slug, CodeAssets)]``,
    :mod:`.code_modes`): their screens and clips go into the same HUD scene and bank, in the same
    pass, after the form modes'. A project of code modes only builds for ``prof`` (its card's
    title, :func:`.code_modes.profile_for`).

    The clips are made before the bank is built, side by side and kept between builds
    (:func:`make_clips`); ``progress(done, total, words)`` follows them.

    ``hud_font`` (hud-layers) is the card's scene that holds the game's own font
    (``mode_hud.GAME_FONT_SCENE``): with it, each code mode's HUD goes into Godzilla's slide-outs scene
    in the same pass as the screens.

    ``stock_select`` (PAD-707) is the card's battle selection scene (``battle_select.REL``), the card's own (a Heisei
    card's is Heisei's): with new monsters in the project it is written again with them on it."""
    found, broken = MP.list_modes(project)
    if broken:
        raise ModeAssetError("these modes could not be read: %s"
                             % ", ".join("%s (%s)" % b for b in broken))
    if only is not None:
        found = [(s, m) for s, m in found if s in only]
    code = list(code or ())
    if not found and not code:
        raise ModeAssetError("there are no modes to build")
    if len(found) > MP.MAX_MODES:
        raise ModeAssetError("a card holds at most %d modes" % MP.MAX_MODES)
    found = _modes_for_the_card(project, found)
    problems = []
    for slug, spec in found:
        for p in MP.validate(spec, MP.mode_folder(project, slug)):
            problems.append("%s: %s" % (spec.name, p))
    if code:
        from . import code_modes as CM
        for slug, cspec in code:
            problems += CM.validate(cspec, MP.mode_folder(project, slug))
    if problems:
        raise ModeAssetError(" ".join(problems))
    titles = {spec.title for _, spec in found}
    if len(titles) > 1:
        raise ModeAssetError("every mode on a card must be for the same game")
    if titles:
        prof = MP.profile(titles.pop())
    elif prof is None:
        from . import code_modes as CM
        prof = CM.profile_for(project, code)
        if prof is None:
            raise ModeAssetError(CM.NO_TITLE)
    result = ModeBuild(out_dir=out_dir)

    def write(rel, data):
        path = os.path.join(out_dir, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        result.files.append(rel)
        return path

    # PAD-436: a mode that is the game's own mini-wizard runs nothing of its own: no screen, no clip (its mode
    # file is still written, below)
    own = [(slug, spec) for slug, spec in found if not spec.game_wizard]
    # the screens, all in one pass over the stock HUD scene
    screens = [laid_out(form_screen(project, slug, spec), project, slug, spec, prof)
               for slug, spec in own if spec.screen and prof.can("screen")]
    screens += _code_screens(project, code, prof)
    from . import coop_play as CP                      # PAD-1031: the co-op pick's screens, in the same pass
    if CP.wants_screens(project, prof) and not prof.drawn_screens:   # PAD-2015: Spike 3's co-op draws its own set
        screens += CP.pick_screens(project, words_for=CP.words_for(project))
        screens += CP.award_screens(project)          # PAD-1028 round 2: the awards on the characters
    picked = [spec for _slug, spec in own if MP.starts_on_select(spec)]
    if picked and prof.can("screen"):                  # PAD-2107: MODE SELECT's panel, drawn over the modes' screens
        from . import mode_menus as MN
        screens += MN.menu_screens(MP.SELECT_SLUG, [{"title": MP.select_title(picked[0]), "color": MN.COLOR}])
    huds = _code_huds(project, code, prof, hud_font)
    select = _more_scene(project, own, code, prof, stock_select)     # PAD-707: the new monsters' tiles
    if select is not None:
        from . import battle_select as BS
        write(BS.REL, select)

    # the clips: made first (side by side, kept between builds), then one after another into
    # the stock bank
    clips = [(slug, spec) for slug, spec in own if spec.clip != "none" and prof.can("clip")]
    code_clips = [(slug, c) for slug, c in code if c.clip_list() and prof.can("clip")]
    # item 164: a title whose video bank IS the scene its screens go in (JP The Pin 1.05 draws one
    # scene) gets the clips first and then the screens, onto the grown bank - the bank's walk
    # refuses anything but clips, and the screens' offsets are moved past what the clips added
    shared = bool(screens) and bool(clips or code_clips) and prof.lcd("hud") == prof.lcd("bank")
    # item 164: a title that draws no video bank in play (The Munsters) names its HUD as the bank,
    # and the clips go into the HUD in a Video grafted there, with the screens in the same pass
    if (clips or code_clips) and prof.lcd("hud") == prof.lcd("bank") and SW.grafts_video(stock_hud):
        _build_grafted(project, prof, stock_hud, screens, clips, code_clips, out_dir, ffmpeg,
                       result, write, progress, stock_font)
        clips = code_clips = []
        screens = []
    if screens and prof is not None and prof.drawn_screens:
        # PAD-2152: no HUD scene to graft into (Spike 3) - the runtime draws the screens from a picture set
        from . import mode_drawn
        try:
            result.assets = mode_drawn.write(screens, os.path.join(out_dir, "padmode"))
        except mode_drawn.DrawnError as e:
            raise ModeAssetError(str(e)) from None
        screens = []
    if (screens or huds) and not shared:
        hud, _infos = SW.add_screens(stock_hud, screens, font_source=stock_font, huds=huds,
                                     hud_font_source=hud_font)
        write("%s/scene.radium" % prof.lcd("hud"), hud)

    def with_screens(bank):
        return SW.add_screens(bank, screens, stock=stock_bank, font_source=stock_font)[0] if shared else bank
    made, scratch = {}, None
    # PAD-562: every clip at the size the bank's own clips are (Bond's TV clips are not its Video's)
    frame = _Frame(*VB.clip_frame(stock_bank)) if clips or code_clips else None
    if clips or code_clips:
        if not ffmpeg:
            raise ModeAssetError("building a clip needs ffmpeg, and none was found")
        size = frame
        jobs = []
        for slug, spec in clips:
            jobs.append(_first_clip_job(project, slug, spec, size))
            jobs.append(_second_clip_job(project, slug, spec, size))
        jobs += [job for job, _name in _code_clip_jobs(project, code_clips, size)]
        made, scratch = make_clips([j for j in jobs if j is not None], ffmpeg, progress=progress)
    try:
        if code_clips and not clips:
            edit = VB.BankEdit(stock_bank, VB.parse(stock_bank))
            _add_code_clips(project, code_clips, edit, prof, out_dir, ffmpeg, result, made, frame=frame)
            write("%s/scene.radium" % prof.lcd("bank"), with_screens(edit.done()))
            code_clips = []
        if clips:
            edit = VB.BankEdit(stock_bank, VB.parse(stock_bank))
            for slug, spec in clips:
                names = MP.asset_names(slug)
                path = edit.next_path()
                rel = "%s/scene.assets/%s" % (prof.lcd("bank"), path)
                local = os.path.join(out_dir, *rel.split("/"))
                os.makedirs(os.path.dirname(local), exist_ok=True)
                _place_clip(_first_clip_job(project, slug, spec, frame), local, made, ffmpeg)
                result.files.append(rel)
                result.new_files.append(rel)
                edit.add(names["clip"], os.path.getsize(local), path)
                _add_second_clip(project, slug, spec, edit, prof, out_dir, ffmpeg, result, made,
                                 frame=frame)
            if code_clips:
                _add_code_clips(project, code_clips, edit, prof, out_dir, ffmpeg, result, made,
                                frame=frame)
            write("%s/scene.radium" % prof.lcd("bank"), with_screens(edit.done()))
    finally:
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)

    # the runtime mode files, in slot order, beside the tree rather than in it: on a card
    # they go to p2 (/usr/local/padmode), in the rig to /dump
    for slot, (slug, spec) in enumerate(found):
        name = mode_file_name(slot)
        path = os.path.join(out_dir, "padmode", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(MP.runtime_cfg(spec, slug))
        result.mode_files.append(name)
        result.slots.append((slot, slug, spec.name))
    os.makedirs(os.path.join(out_dir, "padmode"), exist_ok=True)   # a project of code modes only
    _ship_port(prof, out_dir, result)
    return result


def _ship_port(prof, out_dir, result):
    """Item 148: the title's port beside the mode files, as ``padmode/game.port`` - the
    runtime arms on no other (MODE_SDK.md "Ports"), so a build for TMNT ships TMNT's."""
    src = MP.port_path(prof)
    if not src or not os.path.isfile(src):
        raise ModeAssetError("the port for %s (%s) is missing, and the runtime arms on no other"
                             % (prof.label, prof.port or "none named"))
    with open(src, "rb") as f:
        data = f.read()
    with open(os.path.join(out_dir, "padmode", "game.port"), "wb") as f:
        f.write(data)
    result.port = "game.port"


def _modes_for_the_card(project, found):
    """Item 148: the modes as the PROJECT'S CARD runs them. A mode keeps the title it was
    made for in ``mode.json`` (every mode made before item 148 says Godzilla Pro 1.15), but
    the card decides the port, the shot masks and the scenes, so each mode is matched to
    the card's port by shot name. Refuses a card whose build has no port, and a mode that
    names a shot the card's game does not have (the Modes tab shows it for that game, so
    the person picks again) - never a build with shots quietly left out. A project that
    names no card, or whose card cannot be read, builds each mode for its own title."""
    card, prof = MP.project_profile(project, probe=True)
    if card is None or not card.game_dir:
        return found
    if prof is None:
        raise ModeAssetError(MP.NO_PORT_HELP % MP.title_label(card.game_dir, card.version))
    out, problems = [], []
    for slug, spec in found:
        new, dropped = MP.retarget(spec, prof)
        if dropped:
            problems.append(MP.retarget_refusal(spec, dropped, prof))
        out.append((slug, new))
    if problems:
        raise ModeAssetError(" ".join(problems))
    return out


def _add_second_clip(project, slug, spec, edit, prof, out_dir, ffmpeg, result, made=None, frame=None):
    """Item 141: a mode's SECOND clip (``clip_both`` a title card or a video file), added to
    the bank (``edit``, a :class:`.video_bank.BankEdit`) as :func:`MP.second_clip_name`. "same"
    plays the first clip again and adds nothing. ``made``: the clips :func:`make_clips` made;
    ``frame``: the clip's size (the bank's when not given)."""
    job = _second_clip_job(project, slug, spec, frame or edit)
    if job is None:
        return
    path = edit.next_path()
    rel = "%s/scene.assets/%s" % (prof.lcd("bank"), path)
    local = os.path.join(out_dir, *rel.split("/"))
    os.makedirs(os.path.dirname(local), exist_ok=True)
    _place_clip(job, local, made, ffmpeg)
    result.files.append(rel)
    result.new_files.append(rel)
    edit.add(MP.second_clip_name(slug), os.path.getsize(local), path)


# ---- a mode's screen: what it shows and where ------------------------------------------------
def form_screen(project, slug, spec):
    """A form mode's screen for :func:`.scene_write.add_screens`, placed automatically
    (:func:`screen_place`): its picture or the generated panel, and its words."""
    names = MP.asset_names(slug)
    folder = MP.mode_folder(project, slug)
    art = (load_art(os.path.join(folder, spec.screen_art)) if spec.screen_art
           else panel_art(spec.screen_title or spec.name, spec.panel_color, spec.title_color))
    x, y, words_at = screen_place(art)                 # PAD-314: a big picture stays on the glass
    if words_at is not None:                           # ... with its words on a darkened band of it
        art = band_art(art)
    return dict(name=names["screen_node"], art_rgba=art,
                words="%s A SHOT" % "{:,}".format(int(spec.award)),
                words_name=names["screen_text"].split(".", 1)[1],
                x=x, y=y, words_at=words_at)


def code_screen(project, slug, spec):
    """A code mode's screen, as :func:`form_screen`: named after its folder
    (``PadMode_<slug>_Screen``, the names a code mode looks for), its picture or a generated
    panel, and its words on the picture's band or under it. The words start as the mode's name;
    the mode writes its own from then on."""
    names = MP.asset_names(slug)
    folder = MP.mode_folder(project, slug)
    if getattr(spec, "screen_style", "") == "words" and not spec.screen_art:
        return words_screen(names, spec.name)
    art = (load_art(os.path.join(folder, spec.screen_art)) if spec.screen_art
           else panel_art(spec.name, spec.panel_color, spec.title_color))
    x, y, words_at = screen_place(                     # PAD-314: a big picture stays on the glass
        art, code_words_at(art) if (spec.screen_art and spec.words_on_art) else None)
    return dict(name=names["screen_node"], art_rgba=art, words=spec.name,
                words_name=names["screen_text"].split(".", 1)[1],
                x=x, y=y, words_at=words_at)


#: PAD-521: a screen of words alone (``screen_style`` "words"): a clear picture the size of James Bond's TV frame (the
#: video bank's surface, 218-1140 x 12-430 on the glass) at its middle, the words twice the HUD font's size in white
WORDS_ART = (920, 200)
WORDS_AT = (218.0, 121.0)
WORDS_SCALE = 2.0


def words_screen(names, words):
    """PAD-521: the game's own look for a mode's words (James Bond: a mode's name lettered over its intro, its TOTAL over
    the total's picture): no panel, a clear picture over the TV and the words on its middle, large and white in the
    game's own lettering (the HUD scene's font), centred."""
    w, h = WORDS_ART
    art = np.zeros((h, w, 4), dtype=np.uint8)
    # the text box is (0, -40) .. (w, 8) about the words' place, scaled about that place: centred on the picture
    words_at = (w / 2.0 - w * WORDS_SCALE / 2.0, h / 2.0 + 16.0 * WORDS_SCALE)
    return dict(name=names["screen_node"], art_rgba=art, words=words,
                words_name=names["screen_text"].split(".", 1)[1],
                x=WORDS_AT[0], y=WORDS_AT[1], words_at=words_at, words_scale=WORDS_SCALE,
                words_rgba=(1.0, 1.0, 1.0, 1.0))


#: PAD-547: a mode's info line ("SUPER JACKPOT = 53,200,000"): a clear strip this size, its words in white across its
#: middle at this size, centred on the title's place for it (the port's ``text info_line_at``; Bond LE: under its status
#: bar) or, on a title whose port names none, under where a mode's screen shows its words
INFO_ART = (920, 40)
INFO_SCALE = 1.0
INFO_AT_DEFAULT = (680.0, 450.0)


def info_screen(names, prof):
    """PAD-547: a mode's info line - a line of words and a value under its name, as the game's own modes show one (James
    Bond's mini-wizards: their SUPER JACKPOT under the status bar). Built as a screen of its own (``PadMode_<slug>_Info``)
    so it goes on every title that takes screens; where it goes is the title's (:attr:`TitleProfile.info_at`)."""
    w, h = INFO_ART
    cx, cy = getattr(prof, "info_at", ()) or INFO_AT_DEFAULT
    words_at = (w / 2.0 - w * INFO_SCALE / 2.0, h / 2.0 + 16.0 * INFO_SCALE)    # as words_screen: centred on the strip
    return dict(name=names["info_node"], art_rgba=np.zeros((h, w, 4), dtype=np.uint8), words=" ",
                words_name=names["info_text"].split(".", 1)[1],
                x=cx - w / 2.0, y=cy - h / 2.0, words_at=words_at, words_scale=INFO_SCALE,
                words_rgba=(1.0, 1.0, 1.0, 1.0))


#: PAD-574: a words-alone mode's TOTAL as the game's own modes end (James Bond: "TOTAL" over the number, large, under
#: the status bar, where the info line was): two clear strips centred this far under the title's info line place, the
#: word at the first size and the number at the second (measured off the game's own TOTAL at 1360x768: the word 18 px
#: high about y 522, the number 56 px about y 565, both about x 676)
TOTAL_ART = (920, 80)
TOTAL_NAME_DY, TOTAL_NAME_SCALE = 12.0, 0.9
TOTAL_DY, TOTAL_SCALE = 55.0, 2.8


def total_screens(names, prof):
    """PAD-574: the two screens of a words-alone mode's TOTAL (``PadMode_<slug>_TotalName`` and ``_Total``), built
    blank (a screen is built shown, and a mode that never finds them must show nothing): the mode writes "TOTAL" and its
    number into them at its end and shows them for its moment."""
    w, h = TOTAL_ART
    cx, cy = getattr(prof, "info_at", ()) or INFO_AT_DEFAULT
    out = []
    for node, text, dy, scale in ((names["total_name_node"], names["total_name_text"], TOTAL_NAME_DY, TOTAL_NAME_SCALE),
                                  (names["total_node"], names["total_text"], TOTAL_DY, TOTAL_SCALE)):
        out.append(dict(name=node, art_rgba=np.zeros((h, w, 4), dtype=np.uint8), words=" ",
                        words_name=text.split(".", 1)[1], x=cx - w / 2.0, y=cy + dy - h / 2.0,
                        words_at=(w / 2.0 - w * scale / 2.0, h / 2.0 + 16.0 * scale), words_scale=scale,
                        words_rgba=(1.0, 1.0, 1.0, 1.0)))
    return out


#: PAD-709: a words-alone mode's scored shot as the game's own mini-wizards show one (James Bond: the points, large and
#: white, under the status bar - not over the TV): a clear strip centred this far under the title's info line place, the
#: number at this size (the game's own at 1360x768: condensed digits about 140 px high, 1,000,000 about 700 px wide,
#: about y 620, x 678; the HUD font is wider, so 5x: about 100 px high and 760 wide, emulator-measured)
POINTS_ART = (920, 40)             # clear: only its middle matters (the number is drawn about it, larger)
POINTS_DY, POINTS_SCALE = 110.0, 5.0


def points_screen(names, prof):
    """PAD-709: the screen of a words-alone mode's scored shot (``PadMode_<slug>_Points``), built blank: a Words or
    Award block with a number, while the mode runs, writes the number into it and shows it for its moment (its info
    line hidden meanwhile), so the game's video above stays clear."""
    w, h = POINTS_ART
    cx, cy = getattr(prof, "info_at", ()) or INFO_AT_DEFAULT
    return dict(name=names["points_node"], art_rgba=np.zeros((h, w, 4), dtype=np.uint8), words=" ",
                words_name=names["points_text"].split(".", 1)[1], x=cx - w / 2.0, y=cy + POINTS_DY - h / 2.0,
                words_at=(w / 2.0 - w * POINTS_SCALE / 2.0, h / 2.0 + 16.0 * POINTS_SCALE), words_scale=POINTS_SCALE,
                words_rgba=(1.0, 1.0, 1.0, 1.0))


#: PAD-323: what a mode's ``screen_layout`` holds (MODE_PARAMETERS.md), all optional: the
#: picture's top-left on the glass, the whole screen's size, the words' place on the picture and
#: their own size, and the HUD scene's root child the screen is drawn under (0 = under all of it)
LAYOUT_KEYS = ("x", "y", "scale", "words_x", "words_y", "words_scale", "order")
_LAYOUT_SPAN = {"x": (-4096.0, 4096.0), "y": (-4096.0, 4096.0), "scale": (0.05, 20.0),
                "words_x": (-4096.0, 4096.0), "words_y": (-4096.0, 4096.0),
                "words_scale": (0.05, 20.0), "order": (0, 4096)}


def _layout_value_ok(k, v):
    """A ``screen_layout`` value that builds: a number in its span (``order`` a whole one)."""
    lo, hi = _LAYOUT_SPAN[k]
    ok = isinstance(v, int) if k == "order" else isinstance(v, (int, float))
    return ok and not isinstance(v, bool) and lo <= v <= hi


def layout_problems(layout):
    """Why a ``screen_layout`` cannot be built, as sentences (empty = fine). A key whose value is
    null is the same as a key not given."""
    if layout in (None, {}):
        return []
    if not isinstance(layout, dict):
        return ["its screen layout is not a set of numbers"]
    out = []
    given = {k for k, v in layout.items() if v is not None}
    from . import mode_boxes as MX                     # PAD-2507: Spike 3's boxes, beside the numbers
    out += MX.problems(layout)
    for k in sorted(given - set(MX.KEYS)):
        if k not in _LAYOUT_SPAN:
            out.append("its screen layout has %r, which is not one of %s" % (k, ", ".join(LAYOUT_KEYS)))
        elif not _layout_value_ok(k, layout[k]):
            lo, hi = _LAYOUT_SPAN[k]
            out.append("its screen layout's %s is %r, not a number from %s to %s"
                       % (k, layout[k], lo, hi))
    if ("words_x" in given) != ("words_y" in given):
        out.append("its screen layout gives the words' %s without their %s"
                   % (("x", "y") if "words_x" in given else ("y", "x")))
    return out


def clean_layout(layout):
    """The parts of a ``screen_layout`` that build (:func:`layout_problems` names the rest)."""
    if not isinstance(layout, dict):
        return {}
    out = {}
    for k in LAYOUT_KEYS:
        v = layout.get(k)
        if v is not None and _layout_value_ok(k, v):
            out[k] = int(v) if k == "order" else float(v)
    if ("words_x" in out) != ("words_y" in out):
        out.pop("words_x", None)
        out.pop("words_y", None)
    return out


def with_layout(screen, layout):
    """*screen* (:func:`form_screen` / :func:`code_screen`) placed as its ``screen_layout``
    says (PAD-323: laid out in the Scenes editor); a key it does not give stays as placed
    automatically, so a mode with none builds exactly as before."""
    lay = clean_layout(layout)
    if not lay:
        return screen
    out = dict(screen)
    for k in ("x", "y", "scale", "words_scale", "order"):
        if k in lay:
            out[k] = lay[k]
    if "words_x" in lay:
        out["words_at"] = (lay["words_x"], lay["words_y"])
    return out


def laid_out(screen, project, slug, spec, prof):
    """A mode's *screen* where its ``screen_layout`` puts it: its numbers, and on a title the runtime draws screens on
    (Spike 3, PAD-2507) its boxes (:mod:`.mode_boxes`)."""
    layout = getattr(spec, "screen_layout", None)
    out = with_layout(screen, layout)
    if not prof.drawn_screens:
        return out
    from . import mode_boxes as MX
    return MX.place(out, layout, MX.panel_of(spec), MX.timer_name(slug) if MX.has_clock(project, slug, spec) else "")


def line_laid_out(screen, layout, prof):
    """As :func:`laid_out`, for a line of words alone (``info_layout``, ``points_layout``)."""
    out = with_layout(screen, layout)
    if not prof.drawn_screens:
        return out
    from . import mode_boxes as MX
    return MX.place_line(out, layout)


def screen_place(art, words_at=None):
    """Where a mode's screen goes on the glass (PAD-314, Ales's Metallica picture): ``(x, y,
    words_at)`` for :func:`.scene_write.screen`. The generated 640x160 panel sits where it always
    has (360, 200: the band under the HUD's top row); any other picture is centred on that band's
    middle and kept on the glass, so a big picture of the player's own fills the screen from its
    top-left corner instead of running off it from the panel's. The words go under the picture as
    before unless that would put them below the glass, when they go on the picture's bottom band
    (``words_at`` given, as a code mode's ``words_on_art``, is kept)."""
    from .mode_hud import GLASS_W, GLASS_H
    h, w = (int(v) for v in np.asarray(art).shape[:2])
    cx, cy = 360.0 + 320.0, 200.0 + 80.0
    x = min(max(cx - w / 2.0, 0.0), max(GLASS_W - w, 0.0))
    y = min(max(cy - h / 2.0, 0.0), max(GLASS_H - h, 0.0))
    if words_at is None and y + h + 50.0 + 8.0 > GLASS_H:
        words_at = code_words_at(art)
    return float(x), float(y), words_at


def band_art(art, band=72):
    """``art`` (RGBA array) with its bottom *band* pixels darkened, a gradient to 85% black, as
    :func:`.code_modes.compose_art` gives a code mode's film frame: the words a form mode puts on
    a big picture of the player's own (PAD-314, Ales: "+1,000,000" never showed with a picture)
    read over any picture. A copy; the mode's PNG is untouched."""
    out = np.array(art, dtype=np.uint8, copy=True)
    h = out.shape[0]
    band = min(int(band), h // 2)
    for y in range(h - band, h):
        a = min(1.0, (y - (h - band)) / max(1.0, band * 0.35)) * 217 / 255.0
        out[y, :, :3] = np.round(out[y, :, :3].astype(np.float32) * (1.0 - a)).astype(np.uint8)
        out[y, :, 3] = np.maximum(out[y, :, 3], int(round(a * 255)))
    return out


def code_words_at(art):
    """Where a code mode's words go when its picture carries a band for them (``words_on_art``):
    14 px above the picture's bottom edge, so the text box (40 px above its line, 8 below) sits on
    the darkened band :func:`.code_modes.compose_art` gives the picture."""
    h = int(np.asarray(art).shape[0])
    return (20.0, float(h - 14))


def _code_screens(project, code, prof):
    """The screens of the project's code modes (:func:`code_screen`, laid out as each one's
    ``screen_layout`` says), for :func:`build`'s one pass over the HUD scene."""
    out = [laid_out(code_screen(project, slug, spec), project, slug, spec, prof)
           for slug, spec in code or () if spec.screen and prof.can("screen")]
    # PAD-547: a mode's info line, a screen of its own wherever the title's port puts one
    out += [line_laid_out(info_screen(MP.asset_names(slug), prof), getattr(spec, "info_layout", None), prof)
            for slug, spec in code or () if getattr(spec, "info_line", False) and prof.can("screen")]
    # PAD-1405: its bar meters and its screen fades, screens of their own (mode_meters.py)
    if prof.can("screen"):
        from . import mode_meters as MM
        for slug, spec in code or ():
            out += MM.meter_screens(slug, getattr(spec, "meters", None) or [])
        # the fades first, so every screen of the modes' is drawn over them
        out[:0] = [f for slug, spec in code or () for f in MM.fade_screens(slug, getattr(spec, "fades", None) or [])]
    # PAD-574: a words-alone screen's TOTAL, where the game's own modes put theirs; PAD-709: and its scored shots
    out += [s for slug, spec in code or ()
            if spec.screen and getattr(spec, "screen_style", "") == "words" and prof.can("screen")
            for s in total_screens(MP.asset_names(slug), prof)
            + [line_laid_out(points_screen(MP.asset_names(slug), prof), getattr(spec, "points_layout", None), prof)]]
    # PAD-1404: its menus, last: drawn over every other screen of the modes'
    if prof.can("screen"):
        from . import mode_menus as MN
        for slug, spec in code or ():
            out += MN.menu_screens(slug, getattr(spec, "menus", None) or [])
    return out


def _more_scene(project, forms, code, prof, stock):
    """PAD-707: the card's battle selection scene with the project's new monsters on it (form and code modes), or
    None when it has none."""
    from . import more_kaiju as MK
    try:
        return MK.scene(project, code, prof, forms, stock)
    except MK.MoreKaijuError as e:
        raise ModeAssetError(str(e))


def _add_code_clips(project, code_clips, edit, prof, out_dir, ffmpeg, result, made=None, frame=None):
    """The code modes' start clips into the bank (``edit``, a :class:`.video_bank.BankEdit`), after
    the form modes' (``PadMode_<slug>_Clip``), each made into the bank's format like a form mode's
    own video. ``made``: the clips :func:`make_clips` made; ``frame``: their size (the bank's when
    not given)."""
    for job, name in _code_clip_jobs(project, code_clips, frame or edit):
        path = edit.next_path()
        rel = "%s/scene.assets/%s" % (prof.lcd("bank"), path)
        local = os.path.join(out_dir, *rel.split("/"))
        os.makedirs(os.path.dirname(local), exist_ok=True)
        _place_clip(job, local, made, ffmpeg)
        result.files.append(rel)
        result.new_files.append(rel)
        edit.add(name, os.path.getsize(local), path)


@dataclass
class _Frame:
    """A clip's frame size, where the bank's parse would give it (PAD-562: :func:`.video_bank.clip_frame`)."""
    width: int
    height: int


def _build_grafted(project, prof, stock_hud, screens, clips, code_clips, out_dir, ffmpeg, result,
                   write, progress=None, stock_font=b""):
    """Item 164: every clip into a Video grafted into the HUD scene (:func:`scene_write.add_screens`
    ``clips``), each file at ``<hud>/scene.assets/<n>.asset``, and the screens in the same pass."""
    if not ffmpeg:
        raise ModeAssetError("building a clip needs ffmpeg, and none was found")
    frame = _Frame(*SW.video_size(stock_hud))
    todo = []
    for slug, spec in clips:
        todo.append((_first_clip_job(project, slug, spec, frame), MP.asset_names(slug)["clip"]))
        second = _second_clip_job(project, slug, spec, frame)
        if second is not None:
            todo.append((second, MP.second_clip_name(slug)))
    todo += _code_clip_jobs(project, code_clips, frame)
    made, scratch = make_clips([job for job, _name in todo], ffmpeg, progress=progress)
    entries = []
    try:
        for n, (job, name) in enumerate(todo, 1):
            path = "%d.asset" % n
            rel = "%s/scene.assets/%s" % (prof.lcd("hud"), path)
            local = os.path.join(out_dir, *rel.split("/"))
            os.makedirs(os.path.dirname(local), exist_ok=True)
            _place_clip(job, local, made, ffmpeg)
            result.files.append(rel)
            result.new_files.append(rel)
            entries.append((name, path, os.path.getsize(local)))
    finally:
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)
    hud, _infos = SW.add_screens(stock_hud, screens, clips=entries, font_source=stock_font)
    write("%s/scene.radium" % prof.lcd("hud"), hud)
