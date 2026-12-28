"""PAD-2596: a second page of the game's real service menu comes off the game that read the first."""
import json
import os
import queue
import re
import subprocess
import sys

import pytest

from tests.test_webui_emulate import _lines, _svc, _wait, web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "spike2_emu")


@pytest.fixture
def MW(monkeypatch):
    monkeypatch.syspath_prepend(RIG)
    import menuwalk
    return menuwalk


# ---------------------------------------------------------------- the walk
WIDE, HIGH = 40, 100


class FakeGame:
    """A menu: attract, a first screen, then lists of eight rows inside each other. *faults* maps the number of a press
    to what goes wrong with it: "lost", "unseen" (the shim never showed it), "double" or a hold in seconds."""

    def __init__(self, MW, faults=()):
        self.MW, self.faults = MW, dict(faults)
        self.where, self.n, self.credits, self.t = None, 0, 0, 0
        self.png, self.speeds, self.presses = "", [], []

    def alive(self):
        return True

    def sleep(self, secs):
        self.t += secs

    def speed(self, k):
        self.speeds.append(k)

    def _do(self, sw):
        if sw == 25:
            self.where = () if self.where is None else self.where + (0,)
        elif sw == 28:
            if self.where is None:
                self.credits += 1
            else:                       # the main menu goes straight to attract
                self.where = self.where[:-1] if len(self.where) > 1 else None
        elif self.where:
            self.where = self.where[:-1] + ((self.where[-1] + (1 if sw == 26 else -1)) % 8,)

    def press(self, sw):
        self.n += 1
        self.presses.append(sw)
        fault = self.faults.get(self.n)
        if fault == "unseen":
            return 0.0
        if fault != "lost":
            self._do(sw)
        if fault == "double":
            self._do(sw)
        return fault if isinstance(fault, float) else 0.09

    def frame(self):
        self.t += 0.3
        dots = [0] * (WIDE * HIGH)
        if self.where is None:                          # attract: bright, and moving
            dots = [765] * len(dots)
            dots[int(self.t * 10) % 50] = 0
        elif not self.where:
            dots[:400] = [300] * 400
        else:                                           # a page's own title, a dim list, the row picked
            title = 1 + len(self.where) * 5 + sum(v * 8 ** k for k, v in enumerate(self.where[:-1])) % 37
            for y in range(12):
                dots[y * WIDE + title % 30:y * WIDE + title % 30 + 10] = [600 if y % 2 else 300] * 10
            for k in range(8):
                y = 20 + k * 8
                dots[y * WIDE:y * WIDE + 12] = [700 if k == self.where[-1] else 200] * 12
            y = 20 + self.where[-1] * 8                 # and it blinks
            dots[(y + 1) * WIDE:(y + 1) * WIDE + 10] = [500 * (int(self.t * 3) % 2)] * 10
        f = self.MW.Frame(dots)
        f.wide = WIDE
        return f


STEPS = "25 w2 25 w2 26 26 26 26 25 w1.5 26 26 25 w1".split()
THERE = (4, 2, 0)


def _walker(MW, faults=()):
    g = FakeGame(MW, faults)
    w = MW.Walker(g, lambda text: said.append(text))
    said = w.said = []
    w.shots = []
    w.shot = lambda png: w.shots.append(g.where)
    return g, w


def test_a_games_first_read_walks_twice_and_the_next_ones_once(MW):
    g, w = _walker(MW)
    assert w.read("a.png", STEPS) == "" and w.shots == [THERE]
    first = g.n
    assert w.out() and g.where is None and g.credits == 0
    n = g.n
    assert w.read("b.png", STEPS + ["26", "26"]) == "" and w.shots[-1] == (4, 2, 2)
    assert g.n - n < first
    assert w.out() and g.credits == 0


@pytest.mark.parametrize("press", range(1, 11))
@pytest.mark.parametrize("fault", ["lost", "unseen", "double", 0.4])
def test_a_press_gone_wrong_never_gives_another_page(MW, press, fault):
    if fault == "lost" and press == 1:
        pytest.skip("attract moves by itself: only the shim can say the press was not seen")
    g, w = _walker(MW, {press: fault})
    assert w.read("a.png", STEPS) == "" and w.shots == [THERE]
    assert w.out() and g.where is None


@pytest.mark.parametrize("fault", ["double", 0.4])
@pytest.mark.parametrize("press", [2, 4, 8])
def test_a_later_read_notices_too_and_walks_again(MW, press, fault):
    g, w = _walker(MW)
    assert w.read("a.png", STEPS) == "" and w.out()
    g.faults = {g.n + press: fault}
    assert w.read("b.png", STEPS) == "" and w.shots[-1] == THERE
    assert w.out() and g.where is None


