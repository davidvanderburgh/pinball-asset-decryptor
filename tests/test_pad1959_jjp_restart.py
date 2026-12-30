"""PAD-1959: Restart game on the JJP emulator.

David: "JJP emulator add "reset" button. Like we do for spike 2 games so i
don't have to turn off the emulator and start it again."

The tab's Restart game runs restartgame.sh, which asks run_game.sh's own loop
to start ./game again (display, boards, sound and key stay up); a run that
cannot take it is stopped and started again.  The playfield window has the
same button, by a request file as its Stop emulator.
"""
import json
import os
import shutil
import subprocess
import sys

import pytest

from tests.webui_harness import web_app
from tests.test_webui_emulate_jjp import NS, RUNNING, _svc, _wait, _log_text

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "jjp_emu")


class _Done:
    def __init__(self, rc, out=b""):
        self.returncode, self.stdout = rc, out


@pytest.fixture
def live(monkeypatch):
    """The rig present and switched on, every rig command recorded instead
    of run; restartgame.sh answers with ``live.rc``."""
    from pinball_decryptor.webui import emulate_jjp_core as jjp
    from pinball_decryptor.webui import emulate_jjp_common as common
    # every tab is loaded first: one loaded while rig_off is swapped keeps the swapped one for the tests after this
    import importlib
    import pkgutil
    from pinball_decryptor.webui import tabs
    for m in pkgutil.iter_modules(tabs.__path__):
        importlib.import_module(tabs.__name__ + "." + m.name)
    # the app's own look at ffmpeg as it opens is not the rig's business
    from pinball_decryptor.core import audio
    monkeypatch.setattr(audio, "_writes_ogg", lambda exe: True)
    monkeypatch.setattr(jjp, "rig_available", lambda: True)
    monkeypatch.setattr(common, "rig_off", lambda: False)
    monkeypatch.setattr(jjp, "rig_cmd_root", lambda *a, **k: list(a))

    class Live:
        rc = 0
        calls = []

    def run(cmd, **_k):
        if not str(cmd[0]).endswith(".sh"):
            # the status poll after a release: the game is up again
            return _Done(0, "".join("%s=%s\n" % kv for kv in RUNNING.items()).encode())
        Live.calls.append(cmd[0])
        if cmd[0] == "restartgame.sh":
            return _Done(Live.rc, b"game restarted; procs=3\n")
        return _Done(0, b"killed 3; still running: 0\n")

    monkeypatch.setattr(subprocess, "run", run)
    Live.calls = []
    return Live


def test_restart_game_runs_only_the_game_restart(live, tmp_path):
    with web_app(tmp_path, mfr="jjp") as w:
        svc = _svc(w)
        w.run(svc._apply, dict(RUNNING))
        svc._started_here = True
        assert w.call(NS + ".restart") is True
        assert _wait(lambda: not svc._busy)
        w.drain()
        assert live.calls == ["restartgame.sh"]
        log = _log_text(w)
        assert "restarting the game" in log and "game restarted" in log
        assert svc._started_here            # still this app's run


def test_a_run_that_cannot_take_it_is_stopped_and_started_again(live, tmp_path, monkeypatch):
    live.rc = 3
    with web_app(tmp_path, mfr="jjp") as w:
        svc = _svc(w)
        started = []
        monkeypatch.setattr(svc, "_start_async", lambda: started.append(svc._busy))
        w.run(svc._apply, dict(RUNNING))
        assert w.call(NS + ".restart") is True
        assert _wait(lambda: started)
        assert live.calls == ["restartgame.sh", "stop.sh"]
        assert started == [False]           # the tab was free for the start
        assert "stopping it and starting it again" in _log_text(w)


def test_restart_needs_a_running_game(live, tmp_path):
    with web_app(tmp_path, mfr="jjp") as w:
        assert w.call(NS + ".restart") is False
        assert live.calls == []


def test_the_button_says_restarting_and_a_down_game_mid_restart_stays_ours(live, tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="jjp") as w:
        svc = _svc(w)
        released = []
        monkeypatch.setattr(svc, "_release_remote_async", lambda: released.append(1))
        w.run(svc._apply, dict(RUNNING))
        svc._started_here = True
        svc._busy = True                    # a restart in flight
        svc._set_go("Restarting…", False)
        w.run(svc._apply, dict(RUNNING, game_procs="0"))
        s = w.state(NS)
        assert s["go_label"] == "Restarting…" and s["busy"]
        assert svc._started_here and not released


def test_the_playfield_windows_restart_request_restarts_the_game(live, tmp_path):
    with web_app(tmp_path, mfr="jjp") as w:
        svc = _svc(w)
        w.run(svc._apply, dict(RUNNING, restart_req="1"))
        assert _wait(lambda: live.calls and not svc._busy)
        assert live.calls == ["restartgame.sh"]
        assert "Restart game was pressed on the playfield window" in _log_text(w)


