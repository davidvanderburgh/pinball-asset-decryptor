"""songshow.py - an expression light show for each song the owner added (PAD-2637): the sets the rig proofs play, and
their check. songshowproof.sh (Spike 3) and ../../spike2_emu/modes/newbuild/songshowjob.sh (Spike 2) run it.

    songshow.py stage3 <store card> <out> <turn|mode1|mode2|mode3> <rel>      Spike 3: the Try it set. Prints FILES=
    songshow.py stage2 <card> <set dir> <turn|mode1|mode2|mode3> <bank>       Spike 2: the override set, one song of
                                                       image.bin and one of sound bank <bank>. <set dir>.env has REQS
    songshow.py check <mode.log> <marks> <turn|mode1|mode2|mode3>             each fire's show against its file

Every song has a show of its own ("own"). "turn": file 2 has a show ("second"), file 3 has none, so it plays "own".
"modeN" (music mode N forced): mode 2's file has a show ("two"), and so has mode 2's own file 2 in turn ("two b"); mode 3
has "three"; mode 1 is the song itself.
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
for _p in (HERE, os.path.dirname(HERE), os.path.join(REPO, "tools", "spike2_emu", "modes", "newbuild"), REPO):
    if _p not in sys.path:
        sys.path.insert(0, _p)

SECS = 8.0
SHOW = re.compile(r'expression lights: show "([^"]*)" \(')
TURN = re.compile(r"sounds in turn: .*?file (\d+) of (\d+)")


def project(proj, image, version, rels, phase):
    """A project whose songs *rels* are as extracted, each with added files, and a show for all but one of them."""
    import edmus
    from pinball_decryptor.core import staged_changes as SC
    from pinball_decryptor.plugins.stern import cab_shows as CS
    from pinball_decryptor.plugins.stern import sound_modes as SMo
    shutil.rmtree(proj, ignore_errors=True)
    os.makedirs(os.path.join(proj, "audio"))
    sums, shows = [], []
    snd = {"names": ["Standard", "New Vegas", "Fallout 4"], "slots": {}, "turns": {}, "mode_turns": {}}

    def tone(name, hz):
        path = os.path.join(proj, name + ".wav")
        edmus.wav(path, hz, SECS, 2)
        return path

    def show(name, slot, colour, ver=None, path=None):
        step = CS.step("solid", 60000, colour)
        s = {"name": name, "slot": slot, "loop": True, "blades": [step], "speakers": [dict(step)]}
        if ver:
            s.update(ver=ver, file=os.path.basename(path))
        shows.append(CS.norm_show(s))
    for n, rel in enumerate(rels):
        path = os.path.join(proj, *rel.split("/"))
        edmus.wav(path, 0, SECS, 2)
        with open(path, "rb") as f:
            sums.append("%s\t%s\n" % (rel, hashlib.md5(f.read()).hexdigest()))
        slot = SMo.slot_key(rel)
        show("own", slot, "#ff0000")
        a, b, c = tone("a%d" % n, 700 + n), tone("b%d" % n, 900 + n), tone("c%d" % n, 1100 + n)
        if phase == "turn":
            snd["turns"][rel] = [a, b]
            show("second", slot, "#00ff00", "t2", a)
        else:
            snd["slots"][rel] = {"2": a, "3": b}
            snd["mode_turns"][rel] = {"2": [c]}
            show("two", slot, "#00ff00", "2", a)
            show("two b", slot, "#0000ff", "m2t2", c)
            show("three", slot, "#ffff00", "3", b)
    with open(os.path.join(proj, ".checksums.md5"), "w", newline="\n") as f:
        f.writelines(sums)
    st = os.stat(image) if os.path.exists(image) else None
    with open(os.path.join(proj, ".extract_source.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"input_path": image, "input_name": os.path.basename(image), "size": st.st_size if st else 1,
                   "mtime": int(st.st_mtime) if st else 1, "card_version": version}, f)
    extra = {} if phase == "turn" else {"service_menu": {"on": ["music_mode"]}}
    SC.save(proj, dict({"sound_modes": snd, CS.STAGED_KEY: {"shows": shows}}, **extra))


def force(cfg, phase):
    """The proof's music mode, whatever the setting says."""
    if phase.startswith("mode"):
        with open(cfg, "a", encoding="utf-8", newline="\n") as f:
            f.write("force\t%s\n" % phase[4:])


