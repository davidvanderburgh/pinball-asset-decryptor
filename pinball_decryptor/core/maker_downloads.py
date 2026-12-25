"""Bring a maker's newer game code home from the maker's own page (PAD-2446).

Stern's came first (PAD-2443, ``plugins/stern/stern_downloads.py``: two pages,
card images and USB updates).  Every other maker that puts a file on a public
page joins with :func:`register`: how its page names the files, the servers
they live on, and what the download holds.  The reading, the checking and the
unpacking are here, the same for all of them.

* Nothing comes down until the owner presses Get.
* The page is read afresh then: a maker takes an old build's file down when a
  new one goes up.
* Nothing from a page is trusted.  An address must be https on one of the
  maker's servers, before and after a redirect, and a name must read as a
  plain file name before it becomes a path.
* What came down must be the machine's game: the same reader that added the
  machine reads the file too.
* A maker's update can need an earlier one on the machine first.  Its plugin
  then offers that one (PAD-2449, Pinball Brothers).

A maker whose page turns PAD away, or that only links a web page, is not
worked around: it is not registered, and *none* says why for one game.
"""

import html
import os
import re
import urllib.parse
import urllib.request
import zipfile
import zlib
from dataclasses import dataclass, field

from . import big_download, code_watch, net, seven_zip

PAGE_BYTES = 8 * 1024 * 1024
#: an archive nothing here could open
KEPT = "download.7z"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._()+-]{0,150}$")
#: what ends an address in a page's text (its attribute's quote, a tag...)
_ENDS = re.compile(r"[\s\"'<>]|\\(?!/)|&quot;")

_makers = {}


@dataclass(frozen=True)
class Maker:
    #: ``files(page text) -> {release key: (version, [addresses])}``; None =
    #: the maker's plugin has a downloader of its own
    files: object = None
    #: the servers its files live on; ``.name`` = any server under that name
    hosts: tuple = ()
    #: "" = the download is the file; else the ending of the one file the
    #: download holds (".fun", ".img")
    holds: str = ""
    #: release key -> why that game has no file to get
    none: dict = field(default_factory=dict)
    #: ``name(title, version words, the archive's own name)`` -> what the
    #: unpacked file is called
    name: object = None
    #: ``find(release key, the machine's build, page address, read)`` for a
    #: maker whose files are pages away from the listing, or that wants its
    #: builds put on in order; used instead of *files*.  ``read(address)``
    #: gives the text of a page on *hosts*.  See :func:`look`.
    find: object = None
    #: True when most of its updates hold only what changed since the last
    #: one, so there is no whole game in them to move a project onto
    patches: bool = False


def register(mfr, files=None, hosts=(), holds="", none=None, name=None,
             find=None, patches=False):
    _makers[mfr] = Maker(files, tuple(hosts), holds, dict(none or {}), name,
                         find, patches)


def patches(mfr):
    """True when this maker's updates mostly hold only what changed."""
    return mfr in _makers and _makers[mfr].patches


def offered(mfr):
    """True when PAD can get this maker's newer code."""
    return mfr in _makers


def why_not(mfr, key=""):
    """Why PAD can't get the newer code of *key*, or ``""`` when it can."""
    m = _makers.get(mfr)
    if m is None:
        return "The maker has no file PAD can download."
    return m.none.get(key or "", "")


# -- reading a page (the plugins' parsers use these) --------------------------

def address_at(text, pos):
    """The whole address the character at *pos* of a page's *text* is part
    of, or ``""`` when it is no full address."""
    a = pos
    while a > 0 and text[a - 1] not in "\"'<> \t\r\n":
        a -= 1
    a = max(a, text.rfind("&quot;", a, pos) + len("&quot;")
            if text.rfind("&quot;", a, pos) >= 0 else a)
    m = _ENDS.search(text, pos)
    url = html.unescape(text[a:m.start() if m else len(text)]
                        .replace("\\/", "/")).strip()
    if url.startswith("//"):
        url = "https:" + url
    return url if url.startswith(("https://", "http://")) else ""


def note(found, key, version, url):
    """Add one file of a page to *found*: the newest build wins, and every
    address of that build is kept, in the page's order."""
    have = found.get(key)
    if have is None or version > have[0]:
        have = found[key] = (version, [])
    if version == have[0] and url and url not in have[1]:
        have[1].append(url)


def versions(found):
    """What a daily check keeps of a *files* answer."""
    return {k: v for k, (v, _urls) in found.items()}


# -- the file ------------------------------------------------------------------

def _stub_host():
    got = urllib.parse.urlsplit(os.environ.get(code_watch.ENV_URL) or "")
    return got.netloc if got.hostname in ("127.0.0.1", "localhost") else ""


