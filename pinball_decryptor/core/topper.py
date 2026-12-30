"""The topper screen (PAD-2669): a page for a screen on top of the machine that plays the user's clips with the game.

:class:`Moments` makes moments (a game or a mode starts, a game is over, a new high score) out of the score feeds' posts,
:class:`Topper` knows which clip each one has, and :func:`convert` makes a clip out of a video or a picture. The page is
static/live/topper.*, served by core/phone_page.py; webui/live_host.py is the app's side.

The clips are copies in a folder of the app's own, in one format every browser plays, under names made up here: the page
asks for a clip by its id, never by a path, and a file that is moved or deleted later is not missed."""

import os
import re
import secrets
import subprocess
import sys
import threading
import time

from .league import base_game, title_of
from .phone_page import _scores, _whole, _words

#: the moments with one clip each; "mode" has one for each mode
WHATS = ("wait", "start", "over", "high")
#: a set of clips for every game that has none of its own
ANY = ""
VIDEO_TYPES = "*.mp4 *.m4v *.mov *.mkv *.avi *.webm *.wmv *.mpg *.mpeg *.ts *.m2ts *.flv *.ogv *.gif"
PICTURE_TYPES = "*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff"
FILES = {"video": (".mp4", "video/mp4"), "picture": (".jpg", "image/jpeg")}
THUMB = "-small.jpg"
MOST_SIZE, MOST_PICTURE = 1920, 2560
#: a moving GIF is repeated until it is this long: most are a second or two
GIF_SECONDS = 4.0
#: a game sent twice in this many seconds is one start
SAME_START = 10.0
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


# ------------------------------------------------------------------------------------------------ what happened
class Moments:
    """The last things that happened on every machine. Safe to use from any thread.

    Not every feed sends everything: one only sends each finished game's report, one never says that initials were put in.
    So a game is over by its ``game_end`` or its report, and a high score comes from the machine or, where it can't say,
    from *beat* (this app's champion was beaten); each counts once a game."""

    MOST = 20
    MOST_MACHINES = 32

    def __init__(self, clock=time.monotonic):
        self._clock, self._lock = clock, threading.Lock()
        self._run, self._n = secrets.token_hex(4), 0       # an app that was restarted starts a new row of ids
        self._list, self._games, self._tells = [], {}, {}

    def asked(self, address, mode):
        """The machine at *address* asked for the champions' photos: one with ``table`` posts its new high scores."""
        with self._lock:
            self._bound(self._tells)[address] = mode == "table"

    def _bound(self, known):
        while len(known) >= self.MOST_MACHINES:
            del known[next(iter(known))]
        return known

    def _add(self, address, what, game, mode="", clip=None):
        self._n += 1
        self._list = self._list[1 - self.MOST:] + [
            {"id": "%s-%d" % (self._run, self._n), "at": self._clock(), "machine": address, "what": what, "game": game,
             "mode": mode, "clip": clip}]

    def show(self, clip):
        """Someone in the app wants to see *clip* on the screens now."""
        with self._lock:
            self._add("", "try", "", clip=clip)

    def heard(self, address, doc, beat=False):
        """One post the server's ScoreBoard took."""
        event, number = doc.get("event"), _whole(doc.get("game_number"), 2 ** 63)
        game, mode = title_of(_words(doc.get("game"))), _words(doc.get("mode"), 80)
        with self._lock:
            now = self._clock()
            g = self._games.get(address)
            if g is None:
                g = self._bound(self._games)[address] = {"number": "", "started": None, "over": True, "high": None, "scores": None}
            if event == "game_start":
                if not g["over"] and g["number"] == number and g["started"] is not None and now - g["started"] < SAME_START:
                    return
                g.update(number=number, started=now, over=False, high=None, scores=None)
                self._add(address, "start", game)
            elif event == "high_score":
                self._high(address, g, number, game)
            elif event == "game_end" or not event:
                self._ended(address, g, number, game, _scores(doc.get("scores")), report=not event)
                if beat and not self._tells.get(address):
                    self._high(address, g, number, game)
            elif event not in ("player_score", "mode_end"):
                if g["number"] != number:                   # its start was not heard
                    g.update(number=number, started=None, over=False, high=None, scores=None)
                if event == "mode_start" and mode and not g["over"]:
                    self._add(address, "mode", game, mode)

    def _high(self, address, g, number, game):
        if g["high"] != (number,):
            g["high"] = (number,)
            self._add(address, "high", game)

    def _ended(self, address, g, number, game, scores, report):
        if g["over"]:
            # the report after the end; or, from a feed that sends nothing else, the next game's
            if g["number"] == number and (not report or g["scores"] in (None, scores)):
                g["scores"] = scores
                return
            g["high"] = None
        elif g["number"] != number and report:
            return                                          # an earlier game's, sent late: another one is being played
        g.update(number=number, over=True, scores=scores if report else None)
        if g["high"] != (number,):                          # else the high score is on the screen already
            self._add(address, "over", game)

    def view(self, machine="", within=30.0):
        """What happened lately on *machine* ('' every one), the newest last, with its age in seconds."""
        with self._lock:
            now = self._clock()
            return [dict(m, age=round(now - m["at"], 2)) for m in self._list
                    if now - m["at"] < within and (not machine or m["machine"] in ("", machine))]


