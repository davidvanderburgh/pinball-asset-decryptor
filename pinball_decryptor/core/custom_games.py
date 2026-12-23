"""Custom games (PAD-2287): a finished game its creator put a name, a picture and a page to.

People mostly pass a whole card image around, and an image says nothing about itself.  A creator
registers the game here, and what they typed travels two ways:

* a ``.padgame`` file (:func:`write_file`): a small zip of ``game.json`` and ``picture.jpg``, for
  every maker.  It can go beside the image, or on its own into a Discord post;
* a label in the image itself (:func:`stamp`), where there is room for one: the 1 KB after the last
  partition of an MBR card image, which every Stern card image has and leaves empty.  No partition
  holds it, so the machine never reads it, and it goes along on every copy.  It is written only over
  zeros or over an earlier label, and never makes the file longer.  The picture is in it as a small
  dot-matrix one.

Whoever opens such an image, or the file, gets the game on their own shelf (:class:`Shelf`, kept
beside settings.json).

PAD hosts no game and downloads none.  A game may name one web page, opened in the browser;
:func:`page_refusal` turns down anything that is the download itself.

What a file or a label says comes from a stranger: every text is cut to length and to one line, and
a picture is drawn again before it is kept.  No UI in here; the page is ``webui/shellx_games.py``.
"""

import io
import json
import os
import re
import struct
import threading
import urllib.parse
import uuid
import zipfile
import zlib

from . import config

EXT = ".padgame"
FORMAT = 1
MAX_FILE = 3 * 1024 * 1024
MAX_JSON = 64 * 1024
PICTURE = (960, 540)                    #: the most a kept picture measures
MAX_PIXELS = 40 * 1000 * 1000
#: a project's own registration, in its folder
PROJECT_FILE = ".custom-game" + EXT

#: what a record holds, and how long each may be
FIELDS = {"title": 80, "creator": 60, "version": 20, "about": 600, "page": 300,
          "maker": 30, "era": 20, "base": 120}

_ID = re.compile(r"[a-z0-9][a-z0-9-]{5,60}\Z")


class GameError(Exception):
    """Something the user should read as it is."""


# ---- a record -----------------------------------------------------------------------------------
def _text(v, most):
    if not isinstance(v, str):
        return ""
    v = "".join(c if c.isprintable() else " " for c in v)
    return " ".join(v.split())[:most].strip()


def new_id(title):
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:32].strip("-")
    return "%s-%s" % (slug or "game", uuid.uuid4().hex[:8])


_DOWNLOADS = (".raw", ".img", ".iso", ".zip", ".7z", ".rar", ".gz", ".xz", ".tar", ".zst", ".upd", ".fun",
              ".pkg", ".exe", ".msi", ".dmg", ".bin", ".torrent", ".spk", ".apk", ".padgame")
#: places that hand over a file, not a page about a game
_FILE_HOSTS = ("drive.google.com", "drive.usercontent.google.com", "dropbox.com", "dropboxusercontent.com",
               "mega.nz", "mega.io", "mediafire.com", "wetransfer.com", "we.tl", "1fichier.com", "gofile.io",
               "pixeldrain.com", "1drv.ms", "onedrive.live.com", "cdn.discordapp.com",
               "media.discordapp.net", "swisstransfer.com", "terabox.com", "krakenfiles.com")


def page_refusal(url):
    """Why *url* cannot be a game's page, or ``""``.  No page at all is fine."""
    if not url:
        return ""
    try:
        got = urllib.parse.urlsplit(url)
        host = (got.hostname or "").lower()
        plain = not (got.username or got.password or got.port)
    except ValueError:
        host, plain = "", False
        got = None
    if (got is None or got.scheme.lower() != "https" or not plain
            or not re.fullmatch(r"([a-z0-9-]+\.)+[a-z][a-z0-9-]+", host)
            or any(c.isspace() or c in "\"'<>\\`" or ord(c) < 32 for c in url)):
        return "The page must be a full web address that starts with https://"
    path = urllib.parse.unquote(got.path).lower().rstrip("/")
    query = urllib.parse.unquote(got.query).lower()
    if (path.endswith(_DOWNLOADS) or any(host == h or host.endswith("." + h) for h in _FILE_HOSTS)
            or "export=download" in query or "/releases/download/" in path
            or (host == "archive.org" and path.startswith("/download"))):
        return ("Link to a page about the game, such as its Pinside or Discord post, "
                "not to the download itself.")
    return ""


