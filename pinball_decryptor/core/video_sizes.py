"""The size a replacement video goes on the card at, on every machine (Simon, 2026-11-21).

Simon: "As discussed we MUST cover all machines, spike 3, JJP ALL. We don't know whether a certain machine might
display (SAY) an animated map for a battle screen which it dynamically zooms into. Therefore we must be very
careful. It may also at some point be possible to put a video into a scene and again - this could be oversized.
So the image rules need to apply to the video rules even if we can't see a valid case right now."

The Images tab's rules, for a clip:

* **Keep original size** (per clip, :data:`KEEP_KEY`, or for every clip, :data:`KEEP_ALL`): on, the clip keeps its own size in the slot's shape; off, it is
  converted to the slot's size, as PAD always did.  A new pick starts on only where a bigger clip has been proven to
  play right on a real machine (:meth:`registry.Manufacturer.video_size_limit`'s *tested*): none so far, so off
  (PAD-2421: Spike 2 started on after an emulator test, and a real machine froze and showed black clips; Simon's
  Godzilla, 2026-12-27: 495 clips at 1794x1012 ran the decoder out of memory 4 minutes after power-up, the same card
  with 1360x768 clips never).
* **Current** - the most the machine's video player shows the slot, where PAD can measure it
  (:meth:`registry.Manufacturer.video_players`: a Spike 2 or Spike 3 scene's Video box times its biggest
  zoom); unknown elsewhere, and for a Spike 3 clip no scene plays.
* **Written** - Keep original size on: the clip in the slot's shape, never bigger than the user's file, than Current
  where it is known, or than what the machine's decoder plays; never smaller than the slot (a smaller clip is
  enlarged to the slot, as before).  Off, or where the slot can't change size (a fixed canvas, a card that holds
  each clip to its byte size): the slot's size.
"""
from __future__ import annotations

import os

#: the project sidecar's ``{rel: bool}`` of each clip's Imported size (absent: the machine's default)
KEEP_KEY = "video_keep_size_slots"

#: Simon (2026-12-27): "Keep original size" for every clip, kept beside the clips' own settings under this name (so it
#: goes wherever they go); a clip's own setting still wins
KEEP_ALL = "*"

#: PAD-2440 (DoomWalrus666: "best size for every clip"): a clip's value under :data:`KEEP_KEY` when it goes on at
#: :func:`best_size`, instead of True (its own size) or False (the slot's)
KEEP_BEST = "best"


