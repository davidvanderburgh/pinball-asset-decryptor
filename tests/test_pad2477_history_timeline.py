"""PAD-2477: the timeline in Project > Change history, and the revision graph that moves only what is new."""
import json
import re

from pinball_decryptor.core import staged_changes
from pinball_decryptor.core import time_machine as tm
from pinball_decryptor.webui import shellx_timemachine
from tests.test_pad2294_motion import STATIC, read
from tests.test_pad2343_history_window import app, change, listed, put, tm_state, until  # noqa: F401
from tests.test_pad2471_shell_motion import node, run

JS = STATIC / "js"
D = {"D": "daytrack.js"}


# -- the sums (core/daytrack.js) ---------------------------------------------------
@node
def test_the_days_stand_side_by_side_and_fill_or_scroll():
    got = run(D, """
      const week = [5, 3, 5, 4, 5, 3].flatMap((n, d) => Array(n).fill({ day: "d" + d }));
      const out = {};
      for (const [k, pts, room] of [["week", week, 1080], ["many", Array(200).fill(0).map((_, i) => ({ day: "d" + (i % 7 === 0 ? i : i - i % 7) })), 600], ["one", [{ day: "a" }], 500], ["none", [], 500]])
        out[k] = Object.assign(D.layout(pts, room), { room });
      console.log(JSON.stringify(out));""")
    for k, L in got.items():
        xs = L["xs"]
        assert xs == sorted(set(xs)), k
        for d in L["days"]:
            assert d["w"] >= 66 and all(d["x"] < x < d["x"] + d["w"] for x in xs[d["from"]:d["to"] + 1]), (k, d)
        for a, b in zip(L["days"], L["days"][1:]):
            assert b["x"] > a["x"] + a["w"] and b["from"] == a["to"] + 1, k
    assert got["week"]["width"] == 1080 and len(got["week"]["days"]) == 6
    assert got["many"]["step"] == 14 and got["many"]["width"] > 600         # it scrolls
    assert len(got["one"]["xs"]) == 1 and got["none"]["xs"] == []


@node
def test_the_nearest_point_and_the_keys():
    got = run(D, """
      const xs = [10, 20, 40], days = [{ from: 0, to: 2 }, { from: 3, to: 3 }, { from: 4, to: 6 }];
      console.log(JSON.stringify({ near: [-9, 14, 16, 29, 31, 99].map((x) => D.nearest(xs, x)), none: D.nearest([], 5),
        back: [6, 3, 1, 0].map((i) => D.dayStep(days, i, -1)), on: [0, 3, 5].map((i) => D.dayStep(days, i, 1)),
        run: [0, 1, 5, 500].map(D.runMs), ease: [0, 0.5, 1].map(D.ease),
        day: ["Wednesday 23 December 2026", "Today"].map(D.shortDay) }));""")
    assert got["near"] == [0, 0, 1, 1, 2, 2] and got["none"] == -1
    assert got["back"] == [3, 0, 0, 0] and got["on"] == [3, 4, 6]
    assert got["run"][0] == 0 and got["run"] == sorted(got["run"]) and got["run"][-1] <= 1600
    assert got["ease"] == [0, 0.5, 1]
    assert got["day"] == ["Wed 23 Dec", "Today"]


@node
def test_every_kind_of_change_has_a_color_and_a_bar_stays_in_its_place():
    kinds = list(shellx_timemachine.WORDS)
    got = run(D, """
      const kinds = %s;
      console.log(JSON.stringify({ of: kinds.map(D.groupOf), names: D.GROUPS.map((g) => g[0]), none: D.bar([]),
        one: D.bar([["sounds", 1]]), big: D.bar([["sounds", 900], ["text", 1]]), two: D.bar([["images", 2], ["scenes", 1]]) }));"""
              % json.dumps(kinds))
    css = read(STATIC / "css" / "tabs" / "shellx.css")
    assert len(kinds) > 5 and set(got["of"]) == set(got["names"])
    assert all(".k-%s { --k:" % n in css for n in got["names"])
    assert got["none"] == [] and got["one"][0]["h"] >= 8
    assert sum(b["h"] for b in got["big"]) <= 48 and got["big"][1]["h"] >= 2
    assert [b["group"] for b in got["two"]] == ["pictures"]


