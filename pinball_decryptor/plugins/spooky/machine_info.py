"""What a Spooky code file or base image is, and the newest build of each game
on Spooky's game-support page (PAD-2128, My machines).

Spooky spells a build two ways, sometimes both for one game: a date
(``2026.10.30.ed``, ``v2026.06.11.13.beetlejuice``, ``rm-gamecode-20220902``,
a base image's ``..._2024_02_10``) or a number (``tcm-1_21.pkg``,
``DOM_v6.zip``, ``.../v1.19/code_H78.pkg``).  The build is read from the
file's name; several of Spooky's own downloads carry none (``code_H78.pkg``),
and those are known by their print (:data:`STOCK`).

The page has one ``<h2>`` per game and its download links below it.  A file
comes down only when the owner presses Get (:mod:`...core.maker_downloads`).
"""

import html
import os
import re

from ...core.maker_downloads import versions

PAGE = "https://www.spookypinball.com/game-support/"

_DATE = re.compile(r"(?<!\d)(20\d\d)[._-]?(\d\d)[._-]?(\d\d)(?:[._](\d\d))?(?!\d)")
_NUM = re.compile(r"[-_ /]v?(\d+)(?:[._](\d+))?(?:[._](\d+))?(?=[._/-]|$)", re.I)
_FOLDER = re.compile(r"/v(\d+(?:\.\d+)*)/", re.I)
_DL = re.compile(r"\.(pkg|zip|iso|img|7z|ed|scooby|beetlejuice|looney)(\?|$)",
                 re.I)

#: Print of Spooky's own download -> release key: files whose name matches a
#: link on the game-support page (measured 2026-12-14; the nameless
#: tna-gamecode.pkg is the size of the page's v1.6.0 download, so it is
#: 1.6.0).  An older code_H78.pkg / code_UM.pkg (not the size of today's
#: v1.19) has no build PAD can name: listed, never compared.
STOCK = {
    "23ecf668a5705b66066354b774036ff7": "rick_and_morty-2022.9.2",
    "b5b27fc76aa835604d3d0f28f4381a2d": "rick_and_morty-",
    "d9289d47949bfd1eeb208a652168b922": "alice_cooper-",
    "a189d2900813187931ad922bd9250606": "alice_cooper-",
    "e0728d2640199dcb9470ec87fe3d694b": "total_nuclear-1.6.0",
    "0d7eab5dafbf11c279c33e3450c1de02": "jetsons-",
    "e03950d0537c2fbcb0ceefb51360fcad": "dominos-6",
}


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def titles():
    from .games import GAME_DB
    return {k: v["display"] for k, v in GAME_DB.items()}


def version_of_name(name):
    """The build a Spooky file name (or link) spells, as a tuple, or ``()``."""
    base = os.path.basename(name or "")
    m = _DATE.search(base)
    if m:
        return tuple(int(x) for x in m.groups() if x)
    low = base.lower()
    if "image" in low or "clonezilla" in low or "autoflash" in low:
        return ()                    # image revisions (108a, 64/128) aren't builds
    m = _NUM.search(os.path.splitext(base)[0])
    if m:
        return tuple(int(x) for x in m.groups() if x)
    return ()


def version_words(v):
    """Spooky's own spelling: ``2026.10.30``, ``2026.06.11.13``, ``1.21``,
    ``1.6.0``, ``6``."""
    v = tuple(v or ())
    if not v:
        return ""
    if v[0] >= 1900:
        return ".".join(["%04d" % v[0]] + ["%02d" % x for x in v[1:]])
    if len(v) == 2:
        return "%d.%02d" % v
    return ".".join(str(x) for x in v)


def identify(path):
    """``(game key, version)`` for a Spooky file, or ``None``."""
    from .manufacturer import SpookyManufacturer
    game = SpookyManufacturer().detect(path)
    if game is None:
        return None
    return game.key, version_of_name(path)


def game_for_title(title, table=None):
    """The game key whose name is the page heading *title*."""
    t = _norm(title)
    if not t:
        return None
    for key, display in (table or titles()).items():
        d = _norm(display)
        if d and (d == t or d.startswith(t) or t.startswith(d)):
            return key
    return None


def link_version(url):
    """A download link's build: its name's, else its folder's (``/v1.19/``)."""
    v = version_of_name(url.split("?")[0])
    if v:
        return v
    m = _FOLDER.search(url)
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


HOSTS = ("spookypinball.s3.us-east-2.amazonaws.com",
         "spookypinball.s3.amazonaws.com")
#: a whole-disk image, not an update the machine takes
_WHOLE = re.compile(r"image|clonezilla|restore|\.(?:iso|img|7z)$", re.I)


def parse_code_files(text):
    """``{game key: (version, [addresses])}``: the newest build each game's
    section links, its code update before a whole-disk image."""
    table = titles()
    found = {}
    parts = re.split(r"<h2[^>]*>(.*?)</h2>", text or "", flags=re.S)
    for i in range(1, len(parts), 2):
        title = html.unescape(re.sub(r"<[^>]+>", "", parts[i])).strip()
        key = game_for_title(title, table)
        if key is None:
            continue
        for url in re.findall(r'href="([^"]+)"', parts[i + 1]):
            url = html.unescape(url)
            if not _DL.search(url.split("?")[0]):
                continue
            v = link_version(url)
            if not v:
                continue
            have = found.get(key, (None,))[0]
            # one series per game: a numbered code update outranks a dated
            # base image (the machine's file says which series it is on)
            if have is None or (v[0] >= 1900) == (have[0] >= 1900) and v > have \
                    or have[0] >= 1900 > v[0]:
                found[key] = (v, [url])
            elif v == have:
                found[key][1].append(url)
    for _v, urls in found.values():
        urls.sort(key=lambda u: bool(_WHOLE.search(u.split("?")[0]
                                                   .rsplit("/", 1)[-1])))
    return found


def parse_code_page(text):
    return versions(parse_code_files(text))
