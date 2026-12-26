"""PAD-2528: a Jersey Jack game played with a controller, over the rig's shared switch block."""
import json
import os
import subprocess
import sys
import time
import types

import pytest

pytest.importorskip("tkinter")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "jjp_emu"))
import jjpjoy                                                                    # noqa: E402
import jjppf                                                                     # noqa: E402
import jjpsw                                                                     # noqa: E402

linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the rig's side: /dev/shm and named pipes")


def sw(symbol, name, fb, mask, inverted=False):
    return {"symbol": symbol, "name": name, "frame_byte": fb, "frame_bit": mask, "inverted": inverted}


#: Guns N' Roses' own rows, as the rig dumps them
DEVICES = {"switches": [
    sw("dswitch_null", "NULL switch", 255, 128), sw("dswitch_eos_l_flipper", "Left Flipper EOS", 0, 1),
    sw("dswitch_l_flipper_lo", "Left Flipper Switch Lower", 1, 1), sw("dswitch_l_flipper_hi_override", "not used", 1, 2),
    sw("dswitch_r_flipper_lo", "Right Flipper Switch Lower", 1, 4),
    sw("dswitch_r_flipper_hi", "Right Flipper Switch Upper", 1, 8), sw("dswitch_enter", "Enter", 1, 16),
    sw("dswitch_plus", "Plus", 1, 32), sw("dswitch_minus", "Minus", 1, 64), sw("dswitch_cancel", "Cancel", 1, 128),
    sw("dswitch_coin_1", "Coin 1", 2, 1), sw("dswitch_start", "Start", 3, 1), sw("dswitch_plumb_tilt", "Plumb Bob Tilt", 3, 4),
    sw("dswitch_action_button", "Action Button", 3, 16), sw("switch_trough_1", "Trough 1", 4, 1, True),
    sw("switch_008", "Switch 008", 4, 128), sw("switch_target_bumpers", "Bumper Target", 6, 1),
    sw("switch_bumper_right", "Right Bumper", 5, 8), sw("switch_sling_left_hi", "Left Sling Hi", 7, 32),
    sw("switch_sling_left_lo", "Left Sling Lo", 7, 64), sw("switch_sling_right_hi", "Right Sling Hi", 10, 8, True),
    sw("switch_target_jam", "Target J-A-M", 9, 16)],
    "coils": [{"symbol": s, "name": s, "frame_byte": fb, "frame_bit": b} for s, fb, b in (
        ("coil_flipper_power_left", 0, 8), ("coil_flipper_hold_left", 0, 16), ("coil_jet_left", 2, 1),
        ("coil_sling_right", 3, 2), ("coil_vuk_upf", 2, 64), ("coil_loop_magnet", 1, 4), ("coil_motor_shaker", 3, 8),
        ("coil_topper_left_panel", 5, 1), ("coil_flash_topper", 3, 16), ("coil_lamp_start_button", 3, 64))]}


def test_every_button_finds_its_switch_on_a_real_title():
    t = jjpjoy.Tables("jjp")
    t.use(DEVICES)
    got = {a: [jjpjoy.key_of(n) for n in ns] for a, ns in t.map.items()}
    assert got == {"start": [(3, 1)], "coin": [(2, 1)], "left": [(1, 1)], "right": [(1, 4), (1, 8)], "upright": [(1, 8)],
                   "select": [(1, 16)], "plus": [(1, 32)], "minus": [(1, 64)], "back": [(1, 128)], "tilt": [(3, 4)],
                   "action": [(3, 16)], "lsling": [(7, 32)], "rsling": [(10, 8)], "pop": [(5, 8)]}
    labels = [label for _a, label, _ns in t.extra]
    assert "Target J-A-M" in labels and not {"Trough 1", "Switch 008", "NULL switch", "Coin 1"} & set(labels)
    assert t.inverted == {(4, 1), (10, 8)}