def test_a_walk_that_never_works_says_so_and_slows_down(MW):
    g, w = _walker(MW, {n: 0.5 for n in range(1, 500)})
    why = w.read("a.png", STEPS)
    assert "could not be walked" in why and "held 500 ms" in why and not w.shots
    assert g.speeds == list(MW.WALK_SPEEDS)


def test_a_small_step_is_a_step_and_a_blink_is_not(MW):
    def frame(lines, dots=8):
        f = MW.Frame([0] * (WIDE * HIGH))
        f.wide = WIDE
        for y in lines:
            f[y * WIDE:y * WIDE + dots] = [600] * dots
        return f
    still = frame([])
    assert not MW.moved(still, frame([30, 31, 32]))         # one line of text: it blinks
    assert MW.moved(still, frame([30, 45, 46]))             # as many dots, on two rows
    assert MW.moved(still, frame(range(30, 38), 12))        # a lot of one line


# ---------------------------------------------------------------- the waiting
class FakeWalkGame(FakeGame):
    gone = False

    def alive(self):
        return not self.gone


def _serve(MW, monkeypatch, asks, idle=0.2, faults=()):
    g = FakeWalkGame(MW, faults)
    monkeypatch.setattr(MW.Walker, "shot", lambda self, png: None)
    lines, said = queue.Queue(), []
    for a in asks:
        lines.put(a)
    rc = MW.serve(g, {"png": "a.png", "steps": STEPS}, lines, idle, said.append)
    return g, rc, said


def test_the_game_answers_each_page_asked_and_waits_at_real_speed(MW, monkeypatch):
    ask = json.dumps({"png": "b.png", "steps": STEPS + ["26"]}) + "\n"
    g, rc, said = _serve(MW, monkeypatch, [ask, "\n", ask, None])
    assert rc == 0 and said == ["SHOT ok"] * 3
    assert g.speeds[-1] == MW.WAIT_SPEED == 1.0 and g.where is None and g.credits == 0


def test_it_stops_by_itself_and_a_plain_read_does_not_wait(MW, monkeypatch):
    assert _serve(MW, monkeypatch, [])[1:] == (0, ["SHOT ok"])
    assert _serve(MW, monkeypatch, ["never read"], idle=0)[1:] == (0, ["SHOT ok"])


def test_steps_that_are_not_steps_are_refused_and_the_game_goes_on(MW, monkeypatch):
    bad = json.dumps({"png": "b.png", "steps": ["25; rm"]})
    _g, rc, said = _serve(MW, monkeypatch, [bad, json.dumps({"png": "c.png", "steps": STEPS}), None])
    assert rc == 0 and [s[:9] for s in said] == ["SHOT ok", "SHOT fail", "SHOT ok"]


# ---------------------------------------------------------------- the rig's side
def test_the_saved_boot_does_not_depend_on_the_read(MW):
    import importlib
    ws = importlib.import_module("warmstart")
    assert {"PAD_MENUSHOT_GAME", "PAD_MENUSHOT_WAIT"} <= set(ws.IGNORED) or \
        {"MENUSHOT_GAME", "MENUSHOT_WAIT"} <= set(ws.IGNORED)


def test_menushot_presses_nothing_while_the_boot_is_being_saved():
    sh = open(os.path.join(RIG, "menushot.sh"), encoding="utf-8").read()
    assert not re.search(r"export[^\n]*PAD_SHOW_WAIT", sh)      # it would make every saved boot unfit
    assert sh.index("job_wait_attract") < sh.index("'warmstart.py keep'") < sh.index("menuwalk.py\" \"$OUT\"")


def test_a_killed_app_does_not_leave_its_hidden_game():
    sh = open(os.path.join(RIG, "menushot.sh"), encoding="utf-8").read()
    guard = sh[sh.index("setsid bash -c"):]
    assert sh.index("job_boot 60") < sh.index("setsid bash -c") < sh.index("job_wait_attract")
    assert "killgame.sh" in guard and '$$ "$JOB_WPID" "$RIG"' in guard


# ---------------------------------------------------------------- the app's side
#: a stand-in for menushot.sh: writes the picture it is asked for, says so, waits
RUN = r"""
import json, sys
def shot(png):
    open(png, "w").write("x"); print("SHOT ok", flush=True)
print("[menuwalk] hello", flush=True)
shot(sys.argv[1])
for line in sys.stdin:
    job = json.loads(line)
    if "die" in job["steps"]:
        break
    if "bad" in job["steps"]:
        print("SHOT fail no such page", flush=True)
    else:
        shot(job["png"])
"""


