"""PAD-2665: Balance my mode. The bot finds other values for a mode's own numbers and offers them; the mode is only read."""
import copy
import glob
import hashlib
import json
import os
import re
import sys
import time
from types import SimpleNamespace

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from test_pad2554_mode_bot import (  # noqa: E402,F401
    CAN, FakeHelper, START, helpers_end, is_, num, preview_on, quick, set_, shot, tab_of, var, web_app, _project,
    _card_project, _wait)

from pinball_decryptor.core import block_watch as BW  # noqa: E402
from pinball_decryptor.core import mode_balance as BAL  # noqa: E402
from pinball_decryptor.core import mode_bot as MB  # noqa: E402
from pinball_decryptor.plugins.stern import block_modes as BM  # noqa: E402
from pinball_decryptor.plugins.stern import block_watch as SBW  # noqa: E402
from pinball_decryptor.plugins.stern import blocks_sim as BS  # noqa: E402
from pinball_decryptor.webui.modes_balance import TRIAL_UNBUILT, BalanceMixin  # noqa: E402
from pinball_decryptor.webui.modes_bot_pages import MakerPage, with_clock  # noqa: E402
from pinball_decryptor.webui.modes_myblocks import MyBlocksMixin  # noqa: E402
from pinball_decryptor.webui.tabs.modes import ModesTab  # noqa: E402

EXAMPLES = sorted(glob.glob(os.path.join(HERE, "mode_examples", "blocks", "*.json")))
at_least = lambda n, v: {"k": "cmp", "op": ">=", "a": var(n), "b": num(v)}     # noqa: E731


def ramps(hits, seconds=60, points=1000000):
    """Right ramp, ``hits`` times: that is the whole mode."""
    return BM.normalize({"name": "RAMPS", "seconds": seconds, "vars": [{"name": "ramps", "reset": "mode"}], "scripts": [
        START, shot("Right ramp", {"op": "change", "var": "ramps", "by": num(1)}, {"op": "score", "points": num(points)},
                    {"op": "if", "cond": at_least("ramps", hits), "then": [{"op": "end_mode"}]})]})


def example(name):
    with open(os.path.join(HERE, "mode_examples", "blocks", name + ".json"), encoding="utf-8") as f:
        p = json.load(f)
    return BM.normalize(p.get("program", p))


def keys(program):
    return [k["key"] for k in BAL.knobs(program)]


def desk(program=None, done=0, plays=20):
    d = BAL.Desk(BS.Sim, "average", CAN)
    d.shot_ms = 3500
    return d


# ---------------------------------------------------------------- the numbers
def test_the_numbers_of_a_plain_mode():
    p = ramps(12)
    rows = BAL.knobs(p)
    assert keys(p) == ["seconds", "var:ramps:12"]
    assert rows[1]["value"] == 12 and "ramps" in rows[1]["label"]


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: os.path.basename(p)[:-5])
def test_every_example_gives_numbers_that_can_be_put_back(path):
    p = example(os.path.basename(path)[:-5])
    was = copy.deepcopy(p)
    found = BAL.knobs(p)
    assert found and len({k["key"] for k in found}) == len(found)
    for k in found:
        n = k["value"] + 1
        got = BAL.put(p, {k["key"]: n})
        assert got != p and p == was, k["key"]
        assert BM.normalize(copy.deepcopy(got)) == got, k["key"]            # still a mode as it is saved
        assert [x for x, _b in BW.block_ids(got)] == [x for x, _b in BW.block_ids(p)]
        assert [(r["was"], r["now"]) for r in BAL.rows(p, {k["key"]: n})] == [(k["value"], n)]


def test_what_starts_a_mode_and_its_stages_are_no_numbers_to_tune():
    p = BM.normalize({"name": "X", "seconds": 30, "vars": [{"name": "lit", "reset": "never"}, {"name": "stage", "reset": "mode"}],
                      "scripts": [
        {"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [
            {"op": "change", "var": "lit", "by": num(1)},
            {"op": "if", "cond": at_least("lit", 5), "then": [{"op": "start_mode"}]}]},
        shot("Right ramp", {"op": "if", "cond": is_("stage", 0), "then": [set_("stage", 1)]}),
        shot("Left spinner", {"op": "if", "cond": is_("stage", 1), "then": [set_("stage", 2)]}),
        shot("Maser Cannon", {"op": "if", "cond": is_("stage", 2), "then": [{"op": "end_mode"}]})]})
    assert keys(p) == ["seconds"]


