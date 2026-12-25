"""The builds Stern offers for download, and bringing one home (PAD-2443).

Stern puts every game's current build on two public pages: the SD-card page
(a whole card image, zipped) and the game-code page (the ``.spk`` update a
USB stick carries).  Both are named for the same key a card's own update
index uses (:mod:`.machine_info`), so a machine's build finds its files here
with no table of titles.  The two pages do not always move together, so a
card image and an update each have their own version.

The files come straight from Stern's own servers, only when the owner asks,
and are never passed on.  Nothing from a page is trusted: an address must be
https on a host Stern's pages use, and a file name must read as a build name
before it becomes a path.
"""

import os
import re
import time
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass

from ...core import big_download, net, sparse_card
from . import machine_info

SD_CARD_PAGE = "https://sternpinball.com/support/sd-cards/"
#: Another address for the SD-card page (the tests' and the screenshot rig's
#: stub); the game-code page has ``PAD_CODE_WATCH_URL``.
ENV_CARDS = "PAD_STERN_CARDS_URL"
ENV_CODE = "PAD_CODE_WATCH_URL"
#: Where Stern's pages keep their files.
HOSTS = ("sternpinball.com", "www.sternpinball.com", "f002.backblazeb2.com")
PAGE_BYTES = 8 * 1024 * 1024
#: What a card image is called (Spike 1 cards are .iso).
IMAGES = sparse_card.IMAGE_SUFFIXES + (".iso",)

#: A card image's or an update's file name, as the pages and the library
#: spell it (``.zip`` already dropped).
_CARD = re.compile(
    r"^(?P<game>[A-Za-z0-9_]+?)-(?P<ver>\d+(?:[_.]\d+)*)"
    r"(?:_(?P<plat>spike[23]))?(?P<rest>\.[A-Za-z0-9._ -]*)$")
_SPK = re.compile(r"^(?P<game>[A-Za-z0-9_]+?)-(?P<ver>\d+(?:_\d+)*)"
                  r"(?:_(?P<plat>spike\d))?\.spk$")
#: The pieces inside an update zip: ``<name>.spk.003.001``.
_PIECE = re.compile(r"^[A-Za-z0-9_-]+\.spk(?:\.\d{3}){0,2}$")


@dataclass(frozen=True)
class Build:
    name: str           # file name without .zip
    game: str           # game and model, lower case: "fallout_le"
    version: tuple      # (0, 83, 0)
    platform: str       # spike1 / spike2 / spike3
    release: bool       # a stock Stern Release build

    @property
    def title(self):
        """The game without its model: "fallout_le" -> "fallout"."""
        return _MODEL.sub("", self.game)

    @property
    def version_text(self):
        v = list(self.version)
        while len(v) > 2 and v[-1] == 0:
            v.pop()
        return ".".join(str(n) if i == 0 else "%02d" % n
                        for i, n in enumerate(v))


_MODEL = re.compile(r"_(le|pro|prem|premium|home|ce)$")


def card_name(name):
    """The name of the card in a download: the zip wrapper dropped."""
    base = os.path.basename(name)
    return base[:-4] if base.lower().endswith(".zip") else base


def parse_card(name):
    """:class:`Build` for a Stern card file name, or None."""
    base = card_name(name)
    m = _CARD.match(base)
    if not m:
        return None
    rest = m.group("rest").lower()
    if rest.endswith(".iso"):
        platform = "spike1"
    # parity: dispatch, the file's name says which board it is for
    elif m.group("plat") == "spike3" or "sdcard-secure" in rest:
        platform = "spike3"
    elif rest.endswith(".raw"):
        platform = "spike2"
    else:
        return None
    version = tuple(int(p) for p in re.split(r"[_.]", m.group("ver")))
    # parity: dispatch, a Spike 1 release's name has no Release in it
    release = (rest == ".iso" if platform == "spike1"
               else rest.startswith(".release."))
    return Build(base, m.group("game").lower(), version, platform, release)


def card_urls(html):
    """Every card download the SD-card page links, in page order."""
    seen, out = set(), []
    for url in re.findall(r'data-url="([^"]+)"', html):
        url = url.replace("&amp;", "&")
        if parse_card(_file(url)) and url not in seen:
            seen.add(url)
            out.append(url)
    return out


def _file(url):
    return urllib.parse.unquote(urllib.parse.urlsplit(url).path
                                .rsplit("/", 1)[-1])


