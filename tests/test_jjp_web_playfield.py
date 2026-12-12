"""PAD-1956: the JJP rig's virtual playfield is the Spike 2 page.

David, playing Godfather on the JJP rig: "let's make the jjp emulator virtual
playfield window look more like styled like we did for the spike 2 emulator
(and add any necessary features that are missing)."  jjppf.py serves the page
the Stern, AP and Spooky rigs share, over the JJP switch block; these drive it
with a fake block and a hand-run clock.
"""
import json
import os
import struct
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JJP = os.path.join(ROOT, "tools", "jjp_emu")
SPIKE = os.path.join(ROOT, "tools", "spike2_emu")
for p in (JJP, SPIKE):
    if p not in sys.path:
        sys.path.insert(0, p)

jjppf = pytest.importorskip("jjppf")
import pfweb  # noqa: E402


class FakeShm:
    """Just enough of jjpsw.SwitchShm."""

    def __init__(self):
        self.closed = set()
        self.rise = {}
        self.inverted = set()

    def set_switch(self, fb, mask, closed):
        (self.closed.add if closed else self.closed.discard)((fb, mask))

    def get_switch(self, fb, mask):
        return (fb, mask) in self.closed

    def idle(self):
        self.closed.clear()

    def out_frame(self, board):
        return bytes(getattr(self, "frame", b"")).ljust(jjppf.jjpsw.FRAME_LEN, b"\0")

    def out_rise(self, board, fb, bitno):
        return self.rise.get((board, fb, bitno), 0)

    def counters(self):
        return 5, 7, 1234

    def led_write_total(self):
        return 0

    def led_pages(self):
        return {}


class Clock:
    """Tk's after, run by hand."""

    def __init__(self):
        self.q = {}
        self.n = 0

    def after(self, ms, fn):
        self.n += 1
        self.q[self.n] = fn
        return self.n

    def after_cancel(self, n):
        self.q.pop(n, None)

    def run(self):
        while self.q:
            n = min(self.q)
            self.q.pop(n)()


def sw(sym, name, fb, mask, **kw):
    return dict(symbol=sym, name=name, frame_byte=fb, frame_bit=mask, **kw)


DEVICES = {
    "title": "Godfather",
    "calibration": {"ok": True, "x": {"scale": 10.0, "offset": 0.0, "squared_from": "picture"},
                    "y": {"scale": 10.0, "offset": 0.0}},
    "switches": [
        sw("dswitch_coin_door_open", "Coin Door", 0, 0x10),
        sw("dswitch_l_flipper_lo", "Left Flipper", 1, 0x01),
        sw("dswitch_r_flipper_lo", "Right Flipper", 1, 0x04),
        sw("dswitch_enter", "Enter", 2, 0x01),
        sw("dswitch_plus", "Plus", 2, 0x02),
        sw("dswitch_minus", "Minus", 2, 0x04),
        sw("dswitch_cancel", "Cancel", 2, 0x08),
        sw("dswitch_start", "Start", 3, 0x01),
        sw("dswitch_coin_1", "Coin 1", 3, 0x02),
        sw("dswitch_tilt", "Plumb Bob Tilt", 3, 0x04),
        sw("switch_trough_1", "Trough 1", 4, 0x01),
        sw("switch_trough_2", "Trough 2", 4, 0x02),
        sw("switch_trough_3", "Trough 3", 4, 0x04),
        sw("switch_left_ramp", "Left Ramp", 9, 0x01, x=40, y=120),
        sw("switch_9", "not used", 9, 0x02),
    ],
    "coils": [{"symbol": "coil_trough_vuk", "name": "Trough VUK", "frame_byte": 5,
               "frame_bit": 0x01, "pulse_ms": 32, "x": 200, "y": 700},
              {"symbol": "coil_left_sling", "name": "Left Sling", "frame_byte": 5,
               "frame_bit": 0x02, "pulse_ms": 32, "x": 60, "y": 600}],
    "lamps": [
        {"symbol": "lp_shoot_again", "name": "Shoot Again", "placed": True, "x_in": 16.7, "y_in": 69.0, "index": 0},
        {"symbol": "lp_l_rail_1", "name": "Left rail 1", "placed": True, "x_in": 0.2, "y_in": 41.0, "index": 1},
        {"symbol": "lp_l_rail_2", "name": "Left rail 2", "placed": True, "x_in": 0.2, "y_in": 1.0, "index": 2},
        {"symbol": "lp_cab_7", "name": "Cabinet 7", "placed": True, "x_in": 20.0, "y_in": 50.0, "index": 3},
        {"symbol": "lp_topper_front_strip_1", "name": "Topper 1", "placed": True, "x_in": 1, "y_in": -36.7, "index": 4},
        {"symbol": "lp_off_the_photo", "name": "Way off", "placed": True, "x_in": 99, "y_in": 99, "index": 5},
    ],
}