def test_a_number_asked_in_two_places_is_one():
    p = ramps(4)
    p["scripts"].append(shot("Maser Cannon", {"op": "if", "cond": at_least("ramps", 4), "then": [{"op": "end_mode"}]}))
    p = BM.normalize(p)
    assert keys(p) == ["seconds", "var:ramps:4"]
    text = json.dumps(BAL.put(p, {"var:ramps:4": 7}))
    assert text.count('"v": 7') == 2 and '"v": 4' not in text


def test_a_limit_is_not_a_goal():
    p = ramps(4)
    p["scripts"][1]["do"].insert(1, {"op": "if", "cond": {"k": "cmp", "op": ">", "a": var("ramps"), "b": num(9)},
                                     "then": [set_("ramps", 9)]})
    assert "var:ramps:10" not in keys(BM.normalize(p))


def test_scores_change_only_when_asked():
    p = ramps(6)
    assert BAL.put(p, {"var:ramps:6": 3})["scripts"][1]["do"][1]["points"]["v"] == 1000000
    assert BAL.put(p, {BAL.SCORES: 150})["scripts"][1]["do"][1]["points"]["v"] == 1500000
    assert BAL.score_percent(2000000, 1000000) == 200 and BAL.score_percent(5, 0) == 100
    assert BAL.rows(p, {BAL.SCORES: 150})[0]["unit"] == "%"


def test_words_on_the_screen_with_the_old_number_are_named():
    p = ramps(12)
    p["scripts"][1]["do"].append({"op": "show", "text": "SHOOT 12 RAMPS", "seconds": 2})
    p = BM.normalize(p)
    if "SHOOT 12 RAMPS" not in json.dumps(p):
        pytest.skip("another shape of text block")
    assert "SHOOT 12 RAMPS" in BAL.rows(p, {"var:ramps:12": 6})[0]["note"]


# ---------------------------------------------------------------- the search
@pytest.mark.parametrize("hits,seconds,target", [(14, 60, 0.5), (1, 60, 0.5), (10, 25, 0.75)])
def test_the_desk_brings_a_mode_to_the_target(hits, seconds, target):
    p, d = ramps(hits, seconds), desk()
    base = d.rate(p, BAL.SURE)
    got = BAL.search(p, target, d)
    assert abs(base - target) > 0.15 and abs(got["rate"] - target) <= 0.1, (base, got)
    fresh = desk()
    assert abs(fresh.rate(BAL.put(p, got["values"]), 400) - target) <= 0.13


def test_the_desk_learns_from_the_game():
    p, d = ramps(6), desk()
    plays = [SimpleNamespace(finished=i < 2, secs=30.0, how="finished" if i < 2 else "drain",
                             steps=[{"how": "drain" if n == 9 else "made"} for n in range(10)]) for i in range(40)]
    before = d.rate(p, 160)
    d.learn(p, SimpleNamespace(counted=lambda: plays))
    d.fit()
    assert d.shot_ms == 3000 and d.rate(p, 160) < before and d.rate(p, 160) < 0.25


def test_stop_ends_a_search():
    d = BAL.Desk(BS.Sim, "average", CAN, lambda: True)
    with pytest.raises(BAL.Stopped):
        BAL.search(ramps(9), 0.5, d)


def test_what_no_number_can_help():
    p = ramps(3)
    rep = SimpleNamespace(counted=lambda: [SimpleNamespace(finished=False)],
                          shots=lambda: [{"name": "Right ramp", "status": "never"}])
    assert "Right ramp" in BAL.blocked(p, rep)
    p["scripts"][1]["do"].pop()
    assert "End the mode" in BAL.blocked(p, rep)