# ------------------------------------------------------------------------------------------------ the clips
def _clip(value):
    """One kept clip, or None when the file has something else there."""
    if not isinstance(value, dict) or value.get("kind") not in FILES or not isinstance(value.get("id"), str) \
            or not re.fullmatch(r"[0-9a-f]{16}", value["id"]):
        return None
    seconds = value.get("seconds")
    return {"id": value["id"], "kind": value["kind"], "name": _words(value.get("name"), 120),
            "seconds": seconds if isinstance(seconds, (int, float)) and 0 <= seconds < 1e6 else 0}


def _same_mode(kept, sent):
    """The runtimes cut a mode's name to what their post has room for: 39 bytes on Stern, 63 elsewhere."""
    kept, sent = kept.casefold(), sent.rstrip("\ufffd").casefold()
    return kept == sent or len(sent.encode("utf-8")) >= 36 and kept.startswith(sent)


class Topper:
    """Which clip each moment has, for every game (:data:`ANY`) and for one game. Safe to use from any thread."""

    MOST_GAMES, MOST_MODES = 40, 60

    def __init__(self, folder, known=None, clock=time.monotonic):
        self.folder, self.moments = folder, Moments(clock)
        self._lock = threading.RLock()
        self.machine, self.sound = "", False
        self._sets = {}                                     # game -> {"clips": {what: clip}, "modes": {name: clip}}
        self._games = {}                                    # game -> {"title", "modes": the names it posted}
        self._of = {}                                       # a machine's address -> its game, the last heard last
        if isinstance(known, dict):
            self._read(known)

    def _read(self, known):
        def of(value, kind):
            return value if isinstance(value, kind) else kind()
        self.machine, self.sound = _words(known.get("machine")), known.get("sound") is True
        for key, s in of(known.get("sets"), dict).items():
            clips = {w: _clip(of(of(s, dict).get("clips"), dict).get(w)) for w in WHATS}
            modes = {_words(n, 80): _clip(c) for n, c in of(of(s, dict).get("modes"), dict).items()}
            self._sets[key] = {"clips": {w: c for w, c in clips.items() if c}, "modes": {n: c for n, c in modes.items() if n and c}}
        for key, g in of(known.get("games"), dict).items():
            if _words(of(g, dict).get("title")):
                self._games[key] = {"title": _words(g["title"]),
                                    "modes": [m for m in (_words(n, 80) for n in of(g.get("modes"), list)) if m][:self.MOST_MODES]}
        self._of = {a: k for a, k in of(known.get("of"), dict).items() if k in self._games}

    def keep(self):
        with self._lock:
            return {"machine": self.machine, "sound": self.sound, "of": dict(self._of),
                    "sets": {k: {"clips": dict(s["clips"]), "modes": dict(s["modes"])} for k, s in self._sets.items()},
                    "games": {k: {"title": g["title"], "modes": list(g["modes"])} for k, g in self._games.items()}}

    # ---- what the machines post
    def heard(self, address, doc, beat=False):
        """True when there is something new to keep: a game, or a mode of one."""
        self.moments.heard(address, doc, beat)
        title = base_game(_words(doc.get("game")))
        if not title:
            return False
        key, mode = title_of(title), _words(doc.get("mode"), 80) if doc.get("event") == "mode_start" else ""
        with self._lock:
            changed = key not in self._games or self._of.get(address) != key
            g = self._games.setdefault(key, {"title": title, "modes": []})
            if mode and mode not in g["modes"]:
                g["modes"] = (g["modes"] + [mode])[-self.MOST_MODES:]
                changed = True
            self._of.pop(address, None)
            self._of[address] = key
            while len(self._of) > Moments.MOST_MACHINES:
                del self._of[next(iter(self._of))]
            if len(self._games) > self.MOST_GAMES:          # one that is gone from the room, with no clips
                gone = next((k for k in self._games if k != key and k not in self._sets), None)
                if gone is not None:
                    del self._games[gone]
                    self._of = {a: k for a, k in self._of.items() if k != gone}
            return changed

    # ---- the page
    def _find(self, game, what, mode=""):
        for key in dict.fromkeys((game, ANY)):
            s = self._sets.get(key) or {"clips": {}, "modes": {}}
            clip = s["clips"].get(what) if what != "mode" else s["modes"].get(mode) or next(
                (c for n, c in s["modes"].items() if _same_mode(n, mode)), None)
            if clip:
                return clip
        return None

    def _ref(self, clip):
        try:
            size = os.path.getsize(self._file(clip))
        except OSError:
            return None
        return {"id": clip["id"], "kind": clip["kind"], "size": size}

    def shown(self, machine=""):
        """What the page plays: the waiting clip, what just happened, and every clip it may need (to fetch them ahead)."""
        with self._lock:
            game = self._of.get(machine, ANY) if machine else next(reversed(self._of.values()), ANY)
            wait, happened = self._find(game, "wait"), []
            for m in self.moments.view(machine):
                clip = m["clip"] or self._find(m["game"], m["what"], m["mode"])
                ref = clip and self._ref(clip)
                if ref:
                    happened.append({"id": m["id"], "age": m["age"], "clip": ref})
            ahead = [self._find(game, w) for w in WHATS]
            for key in dict.fromkeys((game, ANY)):
                ahead += (self._sets.get(key) or {"modes": {}})["modes"].values()
            refs = {c["id"]: self._ref(c) for c in ahead if c}
            return {"wait": wait and refs[wait["id"]], "moments": happened, "ahead": [r for r in refs.values() if r],
                    "sound": self.sound, "any": bool(self._all())}

    def _all(self):
        return {c["id"]: c for s in self._sets.values() for c in (*s["clips"].values(), *s["modes"].values())}

    def _file(self, clip):
        return os.path.join(self.folder, clip["id"] + FILES[clip["kind"]][0])

    def file(self, one):
        """``(path, its type)`` of the clip with the id *one*, or None."""
        with self._lock:
            clip = self._all().get(one)
            return (self._file(clip), FILES[clip["kind"]][1]) if clip else None

    # ---- the app
    def games(self):
        """``[(key, title)]`` of the games that posted or have clips of their own."""
        with self._lock:
            return sorted(((k, g["title"]) for k, g in self._games.items()), key=lambda g: g[1].casefold())

    def clips(self, key):
        """``({what: clip}, {mode: clip})`` of the set *key*."""
        with self._lock:
            s = self._sets.get(key) or {"clips": {}, "modes": {}}
            return dict(s["clips"]), dict(s["modes"])

    def modes(self, key):
        """The names of the modes *key* posted; with :data:`ANY` those of every game."""
        with self._lock:
            of = self._games.values() if key == ANY else [self._games[key]] if key in self._games else []
            return list(dict.fromkeys(n for g in of for n in g["modes"]))

    def put(self, key, what, mode, clip):
        """*clip* (None: no clip) for a moment of the set *key*."""
        with self._lock:
            s = self._sets.setdefault(key, {"clips": {}, "modes": {}})
            where, name = (s["modes"], mode) if what == "mode" else (s["clips"], what)
            old = where.pop(name, None)
            if clip:
                where[name] = clip
            if not s["clips"] and not s["modes"]:
                del self._sets[key]
            if old and old["id"] not in self._all():
                self._remove([old["id"]])

    def _remove(self, ids):
        for one in ids:
            for end in (".mp4", ".jpg", THUMB):
                try:
                    os.remove(os.path.join(self.folder, one + end))
                except OSError:                             # not there, or a screen is reading it: sweep() next time
                    pass

    def sweep(self):
        """As the app starts: files no moment has any more, and what an app that was closed left half made."""
        try:
            names = os.listdir(self.folder)
        except OSError:
            return
        with self._lock:
            used = set(self._all())
        for name in names:
            path = os.path.join(self.folder, name)
            if re.match(r"[0-9a-f]{16}(\.|-)", name) and name[:16] not in used:
                try:
                    if time.time() - os.path.getmtime(path) > 3600:         # else a second window may be making it
                        os.remove(path)
                except OSError:
                    pass


