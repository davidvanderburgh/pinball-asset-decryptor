"""PAD-1668: a blocks mode plays a video mode (Play the video mode, When the video mode is over, how it went), a
multiball's balls worked out from it, and the desk's simulator, rules sheet and read-only words know the step."""
import json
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
    assert "#define VM_NPAYS 40" in data and '"shared:scoop_raid_wins"' in data
    assert os.path.isfile(os.path.join(folder, "machine", "vm_pays.h"))