def png(tmp_path, w=334, h=768):
    p = tmp_path / "pf.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + struct.pack(">II", w, h)
                  + b"\x08\x06\x00\x00\x00" + b"\x00" * 4)
    return str(p)


@pytest.fixture
def app(tmp_path):
    clock = Clock()
    a = jjppf.App(json.loads(json.dumps(DEVICES)), FakeShm(), pf_png=png(tmp_path),
                  clock=clock, game_pid_file=str(tmp_path / "no.pid"))
    a.clock_ = clock
    return a


def test_the_state_is_the_spike2_pages_field_over_the_photo(app):
    st = app.state("main")
    json.dumps(st)                                   # the page gets it as JSON
    v = st["view"]
    assert st["kind"] == "field" and st["title"] == "JJP switch matrix"
    assert v["base"] == [334, 768] and v["photo"] and v["look"] == "drawing"
    assert [s[0] for s in v["switches"]] == ["9_1"]
    assert [c[1:3] for c in v["coils"]] == [[200, 700], [60, 600]]


def test_cabinet_lights_go_in_the_cabinet_column_not_on_the_photo(app):
    v = app.state("main")["view"]
    on_photo = {app.lamps[int(f[0])]["symbol"] for f in v["fixtures"]}
    assert on_photo == {"lp_shoot_again"}            # the rails and cab are not on it
    secs = {s["key"]: s for s in v["cab"]["sections"]}
    assert set(secs) == {"topper", "sides"}
    # rails and cabinet sides: bars, bottom first (pixel 1 at the bottom)
    bars = secs["sides"]["bars"]
    names = [[app.lamps[int(c)]["symbol"] for c in b] for b in bars]
    assert names == [["lp_l_rail_1", "lp_l_rail_2"], ["lp_cab_7"]]
    assert "lp_off_the_photo" not in {l["symbol"] for l in app.lamps}


def test_an_insert_sits_where_the_calibration_puts_it(app):
    v = app.state("main")["view"]
    (fid, x, y), = v["fixtures"]
    assert (x, y) == (167, 690)


def test_the_four_menu_buttons_and_the_coin_door(app):
    spec = app.state("main")["panel"]["spec"]
    assert [s["label"] for s in spec["svc"]] == ["Service Back", "Service Minus",
                                                 "Service Plus", "Service Select"]
    assert spec["door"] == "C"
    shm = app.shm
    assert shm.get_switch(0, 0x10)                   # the door starts shut
    app.api("door", [])
    assert not shm.get_switch(0, 0x10)
    app.api("svc", ["2_1", True])
    assert shm.get_switch(2, 0x01)
    app.api("svc", ["2_1", False])
    app.clock_.run()
    assert not shm.get_switch(2, 0x01)


def test_keys_hold_their_switch_and_both_flippers_hold_together(app):
    shm = app.shm
    assert app.api("key", ["ArrowLeft", "ArrowLeft", True])
    assert app.api("key", ["ArrowRight", "ArrowRight", True])
    assert shm.get_switch(1, 0x01) and shm.get_switch(1, 0x04)
    app.api("key", ["ArrowLeft", "ArrowLeft", False])
    app.clock_.run()
    assert not shm.get_switch(1, 0x01) and shm.get_switch(1, 0x04)
    assert app.api("key", ["Digit1", "1", True])
    assert shm.get_switch(3, 0x01)
    assert app.api("key", ["Quote", "'", True]) is True          # R flipper's second key
    assert app.api("key", ["KeyQ", "q", True]) is False


