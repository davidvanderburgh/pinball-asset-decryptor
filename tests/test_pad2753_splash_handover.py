"""PAD-2753: one animation from the update window to the new version.

David: "The 'App updating window' should go away once the new app version
window is present and drawn on the screen and the animation can continue
there.  right now it is starting its own animation so it doesn't look well
choreographed".

The update window (core/update_splash) leaves its room for the new version's
loading screen (arcade/bounce.js), which opens on it, asks for the ball
once it is drawn and closes the update window when the ball runs there
(webui/splash_handover)."""

import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

from pinball_decryptor.core import update_splash as sp
from pinball_decryptor.webui import splash_handover as so
from pinball_decryptor.webui.context import Context
from tests.test_pad2541_arcade import _node, _read


@pytest.fixture
def up(monkeypatch, tmp_path):
    """A splash window that is up, its files in *tmp_path*; the list of the
    closes it was sent."""
    posted = []
    monkeypatch.setattr(sp.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(sp, "find_window", lambda title=None: 77)
    monkeypatch.setattr(sp, "_post_close",
                        lambda hwnd: posted.append(hwnd) or True)
    monkeypatch.setattr(sp, "window_rect",
                        lambda pid=None, inside=False: (10, 20, 800, 500))
    return posted


def _said(title=sp.SPLASH_TITLE):
    with open(sp.target_path(title)) as f:
        return f.read()


# ------------------------------------------------------------ the update window
def test_a_starting_splash_leaves_the_room_it_shows(monkeypatch, tmp_path):
    monkeypatch.setattr(sp.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(sp, "find_window", lambda title=None: 0)
    seen = []
    ok, _ = sp.start_splash("9.9.9", platform="win32", from_rect=(1, 2, 3, 4),
                            popen=lambda args, **k: seen.append(args[-1]))
    assert ok
    assert sp.carry_room() is None                       # no window up
    monkeypatch.setattr(sp, "find_window", lambda title=None: 77)
    room = sp.carry_room()
    assert room["look"] == sp.look_for("9.9.9")
    with open(seen[0], encoding="utf-8-sig") as f:
        script = f.read()
    # the very same parts as in the window's own script
    for p in room["parts"] + room["lamps"]:
        assert "x = %s; y = %s;" % (sp._psn(p["x"]), sp._psn(p["y"])) in script
    assert "$S.x = %s;" % sp._psn(room["ball"]["x"]) in script


def test_a_room_that_makes_no_sense_or_is_old_is_not_carried(up):
    path = sp.room_path()
    assert sp.carry_room() is None                       # an older splash
    good = sp.room_data("sea", sp.room_layout(4))
    for text in ("", "[]", "{}", json.dumps(dict(good, look="nope")),
                 json.dumps(dict(good, w=0))):
        with open(path, "w") as f:
            f.write(text)
        assert sp.carry_room() is None
    with open(path, "w") as f:
        json.dump(good, f)
    assert sp.carry_room() == json.loads(json.dumps(good))
    old = time.time() - sp.CLOSE_AFTER - 600
    os.utime(path, (old, old))
    assert sp.carry_room() is None


def test_the_ball_comes_back_from_the_splash(up):
    def splash():
        while not up:
            time.sleep(0.01)
        assert _said() == "10 20 800 500 1"              # the fifth: carry on
        with open(sp.ball_path() + ".new", "w") as f:
            f.write('{"x": 5}')
        os.replace(sp.ball_path() + ".new", sp.ball_path())
    t = threading.Thread(target=splash)
    t.start()
    assert sp.hand_over(wait=5) == {"x": 5}
    t.join()
    assert up == [77] and not os.path.exists(sp.ball_path())
    assert sp.let_go() and up == [77, 77]


def test_nothing_to_take_over_never_holds_the_page_up(up, monkeypatch):
    t0 = time.time()
    assert sp.hand_over(wait=0.2) is None                # it never says
    assert time.time() - t0 < 2
    # no window to grow onto: closed the plain way
    monkeypatch.setattr(sp, "window_rect", lambda pid=None, inside=False: None)
    monkeypatch.setattr(sp, "dismiss", lambda title: up.append("plain"))
    assert sp.hand_over() is None and up == [77, "plain"]
    monkeypatch.setattr(sp, "find_window", lambda title=None: 0)
    assert sp.hand_over() is None and not sp.let_go()


def test_a_plain_dismiss_still_says_four_numbers(up):
    """A splash of 2.244 to 2.246 reads exactly four."""
    assert sp.dismiss()
    assert _said() == "10 20 800 500"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell/WPF")
def test_the_real_splash_hands_its_ball_over():
    title = "PAD-2753 test splash %d" % os.getpid()
    ok, proc = sp.start_splash("9.9.9", title=title, seed=5)
    assert ok, proc
    try:
        end = time.time() + 30
        while time.time() < end and not sp.find_window(title):
            time.sleep(0.05)
        room = sp.carry_room(title)
        assert room
        time.sleep(1.0)
        ball = sp.hand_over(title, rect=(200, 200, 700, 450), wait=5)
        # None where Windows draws without a graphics card: it fades instead
        if ball is not None:
            assert abs(time.time() * 1000 - ball["utc"]) < 2000
            assert 0 <= ball["x"] <= room["w"] and 0 <= ball["y"] <= room["h"]
            assert abs(ball["vx"] ** 2 + ball["vy"] ** 2 - 1) < 0.01
            assert len(ball["parts"]) == len(room["parts"])
            assert len(ball["lamps"]) == len(room["lamps"])
            assert len(ball["trail"]) == 8
            sp.let_go(title)
        proc.wait(10)
        assert proc.returncode == 0
        for path in (sp.room_path(title), sp.target_path(title)):
            assert not os.path.exists(path)
    finally:
        if proc.poll() is None:
            proc.kill()


# ------------------------------------------------------------ once per run
@pytest.fixture
def calls(monkeypatch):
    got = []
    monkeypatch.setattr(sp, "find_window", lambda title=None: 77)
    monkeypatch.setattr(sp, "dismiss", lambda *a, **k: got.append("plain"))
    monkeypatch.setattr(sp, "hand_over",
                        lambda *a, **k: got.append("carry") or {"x": 1})
    monkeypatch.setattr(sp, "let_go", lambda *a, **k: got.append("go"))
    return got


def test_the_update_window_is_asked_once(calls, monkeypatch):
    """A second ask closes it at once, in the middle of its last move."""
    monkeypatch.setattr(so, "FALLBACK_AFTER", 0.1)
    s = so.SplashHandover()
    s.page_seen()
    assert s.step({"step": "drawn", "carry": True})["ball"] == {"x": 1}
    s.step({"step": "drawn"})
    s.page_seen()
    s.step({"step": "taken"})
    s.step({"step": "taken"})
    time.sleep(0.3)
    assert calls == ["carry", "go"]


def test_taken_without_a_hand_over_closes_nothing(calls):
    s = so.SplashHandover()
    assert s.step({"step": "drawn"}) == {"ok": True, "ball": None}
    s.step({"step": "taken"})
    s.step("nonsense")
    assert calls == ["plain"]


def test_a_loading_screen_that_never_speaks_up_still_closes_it(calls,
                                                               monkeypatch):
    monkeypatch.setattr(so, "FALLBACK_AFTER", 0.05)
    s = so.SplashHandover()
    s.page_seen()
    end = time.time() + 5
    while time.time() < end and not calls:
        time.sleep(0.02)
    assert calls == ["plain"]
    assert s.step({"step": "drawn", "carry": True})["ball"] is None


def test_the_app_still_being_made_does_not_keep_the_window_up(calls,
                                                              monkeypatch):
    """The cause: the splash was told to go only after the wait for the
    App, and played beside the loading screen until then."""
    monkeypatch.setattr(so, "FALLBACK_AFTER", 0.05)
    ctx = Context()
    ctx.building = threading.Event()
    t = threading.Thread(target=ctx.state_snapshot, daemon=True)
    try:
        t.start()
        end = time.time() + 5
        while time.time() < end and not calls:
            time.sleep(0.02)
        assert calls == ["plain"] and t.is_alive()
    finally:
        ctx.building.set()
        t.join(5)
        ctx.loop.stop()


# ------------------------------------------------------------ the page
def test_the_page_comes_with_the_room_only_when_there_is_one(monkeypatch):
    html = _read("index.html")
    assert html.count(so.MARKER) == 1
    room = dict(sp.room_data("sea", sp.room_layout(4)), odd="</script>")
    monkeypatch.setattr(sp, "carry_room", lambda *a: room)
    s = so.SplashHandover()
    page = s.page(html)
    assert so.MARKER not in page
    data = re.search(r"window\.padRoom = (.*?); document", page).group(1)
    assert "<" not in data and json.loads(data) == json.loads(json.dumps(room))
    monkeypatch.setattr(sp, "dismiss", lambda *a, **k: True)
    s.step({"step": "drawn"})
    assert "padRoom" not in s.page(html)                 # a reload, later
    monkeypatch.setattr(sp, "carry_room", lambda *a: None)
    assert "padRoom" not in so.SplashHandover().page(html)


def test_the_server_wants_the_token_for_it(calls):
    from pinball_decryptor.webui.server import WebServer
    ctx = Context()
    server = WebServer(ctx)
    server.start()

    def ask(token):
        r = urllib.request.Request(
            "http://127.0.0.1:%d/api/splash" % server.port,
            data=b'{"step":"drawn","carry":true}',
            headers={"X-PAD-Token": token,
                     "Content-Type": "application/json"})
        with urllib.request.urlopen(r, timeout=10) as f:
            return json.load(f)
    try:
        with pytest.raises(urllib.error.HTTPError):
            ask("wrong")
        assert calls == []
        assert ask(ctx.token) == {"ok": True, "ball": {"x": 1}}
    finally:
        server.stop()
        ctx.loop.stop()


# ------------------------------------------------------------ the ball in the loading screen
def _rooms(n):
    return json.dumps([sp.room_data("sea", sp.room_layout(i))
                       for i in range(n)])


def test_the_loading_screen_goes_on_from_where_the_ball_was():
    got = _node("""
      const d = %s[0], r = new B.Room(d.w, d.h, 1, d);
      r.take({ time: 20, kick: 0, tone: 2, x: 100, y: 50, vx: 0.6, vy: 0.8, parts: d.parts.map(() => 19.95), lamps: d.lamps.map(() => 3),
        trail: Array.from({ length: 8 }, (_, i) => [93 + i, 43 + i]), sparks: [[1, 2, 3, 4, 20.5, 1]] }, 0);
      out({ parts: r.parts.map((p) => [p.kind, p.x, p.y, p.tone, p.t]), ball: r.ball, time: r.time, speed: r.speed, trail: r.trail.at(-1),
        solid: r.parts.every((p) => p.solid), sparks: r.sparks.length, lamps: r.lamps.length });""" % _rooms(1))
    room = sp.room_data("sea", sp.room_layout(0))
    assert got["parts"] == [[p["kind"], p["x"], p["y"], p["tone"], 19.95]
                            for p in room["parts"]]
    assert got["ball"] == {"x": 100, "y": 50, "vx": 0.6, "vy": 0.8}
    assert got["time"] == 20 and got["speed"] == room["speed"]
    assert got["trail"] == [100, 50] and got["solid"]
    assert got["sparks"] == 1 and got["lamps"] == len(room["lamps"])


def test_the_carried_ball_stays_in_sight_in_every_window_shape():
    """The room covers the window, so part of it is cut off: the walls move
    in to the window's edges, and the ball never sticks there."""
    got = _node("""
      const bad = [];
      for (const [n, d] of %s.entries()) for (const asp of [1, 1.3, 1.54, 1.9, 2.6]) {
        const r = new B.Room(d.w, d.h, n + 1, d), px = Math.max(asp / d.w, 1 / d.h), ox = (asp / px - d.w) / 2, oy = (1 / px - d.h) / 2;
        r.take({ time: 9, kick: 0, tone: 0, ...d.ball, parts: d.parts.map(() => -9), lamps: d.lamps.map(() => -9), trail: Array(8).fill([d.ball.x, d.ball.y]), sparks: [] }, 0.08);
        r.near = [-ox, -oy, d.w + ox, d.h + oy]; r.wall();
        let lost = 0, stuck = 0, x = 0, y = 0;
        for (let i = 0; i < 60 * 12; i++) { r.run(1 / 60); const b = r.ball, [x0, y0, x1, y1] = r.near;
          if (i > 90 && !(b.x > x0 + 6.9 && b.x < x1 - 6.9 && b.y > y0 + 6.9 && b.y < y1 - 6.9)) lost++;
          if (i %% 30 === 0) { if (Math.hypot(b.x - x, b.y - y) < 1.5) stuck++; x = b.x; y = b.y; } }
        if (lost || stuck > 3) bad.push([n, asp, lost, stuck]); }
      out(bad);""" % _rooms(8))
    assert got == []


def test_the_app_waits_for_the_ball_but_not_for_ever():
    boot, field = _read("js", "core", "pageboot.js"), _read(
        "js", "arcade", "bootfield.js")
    assert "el.handover.then(leave)" in boot
    assert "setTimeout(done, 2500)" in field
    # the floor of the window it comes from is the floor it lands on
    assert '"#0d0f12"' in _read("js", "arcade", "bounce.js")
    assert 'Background="#0D0F12"' in sp._SPLASH_SCRIPT