# ---------------------------------------------------------------- the tab: from the button to the edit
class Rig:
    """A Try it of our own: what it plays is what the tab would have built."""

    def __init__(self, w, monkeypatch, tab, slug, fail=0):
        self.up, self.tried, self.stopped, self.tab, self.slug, self.played = [], [], [], tab, slug, []
        self.fail = fail
        rig = self

        class Emu:
            launch_with = None

            def stop(self):
                rig.up.clear()
                rig.stopped.append(1)

        def on_try():
            rig.tried.append(1)
            if rig.fail and len(rig.tried) >= rig.fail:
                tab._tryit = {"state": "failed", "reason": TRIAL_UNBUILT}
                return
            rig.up.append(1)
            program = (tab._trial_modes(tab.project()) or {}).get(slug) or BM.load(tab.project(), slug)
            rig.played.append(program)
            tab._watch = BW.Watch({slug: {"program": program, "paths": [], "vars": [v["name"] for v in program["vars"]],
                                          "timers": []}})
            tab._tryit_live = {"project": tab.project(), "codes": [slug], "watch": tab._watch.modes}
            tab._tryit = {"state": "live", "reason": ""}

        def popen(cmd, **_k):
            fake = FakeHelper(rig.played[-1], slug, tab._watch.live)
            fake._tell()
            return fake
        monkeypatch.setattr(tab, "on_try", on_try)
        monkeypatch.setattr(tab, "_running_fn", lambda: bool(rig.up))
        monkeypatch.setattr(tab, "_emu", lambda: Emu())
        monkeypatch.setattr(tab, "_watch_follow", lambda: None)
        tab._bot_popen = popen


def files(folder):
    out = {}
    for root, _d, names in os.walk(folder):
        for n in names:
            with open(os.path.join(root, n), "rb") as f:
                out[os.path.relpath(os.path.join(root, n), folder)] = hashlib.md5(f.read()).hexdigest()
    return out


def open_mode(tmp_path, w, program):
    proj = _card_project(tmp_path / "gz", "godzilla_le-1_17_0.raw")
    _project(w, proj)
    slug = BM.new_blocks_mode(proj, "RAMPS", example="ramps")[0]
    BM.save(proj, slug, program)
    tab = tab_of(w)
    tab.ctx.loop.post(tab.refresh)
    w.call("modes.select", slug, "code")
    assert _wait(w, lambda: (w.state("modes").get("bot") or {}).get("offer"))
    return proj, slug, tab


def bot(w):
    return w.state("modes")["bot"]


def test_a_hard_mode_is_balanced_and_nothing_changes_until_accepted(tmp_path, preview_on, monkeypatch, quick):
    with web_app(tmp_path, mfr="stern") as w:
        proj, slug, tab = open_mode(tmp_path, w, ramps(14))
        rig, was = Rig(w, monkeypatch, tab, slug), files(proj)
        assert w.call("modes.bot_balance", 50, "average")
        assert not w.call("modes.bot_start", 3)                             # one at a time
        assert _wait(w, lambda: bot(w)["state"] in ("done", "failed"), 110)
        b = bot(w)
        bal = b["balance"]
        assert b["state"] == "done" and bal["kind"] == "offer", (b["text"], bal)
        off = abs(100.0 * bal["rate"][0] / bal["rate"][1] - 50)             # luck has a say in 40 plays
        assert off <= 20 and bal["close"] == (off <= 10) and bal["rate"][1] == 40
        assert bal["before"][0] < bal["rate"][0] and b["report"]["finished"] == bal["before"][0]   # the report is the mode's own
        assert rig.played[0] == ramps(14) and all(p != ramps(14) for p in rig.played[1:])
        assert bal["near"] == BAL.NEAR and len(bal["tries"]) == len(rig.played) - 1                 # PAD-2757: what it tried
        for t, p in zip(bal["tries"], rig.played[1:]):
            assert BAL.put(ramps(14), {r["key"]: r["now"] for r in t["rows"]}) == p and t["rate"][1] == 40
        assert bal["rate"] in [t["rate"] for t in bal["tries"]]
        assert files(proj) == was and tab._trial is None
        assert _wait(w, lambda: len(rig.stopped) == len(rig.tried)) and not rig.up          # no trial is left up
        picked = [r["key"] for r in bal["rows"]]
        got = w.call("modes.bot_accept", picked)
        assert got == BAL.put(ramps(14), {r["key"]: r["now"] for r in bal["rows"]}) and files(proj) == was
        assert bot(w)["balance"]["kind"] == "accepted"
        assert w.call("modes.bot_accept", picked) is None
        w.call("modes.blocks_save", slug, got)
        assert _wait(w, lambda: bot(w)["changed"])
        assert w.call("modes.bot_start", 160, "average")                    # a fresh report; 40 plays is too few, luck failed it
        assert _wait(w, lambda: bot(w)["state"] in ("done", "failed"), 60)
        r = bot(w)["report"]
        assert rig.played[-1] == got and r["counted"] == 160 and 0.25 <= r["finished"] / 160.0 <= 0.75
        assert not bot(w)["balance"]


