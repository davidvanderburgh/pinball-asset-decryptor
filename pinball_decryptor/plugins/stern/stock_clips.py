"""The game's own clips, read off an official Spike 2 or Spike 3 card image for the share reel (PAD-2342).

A custom card's extract has no originals: what it wrote *is* the retheme.  A card image of the official release has them
at the same paths.  A clip is only handed over when its MD5 is the one the release table has for that path, so a clip off
another custom card is never called the original.
"""
from __future__ import annotations

import hashlib
import logging
import os

from ...core.checksums import md5_file
from . import stock_prints

log = logging.getLogger(__name__)

_CARD_EXTS = (".raw", ".img")
_TRIES = 5                                      # card images opened when looking for one


def _wanted(project, rels):
    """``({rel: (card path, md5 digits or "")}, release or None)`` for the clips *rels*."""
    _name, release = stock_prints.project_release(project)
    files = (release or {}).get("files") or {}
    paths = {"video/" + o: c for o, c, _s in stock_prints._manifest_rows(project, "video/manifest.txt")}
    out = {}
    for rel in rels:
        path = paths.get(rel)
        if path and (release is None or path in files):
            out[rel] = (path, files[path][1] if release else "")
    return out, release


def _data_part(card):
    parts = [p for p in card.partitions() if p.browsable]
    return max(parts, key=lambda p: p.size).index if parts else None


def _titles(card, part):
    """The card's title folders: the Pro and the LE of a game keep the same clips in differently named ones."""
    return [e.name for e in card.list_dir(part, "/") if e.is_dir and not e.name.startswith((".", "lost+found"))]


def _pull(card, part, titles, path, md5, out):
    """Copy the clip at *path* to *out*; True when it is the one the release table knows."""
    first, _slash, rest = path.partition("/")
    for title in [first] + [t for t in titles if t != first]:
        try:
            card.extract_file(part, "/%s/%s" % (title, rest), out)
        except (OSError, ValueError):
            continue
        if not md5 or md5_file(out)[:stock_prints.FILE_DIGITS] == md5:
            return True
        os.remove(out)
    return False


def stock_clips(project, card, rels, out_dir, cancel=None):
    """``{rel: file}``: the game's own clips for *rels*, copied off the card image *card* into *out_dir*."""
    from .explorer import CardImage
    want, release = _wanted(project, rels)
    if not want:
        return {}
    if release is None and not (stock_prints.card_print(card) or {}).get("official"):
        return {}                               # nothing to check the clips against
    out = {}
    with CardImage(card) as image:
        part = _data_part(image)
        if part is None:
            return {}
        titles = _titles(image, part)
        for rel, (path, md5) in want.items():
            if cancel is not None and cancel():
                break
            name = hashlib.md5(rel.encode("utf-8", "replace")).hexdigest()[:16] + os.path.splitext(rel)[1]
            dst = os.path.join(out_dir, name)
            if _pull(image, part, titles, path, md5, dst):
                out[rel] = dst
    return out


def find_stock_card(project, folders):
    """A card image in *folders* that holds this project's own clips, or ``""``.  The game's own card names come first;
    a card only counts when one of the clips really comes off it."""
    from ...core import pad_temp
    import shutil
    rows = stock_prints._manifest_rows(project, "video/manifest.txt")
    if not rows:
        return ""
    title = rows[0][1].split("/", 1)[0].lower()
    game = title.rsplit("_", 1)[0] if title.endswith(("_le", "_pro", "_premium")) else title
    cards = []
    for folder in dict.fromkeys(os.path.normpath(f) for f in folders if f):
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for n in names:
            low = n.lower()
            if low.endswith(_CARD_EXTS) and low.startswith(game):
                cards.append((".release." not in low, not low.startswith(title), n, os.path.join(folder, n)))
    if not cards:
        return ""
    # the smallest clips the release table can vouch for: one is enough to know the card
    want, _release = _wanted(project, ["video/" + o for o, _c, s in sorted(rows, key=lambda r: r[2] or 1 << 40)])
    probe = list(want)[:3]
    tmp = pad_temp.mkdtemp(prefix="pad_reel_")
    try:
        for *_rank, path in sorted(cards, key=lambda c: (c[0], c[1], _newest_first(c[2])))[:_TRIES]:
            try:
                if stock_clips(project, path, probe, tmp):
                    return path
            except Exception:                   # noqa: BLE001 - not a card this can read
                log.info("no stock clips on %s", path, exc_info=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return ""


def _newest_first(name):
    import re
    return [-int(n) for n in re.findall(r"\d+", name)[:3]]