def allowed(mfr, url):
    """True for an https address on one of the maker's own servers (and for
    the stub on this computer a test pointed the pages at)."""
    m = _makers.get(mfr)
    try:
        u = urllib.parse.urlsplit(url)
        stub = _stub_host()
        if stub and u.scheme == "http" and u.netloc == stub:
            return True
        host = (u.hostname or "").lower()
        return bool(m and u.scheme == "https" and u.port in (None, 443)
                    and not u.username
                    and any(host.endswith(h) if h.startswith(".")
                            else host == h for h in m.hosts))
    except ValueError:
        return False


def user_agent():
    from .. import __version__
    return "Pinball-Asset-Decryptor/%s" % __version__


def _page(url, opener=None):
    req = urllib.request.Request(url, headers={
        "User-Agent": user_agent(),
        "Accept": "text/html"})
    with (opener or net.urlopen)(req, timeout=60) as r:
        return r.read(PAGE_BYTES).decode("utf-8", "replace")


def _reader(mfr, opener):
    """``read(address)`` for a plugin that follows a page's links: only on
    the maker's own servers, before and after a redirect."""
    def read(url):
        if not allowed(mfr, url):
            raise OSError("the maker's page links outside its own site")
        req = urllib.request.Request(url, headers={
            "User-Agent": user_agent(), "Accept": "text/html"})
        with (opener or net.urlopen)(req, timeout=60) as r:
            end = getattr(r, "geturl", lambda: url)()
            if not allowed(mfr, end):
                raise OSError("the maker's page links outside its own site")
            return r.read(PAGE_BYTES).decode("utf-8", "replace")
    return read


def look(mfr, key, opener=None, have=()):
    """What the maker offers right now for the release *key*, a machine on
    build *have* asking: ``{"mfr", "key", "version", "urls"}``, or None.  A
    maker's own *find* can add ``"name"`` (what the file is called, when its
    address doesn't say), ``"note"`` (what to know before it goes on the
    machine) and ``"why"`` (it has that build, but no file PAD can get)."""
    m = _makers[mfr]
    if m.find:
        got = m.find(key, tuple(have or ()), code_watch.page_url(mfr, key),
                     _reader(mfr, opener))
        if not got:
            return None
        got = dict(got, mfr=mfr, key=key, version=tuple(got["version"]),
                   urls=[u for u in got["urls"] if allowed(mfr, u)])
        if not plain(got.get("name")):
            got["name"] = ""
        return got
    got = m.files(_page(code_watch.page_url(mfr, key), opener)).get(key)
    if not got:
        return None
    version, urls = got
    urls = [u for u in urls if allowed(mfr, u)]
    return {"mfr": mfr, "key": key, "version": tuple(version),
            "urls": urls} if urls else None


def url_name(url):
    """The file name an address ends in, or ``""`` when it is not one PAD
    would write."""
    name = urllib.parse.unquote(
        urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1])
    return name if plain(name) else ""


def plain(name):
    return bool(_NAME.match(name or "")) and "." in name.strip(".") and \
        not name.endswith((".", " "))


def place(title, folder):
    """The folder one build is kept in: its own, inside the picked one (a
    maker gives every build the same file name)."""
    words = re.sub(r"[^A-Za-z0-9 ._()+-]+", "", title).strip(" .") or "download"
    if os.path.basename(os.path.normpath(folder)).lower() == words.lower():
        return folder
    return os.path.join(folder, words)


def _free(path):
    """*path*, or the same name in a folder of its own beside it when a file
    is there already (it can be the owner's own build).  The name itself is
    kept: a machine and PAD both know some updates by it."""
    home, name = os.path.split(path)
    n = 2
    while os.path.exists(path):
        path = os.path.join(home, "copy %d" % n, name)
        n += 1
    return path


def check(mfr, key, path):
    """Raise unless the file at *path* is the game *key*.  Another game's
    file is removed; one PAD can't read is left for the owner."""
    from . import lineage, machines
    pr = lineage.card_print(path, True)
    rel = machines.release_info(pr) if pr else None
    if pr and pr.get("manufacturer") == mfr and rel and rel["key"] == key:
        return
    if rel:
        os.remove(path)
        raise big_download.WrongFile(
            "the maker's page gave a file for another game (%s), so PAD "
            "deleted it" % rel["title"])
    raise big_download.WrongFile(
        "PAD can't read the file that came down. It is kept here: %s" % path)


