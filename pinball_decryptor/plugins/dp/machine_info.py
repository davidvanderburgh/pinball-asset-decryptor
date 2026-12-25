"""What a Dutch Pinball update or image is, and the newest build of each game
on Dutch Pinball's game pages (PAD-2128, My machines).

* A ``.zip`` update (The Big Lebowski, Bride of Pinbot 2.0) holds its build
  as its top folder (``1.15/...``, :func:`.formats.delta_info`), read from
  the zip's directory, never its name.  BOP2 runs on TBL's engine and the
  plugin opens it as one; its zip is told apart by the ``pinmame/`` folder
  only BOP2 carries (it runs the original Bride of Pinbot's ROM).
* Alice's Adventures in Wonderland's full image (``AAIW_1.05_full_image.img``)
  carries its build in its name only.

Each game has a page on dutchpinball.com; TBL's and BOP2's link their zips
under ``/<code>/software/<version>/``, and AAIW's names its build in text
(``AAIW v1.05 (Latest``).  A file comes down only when the owner presses Get
(:mod:`...core.maker_downloads`); Alice's is on a file-sharing site and never is.
"""

import os
import re
import zipfile

from ...core.maker_downloads import address_at, note, versions

HUB = "https://dutchpinball.com/games/"
_PAGE = HUB + "%s"
#: Release key -> its game page.  Measured 2026-12-14.
PAGES = {
    "tbl": _PAGE % "the-big-lebowski",
    "bop2": _PAGE % "bride-of-pinbot-2-0",
    "aaiw": _PAGE % "alices-adventures-in-wonderland",
}
EXTRA_TITLES = {"bop2": "Bride of Pinbot 2.0"}

_LINK = re.compile(r"/(tbl|bop2)/software/(\d+)\.(\d+)/", re.I)
_AAIW_TEXT = re.compile(r"AAIW\s+v(\d+)\.(\d+)\s*\(Latest", re.I)
_IMG_NAME = re.compile(r"[_-]v?(\d+)\.(\d+)(?=[_.-])")

#: Print of Dutch Pinball's own download -> release key (the pages' names,
#: measured 2026-12-14).
STOCK = {
    "adac04940c9220a507f55b4c2fd4634c": "tbl-1.0",
    "3a373b7396d45a99a150dc35638bc57b": "tbl-1.10",
    "30479f2d1f03067462a2080262cc4ca0": "tbl-1.15",
    "5ac2314a0511008ded2513ca6d487fb5": "bop2-1.21",
}


def titles():
    from .games import GAME_DB
    out = {k: v["display"] for k, v in GAME_DB.items()}
    out.update(EXTRA_TITLES)
    return out


def version_words(v):
    """``(1, 5)`` -> ``"1.05"`` (Dutch Pinball's spelling)."""
    v = tuple(v or ())
    if len(v) < 2:
        return ".".join(str(x) for x in v)
    return "%d.%02d" % v[:2]


def _zip_game(path, version):
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
    except (OSError, zipfile.BadZipFile):
        return "tbl"
    mark = "%s/pinmame/" % version
    return "bop2" if any(n.startswith(mark) for n in names) else "tbl"


def update_name(path, version):
    """The name the machine's USB Update lists: each game's own menu code
    looks for its own prefix (read from BOP2 1.21's and TBL 1.15's start)."""
    return "%s-v%s.zip" % (_zip_game(path, version).upper(), version)


def identify(path):
    from .formats import delta_info, detect_game
    key = detect_game(path)
    if key is None:
        return None
    if key == "tbl":
        version, _bases = delta_info(path)
        if not version:
            return key, ()
        v = tuple(int(x) for x in version.split(".")[:2])
        return _zip_game(path, version), v
    m = _IMG_NAME.search(os.path.basename(path))
    return key, (tuple(int(x) for x in m.groups()) if m else ())


HOSTS = ("dutchpinball.com", "www.dutchpinball.com",
         "suite.dutchpinball.com")


def parse_code_files(text):
    """``{game key: (version, [addresses])}``: the newest build of each game
    the page names.  Alice's page only links a file-sharing site's web page,
    so that game has a version and no address."""
    found = {}
    for m in _LINK.finditer(text or ""):
        url = address_at(text, m.start())
        note(found, m.group(1).lower(), (int(m.group(2)), int(m.group(3))),
             url if url.lower().endswith(".zip") else "")
    for m in _AAIW_TEXT.finditer(text or ""):
        note(found, "aaiw", (int(m.group(1)), int(m.group(2))), "")
    return found


def parse_code_page(text):
    return versions(parse_code_files(text))
