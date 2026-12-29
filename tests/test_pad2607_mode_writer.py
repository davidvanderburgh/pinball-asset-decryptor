"""PAD-2607: a Blocks mode from a sentence. The model's answers are typed in here, so nothing is downloaded or run."""
import json
import os

import pytest

from pinball_decryptor.core import mode_words as W
from pinball_decryptor.core import mode_writer as M
from pinball_decryptor.core import payloads
from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import mode_from_words as F
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern.blocks_sim import Sim

PRO = MP.profile("godzilla_pro_1_17")


def make(text, *answers, p=PRO, taken=()):
    """``(program, missing, notes)`` of *text* when the model answers *answers*, one a pass."""
    left = list(answers)
    return F.write(text, p, taken, run=lambda *_a: left.pop(0) if len(left) > 1 else left[0])


def good(text, *answers, **kw):
    program, missing, notes = make(text, *answers, **kw)
    assert missing == [] and program, missing
    return Sim(program), notes


def missing(text, *answers, **kw):
    program, why, _notes = make(text, *answers, **kw)
    assert program is None and why
    return " ".join(why)


# ---- plain descriptions, played ------------------------------------------------------------------------------------
def test_a_hurry_up_counts_down_and_is_collected_once():
    sim, notes = good("a 30 second hurry-up on the left ramp worth 5 million",
                      "NAME HURRY-UP\nTIME 30\nSTART Left ramp x1\nON Left ramp: score 5000000 falling, end mode")
    assert "one hit on the Left ramp" in notes[0]
    sim.shot("Left ramp")
    assert sim.running and sim.points == 0
    sim.advance(15000)
    sim.shot("Left ramp")
    assert 2_300_000 <= sim.points <= 2_600_000 and sim.points % 10 == 0 and not sim.running


def test_every_shot_scores_and_one_adds_time():
    sim, _ = good("45 seconds, every shot scores 500,000 and the right ramp adds 5 seconds",
                  "TIME 45\nSTART Right ramp x1\nON every shot: score 500000\nON Right ramp: add 5 seconds")
    sim.shot("Right ramp")
    sim.shot("Building")
    sim.shot("Right ramp")
    assert sim.points == 1_000_000
    sim.advance(47000)
    assert sim.running
    sim.advance(5000)
    assert not sim.running


def test_a_multiball_after_three_hits():
    sim, _ = good("two-ball multiball when I hit the building 3 times, jackpots on the ramps for 2 million",
                  "NAME BUILDING\nTIME 0\nSTART Building x3\nON multiball 2\nON every ramp: score 2000000")
    sim.shot("Building")
    sim.shot("Building")
    assert not sim.running
    sim.shot("Building")
    assert sim.running
    sim.shot("Left ramp")
    sim.shot("Right ramp")
    assert sim.points == 4_000_000


def test_two_shots_in_order():
    sim, _ = good("shoot the left ramp then the right ramp to win 10 million, 40 seconds",
                  "TIME 40\nSTART Left ramp x1\nON in order Left ramp > Right ramp: score 10000000, end mode")
    sim.shot("Left ramp")
    sim.shot("Right ramp")
    assert sim.points == 0 and sim.running
    sim.shot("Left ramp")
    sim.shot("Right ramp")
    assert sim.points == 10_000_000 and not sim.running


def test_the_starting_shot_put_first_in_an_order_is_left_out():
    sim, _ = good("the building starts it. 40 seconds: make the left ramp, then the right ramp, for 10 million",
                  "TIME 40\nSTART Building x1\nON in order Building > Left ramp > Right ramp: score 10000000, end mode")
    for shot in ("Building", "Left ramp", "Right ramp"):
        sim.shot(shot)
    assert sim.points == 10_000_000 and not sim.running


@pytest.mark.parametrize("line", ["Right ramp #3", "third Right ramp", "the third hit on the Right ramp"])
def test_the_third_hit_ends_it(line):
    sim, _ = good("25 seconds, the left ramp scores 1 million, the third right ramp ends it with 3 million",
                  "TIME 25\nSTART Left ramp x1\nON Left ramp: score 1000000\nON %s: score 3000000, end mode" % line)
    for shot in ("Left ramp", "Left ramp", "Right ramp", "Right ramp"):
        sim.shot(shot)
    assert sim.points == 1_000_000 and sim.running
    sim.shot("Right ramp")
    assert sim.points == 4_000_000 and not sim.running