def test_blur_lets_every_held_key_go(app):
    app.api("key", ["KeyA", "a", True])
    app.api("blur", [])
    app.clock_.run()
    assert not app.shm.get_switch(1, 0x01)


def test_switches_the_photo_has_no_place_for_are_rows(app):
    rows = app.state("main")["panel"]["spec"]["rows"]
    labels = [r["label"] for r in rows]
    assert labels[:4] == ["Start", "Coin", "L Flipper", "R Flipper"]
    assert "Plumb Bob Tilt" in labels and "Left Ramp" not in labels
    assert "not used" not in labels and "Coin Door" not in labels
    assert "Enter" not in labels                     # a menu button, not a row
    i = labels.index("Plumb Bob Tilt")
    app.api("row", [i, True])
    assert app.shm.get_switch(3, 0x04)


def test_the_balls_panel_counts_the_trough_and_reset_refills_it(app):
    st = app.state("main")["panel"]
    assert st["spec"]["balls"] == {"pos": ["1", "2", "3"]}
    assert st["dyn"]["dots"]["flags"] == [True, True, True]
    app.shm.set_switch(4, 0x01, False)
    assert app.state("main")["panel"]["dyn"]["dots"]["flags"].count(True) == 2
    app.api("ball", ["reset"])
    assert app.state("main")["panel"]["dyn"]["dots"]["flags"] == [True, True, True]
    assert app.shm.get_switch(0, 0x10)               # and the door is shut again


def test_a_fired_coil_flashes_then_fades(app):
    app.tick()
    app.shm.rise[(0, 5, 1)] = 3                      # left sling fired 3 times
    f = app.tick()
    assert f["coil"] == {"1": 1}
    for _ in range(6):
        app.tick()
    assert app._coil_dyn() == {}
    assert "fired 3 times" in app.api("tip", ["coil", "1"])


def test_frames_carry_only_what_changed(app):
    app.tick()
    assert app.tick() == {}
    app.api("hold", ["9_1"])
    f = app.tick()
    assert f["sw"] == {"9_1": 1}


def test_pause_with_no_game_says_so_and_stays_running(app):
    app.api("pause", [])
    assert app.paused is False
    assert any("no game" in n for n in app.note)


def test_no_picture_is_the_switch_list(tmp_path):
    a = jjppf.App(json.loads(json.dumps(DEVICES)), FakeShm(), pf_png=None, clock=Clock())
    st = a.state("main")
    json.dumps(st)
    assert st["kind"] == "schematic"
    assert "Plumb Bob Tilt" in [e["name"] for e in st["view"]["entries"]]


# ------------------------------------------------------------ the window side
def test_a_url_window_closes_when_its_server_stops_answering():
    host = pfweb.UrlHost("http://127.0.0.1:1/?t=x&page=main", "JJP switch matrix")
    assert host.url("main") == "http://127.0.0.1:1/?t=x&page=main"
    quit_called = []
    host.quit = lambda: quit_called.append(1)
    answers = iter([True, False, True, False, False, False])
    assert pfweb.watch_server(host, "u", alive=lambda u: next(answers), sleep=lambda s: None)
    assert quit_called == [1]


def test_the_window_closes_even_when_its_log_pipe_is_gone(monkeypatch):
    # On the rig the server's process also read the window's stdout: once it
    # was gone the print raised, the watcher died and the window stayed up.
    class Broken:
        def write(self, s):
            raise BrokenPipeError(32, "Broken pipe")

        def flush(self):
            raise BrokenPipeError(32, "Broken pipe")
    host = pfweb.UrlHost("http://127.0.0.1:1/", "JJP switch matrix")
    quit_called = []
    host.quit = lambda: quit_called.append(1)
    monkeypatch.setattr(sys, "stdout", Broken())

    def alive(u):
        raise OSError("refused")
    assert pfweb.watch_server(host, "u", alive=alive, sleep=lambda s: None)
    assert quit_called == [1]


