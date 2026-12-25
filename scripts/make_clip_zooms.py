"""Work out how far Spike 2 Godzilla zooms each clip every time it plays it, for the app to ship (PAD-2440).

    python scripts/make_clip_zooms.py <card.raw or game program> ...
    python scripts/make_clip_zooms.py <card.raw or game program> ... --check     # compare, write nothing

Reads the game program of each card path by path (``scripts/clip_zooms``) and writes
``pinball_decryptor/plugins/stern/data/clip_zooms.json.xz``, which ``plugins/stern/clip_zoom_list.py`` turns into the
Video tab's zoom list. Four to six minutes a build on six processes. A game program on its own has no clip list: give
it together with a card of the same game, whose clip names are looked for in it.

Builds that aren't given stay as they are. Run it when a new Godzilla build is out. Only clip names, crop labels and mode names are written.
"""

import argparse
import hashlib
import os
import re
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from clip_zooms.reader import Reader  # noqa: E402
from pinball_decryptor.plugins.stern import clip_full_frame, clip_modes, clip_zoom_list, shipped_reads, stock_reader  # noqa: E402

#: the scene of the player the clips share
BANK = "60ed7e5036b8ce09d35a3e101ea6fc1380b37d97"
LABELS = ("Normal", "ScoreFrame", "SquareCrop", "LetterboxCrop")
WORKERS = 6
#: Crops read by hand in 1.17.0's disassembly, for clips the reader finds no way to: the crop is a constant at the one
#: call that plays them, or the crop function beside the name's in the screen's class. The address is LE 1.17.0's.
BY_HAND = [
    (r"planetx_(victory)?award\d", "Normal", 0xF9AD8),
    (r"miniwallop\d?|shoot_again", "Normal", 0x15048C),
    (r"monster_zero_intro", "Normal", 0xECE48),
    (r"TagTeamIntro_.*", "Normal", 0x191F98),
    (r"terror_stage\d.*", "Normal", 0x117414),
    (r"kumonga1[036]|skill_shotnew[13]|Godzilla_destroys_ufos", "Normal", 0x1722F0),
    (r"BridgeAttack_.*", "Normal", 0x41C70),
    (r"Ghidorah_godzilla_tailwhip|tail_whipnew\d", "ScoreFrame", 0x41C70),
    (r"mecha_magnazilla2|Mothra_godzilla_powerlines8|Train_Scene2", "ScoreFrame", 0xDD204),
    (r"o2destroyer_loop", "SquareCrop", 0xF459C),
]
#: Clips the emulator's log of the player showed in a crop the reading leaves out (LE 1.17.0).
LOGGED = [("fighter_loop2", "ScoreFrame"), ("GodzillaVsGigan_Background1", "ScoreFrame")]
#: Where a clip plays that belongs to no one mode, by its name.
PLACES = [
    (r"Credits_|credits_", "Credits"), (r"JUKEBOX", "Jukebox"), (r"Tutorial_", "Tutorials"),
    (r"EndOfBallBonus_Background", "Background of messages and menus"), (r"Rampage_", "Godzilla Rampage"),
    (r"ball_save|mothra_ball_save", "Ball saved"), (r"intro\d$", "Start of a game"),
    (r"GodzillaAtomic", "Heat Ray"), (r"magnadrop|magnagrab", "Magna Grab"), (r"monster_zero", "Monster Zero"),
    (r"Bridge|Building_Destruction", "Building and bridge damage"), (r"Mothra_.*powerlines", "Power lines"),
    (r"Xilien|saucer_lands|planetx|PlanetX", "Planet X"), (r"ally_|anguiris_ready", "Allies"),
    (r"ball\dlocked|lockislit", "Building ball locks"), (r"tilt|alt_tilt", "Tilt"),
    (r"kotm_", "King of the Monsters"), (r"ragecombo", "Rage Combo"), (r"MechaGodzilla_|mecha_", "Mechagodzilla"),
    (r"Train_|Godzilla_Train", "Trains"), (r"Advance_Tanks|tank_attack", "Tanks"), (r"adv_fighter|fighter", "Jet fighters"),
    (r"battle_is_lit", "Battle is lit"), (r"big_loop", "Big Loop"), (r"bonus_collect", "Bonus collect"),
    (r"destruction_jackpot|godzillapushes", "Destruction Jackpot"), (r"eborah_godzilla", "Godzilla powerup"),
    (r"extra_ball", "Extra ball"), (r"game_over", "Game over"), (r"maservs", "Mystery"), (r"match$", "Match"),
    (r"replay$", "Replay"), (r"secret_combo", "Secret combo"), (r"shoot_again", "Shoot again"),
    (r"skill_shot", "Skill shot"), (r"vs_saucer", "Saucer Attack"), (r".*tail_?whip", "Tail Whip"),
]
ELSEWHERE = "Main play or other"
_R = None