def _even(v):
    return max(2, int(v) // 2 * 2)


def shown_size(slot_wh, player):
    """``(w, h)`` the most the game shows a clip of a slot *slot_wh* in *player* ``(box w, box h, zoom)``, or None
    where it can't be measured."""
    if not player:
        return None
    bw, bh, z = player
    return (int(round(bw * z)), int(round(bh * z)))


def written_size(slot_wh, rep_wh, player=None, limit=None, keep=True, measured=True):
    """``(w, h)`` a replacement of *rep_wh* for a slot of *slot_wh* goes on the card at (see the module's words).
    *player* is the slot's ``(box w, box h, zoom)`` (None: shown at the slot's own size where *measured*, or
    unknown where not); *limit* the biggest ``(w, h)`` the machine's decoder plays (None: the slot's size is
    the most it can take)."""
    sw, sh = slot_wh
    if not (sw and sh) or not keep or not limit:
        return tuple(slot_wh)
    s = min(limit[0] / float(sw), limit[1] / float(sh))
    most = shown_size(slot_wh, player)
    if most:
        s = min(s, most[0] / float(sw), most[1] / float(sh))
    elif measured:
        return tuple(slot_wh)                       # shown at its own size: never bigger
    if rep_wh and rep_wh[0] and rep_wh[1]:
        s = min(s, rep_wh[0] / float(sw), rep_wh[1] / float(sh))
    if s <= 1.0:
        return tuple(slot_wh)
    w, h = _even(sw * s), _even(sh * s)
    if w <= sw or h <= sh:
        return tuple(slot_wh)
    return (w, h)


def best_size(slot_wh, rep_wh, player=None, limit=None, measured=True, cost=None):
    """``(w, h)`` of the biggest clip that needs no more of the machine's video memory than the slot's own (PAD-2440):
    :func:`written_size`, made smaller until *cost* ``(w, h)`` (``Manufacturer.video_frame_cost``) is the slot's or
    less.  The slot's size where the machine's cost is not known (None)."""
    slot = tuple(slot_wh)
    w, h = written_size(slot, rep_wh, player, limit, True, measured)
    if cost is None or (w, h) == slot:
        return slot
    most = cost(*slot)
    while w > slot[0] and h > slot[1]:
        if cost(w, h) <= most:
            return (w, h)
        w -= 2
        h = _even(w * slot[1] / float(slot[0]))
    return slot


def saved_keep(v):
    """A clip's saved Imported size *v*, read from the sidecar: True, False or :data:`KEEP_BEST`."""
    return KEEP_BEST if v == KEEP_BEST else bool(v)


def keeps_own(v):
    """Whether *v* (:func:`saved_keep`) is Imported size ticked by hand: the user was warned and chose a clip that
    may need more memory than its slot."""
    return bool(v) and v != KEEP_BEST


def _stem(rel):
    return os.path.splitext(os.path.basename(rel))[0]


def player_of(players, rel):
    """The player entry of the slot *rel* (``video/<clip>.mov``) in *players* ``{clip name: (w, h, zoom)}``."""
    return (players or {}).get(_stem(rel))


def keep_of(keeps, rel, tested):
    """Whether *rel*'s Imported size is on: its own setting in *keeps*, else on where the machine is *tested*;
    :data:`KEEP_BEST` for a clip that goes on at its best size."""
    v = (keeps or {}).get(rel)
    if v is None:
        v = (keeps or {}).get(KEEP_ALL)
    return bool(tested) if v is None else saved_keep(v)


class Facts:
    """What the machine says about one slot: ``limit`` (biggest decodable ``(w, h)``, or None), ``why`` (why the
    slot can't change size, or None), ``tested`` (a bigger clip has been seen to play right on a real machine),
    ``player`` (its ``(box w, box h, zoom)``), ``measured`` (PAD can tell how big the machine shows it),
    ``risk`` (what a bigger clip may do on this machine, one sentence) and ``cost`` (the video memory a frame of
    ``(w, h)`` takes, a function, or None where that is not known)."""
    __slots__ = ("limit", "why", "tested", "player", "measured", "risk", "cost")

    def __init__(self, limit=None, why=None, tested=False, player=None, measured=False, risk=None, cost=None):
        self.cost = cost
        self.limit, self.why, self.tested = limit, why, tested
        self.player, self.measured = player, measured
        self.risk = risk or RISK


def facts(mfr, assets_dir, rel, slot, players=None):
    """:class:`Facts` of the slot *slot* (``rel``) on the machine *mfr*."""
    if mfr is None:
        return Facts(why="no machine is loaded")
    try:
        limit, why, tested = mfr.video_size_limit(assets_dir, rel, slot)
    except Exception:                                   # noqa: BLE001 - the slot's size, as before
        limit, why, tested = None, "PAD could not tell what this machine plays", False
    player = player_of(players, rel)
    return Facts(limit=None if why else limit, why=why, tested=tested, player=player,
                 measured=players is not None and (
                     player is not None or bool(getattr(mfr, "VIDEO_UNLISTED_SLOT_SIZE", True))), risk=getattr(mfr, "VIDEO_BIGGER_RISK", None),
                 cost=frame_cost(mfr))


def frame_cost(mfr):
    """The machine's ``video_frame_cost``: a function ``(w, h) -> memory``, or None where PAD doesn't know it."""
    fn = getattr(mfr, "video_frame_cost", None)
    try:
        return fn() if fn is not None else None
    except Exception:                                   # noqa: BLE001 - not known
        return None


#: Simon (2026-11-21): "we MUST cover all machines ... we must be very careful" - said wherever a bigger clip has
#: not been seen to show right on the machine
RISK = "A clip bigger than its slot has not been tested on this machine yet: it may show oversized or cut off."
UNTICK = "Untick Keep original size to convert it to the slot's size."


def own_keeps(keeps, rels):
    """``{rel: value}`` of *rels* in *keeps*, each with what :data:`KEEP_ALL` gives it: what a clip takes along when it
    leaves for another project, whose own every-clip setting can differ."""
    keeps = keeps if isinstance(keeps, dict) else {}
    return {rel: keeps.get(rel, keeps.get(KEEP_ALL)) for rel in rels if rel in keeps or KEEP_ALL in keeps}


def verdict(stock, mine, f, keep):
    """``(written (w, h), why)`` of a clip of *mine* for a slot of *stock*, with the slot's :class:`Facts` *f* and
    its Imported size *keep*; *why*: ``"fixed"`` (the slot can't change size), ``"off"``, ``"same"`` (written as
    it is), ``"up"`` (a smaller clip enlarged to the slot), ``"shown"`` (reduced to the most the game shows it),
    ``"limit"`` (reduced to the decoder's limit), ``"own"`` (kept at its own size, in the slot's shape) or
    ``"best"`` (*keep* is :data:`KEEP_BEST`: reduced to :func:`best_size`)."""
    if f.why or not f.limit:
        return tuple(stock), "fixed"
    if not keep:
        return tuple(stock), "off"
    if keep == KEEP_BEST:
        got = tuple(best_size(stock, mine, f.player, f.limit, f.measured, f.cost))
        return got, ("same" if got == tuple(mine) else "best" if bigger(mine, got) else "up")
    got = tuple(written_size(stock, mine, f.player, f.limit, True, f.measured))
    if got == tuple(mine):
        return got, "same"
    if got[0] > mine[0]:
        return got, "up"
    if got == tuple(stock):                         # reduced to the slot: the most it is shown, or can be played
        return got, "shown" if f.measured else "limit"
    most = shown_size(stock, f.player)
    if most and got[0] >= most[0] - 2 and got[1] >= most[1] - 2:
        return got, "shown"
    if got[0] >= f.limit[0] - 2 or got[1] >= f.limit[1] - 2:
        return got, "limit"
    return got, "own"


def words(stock, mine, f, keep, rate=""):
    """The note under the Video tab's preview for a clip of *mine* in a slot of *stock* (Simon, 2026-11-21:
    "Your image/video is nnnn x nnnn. The original image size is nnnn x nnnn. PAD will limit your image to nnnn x
    nnnn"), or None when it goes on as it is.  *rate* names a frame rate it is converted to."""
    got, why = verdict(stock, mine, f, keep)
    if why == "same" and not rate:
        return None

    def wh(v):
        return "%d×%d" % tuple(v[:2])
    head = "Your video is %s. The original is %s" % (wh(mine), wh(stock))
    most = shown_size(stock, f.player)
    if most:
        head += ", and the machine's video player plays this slot at up to %s" % wh(most)
    elif f.measured is False and not f.why:
        head += "; PAD can't measure how big this machine plays this slot"
    tail = " Your own file stays full size in the project."
    if why == "fixed":
        return "%s: PAD will convert it to %s%s, since %s.%s" % (head, wh(got), rate, f.why, tail)
    if why == "off":
        return "%s: Keep original size is off, so PAD will convert it to the slot's size, %s%s.%s" % (
            head, wh(got), rate, tail)
    if why == "up":
        return "%s: PAD will convert it to the slot's size, %s%s.%s" % (head, wh(got), rate, tail)
    if why == "best":
        return "%s: PAD will write it at %s%s, the best size for this slot. A bigger clip would need more of the " \
               "machine's video memory or would not look sharper.%s" % (head, wh(got), rate, tail)
    text = {"same": "%s: PAD will write it at its own size, %s%s.",
            "shown": "%s: PAD will write it at %s%s, the most the machine's video player shows it - a bigger "
                     "clip would not look sharper.",
            "limit": "%s: PAD will write it at %s%s, the most this machine's video decoder plays.",
            "own": "%s: PAD will write it at its own size in the slot's shape, %s%s."}[why] % (head, wh(got), rate)
    if not f.tested and tuple(got) != tuple(stock):
        text += " WARNING: %s %s" % (f.risk, UNTICK)
    return text + tail


def _probe(path):
    from .video import detect_video_info
    info = detect_video_info(path)
    return (info.width, info.height) if info and info.width and info.height else None


def stock_size(assets_dir, rel, slot, probe=None):
    """``(w, h)`` of the clip the slot *rel* shipped with: its ``.orig/`` snapshot once a build staged over it,
    else the slot's own."""
    from . import staged_originals
    probe = probe or _probe
    snap = staged_originals.snapshot_path(assets_dir, rel) if assets_dir else None
    got = probe(snap) if snap else None
    if got:
        return tuple(got)
    info = getattr(slot, "info", None)
    return (int(info.width), int(info.height)) if info is not None and info.width and info.height else None


def bigger(mine, stock):
    """Whether a clip of *mine* ``(w, h)`` is bigger than a slot of *stock*, either way."""
    return bool(mine and stock and (mine[0] > stock[0] or mine[1] > stock[1]))


def oversized_asis(mfr, assets_dir, slots_by_rel, assignments, asis, no_conversion=False, probe=None, saved=None):
    """The clips set to go on as they are (*asis* ``{rel: bool}``, else *no_conversion*) whose file is bigger than
    their slot on a machine where that is known to go wrong (``VIDEO_BIGGER_RISK``): they are converted to the
    slot's size all the same (PAD-2421, "ensure videos only go on in a size that will be played").  One with
    Imported size ticked stays as it is: the user was warned and chose it.  One set to its best size is converted
    to that.  *saved* as in :func:`sizes_for`."""
    if not getattr(mfr, "VIDEO_BIGGER_RISK", None):
        return []
    probe = probe or _probe
    if saved is None:
        from . import staged_changes
        try:
            saved = staged_changes.load(assets_dir) if assets_dir else {}
        except Exception:                               # noqa: BLE001
            saved = {}
    keep = saved.get(KEEP_KEY) or {}
    ask = []
    for rel, rep in (assignments or {}).items():
        slot = (slots_by_rel or {}).get(rel)
        if slot is None or not rep or not isinstance(rep, str) or not os.path.isfile(rep):
            continue
        if (asis or {}).get(rel, no_conversion) and not keeps_own(keep_of(keep, rel, False)):
            ask.append((rel, rep, slot))
    if not ask:
        return []
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(8, len(ask))) as pool:
        big = list(pool.map(lambda a: bigger(probe(a[1]), stock_size(assets_dir, a[0], a[2], probe)), ask))
    return [a[0] for a, b in zip(ask, big) if b]