def test_a_saved_spot_off_every_monitor_is_dropped():
    # David's window opened at x -3200 (a proof run's spot) and he could not
    # see it or drag it back.  One 1920x1080 monitor at 0,0:
    def mon(px, py):
        return 0 <= px < 1920 and 0 <= py < 1080
    assert pfweb.on_a_monitor(100, 60, 1000, monitor_at=mon)
    assert not pfweb.on_a_monitor(-3200, 40, 1000, monitor_at=mon)
    assert not pfweb.on_a_monitor(1800, 60, 1000, monitor_at=mon)   # mostly off the right
    assert pfweb.on_a_monitor(None, None, monitor_at=mon)


def test_the_window_command_runs_pfweb_with_the_url(monkeypatch):
    monkeypatch.setattr(jjppf, "wsl_path_to_win", lambda p: "\\\\wsl.localhost\\Ubuntu" + p)
    cmd = jjppf.win_window_cmd("/mnt/c/PAD/python/pythonw.exe", "http://127.0.0.1:5/?t=a", {"x": 10, "y": 20})
    assert cmd[1].endswith("pfweb.py") and cmd[cmd.index("--url") + 1] == "http://127.0.0.1:5/?t=a"
    assert cmd[cmd.index("--title") + 1] == "JJP switch matrix"
    assert cmd[cmd.index("--x") + 1] == "10"
    assert jjppf.win_window_cmd("", "u", {}) is None


def test_the_rig_scripts_find_and_stop_the_web_window_too():
    def read(n):
        with open(os.path.join(JJP, n), encoding="utf-8") as f:
            return f.read()
    launch, stop = read("jjpsw_launch.sh"), read("stop.sh")
    assert "jjp_slot_pgrep 'jjpsw\\.py|jjppf\\.py'" in launch   # this rig slot's only (PAD-2071)
    assert "jjp_slot_pkill -TERM 'jjpsw\\.py|jjppf\\.py'" in launch
    assert "jjppf.py" in launch and "JJP_PF_WINDOW" in launch
    assert stop.count("'jjpsw\\.py|jjppf\\.py'") == 4 and "'jjpsw\\.py'" not in stop


def test_a_last_games_playfield_is_closed_for_the_new_game():
    # PAD-1956: a matrix left open on a last game's tables was kept as
    # "already open", so a new game got no window when the old one had gone.
    with open(os.path.join(JJP, "jjpsw_launch.sh"), encoding="utf-8") as f:
        launch = f.read()
    body = launch.split("close_stale_matrix() {", 1)[1].split("\n}\n", 1)[0]
    assert '= "full" ]' in body and '"$JJP_PID_FILE" -nt "$MODE_FILE"' in body
    assert "close_matrix" in body
    run = launch.split('    "")\n', 1)[1]
    assert run.lstrip().startswith("close_stale_matrix")
    menu = launch.split("open_for_menu() {", 1)[1].split("\n}\n", 1)[0]
    assert menu.index('= "full" ]') < menu.index("already open")


def test_the_page_shows_a_photo_as_it_is_and_forwards_the_quote_key():
    with open(os.path.join(SPIKE, "pfpage", "pf.js"), encoding="utf-8") as f:
        js = f.read()
    assert 'V.look === "drawing" || V.photo' in js
    assert "if (lookBox && !V.photo)" in js
    assert "|Quote|" in js


def _godfather(tmp_path):
    """The fixture's game with Godfather's Action button and shaker motor."""
    d = json.loads(json.dumps(DEVICES))
    d["switches"].append(sw("dswitch_action_button", "Action Button", 3, 0x10))
    d["coils"].append({"symbol": "coil_motor_shaker", "name": "Shaker Motor",
                       "frame_byte": 9, "frame_bit": 0x01, "pulse_ms": 0})
    clock = Clock()
    a = jjppf.App(d, FakeShm(), pf_png=png(tmp_path), clock=clock,
                  game_pid_file=str(tmp_path / "no.pid"))
    a.clock_ = clock
    return a