def test_the_tab_draws_restart_game_beside_stop():
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js",
                           "tabs", "emulate_jjp.js"), encoding="utf-8").read()
    i = js.index('call("emulate_jjp.restart")')
    assert "up && !s.busy" in js[i - 300:i] and "Restart game" in js[i:i + 60]


def test_the_rig_scripts_carry_the_request():
    status = open(os.path.join(RIG, "status.sh"), encoding="utf-8").read()
    assert "restart_req=" in status and "$JJP_LOG_DIR/jjp_restart.req" in status
    stop = open(os.path.join(RIG, "stop.sh"), encoding="utf-8").read()
    assert '"$JJP_LOG_DIR/jjp_restart.req" "$JJP_LOG_DIR/jjp_restarting"' in stop
    rs = open(os.path.join(RIG, "restartgame.sh"), encoding="utf-8").read()
    assert 'REQ="$JJP_JAIL/tmp/pad_restart.req"' in rs
    assert "jjp_rig_use" in rs and "exit 3" in rs


# ------------------------------------------------------- the playfield window
def _pf():
    for p in (RIG, os.path.join(ROOT, "tools", "spike2_emu")):
        if p not in sys.path:
            sys.path.insert(0, p)
    return pytest.importorskip("jjppf")


def test_the_playfield_window_asks_for_a_restart(tmp_path):
    from tests.test_jjp_web_playfield import DEVICES, FakeShm, Clock, png
    jjppf = _pf()
    req, mark = tmp_path / "jjp_restart.req", tmp_path / "jjp_restarting"
    req.write_text("old\n")                     # a last run's: cleared at start
    a = jjppf.App(json.loads(json.dumps(DEVICES)), FakeShm(), pf_png=png(tmp_path),
                  clock=Clock(), game_pid_file=str(tmp_path / "no.pid"),
                  restart_req=str(req), restarting_file=str(mark))
    assert not req.exists()
    run = a.state("main")["run"]
    assert run["restart"] is True and run["restarting"] is False
    assert a.api("restart", []) and req.exists()
    assert a.state("main")["run"]["restarting"] is True
    req.unlink()                                # the app took it ...
    mark.write_text("")                         # ... and the game boots again
    assert a.state("main")["run"]["restarting"] is True
    old = os.stat(mark).st_mtime - jjppf.RESTART_CAP_S - 5
    os.utime(mark, (old, old))                  # a dead restart's mark
    assert a.state("main")["run"]["restarting"] is False
    assert jjppf.RESTART_REQ_FILE == "/var/tmp/jjp_restart.req"
    assert "restart_req=RESTART_REQ_FILE" in open(jjppf.__file__, encoding="utf-8").read()


def test_without_a_request_file_there_is_no_restart_button(tmp_path):
    from tests.test_jjp_web_playfield import DEVICES, FakeShm, Clock, png
    jjppf = _pf()
    a = jjppf.App(json.loads(json.dumps(DEVICES)), FakeShm(), pf_png=png(tmp_path),
                  clock=Clock(), game_pid_file=str(tmp_path / "no.pid"))
    assert "restart" not in a.state("main")["run"]
    assert a.api("restart", []) is False


# ------------------------------------------------------- run_game.sh's loop
def _loop(tmp_path):
    """run_game.sh's game loop, cut out of its RUN script, with the request
    file moved into *tmp_path*."""
    src = open(os.path.join(RIG, "run_game.sh"), encoding="utf-8").read()
    body = src[src.index("  n=0\n"):src.index('  echo "[rig] too many restarts; giving up"')]
    body = body.replace("'\"${JJP_MAX_RESTARTS:-6}\"'", "6")
    return body.replace("/tmp/pad_restart.req", str(tmp_path / "pad_restart.req").replace("\\", "/"))


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"),
                    reason="runs run_game.sh's loop in a POSIX shell")
@pytest.mark.parametrize("asked", [True, False])
def test_the_loop_starts_the_game_again_only_when_asked(tmp_path, asked):
    calls, req = tmp_path / "calls", tmp_path / "pad_restart.req"
    game = tmp_path / "game"
    # first run: killed (137), with the request left first when asked;
    # second run: a plain exit 1, which ends the loop
    game.write_text('#!/bin/sh\necho x >> "%s"\n[ "$(wc -l < "%s")" -gt 1 ] && exit 1\n'
                    '%s\nexit 137\n' % (calls, calls, (': > "%s"' % req) if asked else ":"))
    os.chmod(game, 0o755)
    out = subprocess.run(["bash", "-c", "cd '%s'\n%s\nexit 99" % (tmp_path, _loop(tmp_path))],
                         capture_output=True, text=True, timeout=30)
    n = len(calls.read_text().split())
    if asked:
        assert n == 2 and out.returncode == 1
        assert "game exit 137 - Restart game asked for, starting it again" in out.stdout
        assert not req.exists()
    else:
        assert n == 1 and out.returncode == 137
        assert "game exit 137 - not a restart code, stopping" in out.stdout
