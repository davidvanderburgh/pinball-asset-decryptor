"""The Mod library (PAD-2287): shared mod packs the app can list and install.

The list is ``modlibrary/index.json`` in PAD's own GitHub repository, read as plain files
(:data:`config.LIBRARY_URL`): no server and no account.  Every pack in it was looked at by the
maintainer before it was listed (``modlibrary/README.md`` has the rules).

The app trusts the list no further than it can check:

* an entry must be whole and point at this repository (its raw files or its release downloads);
  one bad entry is dropped, never the whole list;
* a pack is taken only at the exact size and SHA-256 the list gives;
* :func:`check_pack` runs the rules a program can check again on the user's machine (no programs or
  scripts, no whole games, no card files);
* the pack then goes through the same import, with the same questions, as a zip picked by hand.

The last good list and its pictures are kept beside settings.json (:func:`cache_dir`), so the page
still shows offline.  A server started for tests or captures (``PAD_UI_NO_UPDATE_CHECK``) never
reads the real list: only one ``PAD_LIBRARY_URL`` names.

No UI in here; the page is ``webui/tabs/modpack.py``.
"""

import hashlib
import json
import os
import re
import time
import urllib.parse
import urllib.request
import zipfile

from . import config, net

FORMAT = 1
#: seconds before the list is read again by itself, and after a read that failed
INTERVAL = 6 * 3600
RETRY = 10 * 60
REQUEST_TIMEOUT = 15
MAX_INDEX = 1024 * 1024
MAX_PREVIEW = 2 * 1024 * 1024
MAX_PACK = 1024 * 1024 * 1024
#: what a pack may unpack to, and how many files it may hold
MAX_UNPACKED = 4 * 1024 * 1024 * 1024
MAX_MEMBERS = 50000

PREVIEW_EXTS = (".jpg", ".jpeg", ".png", ".webp")
#: what a pack may ask of the project beyond its game (``needs``); an entry asking for something
#: else was made for a newer PAD
NEEDS = ("attract",)

#: programs and scripts: never in a listed pack
CODE_EXTS = (".so", ".exe", ".dll", ".dylib", ".sys", ".com", ".scr", ".msi", ".bat", ".cmd", ".ps1",
             ".vbs", ".vbe", ".wsf", ".hta", ".lnk", ".jar", ".class", ".py", ".pyc", ".pyw", ".pyd",
             ".sh", ".bash", ".elf", ".o", ".a", ".ko", ".deb", ".rpm", ".apk", ".app", ".js", ".mjs",
             ".lua", ".gd", ".gdc", ".pl", ".rb", ".php", ".c", ".cpp", ".h", ".service", ".desktop")
_CODE_MAGIC = (b"\x7fELF", b"MZ", b"#!", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe",
               b"!<arch>\n")

_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,60}\Z")
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_VERSION = re.compile(r"[0-9][0-9A-Za-z.]{0,15}\Z")


class LibraryError(Exception):
    """Something about the list or a pack the user should read as it is."""


# ---- where things are ---------------------------------------------------------------------------
def index_url():
    return config.LIBRARY_URL


def allowed():
    """Whether this run may read the list: there is an address, and a server started for tests or
    captures was given one of its own."""
    return bool(index_url()) and (bool(os.environ.get("PAD_LIBRARY_URL"))
                                  or not os.environ.get("PAD_UI_NO_UPDATE_CHECK"))


def cache_dir():
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "mod_library")


def _cache_file():
    return os.path.join(cache_dir(), "index.json")


def user_agent():
    from .. import __version__
    return "Pinball-Asset-Decryptor/%s (mod library)" % __version__


def file_url(ref, base=None):
    """The full address of a list's file, or ``""`` when it is not one the app will read: a file
    beside the list, this repository's raw files, or its release downloads."""
    base = base or index_url()
    if not isinstance(ref, str) or not ref or "\\" in ref:
        return ""
    url = urllib.parse.urljoin(base, ref)
    folder = base.rsplit("/", 1)[0] + "/"
    got = urllib.parse.urlsplit(url)
    if (".." in urllib.parse.unquote(got.path).split("/") or got.username or got.query
            or got.fragment):
        return ""
    ours = ("https://raw.githubusercontent.com/%s/" % config.GITHUB_REPO,
            "https://github.com/%s/releases/download/" % config.GITHUB_REPO)
    return url if url.startswith((folder,) + ours) else ""


