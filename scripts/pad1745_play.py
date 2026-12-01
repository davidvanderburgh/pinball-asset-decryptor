"""PAD-1745: a planned play of Torpedo Bay, for the films and the emulator proof.

The engine's bot plays a custom phase by pressing Action ten times a second, which empties the torpedo rack in two
seconds and hits nothing. This plays it the way a player does: it knows when each boat comes (the mode's own spawn
table), leads each one by the torpedo's run up the bay, and keeps a shot only if the engine scores it. The result
is the same kind of thing the bot records: one byte of buttons a step, played back with ``vmrun --inputs``.

    planned_inputs(runner, pack, doc, seed) -> bytes      (scripts/pad1711_capture.bot_run uses it for the folders
                                                            named in PLANS)
"""
import os
import tempfile

from pinball_decryptor.core.video_mode import harness as Hs

LEFT, RIGHT, ACTION, CLIP_DONE = 1, 2, 4, 8
MAX = 30000
MISSES = 3          # Torpedo Bay's planned play misses this many on purpose (the lighthouse takes them)


def _seed(seed):
    """The engine's seed argument: none for None (the run the starters' frozen recordings replay)."""
    return [] if seed is None else ["--seed", str(seed)]


def _run(runner, pack, seed, ib):
    fd, path = tempfile.mkstemp(suffix=".inputs")
    with os.fdopen(fd, "wb") as f:
        f.write(bytes(ib))
    try:
        txt = Hs.run_engine(runner, pack, _seed(seed) + ["--inputs", path, "--max", str(MAX)])
    finally:
        os.remove(path)
    events, _cues, _, end = Hs.parse(txt)
    return int(end["score"]), events, end


def _bot_head(runner, pack, seed):
    """The bot's buttons through the intro clip, and how many steps after a clip starts it says the clip is done."""
    fd, path = tempfile.mkstemp(suffix=".inputs")
    os.close(fd)
    try:
        txt = Hs.run_engine(runner, pack, _seed(seed) + ["--bot", "--record", path, "--max", str(MAX)])
        rec = open(path, "rb").read()
    finally:
        os.remove(path)
    events, _c, _, _e = Hs.parse(txt)
    phase_at = next(s for s, typ, *_ in events if typ == 3)
    done = next(i for i, b in enumerate(rec) if b & CLIP_DONE)
    return list(rec[:phase_at + 1]), done - next(s for s, typ, *_ in events if typ == 1)


def _with_end(ib, events, clip_steps):
    """``ib`` and, after the last clip that starts, its CLIP_DONE once it has run its length."""
    out = list(ib)
    for s, typ, *_ in events:
        if typ == 1 and s > len(ib) - 1 - 0:
            at = s + clip_steps
            out += [0] * (at + 1 - len(out))
            out[at] |= CLIP_DONE
    return out


def torpedo_bay(runner, pack, doc, seed, launch=None, speed=None, misses=None, spare=0, best=False):
    """Torpedo Bay's planned play; ``launch`` (x, y) and ``speed`` (px/s) of the shot for another mode played the same
    way (PAD-1757: the Lakeside Gallery starter), else Torpedo Bay's own; ``misses`` early misses on purpose, and
    ``spare`` shots kept back from the spawned targets for one a rule spawns later (the gallery's prize boat).
    ``best``: each spare shot goes where it scores the most, not the first step that scores at all, so it lands on
    the high-value targets a rule brings in (PAD-1763: the rival monsters) rather than another boat."""
    misses = MISSES if misses is None else misses
    if launch is None or speed is None:
        import make_godzilla_video_modes_2 as M
        launch, speed = launch or M.LAUNCH, speed or M.TORPEDO_SPEED
    head, clip_steps = _bot_head(runner, pack, seed)
    boats = {t["id"]: t for t in doc["things"]}
    pics = {p["id"]: p for p in doc["assets"]["pictures"]}
    launch_y = launch[1]
    targets = []                                          # (play seconds the torpedo must leave, thing)
    for sp in doc["phases"][0]["spawns"]:
        th = boats[sp["thing"]]
        v = th["mover"]["speed"]
        hb = pics[th["picture"]]["hitbox"]
        aim_y = sp["y"] + hb["y"] + hb["h"] * 0.5
        travel = (launch_y - 40 - aim_y) / float(speed)
        for k in range(sp["count"]):
            ts = sp["at_s"] + k * sp["every_s"]
            targets.append((ts + abs(launch[0] - sp["x"]) / float(v) - travel, sp["thing"], travel))
    targets.sort()

    def inputs(shots, t0):
        ib = list(head)
        for st in shots:
            at = t0 + st
            ib += [0] * (at + 3 - len(ib))
            ib[at] |= ACTION
        return ib

    # where play second 0 falls: the step that lands the first shot
    first = targets[0][0]
    hits = [t0 for t0 in range(len(head), len(head) + 160) if _run(runner, pack, seed, inputs([int(round(first * 60))], t0))[0] > 0]
    if not hits:
        raise SystemExit("Torpedo Bay plan: no start step lands the first torpedo")
    t0 = hits[len(hits) // 2]
    shots, score = [], 0
    # three early misses on purpose, so the play shows them running on into the lighthouse
    st = 30
    while len(shots) < misses and st < 600:
        if _run(runner, pack, seed, inputs(sorted(shots + [st]), t0))[0] == score:
            shots.append(st)
            st += 50
        st += 4
    for when, thing, travel in targets:
        want = int(round(when * 60))
        for d in (0, -2, 2, -4, 4, -6, 6, -9, 9, -12, 12, -16, 16):
            st = want + d
            if any(abs(st - s) < 3 for s in shots):
                continue
            got = _run(runner, pack, seed, inputs(sorted(shots + [st]), t0))[0]
            if got > score:
                shots.append(st)
                score = got
                break
        if len(shots) >= 20 - spare:
            break
    # the EB tug comes after the third far hit (and any boat the pass above missed): each torpedo left over goes
    # to the first step that scores with it (with ``best``, to the step that scores the most)
    start = min(shots[misses:] or shots)
    while len(shots) < 20:
        pick = None
        for st in range(start, max(shots) + 600, 2):
            if any(abs(st - s) < 3 for s in shots):
                continue
            got = _run(runner, pack, seed, inputs(sorted(shots + [st]), t0))[0]
            if got > (pick[1] if pick else score):
                pick = (st, got)
                if not best:
                    break
        if pick is None:
            break
        shots.append(pick[0])
        score = pick[1]
        if not best:
            start = pick[0]
    ib = inputs(sorted(shots), t0)
    _s, events, _end = _run(runner, pack, seed, ib)
    ib = _with_end(ib, events, clip_steps)
    return bytes(ib)


def gz_torpedo_bay(runner, pack, doc, seed):
    """Torpedo Bay keeps two torpedoes back for its rival monsters, Ebirah and the Battra larva (PAD-1763)."""
    return torpedo_bay(runner, pack, doc, seed, spare=2, best=True)


PLANS = {"gz_torpedo_bay": gz_torpedo_bay}