def fake_offer(tab, job, values):
    job["balance"].update(kind="offer", values=values, rows=BAL.rows(job["program"], values), rate=[20, 40], before=[2, 40])


def test_some_none_or_an_edited_mode(tmp_path, preview_on, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        _proj, slug, tab = open_mode(tmp_path, w, ramps(14))
        monkeypatch.setattr(tab, "_balance_work", lambda job: tab._bot_say(job, state="done"))

        def offered():
            assert w.call("modes.bot_balance", 50, "average", True)
            assert _wait(w, lambda: bot(w)["state"] == "done")
            fake_offer(tab, tab._bot, {"seconds": 90, "var:ramps:14": 7, BAL.SCORES: 150})
        offered()
        assert w.call("modes.bot_accept", []) is None
        assert w.call("modes.bot_accept", ["seconds"]) == BAL.put(ramps(14), {"seconds": 90})
        offered()
        w.call("modes.bot_leave")
        assert bot(w)["balance"] is None and w.call("modes.bot_accept", ["seconds"]) is None
        offered()
        w.call("modes.blocks_save", slug, ramps(13))
        assert _wait(w, lambda: bot(w)["changed"])
        assert w.call("modes.bot_accept", ["seconds"]) is None


def test_a_mode_in_range_has_nothing_to_change(tmp_path, preview_on, monkeypatch, quick):
    with web_app(tmp_path, mfr="stern") as w:
        proj, slug, tab = open_mode(tmp_path, w, ramps(1))
        rig, was = Rig(w, monkeypatch, tab, slug), files(proj)
        assert w.call("modes.bot_start", 20, "average")
        assert _wait(w, lambda: bot(w)["state"] in ("done", "failed"), 60)
        r = bot(w)["report"]
        rate = round(100 * r["finished"] / r["counted"])
        assert w.call("modes.bot_balance", rate, "average")
        assert _wait(w, lambda: bot(w)["state"] == "done", 30)
        assert bot(w)["balance"]["kind"] == "fine" and bot(w)["balance"]["rows"] == []
        assert rig.tried == [1] and files(proj) == was                      # the report on show was enough


def test_a_first_part_that_ended_early_is_enough_to_go_on(tmp_path, preview_on, monkeypatch, quick):
    with web_app(tmp_path, mfr="stern") as w:
        _proj, slug, tab = open_mode(tmp_path, w, ramps(18))
        Rig(w, monkeypatch, tab, slug)
        play, ends = tab._balance_play, []

        def early(job, program):
            state, why, rep = play(job, program)
            ends.append(1)
            if len(ends) == 1:
                rep.plays[:] = rep.plays[:25]
                return "failed", "The game puts no ball on a flipper.", rep
            return state, why, rep
        monkeypatch.setattr(tab, "_balance_play", early)
        assert w.call("modes.bot_balance", 50, "average")
        assert _wait(w, lambda: not bot(w)["busy"], 110)
        b = bot(w)
        assert b["state"] == "done" and b["balance"]["kind"] == "offer" and b["balance"]["before"][1] == 25 and len(ends) > 1
    few = SimpleNamespace(plays=[])
    monkeypatch.setattr(BAL, "share", lambda rep: (0, len(rep.plays)))
    assert not tab._enough("failed", few) and not tab._enough("stopped", SimpleNamespace(plays=[1] * 40))


def test_a_game_that_sticks_is_started_once_more_and_its_plays_count(tmp_path, preview_on, monkeypatch, quick):
    with web_app(tmp_path, mfr="stern") as w:
        _proj, slug, tab = open_mode(tmp_path, w, ramps(14))
        Rig(w, monkeypatch, tab, slug)
        session, asked, always = tab._bot_session, [], []

        def sticks(run):
            asked.append(run["plays"] - len(run["had"]))
            run["tried"] = True
            if always:
                rep = MB.Report(run["program"], None, "average", run["plays"])
                last = len(run["had"])
                rep.plays = run["had"] + [SimpleNamespace(n=last + n, how="time", finished=False) for n in range(1, 8)]
                return "failed", "The game puts no ball on a flipper.", rep
            state, why, rep = session(run)
            if len(asked) == 1:
                rep.plays = rep.plays[:7]
                return "failed", "The game puts no ball on a flipper.", rep
            return state, why, rep
        monkeypatch.setattr(tab, "_bot_session", sticks)
        assert w.call("modes.bot_balance", 50, "average")
        assert _wait(w, lambda: not bot(w)["busy"], 110)
        b = bot(w)
        assert b["state"] == "done" and b["balance"]["kind"] == "offer"
        assert asked[:2] == [40, 33] and b["balance"]["before"][1] == 40
        w.call("modes.bot_leave")
        asked.clear()
        always.append(1)                                    # stuck again: said, not tried for ever
        job = dict(tab._bot, stop=False, slug=slug, program=ramps(13))
        state, _why, rep = tab._balance_play(job, ramps(13))
        assert state == "failed" and asked == [40, 33] and [p.n for p in rep.plays] == list(range(1, 15))


def test_balance_draws_its_games_on_the_playfield_as_the_bot_does(tmp_path, preview_on, monkeypatch, quick):
    """PAD-2679's aimed field is worked out once for a job, whichever button started it."""
    with web_app(tmp_path, mfr="stern") as w:
        _proj, slug, tab = open_mode(tmp_path, w, ramps(14))
        Rig(w, monkeypatch, tab, slug)
        asked = []
        monkeypatch.setattr(tab, "_bot_aimed", lambda job: asked.append(job["slug"]))
        for start in (("modes.bot_start", 4, "average", False), ("modes.bot_balance", 50, "average")):
            asked.clear()
            assert w.call(*start)
            assert _wait(w, lambda: not bot(w)["busy"], 110)
            assert asked == [slug]


@pytest.mark.parametrize("watch", [False, True])
def test_a_game_that_quits_under_the_bot_is_started_once_more(tmp_path, preview_on, monkeypatch, quick, watch):
    """Guns N' Roses ends itself at times (exit code 255). The report goes on where it was, unless somebody watches:
    they may have closed the game's window."""
    with web_app(tmp_path, mfr="stern") as w:
        _proj, slug, tab = open_mode(tmp_path, w, ramps(14))
        Rig(w, monkeypatch, tab, slug)
        session, had = tab._bot_session, []

        def quits(job):
            had.append(len(job["had"]))
            state, why, rep = session(job)
            job["tried"] = True
            if len(had) == 1:
                rep.plays = rep.plays[:7]
                return "failed", "The game on the emulator ended.", rep
            return state, why, rep
        monkeypatch.setattr(tab, "_bot_session", quits)
        assert w.call("modes.bot_start", 12, "average", watch)
        assert _wait(w, lambda: not bot(w)["busy"], 60)
        b = bot(w)
        if watch:
            assert had == [0] and b["state"] == "failed" and b["report"]["plays"] == 7
        else:
            assert had == [0, 7] and b["state"] == "done"
            assert [p.n for p in tab._bot["rep"].plays] == list(range(1, 13)) and b["report"]["wanted"] == 12


@pytest.mark.parametrize("how", ["stop", "failure"])
def test_stop_and_a_failure_leave_the_mode_and_no_trial(tmp_path, preview_on, monkeypatch, quick, how):
    with web_app(tmp_path, mfr="stern") as w:
        proj, slug, tab = open_mode(tmp_path, w, ramps(18))
        rig, was = Rig(w, monkeypatch, tab, slug, fail=2 if how == "failure" else 0), files(proj)
        assert w.call("modes.bot_balance", 50, "average")
        if how == "stop":
            assert _wait(w, lambda: (bot(w)["balance"] or {}).get("stage") == "play" and len(rig.played) == 2, 60)
            w.call("modes.bot_stop")
        assert _wait(w, lambda: not bot(w)["busy"], 60)
        b = bot(w)
        assert b["state"] == ("stopped" if how == "stop" else "failed"), b
        if how == "failure":
            assert TRIAL_UNBUILT in b["text"]
        assert b["report"]["plays"] == 40 and files(proj) == was and tab._trial is None
        assert _wait(w, lambda: not rig.up)


# ---------------------------------------------------------------- a trial in place of the saved mode
def test_a_trial_that_did_not_build_is_not_replaced_by_the_saved_mode(tmp_path):
    tab = BalanceMixin()
    tab._init_balance()
    tab._tryit_base = str(tmp_path / "try")
    assert not tab._trial_unbuilt("p", None) and tab._trial_modes("p") is None and not tab._trial_was
    tab._trial = ("p", "ramps", ramps(3))
    assert tab._trial_modes("other") is None and tab._trial_modes("p") == {"ramps": ramps(3)}
    assert tab._trial_unbuilt("p", None) and tab._trial_unbuilt("p", {"x": 1}) and not tab._trial_unbuilt("p", {"ramps": 1})
    tab._trial_built("p")
    tab._trial = None
    assert tab._trial_was                           # the stage has the trial's build: the next Try it makes its own
    tab._trial_built("p")
    assert not tab._trial_was


def test_sterns_watched_build_takes_the_trial(tmp_path):
    proj = _card_project(tmp_path / "gz", "godzilla_le-1_17_0.raw")
    slug = BM.new_blocks_mode(str(proj), "RAMPS", example="ramps")[0]
    BM.save(str(proj), slug, ramps(14))
    from pinball_decryptor.plugins.stern import mode_tryit as MT
    codes, was = MT.code_mode_sources(str(proj)), files(proj)
    sources, modes = SBW.watched_sources(str(proj), codes, str(tmp_path / "base"), {slug: ramps(5)})
    assert modes[slug]["program"] == ramps(5) and files(proj) == was
    assert SBW.watched_sources(str(proj), codes, str(tmp_path / "base"))[1][slug]["program"] == ramps(14)


def maker(name):
    if name in ("ap", "dp"):
        from pinball_decryptor.webui.modes_proc import _PM
        return _PM.maker(name)
    import importlib
    return importlib.import_module("pinball_decryptor.plugins.%s.custom_modes" % name)


@pytest.mark.parametrize("name,page,title", [("spooky", "spk", "beetlejuice"), ("pb", "pb", ""), ("bof", "bof", ""),
                                             ("ap", "apm", "houdini"), ("dp", "dpm", "big_lebowski")])
def test_a_makers_stage_takes_the_trial_and_its_folder_stays(name, page, title, tmp_path, monkeypatch):
    M = maker(name)
    monkeypatch.setattr(M, "modes_root", lambda: str(tmp_path / "modes"))
    label = next(x["label"] for x in M.titles() if title in x["label"] and M.load_port(x["label"]))
    port = M.load_port(label)
    sw = list(port.get("switches") or port["shots"])
    sw = [s if isinstance(s, str) else s[0] for s in sw][:2]

    def mode(n):
        text = json.dumps(ramps(n)).replace("Left ramp", sw[0]).replace("Right ramp", sw[1])
        return M.blocks_module().normalize(json.loads(text))
    fn = M.new_mode(label, "Ramps", "blocks")
    M.save_blocks(label, fn, mode(14))
    where, tab = M.title_dir(label), BalanceMixin()
    tab._init_balance()
    was, made = files(where), {}
    for kind, trial in (("saved", None), ("trial", with_clock(mode(5), {"seconds": "47"}))):
        tab._trial = trial and ((page, label), fn, trial)
        watch = BW.Watched()
        with tab._trial_folder(page, label, M) as folder:
            assert bool(folder) == bool(trial)
            M.stage_try(label, str(tmp_path / kind), watch=watch, **folder)
        assert not folder or not os.path.exists(folder["folder"])
        key = next(k for k, f in watched_files(watch) if f == fn)
        made[kind] = watch.modes[key]["program"]
        assert clocked(str(tmp_path / kind), 47) == bool(trial)             # the runtime's own file has the clock
        assert tab._run_clocks(page, label, M)[fn] == (47 if trial else 20)
    assert files(where) == was
    norm = lambda p: M.blocks_module().normalize(copy.deepcopy(p))          # noqa: E731
    assert norm(made["saved"]) == mode(14) and norm(made["trial"]) == mode(5)


def clocked(folder, seconds):
    """Does a file the runtime reads have this clock?"""
    for root, _d, names in os.walk(folder):
        for n in names:
            with open(os.path.join(root, n), encoding="utf-8", errors="replace") as f:
                if re.search(r"\bseconds\b[\"' =:]+%d\b" % seconds, f.read()):
                    return True
    return False


def watched_files(watch):
    return list(watch.files.items())


def test_jersey_jacks_watched_build_takes_the_trial(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.jjp import custom_modes as CM
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "modes"))
    label = CM.titles()[0]["label"]
    fn = CM.new_mode(label, "Ramps", "blocks")
    CM.save_blocks(label, fn, ramps(14))
    was = files(CM.title_dir(label))
    text = {}
    for kind, trial in (("saved", None), ("trial", {fn: ramps(5, 47)}), ("again", None)):
        watch = BW.Watched()
        assert CM.stage_watch(label, watch, trial)                          # its numbers are compiled in: it is built again
        text[kind] = open(os.path.join(CM.watch_dir(label), CM.code_of(label, fn) + ".cpp"), encoding="utf-8").read()
    assert text["saved"] == text["again"] != text["trial"] and files(CM.title_dir(label)) == was