def stage3(card, out, phase, rel):
    import edmus
    from pinball_decryptor.plugins.stern import mode_project as MP
    from pinball_decryptor.plugins.stern import spike3_modes as S3M
    from pinball_decryptor.plugins.stern.spike3_music import PROGRAM_NAME
    edmus._offer_unproven()
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    proj, work = os.path.join(out, "proj"), os.path.join(out, "work")
    reader, image, close = edmus._store_reader(card)
    try:
        project(proj, image, MP.card_from_name(image)[1], [rel], phase)
        plan = S3M.plan(proj, reader, work, log=lambda m, *_a, **_k: print("[stage] %s" % m, file=sys.stderr),
                        real_card=False, sound_ok=(True, ""))
        dst = os.path.join(work, "files")
        S3M.stage_try_it_sounds(reader, plan, dst)
        S3M.stage_try_it_scenes(plan, dst)
    finally:
        close()
    for name, src, _mode in plan.files():
        if name not in ("mode.so", PROGRAM_NAME):
            shutil.copyfile(src, os.path.join(dst, name))
    force(os.path.join(dst, "sounds.cfg"), phase)
    print("FILES=%s" % shlex.quote(dst))
    print(open(os.path.join(dst, "cabshow.cfg"), encoding="utf-8").read(), file=sys.stderr)
    return 0


def stage2(card, setdir, phase, bank):
    import bankset
    import soundset
    from pinball_decryptor.plugins.stern import engine as E
    log = lambda m, *_a, **_k: print(str(m), flush=True)        # noqa: E731
    setdir, work = os.path.abspath(setdir), os.path.abspath(setdir) + "-work"
    modes = setdir + E.OVERRIDE_MODES_SUFFIX
    for d in (work, setdir, modes):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(work)
    breq, rec, _sid = bankset.pick(card, work, int(bank), log)
    req, idx = soundset.candidates(card, work, log)[0][:2]
    rels = ["audio/idx%04d.wav" % idx, "audio/music_cat%02d_%04d.wav" % (int(bank), rec)]
    name = os.path.basename(card)
    project(setdir + "-project", card, ".".join(name.split("-", 1)[1].split(".")[0].split("_spike")[0].split("_")[:3]),
            rels, phase)
    E.write_overrides(card, setdir + "-project", setdir, log=log, progress=lambda *a, **k: None)
    force(os.path.join(modes, "sounds.cfg"), phase)
    print(open(os.path.join(modes, "cabshow.cfg"), encoding="utf-8").read())
    with open(setdir + ".env", "w", newline="\n") as f:
        f.write("REQS='%d %d'\nPHASE=%s\n" % (req, breq, phase))
    print("SONGSHOW SET OK request %d %s, request %d %s" % (req, rels[0], breq, rels[1]))
    return 0


def check(log, marks, phase):
    lines = open(log, encoding="utf-8", errors="replace").read().splitlines()
    fires = [ln.split() for ln in open(marks) if ln.strip()]              # <request> <first line> <last line>
    ok, seen = bool(fires), {}
    for req, a, b in fires:
        part = lines[int(a):int(b)]
        shows = SHOW.findall("\n".join(part))
        files = [int(k) for k, _n in TURN.findall("\n".join(part))]
        k = files[-1] if files else 1
        want = ({1: "own", 2: "second", 3: "own"} if phase == "turn" else
                {1: "two", 2: "two b"} if phase == "mode2" else {k: "own" if phase == "mode1" else "three"}).get(k)
        good = shows[-1:] == [want] and len(shows) == 1
        ok = ok and good
        seen.setdefault(req, set()).add((k, want))
        print("%s request %s: file %s played, show(s) %s, wanted %s" % ("ok  " if good else "FAIL", req, k, shows, want))
    need = {"turn": 3, "mode2": 2}.get(phase, 1)
    for req, got in seen.items():
        if len(got) < need:
            ok = False
            print("FAIL request %s: only %d of its %d files were heard" % (req, len(got), need))
    print("SONGSHOW %s %s" % ("PASS" if ok else "FAIL", phase))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit({"stage3": stage3, "stage2": stage2, "check": check}[sys.argv[1]](*sys.argv[2:]))