def clean(raw):
    """A record, checked, or a :class:`GameError`.  A page that is not allowed is left out."""
    if not isinstance(raw, dict):
        raise GameError("This is not a custom game's description.")
    gid = raw.get("id")
    if not isinstance(gid, str) or not _ID.match(gid):
        raise GameError("This custom game has no id.")
    out = {"id": gid}
    for k, most in FIELDS.items():
        out[k] = _text(raw.get(k), most)
    out["maker"], out["era"] = out["maker"].lower(), out["era"].lower()
    if not out["title"] or not out["creator"]:
        raise GameError("A custom game needs a title and a creator.")
    if page_refusal(out["page"]):
        out["page"] = ""
    return out


# ---- pictures -----------------------------------------------------------------------------------
def make_picture(data):
    """JPEG bytes no larger than :data:`PICTURE`, drawn again from *data* (a picture's bytes), or a
    :class:`GameError`."""
    from PIL import Image, ImageOps
    try:
        im = Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP", "BMP", "GIF"))
        if im.width * im.height > MAX_PIXELS:
            raise GameError("That picture is too large. Use one under 40 megapixels.")
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
            im = im.convert("RGBA")
            back = Image.new("RGBA", im.size, (0, 0, 0, 255))
            im = Image.alpha_composite(back, im)
        im = im.convert("RGB")
        im.thumbnail(PICTURE)
        out = io.BytesIO()
        im.save(out, "JPEG", quality=85)
        return out.getvalue()
    except GameError:
        raise
    except Exception:                                   # noqa: BLE001 - whatever Pillow says of a bad file
        raise GameError("PAD could not read that picture. Use a JPG or PNG file.")


def make_dots(picture, width, height):
    """*picture* (JPEG bytes) as a dot-matrix one of four shades: two bits a dot, row by row."""
    from PIL import Image, ImageOps
    im = Image.open(io.BytesIO(picture)).convert("L")
    im = ImageOps.autocontrast(ImageOps.fit(im, (width, height)), cutoff=2)
    ramp = Image.new("P", (1, 1))
    ramp.putpalette([v for g in (0, 85, 170, 255) for v in (g, g, g)] + [0] * (252 * 3))
    px = im.convert("RGB").quantize(palette=ramp, dither=Image.Dither.NONE).tobytes()
    px = bytes(min(p, 3) for p in px)
    return bytes(px[i] << 6 | px[i + 1] << 4 | px[i + 2] << 2 | px[i + 3] for i in range(0, len(px), 4))


# ---- the .padgame file --------------------------------------------------------------------------
def write_file(path, rec, picture=b""):
    """Write *rec* and its *picture* (JPEG bytes) to a ``.padgame`` at *path*."""
    rec = dict(clean(rec), format=FORMAT)
    tmp = "%s.%s.part" % (path, uuid.uuid4().hex[:6])
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("game.json", json.dumps(rec, indent=1, ensure_ascii=False))
            if picture:
                zf.writestr("picture.jpg", picture)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return path


def read_file(path):
    """``(record, picture bytes or b"")`` of a ``.padgame``, or a :class:`GameError`."""
    try:
        if os.path.getsize(path) > MAX_FILE:
            raise GameError("This file is too large to be a custom game's description.")
        with zipfile.ZipFile(path) as zf:
            def _member(name, most):
                try:
                    info = zf.getinfo(name)
                except KeyError:
                    return b""
                if info.file_size > most:
                    raise GameError("This file is too large to be a custom game's description.")
                with zf.open(info) as f:
                    return f.read(most)
            raw = json.loads(_member("game.json", MAX_JSON).decode("utf-8"))
            pic = _member("picture.jpg", MAX_FILE)
    except GameError:
        raise
    except Exception:                                   # noqa: BLE001 - not a zip, damaged, encrypted...
        raise GameError("PAD could not read this custom game file.")
    if isinstance(raw, dict) and isinstance(raw.get("format"), int) and raw["format"] > FORMAT:
        raise GameError("This custom game file needs a newer version of PAD.")
    rec = clean(raw)
    if pic:
        try:
            pic = make_picture(pic)
        except GameError:
            pic = b""
    return rec, pic


def beside(image):
    """Where the ``.padgame`` of *image* goes: the same name beside it."""
    return os.path.splitext(image)[0] + EXT


