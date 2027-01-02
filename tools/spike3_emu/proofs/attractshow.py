#!/usr/bin/env python3
"""attractshow.py - expression light shows for attract mode and for a game on the Spike 3 rig (PAD-2835).

    attractshow.py stage <store card> <out> [<rec.bin>]
                       a project whose attract show is the recording (none: red lights), whose game show is green and
                       whose show for song C4 is blue, each pulsing (the sampler wants lights that change)
    attractshow.py stage2 <card> <set dir> <port>    Spike 2: the same as an override set, its modes in <set dir>-modes, its light map in <set dir>.map
    attractshow.py look <rec>                  one line: how lit it is, its colours, how often it changes
    attractshow.py colour <rec> <rrggbb>       PASS when nine in ten of its samples show that colour, at any brightness, on every light
    attractshow.py not <rec> <rrggbb>          PASS when none does
    attractshow.py same <rec.bin> <rec>        PASS when <rec>'s samples are the recording's own frames, in order"""
import json
import os
import shlex
import shutil
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..")))
SLOT = os.environ.get("SONG_SLOT", "-5111809")        # Fallout's song C4's record (stockshow.py); empty: no song's show


def _project(proj, port, image, rec=""):
    from patternshow import _read
    from pinball_decryptor.core import staged_changes as SC
    from pinball_decryptor.plugins.stern import cab_rec as CR, cab_shows as CS, mode_project as MP
    shutil.rmtree(proj, ignore_errors=True)
    os.makedirs(os.path.join(proj, "audio"))
    places = CS.layout_from_port(MP.read_port(os.path.join(HERE, "..", "..", "spike2_emu", "modes", "sdk", "ports", port)))

    def solid(name, colour, **kw):
        steps = [dict(CS.step("solid", 400), a=c, blend=0) for c in (colour, colour.replace("f", "7"))]
        return CS.norm_show(dict({"name": name, "loop": True, "blades": steps, "speakers": [dict(s) for s in steps]}, **kw))
    idle = solid("Idle", "#ff0000", when="attract")
    if rec:
        per, frames = _read(rec)
        CR.save(proj, "Attract", "this game", places, CR.pack(per, len(places), frames))
        step = dict(CS.step("rec", per * len(frames)), rec="Attract")
        idle = CS.norm_show({"name": "Idle", "when": "attract", "loop": True, "blades": [step], "speakers": [dict(step)]})
    shows = [idle, solid("Playing", "#00ff00", when="game")] + ([solid("Song", "#0000ff", slot=int(SLOT))] if SLOT else [])
    st = os.stat(image) if os.path.exists(image) else None
    with open(os.path.join(proj, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": image, "input_name": os.path.basename(image), "size": st.st_size if st else 1,
                   "mtime": int(st.st_mtime) if st else 1, "card_version": MP.card_from_name(image)[1]}, f)
    open(os.path.join(proj, ".checksums.md5"), "w").close()
    SC.save(proj, {CS.STAGED_KEY: {"shows": shows}})


def stage2(card, setdir, port):
    from pinball_decryptor.plugins.stern import engine as E
    for d in (setdir, setdir + E.OVERRIDE_MODES_SUFFIX):
        shutil.rmtree(d, ignore_errors=True)
    from pinball_decryptor.plugins.stern import cab_rec as CR, lampmap as LM, title_reader as TR
    _project(setdir + "-project", port, card)
    with open(setdir + ".map", "w", newline="\n") as f:          # what cabrec.sh samples
        f.write(CR.map_arg(CR.channels(LM.Elf(TR.game_program(card)[2], "the game program"))))
    E.write_overrides(card, setdir + "-project", setdir, log=lambda m, *_a, **_k: print(str(m), flush=True),
                      progress=lambda *a, **k: None)
    print(open(os.path.join(setdir + E.OVERRIDE_MODES_SUFFIX, "cabshow.cfg"), encoding="utf-8").read())
    return 0


