#!/usr/bin/env python3
"""stockshow.py - Fallout's own expression light shows, off its program and on the rig's lamps (PAD-2643).

    stockshow.py stage <store card> <out>          a project with one show: request SONG's own song plays the game's
                                                   show of request FROM, from AT ms on; prints FILES=<dir>
    stockshow.py map <port>                        cabrec.py's map of the port's cabinet lights
    stockshow.py playing <slot> <request>          names the running game's own current song (LE 0.83): a request fired
                                                   by hand plays but is not named, and the painter paints the named one
    stockshow.py check <program> <rec> <port> <request> [<ms>]
                                                   a cabrec.py recording against the frames of that request's show:
                                                   how many samples are one of its frames exactly, and in order

check exits 0 when nine in ten of the samples with a light on are frames of the show, their times running on with it."""
import json
import os
import shlex
import shutil
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..")))
SONG_NOW = 0x66deb30 + 0xb8                                # LE 0.83: the music picker's current song (u16)
SONG, FROM, AT, SLOT = 0xC4, 0xC5, 30000, -5111809          # song C4 plays from the record SLOT


def stage(card, out):
    import edmus
    from pinball_decryptor.core import staged_changes as SC
    from pinball_decryptor.plugins.stern import cab_shows as CS, mode_project as MP, spike3_modes as S3M
    from pinball_decryptor.plugins.stern.spike3_music import PROGRAM_NAME
    shutil.rmtree(out, ignore_errors=True)
    proj, work = os.path.join(out, "proj"), os.path.join(out, "work")
    os.makedirs(os.path.join(proj, "audio"))
    reader, image, close = edmus._store_reader(card)
    try:
        step = dict(CS.game_step(FROM, 60000, "original"), **{"from": AT})
        show = CS.norm_show({"name": "Borrowed", "slot": SLOT, "loop": False, "blades": [step], "speakers": [dict(step)]})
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
    print(open(os.path.join(dst, "cabshow.cfg"), encoding="utf-8").read(), file=sys.stderr)
    return 0


def _places(port):
    from pinball_decryptor.plugins.stern import cab_shows as CS, mode_project as MP
    return CS.layout_from_port(MP.read_port(port))


def lights_map(port):
    from pinball_decryptor.plugins.stern import cab_rec as CR
    print(CR.map_arg(CR.channels_from_port(port, _places(port))))
    return 0


def playing(slot, req):
    root = "/var/tmp/pad-s3/slot%s/root" % slot
    for p in filter(str.isdigit, os.listdir("/proc")):
        try:
            if os.readlink("/proc/%s/root" % p) != root:
                continue
            with open("/proc/%s/maps" % p) as f:
                maps = [m.split() for m in f if m.rstrip().endswith("/fallout_le/game")]
            base = [int(m[0].split("-")[0], 16) for m in maps if int(m[2], 16) == 0]
            if len(maps) < 5 or not base:
                continue
            with open("/proc/%s/mem" % p, "rb+", buffering=0) as m:
                m.seek(min(base) + SONG_NOW)
                m.write(struct.pack("<H", int(req, 0)))
            return 0
        except OSError:
            continue
    print("no game in slot %s" % slot)
    return 1


def check(program, rec, port, req):
    from pinball_decryptor.plugins.stern import cab_stock as ST
    with open(program, "rb") as f:
        elf = f.read()
    stock = ST.read(elf)
    row = next(r["row"] for r in stock["rows"] if r["request"] == int(req, 0))
    show, px = ST.frames(elf, stock, row), stock["pixels"]
    names = [p["name"] for p in _places(port)]
    src = []
    for n in names:
        kind, k = ST.pixel_of(n, px)
        src.append(k if kind == "blade" else stock["speakers"][k][0])
    want = {}
    for f in range(len(show) // (px * 3)):
        fr = show[f * px * 3:(f + 1) * px * 3]
        want.setdefault(b"".join(fr[3 * p:3 * p + 3] for p in src), []).append(f)
    with open(rec, "rb") as f:
        raw = f.read()
    per, n, lights = struct.unpack_from("<III", raw, 8)
    assert raw[:8] == b"PADCREC1" and lights == len(names), (raw[:8], lights, len(names))
    lit = hit = out_lit = 0
    line, near = [], None
    for i in range(n):
        s = raw[20 + i * lights * 3:20 + (i + 1) * lights * 3]
        if not any(s):
            continue
        lit += 1
        if s in want:
            hit += 1
            line.append((i, want[s]))
            out_lit += any(any(s[3 * k:3 * k + 3]) for k, nm in enumerate(names) if "-OUT" in nm)
        elif near is None:
            near = s
    # the show's place against the clock: frame - sample index stays put (same period) as the song plays
    votes = {}
    for i, fs in line:
        ks = [f * stock["rows"][row]["period"] - i * per for f in fs]
        for q in {k // 200 + d for k in ks for d in (0, 1)}:
            votes[q] = votes.get(q, 0) + 1
    best = max(votes.values()) if votes else 0
    at = max(votes, key=votes.get) * 200 if votes else 0
    print("request %s: %d samples, %d lit, %d are frames of its show exactly (%d with an outer strip lit); %d of them "
          "run on together, sample 0 being %d ms in" % (req, n, lit, hit, out_lit, best, at))
    if near is not None:
        fr = min(want, key=lambda w: sum(abs(a - b) for a, b in zip(w, near)))
        print("  a sample that is none: nearest frame %d, %d of %d bytes differ" % (
            want[fr][0], sum(a != b for a, b in zip(fr, near)), len(near)))
    ok = lit >= 50 and hit >= 0.9 * lit and best >= 0.9 * hit
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    a = sys.argv[1:]
    sys.exit({"stage": stage, "map": lights_map, "playing": playing, "check": check}[a[0]](*a[1:]))
