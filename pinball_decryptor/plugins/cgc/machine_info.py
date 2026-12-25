"""What a Chicago Gaming SD-card image is, and the newest image of each game
on CGC's public help-desk article "How do I update my game with the current
code?" (PAD-2128, My machines).

CGC's images carry their build in the name only: ``MedievalMadness300Installer.img``
(3.0.0), ``CactusCanyon_cc113_9-2-25_card.img`` (1.1.3), or a spelled-out
``v1.0.4``.  The article lists every game's current image as
``<Game>  v1.0.4`` with its Download button below; a file comes down only when
the owner presses Get (:mod:`...core.maker_downloads`).
"""

import html
import os
import re

from ...core.maker_downloads import note, versions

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


#: CGC's own site, and the Google Drive address its buttons use for a file
HOSTS = ("www.chicago-gaming.com", "chicago-gaming.com",
         "drive.usercontent.google.com")
_FILE = re.compile(r"^https://(?:www\.)?chicago-gaming\.com/coinop/[a-z0-9-]+"
                   r"/update/latest$|^https://drive\.usercontent\.google\.com"
                   r"/download\?|^http://(?:127\.0\.0\.1|localhost):", re.I)
_HREF = re.compile(r"""<a\s[^>]*?href=["']([^"']+)["'][^>]*>""", re.I)
_MARK = "\x01%d\x01"
_MARKED = re.compile(r"\x01(\d+)\x01")


def image_name(title, words, _own):
    """What a downloaded image is called: the build is read from the name."""
    return "%s v%s.img" % (title, words)


def parse_code_files(text):
    """``{game key: (version, [addresses])}``: each game's current image, and
    the Download button that comes after its name and before the next one's
    (the article's other links are installer programs and folders)."""
    table = {_norm(d): k for k, d in titles().items()}
    # CGC lists Cactus Canyon's newer code under its programmer's name
    table.setdefault("lymansheats", "cactus_canyon")
    links = []

    def mark(m):
        links.append(html.unescape(m.group(1)))
        return "\n" + _MARK % (len(links) - 1) + "\n"
    body = _HREF.sub(mark, (text or "").replace("\x01", ""))
    body = html.unescape(re.sub(r"<[^>]+>", "\n", body))
    listed = list(_LISTED.finditer(body))
    found = {}
    for i, m in enumerate(listed):
        key = table.get(_norm(m.group(1)))
        if key is None:
            continue
        end = listed[i + 1].start() if i + 1 < len(listed) else len(body)
        url = next((links[int(n)] for n in
                    _MARKED.findall(body, m.end(), end)
                    if _FILE.match(links[int(n)])), "")
        note(found, key, tuple(int(m.group(j)) for j in (2, 3, 4)), url)
    return found


def parse_code_page(text):
    return versions(parse_code_files(text))