def test_the_coils_feel_like_what_they_are():
    t = jjpjoy.Tables("jjp")
    t.use(DEVICES)
    clock = [10.0]
    feel = jjpjoy.padstream.Feel("jjp", t, clock=lambda: clock[0])
    fires = dict.fromkeys(t.outs, 0)

    def hit(*names, on=(), paused=False):
        clock[0] += 1
        for n in names:
            fires[n] += 1
        return [" ".join(ln.split()[:2]) for ln in feel.look(
            {"switches": {}, "paused": paused, "coils": {"fires": dict(fires), "on": list(on)}})]
    assert hit() == []
    assert hit("coil_flipper_power_left", "coil_flipper_hold_left") == ["R flipper"]
    assert hit("coil_jet_left") == ["R pop"] and hit("coil_sling_right") == ["R sling"] and hit("coil_vuk_upf") == ["R kick"]
    assert hit("coil_loop_magnet", "coil_lamp_start_button") == []
    assert hit("coil_motor_shaker", on=["coil_motor_shaker"]) == ["S 0.70"]
    assert hit() == ["S 0.00"]
    assert hit("coil_jet_left", paused=True) == []
    assert not {"coil_topper_left_panel", "coil_flash_topper"} & set(t.outs)


@linux
def test_the_window_takes_launch_drain_and_pause(tmp_path):
    pipe, did = str(tmp_path / "pad.pipe"), []
    assert not jjpjoy.tell_window("plunge", pipe)               # no window: nothing waits, nothing is made
    assert not os.path.exists(pipe)
    app = types.SimpleNamespace(pad_fd=jjppf.App._open_pad_pipe(pipe), _pad_buf=b"", ball=did.append,
                                set_pause=lambda on: did.append(on))
    jjppf.App.pad_poll(app)
    for ln in ("plunge", "", "pause 1", "pause 0", "drain", "nonsense"):
        assert jjpjoy.tell_window(ln, pipe)
    jjppf.App.pad_poll(app)
    assert did == ["plunge", True, False, "drain"]
    os.close(app.pad_fd)
    assert not jjpjoy.tell_window("plunge", pipe)               # the window closed


@linux
def test_the_helper_plays_and_lets_go(tmp_path):
    name = "/pad2528_test_%d" % os.getpid()
    shm = jjpsw.SwitchShm(name)
    shm.inverted = frozenset({(4, 1), (10, 8)})
    shm.idle()
    (tmp_path / "d.json").write_text(json.dumps(DEVICES), encoding="utf-8")
    (tmp_path / "game.pid").write_text(str(os.getpid()), encoding="utf-8")
    env = dict(os.environ, JJP_SHM_NAME=name, JJP_LOG_DIR=str(tmp_path), JJP_DEVICES_JSON=str(tmp_path / "d.json"),
               JJP_PID_FILE=str(tmp_path / "game.pid"))
    pipe = jjppf.App._open_pad_pipe(str(tmp_path / "jjp_pad.pipe"))
    p = subprocess.Popen(["bash", os.path.join(ROOT, "tools", "jjp_emu", "jjpjoy.sh")], env=env, text=True, bufsize=1,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def until(what):
        end = time.monotonic() + 5
        while not what():
            assert time.monotonic() < end, "never came"
            time.sleep(0.005)
    try:
        assert p.stdout.readline().startswith("HELLO")
        said = json.loads(p.stdout.readline()[8:])
        assert not {"launch", "drain", "pause", "start"} & set(said["missing"]) and "upleft" in said["missing"]
        p.stdin.write("do left 1\ndo rsling 1\ndo launch 1\n")
        until(lambda: shm.get_switch(1, 1) and shm.get_switch(10, 8))
        assert not shm.map[jjpsw.OFF_IN_FRAME + 1] & 1          # the cabinet's switches are active low
        until(lambda: _read(pipe) == b"plunge\n")
        time.sleep(0.2)
        shm.map[jjpsw.OFF_OUT_RISE + (jjpsw.BOARD_IO * jjpsw.FRAME_LEN + 0) * 8 + 3] += 1
        assert p.stdout.readline().startswith("R flipper")
        p.stdin.close()                                         # the app went away
        assert p.wait(5) == 0
        assert not shm.get_switch(1, 1) and not shm.get_switch(10, 8)
    finally:
        p.kill()
        os.close(pipe)
        os.unlink("/dev/shm" + name)


def _read(fd):
    try:
        return os.read(fd, 100)
    except BlockingIOError:
        return b""


@pytest.mark.skipif(sys.platform != "win32", reason="the command is wsl.exe's")
def test_the_tab_starts_it_as_root_on_its_own_rig(tmp_path):
    from test_pad2464_gamepad import web_app
    with web_app(tmp_path, mfr="jjp") as w:
        cmd = " ".join(w.window.service("emulate_jjp")._pad_cmd()).replace("\\", "/")
        assert "-u root" in cmd and cmd.endswith("/jjpjoy.sh")
