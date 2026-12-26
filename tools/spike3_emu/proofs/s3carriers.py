"""s3carriers.py - the spoken words' carriers of a Spike 3 build (PAD-1607's recipe, rebuilt in the repo by PAD-1727).

A carrier is a request of the game's it never plays: the spoken words swap its record while one of them is said
(``accessibility.SPEAK_CARRIERS_A64``). Two steps (docs/plans/pad1589_accessibility.md, "The carriers on the other
Spike 3 builds"):

    python s3carriers.py cands <card folder | game program> [image.bin] > cands.tsv
        requests of ONE sound id whose recording is mono, 1.5-2.6 s and named by no other request, longest first
        (request 24, the framework's own, never): ``<request>\t<sound id>\t<record>\t<seconds>\t<channels>``. A
        build with too few of them (AC/DC Remastered, PAD-2378) gives its stereo ones after the mono
    python s3carriers.py music <card folder | game program> [image.bin] > music.tsv
        PAD-2505: the same for a mode's own music (``mode_sounds.TITLES_A64``): requests of ONE stereo recording of
        8 s or more, longest first, whose recording no other request plays (one swap would take both)
    python s3carriers.py pick cands.tsv <mode.log> [...]
        the candidates the census's sound log (``<ms> [pad] sound <request> <n>`` lines, s3soundcensus.sh) never
        heard, longest first; the first five are the build's carriers

A card folder is a shared-store card (``/mnt/wsl/cards/spike3/cards/<id>``) or any tree holding
``games/<title>/game`` and its ``image.bin``.
"""
import glob
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "..", "..")))

MIN_S, MAX_S = 1.5, 2.6
MUSIC_S = 8.0                     # a mode's music carrier: a song, not a sting
WANTED = 5                        # a build's carriers
NEVER = {24}                      # the framework's own 2.52 s request: Star Wars ELG's Spike 2 census heard it played
SOUND_LINE = re.compile(r"\[pad\] sound (\d+) \d+")


def _paths(where, image=None):
    if os.path.isdir(where):
        progs = [p for p in glob.glob(os.path.join(where, "games", "*", "game"))
                 if os.path.isfile(os.path.join(os.path.dirname(p), "image.bin"))]
        if len(progs) != 1:
            raise SystemExit("s3carriers: %d games/<title>/game with an image.bin under %s" % (len(progs), where))
        return progs[0], os.path.join(os.path.dirname(progs[0]), "image.bin")
    return where, image or os.path.join(os.path.dirname(where), "image.bin")


def _takes_priority(prog, table, reg, req):
    """PAD-2016: the runtime raises a carrier's priority while a word plays (pm_sound_priority), and refuses a record
    whose priority is past 9 or whose check byte is set. Pokemon 0.88's request 50 is priority 251 (one the census's
    switches never reach): the words would ride it at 251, so such a request is no carrier."""
    size = prog.u64(reg + 16) if reg else None
    o = prog.off(table + req * size) if size else None
    if o is None or o + size > len(prog.raw):
        return True                                     # the record is filled at run time: nothing to tell
    return prog.raw[o + size - 4] <= 9 and prog.raw[o + size - 1] == 0


def candidates(prog_path, image_path, music=False):
    """``[(request, sid, record, seconds, channels)]``: the mono ones longest first, then, when they are fewer than
    :data:`WANTED`, the stereo ones the same way (the words are written in their carrier's channels). *music*: a
    mode's music carriers instead (:data:`MUSIC_S` or longer, stereo, the record theirs alone)."""
    from pinball_decryptor.plugins.stern import spike3_requests as Q
    from pinball_decryptor.plugins.stern.info import container_counts
    from pinball_decryptor.plugins.stern.spike3_sound import ImageSound
    with open(image_path, "rb") as f:
        fragments, _count = container_counts(f.read(0x100))
    with open(prog_path, "rb") as f:
        prog = Q.Program(f.read())
    lists, table, reg = Q.request_table_at(prog, fragments)
    if not lists:
        raise SystemExit("s3carriers: no request table read off %s" % prog_path)
    parts = Q.sound_parts(image_path)
    recs = {r.index: r for r in ImageSound(image_path).records}
    named = {}
    for req, sids in enumerate(lists):
        for s in set(sids):
            named[s] = named.get(s, 0) + 1
    plays = {}                                          # record: the requests that can play it
    for req, sids in enumerate(lists):
        for idx in {i for s in set(sids) for i in (parts.get(s) or ())}:
            plays.setdefault(idx, set()).add(req)
    out = []
    for req, sids in enumerate(lists):
        if req in NEVER or len(sids) != 1 or named.get(sids[0]) != 1 or not _takes_priority(prog, table, reg, req):
            continue
        idx = (parts.get(sids[0]) or [None])[0]
        r = recs.get(idx)
        if music:
            if r is not None and r.channels == 2 and r.duration_s >= MUSIC_S and plays.get(idx) == {req}:
                out.append((req, sids[0], idx, r.duration_s, r.channels))
            continue
        if r is None or r.channels not in (1, 2) or not MIN_S <= r.duration_s <= MAX_S:
            continue
        out.append((req, sids[0], idx, r.duration_s, r.channels))
    out.sort(key=lambda c: (c[4], -c[3], c[0]))
    mono = [c for c in out if c[4] == 1]
    return mono if len(mono) >= WANTED else out


def heard(logs):
    got = set()
    for path in logs:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = SOUND_LINE.search(line)
                if m:
                    got.add(int(m.group(1)))
    return got


def main(argv):
    if len(argv) >= 2 and argv[0] in ("cands", "music"):
        for c in candidates(*_paths(argv[1], argv[2] if len(argv) > 2 else None), music=argv[0] == "music"):
            print("%d\t%d\t%d\t%.3f\t%d" % c)
        return 0
    if len(argv) >= 3 and argv[0] == "pick":
        cands = [tuple(l.split("\t")) for l in open(argv[1], encoding="utf-8").read().splitlines() if l.strip()]
        played = heard(argv[2:])
        left = [c for c in cands if int(c[0]) not in played]
        print("# %d requests heard; %d of %d candidates heard: %s" % (
            len(played), len(cands) - len(left), len(cands),
            " ".join(c[0] for c in cands if int(c[0]) in played) or "-"))
        for c in left:
            print("\t".join(c))
        print("# carriers: (%s)" % ", ".join(c[0] for c in left[:WANTED]))
        return 0 if len(left) >= WANTED else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
