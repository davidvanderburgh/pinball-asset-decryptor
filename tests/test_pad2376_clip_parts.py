"""PAD-2376: what a video of a recorded game takes from the other makers' rigs: the lights (tools/replay/boardlamps.py)
and a muted game's sound (tools/jjp_emu/jjpaudiocap.py)."""
import importlib.util
import json
import os
import sys
import threading

import pytest

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
on_linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the rigs run on Linux")


def load(*parts):
    path = os.path.join(TOOLS, *parts)
    spec = importlib.util.spec_from_file_location(os.path.basename(path)[:-3], path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


BL, AC = load("replay", "boardlamps.py"), load("jjp_emu", "jjpaudiocap.py")


def test_a_boards_names_sort_as_numbers():
    assert sorted(["1:10", "1:9", "bonus", "0:2"], key=BL.order) == ["0:2", "1:9", "1:10", "bonus"]


def test_lights_named_late_are_in_the_video(tmp_path, monkeypatch):
    f = tmp_path / "lights.json"
    monkeypatch.setenv("RR_LAMPS", str(f))
    lamps = BL.open_lamps()                          # before the game wrote any
    assert lamps.layout() is None and not lamps.board.tick()
    f.write_text(json.dumps({"b10": [1, 2, 3], "b 2": "ff0000", "b 10": [0, 0, 0]}))
    assert lamps.relist()["names"] == ["b 2", "b 10", "b10"]
    lit = lamps.board.tick()
    assert len(lit) == 3 and lit[0] == BL.SP.light(255, 0, 0)
    f.write_text("{half a fi")                       # caught mid-write: the last ones stay
    assert lamps.board.tick() == lit


@on_linux
def test_lights_over_the_boards_socket(tmp_path):
    import socket
    where = str(tmp_path / "b.sock")
    s = socket.socket(socket.AF_UNIX)
    s.bind(where)
    s.listen(1)
    asked = []

    def serve():
        c, _ = s.accept()
        for _ in range(2):
            asked.append(c.recv(100))
            whole = json.dumps({"1:2": "00ff00", "1:1": "000000"}).encode() + b"\n"
            c.sendall(whole[:7])
            c.sendall(whole[7:])
        c.close()
    t = threading.Thread(target=serve, daemon=True)
    t.start()
    b = BL.Board(where)
    assert b.names == ["1:1", "1:2"]
    lit = b.tick()
    assert lit[1] == BL.SP.light(0, 255, 0) and asked == [b"leds\n"] * 2
    t.join(5)
    s.close()
    os.unlink(where)
    assert b.tick() == lit                           # the rig went: the last ones stay


@pytest.mark.parametrize("said, want", [("22050 2", (1, 2, 22050, 16)), ("48000 2 f32", (3, 2, 48000, 32))])
def test_what_a_game_says_its_sound_is(tmp_path, said, want):
    p = tmp_path / "fmt"
    p.write_text(said + "\n")
    assert AC.raw_format(str(p)) == want


@on_linux
def test_a_game_that_writes_its_sound_in_one_go_is_heard_whole(tmp_path):
    import fcntl
    fifo = str(tmp_path / "s")
    os.mkfifo(fifo)
    data = os.urandom(200000)

    def game():
        with open(fifo, "wb", buffering=0) as f:
            f.write(data)
    t = threading.Thread(target=game, daemon=True)
    got = {}

    def cap():
        fh = AC.open_small(fifo)
        got["room"] = fcntl.fcntl(fh, 1032)          # F_GETPIPE_SZ
        got["data"] = AC.Whole(fh).read(len(data))
        got["end"] = fh.read(1)
        fh.close()
    c = threading.Thread(target=cap, daemon=True)
    c.start()
    t.start()
    c.join(10)
    assert got == {"room": 4096, "data": data, "end": b""}
