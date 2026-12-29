"""tiershow.py - an expression light show whose top and bottom speakers have steps of their own (PAD-2677): the set
tierproof.sh plays on a Spike 3 rig, and the check of the lights it recorded.

    tiershow.py stage <store card> <out> <rel>      the Try it set: the song's show "four" (left top and right bottom
                                                    yellow, forward; left bottom and right top blue, backward) and
                                                    "plain" (yellow forward on every ring) for the file it plays next
    tiershow.py map                                 cabrec.py's map of the panel's 40 lights, by their place on the wire
    tiershow.py check <recording> <four|plain>      each ring's colour and the way it turns, at every sample

The check does not use the app's light table: Stern's LED test numbers the panel's lights along the wire, left bottom 1-12,
left top 13-20, then the right side's the same, each counterclockwise from nine o'clock.
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

YELLOW, BLUE = "#ffff00", "#0000ff"
RATE = 200                                   # ms for a chase to move an eighth of the ring
RINGS = (("left bottom", 0, 12), ("left top", 12, 8), ("right bottom", 20, 12), ("right top", 32, 8))
FOUR = {"left top": (3, 1), "left bottom": (4, -1), "right top": (4, -1), "right bottom": (3, 1)}     # colour bits, way
WANT = {"four": FOUR, "plain": {r[0]: (3, 1) for r in RINGS}}


def stage(card, out, rel):
    import songshow
    from pinball_decryptor.core import staged_changes as SC
    from pinball_decryptor.plugins.stern import cab_shows as CS
    real = songshow.project

    def project(proj, *a):
        real(proj, *a)
        got = SC.load(proj)
        up, down = (CS.step(fx, 60000, c, "#000000", RATE) for fx, c in (("chase_up", YELLOW), ("chase_down", BLUE)))
        for s in got[CS.STAGED_KEY]["shows"]:
            if s["name"] == "own":
                s.update(name="four", speakers=[up], speakers_b=[down], speakers_r=[down], speakers_rb=[up])
            else:
                s.update(name="plain", speakers=[up])
        SC.save(proj, got)
    songshow.project = project
    return songshow.stage3(card, out, "turn", rel)


def rec_map():
    print(";".join("7:%d,7:%d,7:%d" % (r, r - 1, r + 1) for r in range(1, 120, 3)))
    return 0


def check(rec, which):
    b = open(rec, "rb").read()
    period, nf, nl = struct.unpack_from("<III", b, 8)
    assert b[:8] == b"PADCREC1" and nl == 40
    frames = [[sum((b[20 + (i * nl + k) * 3 + c] > 64) << c for c in range(3)) for k in range(nl)] for i in range(nf)]
    ok = True
    for name, at, n in RINGS:
        colour, way = WANT[which][name]
        rows = [f[at:at + n] for f in frames]
        seen = sorted({c for r in rows for c in r if c})
        turns = {1: 0, -1: 0}                              # clockwise = to the light numbered one lower
        for p, q in zip(rows, rows[1:]):
            for k in range(n):
                if q[k] and not p[k]:
                    cw, ccw = p[(k + 1) % n], p[(k - 1) % n]
                    if bool(cw) != bool(ccw):
                        turns[1 if cw else -1] += 1
        lit = [sum(map(bool, r)) for r in rows]
        good = seen == [colour] and turns[way] >= 10 and turns[-way] <= turns[way] // 20 and max(lit) <= n // 2
        ok &= good
        print("%s %s %s: colour bits seen %s (want %s), dots stepped clockwise %d, counterclockwise %d, %d-%d of %d lit, "
              "%d samples of %d ms" % ("ok  " if good else "FAIL", which, name, seen, colour, turns[1], turns[-1],
                                       min(lit), max(lit), n, nf, period))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit({"stage": stage, "map": rec_map, "check": check}[sys.argv[1]](*sys.argv[2:]))
