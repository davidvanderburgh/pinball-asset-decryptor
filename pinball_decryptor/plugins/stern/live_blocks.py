"""Whether a changed Blocks mode can go into the game that is running (PAD-2704).

A Blocks mode is C, compiled with the runtime into the object the game loads as it starts. Try it's own build can take
one mode compiled again while the game runs (``build_mode.sh -s``, ``lswap_tick`` in ``pad_mode_runtime.c``): its rules,
points, words, lights and timers. What the build puts on the CARD for the mode it cannot: a clip, a screen, music, a
place in the game's start menu. The game reads those once, as it starts.

:func:`snapshot` is what a build had of a mode; :func:`why_restart` compares it with the mode as it is now and says, for
the person at the page, what keeps the change out of the running game ("" = nothing does)."""
import dataclasses
import os
import re

from . import block_modes as BM
from . import code_modes as CM
from . import mode_project as MP

#: assets.json's fields, and what each is called on the page. A field that is not here is part of its screen.
_WORDS = {
    "name": "its name",
    "clip": "a clip", "clips": "a clip", "film": "a clip",
    "calls": "a sound", "music": "its music", "beds": "its music", "seconds": "how long its music plays",
    "hud": "its display at the edges of the screen",
    "meters": "a meter on its screen", "fades": "a screen fade", "menus": "a menu",
    "more": "its place on the game's own selection screen",
}
#: the C lines with which a mode takes a place in the game as it loads
_CLAIM = re.compile(r"^(?:static const [^=]*\b(?:CHALLENGE_NAMES|CHALLENGE_LAUNCH|CHALLENGE_FOLDER|PLACE_IDS|"
                    r"BATTLE_SLOTS|BATTLE_MORE)\[|\s*(?:else )?pm_(?:game_wizard_claim_named|place_passable)\()")
_DROPS = re.compile(r"\bpm_drop_known\(")
_NAMES = re.compile(r"\bpad_(?:go|vm)_(\w+)")


def _stamp(path):
    try:
        st = os.stat(path)
        return st.st_size, st.st_mtime_ns
    except OSError:
        return None


def _ident(slug):
    return re.sub(r"[^a-z0-9]", "_", str(slug or "").lower())


def snapshot(project, slug):
    """What a build made now would have of the blocks mode *slug*: ``{"program", "assets", "files", "claims", "drops",
    "names", "saves"}``. Raises OSError or ValueError when the mode cannot be read."""
    program = BM.load(project, slug)
    spec = CM.load(project, slug)
    assets = dataclasses.asdict(spec)
    if not (spec.music or spec.beds or spec.film):
        assets.pop("seconds")                       # the length of the music alone
    folder = MP.mode_folder(project, slug)
    files = {f: _stamp(os.path.join(folder, f)) for f in [spec.clip, *(spec.clips or {}).values()] if f}
    text = BM.to_c(program, slug, probes=True, timer=BM.shows_timer(project, slug, program))
    return {"program": program, "assets": assets, "files": files,
            "claims": sorted(line.strip() for line in text.splitlines() if _CLAIM.match(line)),
            "drops": bool(_DROPS.search(text)),
            "names": sorted({_ident(n) for n in _NAMES.findall(text)} - {_ident(slug)}),
            "saves": BM.uses_saved(program)}


def why_restart(before, now, built):
    """What of the change from *before* to *now* (:func:`snapshot`) only a game that starts again can have, as a clause
    ("a clip changed"); "" when the running game can take all of it. *built*: the folder names of the modes that game
    was started with."""
    if before is None:
        return "it was not in the game when it started"
    a, b = before["assets"], now["assets"]
    changed = [k for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]
    if changed:
        words = []
        for k in changed:
            w = _WORDS.get(k, "its screen")
            if w not in words:
                words.append(w)
        return "%s changed" % " and ".join(words[:2])
    if before["files"] != now["files"]:
        return "a clip changed"
    if before["claims"] != now["claims"]:
        return "its place in the game's own menus or modes changed"
    if now["drops"] and not before["drops"]:
        return "it moves drop targets now"
    if now["saves"] and not before["saves"]:
        return "it saves a variable between games now"
    have = {_ident(s) for s in built}
    missing = [n for n in now["names"] if n not in have]
    if missing:
        return "it uses %s, which was not in the game when it started" % missing[0]
    return ""