# ---- the list -----------------------------------------------------------------------------------
def _text(v, most):
    if not isinstance(v, str):
        return ""
    return " ".join(v.split())[:most]


def _words(v):
    return [x.strip().lower() for x in v if isinstance(x, str) and x.strip()] \
        if isinstance(v, list) else []


def _file(raw, base, most, exts):
    """``{url, size, sha256}`` of a list's file, or a :class:`LibraryError`."""
    if not isinstance(raw, dict):
        raise LibraryError("a file is missing")
    url = file_url(raw.get("url"), base)
    if not url:
        raise LibraryError("a file is not in the library's own place")
    if not urllib.parse.urlsplit(url).path.lower().endswith(exts):
        raise LibraryError("a file is of the wrong kind")
    size, sha = raw.get("size"), str(raw.get("sha256") or "").lower()
    if isinstance(size, bool) or not isinstance(size, int) or not 0 < size <= most:
        raise LibraryError("a file's size is missing or too large")
    if not _SHA.match(sha):
        raise LibraryError("a file's SHA-256 is missing")
    return {"url": url, "size": size, "sha256": sha}


def clean_entry(raw, base=None):
    """One entry of the list, checked, or a :class:`LibraryError` that says what is wrong with it."""
    if not isinstance(raw, dict):
        raise LibraryError("not an entry")
    pid = raw.get("id")
    if not isinstance(pid, str) or not _ID.match(pid):
        raise LibraryError("its id is missing or not plain lower-case words with dashes")
    out = {"id": pid, "name": _text(raw.get("name"), 80), "author": _text(raw.get("author"), 60),
           "maker": _text(raw.get("maker"), 30).lower(), "games": _text(raw.get("games"), 120),
           "about": _text(raw.get("about"), 600), "note": _text(raw.get("note"), 400),
           "version": str(raw.get("version") or ""), "added": _text(raw.get("added"), 10),
           "eras": _words(raw.get("eras")), "match": _words(raw.get("match")),
           "needs": _words(raw.get("needs"))}
    for k in ("name", "author", "maker", "games", "about"):
        if not out[k]:
            raise LibraryError("it has no %s" % k)
    if not _VERSION.match(out["version"]):
        raise LibraryError("its version is missing")
    out["pack"] = _file(raw.get("pack"), base, MAX_PACK, (".zip",))
    out["preview"] = _file(raw.get("preview"), base, MAX_PREVIEW, PREVIEW_EXTS) \
        if raw.get("preview") else None
    return out


def parse_index(data, base=None):
    """``(entries, [(id, what is wrong)])`` of a list (its JSON, read).  A list of a later format
    is a :class:`LibraryError`; a bad entry is only left out."""
    if not isinstance(data, dict) or not isinstance(data.get("packs"), list):
        raise LibraryError("The Mod library's list could not be read.")
    if data.get("format") != FORMAT:
        raise LibraryError("The Mod library's list needs a newer version of PAD.")
    good, bad, seen = [], [], set()
    for raw in data["packs"]:
        pid = raw.get("id") if isinstance(raw, dict) else None
        try:
            e = clean_entry(raw, base)
            if e["id"] in seen:
                raise LibraryError("its id is used twice")
        except LibraryError as err:
            bad.append((str(pid or "?"), str(err)))
            continue
        seen.add(e["id"])
        good.append(e)
    return good, bad


