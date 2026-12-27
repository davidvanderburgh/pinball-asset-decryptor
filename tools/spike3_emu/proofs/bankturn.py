"""bankturn.py - files in turn on a music-bank song of a Spike 3 card (PAD-2587), bankturnproof.sh's two halves.

    bankturn.py stage <store card> <out> <rel> <original.wav> [--random]   the Try it set: the song kept as file 1,
                                                      a 1000 Hz and a 2000 Hz file after it. Prints FILES= and SECS=
    bankturn.py check <dir> <original.wav> [--random]  the recorded sound after each fire, matched to the game's own
                                                      song (correlation) or a tone (share of the energy), against the
                                                      file the runtime says it played. Writes <dir>/verdict.txt
"""
import json
import os
import re
import shlex
import shutil
import sys
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
for _p in (HERE, os.path.dirname(HERE), REPO):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import edmus  # noqa: E402

TONES = {2: 1000.0, 3: 2000.0}
#: how much of each fire is judged: a sound id can go on to another part of the song after the first
HEAR_SECS = 6.0
PLAYED = re.compile(r"sounds in turn: \w+ (?:played|looked up) \(\d+ time\(s\)\) - file (\d+) of (\d+)")


def _read(path):
    import numpy as np
    with wave.open(path, "rb") as w:
        a = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, w.getnchannels())
        return a.mean(axis=1), w.getframerate(), w.getnchannels()


def stage(card, out, rel, original, rand):
    from pinball_decryptor.core import staged_changes as SC
    from pinball_decryptor.plugins.stern import mode_project as MP
    from pinball_decryptor.plugins.stern import sound_modes as SMo
    from pinball_decryptor.plugins.stern import spike3_modes as S3M
    from pinball_decryptor.plugins.stern.spike3_music import PROGRAM_NAME
    shutil.rmtree(out, ignore_errors=True)
    proj, work = os.path.join(out, "proj"), os.path.join(out, "work")
    os.makedirs(out)
    say = lambda m, *_a, **_k: print("[stage] " + str(m), file=sys.stderr)      # noqa: E731
    reader, image, close = edmus._store_reader(card)
    try:
        game, version = MP.card_from_name(image)
        x, rate, chans = _read(original)
        secs = len(x) / float(rate)
        edmus._project(proj, image, version, rel, secs, chans)
        shutil.copyfile(original, os.path.join(proj, *rel.split("/")))      # the song as extracted: unchanged
        import hashlib
        with open(original, "rb") as f, open(os.path.join(proj, ".checksums.md5"), "w", newline="\n") as c:
            c.write("%s\t%s\n" % (rel, hashlib.md5(f.read()).hexdigest()))
        files = []
        for k, hz in sorted(TONES.items()):
            files.append(os.path.join(proj, "tone%d.wav" % int(hz)))
            edmus.wav(files[-1], hz, secs * 0.9, chans)
        SC.save(proj, {"sound_modes": {"names": [], "slots": {}, "turns": {rel: files}, "random": [rel] if rand else []},
                       "editions": {}, "service_menu": {}})
        why, slots = SMo.offer_turns(proj, [rel])
        if why or slots.get(rel):
            print("REFUSED: %s" % (why or slots[rel]))
            return 2
        mplan = S3M.plan(proj, reader, work, log=say, real_card=False, sound_ok=(True, ""))
        names = [n for n, _s, _m in mplan.files()] if mplan is not None else []
        if "sounds.cfg" not in names:
            print("REFUSED: the set has no sounds.cfg")
            return 2
        dst = os.path.join(work, "files")
        S3M.stage_try_it_sounds(reader, mplan, dst)
        S3M.stage_try_it_scenes(mplan, dst)
    finally:
        close()
    for name, src, _mode in mplan.files():
        if name not in ("mode.so", PROGRAM_NAME):
            shutil.copyfile(src, os.path.join(dst, name))
    print("FILES=%s\nSECS=%.2f" % (shlex.quote(dst), secs))
    return 0


