"""PAD-1668: a blocks mode plays a video mode (Play the video mode, When the video mode is over, how it went), a
multiball's balls worked out from it, and the desk's simulator, rules sheet and read-only words know the step."""
import json
import re
import os
import sys

import pytest

from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import blocks_sim as BS
from pinball_decryptor.plugins.stern import rules_sheet as RS
from pinball_decryptor.plugins.stern import video_mode_build as VMB

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "scripts"))
sys.path.insert(0, os.path.join(REPO, "tools", "mode_views"))
import pad1668_project as P  # noqa: E402


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    proj = str(tmp_path_factory.mktemp("p1668") / "Godzilla LE 1.16 Extract")
    os.makedirs(os.path.join(proj, "modes"))
    P.make(proj)
    BM.save(proj, P.BLOCKS, BM.load(proj, P.BLOCKS))
    return proj


def _prog(project):
    return BM.load(project, P.BLOCKS)


def test_the_program_checks_clean_and_names_the_projects_video_modes(project):
    folder = os.path.join(project, "modes", P.BLOCKS)
    assert BM.project_videos(folder) == {P.VIDEO}
    assert BM.problems(_prog(project), folder=folder) == []
    bad = _prog(project)
    bad["scripts"][2]["do"].append({"op": "video_play", "video": "no-such-mode"})
    bad["scripts"].append({"hat": {"kind": "video_done", "video": ""}, "do": []})
    bad["scripts"].append({"hat": {"kind": "mode_end"}, "do": [{"op": "set", "var": "phases",
                                                                 "value": {"k": "video_result", "video": P.VIDEO, "what": "nope"}}]})
    words = " ".join(BM.problems(bad, folder=folder))
    assert "names the video mode no-such-mode, which is not in this project" in words
    assert "has no video mode chosen" in words
    assert "reads something a video mode does not report" in words


def test_the_c_asks_waits_and_reads_its_answer(project):
    c = BM.to_c(_prog(project), P.BLOCKS)
    assert '#include "vm_link.h"' in c
    assert "PAD_VM_LINK(scoop_raid);" in c
    assert '{ "scoop-raid", &pad_vm_scoop_raid },' in c
    assert "video_play(0, (long long)((2LL)));" in c
    assert "vid_got[k] = vid_now[k] || (vid_wait[k] && VID[k].link->answered == vid_wait[k]);" in c
    assert "if ((vid_got[0]))" in c or "(vid_got[0])" in c
    assert "((long long)VID[0].link->phases_won)" in c and "((long long)VID[0].link->points)" in c
    # the multiball's balls worked out as it runs, kept to 2..6
    assert "unsigned b_ = nb_ < 2 ? 2u : nb_ > 6 ? 6u : (unsigned)nb_;" in c
    # a program with no video mode carries none of it
    plain = BM.to_c({"name": "PLAIN", "scripts": [{"hat": {"kind": "mode_start"}, "do": [{"op": "log", "text": "x"}]}]},
                    "plain")
    assert "vm_link.h" not in plain and "VID[" not in plain


def test_phase_won_and_the_link_name_match_the_build(project):
    g = BM._Gen(BM.normalize(_prog(project)), P.BLOCKS)
    assert g.videos == [P.VIDEO]
    assert BM.video_ident(P.VIDEO) == VMB.link_ident(P.VIDEO) == "scoop_raid"
    assert g.num({"k": "video_result", "video": P.VIDEO, "what": "phase_won", "phase": 2}) == \
        "((long long)((VID[0].link->won_mask >> 1) & 1u))"
    # the video mode's saved value is the blocks' shared saved variable of that name
    assert VMB.shared_key("scoop_raid_wins") == BM.saved_key("x", "scoop_raid_wins", shared=True)


def test_the_simulator_plays_it_with_the_clock_standing_still(project):
    prog = BM.normalize(_prog(project))
    vids = {P.VIDEO: {"phases": 2, "seconds": 30}}
    sim = BS.Sim(prog, vids)
    sim.new_ball()
    sim.shot("Right scoop")
    assert sim.running and P.VIDEO in sim.video_due
    sim.advance(29000)
    assert sim.balls == 1
    sim.advance(2000)
    kinds = [e[0] for e in sim.events]
    assert "video" in kinds and "video_done" in kinds
    assert sim.balls == 3                                    # 1 + both phases won
    assert sim.val({"k": "video_result", "video": P.VIDEO, "what": "phase_won", "phase": 2}) == 1