def _stub_hosts():
    out = set()
    for env in (ENV_CARDS, ENV_CODE):
        got = urllib.parse.urlsplit(os.environ.get(env) or "")
        if got.hostname in ("127.0.0.1", "localhost"):
            out.add(got.netloc)
    return out


def allowed(url):
    """True for an https address on a host Stern's pages use (and for the
    stub on this computer a test pointed the pages at)."""
    try:
        u = urllib.parse.urlsplit(url)
        if u.scheme == "http" and u.netloc in _stub_hosts():
            return True
        return (u.scheme == "https" and (u.hostname or "").lower() in HOSTS
                and u.port in (None, 443) and not u.username)
    except ValueError:
        return False


def _three(v):
    return tuple(v[:3]) + (0,) * (3 - len(v))


def offers(cards_html, code_text):
    """``{watch key: {"card": {...}, "spk": {...}}}`` from the two pages'
    text.  Each file is ``{"version", "url", "name", "platform"}``; the
    newest build wins, and a kind Stern does not offer is left out.  The key
    is :func:`machine_info.watch_key`'s, so Star Wars Home Edition's two
    boards stay apart."""
    out = {}

    def put(kind, game, platform, version, url, name):
        if not allowed(url):
            return
        # parity: Stern numbers its two boards' releases apart
        slot = out.setdefault(machine_info.watch_key(game, platform == "spike3"), {})
        version = _three(version)
        if kind not in slot or version > slot[kind]["version"]:
            slot[kind] = {"version": version, "url": url, "name": name,
                          "platform": platform}

    for url in card_urls(cards_html or ""):
        b = parse_card(_file(url))
        if b.release:
            put("card", b.game, b.platform, b.version, url, b.name)
    text = (code_text or "").replace("\\/", "/").replace("&amp;", "&")
    for url in re.findall(r"https?://[^\s\"'<>\\]+?\.spk(?:\.zip)?"
                          r"(?=[\"'<>\\\s]|$)", text):
        name = card_name(_file(url))
        m = _SPK.match(name)
        if m:
            put("spk", m.group("game").lower(), m.group("plat") or "",
                tuple(int(p) for p in m.group("ver").split("_")), url, name)
    return out


def _page(url, opener=None):
    from ... import __version__
    if not allowed(url):
        raise big_download.NotAllowed("PAD does not read %s" % url)
    req = urllib.request.Request(url, headers={
        "User-Agent": "Pinball-Asset-Decryptor/%s" % __version__,
        "Accept": "text/html"})
    with (opener or net.urlopen)(req, timeout=60) as r:
        return r.read(PAGE_BYTES).decode("utf-8", "replace")


def look(key, opener=None):
    """What Stern offers right now for *key* (a watch key): ``{"card",
    "spk"}`` with either left out.  Reads both pages afresh, since Stern
    takes an old build's file down when a new one goes up.  One page that
    cannot be read is all right as long as the other lists the game."""
    texts, errors = [], []
    for url in (os.environ.get(ENV_CARDS) or SD_CARD_PAGE,
                os.environ.get(ENV_CODE) or machine_info.GAME_CODE_PAGE):
        try:
            texts.append(_page(url, opener))
        except Exception as e:                            # noqa: BLE001
            texts.append("")
            errors.append(e)
    got = offers(*texts).get(key) or {}
    if not got and errors:
        raise errors[0]
    return got


def file_at(offer, folder):
    """The card image of *offer* already in *folder* and whole, or ``""``.
    An image is only ever given its real name once it is whole."""
    path = os.path.join(folder, offer["name"])
    return path if os.path.isfile(path) and os.path.getsize(path) else ""


