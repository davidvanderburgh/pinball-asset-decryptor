"""Which of a Stern game's own modes use each clip and sound of a project (PAD-2288, the Retheme map).

A clip's modes are the Video tab's: read off the card's game program (:mod:`.clip_modes`), with the copies the
project gave a mode of its own.  A sound's modes are the ones that surely play it: the modes whose own code asks for
it by a fixed number, and the modes of a clip whose play code asks for it (every way but "next", the nearest call,
which can be another clip's).  A sound's name is no evidence, so a sound none of that reaches has no mode here.
"""
from __future__ import annotations

import os

#: how a clip's sound was found (``clip_sounds.pair``) that is only the closest call in the code
_UNSURE = ("next",)


def read(project, rels, cancel=None):
    """What :meth:`core.registry.Manufacturer.asset_modes` returns."""
    from . import clip_modes as CM
    from . import mode_project as MP
    out = {"modes": {}, "labels": {}, "unused": set(), "note": ""}
    try:
        card = getattr(MP.project_card(project), "image", "") or ""
    except Exception:                                   # noqa: BLE001
        card = ""
    if not card or not os.path.isfile(card):
        out["note"] = "the card image this project came from is not on this PC"
        return out
    return from_clips(project, rels, CM.read_card(card, CM.manifest_rows(project), cancel=cancel))


def from_clips(project, rels, clips):
    """The same from *clips*, a :class:`.clip_modes.CardClips`."""
    from . import clip_modes as CM
    from . import clip_sounds as CS
    have = set(rels)
    by_name = {n: r for r, n in clips.name_of.items()}
    got = {}                                            # rel -> {mode}

    def add(rel, mode):
        if rel in have and mode and not CM.is_moment(mode):
            got.setdefault(rel, set()).add(mode)

    for rel in clips.name_of:
        for m in clips.modes_of_rel(rel):
            add(rel, m)
    unused = {by_name[n] for n in clips.unplayed if n in by_name}
    for rec in CM.records(project):                     # a mode's own copy of a clip several modes play
        if CM.is_moment(rec["mode"]):
            continue
        of = rec.get("of") or by_name.get(rec["clip"])
        mine = rec.get("rel") or by_name.get(rec["name"])
        if rec.get("state") == "shared":
            add(of, rec["mode"])
        elif mine in have:
            got.get(of, set()).discard(rec["mode"])
        if mine in have:
            got[mine] = {rec["mode"]}
            unused.discard(mine)
    if clips.sounds:
        reading = clips.sound_reading
        req, audio = CS.read_requests(project), CS.audio_files(project)
        by_sound = CS.audio_names(audio)

        def files(r):
            row = req.get(r) or {}
            out = [audio[i] for i in row.get("idx", ()) if i in audio]
            name = reading.names.get(r) or row.get("name", "")
            if not out and name and CS.name_key(name) in by_sound:
                out = [by_sound[CS.name_key(name)]]
            return out

        for mode, calls in reading.modes.items():
            for call in calls:
                for rel in files(call[0]):
                    add(rel, mode)
        for clip in reading.pairs:
            modes = got.get(by_name.get(clip), ())
            for snd in reading.sounds_of(clip) if modes else ():
                if snd["how"] not in _UNSURE:
                    for rel in files(snd["request"]):
                        for m in modes:
                            add(rel, m)
    modes = {rel: sorted(ms) for rel, ms in got.items() if ms}
    return {"modes": modes, "labels": {m: clips.reading.label(m) for ms in modes.values() for m in ms},
            "unused": unused & have, "note": "" if modes else (clips.note or "")}