# ---- the label in an image ----------------------------------------------------------------------
LABEL = 1024
_MAGIC = b"PADGAME\x01"
_HEAD = struct.Struct("<8sIHBBH")       # magic, crc of the rest, text's length, dots' width, height, length
_DOTS = ((64, 36), (48, 27), (32, 18))
_ABOUTS = (600, 300, 160, 80, 0)


def label_place(path):
    """The offset of *path*'s 1 KB for a label, or ``None``: the end of its last partition, in an
    image with an MBR of its own (not a GPT's) that has that much file left."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            mbr = f.read(512)
    except OSError:
        return None
    if len(mbr) < 512 or mbr[510:] != b"\x55\xaa":
        return None
    end = 0
    for i in range(4):
        part = mbr[446 + 16 * i:462 + 16 * i]
        start, count = struct.unpack("<II", part[8:])
        if part[0] not in (0, 0x80) or part[4] == 0xEE:
            return None
        if part[4]:
            if not start or not count:
                return None
            end = max(end, (start + count) * 512)
    return end if end and end + LABEL <= size else None


def _pack(rec, picture):
    """The label's 1 KB: the page and the names always, then as much of the rest as fits."""
    dots = []
    if picture:
        for w, h in _DOTS:
            dots.append((w, h, zlib.compress(make_dots(picture, w, h), 9)))
    dots.append((0, 0, b""))
    room = LABEL - _HEAD.size
    # a short description is worth more than the picture, a long one is not
    for about in (160, 80, 0):
        short = dict(rec, about=_cut(rec["about"], about))
        text = _json(short)
        for w, h, d in dots:
            if len(text) + len(d) > room or (not d and len(dots) > 1):
                continue
            # what is left over goes to a longer description
            for longer in _ABOUTS:
                if longer <= about:
                    break
                more = _json(dict(rec, about=_cut(rec["about"], longer)))
                if len(more) + len(d) <= room:
                    text = more
                    break
            return _seal(text, w, h, d)
    for about in _ABOUTS:
        text = _json(dict(rec, about=_cut(rec["about"], about)))
        if len(text) <= room:
            return _seal(text, 0, 0, b"")
    raise GameError("The game's details are too long to fit in the image.")


def _cut(text, most):
    if len(text) <= most:
        return text
    return text[:most - 1].rsplit(" ", 1)[0].rstrip(" ,.;:") + "…" if most else ""


def _json(rec):
    return zlib.compress(json.dumps({k: v for k, v in rec.items() if v}, ensure_ascii=False,
                                    separators=(",", ":")).encode("utf-8"), 9)


def _seal(text, w, h, dots):
    body = text + dots
    crc = zlib.crc32(struct.pack("<HBBH", len(text), w, h, len(dots)) + body)
    return (_HEAD.pack(_MAGIC, crc, len(text), w, h, len(dots)) + body).ljust(LABEL, b"\0")


def _open_label(block):
    """The record in a label's bytes, with its ``dots`` ({w, h, bits: hex}) when it has them, or None."""
    if not block.startswith(_MAGIC) or len(block) < LABEL:
        return None
    _m, crc, n, w, h, d = _HEAD.unpack(block[:_HEAD.size])
    body = block[_HEAD.size:_HEAD.size + n + d]
    if len(body) != n + d or zlib.crc32(struct.pack("<HBBH", n, w, h, d) + body) != crc:
        return None

    def _un(data, most):
        z = zlib.decompressobj()
        out = z.decompress(data, most)
        return out if z.eof else b""
    try:
        rec = clean(json.loads(_un(body[:n], MAX_JSON).decode("utf-8")))
        if d and (w, h) in _DOTS:
            bits = _un(body[n:], w * h)
            if len(bits) == w * h // 4:
                rec["dots"] = {"w": w, "h": h, "bits": bits.hex()}
        return rec
    except (GameError, ValueError, zlib.error):
        return None


def read_label(path):
    """The record in the image at *path*, or ``None``."""
    at = label_place(path)
    if at is None:
        return None
    try:
        with open(path, "rb") as f:
            f.seek(at)
            return _open_label(f.read(LABEL))
    except OSError:
        return None