def test_the_rules_sheet_says_the_step_and_gives_the_video_mode_a_section(project):
    RS._CACHE.clear()
    modes, left = RS.project_modes(project)
    assert [(s, k) for s, k, _n, _d in modes] == [(P.VIDEO, "video"), (P.BLOCKS, "blocks")] and not left
    gen = RS.generated(modes)
    assert gen[P.BLOCKS]["start"] == "Right scoop 1 / 1 / 1"
    assert gen[P.BLOCKS]["stages"] == ["plays the video mode SCOOP RAID, then a multiball of up to 3 balls"]
    v = gen[P.VIDEO]
    assert v["name"] == "SCOOP RAID"
    assert v["stages"][0].startswith("Chase: Reach the warship (20")
    assert "1 add-a-ball when the phase Chase is won" in v["stages"][-1]
    assert "an extra ball at 2 pickups" in v["stages"][-1]


def test_read_only_words():
    import describe as D
    assert D.hat({"kind": "video_done", "video": P.VIDEO}) == "When the video mode scoop-raid is over"
    lines = D.lines([{"op": "video_play", "video": P.VIDEO},
                     {"op": "multiball", "save": 10, "balls": {"k": "op", "op": "+", "a": {"k": "num", "v": 1},
                                                              "b": {"k": "video_result", "video": P.VIDEO,
                                                                    "what": "phases_won"}}}])
    assert lines[0][2] == "Play the video mode scoop-raid"
    assert "phases won of the video mode scoop-raid" in lines[1][2]


def test_the_video_mode_build_carries_the_pays_and_the_link(project):
    VMB.refresh(project)
    folder = os.path.join(project, "modes", P.VIDEO)
    with open(os.path.join(folder, P.VIDEO + ".c"), encoding="utf-8") as f:
        src = f.read()
    assert "#define VM_IDENT scoop_raid" in src and '#include "machine/vm_pays.h"' in src
    assert "pm_saved_put" in src                              # it sets a saved value: the card keeps saved progress
    with open(os.path.join(folder, "machine", "vm_data.h"), encoding="utf-8") as f:
        data = f.read()
    assert "#define VM_NPAYS 50" in data and '"shared:scoop_raid_wins"' in data
    assert os.path.isfile(os.path.join(folder, "machine", "vm_pays.h"))


# ---- the desk: the blocks mode and the video mode in one mode.so, against the desk harness (Linux C only) ----------
SDK = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk")


