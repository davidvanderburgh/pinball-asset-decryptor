"""PAD-2746: a Blocks mode changed while it is tried goes into the running game on the other makers' emulators. Each
runtime's stand-in game gets a changed program the way the emulator's helper hands it over."""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import test_pad2392_watch as W                                                                          # noqa: E402
from test_pad2392_watch import C, T39, godot, mk, spk, standin                                           # noqa: E402,F401

N = W.N


def program(sw, lamp, big):
    """W.program with a lamp lit by the switch that starts it, and *big* set as it starts."""
    p = W.program(sw)
    p["scripts"][0]["do"].insert(0, {"op": "jjp_lamp", "lamp": lamp, "color": "#ff0000"})
    p["scripts"][1]["do"][0]["value"] = N(big)
    return p


def texts(spk, port):                                                                                    # noqa: F811
    """-> (switches, lamps, the first program, {name: a changed one})."""
    sw, lamps = list(port["switches"])[:3], list(port["lamps"])[:2]
    first = spk.blk_text(program(sw, lamps[0], -7), port, watch="w-1")
    new = {"wait": "1\n" + spk.blk_text(program(sw, lamps[1], 42), port, watch="w-1"),
           "other": "2\n" + spk.blk_text(program(sw, lamps[1], 43), port, watch="w-2"),
           "bad": "3\nbs nonsense that is no block\n"}
    new["again"] = "4" + new["wait"][1:]
    return sw, lamps, first, new


def staged(tmp_path, first, new):
    d = tmp_path / "modes"
    d.mkdir()
    (d / "1_w.mode").write_text("name = W\ntitle = W\nseconds = 0\npoints = 0\n")
    (d / "1_w.blk").write_text(first, newline="\n")
    for k, v in new.items():
        (tmp_path / (k + ".txt")).write_text(v, newline="\n")
    return d


def steps(path, tmp_path, sw):
    """Started, changed as it runs, ended, changed again with what can not go in, started again and hit once."""
    f = lambda k: "swap:" + path(str(tmp_path / (k + ".txt")))                                           # noqa: E731
    return [sw[0], sw[1], f("wait"), sw[2], f("wait"), f("other"), f("bad"), sw[0], sw[1]]


def checked(text, tmp_path, lamps):
    """What the stand-in says of each step, and the watch file at the end: the new rules', from a fresh start."""
    got = [ln.split("SWAP ", 1)[1] for ln in text.splitlines() if "SWAP " in ln]
    assert len(got) == 4, text
    assert got[0] == "1 wait lamps " + lamps[0]                  # it runs: after its run, and its lamp stays
    assert got[1] == "1 ok lamps "                               # in, and the old rules' lamp is given back
    assert got[2].startswith("2 no it is another mode's")
    assert got[3].startswith("3 no ")
    now = W.file_of(tmp_path / "blk_w-1")
    assert now["vars"] == (1, 42) and now["on"], now


def test_godot(godot, spk, mk, tmp_path, monkeypatch):                                                  # noqa: F811
    (run, path), proj = godot
    sw, lamps, first, new = texts(spk, mk.load_port(T39.LOONEY[0]))
    d = staged(tmp_path, first, new)
    W._env(monkeypatch, path(str(tmp_path)))
    out = run(["--headless", "--path", path(str(proj)), "--script", path(os.path.join(T39.GODOT_DIR, "BlocksStandIn.gd")),
               "--", path(os.path.join(T39.GODOT_DIR, "pad_blocks.gd")), path(str(d)), "none"] + steps(path, tmp_path, sw))
    text = out.stdout + out.stderr
    assert out.returncode == 0 and "SCRIPT ERROR" not in text, text
    checked(out.stdout, tmp_path, lamps)


def test_unity(standin, spk, mk, tmp_path):                                                             # noqa: F811
    run, path, exe = standin
    sw, lamps, first, new = texts(spk, mk.load_port(T39.UNITY[0]))
    d = staged(tmp_path, first, new)
    out = run("PAD_BLK_DIR='%s' mono '%s' '%s' none %s" % (path(str(tmp_path)), path(str(exe)), path(str(d)),
                                                         " ".join("'%s'" % s for s in steps(path, tmp_path, sw))))
    text = out.stdout + out.stderr
    assert out.returncode == 0 and "a block failed" not in text, text
    checked(out.stdout, tmp_path, lamps)


def test_proc(spk, mk, tmp_path, monkeypatch):                                                           # noqa: F811
    port = mk.load_port(T39.RM)
    sw, lamps, first, new = texts(spk, port)
    d = staged(tmp_path, first, new)
    monkeypatch.setenv("PAD_BLK_DIR", str(tmp_path))
    run = W._ProcRun(tmp_path, monkeypatch, port, d)

    def swap(k):
        (tmp_path / "live_w-1.swap").write_bytes((tmp_path / (k + ".txt")).read_bytes())
        run.wait(1)
        return (tmp_path / "live_w-1.done").read_text().strip()
    run.hit([sw[0], sw[1]])
    assert swap("wait") == "1 wait"
    run.hit([sw[2]])
    run.wait(1)
    assert swap("wait") == "1 ok"
    assert swap("other").startswith("2 no it is another mode's")
    assert swap("bad").startswith("3 no ")
    run.hit([sw[0], sw[1]])
    now = W.file_of(tmp_path / "blk_w-1")
    assert now["vars"] == (1, 42) and now["on"], now
    # saved between two games: in as the next one starts
    again = T39._load("spk2746", os.path.join(W.MODES, "spkblocks.py")).blk_text(program(sw, lamps[1], 44), port, watch="w-1")
    (tmp_path / "live_w-1.swap").write_text("5\n" + again, newline="\n")
    for _m, w in run.r.blocks.watched:                          # Windows keeps a mapped file from being made again
        w.map.close()
    second = W._ProcRun(tmp_path, monkeypatch, port, d)
    assert (tmp_path / "live_w-1.done").read_text().strip() == "5 ok"
    second.hit([sw[0]])
    assert W.file_of(tmp_path / "blk_w-1")["vars"] == (0, 44)
    assert "a block failed" not in (tmp_path / "m.log").read_text()


@pytest.mark.skipif(sys.platform == "win32", reason="the emulator's helper runs on Linux")
def test_the_helper_hands_it_over_and_says_what_became_of_it(tmp_path):
    files = C.Files(str(tmp_path))
    files.put_live("w-1", 7, b"bwatch 1 w-1\n")
    assert (tmp_path / "live_w-1.swap").read_bytes() == b"7\nbwatch 1 w-1\n"
    assert files.said_live("w-1") is None
    (tmp_path / "live_w-1.done").write_bytes(b"7 no it has a me")           # half written: not an answer yet
    assert files.said_live("w-1") is None
    (tmp_path / "live_w-1.done").write_bytes(b"7 no it has a menu now\n")
    assert files.said_live("w-1") == (7, "no it has a menu now")