def _write_block(path, make):
    """Replace the label's 1 KB with ``make()`` when it is zeros or a label.  True when it was
    written.  The file keeps its time, as its contents a machine reads are the same.  A file under
    more than one name (the card library links its cards) is left alone."""
    at = label_place(path)
    if at is None:
        return False
    st = os.stat(path)
    if st.st_nlink > 1:
        return False
    with open(path, "r+b") as f:
        f.seek(at)
        was = f.read(LABEL)
        if len(was) != LABEL or (any(was) and not was.startswith(_MAGIC)):
            return False
        block = make()
        if block == was:
            return True
        f.seek(at)
        f.write(block)
        f.flush()
        os.fsync(f.fileno())
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    from . import card_hash
    card_hash.forget(path)              # its size and time are the same, its SHA-256 is not
    return True


def stamp(path, rec, picture=b""):
    """Write *rec* into the image at *path*.  False when the image has no room for a label."""
    try:
        return _write_block(path, lambda: _pack(clean(rec), picture))
    except GameError:                   # details that do not fit even without a description
        return False


def unstamp(path):
    """Take a label out of the image at *path*.  False when there was none."""
    if read_label(path) is None:
        return False
    return _write_block(path, lambda: bytes(LABEL))


# ---- what a picked file says --------------------------------------------------------------------
def look(path):
    """``(record, picture)`` of an image or a ``.padgame``, or ``None``: the ``.padgame`` beside an
    image has the picture, the label does not get lost.  Beside a labelled image only the file of the
    same game counts.  Never on the UI thread."""
    if not path or not os.path.isfile(path):
        return None
    if path.lower().endswith(EXT):
        return read_file(path)
    label = read_label(path)
    side = beside(path)
    if os.path.isfile(side):
        try:
            rec, pic = read_file(side)
            if label is None or label["id"] == rec["id"]:
                return (dict(rec, dots=label["dots"]) if label and "dots" in label else rec), pic
        except GameError:
            pass
    return (label, b"") if label else None


# ---- a project's registration -------------------------------------------------------------------
def project_game(folder):
    """``(record, picture)`` a project is registered as, or ``None``."""
    path = os.path.join(folder or "", PROJECT_FILE)
    if not folder or not os.path.isfile(path):
        return None
    try:
        return read_file(path)
    except GameError:
        return None


def label_build(folder, output):
    """A build of the project in *folder* finished as *output*: put the project's game on it.
    ``(record, picture, in the image)``, or ``None`` when the project is not registered.  A label the
    build brought along from the game it was made from comes off: this is not that game any more."""
    if not output or not os.path.isfile(output):
        return None
    got = project_game(folder)
    if got is None:
        unstamp(output)
        return None
    rec, pic = got
    inside = stamp(output, rec, pic)
    write_file(beside(output), rec, pic)
    return rec, pic, inside