@pytest.mark.parametrize("until", ["the ball ends", "the ball is over", "the ball drains"])
def test_until_the_ball_ends_is_no_clock(until):
    sim, _ = good("hit the building to start, every shot scores 100,000 until " + until,
                  "TIME 0\nSTART Building x1\nON every shot: score 100000\nCANNOT ball ends")
    sim.shot("Building")
    sim.shot("Left ramp")
    sim.shot("Right ramp")
    assert sim.running and sim.points == 200_000


def test_a_shot_twice_in_an_order_is_not_taken_twice_by_one_hit():
    plan = {"name": "X", "seconds": 30, "start": {"shots": ["Building"], "hits": 1}, "color": W.COLOR, "rules": [
        {"when": {"on": "order", "shots": ["Left ramp", "Left ramp", "Right ramp"]},
         "do": [{"do": "score", "points": 1000}]}]}
    sim = Sim(F.build(plan, PRO))
    for shot in ("Building", "Left ramp", "Right ramp"):
        sim.shot(shot)
    assert sim.points == 0
    sim.shot("Left ramp")
    sim.shot("Right ramp")
    assert sim.points == 1000


def test_worth_more_each_time():
    sim, _ = good("a mode where each spinner hit is worth 100k more than the last, for 25 seconds",
                  "TIME 25\nSTART Left spinner x1\nON every spinner: score 100000 growing by 100000\nCANNOT any other shot")
    for shot in ("Left spinner", "Left spinner", "Top spinner", "Right spinner"):
        sim.shot(shot)
    assert sim.points == 600_000


def test_all_the_major_shots_once():
    text = "no time limit, make all the major shots once to finish and get 20 million"
    program, why, notes = make(text, "TIME 0\nSTART Left ramp x1\nON all of every shot: score 20000000, end mode")
    assert not why and program["seconds"] == 0 and any(n.startswith("Every shot means") for n in notes)
    sim, shots = Sim(program), W.Shots(MP.playfield_shots(PRO)).aimed()
    sim.shot(program["scripts"][0]["hat"]["shot"])
    for shot in shots[:-1]:
        sim.shot(shot)
        sim.shot(shot)
    assert sim.running and sim.points == 0
    sim.shot(shots[-1])
    assert sim.points == 20_000_000 and not sim.running
    # "every shot scores" is a slip with one right answer
    again, why, _n = make(text, "TIME 0\nSTART Left ramp x1\nON any shot: score 20000000, end mode")
    assert not why and again["scripts"] == program["scripts"]


def test_double_at_the_end_with_words():
    program, why, _ = make("right ramp worth 3 million, with 10 seconds left it becomes double and shows HURRY",
                  'TIME 30\nSTART Right ramp x1\nON Right ramp: score 3000000\n'
                  'ON Right ramp after 10 seconds left: score 6000000, say "HURRY"')
    assert not why
    left = [sc for sc in program["scripts"] if sc["hat"]["kind"] == "seconds_left"]
    assert left[0]["hat"]["seconds"] == 10 and left[0]["do"][0]["text"] == "HURRY"
    sim = Sim(program)
    sim.shot("Right ramp")
    sim.shot("Right ramp")
    assert sim.points == 3_000_000
    sim.advance(21000)
    sim.shot("Right ramp")
    assert sim.points == 9_000_000


def test_the_fourth_one_pays_and_ends_it():
    sim, _ = good("hit the left ramp 4 times in 60 seconds, the fourth one pays 15 million and ends the mode",
                  "TIME 60\nSTART Left ramp x4\nON Left ramp #4: score 15000000, end mode")
    for _i in range(4):
        sim.shot("Left ramp")
    assert sim.points == 0 and sim.running
    sim.shot("Left ramp")
    assert sim.points == 15_000_000 and not sim.running


