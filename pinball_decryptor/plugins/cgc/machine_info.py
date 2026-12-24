"""What a Chicago Gaming SD-card image is, and the newest image of each game
on CGC's public help-desk article "How do I update my game with the current
code?" (PAD-2128, My machines).

CGC's images carry their build in the name only: ``MedievalMadness300Installer.img``
(3.0.0), ``CactusCanyon_cc113_9-2-25_card.img`` (1.1.3), or a spelled-out
``v1.0.4``.  The article lists every game's current image as
``<Game>  v1.0.4``; only those words are read.  Nothing is downloaded.
"""

import html
import os
import re

PAGE = ("https://chicagogamingcompany.freshdesk.com/support/solutions/"
        "articles/12000108289-how-do-i-update-my-game-with-the-current-code-")

_NAMES = (re.compile(r"(\d)(\d)(\d)installer", re.I),
          re.compile(r"(?:^|[_-])cc(\d)(\d)(\d)(?=[_.-])", re.I),
          re.compile(r"v?(\d+)\.(\d+)\.(\d+)", re.I))
_LISTED = re.compile(r"([A-Za-z][A-Za-z' ]{2,40}?)\s+v(\d+)\.(\d+)\.(\d+)")


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower().replace("remake", ""))


def titles():
    from .games import GAME_DB
    return {k: v["display"] for k, v in GAME_DB.items()}


def version_words(v):
    return ".".join(str(x) for x in v or ())


def version_of_name(name):
    base = os.path.basename(name or "")
    for rx in _NAMES:
        m = rx.search(base)
        if m:
            return tuple(int(x) for x in m.groups())
    return ()


def identify(path):
    from .formats import detect_game
    key = detect_game(path)
    if key is None:
        return None
    return key, version_of_name(path)


def parse_code_page(text):
    table = {_norm(d): k for k, d in titles().items()}
    # CGC lists Cactus Canyon's newer code under its programmer's name
    table.setdefault("lymansheats", "cactus_canyon")
    body = html.unescape(re.sub(r"<[^>]+>", "\n", text or ""))
    newest = {}
    for m in _LISTED.finditer(body):
        key = table.get(_norm(m.group(1)))
        if key is None:
            continue
        v = tuple(int(m.group(i)) for i in (2, 3, 4))
        if v > newest.get(key, ()):
            newest[key] = v
    return newest
