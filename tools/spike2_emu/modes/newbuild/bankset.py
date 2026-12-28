"""bankset.py <card> <set dir> <bank> <original.wav dir> [--random] - the override set bankturnjob.sh plays, built by
Write's own code: files in turn on one of the game's own music-bank songs (PAD-2587).

The song is one that a request playing a single sound id of <bank> starts with; it stays as extracted (file 1), a
1000 Hz and a 2000 Hz file follow it. <original.wav dir> is an extract's audio folder (music_catNN_NNNN*.wav).
<set dir>.env gets REQ, REL and ORIGINAL for the job; exit 0 when sounds.cfg turns the request's own sound id.
"""
import glob
import hashlib
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import soundset as S  # noqa: E402

TONE_SECS = 10.0


def pick(card, work, bank, log):
    """``(request, record, sound id)``."""
    from pinball_decryptor.plugins.stern import clip_sounds as CS
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern.formats import linux_partitions
    from pinball_decryptor.plugins.stern.info import container_counts
    with open(card, "rb") as disk:
        gr, img, reader, _f, _i = E._extract_inputs(disk, linux_partitions(card), work, log)
        banks = E._game_banks_read(gr, img, reader, [bank], work, log)
    with open(img, "rb") as f:
        fragments = container_counts(f.read(0x100))[0]
    _n, lists, _t, _r = CS.request_table(open(gr, "rb").read(), fragments)
    for req, sids in enumerate(lists):
        got = banks[bank].plays.get(sids[0]) if len(sids) == 1 else None
        if got and got[2] and got[2][0] is not None:
            return req, got[2][0], sids[0]
    raise SystemExit("no request plays one sound id of bank %d alone" % bank)


def main():
    rand = "--random" in sys.argv
    card, setdir, bank, wavs = [a for a in sys.argv[1:] if a != "--random"][:4]
    bank, setdir = int(bank), os.path.abspath(setdir)
    log = lambda m, *_a, **_k: print(str(m), flush=True)        # noqa: E731
    from pinball_decryptor.core import staged_changes as SC
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import sound_modes as SMo
    work, proj = setdir + "-work", setdir + "-project"
    for d in (work, proj, setdir, setdir + E.OVERRIDE_MODES_SUFFIX):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(work)
    req, rec, sid = pick(card, work, bank, log)
    original = glob.glob(os.path.join(wavs, "music_cat%02d_%04d*.wav" % (bank, rec)))[0]
    rel = "audio/" + os.path.basename(original)
    tones = [os.path.join(work, "tone%d.wav" % hz) for hz in (1000, 2000)]
    for path, hz in zip(tones, (1000, 2000)):
        S.wav(path, hz, TONE_SECS, 2)
    S.make_project(proj, card, rel, 1.0, 2, "turn", [original] + tones)
    with open(original, "rb") as f, open(os.path.join(proj, ".checksums.md5"), "w", newline="\n") as c:
        c.write("%s\t%s\n" % (rel, hashlib.md5(f.read()).hexdigest()))     # the song as extracted: unchanged
    if rand:
        SC.save(proj, {"sound_modes": {"names": [], "slots": {}, "turns": {rel: tones}, "random": [rel]}})
    why, slots = SMo.offer_turns(proj, [rel])
    if why or slots.get(rel):
        raise SystemExit("refused: %s" % (why or slots[rel]))
    E.write_overrides(card, proj, setdir, log=log, progress=lambda *a, **k: None)
    text = open(os.path.join(setdir + E.OVERRIDE_MODES_SUFFIX, SMo.CFG_NAME), encoding="utf-8").read()
    print(text)
    tsid = [ln.split("\t") for ln in text.splitlines() if ln.startswith("tsid\t")]
    with open(setdir + ".env", "w", newline="\n") as f:
        f.write("REQ=%d\nREL='%s'\nORIGINAL_NAME='%s'\n" % (req, rel, os.path.basename(original)))
    ok = {int(ln[1]) for ln in tsid if int(ln[3]) == sid} == {2, 3} and bool(rand) == ("\nrandom\t" in text)
    print("BANKSET %s request %d sound id 0x%x %s" % ("OK" if ok else "BAD", req, sid, rel))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
