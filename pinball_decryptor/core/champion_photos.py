"""Champion photos (PAD-2466): a player's picture beside their high score, taken on a phone and shown in attract.

The photos stay on this computer (:class:`Store`, a folder beside the app's settings). A machine asks for them over the
home network while nobody plays (core/phone_page.py's ``/champions``), keeps them in memory only, and shows the one
finished picture this file draws (:func:`card`). So a photo removed here is gone from the machine at its next look.

Who may be photographed comes from the machines (:class:`Offers`). One that can read its own score table says so and
posts a ``high_score`` event with the initials. One that can't is offered from its final report instead: the best score
of the game, when it beats every photo kept for that title. The phone then asks for the initials."""

import io
import json
import os
import re
import secrets
import threading
import time
import zlib

from . import player_names
from .atomic_file import write_json_atomic

#: the address a machine asks, and the first word of the answer
PATH = "/champions"
MAGIC = "PADPHOTOS1"
NOTHING = ("%s 0 0\n" % MAGIC).encode("ascii")            # the list of no photos, as Store.listing gives it
MOST_PHOTOS = 200
#: how many a machine is told of: the newest
MOST_SHOWN = 64
MOST_BYTES = 3 * 1024 * 1024
MOST_PIXELS = 40_000_000
MOST_INITIALS = 11
#: the longest side a photo is kept at
KEPT_SIDE = 1280
OFFER_LIFE = 12 * 3600.0
MOST_OFFERS = 6
KINDS = {"padgfx": "application/octet-stream", "jpg": "image/jpeg", "png": "image/png"}
#: the smallest and largest picture a machine can ask for
SMALLEST, LARGEST = (128, 32), (1920, 1080)
FULL = "The app has no room for more photos. Remove one in the app first."
NOT_A_PHOTO = "That is not a photo the app can read."
NOT_SAVED = "The photo could not be saved."
GONE = "This high score is not waiting for a photo any more."

CARD_W, CARD_H = 1360, 768
AMBER, AMBER_DIM, INK, GROUND = (255, 140, 26), (54, 30, 10), (255, 214, 150), (10, 8, 6)


def offered(mfr):
    """Whether *mfr*'s machines show the photos: every maker with the phone page but Chicago Gaming."""
    # parity: Chicago Gaming's remakes run the original ROM: PAD draws nothing of its own on them between games
    from . import ssh_card                                  # the card tools: PAD in the tray does without (PAD-2776)
    return ssh_card.offered(mfr) and mfr.key != "cgc"


def clean_initials(text):
    text = text if isinstance(text, str) else ""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())[:MOST_INITIALS]


