"""How big the game shows each video slot, and the size a replacement clip goes on the card at (Simon,
2026-11-21: "Same as pictures").

Simon: "We need to make a decision about video soon - can it be brought in higher resolution? I think the answer
is the same override and warnings - VERY unlikely someone should ever bring in a video - but there could be a
table that zooms into a video so it may be important."

A Spike 2 or Spike 3 scene plays its clips in a ``Video`` component: a box (``w`` x ``h``, the clip's own size on every
stock clip - 626 clips 1360x768, 32 of 520x294 on Godzilla 1.16) on a node the scene can zoom.  Godzilla's main
in-game player (nearly every clip) zooms to 1.32x, the city maps to 1.42x, the attract player not at all.  So, as
for pictures (:mod:`picture_sizes`), a replacement goes on at the most the game shows its slot: the box times the
player's biggest zoom (an upper bound: the clips share a player, so which one plays while it is zoomed can't be
told), with the Scenes tab's layout on, never enlarged past the user's own file, and never past what the machine's
decoder plays - the i.MX6's VPU decodes H.264 up to 1920x1088; a clip above it plays its sound over a black
picture.  The clip keeps the slot's shape (the game draws it in the box).

Spike 3 (PAD-2508, every scene of the nine newest cards read): 1360x768 boxes are zoomed 1.412x, which only fits
them to the 1920x1080 screen; Fallout LE plays 1920x1080 clips at up to 1.35x.  A clip no scene plays can't be measured.

A clip no bigger than its slot is converted to the slot's size, exactly as before.

PAD-2421: that size is only what a clip goes on at with Keep original size ticked, and it starts unticked.  The machine's
VPU driver (Stern's own mxc_vpu in the card's 3.14 kernel, read from its zImage) takes each decoded frame from low
memory as one unbroken block, its size rounded up to 256 KB, and keeps a freed block in a pile for that size alone
(64 a pile), never giving it back.  Stock clips are nearly all 1360x768, so they share one pile; a card that mixes in
1794x1012 clips fills a second.  When a block can't be had the driver drops the whole disk cache and tries once more,
then fails: clips that freeze, and a black screen (seen on Simon's Godzilla, 2026-12-27).  The emulator plays clips with ffmpeg and shows none of it.
"""
from __future__ import annotations

import os

from .picture_sizes import man_zooms

#: the biggest picture Spike 2's i.MX6 VPU decodes (H.264, 1080p with its 16-line macroblock rows)
DECODER_MAX = (1920, 1088)

#: what a bigger clip may do, for the user (PAD-2421)
RISK = ("A clip bigger than its slot can freeze or show a black screen on a real machine, because it uses more of "
        "the machine's video memory.")


#: Simon's words (2026-12-27) for the box that comes up when Keep original size is ticked
KEEP_WARNING = ("Videos equal to or exceeding 1794x1012 can cause a Spike 2 machine to show a black screen or crash.\n\n"
                "PAD recommends videos no larger than native - 1360x768")


#: the driver rounds every block up to this many bytes
BLOCK = 256 * 1024


def frame_units(w, h):
    """How many 256 KB blocks of video memory one decoded frame of *w* x *h* takes (PAD-2440).

    Read from the card's own decoder library (libmfw_vpu.so, Godzilla 1.17): a frame is its brightness plus two
    colour planes of a quarter each, sides rounded up to 16, and it asks for that plus the alignment, less one (4096
    here, the most it could be; 8 gives every stock size the same count).  1360x768 takes 6 blocks and fills them to
    99.6%; so nearly every clip's best size is its slot's own.  Over 30 stock cards 162 of 21,501 clips can grow by
    more than 3% inside their blocks: 160 of 176x128 on Elvira 3, one on Munsters and one on Star Wars."""
    aw, ah = (int(w) + 15) // 16 * 16, (int(h) + 15) // 16 * 16
    return -(-(aw * ah * 3 // 2 + 4095) // BLOCK)


def player_zooms(assets_dir):
    """``{clip name: (box w, box h, biggest zoom)}`` over every scene of the project with the Scenes tab's edits on;
    a clip in several players takes the biggest it is shown at.  Kept until the project's scenes or edits change."""
    from .picture_sizes import _stamp
    key = os.path.normcase(os.path.abspath(assets_dir or ""))
    stamp = _stamp(assets_dir) if assets_dir else None
    got = _CACHE.get(key)
    if got and got[0] == stamp:
        return got[1]
    out = _player_zooms(assets_dir)
    _CACHE[key] = (stamp, out)
    return out


_CACHE = {}


def _player_zooms(assets_dir):
    from . import clip_full_frame, full_frame, scene_edit
    ticked = set((clip_full_frame.load(assets_dir) or {}).values())
    whole = {(card, n["id"]) for card, n, _z, _c in full_frame.players(assets_dir)} if ticked else ()
    trees = scene_edit.trees_of(assets_dir) or {}
    edits = scene_edit.load(assets_dir)
    out = {}
    for card, man in trees.items():
        if not isinstance(man, dict) or not man.get("root"):
            continue
        # PAD-403: a scene read off a card PAD wrote already shows its leading edits - applied again they would
        # move and size their nodes twice (Simon's HEISEI 2.3 battle cards read 1626x1162, not 821x587)
        ops = edits.get(card)
        if ops:
            try:
                ops = scene_edit.to_apply(assets_dir, card, man, ops)
            except Exception:                           # noqa: BLE001 - every edit, as before
                pass
        if ops:
            try:
                man = scene_edit.apply_manifest(man, ops)[0]
            except Exception:                       # noqa: BLE001 - measured on the stock layout
                pass
        objs = man.get("objects") or {}
        zooms = man_zooms(man)

        def nodes(kids, seen):
            for n in kids or ():
                yield n
                for _s, oid in n.get("comps") or ():
                    o = objs.get(str(oid)) or {}
                    if o.get("kids") is not None and oid not in seen:
                        seen.add(oid)
                        yield from nodes(o["kids"], seen)
        for n in nodes((man.get("root") or {}).get("kids"), set()):
            z = zooms.get(n.get("id"))
            if z is None:
                continue
            for _s, oid in n.get("comps") or ():
                o = objs.get(str(oid)) or {}
                if o.get("kind") != "Video" or not (o.get("w") and o.get("h")):
                    continue
                for clip in o.get("clips") or ():
                    was = out.get(clip)
                    # PAD-2440: a clip ticked Full frame is never zoomed in that player
                    cz = min(z, 1.0) if clip in ticked and (card, n.get("id")) in whole else z
                    if was is None or o["w"] * cz > was[0] * was[2]:
                        out[clip] = (int(o["w"]), int(o["h"]), float(cz))
    return out


# the rules themselves are every machine's (core/video_sizes.py); these keep Spike 2's words for its callers
from ...core.video_sizes import player_of  # noqa: E402,F401  (re-exported)


def shown_size(slot_wh, player):
    """``(w, h)`` the most the game shows a slot of *slot_wh* in *player*; the slot's own size with none."""
    from ...core import video_sizes as core
    return core.shown_size(slot_wh, player) or tuple(slot_wh)


def written_size(slot_wh, rep_wh, player):
    """Spike 2's Written: :func:`core.video_sizes.written_size` with the VPU's :data:`DECODER_MAX`."""
    from ...core import video_sizes as core
    return core.written_size(slot_wh, rep_wh, player, DECODER_MAX, True, True)
