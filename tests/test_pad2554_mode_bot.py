"""PAD-2554: a bot plays a Blocks mode and says whether it can be finished."""
import json
import os
import sys

import pytest

from pinball_decryptor.core import block_watch as BW
from pinball_decryptor.core import mode_bot as MB
from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import blocks_sim as BS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, "tools", "spike2_emu")

num = lambda v: {"k": "num", "v": v}                                        # noqa: E731
var = lambda n: {"k": "var", "name": n}                                     # noqa: E731
is_ = lambda n, v: {"k": "cmp", "op": "=", "a": var(n), "b": num(v)}        # noqa: E731
shot = lambda n, *do: {"hat": {"kind": "shot", "shot": n, "when": "running"}, "do": list(do)}   # noqa: E731
START = {"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [{"op": "start_mode"}]}
CAN = ["Left ramp", "Right ramp", "Left spinner", "Right spinner", "Maser Cannon"]


def set_(v, n):
    return {"op": "set", "var": v, "value": num(n)}


def mode_a():
    """Left ramp, Right ramp, then the Maser Cannon: it can be finished."""
    return BM.normalize({"name": "CAN DO", "seconds": 60, "vars": [{"name": "stage", "reset": "mode"}], "scripts": [
        START,
        shot("Left ramp", {"op": "if", "cond": is_("stage", 0), "then": [set_("stage", 1), {"op": "score", "points": num(1000000)}]}),
        shot("Right ramp", {"op": "if", "cond": is_("stage", 1), "then": [set_("stage", 2), {"op": "score", "points": num(2000000)}]}),
        shot("Maser Cannon", {"op": "if", "cond": is_("stage", 2), "then": [
            {"op": "score", "points": num(5000000)}, {"op": "end_mode", "won": True}]})]})


def mode_b():
    """The same, but the last stage waits for a number no block ever sets."""
    p = json.loads(json.dumps(mode_a()).replace("CAN DO", "CANNOT"))
    p["scripts"][3]["do"][0]["cond"]["b"]["v"] = 3
    return BM.normalize(p)


def play_on_the_desk(program, plays=20, skill="average", can=CAN):
    """The whole bot with the desk model standing in for the game."""
    rep = MB.Report(program, can, skill, plays)
    brain = MB.Brain(program, BS.Sim(program), can, skill, seed=5)
    for n in range(plays):
        brain.new_play()
        game = Game(program).watch()
        game.start()
        play, hits = MB.Play(n + 1), game.hits_of
        why, secs = "", 0.0
        while game.running and secs < MB.GIVE_UP_S:
            want = brain.pick()
            assert want != ""
            secs += 2.5
            game.advance(2500)
            brain.passed(2500)
            if want is None or not game.running:
                continue
            play.aim(want)
            how, made = brain.roll(want)
            if how == "drain":
                why = "ball over"
                break
            if made:
                game.shot(made)
                play.flew(made)
                brain.flew(made, bool(play.count(hits)))
        play.count(hits)
        rep.add(play.end(why or ("a block" if game.ended_by else "time ran out"), game.points, secs, rep.finish))
    return rep


class Game(BS.Sim):
    """The desk model as the running game: it counts its blocks, as the probes in a real build do."""

    def watch(self):
        self.hits_of, self.ids = {}, {id(b): n for n, (_p, b) in enumerate(BW.block_ids(self.p))}
        return self

    def run(self, stack):
        for b in stack or []:
            n = self.ids.get(id(b))
            self.hits_of[n] = self.hits_of.get(n, 0) + 1
            super().run([b])


def test_a_mode_that_can_be_finished_is_finished():
    rep = play_on_the_desk(mode_a())
    st = rep.state()
    assert st["plays"] == st["counted"] == 20
    assert st["can_finish"]
    assert st["finished"] >= 10
    assert st["done_secs"]["mid"] < 60 and st["score"]["high"] == 8000000
    assert {r["name"]: r["status"] for r in st["shots"]} == {
        "Left ramp": "made", "Right ramp": "made", "Maser Cannon": "made"}


def test_a_stage_nobody_can_reach_is_named():
    st = play_on_the_desk(mode_b()).state()
    assert st["finished"] == 0
    first = st["shots"][0]
    assert first["name"] == "Maser Cannon" and first["status"] == "never" and first["flown"] > 0
    assert [r["status"] for r in st["shots"][1:]] == ["made", "made"]


def test_a_shot_the_bot_cannot_hit_is_said_so():
    st = play_on_the_desk(mode_a(), can=["Left ramp", "Right ramp"]).state()
    assert st["finished"] == 0
    assert st["shots"][0]["name"] == "Maser Cannon" and st["shots"][0]["status"] == "cannot"


def test_a_better_bot_finishes_more():
    got = [play_on_the_desk(mode_a(), 40, k).state()["finished"] for k in ("beginner", "average", "good")]
    assert got[0] < got[1] < got[2]