def test_jersey_jacks_trial_form_is_laid_over_the_saved_one(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.jjp import custom_modes as CM
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "modes"))
    label = CM.titles()[0]["label"]
    fn = CM.new_mode(label, "Ramps", "blocks")
    CM.save_blocks(label, fn, ramps(14))
    over = os.path.join(CM.watch_dir(label), "trial", fn)
    CM.stage_watch(label, BW.Watched(), {fn: ramps(14, 47)})                # only its clock is another
    form = CM.read_cfg(over)
    assert form["seconds"] == "47" and {k: v for k, v in form.items() if k != "seconds"} == \
        {k: v for k, v in CM.read_mode(label, fn).items() if k != "seconds"}
    CM.stage_watch(label, BW.Watched())
    assert not os.path.exists(over)
    with open(os.path.join(os.path.dirname(HERE), "tools", "jjp_emu", "run_game.sh"), encoding="utf-8") as f:
        text = f.read()
    assert text.index('cp -rf "$JJP_MODS_DIR"/.') < text.index('"$JJP_MODS_WATCH/trial"/*.mode')


MAKERS = [("jjp", "jjp", ""), ("spooky", "spk", "beetlejuice"), ("pb", "pb", ""), ("bof", "bof", ""),
          ("ap", "apm", "houdini"), ("dp", "dpm", "big_lebowski")]


