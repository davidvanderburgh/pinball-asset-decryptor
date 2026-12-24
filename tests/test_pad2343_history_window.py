"""PAD-2343: the points taken while the user works (webui/time_keeper.py), and going back from Project > Change history."""
import hashlib
import json
import os
import threading
import time

import pytest

from pinball_decryptor.core import history_log, mode_log, project_file, staged_changes
from pinball_decryptor.core import time_machine as tm
from pinball_decryptor.webui import shellx_timemachine, time_keeper
from tests.webui_harness import web_app

STOCK = {"audio/idx0001.wav": b"one" * 50, "audio/idx0002.wav": b"two" * 50}


def put(path, data):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(str(path), "wb") as f:
        f.write(data)


def make(folder, key="stern"):
    for rel, data in STOCK.items():
        put(folder / rel, data)
    put(folder / ".checksums.md5",
        "".join("%s\t%s\n" % (r, hashlib.md5(d).hexdigest()) for r, d in STOCK.items()).encode())
    put(folder / ".pinproj", json.dumps({"kind": project_file._KIND, "format": 2, "manufacturer": key,
                                         "notes": "", "paths": {}}).encode())
    return str(folder)


@pytest.fixture
def proj(tmp_path):
    return make(tmp_path / "proj")


def until(w, pred, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        w.drain()
        if pred():
            return True
        time.sleep(0.02)
    return False


# -- the keeper ------------------------------------------------------------------
class Loop:
    def __init__(self):
        self.fn = None

    def after(self, _ms, fn):
        self.fn = fn
        return 1

    def after_cancel(self, _t):
        self.fn = None


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]

    class T:
        time = staticmethod(time.time)
        monotonic = staticmethod(lambda: now[0])
    monkeypatch.setattr(time_keeper, "time", T)
    return now


class Keeper:
    def __init__(self, proj, take=None):
        self.taken, self.loop, self.said = [], Loop(), []

        def fake(project, why="", roots=None, **kw):
            self.taken.append(why)
            return {"id": "x"}
        self.at = (proj, "", "")
        self.k = time_keeper.TimeKeeper(self.loop, lambda: self.at, lambda t, lv: self.said.append(t), take or fake)

    def tick(self):
        self.k._tick()
        with self.k._cond:
            assert self.k._cond.wait_for(lambda: not self.k._working, 10)


def test_a_point_waits_for_quiet_and_keeps_its_distance(proj, clock):
    k = Keeper(proj)
    k.tick()
    assert len(k.taken) == 1                            # the project was opened
    k.k.poke()
    clock[0] += time_keeper.QUIET + 1
    k.tick()
    assert len(k.taken) == 1                            # too soon after the last one
    clock[0] += time_keeper.APART
    k.k.poke()
    k.tick()
    assert len(k.taken) == 1                            # still working on it
    clock[0] += time_keeper.QUIET + 1
    k.tick()
    assert len(k.taken) == 2


def test_no_point_while_a_job_runs_or_something_holds_it(proj, clock):
    k = Keeper(proj)
    k.k.set_running(True)
    k.tick()
    k.k.set_running(False)
    with k.k.pause():
        k.tick()
    assert not k.taken
    k.tick()
    assert len(k.taken) == 1


def test_closing_takes_the_last_point_and_stops(proj):
    k = Keeper(proj)
    k.k.start()
    k.k.close()
    n = len(k.taken)
    assert n and k.loop.fn is None
    k.k._tick()
    assert len(k.taken) == n


def test_a_full_disk_is_said_once_and_stops_nobody(proj):
    def full(*_a, **_k):
        raise tm.TimeMachineError("the disk is full")
    k = Keeper(proj, full)
    assert k.k.first(proj) == "" and k.k.first(proj) == ""
    assert len(k.said) == 1 and "the disk is full" in k.said[0]


def test_first_can_be_cancelled(proj):
    def slow(*_a, cancel=None, **_k):
        assert cancel()
        raise tm.Cancelled()
    with pytest.raises(tm.Cancelled):
        Keeper(proj, slow).k.first(proj, cancel=lambda: True)


# -- small things ------------------------------------------------------------------
def test_view_filters_and_an_empty_value_are_no_change(proj):
    a = tm.take(proj)
    data = staged_changes.load(proj)
    data.update(image_change_filter="All", audio={}, video={"video/a.mp4": "x"})
    staged_changes.save(proj, data)
    assert tm.changes(proj, a, tm.take(proj)) == {"videos": 1}


def test_a_mark_is_added_to_its_point(proj):
    p = tm.take(proj)
    tm.mark(proj, p["id"], "Built a.raw")
    assert [m["why"] for m in tm.point(proj, p["id"])["marks"]] == ["Built a.raw"]
    assert tm.mark(proj, "nope", "x") is None


def test_picks_from_before_going_back_are_not_offered(proj):
    history_log.record(proj, "audio  audio/idx0001.wav  replacement picked: C:/x/a.wav")
    assert not mode_log._history(proj)[0]
    history_log.record(proj, "time machine  went back to Yesterday, 12:00")
    assert mode_log._history(proj)[0]


def test_folders_are_cut_from_history_lines(tmp_path):
    p = tmp_path / "h.log"
    p.write_text("2026-12-23 10:00:00  audio  a/b.wav  replacement picked: C:\\My sounds\\x y.wav  (was: /home/me/z.wav)\n"
                 "junk\n", encoding="utf-8")
    assert [t for _w, t in shellx_timemachine.history_lines(str(p))] == [
        "audio a/b.wav replacement picked: x y.wav (was: z.wav)"]