def stage(card, out, rec=""):
    import edmus
    from pinball_decryptor.plugins.stern import spike3_modes as S3M
    from pinball_decryptor.plugins.stern.spike3_music import PROGRAM_NAME
    shutil.rmtree(out, ignore_errors=True)
    proj, work = os.path.join(out, "proj"), os.path.join(out, "work")
    reader, image, close = edmus._store_reader(card)
    try:
        _project(proj, "spike3/" + os.environ.get("PORTNAME", "fallout_le-0.83.port"), image, rec)
        plan = S3M.plan(proj, reader, work, log=lambda m, *_a, **_k: print("[stage] %s" % m, file=sys.stderr),
                        real_card=False, sound_ok=(True, ""))
        dst = os.path.join(work, "files")
        os.makedirs(dst, exist_ok=True)
        S3M.stage_try_it_sounds(reader, plan, dst)
        S3M.stage_try_it_scenes(plan, dst)
    finally:
        close()
    for name, src, _mode in plan.files():
        if name not in ("mode.so", PROGRAM_NAME):
            shutil.copyfile(src, os.path.join(dst, name))
    print("FILES=%s" % shlex.quote(dst))
    return 0


def _frames(path):
    from patternshow import _read
    return _read(path) if os.path.isfile(path) else (25, [b"\0\0\0"])        # no file: the lights held still


def look(rec):
    per, seen = _frames(rec)
    px = Counter(s[i:i + 3].hex() for s in seen for i in range(0, len(s), 3))
    n = sum(px.values())
    moves = sum(a != b for a, b in zip(seen, seen[1:]))
    print("%d ms, %d%% of the lights lit, %d of %d samples changed; %s" % (
        per * len(seen), 100 - 100 * px.get("000000", 0) // n, moves, len(seen),
        ", ".join("%s %d%%" % (c, 100 * k // n) for c, k in px.most_common(4))))
    return 0


def _share(rec, colour):
    seen = _frames(rec)[1]
    want = tuple(c > 0 for c in bytes.fromhex(colour))
    def all_of(s):                                             # a game may dim a strip (Pokemon's blades show 70%), never tint it
        return all(tuple(c > 0 for c in s[i:i + 3]) == want and len(set(s[i:i + 3]) - {0}) == 1 for i in range(0, len(s), 3))
    good = {s: all_of(s) for s in set(seen)}
    return sum(good[s] for s in seen), len(seen)


def colour(rec, want):
    got, n = _share(rec, want)
    print("%s %s: %d of %d samples are all %s" % ("PASS" if got >= 0.9 * n else "FAIL", os.path.basename(rec), got, n, want))
    return 0 if got >= 0.9 * n else 1


def not_(rec, want):
    got, n = _share(rec, want)
    print("%s %s: %d of %d samples are all %s (none should be)" % ("FAIL" if got else "PASS", os.path.basename(rec), got, n, want))
    return 1 if got else 0


def same(src, rec):
    (per, frames), (tick, seen) = _frames(src), _frames(rec)
    want = {}
    for i, f in enumerate(frames):
        want.setdefault(f, []).append(i * per)
    hits = [(i * tick, want[s]) for i, s in enumerate(seen) if s in want]
    ms, votes = per * len(frames), Counter()
    for t, at in hits:
        votes.update({(((a - t) % ms) // 50 + d) % (ms // 50) for a in at for d in (-1, 0, 1)})
    best, k = votes.most_common(1)[0] if votes else (0, 0)
    ok = len(seen) >= 100 and len(hits) >= 0.9 * len(seen) and k >= 0.9 * len(hits) and len({s for s in seen}) > 10
    print("%s %s: %d of %d samples of %d lights are the recording's own frames exactly (%d different ones), %d of them in "
          "its order from %d ms in" % ("PASS" if ok else "FAIL", os.path.basename(rec), len(hits), len(seen),
                                       len(seen[0]) // 3, len(set(seen)), k, best * 50))
    return 0 if ok else 1


if __name__ == "__main__":
    a = sys.argv[1:]
    sys.exit({"stage": stage, "stage2": stage2, "look": look, "colour": colour, "not": not_, "same": same}[a[0]](*a[1:]))