@pytest.fixture(scope="module")
def desk(tmp_path_factory):
    import shutil
    import subprocess
    cc = shutil.which("gcc") or shutil.which("cc")
    if not cc or os.name == "nt" or sys.platform == "darwin":
        pytest.skip("the desk harness builds with a Linux C compiler (an ELF linker: __start_pm_modes)")
    from pinball_decryptor.core.video_mode import document as D, harness as Hs, pays as VP
    tmp = tmp_path_factory.mktemp("p1668desk")
    proj = str(tmp / "proj")
    os.makedirs(os.path.join(proj, "modes"))
    P.make(proj)
    BM.save(proj, P.BLOCKS, BM.load(proj, P.BLOCKS))
    VMB.refresh(proj)
    vf, bf = os.path.join(proj, "modes", P.VIDEO), os.path.join(proj, "modes", P.BLOCKS)
    exe = str(tmp / "desk")
    r = subprocess.run([cc, "-std=gnu17", "-O1", "-Wall", "-Wno-unused-parameter", "-Wno-unused-function", "-I", SDK,
                        "-o", exe, os.path.join(SDK, "examples", "desk_harness.c"),
                        os.path.join(vf, P.VIDEO + ".c"), os.path.join(bf, P.BLOCKS + ".c")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-3000:]
    doc = D.load(os.path.join(vf, "video_mode.json"))
    comp, _ = VMB.compile_for_machine(vf, doc)
    pack, paysf = str(tmp / "m.pack"), str(tmp / "m.pays")
    with open(pack, "wb") as f:
        f.write(comp.pack)
    with open(paysf, "wb") as f:
        f.write(VP.compile_pays(doc).blob())
    vmrun = Hs.native_runner(str(tmp / "vmrun"))
    if not vmrun:
        pytest.skip("no native engine build here")
    dump = tmp / "dump"
    dump.mkdir()
    return {"exe": exe, "pack": pack, "pays": paysf, "vmrun": vmrun, "dump": dump, "tmp": tmp}


def _desk_play(desk, bot, *more, video_modes="2", seq=None):
    import subprocess
    rec = str(desk["tmp"] / ("bot.inputs" if bot else "idle.inputs"))
    out = subprocess.run(desk["vmrun"] + [desk["pack"], "--record", rec, "--quiet", "--pays", desk["pays"], "--mult", "2"]
                         + (["--bot"] if bot else []), capture_output=True, text=True, check=True).stdout.splitlines()
    want = dict(kv.split("=") for kv in out[-1].split()[1:])
    pays = {k: int(v) for k, v in (kv.split("=") for kv in out[-2].split()[1:])}
    import shutil
    shutil.copy(rec, str(desk["dump"] / (P.VIDEO + ".inputs")))
    (desk["dump"] / (P.VIDEO + ".replay")).write_text("seed 1 level 0 offset 0\n")
    env = dict(os.environ, HARNESS_DUMP=str(desk["dump"]), HARNESS_VIDEO_MODES=video_modes)
    try:
        seq = seq or ["shot", "Right scoop", "scoop", "secs", "70"]   # PAD-1785: it settles
        log = subprocess.run([desk["exe"], "new_game", "secs", "1", "event", "ball_start", "secs", "1"] + seq
                             + [str(a) for a in more],
                             capture_output=True, text=True, timeout=300, env=env, cwd=str(desk["tmp"])).stdout
    finally:
        for n in (".replay", ".inputs"):
            p = desk["dump"] / (P.VIDEO + n)
            if p.exists():
                p.unlink()
    return log, want, pays


@pytest.mark.parametrize("bot, balls", [(True, 3), (False, 2)])
def test_desk_the_scoop_plays_it_and_the_phases_won_make_the_multiball(desk, bot, balls):
    log, want, pays = _desk_play(desk, bot)
    assert "VIDEO SCOOP: the scoop starts SCOOP RAID" in log, log[-3000:]
    assert "vm scoop-raid: asked for by a mode of ours (x2 in)" in log
    assert "runs as a layer over the mode of ours running" in log
    m = re.search(r"END steps=(\d+) hash=(\w+) outcome=(-?\d+) score=(-?\d+)", log)
    assert m and (m.group(1), m.group(2)) == (want["steps"], want["hash"]), log[-3000:]
    m = re.search(r"vm scoop-raid: paid (\d+) points \(x2 in, level 0\), (\d+) add-a-ball", log)
    assert m and int(m.group(1)) == pays["points"] and int(m.group(2)) == pays["add_a_balls"] == balls - 1
    assert "video mode scoop-raid is over: played 1, %d phase(s) won" % (balls - 1) in log
    assert "MULTIBALL %d balls, save 10 s" % balls in log
    assert pays["extra_balls"] == 1 and "EXTRA BALL (1 given)" in log      # two crates picked up
    if bot:
        assert "SAVED shared:scoop_raid_wins player 1 = 1" in log     # set on a win, the blocks' shared saved variable
    assert re.search(r"SAVED video_scoop:best player 1 = %d" % pays["points"], log)   # the best kept by the blocks


def test_desk_the_operator_turned_video_modes_off(desk):
    log, _want, _pays = _desk_play(desk, True, video_modes="0")
    assert "not started (asked for by a mode): the operator's VIDEO MODES is Off" in log
    assert "video mode scoop-raid is over: played 0, 0 phase(s) won" in log
    assert "VIDEO SCOOP: no phase won - no multiball" in log and "MULTIBALL" not in log


def test_desk_asked_with_the_ball_rolling_it_is_lit_and_the_asker_hears_at_once(desk):
    """PAD-1801: the ask came and no ball reached the scoop within 2 s: the asker hears "lit" (played 2) and ends, so
    the game plays on as normal; the ball that lands in the scoop later starts the play, which pays the player."""
    import subprocess
    env = dict(os.environ, HARNESS_DUMP=str(desk["dump"]), HARNESS_VIDEO_MODES="2")
    log = subprocess.run([desk["exe"], "new_game", "secs", "1", "event", "ball_start", "secs", "1", "shot", "Right scoop",
                          "secs", "4", "scoop", "secs", "3"], capture_output=True, text=True, timeout=300, env=env,
                         cwd=str(desk["tmp"])).stdout
    head, tail = log.split(">> scoop", 1)[0], log.split(">> scoop", 1)[-1]
    assert "vm scoop-raid: lit (asked for by a mode) for player 1, x2 in" in head, head[-3000:]
    assert "vm scoop-raid: answered the mode that asked: lit - it plays when the ball lands in the scoop" in head
    assert "video mode scoop-raid is over: played 2" in head
    assert "vm scoop-raid: begins" not in head and "SCREENGAME" not in head
    assert "vm scoop-raid: begins (lit, the ball in the scoop)" in tail, tail[-3000:]


def test_desk_a_play_lit_by_an_ask_pays_no_multiball_of_its_own(desk):
    """PAD-1831 (David's Godzilla: the play MYSTERY VIDEO asked for ended with the scoop kicking the ball out AND a
    second ball launched): answered "lit" while the ball rolled, the asker is gone by the time the ball lands in the
    scoop; the play's add-a-balls were the asker's to pay, so the play must not make them a multiball of its own."""
    log, _want, pays = _desk_play(desk, True, seq=["shot", "Right scoop", "secs", "4", "scoop", "secs", "70"])
    head, tail = log.split(">> scoop", 1)[0], log.split(">> scoop", 1)[-1]
    assert "answered the mode that asked: lit" in head, head[-3000:]
    assert "vm scoop-raid: begins (lit, the ball in the scoop)" in tail, tail[-3000:]
    assert "played on its own" not in tail and "MULTIBALL" not in tail, tail[-3000:]
    if pays.get("add_a_balls"):
        assert "were for the mode that asked for it" in tail and "no multiball of its own" in tail, tail[-3000:]


def test_desk_a_mode_finishing_plays_it_and_still_hears_how_it_went(desk, tmp_path):
    """The record's 'from another mode finishing': When the mode ends plays the video mode, which then runs as the base
    (nothing of ours is running), and the finished mode's When the video mode is over still runs."""
    import shutil
    import subprocess
    proj = str(tmp_path / "proj")
    os.makedirs(os.path.join(proj, "modes"))
    P.make(proj)
    prog = BM.load(proj, P.BLOCKS)
    n = lambda v: {"k": "num", "v": v}                                         # noqa: E731
    prog["scripts"] = [
        {"hat": {"kind": "shot", "shot": "Right scoop", "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "mode_start"}, "do": [{"op": "end_mode"}]},
        {"hat": {"kind": "mode_end"}, "do": [{"op": "log", "text": "FINISHED: the video mode next"},
                                             {"op": "video_play", "video": P.VIDEO, "multiplier": n(1)}]},
        {"hat": {"kind": "video_done", "video": P.VIDEO}, "do": [
            {"op": "if", "cond": {"k": "cmp", "op": "=", "a": {"k": "video_result", "video": P.VIDEO, "what": "phase_won",
                                                                "phase": 2}, "b": n(1)},
             "then": [{"op": "log", "text": "HEARD: the charge was won"}],
             "else": [{"op": "log", "text": "HEARD: the charge was lost"}]}]}]
    BM.save(proj, P.BLOCKS, prog)
    VMB.refresh(proj)
    exe = str(tmp_path / "desk2")
    cc = shutil.which("gcc") or shutil.which("cc")
    r = subprocess.run([cc, "-std=gnu17", "-O1", "-w", "-I", SDK, "-o", exe, os.path.join(SDK, "examples", "desk_harness.c"),
                        os.path.join(proj, "modes", P.VIDEO, P.VIDEO + ".c"),
                        os.path.join(proj, "modes", P.BLOCKS, P.BLOCKS + ".c")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    log = subprocess.run([exe, "new_game", "secs", "1", "shot", "Right scoop", "scoop", "secs", "70"], capture_output=True,
                         text=True, timeout=300, env=dict(os.environ, HARNESS_DUMP=str(desk["dump"])),
                         cwd=str(tmp_path)).stdout
    assert "FINISHED: the video mode next" in log
    assert "runs as the mode of ours" in log and "runs as a layer" not in log
    assert re.search(r"END steps=\d+ hash=\w+ outcome=0", log)        # nothing pressed: the charge is lost
    assert "HEARD: the charge was lost" in log