def get_card(offer, folder, *, progress=None, cancel=None, log=None,
             opener=None):
    """Download *offer*'s card image into *folder*, check it, and unpack it;
    returns the image's path.  ``progress(step, done, total)`` with *step*
    "download" or "unpack"."""
    have = file_at(offer, folder)
    if have:
        return have
    url = offer["url"]
    facts = big_download.ask(url, allow=allowed, opener=opener)
    zipped = _file(url).lower().endswith(".zip")
    path = os.path.join(folder, offer["name"] + (".zip" if zipped else ""))
    todo = facts["size"] - big_download.held(path, facts)
    if zipped:
        inside = big_download.zip_contents(url, facts["size"], allow=allowed,
                                           opener=opener)
        images = [(n, s) for n, s in inside
                  if n.lower().endswith(IMAGES)]
        if len(images) != 1:
            raise big_download.WrongFile(
                "the download does not hold one card image")
        full = images[0][1]
        # an NTFS (or Linux, Mac) drive stores the card's empty parts as
        # nothing; a card never held over twice its zip
        on_disk = (min(full, 2 * facts["size"])
                   if sparse_card.volume_facts(folder)[2] else full)
        big_download.need_room(folder, todo + on_disk, full)
    else:
        big_download.need_room(folder, todo, facts["size"])

    def came(done, total):
        if progress:
            progress("download", done, total)

    if not os.path.isfile(path):
        big_download.fetch(url, path, facts, progress=came, cancel=cancel,
                           allow=allowed, opener=opener)
    if not zipped:
        return path

    def unpacked(done, total):
        if progress:
            progress("unpack", done, total)
        if cancel and cancel():
            raise big_download.Cancelled()

    return _unpack_card(path, offer["name"], folder, unpacked, log)


def _unpack_card(path, name, folder, progress, log):
    """The one image in the zip at *path*, unpacked into *folder* as *name*
    (never the name the zip gives it)."""
    try:
        with zipfile.ZipFile(path) as z:
            member = [i.filename for i in z.infolist() if i.filename.lower()
                      .endswith(IMAGES)][0]
        got = sparse_card.import_card(path, folder, progress=progress,
                                      log=log, replace=False)
    except FileExistsError as e:
        got = e.args[0]
        member = got
    want = os.path.join(folder, name)
    if os.path.basename(member) != name and got != want:
        os.replace(got, want)
        got = want
    os.remove(path)
    return got


def get_stick(offer, folder, work, *, progress=None, cancel=None,
              opener=None):
    """Put *offer*'s ``.spk`` update into *folder* (a USB stick), ready for
    the machine; returns the names written.  The zip waits in *work* while
    it comes in, so a stick never holds half of one."""
    os.makedirs(work, exist_ok=True)
    _prune(work)
    url = offer["url"]
    facts = big_download.ask(url, allow=allowed, opener=opener)
    zipped = _file(url).lower().endswith(".zip")
    path = os.path.join(work, offer["name"] + (".zip" if zipped else ""))
    todo = facts["size"] - big_download.held(path, facts)
    pieces = (big_download.zip_contents(url, facts["size"], allow=allowed,
                                        opener=opener)
              if zipped else [(offer["name"], facts["size"])])
    pieces = [(os.path.basename(n), s) for n, s in pieces]
    if not pieces or not all(_PIECE.match(n) for n, _s in pieces):
        raise big_download.WrongFile("the download does not hold an update")
    total = sum(s for _n, s in pieces)
    big_download.need_room(work, todo)
    big_download.need_room(folder, total, max(s for _n, s in pieces))

    def came(done, size):
        if progress:
            progress("download", done, size)

    if not os.path.isfile(path):
        big_download.fetch(url, path, facts, progress=came, cancel=cancel,
                           allow=allowed, opener=opener)
    done, wrote = 0, []
    try:
        z = zipfile.ZipFile(path) if zipped else None
        try:
            members = ([(os.path.basename(i.filename), i)
                        for i in z.infolist() if not i.is_dir()]
                       if z else [(offer["name"], None)])
            for name, info in members:
                if not _PIECE.match(name):
                    raise big_download.WrongFile(
                        "the download does not hold an update")
                dst = os.path.join(folder, name)
                wrote.append(name)
                with (z.open(info) if z else open(path, "rb")) as src, \
                        open(dst + big_download.PART, "wb") as out:
                    while True:
                        if cancel and cancel():
                            raise big_download.Cancelled()
                        b = src.read(big_download.CHUNK)
                        if not b:
                            break
                        out.write(b)
                        done += len(b)
                        if progress:
                            progress("copy", done, total)
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(dst + big_download.PART, dst)
        finally:
            if z:
                z.close()
    except BaseException:
        for name in wrote:                 # half an update is no use
            for p in (name, name + big_download.PART):
                try:
                    os.remove(os.path.join(folder, p))
                except OSError:
                    pass
        raise
    os.remove(path)
    return wrote


def _prune(work, days=14):
    """Drop update downloads nobody came back to."""
    try:
        for name in os.listdir(work):
            p = os.path.join(work, name)
            if os.path.isfile(p) and \
                    time.time() - os.path.getmtime(p) > days * 86400:
                os.remove(p)
    except OSError:
        pass
