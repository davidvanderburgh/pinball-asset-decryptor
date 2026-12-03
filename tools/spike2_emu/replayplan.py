#!/usr/bin/env python3
"""replayplan.py - what a replay's rig is handed besides the switches (PAD-1824).

    replayplan.py <recording> <dump dir>

A game the machine played makes random picks (a clip variant, a sound slot's file, a jukebox song) and reads saved
progress (a mode's counter kept between games, each player's own). Since PAD-1824 the mode runtime's input trace
writes, at each game's start (PAD-1825's [rand] line, the seed of the game's own draws, goes to the rig on its own,
replay_seed):

    [picks] <ms> ms seed <hex> counts ... clips ... sounds ... jukebox ... modes ...  the seed and the picks' carry-over
    [saved] <ms> ms <owner> <key> <value>                                              the saved progress store, a line each
    [owner] <ms> ms <player> <owner>                                                   whose saved progress a player's is

(a later [picks] line in the game: a new seed, a co-op player's first ball). This writes them into the rig's /dump
before it boots: ``pad_replay_plan`` (the seeds, the carry-over and the owners, each owner's time from the game's
start; the runtime reads it at its start, rplan_load) and ``pad_saved_progress`` (the store as the game began). The
first replay of a real game (PAD-1803) parted at Mystery Video's award: the mode plays its videos in turn from a
counter kept in saved progress, under David's Insider login - 4 on the machine, nothing on the rig.

A recording from a runtime before this has no [picks] line: the rig is left as it is (and a stale plan taken away),
and this says so.
"""
import os
import re
import sys

PLAN = "pad_replay_plan"
STORE = "pad_saved_progress"
START = re.compile(r"^\[trace\] (\d+) ms game \d+ start at ")
RAND = re.compile(r"^\[picks\] (\d+) ms seed ([0-9a-fA-F]{1,8})(?: (.*))?$")
SAVED = re.compile(r"^\[saved\] (\d+) ms (\S+ \S+ -?\d+)\s*$")
OWNER = re.compile(r"^\[owner\] (\d+) ms ([1-4]) (\S+)\s*$")


def plan(lines):
    """The rig's files from a game's trace lines: ``dict(plan=text or None, store=text or None, seeds, owners,
    saved)``. *plan* None: the trace has no seed (a runtime before PAD-1824)."""
    start = None
    seeds, owners, saved = [], [], []
    saved_at = None
    for raw in lines:
        line = raw.rstrip("\r\n")
        m = START.match(line)
        if m and start is None:
            start = int(m.group(1))
            continue
        m = RAND.match(line)
        if m:
            seeds.append("seed 0x%s%s" % (m.group(2).lower(), " " + m.group(3).strip() if m.group(3) else ""))
            continue
        m = SAVED.match(line)
        if m:
            if saved_at is None:
                saved_at = m.group(1)
            if m.group(1) == saved_at:            # the store as the game began, not a later game's
                saved.append(m.group(2))
            continue
        m = OWNER.match(line)
        if m:
            owners.append((int(m.group(1)), int(m.group(2)), m.group(3)))
    if not seeds:
        return dict(plan=None, store=None, seeds=0, owners=0, saved=0)
    t0 = start if start is not None else min([o[0] for o in owners] or [0])
    text = "".join(s + "\n" for s in seeds)
    text += "".join("owner %d %d %s\n" % (max(0, ms - t0), p, who) for ms, p, who in owners)
    return dict(plan=text, store="".join(s + "\n" for s in saved), seeds=len(seeds), owners=len(owners),
                saved=len(saved))


def _put(path, text, like):
    """*text* to *path*, owned as the folder *like* is (a rig run as root writes what the game, not root, reads)."""
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    try:
        st = os.stat(like)
        os.chown(path, st.st_uid, st.st_gid)
    except (OSError, AttributeError):
        pass


def write(rec, dump):
    """Put the plan and the store of recording *rec* (its switches.log) in *dump*: what was done, in a sentence."""
    with open(os.path.join(rec, "switches.log"), encoding="utf-8", errors="replace") as f:
        p = plan(f)
    os.makedirs(dump, exist_ok=True)
    for stale in (PLAN, PLAN + ".used"):
        try:
            os.remove(os.path.join(dump, stale))
        except OSError:
            pass
    if p["plan"] is None:
        return ("the machine's trace has no seed (an older mode runtime wrote it): random picks and saved progress "
                "are the rig's own, so the replay can part at the first one")
    _put(os.path.join(dump, PLAN), p["plan"], dump)
    store = os.path.join(dump, STORE)
    if p["store"]:
        _put(store, p["store"], dump)
    else:
        try:
            os.remove(store)
        except OSError:
            pass
    return ("the machine's random picks (%d seed%s) and saved progress as the game began (%d line%s, %d owner "
            "change%s) handed to the rig" % (p["seeds"], "" if p["seeds"] == 1 else "s", p["saved"],
                                             "" if p["saved"] == 1 else "s", p["owners"],
                                             "" if p["owners"] == 1 else "s"))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__.split("\n\n")[1])
    print(write(sys.argv[1], sys.argv[2]))