def start(elf, names):
    global _R
    _R = Reader(elf, names, LABELS, clip_full_frame.find(elf).va)


def one(i):
    _R.uses, _R.unknown = {}, {}
    _R.read([i])
    return list(_R.uses)


def place(name):
    return next((words for pattern, words in PLACES if re.match(pattern, name)), ELSEWHERE)


def card(path):
    """``(game program, its clip names or None)``"""
    with open(path, "rb") as f:
        if f.read(4) == b"\x7fELF":
            f.seek(0)
            return f.read(), None
    from pinball_decryptor.plugins.stern import video_bank
    with clip_modes._open_spike2(path) as (game, _version, preview, _fragments):
        scene = preview("/%s/assets/lcd/auto_loaded/%s/scene.radium" % (game, BANK), 64 << 20)
        return preview("/%s/game" % game, 256 << 20), {c.name for c in video_bank.parse(scene).library.entries}


def build(elf, names, workers=WORKERS):
    """``({clip: [[part of the game, crop, loops]]}, clips the program names)``"""
    ctx = {}
    reading = clip_modes.analyse(elf, sorted(names), ctx)
    start(elf, names)
    uses = set()
    with ProcessPoolExecutor(workers, initializer=start, initargs=(elf, names)) as ex:
        for got in ex.map(one, range(len(_R.jobs())), chunksize=1):
            uses.update(got)
    named = {n for n, refs in reading.refs.items() if refs}

    def words(cls):
        return ctx["labels"].get(cls) or clip_modes.mode_label(cls)

    def parts(name, fn=None):
        """Where *name* plays: the mode the picking function belongs to, else the clip's only mode, else its name."""
        mode = ctx["owners"].of_function(fn)[0] if fn else ""
        if mode:
            return [words(mode)]
        modes = reading.modes_of(name)
        if modes and (fn is None or not reading.elsewhere(name)):
            return [words(m) for m in modes]
        return [place(name)]
    out = {}
    for u in uses:
        for part in parts(u.name, u.fn):
            out.setdefault(u.name, set()).add((part, u.crop, u.loop))
    for name, crop in LOGGED:
        if name in named and crop not in {c for _p, c, _l in out.get(name, ())}:
            out.setdefault(name, set()).update((p, crop, None) for p in parts(name))
    for name in sorted(named):
        if not any(c for _p, c, _l in out.get(name, ())):
            crop = next((c for pattern, c, _at in BY_HAND if re.fullmatch(pattern, name)), None)
            out[name] = {(p, crop, None) for p in parts(name)}
    # a moment whose loop is known says more than the same one without
    return {n: [list(m) for m in sorted(got, key=repr) if m[2] is not None or not any(
        o[:2] == m[:2] and o[2] is not None for o in got)] for n, got in out.items()}, named


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cards", nargs="+")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--workers", type=int, default=WORKERS)
    ap.add_argument("--out", default=clip_zoom_list.DATA_PATH)
    a = ap.parse_args()
    read = [(p,) + card(p) for p in a.cards]
    every = set().union(*(n for _p, _e, n in read if n))
    have, same = dict(clip_zoom_list.builds(a.out)), True
    for path, elf, names in read:
        sha1 = hashlib.sha1(elf).hexdigest()
        key = stock_reader.KNOWN_STOCK.get(sha1) or shipped_reads.label(sha1)
        if not key:
            print("%s: not a program Stern released" % path)
            return 1
        t = time.time()
        got, named = build(elf, names or {n for n in every if n.encode() + b"\0" in elf}, a.workers)
        sure = {n for n in named if all(c for _p, c, _l in got[n])}
        print("%s: %d s, %d clips named, %d sure, %s" % (key, time.time() - t, len(named), len(sure), dict(Counter(
            c for m in got.values() for c in {x[1] for x in m}).most_common())), flush=True)
        print("  open: %s" % " ".join(sorted(named - sure)), flush=True)
        same &= have.get(key) == got
        have[key] = got
    if a.check:
        print("the same" if same else "DIFFERENT")
        return 0 if same else 1
    clip_zoom_list.save(have, a.out)
    print("wrote %s, %d bytes" % (a.out, os.path.getsize(a.out)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