def test_all_three_of_them_and_each_hit():
    p = MP.profile("jaws_pro_1_02")
    program, why, _ = make("make all three ramps once to win 8 million",
                           "TIME 0\nSTART Left ramp x1\nON all of every ramp: score 8000000, end mode", p=p)
    assert not why and len(program["scripts"]) == 5
    assert "This game has 3 ramps" in missing("make all four ramps once to win 8 million",
                                              "TIME 0\nSTART Left ramp x1\nON all of every ramp: score 8000000", p=p)
    sim, _ = good("the spinner starts at 50k and goes up by 50k each hit, 30 seconds",
                  "TIME 30\nSTART Spinner x1\nON every spinner: score 50000 growing by 50000", p=p)
    for _i in range(4):
        sim.shot("Spinner")
    assert sim.points == 300_000


def test_triple_in_the_final_seconds():
    program, why, _ = make("right ramp for 3 million, triple in the final 10 seconds",
                           "TIME 30\nSTART Right ramp x1\n"
                           "ON Right ramp after 10 seconds left: score 3000000 growing by 3000000")
    assert not why
    rules = [b for s in program["scripts"] if s["hat"]["kind"] == "shot" for b in s["do"]]
    scored = [b["then"][0]["points"]["v"] for b in rules if b["op"] == "if"]
    assert scored == [3_000_000, 9_000_000]


def test_two_rules_on_one_line():
    program, why, _ = make("2 ball multiball started by the right ramp, all shots 150,000, until the ball drains",
                           "TIME 0\nSTART Right ramp x1\nON multiball 2: every shot: score 150000\nCANNOT ball drains")
    assert not why and '"multiball"' in json.dumps(program) and "150000" in json.dumps(program)


def test_the_simulator_pays_as_the_machine_does():
    """Measured in the emulator: a flipper button is no shot, and what a mode pays at its end is in its total."""
    program, why, _ = make("when it ends pay 1 million, any shot 100,000, lasts 15 seconds",
                           "TIME 15\nSTART any shot x1\nON any shot: score 100000\nON end mode: score 1000000")
    assert not why
    sim = Sim(program)
    sim.start()
    sim.shot("Left flipper button")
    assert sim.points == 0
    sim.shot("Left ramp")
    sim.advance(16000)
    assert not sim.running and sim.points == 1_100_000


def test_points_when_it_ends():
    program, why, _ = make("when it ends pay 1 million, any shot 100,000, lasts 15 seconds",
                           "TIME 15\nSTART any shot x1\nON any shot: score 100000\nON end mode: score 1000000")
    assert not why and program["scripts"][-1]["hat"]["kind"] == "mode_end"
    assert program["scripts"][-1]["do"][0]["points"]["v"] == 1_000_000


def test_words_and_a_shake():
    program, why, _ = make("30 seconds of frenzy, say FRENZY on the screen and shake the machine on every shot worth 250 thousand",
                           'TIME 30\nSTART Building x1\nON start: say "FRENZY"\nON any shot: score 250000, shake')
    assert not why and program["screen"]
    sim = Sim(program)
    sim.start()
    sim.shot("Left ramp")
    assert sim.points == 250_000