@node
def test_the_revision_graph_moves_only_a_new_revision():
    got = run(D, """
      const rows = (n) => Array(n).fill(0).map((_, i) => ({ key: "rev" + (n - i), kind: "rev" })).concat([{ key: "stock", kind: "stock" }]);
      const first = D.rgNews(null, rows(3)), again = D.rgNews(first, rows(3)), next = D.rgNews(again, rows(4));
      console.log(JSON.stringify({ first: first.fresh, again: again === first, next: next.fresh, same: D.rgNews(next, rows(4)).fresh,
        gone: D.rgNews(next, rows(2)).fresh }));""")
    assert got == {"first": [], "again": True, "next": ["rev4"], "same": ["rev4"], "gone": []}


# -- what the window is told ---------------------------------------------------------
def work(w, tmp_path):
    listed(w)
    for n in ("a.wav", "b.wav"):
        put(tmp_path / n, n.encode())
        change(w, str(tmp_path / n))
        w.call("shellx.tm_open")
        listed(w)
    return listed(w)


def test_each_point_says_what_changed_and_what_going_back_changes(app, tmp_path):  # noqa: F811
    pts = work(app, tmp_path)
    assert pts[0]["kinds"] == [["sounds", 1]] and pts[0]["what"] == ["1 sound"] and pts[0]["away"] == []
    assert [p["t"] for p in pts] == sorted((p["t"] for p in pts), reverse=True)
    for p in pts[1:]:
        plan = tm.plan(app.folder, tm.point(app.folder, p["id"]))
        assert p["away"] == shellx_timemachine.in_words(plan.changes), p
    assert tm_state(app)["back"] in ("", None) and not tm_state(app)["went"]


def test_going_back_tells_the_timeline_where_to_and_how_it_ended(app, tmp_path):  # noqa: F811
    w = app
    want = work(w, tmp_path)[1]["id"]
    seen = []
    svc = w.run(lambda: w.window.service("shellx"))
    real = svc.set

    def watch(**kw):
        if kw.get("job"):
            seen.append(kw["job"])
        return real(**kw)
    svc.set = watch
    w.answers.append("yes")
    w.call("shellx.tm_go", want)
    assert until(w, lambda: tm_state(w).get("went"))
    assert {(j.get("point"), j.get("step")) for j in seen} == {(want, "look"), (want, "go")}
    went = tm_state(w)["went"]
    assert went == {"job": [j["id"] for j in seen if j["step"] == "go"][0], "ok": True}
    assert until(w, lambda: tm_state(w).get("back") == want)         # the project is again what it was there
    assert staged_changes.load(w.folder)["audio"]["audio/idx0001.wav"].endswith("a.wav")
    listed(w)
    w.call("shellx.tm_close")
    w.call("shellx.tm_open")
    listed(w)
    assert not tm_state(w)["went"]                                   # an old ending is not played again


def test_a_canceled_going_back_says_so(app, tmp_path, monkeypatch):  # noqa: F811
    w = app
    want = work(w, tmp_path)[1]["id"]

    def stopped(*_a, **_k):
        raise tm.Cancelled("Canceled.")
    monkeypatch.setattr(tm, "go_back", stopped)
    w.answers.append("yes")
    w.call("shellx.tm_go", want)
    assert until(w, lambda: tm_state(w).get("went"))
    assert tm_state(w)["went"]["ok"] is False
    assert staged_changes.load(w.folder)["audio"]["audio/idx0001.wav"].endswith("b.wav")
    listed(w)


# -- the page ------------------------------------------------------------------------
def test_the_job_window_is_left_out_only_where_the_timeline_shows_it():
    js = read(JS / "shellx_dialogs.js")
    assert "job && !(job.point && sx.tm && (sx.tm.points || []).length > 1)" in js
    assert 'registerDialog("project_history"' not in js
    assert 'registerDialog("project_history"' in read(JS / "shellx_history.js")
    assert 'import "./shellx_history.js";' in read(JS / "shell.js")


def test_every_class_of_the_timeline_has_a_style():
    js, css = read(JS / "shellx_history.js"), read(STATIC / "css" / "tabs" / "shellx.css")
    for name in set(re.findall(r"sx-tk-[a-z]+", js)):
        assert "." + name in css, name


def test_dragging_only_looks():
    """The one way from the timeline to the project is the button, and that asks first."""
    js = read(JS / "shellx_history.js")
    track = js[js.index("function HistoryTrack"):js.index("function HistoryHere")]
    assert "call(" not in track
    assert js.count('call("shellx.tm_go"') == 2                       # the list's button and the timeline's