def test_space_presses_the_action_button_and_f_plunges(tmp_path):
    # PAD-1956: "i need the action button mapped here as well (and make sure
    # it's spacebar for the keyboard shortcut)"
    a = _godfather(tmp_path)
    assert a.api("key", ["Space", " ", True])
    assert a.shm.get_switch(3, 0x10)
    assert a.codes["KeyF"] == ("ball", "plunge")
    spec = a.state("main")["panel"]["spec"]
    assert spec["trough_keys"].startswith("F = plunge")
    assert any(r["label"] == "Action" and r["keys"] == "Space" for r in spec["rows"])


def test_a_title_without_an_action_button_keeps_space_for_plunge(app):
    assert app.codes["Space"] == ("ball", "plunge")
    assert app.state("main")["panel"]["spec"]["trough_keys"].startswith("Space = plunge")


def test_the_shaker_panel_follows_the_motor(tmp_path):
    a = _godfather(tmp_path)
    assert a.state("main")["view"]["shaker"] == {"addr": "coil_motor_shaker"}
    a.tick_shaker(now=10.0)
    assert a._shaker_dyn(now=10.0)[:4] == [0, -1, 0, 0]
    a.shm.frame = bytearray(jjppf.jjpsw.FRAME_LEN)
    a.shm.frame[9] = 0x01
    a.tick_shaker(now=11.0)
    assert a._shaker_dyn(now=12.5)[:4] == [255, -1, 1500, 1]
    a.shm.frame[9] = 0
    a.tick_shaker(now=13.0)
    assert a._shaker_dyn(now=13.0)[:4] == [0, -1, 0, 1]


def test_no_shaker_no_panel(app):
    assert "shaker" not in app.state("main")["view"]



def test_stop_emulator_asks_the_app_to_stop_the_run(tmp_path):
    # PAD-1956: the Spike 2 page's Stop emulator button, on JJP.  The page
    # leaves a request; status.sh reports it and the Emulate tab stops the run.
    req = tmp_path / "jjp_stop.req"
    req.write_text("old\n")                     # a last run's: cleared at start
    a = jjppf.App(json.loads(json.dumps(DEVICES)), FakeShm(), pf_png=png(tmp_path),
                  clock=Clock(), game_pid_file=str(tmp_path / "no.pid"), stop_req=str(req))
    assert not req.exists()
    assert a.state("main")["run"]["stop"] is True
    assert a.api("stop", []) and req.exists()
    assert a.state("main")["run"]["stopping"] is True
    rig = os.path.join(ROOT, "tools", "jjp_emu")
    assert "stop_req=" in open(os.path.join(rig, "status.sh"), encoding="utf-8").read()
    assert 'rm -f "$JJP_LOG_DIR/jjp_stop.req"' in open(os.path.join(rig, "stop.sh"), encoding="utf-8").read()
    assert jjppf.STOP_REQ_FILE == "/var/tmp/jjp_stop.req"


def test_without_a_request_file_there_is_no_stop_button(app):
    assert "stop" not in app.state("main")["run"]
    assert app.api("stop", []) is False


def test_auto_play_taps_the_action_button_while_it_waits(tmp_path):
    # PAD-1978: a choice screen before a ball waits for Action; the auto-player taps it
    a = _godfather(tmp_path)
    assert a._action_key() == (3, 0x10)
    assert a._auto_wake() is True
    assert a.shm.get_switch(3, 0x10)            # closed now, opened by the key-up timer
    assert jjppf.App(json.loads(json.dumps(DEVICES)), FakeShm(), pf_png=png(tmp_path), clock=Clock(),
                     game_pid_file=str(tmp_path / "no.pid"))._auto_wake() is False


def test_auto_play_without_shots_says_so(app):
    if app.table is None:
        assert app.api("auto", [True]) is False
        assert app.state("main")["play"]["text"] == "No shots are written for this game yet"
    p = app.state("main")["play"]
    assert p["starts"] is False and p["on"] is False and "filming" in p