# ------------------------------------------------------------------------------------------------ making one
class ClipError(Exception):
    """Why a file can't be used, said for the person at the computer."""


NOT_READ = "This file can't be read as a video or a picture."
NOT_MADE = "This file could not be turned into a clip."
NO_ROOM = "There is not enough room on this computer's drive for the clip."


def convert(src, folder, progress=None, cancel=None):
    """Make a clip of the video or picture *src* in *folder*; *progress(percent)*, *cancel()*. The clip, or None when it
    was cancelled. Raises :class:`ClipError`."""
    one = secrets.token_hex(8)
    try:
        os.makedirs(folder, exist_ok=True)
        made = _picture(src, folder, one) or _video(src, folder, one, progress, cancel)
    except OSError as e:
        raise ClipError(NO_ROOM if getattr(e, "errno", 0) == 28 else NOT_MADE) from e
    finally:
        for name in ("%s.part.mp4" % one, "%s.part.jpg" % one):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass
    return made and dict(made, id=one, name=os.path.basename(src))


def _picture(src, folder, one):
    """The clip of a still picture; None when *src* is not one."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        with Image.open(src) as im:
            if getattr(im, "n_frames", 1) > 1 and im.format in ("GIF", "PNG"):
                return None
            if getattr(im, "is_animated", False) and im.format == "WEBP":
                raise ClipError("A moving WebP picture can't be used. Save it as a GIF or a video first.")
            im = ImageOps.exif_transpose(im)
            im.thumbnail((MOST_PICTURE, MOST_PICTURE))
            im = im.convert("RGBA")
            flat = Image.new("RGB", im.size)
            flat.paste(im, mask=im.getchannel("A"))
    except UnidentifiedImageError:
        return None
    except (Image.DecompressionBombError, SyntaxError, ValueError) as e:
        raise ClipError(NOT_READ) from e
    part = os.path.join(folder, one + ".part.jpg")
    flat.save(part, "JPEG", quality=90)
    os.replace(part, os.path.join(folder, one + ".jpg"))
    flat.thumbnail((320, 320))
    flat.save(os.path.join(folder, one + THUMB), "JPEG", quality=85)
    return {"kind": "picture", "seconds": 0}


def _video(src, folder, one, progress, cancel):
    from .audio import find_ffmpeg
    from .video import detect_video_info
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise ClipError("Making a clip needs ffmpeg, which was not found on this computer.")
    info = detect_video_info(src)
    if info is None or not info.width or not info.height:
        raise ClipError(NOT_READ)
    gif = src.lower().endswith(".gif")
    # the shape as it is meant to be seen, no more than 1920 either way, even sides
    look = ("scale='iw*if(gt(sar,0),sar,1)':ih,scale='min(%d,iw)':'min(%d,ih)':force_original_aspect_ratio=decrease,"
            "scale='max(2,trunc(iw/2)*2)':'max(2,trunc(ih/2)*2)',setsar=1" % (MOST_SIZE, MOST_SIZE))
    if gif:
        look = "format=rgba,premultiply=inplace=1," + look  # what is see-through is black
    if gif or info.fps > 30.5:
        look += ",fps=30"
    seconds, before = info.duration or 0.0, []
    if gif and 0 < seconds < GIF_SECONDS:
        times = int(-(-GIF_SECONDS // seconds))
        before, seconds = ["-stream_loop", str(times - 1)], seconds * times
    part = os.path.join(folder, one + ".part.mp4")
    out = _run([ffmpeg, "-hide_banner", "-v", "error", "-nostdin", "-y", "-progress", "pipe:1", *before, "-i", src,
                "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn", "-map_metadata", "-1", "-vf", look, "-pix_fmt", "yuv420p",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-maxrate", "12M", "-bufsize", "24M", "-g", "60",
                "-c:a", "aac", "-b:a", "160k", "-ac", "2", "-movflags", "+faststart", part], seconds, progress, cancel)
    if out is None:
        return None
    made = detect_video_info(part) if out == 0 else None
    if made is None or not made.width:
        raise ClipError(NOT_MADE)
    seconds = made.duration or seconds
    subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-y", "-ss", "%.2f" % min(seconds / 3, 3.0), "-i", part, "-frames:v", "1",
                    "-vf", "scale=320:-2", "-update", "1", os.path.join(folder, one + THUMB)], creationflags=_FLAGS,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60, check=False)
    os.replace(part, os.path.join(folder, one + ".mp4"))
    return {"kind": "video", "seconds": round(seconds, 2)}


def _run(args, seconds, progress, cancel):
    """ffmpeg's exit code, or None when it was cancelled."""
    proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                            creationflags=_FLAGS)
    try:
        for line in proc.stdout:                            # a few lines twice a second
            if cancel and cancel():
                return None
            got = re.match(r"out_time_us=(\d+)", line)
            if got and seconds and progress:
                progress(min(99, int(int(got.group(1)) / 1e4 / seconds)))
        return proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()
