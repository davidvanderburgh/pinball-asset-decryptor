"""What an American Pinball ``.pkg`` is, and the newest build of each game on
AP's updates page (PAD-2128, My machines).

AP names every download ``<code>-gamecode_<YY.MM.DD>[letter].pkg``
(``tank-gamecode_26.07.27B.pkg``: a second build that day).  The build is
read from that name; the game from the package (:mod:`.formats`).  The page
links the same names, and a file comes down only when the owner presses Get
(:mod:`...core.maker_downloads`).
"""

import os
import re

from ...core.maker_downloads import address_at, note, versions

PAGE = "https://americanpinball.com/support/updates/"

_NAME = re.compile(r"(?:^|/)([a-z0-9]+)-gamecode_(\d\d)\.(\d\d)\.(\d\d)([a-z]?)\.pkg",
                   re.I)
#: The code in AP's file names -> the plugin's game key.
CODES = {"bbq": "bbq", "hotwheels": "hot_wheels", "houdini": "houdini",
         "lov": "legends_of_valhalla", "okto": "oktoberfest",
         "tank": "galactic_tank_force", "gtf": "galactic_tank_force"}

#: Print of AP's own download -> release key (the page's names, measured
#: 2026-12-14).
STOCK = {
    "9521b9c42a3e460729d2a581ebcdbe6b": "bbq-24.7.4.0",
    "e4e2dfd268f15e92cfe4f3898dc3a4dc": "hot_wheels-21.10.24.0",
    "2f95b48dae4084b9475d18ed7da9c80d": "houdini-21.10.25.0",
    "4474b9fc1bf6abdd5c05b0a34beb437b": "legends_of_valhalla-25.8.27.0",
    "a33adb37825f15fcd0bbc1ba9d6e5abf": "oktoberfest-22.9.19.0",
    "420fb7c25a4541ffbd7ae3cfb54e8099": "galactic_tank_force-25.8.28.0",
    "828ac720f3031607f895fe76a5621cb1": "galactic_tank_force-26.7.27.2",
}


def titles():
    from .games import GAME_DB
    return {k: v["display"] for k, v in GAME_DB.items()}


def _version(m):
    """``(26, 7, 27, 2)`` for ``26.07.27B``: a later letter is a later build
    of that day, no letter is 0."""
    letter = m.group(5).upper()
    return (int(m.group(2)), int(m.group(3)), int(m.group(4)),
            ord(letter) - 64 if letter else 0)


def version_words(v):
    v = tuple(v or ())
    if len(v) < 3:
        return ""
    words = "%02d.%02d.%02d" % v[:3]
    if len(v) > 3 and v[3]:
        words += chr(64 + v[3])
    return words


def identify(path):
    from .manufacturer import AmericanPinballManufacturer
    game = AmericanPinballManufacturer().detect(path)
    if game is None:
        return None
    m = _NAME.search(os.path.basename(path))
    return game.key, (_version(m) if m else ())


#: AP's own file servers
HOSTS = ("american-pinball-software.b-cdn.net", "ap-software-2.b-cdn.net")


def parse_code_files(text):
    """``{game key: (version, [addresses])}``: the newest build of each game
    the page links."""
    found = {}
    for m in _NAME.finditer(text or ""):
        key = CODES.get(m.group(1).lower())
        if key is not None:
            note(found, key, _version(m), address_at(text, m.start(1)))
    return found


def parse_code_page(text):
    return versions(parse_code_files(text))
