"""What the app works out from a Stern game program, shipped for Stern's own releases (PAD-2331).

The first look at a card reads three things from its game program: the port a mode needs
(:mod:`.port_derive`), the table of the game's own modes and the operator menu's words for their
settings (:mod:`.stock_reader`). For a program in ``data/shipped_reads.json.xz`` the answers come
with the app. They are byte for byte what the readers make of the same program, and they are put
into the same cache folders a read on this computer fills, so nothing after the readers can tell
the two apart. In particular a shipped answer's port is a DERIVED one: not proven, and its modes
stay off the card until a Try it ran it here.

One entry per program, by its SHA-1::

    {"game", "version", "card",
     "rev": stock_reader.READER_REV, "table": "<the table's text>", "captions": {AD_NAME: words},
     "port": "<the port's text>", "side": {<its sidecar, without timings>}}

``port`` and ``side`` are there only for a build no shipped port fits. An answer made by an older
reader, or from other reference ports, is not used: the program is read as any unknown one is.
``scripts/make_shipped_reads.py`` writes the file; ``--check`` works every answer out again.
"""

import json
import lzma
import os

DATA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "shipped_reads.json.xz")
DATA_FORMAT = 1
#: set (to anything) to work everything out, as for a program the app does not know: what the
#: script and the tests compare the shipped answers with
OFF_ENV = "PAD_NO_SHIPPED_READS"

_cache = {}


def builds(path=None):
    """``{program sha1: entry}`` (cached), or ``{}`` when the file is missing or unreadable:
    every program is then worked out."""
    if os.environ.get(OFF_ENV):
        return {}
    path = path or DATA_PATH
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (st.st_size, st.st_mtime_ns)
    hit = _cache.get(path)
    if hit and hit[0] == key:
        return hit[1]
    try:
        with lzma.open(path, "rt", encoding="utf-8") as f:
            data = json.load(f)
        got = data.get("builds") if data.get("format") == DATA_FORMAT else None
        got = {k: v for k, v in got.items() if isinstance(v, dict)
               and isinstance(v.get("game"), str) and isinstance(v.get("version"), str)} \
            if isinstance(got, dict) else {}
    except (OSError, ValueError, EOFError, AttributeError, lzma.LZMAError):
        got = {}
    _cache[path] = (key, got)
    return got


def save(entries, path=None):
    """Write *entries* as the data file, sorted so that the same answers give the same bytes."""
    path = path or DATA_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    raw = json.dumps({"format": DATA_FORMAT, "builds": entries}, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(lzma.compress(raw, preset=9 | lzma.PRESET_EXTREME))
    os.replace(tmp, path)


def label(sha1):
    """``"<game> <version>"`` of a program Stern shipped, or None."""
    e = builds().get(sha1)
    return "%s %s" % (e["game"], e["version"]) if e else None


def labels():
    return ["%s %s" % (e["game"], e["version"]) for e in builds().values()]


def table(sha1):
    """The table text of this program as the current reader makes it, or None."""
    from .stock_reader import READER_REV
    e = builds().get(sha1) or {}
    text = e.get("table")
    return text if e.get("rev") == READER_REV and isinstance(text, str) and text else None


def captions(sha1):
    """``{AD_NAME: caption}`` of this program ("" = the menu has no words for it), or None."""
    from .stock_reader import READER_REV
    e = builds().get(sha1) or {}
    got = e.get("captions")
    return got if e.get("rev") == READER_REV and isinstance(got, dict) else None


def port(sha1, key):
    """``(port text, sidecar)`` of this program when it was derived from exactly what *key* names
    (the program, the drafting revision, the reference ports, recipes and event maps), or None."""
    e = builds().get(sha1) or {}
    text, side = e.get("port"), e.get("side")
    if not isinstance(side, dict) or not isinstance(text, str) or side.get("key") != key:
        return None
    return (text, side) if text or not side.get("ok") else None


def without_timings(side):
    """A derived port's sidecar without how long the work took: all that differs between two
    derivations of the same program."""
    out = {k: v for k, v in side.items() if k != "seconds"}
    if isinstance(out.get("drafts"), dict):
        out["drafts"] = {n: {k: v for k, v in d.items() if k != "seconds"}
                         for n, d in out["drafts"].items()}
    return out