def _get(url, most, opener=None):
    req = urllib.request.Request(url, headers={"User-Agent": user_agent()})
    with (opener or net.urlopen)(req, timeout=REQUEST_TIMEOUT) as resp:
        data = resp.read(most + 1)
    if len(data) > most:
        raise LibraryError("The Mod library sent more than it should have.")
    return data


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _record():
    try:
        with open(_cache_file(), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    # a list kept from another address (a test's, a changed setting) is not this one's
    return got if isinstance(got, dict) and got.get("url") == index_url() else {}


def cached():
    """``(entries, seconds since 1970 of the read)`` of the last good list, ``([], 0)`` when none."""
    rec = _record()
    try:
        return parse_index(rec.get("index"))[0], float(rec.get("read") or 0)
    except (LibraryError, TypeError, ValueError):
        return [], 0


def due(now=None):
    rec = _record()
    now = time.time() if now is None else now
    try:
        tried = float(rec.get("tried") or 0)
    except (TypeError, ValueError):
        tried = 0
    return not 0 <= now - tried < (INTERVAL if rec.get("ok") else RETRY)


def fetch(opener=None, now=None):
    """Read the list and keep it: its entries.  A read that fails keeps the last good list and raises
    :class:`LibraryError`.  Never on the UI thread."""
    now = time.time() if now is None else now
    rec = dict(_record(), url=index_url(), tried=now, ok=False)
    why = None
    try:
        data = json.loads(_get(index_url(), MAX_INDEX, opener).decode("utf-8"))
        entries, _bad = parse_index(data)
        rec.update(index=data, read=now, ok=True)
    except LibraryError as e:
        why = str(e)
    except ValueError:
        why = "The Mod library's list could not be read."
    except Exception:                                   # noqa: BLE001 - any network trouble
        why = "PAD could not reach the Mod library."
    try:
        _write(_cache_file(), json.dumps(rec, indent=1).encode("utf-8"))
    except OSError:
        pass                                            # shown this time, just not kept
    if why:
        raise LibraryError(why)
    return entries


def preview(entry, opener=None, network=True):
    """The path of an entry's picture (kept once read), ``""`` when it has none or it cannot be read."""
    p = entry.get("preview")
    if not p:
        return ""
    ext = os.path.splitext(urllib.parse.urlsplit(p["url"]).path)[1].lower()
    path = os.path.join(cache_dir(), "previews", p["sha256"][:32] + ext)
    if os.path.isfile(path) and os.path.getsize(path) == p["size"]:
        return path
    if not network:
        return ""
    try:
        data = _get(p["url"], MAX_PREVIEW, opener)
        if len(data) != p["size"] or hashlib.sha256(data).hexdigest() != p["sha256"]:
            return ""
        _write(path, data)
    except Exception:                                   # noqa: BLE001 - a missing picture only
        return ""
    return path


# ---- does it fit --------------------------------------------------------------------------------
def fits(entry, maker, era="", game=""):
    """Why *entry* is not for the open project, or ``""``.  *game* is the name of the card or update
    the project came from; a project that names none is not refused here (the import's own check asks)."""
    if any(n not in NEEDS for n in entry["needs"]):
        return "Needs a newer version of PAD."
    if entry["maker"] != maker or (entry["eras"] and era and era not in entry["eras"]):
        return "Made for %s." % entry["games"]
    game = os.path.basename((game or "").replace("\\", "/")).lower()
    if entry["match"] and game and not game.startswith(tuple(entry["match"])):
        return "Made for %s." % entry["games"]
    return ""


def project_game(folder):
    """The name of the card or update *folder* was extracted from, ``""`` when it does not say."""
    from .extract_source import read_extract_source
    try:
        return str((read_extract_source(folder) or {}).get("input_name") or "")
    except Exception:                                   # noqa: BLE001
        return ""


def project_refusal(entry, folder):
    """Why the project itself cannot take what *entry* brings, or ``""``.  May read the project's card:
    never on the UI thread."""
    if "attract" not in entry["needs"]:
        return ""
    from ..plugins.stern import attract_items, clip_variants
    try:
        prof = clip_variants.project_title(folder, probe=True)
        return attract_items.title_refusal(prof) or attract_items.project_refusal(folder, prof)
    except Exception:                                   # noqa: BLE001 - unreadable: the build says
        return ""


# ---- a pack -------------------------------------------------------------------------------------
def check_pack(path):
    """What in the zip at *path* breaks the library's rules (``[]`` when nothing does)."""
    from . import game_file, modpack
    try:
        zf = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile):
        return ["It is not a zip file."]
    out = []
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_MEMBERS:
            return ["It holds more than %d files." % MAX_MEMBERS]
        if sum(i.file_size for i in infos) > MAX_UNPACKED:
            return ["It unpacks to more than %d GB." % (MAX_UNPACKED >> 30)]
        seen = set()
        for i in infos:
            name = i.filename.replace("\\", "/")
            parts = name.rstrip("/").split("/")
            if (name.startswith("/") or ":" in name or any(p in ("", ".", "..") for p in parts)
                    or any(ord(c) < 32 for c in name)):
                out.append("%r is not a plain file name." % i.filename)
                continue
            if (i.external_attr >> 16) & 0o170000 == 0o120000:
                out.append("%s is a link, not a file." % name)
                continue
            if name.lower() in seen:
                out.append("%s is in it twice." % name)
            seen.add(name.lower())
            if name.endswith("/"):
                continue
            if parts[0] == modpack.CARD_DIR:
                out.append("%s is a file of the card itself." % name)
            elif parts[0] == modpack.MODES_DIR:
                out.append("%s belongs to a whole game or its modes." % name)
            elif name.lower().endswith(CODE_EXTS):
                out.append("%s is a program or script." % name)
            else:
                try:
                    with zf.open(i) as f:
                        head = f.read(8)
                except Exception:                       # noqa: BLE001 - encrypted, damaged, odd method
                    out.append("%s cannot be read." % name)
                    continue
                if head.startswith(_CODE_MAGIC):
                    out.append("%s is a program or script." % name)
        try:
            man = json.loads(zf.read(modpack.MANIFEST_NAME).decode("utf-8"))
        except Exception:                               # noqa: BLE001
            man = None
        if not isinstance(man, dict):
            out.append("It has no mod pack description (%s)." % modpack.MANIFEST_NAME)
        elif man.get("card_files"):
            out.append("It names files replaced on the card itself.")
    if game_file.game_file_about(path) is not None:
        out.append("It is a whole game.")
    elif modpack.modes_file_about(path) is not None:
        out.append("It is a file of modes.")
    return out


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def download(entry, progress_cb=None, cancel_cb=None, opener=None):
    """Bring *entry*'s pack here, checked, and return its path.  ``progress_cb(done, total)``.  A pack
    already here at the right SHA-256 is not read again.  Raises :class:`LibraryError` with words for the
    user, or ``InterruptedError`` when *cancel_cb* said so."""
    from .updater import download_installer
    p = entry["pack"]
    folder = os.path.join(cache_dir(), "packs")
    path = os.path.join(folder, "%s-%s.zip" % (entry["id"], entry["version"]))
    try:
        os.makedirs(folder, exist_ok=True)
        here = os.path.isfile(path) and os.path.getsize(path) == p["size"] \
            and _sha256(path) == p["sha256"]
        if not here:
            for old in os.listdir(folder):              # one pack is kept, not every one ever tried
                try:
                    os.remove(os.path.join(folder, old))
                except OSError:
                    pass
            # stops a server that sends more than the list promised
            over = []

            def _progress(n):
                if n > p["size"]:
                    over.append(n)
                elif progress_cb:
                    progress_cb(n, p["size"])
            try:
                download_installer(p["url"], path, expected_sha256=p["sha256"],
                                   expected_size=p["size"], progress_cb=_progress,
                                   cancel_cb=lambda: bool(over) or bool(cancel_cb and cancel_cb()),
                                   opener=opener)
            except InterruptedError:
                if over:
                    raise LibraryError("The download is not the pack the library lists, so it was "
                                       "thrown away.")
                raise
    except (LibraryError, InterruptedError):
        raise
    except OSError:
        raise LibraryError("PAD could not download the pack. Check the internet connection and the free "
                           "space on this PC, then try again.")
    except Exception:                                   # noqa: BLE001 - the updater's own size/hash error
        raise LibraryError("The download is not the pack the library lists, so it was thrown away.")
    bad = check_pack(path)
    if bad:
        try:
            os.remove(path)
        except OSError:
            pass
        raise LibraryError("This pack breaks the library's rules, so it was not installed: %s" % bad[0])
    return path