# ---- what it can not do ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,answer,says", [
    ("play my Spotify playlist when I hit the left ramp",
     'TIME 30\nSTART Left ramp x1\nON start: say "SPOTIFY PLAYLIST"', "Spotify playlist"),
    ("30 second mode where the upside down ramp scores 5 million",
     "TIME 30\nSTART Left ramp x1\nON Left ramp: score 5000000", "upside down"),
    ("left ramp scores 5 million and the lights in my living room go red",
     "TIME 30\nSTART Left ramp x1\nON Left ramp: score 5000000", "living room"),
    ("left ramp worth 2 million unless the ball came from the building",
     "TIME 30\nSTART Left ramp x1\nON Left ramp: score 2000000", "unless"),
    ("a hurry-up on the center spinner from 8 million for 20 seconds",
     "TIME 20\nSTART Center spinner x1\nON Center spinner: score 8000000 falling", 'no "center spinner"'),
    ("every 5 seconds a different shot lights up for 1 million",
     "TIME 30\nSTART Left ramp x1\nON any shot: score 1000000", "every 5 seconds"),
    ("if I'm winning give me 10 million", "TIME 30\nSTART Building x1\nON any shot: score 10000000", "if I'm winning"),
    ("left ramp scores 1 million but only if the right ramp was hit first",
     "TIME 30\nSTART Left ramp x1\nON Left ramp: score 1000000", "only if the right ramp"),
    ("hit the castle for 5 million", "TIME 30\nSTART Building x1\nON Building: score 5000000", "castle"),
    ("the left ramp scores", "TIME 30\nSTART Left ramp x1\nON Left ramp: score 1000000", "how many points"),
    ("the ramp is worth 1 million", "TIME 30\nSTART Left ramp x1\nON Left ramp: score 1000000", "Left ramp or Right ramp"),
])
def test_what_it_can_not_do_is_said_and_nothing_is_made(text, answer, says):
    assert says in missing(text, answer)


@pytest.mark.parametrize("text,answer", [
    ("a 30 second hurry-up on the left ramp worth 5 million",
     "TIME 30\nSTART Left ramp x1\nON Left ramp: score 500000 falling, end mode"),
    ("a 30 second hurry-up on the left ramp worth 5 million",
     "TIME 30\nSTART Left ramp x1\nON Right ramp: score 5000000 falling, end mode"),
    ("a 30 second hurry-up on the left ramp worth 5 million",
     "TIME 30\nSTART Left ramp x1\nON Left ramp: score 5000000"),
    ("left ramp is 1 million and right ramp is 3 million",
     "TIME 30\nSTART Left ramp x1\nON Left ramp: score 3000000\nON Right ramp: score 1000000"),
    ("shoot the left ramp then the right ramp for 10 million",
     "TIME 30\nSTART Left ramp x1\nON in order Right ramp > Left ramp: score 10000000"),
    ("the left ramp scores 1 million and adds 5 seconds", "TIME 30\nSTART Left ramp x1\nON Left ramp: score 1000000"),
    ("the third hit on the left ramp scores 1 million",
     "TIME 30\nSTART Left ramp x1\nON Left ramp #2: score 1000000"),
    ("the left ramp scores 1 million and shakes the cabinet",
     "TIME 30\nSTART Left ramp x1\nON Left ramp: score 1000000\nON Building: shake"),
])
def test_a_wrong_answer_makes_no_mode(text, answer):
    missing(text, answer)


def test_what_nobody_asked_for_is_left_out():
    program, why, _ = make("the left ramp scores 1 million",
                           "TIME 30\nSTART Left ramp x1\nON start: multiball 3\nON Left ramp: score 1000000, shake")
    assert not why
    assert "multiball" not in json.dumps(program["scripts"]) and "shake" not in json.dumps(program["scripts"])


def test_a_wrong_answer_gets_one_more_go():
    asked = []
    lines = ["TIME 30\nSTART Left ramp x1\nON Left ramp: score 1000", "TIME 30\nSTART Left ramp x1\nON Left ramp: score 1000000"]

    def run(_static, ask, *_a):
        asked.append(ask)
        return lines[len(asked) - 1]
    program, why, _n = F.write("the left ramp scores 1 million", PRO, run=run)
    assert program and not why and len(asked) == 2 and "Those lines are wrong" in asked[1]


def test_a_card_that_can_not_shake_says_so():
    p = next(p for p in map(MP.profile, (getattr(k, "key", k) for k in MP.profiles())) if not p.can("shaker")
             and "Left ramp" in W.Shots(MP.playfield_shots(p)).labels)
    assert "shake" not in F.can(p)
    assert "can't shake" in missing("the left ramp scores 1 million and shakes the cabinet",
                                    "TIME 30\nSTART Left ramp x1\nON Left ramp: score 1000000, shake", p=p)