# ---- the shelf ----------------------------------------------------------------------------------
class Shelf:
    """The games this user made or received."""

    _lock = threading.RLock()

    def __init__(self, folder=None):
        self.folder = folder or os.path.join(os.path.dirname(config.SETTINGS_FILE), "custom_games")

    def _file(self):
        return os.path.join(self.folder, "shelf.json")

    def _load(self):
        try:
            with open(self._file(), encoding="utf-8") as f:
                got = json.load(f)
        except (OSError, ValueError):
            got = {}
        if not isinstance(got, dict):
            got = {}
        games = []
        for raw in got.get("games") if isinstance(got.get("games"), list) else []:
            try:
                g = clean(raw)
            except GameError:
                continue
            g.update(image=raw.get("image") if isinstance(raw.get("image"), str) else "",
                     mine=bool(raw.get("mine")), added=_text(raw.get("added"), 10))
            if isinstance(raw.get("dots"), dict):
                g["dots"] = raw["dots"]
            games.append(g)
        hidden = [x for x in got.get("removed") or [] if isinstance(x, str)] \
            if isinstance(got.get("removed"), list) else []
        return games, hidden

    def _save(self, games, removed):
        os.makedirs(self.folder, exist_ok=True)
        tmp = self._file() + ".part"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"format": FORMAT, "games": games, "removed": removed[-500:]}, f, indent=1,
                      ensure_ascii=False)
        os.replace(tmp, self._file())

    def games(self):
        with self._lock:
            return self._load()[0]

    def get(self, gid):
        return next((g for g in self.games() if g["id"] == gid), None)

    def picture_path(self, gid):
        path = os.path.join(self.folder, "pictures", gid + ".jpg")
        return path if _ID.match(gid) and os.path.isfile(path) else ""

    def picture(self, gid):
        path = self.picture_path(gid)
        if not path:
            return b""
        with open(path, "rb") as f:
            return f.read()

    def put(self, rec, picture=None, image="", mine=False, asked=True):
        """Keep a game; ``"new"``, ``"updated"``, ``"same"``, or ``""`` when it was not kept: the user
        took it off before and did not ask for it now (*asked*).  *picture* ``None`` leaves the one it has.
        What somebody else's file says never replaces the details of a game the user made."""
        import datetime
        g = clean(rec)
        with self._lock:
            games, removed = self._load()
            old = next((x for x in games if x["id"] == g["id"]), None)
            if old is None and g["id"] in removed and not asked:
                return ""
            image = os.path.abspath(image) if image else ""
            if old is not None and old["mine"] and not mine:
                if image and not os.path.isfile(old["image"]):
                    old["image"] = image
                    self._save(games, removed)
                    return "updated"
                return "same"
            dots = rec.get("dots") or (old or {}).get("dots")
            new = dict(g, image=image or (old or {}).get("image", ""), mine=bool(mine),
                       added=(old or {}).get("added") or datetime.date.today().isoformat())
            if dots:
                new["dots"] = dots
            if old is not None and (not new["about"] or new["about"].endswith("…")
                                    and old["about"].startswith(new["about"][:-1])):
                new["about"] = old["about"]             # a label's shortened text
            changed = new != old
            if picture and picture != self.picture(g["id"]):
                changed = True
                folder = os.path.join(self.folder, "pictures")
                os.makedirs(folder, exist_ok=True)
                with open(os.path.join(folder, g["id"] + ".jpg"), "wb") as f:
                    f.write(picture)
            elif picture == b"" and mine and self.picture_path(g["id"]):
                changed = True
                os.remove(self.picture_path(g["id"]))
            if changed:
                games = [x for x in games if x["id"] != g["id"]]
                games.insert(0, new)
                self._save(games, [x for x in removed if x != g["id"]])
            return "new" if old is None else "updated" if changed else "same"

    def remove(self, gid):
        """Off the shelf.  The image and the ``.padgame`` stay where they are."""
        with self._lock:
            games, removed = self._load()
            if not any(g["id"] == gid for g in games):
                return False
            pic = self.picture_path(gid)
            if pic:
                os.remove(pic)
            self._save([g for g in games if g["id"] != gid], [x for x in removed if x != gid] + [gid])
            return True


# ---- telling others -----------------------------------------------------------------------------
def post_text(rec, maker=""):
    """What to paste into a Discord post beside the attached file."""
    lines = ["**%s**%s by %s" % (rec["title"], " v" + rec["version"].lstrip("vV") if rec["version"] else "",
                                 rec["creator"])]
    base = " ".join(x for x in (maker, rec["base"]) if x)
    if base:
        lines.append("For: " + base)
    if rec["about"]:
        lines.append(rec["about"])
    if rec["page"]:
        lines.append(rec["page"])
    lines.append("To see it in PAD: save the attached file and open it with Custom games > Add a game.")
    return "\n".join(lines)


# ---- the public list ----------------------------------------------------------------------------
def parse_list(data, base=None):
    """``(games, [(id, what is wrong)])`` of the ``games`` in the Mod library's list."""
    from . import mod_library as ML
    good, bad, seen = [], [], set()
    rows = data.get("games") if isinstance(data, dict) else None
    for raw in rows if isinstance(rows, list) else []:
        gid = raw.get("id") if isinstance(raw, dict) else None
        try:
            g = clean(raw)
            why = page_refusal(raw.get("page") if isinstance(raw.get("page"), str) else "")
            if why or not g["page"]:
                raise GameError(why or "it has no page")
            if not g["maker"] or not g["base"]:
                raise GameError("it does not say which game it is for")
            if g["id"] in seen:
                raise GameError("its id is used twice")
            g["added"] = _text(raw.get("added"), 10)
            g["preview"] = ML._file(raw["preview"], base, ML.MAX_PREVIEW, ML.PREVIEW_EXTS) \
                if raw.get("preview") else None
        except (GameError, ML.LibraryError) as e:
            bad.append((str(gid or "?"), str(e)))
            continue
        seen.add(g["id"])
        good.append(g)
    return good, bad


def public():
    """The last public list read (no network)."""
    from . import mod_library as ML
    return parse_list(ML._record().get("index"))[0]