def test_a_shared_modes_folder_is_found_for_every_maker_that_has_one(monkeypatch):
    for _cap, key in time_keeper._CAPS:
        cm = time_keeper._maker(key)
        assert callable(cm.label_for_card) and callable(cm.title_dir), key
    assert time_keeper.mode_roots("", "x") == {} == time_keeper.mode_roots("jjp", "")


# -- the window --------------------------------------------------------------------
@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_TIME_KEEPER", "1")
    monkeypatch.setattr(time_keeper, "TICK_MS", 10 ** 8)
    with web_app(tmp_path, mfr="stern") as w:
        folder = make(tmp_path / "p1")
        w.run(w.app._apply_project_folder, folder, project_file.load_anchor(folder))
        w.drain()
        assert w.call("shellx.tm_open")
        w.folder = folder
        yield w


def tm_state(w):
    return w.state("shellx").get("tm") or {}


def listed(w):
    assert until(w, lambda: tm_state(w).get("points") and not tm_state(w)["busy"]
                 and not w.state("shellx").get("job")), tm_state(w)
    return tm_state(w)["points"]


def change(w, name):
    staged_changes.save(w.folder, dict(staged_changes.load(w.folder), audio={"audio/idx0001.wav": name}))


def test_go_back_and_return(app, tmp_path):
    w = app
    listed(w)
    for n in ("a.wav", "b.wav"):
        put(tmp_path / n, n.encode())
        change(w, str(tmp_path / n))
        w.call("shellx.tm_open")
        listed(w)
    pts = listed(w)
    assert len(pts) >= 3 and pts[0]["now"] and pts[0]["what"] == ["1 sound"]
    want = pts[1]["id"]
    w.answers.append("cancel")                          # no: nothing changes
    w.call("shellx.tm_go", want)
    assert until(w, lambda: any("Go back to" in str(a) for a in w.asked) and not w.state("shellx").get("job"))
    assert staged_changes.load(w.folder)["audio"]["audio/idx0001.wav"].endswith("b.wav")
    asked = len(w.asked)
    w.answers.append("yes")
    w.call("shellx.tm_go", want)
    assert until(w, lambda: len(w.asked) > asked and staged_changes.load(w.folder).get(
        "audio", {}).get("audio/idx0001.wav", "").endswith("a.wav"))
    assert until(w, lambda: any("Before going back" in p["marks"] for p in tm_state(w).get("points", ()))
                 and not w.state("shellx").get("job"))
    back = next(p for p in listed(w) if "Before going back" in p["marks"])
    w.answers.append("yes")
    w.call("shellx.tm_go", back["id"])
    assert until(w, lambda: staged_changes.load(w.folder).get("audio", {}).get("audio/idx0001.wav", "").endswith("b.wav"))
    listed(w)


def test_off_asks_then_deletes_the_copies(app):
    w = app
    listed(w)
    w.answers.append("no")
    w.call("shellx.tm_limit", 0)
    assert tm.points(w.folder)
    w.answers.append("yes")
    w.call("shellx.tm_limit", 0)
    assert until(w, lambda: not tm.points(w.folder) and tm.limit_gb(w.folder) == 0
                 and not w.state("shellx").get("job"))
    assert w.run(w.app._undo_words, w.folder) == "It can't be undone."


def test_something_big_keeps_the_project_first(app):
    w = app
    before = len(listed(w))
    change(w, "C:/x/new.wav")
    assert w.run(w.app._keep_first, w.folder) is True
    assert len(tm.points(w.folder)) == before + 1
    assert w.run(w.app._undo_words, w.folder) == "You can take it back in Project > Change history."


def test_cancel_while_keeping_stops_the_action(app, monkeypatch):
    w = app
    listed(w)

    def first(*_a, cancel=None, **_k):
        end = time.time() + 20
        while time.time() < end and not cancel():
            time.sleep(0.02)
        raise tm.Cancelled()
    monkeypatch.setattr(w.app._keeper, "first", first)
    got = []
    t = threading.Thread(target=lambda: got.append(w.run(w.app._keep_first, w.folder)))
    t.start()
    assert until(w, lambda: w.state("shellx").get("job"))
    w.call("shellx.job_cancel", w.state("shellx")["job"]["id"])
    t.join(20)
    assert got == [False] and not w.state("shellx").get("job")


def test_a_build_started_while_going_back_runs_says_to_wait(app):
    w = app
    svc = w.run(lambda: w.window.service("shellx"))
    asked = len(w.asked)
    w.run(lambda: svc.set(job={"id": 99, "title": "Change history", "frac": 0.0, "detail": "", "text": ""}))
    try:
        assert w.run(w.app._keep_first, w.folder) is False
    finally:
        w.run(lambda: svc.set(job=None))
    assert len(w.asked) == asked + 1 and "Wait for the running job" in str(w.asked[-1])


def test_every_tab_drops_what_it_holds(app):
    w = app
    names = [n for n in ("vmodes", "lights", "attract", "color", "text", "defaults", "audio", "modes", "scenes", "write")
             if w.window.service(n) is not None]
    assert "audio" in names and "text" in names
    for n in names:
        w.run(w.window.service(n).forget_project)


def test_an_interrupted_going_back_is_put_right_on_open(app, monkeypatch):
    seen = []
    monkeypatch.setattr(tm, "unfinished", lambda f: not seen)
    monkeypatch.setattr(tm, "recover", lambda f: seen.append(f) or True)
    app.run(app.app._recover_project, app.folder)
    assert seen == [app.folder]
