"""PAD-2819: a Refresh button for a window that stopped responding.  Calls have a port of their own, so that paused players
cannot hold them up; and the app says whether its own thread still answers, and can be restarted when it does not."""
import http.client
import json
import os
import pathlib
import sys
import threading
import time
import types

import pytest

from pinball_decryptor.core import session_log
from pinball_decryptor.webui import devreload, host, refresh, server, winbrand
from pinball_decryptor.webui.context import Context


@pytest.fixture
def pad(monkeypatch, tmp_path):
    monkeypatch.setattr(session_log, "LOG_DIR_OVERRIDE", str(tmp_path / "logs"))
    ctx = Context()
    ctx.loop.start()
    ctx.registry.register("t.echo", lambda v: v)
    web = server.WebServer(ctx)
    web.start()
    hold = threading.Event()
    yield types.SimpleNamespace(ctx=ctx, web=web, hold=hold, calls=web._httpd.calls_port)
    hold.set()
    web.stop()
    ctx.loop.stop()


def ask(port, method, path, body=None, origin=None, token=True, ctx=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request(method, path + ("?t=" + ctx.token if token else ""), None if body is None else json.dumps(body),
              {"Origin": origin} if origin else {})
    r = c.getresponse()
    text = r.read()
    c.close()
    return r.status, dict(r.getheaders()), text


def log_text():
    session_log.flush()
    p = session_log.log_path()
    return pathlib.Path(p).read_text(encoding="utf-8") if os.path.exists(p) else ""


def test_calls_have_a_port_of_their_own_and_the_page_is_told(pad):
    assert pad.calls and pad.calls != pad.web.port
    assert b"window.__padCalls = %d;" % pad.calls in ask(pad.web.port, "GET", "/", ctx=pad.ctx)[2]
    status, _h, text = ask(pad.calls, "POST", "/api", {"m": "t.echo", "a": [7]}, ctx=pad.ctx)
    assert (status, json.loads(text)) == (200, {"ok": True, "r": 7})


def test_only_the_apps_own_page_may_read_an_answer(pad):
    def allowed(port, origin):
        return ask(port, "GET", "/api/here", origin=origin, ctx=pad.ctx)[1].get("Access-Control-Allow-Origin")
    page = "http://127.0.0.1:%d" % pad.web.port
    assert allowed(pad.calls, page) == page
    for other in ("http://127.0.0.1:%d" % pad.calls, "http://evil.example", "null", None):
        assert allowed(pad.calls, other) is None
    assert allowed(pad.web.port, page) is None
    assert ask(pad.calls, "GET", "/api/here", token=False, ctx=pad.ctx)[0] == 403
    assert ask(pad.calls, "POST", "/api/restart", {}, token=False, ctx=pad.ctx)[0] == 403


def test_a_server_made_by_hand_has_no_second_port(pad):
    srv = server._Server(("127.0.0.1", 0), server._Handler)
    assert srv.calls_port == srv.page_port == 0
    srv.server_close()


def test_no_second_port_is_no_reason_not_to_start(monkeypatch):
    real, made = server._Server, []

    def one(*a):
        if made:
            raise OSError("no port")
        made.append(real(*a))
        return made[0]
    monkeypatch.setattr(server, "_Server", one)
    web = server.WebServer(types.SimpleNamespace(token="t"))
    web.start()
    assert web.port and made[0].calls_port == 0
    web.stop()


def test_refresh_says_whether_the_app_answers_and_logs_what_it_is_stuck_on(pad, monkeypatch):
    monkeypatch.setattr(refresh, "ANSWER_S", 0.3)
    monkeypatch.setattr(refresh.check, "__defaults__", (True,))
    monkeypatch.setattr(refresh.answers, "__defaults__", (0.3,))

    def go(body):
        return json.loads(ask(pad.web.port, "POST", "/api/refresh", body, ctx=pad.ctx)[2])
    assert go({"first": True}) == {"ok": True, "loop": True, "running": False}

    def a_long_job():
        pad.hold.wait(20)
    pad.ctx.store.set("shell", running=True)
    pad.ctx.registry.register("t.long", a_long_job)
    threading.Thread(target=pad.ctx.registry.call, args=("t.long",), daemon=True).start()
    time.sleep(0.1)
    assert go({"first": True}) == {"ok": True, "loop": False, "running": True}
    said = log_text()
    assert "waiting: t.long (0 s)" in said and " a_long_job" in said
    assert os.path.dirname(refresh._PKG) not in said            # no folders of the user's
    go({})
    assert log_text() == said                                   # asked again by the page: not said again
    pad.hold.set()
    time.sleep(0.2)
    assert go({})["loop"] is True and pad.ctx.registry.waiting() == []


class _Host:
    def __init__(self):
        self.quits = 0

    def quit(self):
        self.quits += 1


def test_a_stuck_app_is_given_little_time_and_one_that_answers_its_usual_close(pad):
    pad.ctx.host, pad.ctx.app = _Host(), types.SimpleNamespace(_save_session_state=lambda: None)
    for stuck, close, end in ((False, 60, 75), (True, 3, 15)):
        r = refresh.Restart(pad.ctx, stuck)
        assert (r.close_s, r.end_s) == (close, end) and r.end_s > r.close_s


def test_restart_starts_one_new_pad_even_when_the_old_one_will_not_go(pad, monkeypatch):
    saved, started, ended = [], [], threading.Event()
    pad.ctx.host, pad.ctx.app = _Host(), types.SimpleNamespace(_save_session_state=lambda: saved.append(1))
    monkeypatch.setattr(refresh, "STUCK_END_S", 0.4)
    r = refresh.Restart(pad.ctx, True, start=lambda: started.append(1), end=lambda code: ended.set())
    r.go()
    assert ended.wait(5)
    r.start_once()                                              # host.main gets there too
    assert (saved, started, pad.ctx.host.quits) == ([1], [1], 1)


def test_restart_is_asked_for_twice_and_done_once(pad, monkeypatch):
    went = []
    monkeypatch.setattr(refresh.Restart, "go", lambda self: went.append(self.stuck))
    assert refresh.restart(pad.ctx) is False                    # nothing to restart yet
    pad.ctx.host, pad.ctx.app = _Host(), object()
    assert refresh.restart(pad.ctx) is True
    assert refresh.restart(pad.ctx) is True
    assert went == [False] * len(went) and len(went) == 1


def test_closing_for_a_restart_does_not_wait_a_minute_for_a_stuck_app(pad):
    pad.ctx.app = types.SimpleNamespace(_on_close=lambda: None)
    pad.ctx.restart = types.SimpleNamespace(close_s=0.2)
    pad.ctx.loop.post(pad.hold.wait, 20)
    t = time.monotonic()
    host._close_app(pad.ctx)
    assert time.monotonic() - t < 3


@pytest.mark.parametrize("platform, frozen, want", [
    ("win32", False, ["wscript.exe", "launcher.vbs"]),
    ("darwin", True, ["open", "-n", "PAD.app"]),
    ("linux", True, ["PAD.AppImage"]),
    ("linux", False, None),
    ("darwin", False, None),
])
def test_what_starts_pad_again(monkeypatch, tmp_path, platform, frozen, want):
    from pinball_decryptor.core import elevated_flash, updater
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(sys, "frozen", frozen, raising=False)
    (tmp_path / "launcher.vbs").write_text("")
    monkeypatch.setattr(winbrand, "_APP_DIR", tmp_path)
    monkeypatch.setattr(updater, "macos_app_bundle", lambda: "/Applications/PAD.app")
    monkeypatch.setattr(elevated_flash, "_appimage_path", lambda: "/home/me/PAD.AppImage")
    got = refresh.command()
    assert (got and [os.path.basename(x) for x in got]) == want


def test_a_windows_checkout_is_started_the_developers_way(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(winbrand, "_APP_DIR", tmp_path)
    asked = []
    monkeypatch.setattr(devreload, "relaunch", lambda: asked.append(1))
    assert refresh.command() is None
    refresh.start_again()
    assert asked == [1]


def test_the_page_calls_on_the_port_and_lets_the_players_go_before_it_reloads():
    js = os.path.join(server.STATIC_DIR, "js")
    with open(os.path.join(js, "core", "refresh.js"), encoding="utf-8") as f:
        text = f.read()
    body = text[text.index("export async function refresh()"):]
    order = [body.index(x) for x in ("sendTyped()", "disconnect()", "letGo(el)", "window.stop()", '"/api/refresh"', "location.reload()")]
    assert order == sorted(order)
    typed = text[text.index("async function sendTyped()"):text.index("export async function refresh()")]
    order = [typed.index("at.blur()"), typed.index("sendUnsent()"), typed.rindex("underway")]
    assert order == sorted(order)               # F5 leaves the field first, and its save is waited for
    with open(os.path.join(server.STATIC_DIR, "index.html"), encoding="utf-8") as f:
        html = f.read()
    assert html.index(server.CALLS_MARKER) < html.index("/static/js/main.js")
