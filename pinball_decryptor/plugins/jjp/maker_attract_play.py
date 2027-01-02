"""PAD-2371: the attract mode of a JJP, Spooky or Pinball Brothers game for the Attract tab's Play.

These makers' own attract screens are drawn by the game's code, so the app cannot show them. What the owner put in is
all there to show: :class:`Preview` plays a round of it (:mod:`...core.attract_play` lays it out, the same timeline
Stern's page plays), after a card that stands in for the time the game's own attract is up. Text cards are drawn as the
runtimes draw them (tools/jjp_emu/jjp_attract.c at_draw: white lines centred on black)."""

import hashlib
import os
import subprocess

from ...core import attract_play

#: what the pictures are drawn at
SHOWN = (960, 540)
#: how long the stand-in for the game's own attract is held: its real time is written on it
HELD = 4.0
#: the clips the page plays as they are; any other is made into an mp4 for the preview
PLAYS = ("mp4", "m4v", "webm")
#: the stand-in is drawn as a dot-matrix display of this many dots
DOTS = (192, 108)
_AMBER, _OFF = (255, 150, 30), (38, 22, 8)


def time_words(seconds):
    """60 -> "60 s", 600 -> "10 min"."""
    seconds = int(seconds)
    return "%d min" % (seconds // 60) if seconds >= 120 and seconds % 60 == 0 else "%d s" % seconds


def _length(path):
    from ..stern.attract_items import clip_seconds
    try:
        return clip_seconds(path)
    except Exception:                                   # noqa: BLE001 - a clip nobody can read has no length
        return 0.0


class Preview:
    """*folder*: the title's mode folder. *read*: what :func:`.maker_attract.read` gave. *out*: a scratch folder."""

    def __init__(self, folder, out):
        self.folder, self.out = folder, out
        self.items, self.every = [], 60
        self._lengths = {}                              # clip file -> (its time and size, seconds)

    def take(self, read):
        self.items, self.every = list(read["items"]), read["every"]

    def _path(self, name):
        """A file of the mode folder, or ""."""
        p = os.path.join(self.folder, os.path.basename(name or ""))
        return p if name and os.path.isfile(p) else ""

    def _seconds(self, path):
        st = os.stat(path)
        mark = (st.st_mtime_ns, st.st_size)
        if self._lengths.get(path, (None,))[0] != mark:
            self._lengths[path] = (mark, _length(path))
        return self._lengths[path][1]

    def steps(self):
        """One round: the game's own attract, then the items the runtime plays (it leaves out a line it cannot read)."""
        mine = []
        for i, it in enumerate(self.items):
            if it.get("problem"):
                continue
            step = {"key": "i%d" % i, "kind": "own", "item": i, "file": "", "seconds": float(it["seconds"] or 6),
                    "name": it["file"] or (it["text"].split("\n")[0] if it["text"] else "Text card")}
            path = self._path(it["file"])
            if self._path(it.get("sound_file")):        # PAD-2836: heard with it
                step["sound"] = self._path(it["sound_file"])
            if it["kind"] == "clip":
                long = self._seconds(path) if path else 0
                asked = float(it["seconds"] or 0)
                step["seconds"] = min(asked, long) if asked and long else asked or long or attract_play.FILM_SECONDS
                if path:                                # a film the page asks for by name: some have to be made playable
                    step.update(kind="film", films=[[it["file"]]])
            mine.append(step)
        if not mine:
            return []
        return [{"key": "a0", "kind": "slide", "seconds": min(HELD, float(self.every)), "real": self.every,
                 "name": "The game's own attract"}] + mine

    def rounds(self):
        steps = self.steps()
        return attract_play.rounds(steps) if steps else []

    def _file(self, mark, ext):
        return os.path.join(self.out, "m%s.%s" % (hashlib.sha1(repr(mark).encode("utf-8", "replace")).hexdigest()[:16],
                                                  ext))

    def picture(self, key):
        """The picture of step *key* as a PNG file, or ""."""
        if key == "a0":
            out = self._file(("own", self.every), "png")
            if not os.path.isfile(out):
                stand_in(["THE GAME'S", "OWN ATTRACT"], time_words(self.every).upper()).save(out)
            return out
        n = int(key[1:])
        if n >= len(self.items):
            return ""
        it = self.items[n]
        if it["kind"] == "text":
            out = self._file(("text", it["text"]), "png")
            if not os.path.isfile(out):
                text_card(it["text"].split("\n")).save(out)
            return out
        path = self._path(it["file"])
        if it["kind"] != "picture" or not path:
            return ""
        out = self._file((path, os.path.getmtime(path)), "png")
        if not os.path.isfile(out):
            from PIL import Image
            try:
                with Image.open(path) as im:
                    im = im.convert("RGBA")
                    k = min(SHOWN[0] / im.width, SHOWN[1] / im.height)
                    im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))))
                    card = Image.new("RGB", SHOWN)
                    card.paste(im, ((SHOWN[0] - im.width) // 2, (SHOWN[1] - im.height) // 2), im)
                    card.save(out)
            except Exception:                           # noqa: BLE001 - the page shows the file's name
                return ""
        return out

    def clip(self, name):
        """The clip *name* of the mode folder as a file the page can play, or ""."""
        path = self._path(name)
        if not path or path.rsplit(".", 1)[-1].lower() in PLAYS:
            return path
        out = self._file((path, os.path.getmtime(path)), "mp4")
        if os.path.isfile(out):
            return out
        from ...core import audio
        ffmpeg = audio.find_ffmpeg()
        if not ffmpeg:
            return ""
        part = out + ".part.mp4"
        r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", path, "-an",
                            "-vf", "scale='min(%d,iw)':-2" % SHOWN[0], "-c:v", "libx264", "-pix_fmt", "yuv420p",
                            "-preset", "veryfast", "-crf", "24", "-movflags", "+faststart", part],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0 or not os.path.isfile(part):
            return ""
        os.replace(part, out)
        return out


def text_card(lines):
    """A text card as the runtimes draw it: each line as big as its band and the screen's width let it be."""
    from PIL import Image, ImageDraw, ImageFont
    from ...core.video_mode.fonts import STAND_IN_FACE
    w, h = SHOWN
    img = Image.new("RGB", SHOWN)
    d = ImageDraw.Draw(img)
    band = h * 0.8 / max(3, len(lines))
    top = (h - band * len(lines)) / 2
    for k, line in enumerate(lines):
        size = max(8, int(band * 0.76))
        while size > 8 and d.textlength(line, font=ImageFont.truetype(STAND_IN_FACE, size)) > w * 0.88:
            size -= 2
        d.text((w / 2, top + (k + 0.5) * band), line, font=ImageFont.truetype(STAND_IN_FACE, size),
               fill=(255, 255, 255), anchor="mm")
    return img


def stand_in(lines, foot):
    """The game's own attract, which the app cannot draw: said in the lit dots of a dot-matrix display."""
    from PIL import Image, ImageDraw, ImageFont
    w, h = DOTS
    dots = Image.new("1", DOTS)
    font = ImageFont.load_default_imagefont()

    def put(text, y, k):
        box = font.getbbox(text)
        word = Image.new("1", (box[2], box[3]))
        ImageDraw.Draw(word).text((0, 0), text, font=font, fill=1)
        word = word.resize((word.width * k, word.height * k), Image.NEAREST)
        dots.paste(word, ((w - word.width) // 2, y))

    for n, line in enumerate(lines):
        put(line, 16 + n * 24, 2)
    put(foot, 78, 1)
    d = ImageDraw.Draw(dots)
    d.rectangle((3, 3, w - 4, h - 4), outline=1)
    step = SHOWN[0] // w
    big = Image.new("RGB", SHOWN)
    d = ImageDraw.Draw(big)
    px = dots.load()
    for y in range(h):
        for x in range(w):
            d.rectangle((x * step + 1, y * step + 1, x * step + step - 1, y * step + step - 1),
                        fill=_AMBER if px[x, y] else _OFF)
    return big
