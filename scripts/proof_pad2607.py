"""PAD-2607 rig proof, the Windows half: modes made from a sentence, played on Stern Spike 2.

    python scripts/proof_pad2607.py stage <out dir> <card folder> [name ...]   sentence -> mode -> the app's Try it build
    python scripts/proof_pad2607.py stage <out dir> <Spike 3 card folder> s3   the Spike 3 one (proof_pad2607_s3.sh)
    python scripts/proof_pad2607.py score <out dir>                            the runs' logs against the simulator

``stage`` runs the real model (PAD_PAYLOAD_DIR says where it is) and keeps its answers in <out>/answers, so a second run is
quick. proof_pad2607.sh is the rigbatch job between the two; <out>/list.txt is its list. ``score`` plays every shot the
game logged, at the time it logged it, through the blocks simulator: the machine's total has to be the simulator's."""
import hashlib
import json
import os
import re
import shutil
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

GZ = ("godzilla_pro_1_17", "godzilla_pro-1.17", "godzilla_pro-1_17_0_spike2.Release.8G.sdcard.raw")
JAWS = ("jaws_pro_1_02", "jaws_pro-1.02", "jaws_pro-1_02_0.Release.16G.sdcard.raw")
IM = ("iron_maiden_pro_1_18", "iron_maiden_pro-1.18", "iron_maiden_pro-1_18_0.Release.8G.sdcard.raw")
FLIP = "@Left Flipper Button"           # pressed in most runs: "every shot" must not pay for it
#: name, game, the sentence, what is shot once it runs ("~N" waits N game seconds, "@NAME" is a switch of the game)
ROWS = [
    ("hurry", GZ, "a 30 second hurry-up on the left ramp worth 5 million", [FLIP, "Right ramp", "~6", "Left ramp"]),
    ("combo", GZ, "shoot the left ramp then the right ramp to win 10 million, 40 seconds",
     ["Right ramp", "Left ramp", "Building", "Right ramp"]),
    ("spinner", GZ, "a mode where each spinner hit is worth 100k more than the last, for 25 seconds",
     ["Left spinner", "Right spinner", FLIP, "Left spinner", "Top spinner"]),
    ("frenzy", GZ, "30 seconds of frenzy, say FRENZY on the screen and shake the machine on every shot worth 250 thousand",
     [FLIP, "Left ramp", "Building", "Maser target", FLIP]),
    ("ending", GZ, "when it ends pay 1 million, any shot 100,000, lasts 15 seconds", ["Left ramp", "Building", FLIP]),
    ("multiball", JAWS, "hit the spinner 5 times to start a 3 ball multiball, every ramp is worth 750k",
     ["Left ramp", "Right ramp", "Spinner", FLIP]),
    ("three", JAWS, "make all three ramps once to win 8 million", ["Left ramp", "Left ramp", "Right ramp", "Center ramp"]),
    ("addtime", JAWS, "any shot scores 200k for 40 seconds and the right ramp adds 10 seconds",
     ["Right ramp", FLIP, "Spinner", "Left ramp"]),
    ("orbits", IM, "One minute mode. Both orbits score 1.5 million. Start it with 3 hits on the left ramp.",
     ["Left orbit opto", "Right orbit enter", "Right ramp opto", FLIP]),
    ("triple", IM, "right ramp for 3 million, triple in the final 10 seconds",
     ["Right ramp opto", "Left ramp opto", "~21", "Right ramp opto"]),
    ("third", IM, "a 20 second mode, the 3rd hit on the left ramp gives 9 million and wins it",
     ["Left ramp opto", FLIP, "Left ramp opto", "Left ramp opto"]),
]


#: the Spike 3 one: what is pressed is the game's own switch names, the start's three first
S3 = ("s3", ("pokemon_pro_0_88_spike3", "", "pokemon_pro-0_88_0_spike3.Release.64G.sdcard-secure.raw"),
      "Both orbits score 2 million for 30 seconds. Start it with 2 hits on the spinner. Finish with 5 million at the end.",
      ["SPINNER OPTO", "SPINNER OPTO", "LEFT ORBIT", "SPINNER OPTO", "RIGHT ORBIT", "LEFT FLIPPER BUTTON"])