@pytest.mark.parametrize("name,page,title", MAKERS)
def test_a_makers_clock_is_accepted_and_undone_in_its_form(name, page, title, tmp_path, monkeypatch):
    M = maker(name)
    monkeypatch.setattr(M, "modes_root", lambda: str(tmp_path / "modes"))
    label = next(x["label"] for x in M.titles() if title in x["label"] and M.load_port(x["label"]))
    fn = M.new_mode(label, "Ramps", "blocks")
    state = {"on": True, "kind": "blocks", "open": fn, "label": label}

    class Tab(BalanceMixin, MyBlocksMixin):
        jjp_build_code = _bot_show = lambda self: None
        _change_saved = lambda self, *_a: None                              # noqa: E731  (PAD-2746)
        _bot_busy = lambda self: False                                      # noqa: E731

        def get(self, _key):
            return dict(state, blocks={"program": M.read_blocks(label, fn)})
    tab = Tab()
    tab._init_balance()
    for key, value in (("need", lambda: label), ("file", fn), ("publish", lambda **kw: state.update(kw)),
                       ("blocks_state", lambda _port: {}), ("check_state", dict), ("code_state", dict)):
        setattr(tab, "_%s_%s" % (page, key), value)
    here = MakerPage(tab, page)
    monkeypatch.setattr("pinball_decryptor.webui.modes_balance.page_of", lambda _t: here)
    save = lambda p: getattr(ModesTab, page + "_blocks_save")(tab, fn, p)   # noqa: E731
    seconds = lambda: M.read_mode(label, fn)["seconds"]                     # noqa: E731
    save(ramps(14, None))
    assert seconds() == "20" and "seconds" not in M.read_blocks(label, fn)
    M.write_mode(label, fn, dict(M.read_mode(label, fn), seconds="40"))
    state["form"] = dict(M.read_mode(label, fn))
    _slug, program, where = here.open()
    assert program["seconds"] == 40 and BAL.knobs(program)[0]["key"] == "seconds"
    job = {"program": program, "balance": {"kind": "offer", "values": {"seconds": 70}}}
    tab._bot_shown = lambda _there: job
    got = tab.bot_accept(["seconds"])
    assert got["seconds"] == 70 and seconds() == "40"                       # the page puts it in, as an edit of the user's
    save(got)
    assert seconds() == "70" and state["form"]["seconds"] == "70" and here.open()[1]["seconds"] == 70
    save(dict(got, seconds=40))                                             # Undo
    assert seconds() == "40"
    save(got)                                                               # Redo
    M.write_mode(label, fn, dict(M.read_mode(label, fn), seconds="90"))     # typed in the mode's Settings since
    save(dict(got, scripts=[]))
    assert seconds() == "90"