def match(seg, rate, song, song_rate):
    """``(correlation with the song, {file: % at its tone})`` of one fire's recording."""
    import numpy as np
    seg = seg - seg.mean()
    shares = {k: edmus.tone_share(seg, rate, hz) for k, hz in TONES.items()}
    n = int(len(song) * rate / float(song_rate))
    ref = np.interp(np.arange(n) * song_rate / float(rate), np.arange(len(song)), song)
    ref = ref[:int(4 * rate)] - ref[:int(4 * rate)].mean()
    size = 1 << int(np.ceil(np.log2(len(seg) + len(ref))))
    c = np.fft.irfft(np.fft.rfft(seg, size) * np.conj(np.fft.rfft(ref, size)), size)[:max(1, len(seg) - len(ref))]
    e = np.concatenate(([0.0], np.cumsum(seg.astype(np.float64) ** 2)))
    p = e[len(ref):len(ref) + len(c)] - e[:len(c)]
    r = c[:len(p)] / np.sqrt(np.maximum(p, 1e4) * float((ref ** 2).sum()))
    return float(np.abs(r).max()) if len(r) else 0.0, shares


def check(out, original, rand):
    import numpy as np
    song, srate, _c = _read(original)
    marks = [json.loads(ln) for ln in open(os.path.join(out, "marks.jsonl"), encoding="utf-8") if ln.strip()]
    by = {m["label"]: m for m in marks}
    fmts = edmus.pcm_formats(open(os.path.join(out, "alsa.txt"), encoding="utf-8", errors="replace").read())
    log = open(os.path.join(out, "mode.log"), encoding="utf-8", errors="replace").read()
    lines = log.splitlines()
    fires, heard, checks = len([m for m in by if m.startswith("fire_")]), [], []
    for k in range(1, fires + 1):
        a, b = by["fire_%d" % k], by["end_%d" % k]
        best = None
        for name in sorted(b["pcm"]):
            rate, ch, _f = fmts.get(name) or (edmus.rate_from_marks(marks, name) or 48000, 2, 2)
            lo, hi = (int(m["pcm"].get(name, 0)) // (2 * ch) * (2 * ch) for m in (a, b))
            with open(os.path.join(out, "pcm." + name), "rb") as f:
                f.seek(lo)
                x = np.frombuffer(f.read(hi - lo), "<i2").astype(np.float64)
            x = x[:len(x) // ch * ch].reshape(-1, ch)
            for c in range(ch):
                if len(x) and (best is None or x[:, c].std() > best[1].std()):
                    best = (name, x[:, c], rate)
        name, seg, rate = best
        seg = seg[:int(HEAR_SECS * rate)]
        corr, shares = match(seg, rate, song, srate)
        tone = max(shares, key=shares.get)
        got = tone if shares[tone] > 80 else 1 if corr > 0.6 else 0
        heard.append(got)
        # the runtime's line written during this fire (a game may look the song up once by itself while it boots)
        said = PLAYED.findall("\n".join(lines[a["log"]:b["log"]]))
        want = int(said[0][0]) if len(said) == 1 else None
        checks.append((bool(got) and got == want, "fire %d: the runtime says file %s, heard file %d (song match %.2f, %s, "
                       "level %.0f, pcm.%s)" % (k, want, got, corr, ", ".join("%d Hz %.0f%%" % (TONES[t], s)
                                                for t, s in sorted(shares.items())), seg.std(), name)))
    if rand:
        checks.append((set(heard) == {1, 2, 3} and heard != [1 + i % 3 for i in range(fires)],
                       "at random: %s" % heard))
    else:
        first = heard[0] if heard and heard[0] else 1
        checks.append((heard == [1 + (first - 1 + i) % 3 for i in range(fires)], "one after another: %s" % heard))
    text = edmus.verdict_lines(checks)
    with open(os.path.join(out, "verdict.txt"), "w", encoding="utf-8") as f:
        f.write(text)
    print(text)
    return 0 if text.startswith("VERDICT PASS") else 1


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--random"]
    rnd = "--random" in sys.argv
    sys.exit(stage(args[1], args[2], args[3], args[4], rnd) if args[0] == "stage" else check(args[1], args[2], rnd))