def sizes_for(mfr, assets_dir, slots_by_rel, assignments, probe=None, saved=None):
    """``{rel: (w, h)}`` of the assigned clips that go on at another size than their slot (:func:`written_size`);
    every other clip is converted to its slot's size.  *saved* is the project's sidecar (read when not given)."""
    probe = probe or _probe
    if saved is None:
        from . import staged_changes
        try:
            saved = staged_changes.load(assets_dir) if assets_dir else {}
        except Exception:                               # noqa: BLE001
            saved = {}
    keep = saved.get(KEEP_KEY) or {}
    try:
        players = mfr.video_players(assets_dir) if mfr is not None else None
    except Exception:                                   # noqa: BLE001
        players = None
    out = {}
    for rel, rep in (assignments or {}).items():
        slot = (slots_by_rel or {}).get(rel)
        if slot is None or not rep or not isinstance(rep, str) or not os.path.isfile(rep):
            continue
        f = facts(mfr, assets_dir, rel, slot, players)
        if f.why or not f.limit or not keep_of(keep, rel, f.tested):
            continue
        base = stock_size(assets_dir, rel, slot, probe)
        mine = probe(rep)
        if not base or not mine:
            continue
        if keep_of(keep, rel, f.tested) == KEEP_BEST:
            got = best_size(base, mine, f.player, f.limit, f.measured, f.cost)
        else:
            got = written_size(base, mine, f.player, f.limit, True, f.measured)
        if tuple(got) != tuple(base):
            out[rel] = tuple(got)
    return out