@pytest.fixture
def shots(tmp_path, monkeypatch):
    """(web app, Emulate tab, menu_shot(steps), the runs started)."""
    from pinball_decryptor.webui import emulate_menushot as EM
    card, project = tmp_path / "godzilla_le-1_17_0.raw", tmp_path / "project"
    card.write_bytes(b"card")
    project.mkdir()
    runs, real = [], subprocess.Popen
    monkeypatch.setattr(EM.rig, "rig_available", lambda *a, **k: True)
    monkeypatch.setattr(EM.rig, "wsl_path", lambda p: p)
    monkeypatch.setattr(EM.rig, "menushot_cmd", lambda args, env: [args[1], env])
    monkeypatch.setattr(EM.rig, "assets_fingerprint", lambda p: sorted(os.listdir(p)))
    from pinball_decryptor.core import rigslot
    monkeypatch.setattr(rigslot, "claim_for_run", lambda *a, **k: 1)
    with web_app(tmp_path / "app", mfr="stern") as w:
        svc = _svc(w)

        def popen(cmd, **kw):
            p = real([sys.executable, "-c", RUN, cmd[0]], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                     stderr=subprocess.STDOUT)
            p.env = cmd[1]
            runs.append(p)
            return p
        monkeypatch.setattr(svc, "_popen", popen)
        monkeypatch.setattr(svc, "_no_rig", lambda: False)
        monkeypatch.setattr(svc, "_rig_layer_up", lambda: True)
        monkeypatch.setattr(svc, "_stage_pending", lambda assets: True)
        monkeypatch.setattr(svc, "_prepare_overrides", lambda *a, **k: ["PAD_OVERRIDE_DIR=/x"])

        def shot(*steps, name="p.png"):
            return svc.menu_shot(str(card), str(project), list(steps) or ["25"], str(tmp_path / name))
        yield w, svc, shot, runs, project
        for p in runs:
            if p.poll() is None:
                p.kill()


def test_the_second_page_starts_nothing(shots):
    w, svc, shot, runs, _project = shots
    assert shot() == "" and shot("25", "26", name="q.png") == ""
    assert len(runs) == 1 and runs[0].poll() is None
    assert {"PAD_HIDDEN=1", "PAD_AUDIO=0", "PAD_PLAYFIELD=0"} <= set(runs[0].env)
    assert not [e for e in runs[0].env if e.startswith(("PAD_WARM=", "PAD_SPEED=", "PAD_SELECT=1"))]
    svc._menu_end()
    assert runs[0].wait(10) == 0


def test_a_changed_project_starts_the_game_again(shots):
    _w, _svc_, shot, runs, project = shots
    assert shot() == ""
    (project / "edited.txt").write_text("x")
    assert shot(name="q.png") == ""
    assert len(runs) == 2 and runs[0].poll() is not None and runs[1].poll() is None


@pytest.mark.parametrize("steps", ["die", "bad"])
def test_a_game_that_cannot_show_the_page_is_started_again(shots, steps):
    _w, _svc_, shot, runs, _project = shots
    assert shot() == ""
    assert shot(steps, name="q.png") == ""
    assert len(runs) == 2 and runs[0].wait(10) is not None


def test_the_waiting_game_is_not_the_tabs_game(shots):
    w, svc, shot, runs, _project = shots
    assert shot() == "" and svc._menu_up()
    s = w.state("emulate")
    assert s["run_btn"]["mode"] == "start"
    svc.menu_run_end()
    _wait(w, lambda: runs[0].poll() is not None and not svc._menu_up())


def test_unticking_the_real_menu_ends_it(shots):
    w, svc, shot, runs, _project = shots
    w.call("svcmenu.set_real", True)
    assert shot() == ""
    w.call("svcmenu.set_real", False)
    _wait(w, lambda: runs[0].poll() is not None)


def test_closing_the_app_ends_it(shots):
    _w, svc, shot, runs, _project = shots
    assert shot() == ""
    svc.shutdown_sync()
    assert runs[0].wait(10) is not None and not svc._menu_up()


def test_a_start_while_a_page_is_read_is_refused_and_says_why(shots):
    w, svc, shot, runs, project = shots
    svc._menushot = True
    try:
        assert "busy" in shot()
        svc.emulate_card_var.set(str(project.parent / "godzilla_le-1_17_0.raw"))
        w.run(svc.start)
        _wait(w, lambda: any("Start when it is done" in ln for ln in _lines(w)))
    finally:
        svc._menushot = False
    assert not runs


def test_a_kept_picture_is_of_the_project_as_it_is_now(tmp_path):
    from pinball_decryptor.webui.tabs.svcmenu import ServiceMenuTab
    a = ServiceMenuTab._real_stamp(str(tmp_path), {"on": ["x"]})
    assert a == ServiceMenuTab._real_stamp(str(tmp_path), {"on": ["x"]})
    assert a != ServiceMenuTab._real_stamp(str(tmp_path), {"on": ["x", "y"]})