def test_a_run_with_another_clock_is_not_the_mode_that_is_open():
    program = with_clock({"scripts": []}, {"seconds": "40"})
    watched = SimpleNamespace(files={"a": "1_a.mode"}, modes={"a": {"program": {"scripts": []}}},
                              normalize=lambda p: {"scripts": p["scripts"]})
    run = {"page": "pb", "label": "x", "watched": watched, "clocks": {"1_a.mode": 40}}
    here = MakerPage(SimpleNamespace(_watch_other=run, _watch_live=True), "pb")
    job = {"slug": "1_a.mode", "program": program, "project": ("pb", "x")}
    assert here.has(job) is run
    assert here.has(dict(job, program=dict(program, seconds=70))) is None
    assert with_clock({}, {})["seconds"] == 20 and with_clock({}, {"seconds": "0"})["seconds"] == 0


# ---------------------------------------------------------------- the page
def test_accepting_is_one_edit_of_the_page():
    js = os.path.join(os.path.dirname(HERE), "pinball_decryptor", "webui", "static", "js", "tabs")
    with open(os.path.join(js, "modes_balance.js"), encoding="utf-8") as f:
        text = f.read()
    assert "applyProgram(openProgram.pg, program" in text and "blocks_save" not in text
    assert text.index("openProgram.pg.prog.seconds = secs") < text.index("applyProgram(openProgram.pg")     # for Undo


def test_a_start_the_log_tells_late_is_heard():
    """A busy computer: the game's clock is far on before the log line comes."""
    from pinball_decryptor.core import mode_bot_run as MR
    t0 = time.monotonic()

    class Late(MR.Hands):
        def __init__(self):
            self.now, self.logs, self.ball, self.told = 0.0, [], "rest", []

        def look(self, *_a):
            time.sleep(0.02)
            self.now += 5.0
            if time.monotonic() - t0 > 0.4 and not self.logs:
                self.logs.append([1234, "rush", "START (40 s)"])

        def tell(self, line):
            self.told.append(line)
    p = MR.Player.__new__(MR.Player)
    p.h, p.slug, p.title, p.others, p.names = Late(), "rush", "rush", {}, ([], [])
    p.live, p.tell = (lambda: {}), (lambda *_a: None)
    p._hits = lambda: {}
    assert p._start(2)[0] == 1234 and p.h.told == ["start rush"]