def _project(d, card):
    os.makedirs(d)
    with open(os.path.join(d, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    open(os.path.join(d, ".checksums.md5"), "w").close()                # an extract with nothing changed
    return d


def stage(out, cards, only=()):
    from pinball_decryptor.core import mode_writer as M
    from pinball_decryptor.plugins.stern import block_modes as BM, mode_from_words as F
    from pinball_decryptor.plugins.stern import mode_project as MP, mode_runtime as MR, mode_tryit as MT, mode_write as MW
    out = os.path.abspath(out)
    answers = os.path.join(out, "answers")
    os.makedirs(answers, exist_ok=True)

    def run(static, asked, on_text, cancel):
        at = os.path.join(answers, hashlib.sha1((static + asked).encode()).hexdigest())
        if not os.path.exists(at):
            said = M._run(static, asked, on_text, cancel)
            with open(at, "w", encoding="utf-8") as f:
                f.write(said)
        with open(at, encoding="utf-8") as f:
            return f.read()

    if only == ["s3"]:
        from proof_pad2517_stern import spike3_try
        name, (prof, _key, image), text, press = S3
        d, card = os.path.join(out, name), os.path.join(cards, image)
        shutil.rmtree(d, ignore_errors=True)
        proj = _project(os.path.join(d, "project"), card)
        p = MP.project_profile(proj, probe=True)[1]
        assert p.key == prof, p.key
        r = M.write(text, MP.playfield_shots(p), F.start_shot(p), F.can(p), run=run)
        assert not r.missing, r.missing
        program = F.build(r.plan, p)
        BM.new_blocks_mode(proj, r.plan["name"], program=program)
        env, files = spike3_try(proj, card, os.path.join(d, "try"))
        with open(os.path.join(files, "gamecheck.on"), "w") as f:
            f.write("PAD-2607\n")
        with open(os.path.join(d, "plays.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"text": text, "press": press, "program": program, "shots": [[n, m] for n, m in p.shots]}, f, indent=1)
        with open(os.path.join(d, "run.env"), "w", encoding="utf-8", newline="\n") as f:
            f.writelines("export %s='%s'\n" % tuple(e.split("=", 1)) for e in env)
        print("STAGED", r.plan, sorted(os.listdir(files)))
        return
    lines = []
    for name, (prof, key, image), text, plays in ROWS:
        d, card = os.path.join(out, name), os.path.join(cards, image)
        lines.append("%s|%s|P7_DIR=%s" % (key, MT._wsl_path(card), MT._wsl_path(d)))
        if only and name not in only:
            continue
        shutil.rmtree(d, ignore_errors=True)
        proj = _project(os.path.join(d, "project"), card)
        p = MP.project_profile(proj, probe=True)[1]
        assert p.key == prof, p.key
        r = M.write(text, MP.playfield_shots(p), F.start_shot(p), F.can(p), run=run)
        assert not r.missing, (name, r.missing)
        program = F.build(r.plan, p)
        slug, _c = BM.new_blocks_mode(proj, r.plan["name"], program=program)
        if MT.code_modes_with_assets(proj):                              # its screen is built with it, as the app does
            ts = MT.build_set(proj, card, base=d, log=lambda m: None, sound_ok=False)
            stage_dir, envs = ts.stage_dir, MT.run_env(ts) + ["P7_WORDS=1"]
            if not getattr(ts, "code_object", False):
                MW.compile_code_object([c for _s, c in MT.code_mode_sources(proj)],
                                       os.path.join(stage_dir, MT.OBJECT_NAME))
        else:                                                            # webui/modes_tryit.py _tryit_prepare_code_only
            stage_dir, envs = os.path.join(d, "stage"), ["PAD_MODE_SO=" + MT.GUEST_OBJECT]
            os.makedirs(stage_dir)
            game_dir, version, _part = MT.card_title(card)
            shutil.copyfile(MR.port_file(game_dir, version), os.path.join(stage_dir, MT.PORT_NAME))
            MW.compile_code_object([c for _s, c in MT.code_mode_sources(proj)],
                                   os.path.join(stage_dir, MT.OBJECT_NAME))
        start = r.plan["start"]
        with open(os.path.join(d, "plays.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"text": text, "start": [start["shots"][0]] * start["hits"], "plays": plays, "slug": slug,
                       "program": program, "shots": [[n, m] for n, m in p.shots]}, f, indent=1)
        with open(os.path.join(stage_dir, "gamecheck.on"), "w") as f:
            f.write("PAD-2607\n")
        with open(os.path.join(d, "run.env"), "w", encoding="utf-8", newline="\n") as f:
            for e in envs + ["STAGE=" + MT._wsl_path(stage_dir)]:
                k, v = e.split("=", 1)
                f.write("export %s='%s'\n" % (k, v))
        print("%-10s %s | %s x%d | %s" % (name, p.key, start["shots"][0], start["hits"], r.plan["name"]), flush=True)
    with open(os.path.join(out, "list.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print("STAGED")


def _lines(path):
    """``[(ms, text)]``. The object logs a shot after the modes have had it, so a start or an end a shot made is a line
    above that shot: the two are put the right way round."""
    out = []
    for line in open(path, encoding="utf-8", errors="replace"):
        m = re.match(r"\s*(\d+) (\[.*)", line)
        if not m or not re.search(r"check shot|\] START|\] END", m[2]):
            continue
        row = (int(m[1]), m[2])
        if "check shot" in row[1] and out and "check shot" not in out[-1][1] and row[0] - out[-1][0] < 40:
            out.insert(len(out) - 1, row)
        else:
            out.append(row)
    return out


def replay(log, play, late=0):
    """``(the game's total, the simulator's, the shots it saw, how it ended)`` of the first run in *log*."""
    from pinball_decryptor.plugins.stern.blocks_sim import Sim
    sim, at, seen, said = Sim(play["program"]), None, [], None
    for ms, text in _lines(log):
        m = re.search(r"check shot 0x([0-9a-f]+)", text)
        if "] START" in text and at is None:
            sim.start()
            at = ms - late
        elif at is not None and m:
            mask = int(m[1], 16)
            sim.advance(max(0, ms - at))
            at = max(at, ms)
            for n in [n for n, b in play["shots"] if b & mask]:
                seen.append(n)
                sim.shot(n)
        elif "] END" in text and at is not None:
            sim.advance(max(0, ms - at))
            said = re.search(r"END \((.*?)\): \d+ scores?, total (\d+)", text)
            break
    if said is None:
        return None, sim.points, seen, "never ended"
    if sim.running:
        sim.end("time up" if "time" in said[1] else said[1])
    return int(said[2]), sim.points, seen, said[1]


def score(out):
    bad = 0
    for name, _game, text, _plays in ROWS + ([S3] if os.path.exists(os.path.join(out, "s3", "mode.log")) else []):
        d = os.path.join(out, name)
        log = os.path.join(d, "mode.log")
        if not os.path.exists(log):
            print("%-10s NO LOG" % name)
            bad += 1
            continue
        with open(os.path.join(d, "plays.json"), encoding="utf-8") as f:
            play = json.load(f)
        tries = [replay(log, play, late) for late in (0, -900, 900)]    # a falling award may be read a second apart
        got = next((t for t in tries if t[0] == t[1]), tries[0])
        ok = got[0] is not None and got[0] == got[1] and got[0] > 0
        bad += not ok
        print("%-10s %s game %s, simulator %s, ended: %s, shots %s\n           %s" % (
            name, "OK  " if ok else "FAIL", got[0], got[1], got[3], got[2], text))
    print("SCORED", "all right" if not bad else "%d wrong" % bad)
    return bad


if __name__ == "__main__":
    if sys.argv[1] == "stage":
        stage(sys.argv[2], sys.argv[3], sys.argv[4:])
    else:
        sys.exit(1 if score(sys.argv[2]) else 0)
