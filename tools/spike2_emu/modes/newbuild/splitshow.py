"""splitshow.py - an expression light show whose left and right sides have steps of their own (PAD-2675): the set
splitshowjob.sh plays in the rig, and the check of the lights it recorded.

    splitshow.py stage <card> <set dir> <port>     the override set (two songs of image.bin) and <set dir>.env
    splitshow.py check <set dir>.json <split|plain> <recording>

Song 1's show is split: the left sides chase up in red, the right sides chase down in blue. Song 2's plays the red chase
on both sides. With PATTERNS=1 (PAD-2683) each song plays a light by light pattern instead: song 1 ten seconds with two
lights lit in each frame, song 2 one second of a single walking light, repeated. check: at each sample the lights are those the show paints at one moment of it (tools/spooky_emu/modes/
proc/lightshow.py, which the tests hold to the runtime light for light), and those moments go on with the clock.
"""
import json
import os
import shutil
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
for _p in (HERE, REPO, os.path.join(REPO, "tools", "spooky_emu", "modes", "proc")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

SECS = 10.0
RATE = 1500                      # ms for the chase to move on by one of its bands
UP, DOWN = ("chase_up", 0xff0000), ("chase_down", 0x0000ff)


def stage(card, setdir, port):
    import hashlib
    import soundset
    from pinball_decryptor.core import staged_changes as SC
    from pinball_decryptor.plugins.stern import cab_rec as CR, cab_shows as CS, engine as E, lampmap as LM
    from pinball_decryptor.plugins.stern import mode_project as MP
    from pinball_decryptor.plugins.stern import sound_modes as SMo
    log = lambda m, *_a, **_k: print(str(m), flush=True)        # noqa: E731
    setdir = os.path.abspath(setdir)
    work, modes, proj = setdir + "-work", setdir + E.OVERRIDE_MODES_SUFFIX, setdir + "-project"
    for d in (work, setdir, modes, proj):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(work)
    songs = soundset.candidates(card, work, log)[:2]
    rels = ["audio/idx%04d.wav" % s[1] for s in songs]
    os.makedirs(os.path.join(proj, "audio"))
    sums = ""
    for n, rel in enumerate(rels):                                  # each song replaced by ten seconds of a tone
        path = os.path.join(proj, *rel.split("/"))
        soundset.wav(path, 0, songs[n][3], songs[n][2])
        with open(path, "rb") as f:
            sums += "%s\t%s\n" % (rel, hashlib.md5(f.read()).hexdigest())
        soundset.wav(path, 700 + 200 * n, SECS, songs[n][2])
    with open(os.path.join(proj, ".checksums.md5"), "w", newline="\n") as f:
        f.write(sums)
    size = os.stat(card)
    with open(os.path.join(proj, ".extract_source.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "size": size.st_size,
                   "mtime": int(size.st_mtime), "card_version": os.path.basename(port).rsplit("-", 1)[1][:-5]}, f)
    st = lambda what: CS.step(what[0], 60000, "#%06x" % what[1], "#000000", RATE)     # noqa: E731
    if os.environ.get("PATTERNS"):
        return _stage_patterns(card, setdir, port, proj, work, modes, songs, rels, log)
    shows = [CS.norm_show(dict(name="apart", slot=SMo.slot_key(rels[0]), loop=True, blades=[st(UP)], speakers=[st(UP)],
                               blades_r=[st(DOWN)], speakers_r=[st(DOWN)])),
             CS.norm_show(dict(name="together", slot=SMo.slot_key(rels[1]), loop=True, blades=[st(UP)],
                               speakers=[st(UP)]))]
    SC.save(proj, {CS.STAGED_KEY: {"shows": shows}})
    E.write_overrides(card, proj, setdir, log=log, progress=lambda *a, **k: None)
    cfg = open(os.path.join(modes, "cabshow.cfg"), encoding="utf-8").read()
    print(cfg)
    assert "split blades" in cfg and "speakers_r chase_down" in cfg
    from pinball_decryptor.plugins.stern.formats import linux_partitions
    with open(card, "rb") as disk:
        game = E._extract_inputs(disk, linux_partitions(card), work, log)[0]
    elf = LM.Elf(game, "the game program")
    places, chans = CS.layout(elf), CR.channels(elf)
    assert len(places) == len(chans) == len(MP.read_port(port)["cablamp"])
    with open(setdir + ".json", "w") as f:
        json.dump({"lights": places}, f)
    with open(setdir + ".env", "w", newline="\n") as f:
        f.write("REQS='%d %d'\nMAP='%s'\n" % (songs[0][0], songs[1][0], CR.map_arg(chans)))
    print("SPLITSHOW SET OK", songs, len(places), "lights")
    return 0


TICK = 100                       # ms a frame of the patterns shows


def pattern_frames(n):
    """{"split", "plain"}: each frame of the two patterns as the colour bits (1 red, 2 blue) of its *n* lights."""
    walk = lambda f, *at: [max((c for k, c in at if k == i), default=0) for i in range(n)]      # noqa: E731
    return {"split": [walk(f, (f % n, 3), ((f * 7 + f // n + 3) % n, 1)) for f in range(int(SECS * 1000) // TICK)],
            "plain": [walk(f, (f * 3 % n, 2)) for f in range(1000 // TICK)]}


def _stage_patterns(card, setdir, port, proj, work, modes, songs, rels, log):
    from pinball_decryptor.core import staged_changes as SC
    from pinball_decryptor.plugins.stern import cab_rec as CR, cab_shows as CS, engine as E, lampmap as LM
    from pinball_decryptor.plugins.stern import sound_modes as SMo
    from pinball_decryptor.plugins.stern.formats import linux_partitions
    with open(card, "rb") as disk:
        elf = LM.Elf(E._extract_inputs(disk, linux_partitions(card), work, log)[0], "the game program")
    places, chans = CS.layout(elf), CR.channels(elf)
    shows = []
    for (name, frames), rel in zip(pattern_frames(len(places)).items(), rels):
        raw = [b"".join(bytes(((c & 1) * 255, 0, (c >> 1) * 255)) for c in f) for f in frames]
        CR.save(proj, name, "test", places, CR.pack(TICK, len(places), raw), kind=CR.PATTERN)
        st = dict(CS.step("rec", 60000), rec=name, again=True)
        shows.append(CS.norm_show(dict(name=name, slot=SMo.slot_key(rel), loop=True, blades=[st], speakers=[dict(st)])))
    SC.save(proj, {CS.STAGED_KEY: {"shows": shows}})
    E.write_overrides(card, proj, setdir, log=log, progress=lambda *a, **k: None)
    cfg = open(os.path.join(modes, "cabshow.cfg"), encoding="utf-8").read()
    print(cfg)
    assert "speakers rec 60000 0 1 0 0" in cfg and "speakers rec 60000 1 1 0 0" in cfg
    with open(setdir + ".json", "w") as f:
        json.dump({"lights": places, "patterns": True}, f)
    with open(setdir + ".env", "w", newline="\n") as f:
        f.write("REQS='%d %d'\nMAP='%s'\n" % (songs[0][0], songs[1][0], CR.map_arg(chans)))
    print("SPLITSHOW SET OK", songs, len(places), "lights")
    return 0


def _check_patterns(lights, which, rec):
    b = open(rec, "rb").read()
    period, nf, nl = struct.unpack_from("<III", b, 8)
    assert b[:8] == b"PADCREC1" and nl == len(lights)
    want = pattern_frames(nl)[which]
    ms = TICK * len(want)
    hits, votes, frames = 0, {}, set()
    for i in range(nf):
        o = 20 + i * nl * 3
        now = [(b[o + k * 3] > 64) * 1 + (b[o + k * 3 + 2] > 64) * 2 for k in range(nl)]
        at = [f for f, row in enumerate(want) if row == now]
        hits += bool(at)
        frames.update(at)
        for q in {(f * TICK - i * period) % ms // 100 + d for f in at for d in (0, 1)}:
            votes[q] = votes.get(q, 0) + 1
    on = max(votes.values(), default=0)
    ok = hits >= 0.9 * nf and on >= 0.9 * hits and len(frames) >= min(len(want), nf * period // TICK) * 0.9
    print("%s %s: all %d lights as one of the pattern's frames in %d of %d samples (%d of its %d frames seen), %d of them in "
          "step with the clock, over %d ms of a %d ms pattern" % ("ok  " if ok else "FAIL", which, nl, hits, nf, len(frames),
                                                                 len(want), on, nf * period, ms))
    return 0 if ok else 1


def check(spec, which, rec):
    import lightshow as PY
    spec = json.load(open(spec))
    lights = spec["lights"]
    if spec.get("patterns"):
        return _check_patterns(lights, which, rec)
    b = open(rec, "rb").read()
    period, nf, nl = struct.unpack_from("<III", b, 8)
    assert b[:8] == b"PADCREC1" and nl == len(lights)
    # which third of the colour each light shows: the board's levels are not the show's 0-255
    seen = lambda c: (c >> 16 > 64) * 1 + ((c & 255) > 64) * 2                        # noqa: E731
    paint = {}
    for name in ("split", "plain"):
        up, down = (tuple([PY.CX_NAMES.index(k), 60000, c, 0, RATE, 0]) for k, c in (UP, DOWN))
        paint[name] = [[seen(PY.colour(down if name == "split" and x["side"] > 0 else up, x["side"], x["u"], k, t))
                        for k, x in enumerate(lights)] for t in range(0, RATE, 10)]
    good = {"split": 0, "plain": 0}
    moments = []
    for i in range(nf):
        o = 20 + i * nl * 3
        now = [(b[o + k * 3] > 64) * 1 + (b[o + k * 3 + 2] > 64) * 2 for k in range(nl)]
        for name in good:
            off = [sum(p != q for p, q in zip(now, row)) for row in paint[name]]
            if min(off) == 0:
                good[name] += 1
                if name == which:
                    hits = [t for t, n in enumerate(off) if n == 0]
                    moments.append((i, hits[len(hits) // 2] * 10))
    other = {"split": "plain", "plain": "split"}[which]
    steps = [(tb - ta) % RATE for (a, ta), (c, tb) in zip(moments, moments[1:]) if c == a + 1]
    pace = sum(s if s < RATE / 2 else s - RATE for s in steps) / max(1, len(steps)) / period
    ok = good[which] >= 0.9 * nf and good[other] <= 0.05 * nf and 0.8 < pace < 1.2
    print("%s %s: every one of %d lights as the show paints them in %d of %d samples (as the %s show: %d); the show "
          "moves on %.2f ms a ms" % ("ok  " if ok else "FAIL", which, nl, good[which], nf, other, good[other], pace))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit({"stage": stage, "check": check}[sys.argv[1]](*sys.argv[2:]))