# ---- every card ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("key", [getattr(k, "key", k) for k in MP.profiles()])
def test_every_kind_of_rule_passes_the_mode_check(key):
    p = MP.profile(key)
    shots = W.Shots(MP.playfield_shots(p))
    assert len(shots.labels) >= 3 and not any("button" in n.lower() for n in shots.labels)
    M.prompt(shots, F.can(p))
    a, b = [shots.real[n] for n in (shots.aimed() + shots.labels)[:2]]
    extras = {"multiball": {"do": "multiball", "balls": 2}, "save": {"do": "save", "seconds": 10},
              "say": {"do": "say", "text": "GO"}, "shake": {"do": "shake"}, "show": {"do": "show"}}
    score = {"do": "score", "points": 1000000}
    plan = {"name": "ALL OF IT", "seconds": 40, "start": {"shots": [a], "hits": 3}, "color": W.COLOR, "rules": [
        {"when": {"on": "start"}, "do": [extras[x] for x in sorted(F.can(p))]},
        {"when": {"on": "any", "after": 10}, "do": [score]},
        {"when": {"on": "shots", "shots": [a], "nth": 3}, "do": [dict(score, how="growing")]},
        {"when": {"on": "shots", "shots": [b], "before": 10}, "do": [dict(score, how="falling", to=1000)]},
        {"when": {"on": "all", "shots": [shots.real[n] for n in shots.aimed()]}, "do": [score, {"do": "end"}]},
        {"when": {"on": "order", "shots": [a, b, a]}, "do": [{"do": "add", "seconds": 5}]},
        {"when": {"on": "left", "seconds": 10}, "do": [score]}, {"when": {"on": "end"}, "do": [score]}]}
    program = F.build(plan, p)
    assert BM.problems(program, **BM.card_checks(p)) == []


# ---- the shot names, the page's list of them ---------------------------------------------------------------------
def test_shots_from_switch_lines_are_playfield_shots():
    p = MP.profile("jurassic_park_pro_1_16")
    names = MP.playfield_shots(p)
    assert "Right ramp exit" in names
    assert not any(n.endswith("button") for n in MP.playfield_shots(PRO)) and "Left ramp" in MP.playfield_shots(PRO)
    assert W.Shots(["Left ramp enter opto", "Left ramp exit opto", "Shot 0x12", "Building"]).labels == ["Left ramp", "Building"]


def test_any_shot_does_not_count_the_flipper_buttons():
    code = BM.to_c({"name": "X", "scripts": [{"hat": {"kind": "any_shot", "when": "running"},
                                             "do": [{"op": "score", "points": {"k": "num", "v": 1}}]}]}, "x")
    assert "(shot & aimed)" in code and "if (!is_cabinet(name)) aimed |= mask;" in code


# ---- the files -----------------------------------------------------------------------------------------------------
def test_the_model_is_pinned_and_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path))
    assert M.download_size() > 4e9
    monkeypatch.setenv("PAD_NO_TOOL_DOWNLOAD", "1")
    with pytest.raises(M.WriteError, match="switched off|free space"):
        M.ensure()
    monkeypatch.delenv("PAD_NO_TOOL_DOWNLOAD")
    got = []

    def fake(p, log=None, progress=None, cancel=None):
        path = payloads.cache_path(p)
        with open(path, "wb") as f:
            f.write(b"x")
        progress(p.size, p.size)
        got.append(p.key)
        return path
    monkeypatch.setattr(payloads, "ensure_cached", fake)
    monkeypatch.setattr(M.shutil, "disk_usage", lambda _p: type("U", (), {"free": 1e12}))
    said = []
    folder = M.ensure(lambda done, total: said.append((done, total)))
    assert sorted(os.listdir(folder)) == ["checked.json", "config.json", "model.bin", "tokenizer.json", "vocabulary.json"]
    assert len(got) == 4 and said[-1][0] == said[-1][1]
    assert M.download_size() == 0 and M.ensure() == folder and len(got) == 4
    monkeypatch.setattr(payloads, "ensure_cached", lambda *a, **k: (_ for _ in ()).throw(payloads.DownloadCancelled()))
    os.remove(os.path.join(folder, "model.bin"))
    with pytest.raises(M.Cancelled):
        M.ensure()
