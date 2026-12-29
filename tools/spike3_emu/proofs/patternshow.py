#!/usr/bin/env python3
"""patternshow.py - light by light patterns on the Spike 3 rig (PAD-2683), staged and checked for stockshowproof.sh PATTERNS=1.

    patternshow.py stage <store card> <out>         a project whose song C4 has one show of two steps: "Edited", STEP ms of
                                                    the game's own show of request C5 with lights changed one by one, then
                                                    "Cut", one second of that show, again and again; prints FILES=<dir>
    patternshow.py check <pattern .bin> <recording> <edited|cut>
                                                    a cabrec.py recording against the pattern's frames, light for light

What is changed in "Edited": the blades' first five lights are magenta all the time, and one white light walks round each
speaker, a light a 100 ms. check exits 0 when nine samples in ten are frames of the pattern exactly and run on with it
(for "cut", start again after its last)."""
import json
import os
import shlex
import shutil
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..")))
FROM, SLOT = 0xC5, -5111809                                 # the show copied; song C4's record (stockshow.py)
AT, STEP, CUT_AT, CUT = 30000, 20000, 42000, 1000           # ms
MAGENTA, WHITE = b"\xff\x00\xff", b"\xff\xff\xff"


def patterns(game, places):
    """(period, the edited part's frames, the cut's frames) of the show of request FROM, on this cabinet's lights."""
    from pinball_decryptor.plugins.stern import cab_patterns as CP, cab_stock as ST
    with open(game, "rb") as f:
        elf = f.read()
    stock = ST.read(elf)
    row = next(r for r in stock["rows"] if r["request"] == FROM)
    full = ST.bake(ST.frames(elf, stock, row["row"]), stock["pixels"], stock["speakers"], places)
    per = row["period"]
    part = lambda at, ms: full[at // per:(at + ms) // per]                            # noqa: E731
    edited = [bytearray(f) for f in part(AT, STEP)]
    for s in CP.strips(places):
        for i, f in enumerate(edited):
            if s["key"].startswith("speaker"):
                k = s["idx"][i * per // 100 % len(s["idx"])]
                f[3 * k:3 * k + 3] = WHITE
            else:
                for k in s["idx"][:5]:
                    f[3 * k:3 * k + 3] = MAGENTA
    return per, [bytes(f) for f in edited], part(CUT_AT, CUT)


def stage(card, out):
    import edmus
    from pinball_decryptor.core import staged_changes as SC
    from pinball_decryptor.plugins.stern import cab_rec as CR, cab_shows as CS, mode_project as MP, spike3_modes as S3M
    from pinball_decryptor.plugins.stern.spike3_music import PROGRAM_NAME
    shutil.rmtree(out, ignore_errors=True)
    proj, work = os.path.join(out, "proj"), os.path.join(out, "work")
    os.makedirs(os.path.join(proj, "audio"))
    sdk = os.path.join(HERE, "..", "..", "spike2_emu", "modes", "sdk", "ports", "spike3")
    places = CS.layout_from_port(MP.read_port(os.path.join(sdk, os.environ.get("PORTNAME", "fallout_le-0.83") + ".port")))
    games = os.path.join(card, "games")
    game = next(p for d in sorted(os.listdir(games)) for p in [os.path.join(games, d, "game")] if os.path.isfile(p))
    per, edited, cut = patterns(game, places)
    for name, frames in (("Edited", edited), ("Cut", cut)):
        CR.save(proj, name, "Fallout", places, CR.pack(per, len(places), frames), kind=CR.PATTERN)
    steps = [dict(CS.step("rec", STEP), rec="Edited"), dict(CS.step("rec", 60000), rec="Cut", again=True)]
    show = CS.norm_show({"name": "Patterns", "slot": SLOT, "loop": False, "blades": steps,
                         "speakers": [dict(s) for s in steps]})
    reader, image, close = edmus._store_reader(card)
    try:
        st = os.stat(image) if os.path.exists(image) else None
        with open(os.path.join(proj, ".extract_source.json"), "w", encoding="utf-8") as f:
            json.dump({"input_path": image, "input_name": os.path.basename(image), "size": st.st_size if st else 1,
                       "mtime": int(st.st_mtime) if st else 1, "card_version": MP.card_from_name(image)[1]}, f)
        open(os.path.join(proj, ".checksums.md5"), "w").close()
        SC.save(proj, {CS.STAGED_KEY: {"shows": [show]}})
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
    print("RECS=%s" % shlex.quote(CR.folder(proj)))
    print(open(os.path.join(dst, "cabshow.cfg"), encoding="utf-8").read(), file=sys.stderr)
    return 0


def _read(path):
    with open(path, "rb") as f:
        raw = f.read()
    per, n, lights = struct.unpack_from("<III", raw, 8)
    assert raw[:8] == b"PADCREC1", path
    return per, [raw[20 + i * lights * 3:20 + (i + 1) * lights * 3] for i in range(n)]


def check(pattern, rec, which):
    (per, frames), (tick, seen) = _read(pattern), _read(rec)
    assert len(frames[0]) == len(seen[0]), (len(frames[0]), len(seen[0]))
    ms, again = per * len(frames), which == "cut"
    want = {}
    for i, f in enumerate(frames):
        want.setdefault(f, []).append(i * per)
    hits = [(i * tick, want[s]) for i, s in enumerate(seen) if s in want]
    votes = {}                                              # where in the pattern sample 0 is, to 50 ms
    for t, at in hits:
        for q in {((a - t) % ms if again else a - t) // 50 + d for a in at for d in (-1, 0, 1)}:
            votes[q] = votes.get(q, 0) + 1
    best = max(votes, key=votes.get) if votes else 0
    ok = len(seen) >= 100 and len(hits) >= 0.9 * len(seen) and votes[best] >= 0.9 * len(hits)
    ok &= not again or len(seen) * tick >= 3 * ms           # it went round at least twice while it was watched
    print("%s %s: %d of %d samples of %d lights are the pattern's own frames exactly (%d different ones); %d of them run on "
          "together from %d ms in, over %d ms of a %d ms pattern" % (
              "PASS" if ok else "FAIL", which, len(hits), len(seen), len(seen[0]) // 3, len({s for s in seen if s in want}),
              votes.get(best, 0), best * 50, len(seen) * tick, ms))
    if not ok and seen:
        s = next((s for s in seen if s not in want), None)
        if s is not None:
            near = min(frames, key=lambda f: sum(a != b for a, b in zip(f, s)))
            print("  one that is none: %d of %d bytes differ from the nearest" % (sum(a != b for a, b in zip(near, s)), len(s)))
    return 0 if ok else 1


if __name__ == "__main__":
    a = sys.argv[1:]
    sys.exit({"stage": stage, "check": check}[a[0]](*a[1:]))