def _score(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 < value <= 2 ** 64 else None


def _player(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 8 else 0


def title_of(game):
    from .league import title_of as plain                   # league.py reads phone_page.py, which reads this file
    return plain(game)


# ------------------------------------------------------------------------------------------------ the pictures
def read_photo(data):
    """A phone's JPEG as an upright RGB image, without anything else the file carried (place, phone, time)."""
    from PIL import Image, ImageOps
    if len(data) > MOST_BYTES:
        raise ValueError(NOT_A_PHOTO)
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG",)) as im:
            if im.width * im.height > MOST_PIXELS or min(im.size) < 16:
                raise ValueError(NOT_A_PHOTO)
            im.draft("RGB", (KEPT_SIDE * 2, KEPT_SIDE * 2))
            up = ImageOps.exif_transpose(im).convert("RGB")
    except Exception as e:                                  # noqa: BLE001 - whatever a broken file does to the decoder
        raise ValueError(NOT_A_PHOTO) from e
    up.thumbnail((KEPT_SIDE, KEPT_SIDE), Image.LANCZOS)
    clean = Image.new("RGB", up.size)
    clean.paste(up)
    return clean


def _jpeg(im, quality=88):
    out = io.BytesIO()
    im.save(out, "JPEG", quality=quality)
    return out.getvalue()


def _dots(text, rows, most_w, pitch):
    """*text* as a mask of dots *rows* high, narrowed until it is at most *most_w* px wide: ``(mask, pitch)``."""
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.load_default(size=rows * 1.36)
    x0, y0, x1, y1 = font.getbbox(text, stroke_width=0)
    word = Image.new("L", (max(1, x1 - x0), max(1, y1 - y0)), 0)
    ImageDraw.Draw(word).text((-x0, -y0), text, font=font, fill=255)
    return word.point(lambda v: 255 if v > 104 else 0), min(pitch, most_w / word.width)


def _write(card, text, box, rows, pitch, colour):
    """*text* in lit dots, centred in *box* (x, y, w, h) of *card*."""
    from PIL import Image, ImageDraw
    if not text:
        return
    word, pitch = _dots(text, rows, box[2], pitch)
    up = 4                                                  # drawn larger and shrunk: round dots at any pitch
    lit = Image.new("L", (int(word.width * pitch * up), int(word.height * pitch * up)), 0)
    d, r, on = ImageDraw.Draw(lit), pitch * up * 0.44, word.load()
    for y in range(word.height):
        for x in range(word.width):
            if on[x, y]:
                cx, cy = (x + .5) * pitch * up, (y + .5) * pitch * up
                d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
    lit = lit.resize((max(1, lit.width // up), max(1, lit.height // up)), Image.LANCZOS)
    at = int(box[0] + (box[2] - lit.width) / 2), int(box[1] + (box[3] - lit.height) / 2)
    card.paste(Image.new("RGB", lit.size, colour), at, lit)


def card(photo, initials, score, name=""):
    """The whole screen a machine shows: the photo at the left, the initials and the score beside it."""
    from PIL import Image, ImageDraw, ImageOps
    im = Image.new("RGB", (CARD_W, CARD_H), GROUND)
    d = ImageDraw.Draw(im)
    for y in range(8, CARD_H, 16):                          # the panel's unlit dots
        for x in range(8, CARD_W, 16):
            d.ellipse([x - 4, y - 4, x + 4, y + 4], fill=(22, 14, 8))
    x, y, w, h = 56, 56, 560, 656
    d.rectangle([x - 14, y - 14, x + w + 13, y + h + 13], fill=AMBER)
    d.rectangle([x - 6, y - 6, x + w + 5, y + h + 5], fill=GROUND)
    im.paste(ImageOps.fit(photo, (w, h), Image.LANCZOS, centering=(0.5, 0.4)), (x, y))
    left, wide = 672, 640
    initials, name = (player_names.shown(v, plain=True).strip() for v in (initials, name))
    big = initials or name
    under = name if initials and name.casefold() != initials.casefold() else ""
    _write(im, "HIGH SCORE", (left, 70, wide, 90), 11, 8, AMBER)
    _write(im, big, (left, 200, wide, 270), 16, 16, INK)
    _write(im, under, (left, 486, wide, 60), 11, 5, AMBER)
    _write(im, format(score, ","), (left, 580, wide, 110), 13, 8, AMBER)
    return im


def fitted(im, w, h):
    """*im* in a picture of exactly *w* x *h*, black around it."""
    from PIL import Image, ImageOps
    if im.size == (w, h):
        return im
    out = Image.new("RGB", (w, h))
    inner = ImageOps.contain(im, (w, h), Image.LANCZOS)
    out.paste(inner, ((w - inner.width) // 2, (h - inner.height) // 2))
    return out


def encoded(im, kind):
    if kind == "jpg":
        return _jpeg(im, 90)
    if kind == "png":
        out = io.BytesIO()
        im.save(out, "PNG", compress_level=3)
        return out.getvalue()
    from ..plugins.stern import gfx_set                     # parity: dispatch, Stern's runtime reads its own kind
    return gfx_set.pack([("photo", im)])


# ------------------------------------------------------------------------------------------------ what is kept
class Store:
    """The photos in *folder*: ``photos.json`` and one JPEG each. Every method may be called from any thread."""

    def __init__(self, folder):
        self.folder = folder
        self._lock = threading.Lock()
        self._drawn = {}                                    # (id, w, h, kind) -> bytes, the last few
        self._all = self._load()

    def _index(self):
        return os.path.join(self.folder, "photos.json")

    def _file(self, one):
        return os.path.join(self.folder, one + ".jpg")

    def _load(self):
        try:
            with open(self._index(), encoding="utf-8") as f:
                got = json.load(f)["photos"]
        except (OSError, ValueError, KeyError, TypeError):
            return []
        out = []
        for e in got if isinstance(got, list) else []:
            if (isinstance(e, dict) and re.fullmatch(r"[0-9a-f]{12}", str(e.get("id"))) and _score(e.get("score"))
                    and isinstance(e.get("game"), str) and os.path.isfile(self._file(e["id"]))):
                out.append({"id": e["id"], "game": e["game"], "score": e["score"], "name": str(e.get("name") or ""),
                            "initials": clean_initials(e.get("initials")), "taken": int(e.get("taken") or 0)})
        return out

    def _save(self, photos):
        os.makedirs(self.folder, exist_ok=True)
        write_json_atomic(self._index(), {"photos": photos})

    def all(self):
        """Every photo's facts, newest first."""
        with self._lock:
            return [dict(e) for e in reversed(self._all)]

    def of(self, game):
        """The photos of *game*'s title, whatever its version, newest first."""
        title = title_of(game)
        return [e for e in self.all() if title_of(e["game"]) == title]

    def face(self, game, score, same):
        """The id of the photo to show beside the champion of *game* with *score*: the one taken for that very score, else the
        newest of the same player (``same(a photo's facts)`` says whose it is), else ""."""
        newest, title = self.all(), title_of(game)
        return next((e["id"] for e in newest if e["score"] == score and title_of(e["game"]) == title),
                    next((e["id"] for e in newest if same(e)), ""))

    def best(self, game):
        return max((e["score"] for e in self.of(game)), default=0)

    def add(self, data, game, initials, score, name=""):
        """Keep a phone's photo. ``(entry, '')``, or ``(None, why not)``."""
        try:
            im = read_photo(data)
        except ValueError as e:
            return None, str(e)
        from .league import base_game
        entry = {"id": secrets.token_hex(6), "game": base_game(game), "score": score, "name": name,
                 "initials": clean_initials(initials), "taken": int(time.time())}
        with self._lock:
            if len(self._all) >= MOST_PHOTOS:
                return None, FULL
            path = self._file(entry["id"])
            try:
                os.makedirs(self.folder, exist_ok=True)
                with open(path, "wb") as f:
                    f.write(_jpeg(im))
                self._save(self._all + [entry])
            except OSError:
                try:
                    os.unlink(path)
                except OSError:
                    pass
                return None, NOT_SAVED
            self._all.append(entry)
        return dict(entry), ""

    def remove(self, one):
        """Take a photo away for good. False when there is none, or its file could not be deleted (it stays then)."""
        with self._lock:
            left = [e for e in self._all if e["id"] != one]
            if len(left) == len(self._all):
                return False
            try:
                if os.path.exists(self._file(one)):
                    os.unlink(self._file(one))
                self._all = left
                self._save(left)
            except OSError:
                return self._all is left                    # the list is read against the files at the next start
            finally:
                self._drawn = {k: v for k, v in self._drawn.items() if k[0] != one}
        return True

    def _photo(self, one):
        from PIL import Image
        with Image.open(self._file(one)) as im:
            return im.convert("RGB")

    def thumb(self, one, side=96):
        """A small square JPEG for the app's list, b"" when the file is gone."""
        from PIL import Image, ImageOps
        try:
            return _jpeg(ImageOps.fit(self._photo(one), (side, side), Image.LANCZOS, centering=(0.5, 0.4)), 80)
        except (OSError, ValueError):
            return b""

    def listing(self, game):
        """What a machine reads: the magic, a number that changes with the list and how many, then one id a line."""
        ids = [e["id"] for e in self.of(game)][:MOST_SHOWN]
        rev = zlib.crc32(" ".join(ids).encode()) & 0x7fffffff
        return ("%s %d %d\n" % (MAGIC, rev, len(ids)) + "".join(i + "\n" for i in ids)).encode("ascii")

    def picture(self, one, w, h, kind):
        """The card for photo *one* as a machine asked for it, b"" when there is no such photo or picture."""
        if kind not in KINDS or not (SMALLEST[0] <= w <= LARGEST[0] and SMALLEST[1] <= h <= LARGEST[1]):
            return b""
        want = (one, w, h, kind)
        with self._lock:
            entry = next((e for e in self._all if e["id"] == one), None)
            if entry is None:
                return b""
            if want in self._drawn:
                return self._drawn[want]
        try:
            got = encoded(fitted(card(self._photo(one), entry["initials"], entry["score"], entry["name"]), w, h), kind)
        except (OSError, ValueError):
            return b""
        with self._lock:
            if not any(e["id"] == one for e in self._all):  # removed while it was drawn
                return b""
            while len(self._drawn) >= 4:
                del self._drawn[next(iter(self._drawn))]
            self._drawn[want] = got
        return got


# ------------------------------------------------------------------------------------------------ who may take one
class Offers:
    """The high scores a phone can take a photo for, newest first. In memory: they are gone when the app closes."""

    def __init__(self, store, clock=time.monotonic):
        self._store, self._clock = store, clock
        self._lock = threading.Lock()
        self._waiting = []
        self._seen = []                                     # a report sent twice, or two tables, is one high score
        self._ask = {}                                      # a machine's address -> it can't read its own score table

    def asked(self, address, mode):
        """The machine at *address* looked for photos; *mode* is ``ask`` when it can't read its score table."""
        with self._lock:
            if address not in self._ask and len(self._ask) >= 32:
                del self._ask[next(iter(self._ask))]
            self._ask[address] = mode == "ask"

    def heard(self, address, doc, names=()):
        """One post of a score feed. True when it made a new offer. *names*: who played there."""
        if not isinstance(doc, dict) or doc.get("source") != "PAD score feed" or not isinstance(doc.get("game"), str):
            return False
        event, game, initials = doc.get("event"), doc["game"][:60], ""
        if event == "high_score":
            player, score, initials = _player(doc.get("player")), _score(doc.get("score")), clean_initials(doc.get("initials"))
        elif event is None and self._ask.get(address):
            scores = [_score(v) or 0 for v in doc.get("scores")] if isinstance(doc.get("scores"), list) else []
            score = max(scores[:8], default=0)
            player = scores.index(score) + 1 if score else 0
            score = score if score > self._store.best(game) else None
        else:
            return False
        if not score:
            return False
        name = names[player - 1] if 0 < player <= len(names) else ""
        mark = (address, doc.get("game_number"), player, score)
        with self._lock:
            if mark in self._seen:
                return False
            self._seen = (self._seen + [mark])[-64:]
            self._waiting = ([dict(id=secrets.token_hex(6), game=game, player=player, score=score, initials=initials,
                                   name=name, at=self._clock())] + self._waiting)[:MOST_OFFERS]
        return True

    def waiting(self):
        with self._lock:
            now = self._clock()
            self._waiting = [o for o in self._waiting if now - o["at"] < OFFER_LIFE]
            return [dict(o) for o in self._waiting]

    def drop(self, one):
        """Take the offer *one* off the list: the offer, or None when another phone was first."""
        with self._lock:
            got = next((o for o in self._waiting if o["id"] == one), None)
            self._waiting = [o for o in self._waiting if o is not got]
            return got

    def back(self, offer):
        """*offer* could not be used after all."""
        with self._lock:
            self._waiting = ([offer] + self._waiting)[:MOST_OFFERS]

    def take(self, one, data, initials=""):
        """A phone's photo for the offer *one*: ``(entry, '')`` or ``(None, why not)``, and then it still waits."""
        offer = self.drop(one)
        if offer is None:
            return None, GONE
        entry, why = self._store.add(data, offer["game"], offer["initials"] or initials, offer["score"], offer["name"])
        if entry is None:
            self.back(offer)
        return entry, why
