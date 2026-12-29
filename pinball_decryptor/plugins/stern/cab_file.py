"""PAD-2676: Expression light shows in a .json file, to keep as a backup or load into another project.

silentcorp_co (Discord): "I'd love to have a way to back these up and/or easily repurpose them across projects."

The file is ``{format, version, game: {maker, key, label}, shows: [...], recordings: {name: {source, places, data}}}``:
the shows as the project keeps them (:func:`.cab_shows.norm_show`, a JJP / Spooky / PB / BoF show's ``song`` with them),
each with ``song_name`` for whoever reads the file, and the recordings (:mod:`.cab_rec`) those shows play, as base64 of
their zlib-packed bytes. *game* says whose songs the shows go with: the page keeps them only on that same game.

A file may come from anyone, so nothing in it is trusted: every value goes through the same rules as the page's own
edits, text loses its control characters (the cards' files are lines), and a recording is unpacked to a limit.
"""
import base64
import binascii
import json
import os
import zlib

from . import cab_rec as CR
from . import cab_shows as CS

FORMAT = "pad-light-shows"
VERSION = 1
FILE_TYPES = [("PAD light shows", "*.json"), ("All files", "*.*")]
#: the biggest file written or read, and the biggest recording unpacked from one
FILE_MAX = 64 << 20
REC_MAX = 2 * CR.BYTES_MAX

NOT_OURS = "%s is not a file of light shows saved by PAD."
NEWER = "%s was saved by a newer version of PAD. Update PAD, then load it again."
NONE_IN = "%s has no light shows in it."
TOO_BIG = "These shows and their recordings are too big for one file. Save the shows one at a time."


class ShowFileError(ValueError):
    """A file that cannot be written or read, in words for the page."""


# ---- writing -----------------------------------------------------------------------------------------------------
def dump(shows, game, recs):
    """The file's text. *shows*: the project's, each with ``song_name`` added; *game* ``{maker, key, label}``; *recs*:
    ``{name: (source, places, bytes, kind)}``, of which only those the shows play go in. PAD-2683: with no shows, all of
    them do (a pattern saved on its own)."""
    used = {n for s in shows for n in CS.recs_of(s)}
    out = {"format": FORMAT, "version": VERSION, "game": {k: str(game.get(k) or "") for k in ("maker", "key", "label")},
           "shows": list(shows)}
    kept = {n: dict({"source": src, "places": places,
                     "data": base64.b64encode(zlib.compress(data, 9)).decode("ascii")}, **({"kind": kind} if kind else {}))
            for n, (src, places, data, kind) in sorted(recs.items()) if n in used or not shows}
    if kept:
        out["recordings"] = kept
    text = json.dumps(out, indent=1, ensure_ascii=False) + "\n"
    if len(text.encode("utf-8")) > FILE_MAX:
        raise ShowFileError(TOO_BIG)
    return text


def write(path, text):
    """*text* as *path*, whole or not at all (a backup being replaced is never left half written)."""
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


# ---- reading -----------------------------------------------------------------------------------------------------
def _text(v, most=200):
    return "".join(c if c.isprintable() else " " for c in v[:most]).strip() if isinstance(v, str) else ""


def _plain(d):
    """*d*'s plain values: whole numbers, yes / no, and text without control characters."""
    return {k: _text(v) if isinstance(v, str) else v for k, v in d.items() if isinstance(v, (str, int))}


def _show(raw):
    s = _plain(raw)
    for lane in CS.STEP_KEYS:
        if isinstance(raw.get(lane), list):
            s[lane] = [_plain(st) for st in raw[lane][:CS.STEPS_MAX] if isinstance(st, dict)]
    out = CS.norm_show(s)
    out["song"] = s.get("song") if isinstance(s.get("song"), str) else ""
    out["song_name"] = s.get("song_name") if isinstance(s.get("song_name"), str) else ""
    return out


def read(path):
    """``{"game": {maker, key, label}, "shows": [...], "recordings": {...}}`` of the file *path*: the shows normalized,
    each with ``song`` and ``song_name`` ("" for none); the recordings as they are, for :func:`recording`."""
    name = os.path.basename(path)
    if os.path.getsize(path) > FILE_MAX:
        raise ShowFileError(NOT_OURS % name)
    with open(path, "rb") as f:
        raw = f.read()
    try:
        d = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise ShowFileError(NOT_OURS % name) from None
    if not isinstance(d, dict) or d.get("format") != FORMAT or not isinstance(d.get("version"), int):
        raise ShowFileError(NOT_OURS % name)
    if d["version"] > VERSION:
        raise ShowFileError(NEWER % name)
    shows = d.get("shows")
    shows = [_show(s) for s in shows[:CS.SHOWS_MAX] if isinstance(s, dict)] if isinstance(shows, list) else []
    recs = d.get("recordings")
    if not shows and not (isinstance(recs, dict) and recs):
        raise ShowFileError(NONE_IN % name)
    game = d.get("game") if isinstance(d.get("game"), dict) else {}
    return {"game": {k: _text(game.get(k)) for k in ("maker", "key", "label")}, "shows": shows,
            "recordings": recs if isinstance(recs, dict) else {}}


def _place(p):
    return {"name": _text(p.get("name")), "lane": 1 if CS._int(p.get("lane"), 0, 1, 0) else 0,
            "side": CS._int(p.get("side"), -1, 1, 0), "u": CS._int(p.get("u"), 0, 1000, 0)}


def recording(opened, name):
    """Recording *name* of an opened file: ``(source, places, bytes, kind)``, or None when it is missing or
    damaged."""
    r = opened["recordings"].get(name)
    if not isinstance(r, dict) or not isinstance(r.get("data"), str) or not isinstance(r.get("places"), list):
        return None
    try:
        un = zlib.decompressobj()
        data = un.decompress(base64.b64decode(r["data"], validate=True), REC_MAX)
    except (ValueError, binascii.Error, zlib.error):
        return None
    head = CR.unpack_head(data)
    if not un.eof or head is None or head[2] != len(r["places"]) or not all(isinstance(p, dict) for p in r["places"]):
        return None
    return _text(r.get("source")), [_place(p) for p in r["places"]], data, \
        CR.PATTERN if r.get("kind") == CR.PATTERN else ""
