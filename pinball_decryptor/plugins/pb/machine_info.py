"""What a Pinball Brothers update or installer is (PAD-2128, My machines), and where its newer code is (PAD-2449).

The game comes from the file's contents (:mod:`.formats`), the build from its name, which each game spells its own way:
``pbap412.upd`` is Alien 4.1.2 (one digit each; ABBA shares the ``pbap``), ``pbpp_predator_game_1_0_1.upd`` is 1.0.1
and ``pbq0210G.upd`` is Queen 2.1G.

Queen counts in hundredths with a letter behind (2.04 came before 2.1G), so a Queen build is always three numbers:
``(2, 4, 100)`` is 2.04 and ``(2, 10, 107)`` is 2.1G, the last being 100 plus the letter's place in the alphabet.
:func:`version_words` tells it from the other games' builds by that.

Newer code is on the maker's public help desk: a folder of articles per game (one long article for Predator), each
naming a build, the file and the build the machine must run first.  Most updates hold only what changed since then, so
:func:`find` never offers one a machine is too old for: it offers the build that comes first.
"""

import html
import os
import re
import urllib.parse

DESK = "https://pinballbrothers.freshdesk.com/support/solutions"
PAGES = {
    "alien": DESK + "/folders/80000525388",
    "queen": DESK + "/folders/80000701916",
    "abba": DESK + "/folders/80000721281",
    "predator": DESK + "/articles/80001185762-predator-game-updates",
}
#: the maker's server, and its help desk with the store its attachments are kept in
HOSTS = ("www.pinballbrothers.com", "pinballbrothers.com", "pinballbrothers.freshdesk.com",
         "pinballbrothers.attachments-euc7.freshdesk.com")
#: how many builds back :func:`find` follows "this one must be on it first"
STEPS = 4

#: what every name was read by before PAD-2449; a file's print still starts from it, so old prints keep matching
_OLD_NAME = re.compile(r"_(\d+)_(\d+)(?:_(\d+))?\.(?:upd|iso)$", re.I)
_END = r"(?:[-_ ]?modified)?\.(?:upd|iso)$"
_DOTTED = re.compile(r"_(\d+)_(\d+)(?:_(\d+))?" + _END, re.I)
_DIGITS = re.compile(r"(?:pbap|alien|abba)[_-]?(\d)(\d)(\d)?" + _END, re.I)
_QUEEN = re.compile(r"(?:pbq|queen)[_-]?(?:0(\d)(\d\d)|(\d)(\d))([a-z])?" + _END, re.I)

_V = r"(\d+(?:\.\d+)+[A-Z]?)"
_TITLE = re.compile(r"\s*(ALIEN|QUEEN|ABBA|PREDATOR)\s*-\s*(?:DELTA\s+)?GAME\s+UPDATE\b[\s.(]*" + _V + r"(?![\w.])", re.I)
_TEXT = re.compile(r">([^<>]+)<")
_LINK = re.compile(r"<a\b[^>]*?\bhref=\"([^\"]*)\"[^>]*>(.*?)</a>", re.I | re.S)
#: the ways an article names the build a machine must run first; the first one in it is about its own build (the
#: older builds' notes follow)
_NEEDS = re.compile(r"SOFTWARE\s+" + _V + r"\s+(?:OR\s+LATER\s+)?MUST?\s?T?BE"
                    r"|REQUIRES\s+VERSION\s+" + _V +
                    r"|BE\s+SURE\s+YOU\s+HAVE\s+" + _V + r"\s+GAME\s+CODE"
                    r"|ANY\s+PREVIOUS\s+VERSION\s*->\s*" + _V + r"\s*\(FULL\s+INSTALL\)", re.I)
_FIRMWARE = re.compile(r"FIRMWARE\s+(\d+\.\d+)\s+MUST?\s?T?BE", re.I)
_TOPPER = re.compile(r"TOPPER/FLASHERS\s+REQUIRE\s+FIRMWARE\s+VERSION\s+(\d+\.\d+)", re.I)


def titles():
    from .games import GAME_DB
    return {k: v["display"] for k, v in GAME_DB.items()}


# -- builds ----------------------------------------------------------------------------------------------------------

def _queen(major, minor, letter=""):
    """*minor* as hundredths ("1" is .10, "04" is .04)."""
    return int(major), int((minor + "0")[:2]), 100 + (ord(letter.upper()) - 64 if letter else 0)


def version_of(game, text):
    """The build a page writes as *text* (``"2.1G"``), as numbers that sort."""
    m = re.fullmatch(r"(\d+(?:\.\d+)+)([A-Za-z]?)", (text or "").strip())
    if not m:
        return ()
    parts = m.group(1).split(".")
    if game == "queen":
        return _queen(parts[0], parts[1], m.group(2))
    return tuple(int(p) for p in parts)


def version_words(v):
    v = tuple(v or ())
    if len(v) == 3 and v[2] >= 100:
        return "%d.%s%s" % (v[0], ("%02d" % v[1]).rstrip("0") or "0", chr(v[2] - 36) if v[2] > 100 else "")
    return ".".join(str(x) for x in v)