def get(offer, title, words, folder, *, progress=None, cancel=None,
        opener=None):
    """Download *offer* (:func:`look`) into its own folder in *folder*, unpack
    it if need be and check it; returns the file's path.  *title* and *words*
    name the game and the build.  ``progress(step, done, total)`` with *step*
    "download" or "unpack"."""
    mfr = offer["mfr"]
    m = _makers[mfr]

    def allow(url):
        return allowed(mfr, url)

    def tell(step):
        return (lambda done, total: progress(step, done, total)) \
            if progress else None

    url, facts, why = "", None, None
    for u in offer["urls"]:                 # a maker's second server
        try:
            facts = big_download.ask(u, allow=allow, opener=opener)
            url = u
            break
        except (OSError, ValueError) as e:
            why = why or e
    if facts is None:
        raise why or OSError("the maker's page has no file")

    home = place("%s %s" % (title, words), folder)
    os.makedirs(home, exist_ok=True)
    name = offer.get("name") or url_name(url)
    if m.holds:
        path = os.path.join(home, "download.pad")
    else:
        if not name:
            raise big_download.WrongFile("the download's name is not one PAD "
                                         "can use")
        path = os.path.join(home, name)
        if os.path.isfile(path) and os.path.getsize(path) == facts["size"]:
            check(mfr, offer["key"], path)
            return path
        path = _free(path)
        os.makedirs(os.path.dirname(path), exist_ok=True)

    def called(member):
        own = os.path.basename(member.replace("\\", "/"))
        got = m.name(title, words, own) if m.name else own
        if not plain(got) or not got.lower().endswith(m.holds):
            got = re.sub(r"[^A-Za-z0-9._-]+", "_", title) + m.holds
        return os.path.join(home, got)

    if m.name and os.path.isfile(called("")):   # unpacked an earlier time
        check(mfr, offer["key"], called(""))
        return called("")
    kept = os.path.join(home, KEPT)
    if m.holds and os.path.isfile(kept):    # 7-Zip was missing last time
        os.replace(kept, path)
    if os.path.isfile(path) and os.path.getsize(path) != facts["size"]:
        os.remove(path)
    todo = 0 if os.path.isfile(path) else \
        facts["size"] - big_download.held(path, facts)
    out = size = None
    if m.holds:
        try:                                # a zip tells what is in it first
            member, size = _one(big_download.zip_contents(
                url, facts["size"], allow=allow, opener=opener), m.holds)
            out = called(member)
            if os.path.isfile(out) and os.path.getsize(out) == size:
                check(mfr, offer["key"], out)
                return out
        except zipfile.BadZipFile:          # a .7z tells once it is here
            size = None
    big_download.need_room(home, todo + (size or 0),
                           max(facts["size"], size or 0))
    if not os.path.isfile(path):
        big_download.fetch(url, path, facts, progress=tell("download"),
                           cancel=cancel, allow=allow, opener=opener)
    if m.holds:
        path = _unpack(path, m.holds, called, tell("unpack"), cancel)
    check(mfr, offer["key"], path)
    return path


def _one(files, ending):
    want = [(n, s) for n, s in files if n.lower().endswith(ending)
            and not n.startswith("__MACOSX/")]
    if len(want) != 1:
        raise big_download.WrongFile("the download does not hold one %s file"
                                     % ending)
    return want[0]


def _unpack(path, ending, called, progress, cancel):
    """The one *ending* file in the archive at *path*, put beside it under
    *called(its own name)*; the archive goes once it is out."""
    home = os.path.dirname(path)
    part = os.path.join(home, "unpack.pad-part")
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                member, size = _one([(i.filename, i.file_size)
                                     for i in z.infolist()
                                     if not i.is_dir()], ending)
                big_download.need_room(home, size, size)
                done = 0
                with z.open(member) as src, open(part, "wb") as out:
                    while True:
                        if cancel and cancel():
                            raise big_download.Cancelled()
                        b = src.read(big_download.CHUNK)
                        if not b:
                            break
                        out.write(b)
                        done += len(b)
                        if progress:
                            progress(done, size)
        else:
            try:
                member, size, command = seven_zip.look(path)
            except seven_zip.NoTool:
                kept = os.path.join(home, KEPT)
                os.replace(path, kept)
                raise big_download.WrongFile(
                    "this computer has nothing that opens a .7z file. "
                    "Install 7-Zip and press Get again, or unpack it "
                    "yourself: %s" % kept) from None
            except ValueError as e:
                raise big_download.WrongFile(str(e)) from e
            _one([(member, size)], ending)
            big_download.need_room(home, size, size)
            try:
                whole = seven_zip.unpack(command, size, part,
                                         progress=progress, cancel=cancel)
            except ValueError as e:
                raise zipfile.BadZipFile(str(e)) from e
            if not whole:
                raise big_download.Cancelled()
        dst = _free(called(member))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        os.replace(part, dst)
    except (zipfile.BadZipFile, zlib.error, EOFError,
            big_download.WrongFile) as e:
        if os.path.isfile(path):            # no use trying it again
            os.remove(path)
        if not isinstance(e, big_download.WrongFile):
            raise big_download.WrongFile("the download came in damaged, so "
                                         "it was thrown away. Try again.") \
                from e
        raise
    finally:
        try:
            os.remove(part)
        except OSError:
            pass
    os.remove(path)
    return dst