def name_version(game, name):
    """The build a file's *name* says, or ``()``."""
    name = os.path.basename(name or "")
    if game == "queen":
        m = _QUEEN.search(name)
        if m:
            return _queen(m.group(1) or m.group(3), m.group(2) or m.group(4), m.group(5) or "")
        m = _DOTTED.search(name)
        return _queen(m.group(1), m.group(2)) if m else ()
    m = _DOTTED.search(name) or (_DIGITS.search(name) if game in ("alien", "abba") else None)
    return tuple(int(x) for x in m.groups() if x) if m else ()


def identify(path):
    """``(game, build, the build its print starts from)``."""
    from .manufacturer import PBManufacturer
    game = PBManufacturer().detect(path)
    if game is None:
        return None
    m = _OLD_NAME.search(os.path.basename(path))
    return (game.key, name_version(game.key, path),
            tuple(int(x) for x in m.groups() if x) if m else ())


# -- the help desk ---------------------------------------------------------------------------------------------------

def _builds(page):
    """Every game build a page heads: ``[(game, build, address or "", where its text starts)]``.  A folder links each
    one's article; Predator's article has a heading for each."""
    links = {m.start(2): html.unescape(m.group(1)) for m in _LINK.finditer(page)}
    found = []
    for m in _TEXT.finditer(page):
        t = _TITLE.match(re.sub(r"\s+", " ", html.unescape(m.group(1))))
        if t and not page[:m.start()].endswith("<title"):
            game = t.group(1).lower()
            found.append((game, version_of(game, t.group(2)), links.get(m.start(1), ""), m.end()))
    return found


def parse_code_page(page):
    """``{game: its newest build}`` for the daily check."""
    out = {}
    for game, version, _url, _at in _builds(page):
        if version > out.get(game, ()):
            out[game] = version
    return out


def _article(game, version, url, part):
    """What *part* of a page says about one build: its file, the build that must be on the machine first, and what
    else it needs."""
    from ...core import maker_downloads
    out = {"version": version, "urls": [], "name": "", "needs": (), "firmware": ""}
    for m in _LINK.finditer(part):
        link = urllib.parse.urljoin(url, html.unescape(m.group(1)).strip())
        name = maker_downloads.url_name(link)
        if "/helpdesk/attachments/" in link:    # the address is a number: the link's words are the name
            name = html.unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
        if not name.lower().endswith(".upd") or name_version(game, name) != version or link in out["urls"]:
            continue
        if not out["urls"]:
            out["name"] = name
        out["urls"].append(link)
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", part)))
    m = _NEEDS.search(text)
    if m:
        needs = version_of(game, next(g for g in m.groups() if g))
        if needs < version:                     # "any previous version -> 1.0" on 1.0 itself: nothing
            out["needs"] = needs
    m = _FIRMWARE.search(text)
    if m:
        out["firmware"] = "The machine needs firmware %s first." % m.group(1)
    else:
        m = _TOPPER.search(text)
        if m:
            out["firmware"] = "The topper and flashers need firmware %s or later." % m.group(1)
    return out


def find(game, have, url, read):
    """What a machine on build *have* (``()``: not known) gets next, from the help desk page at *url* (*read(address)*
    gives a page's text): ``{"version", "urls", "name", "note"}``, with ``"why"`` when PAD can't get it, or None."""
    page = read(url)
    listed = [b for b in _builds(page) if b[0] == game]
    if not listed:
        return None

    def about(version):
        """The build's article, or None when the page has no such build."""
        i = next((i for i, b in enumerate(listed) if b[1] == version), None)
        if i is None:
            return None
        _game, _version, link, at = listed[i]
        if link:
            link = urllib.parse.urljoin(url, link)
            text = read(link)
            body = text.find('id="article-body"')
            return _article(game, version, link, text[max(body, 0):])
        end = listed[i + 1][3] if i + 1 < len(listed) else len(page)
        return _article(game, version, url, page[at:end])

    newest = max(b[1] for b in listed)
    if have and newest <= have:
        return {"version": newest, "urls": []}
    want, after = newest, ()
    for _step in range(STEPS):
        got = about(want)
        if got is None or not got["urls"]:
            break
        if have and got["needs"] and have < got["needs"]:
            want, after = got["needs"], want
            continue
        notes = [got["firmware"]]
        if after:
            notes.insert(0, "%s goes on after this one." % version_words(after))
        elif got["needs"] and not have:
            notes.insert(0, "The machine must run %s before this goes on." % version_words(got["needs"]))
        return {"version": want, "urls": got["urls"], "name": got["name"], "note": " ".join(n for n in notes if n)}
    words, title = version_words(want), titles().get(game, game)
    if after:
        why = ("The machine needs %s %s before %s goes on, and Pinball Brothers' help desk has no file of %s that PAD "
               "can download. The help desk has the steps." % (title, words, version_words(after), words))
    else:
        why = "Pinball Brothers' help desk has no file of %s %s that PAD can download." % (title, words)
    return {"version": want, "urls": [], "why": why}
