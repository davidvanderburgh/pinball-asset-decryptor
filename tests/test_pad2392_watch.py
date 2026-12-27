"""PAD-2392: watching a Blocks mode run on every maker's emulator. Each runtime plays the same watched mode on its
stand-in game and its watch file is read back; the helper's half is tried on a process of our own."""
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import blkwatch_core as C                                                                                # noqa: E402
import test_pad2039_spooky_blocks as T39                                                                # noqa: E402
from test_pad2039_spooky_blocks import godot, standin                                                            # noqa: E402,F401
from pinball_decryptor.core import block_watch as BW                                                    # noqa: E402


MODES = T39.MODES


def N(v):
    return {"k": "num", "v": v}


def program(sw):
    """A mode with blocks in every kind of place. *sw*: the switch that starts it, the one that counts, and the one
    that ends it (never hit)."""
    return {"format": 1, "vars": [{"name": "hits", "reset": "mode"}, {"name": "big", "reset": "mode"}],
            "timers": [{"name": "fuse"}, {"name": "spare"}], "scripts": [
        {"hat": {"kind": "shot", "shot": sw[0], "when": "idle"}, "do": [{"op": "start_mode"}]},              # 0, 1
        {"hat": {"kind": "mode_start"}, "do": [{"op": "set", "var": "big", "value": N(-7)}]},               # 2, 3
        {"hat": {"kind": "shot", "shot": sw[1], "when": "running"}, "do": [                                 # 4
            {"op": "change", "var": "hits", "by": N(1)},                                                    # 5
            {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": {"k": "var", "name": "hits"}, "b": N(2)},    # 6
             "then": [{"op": "timer_start", "timer": "fuse", "ms": N(60000)}],                              # 7
             "else": [{"op": "score", "points": N(1000)}]}]},                                               # 8
        {"hat": {"kind": "shot", "shot": sw[2], "when": "running"}, "do": [{"op": "end_mode"}]}]}           # 9, 10


#: a start, then three hits
HITS = (1, 1, 1, 1, 3, 3, 3, 2, 1, 0, 0)


def played(got):
    """What a watch file says after the start and three hits."""
    assert got is not None and got["hits"] == HITS
    assert got["vars"] == (3, -7) and got["on"] and got["held"] is None
    assert 50000 < got["timers"][0] <= 60000 and got["timers"][1] == -1


def text_mode(tmp_path, blk_text, port, key="w-1"):
    """The mode as a text runtime's folder -> (folder, its switches as they are hit)."""
    sw = list(port["switches"])[:3]
    d = tmp_path / "modes"
    d.mkdir()
    (d / "1_w.mode").write_text("name = W\ntitle = W\nseconds = 0\npoints = 0\n")
    (d / "1_w.blk").write_text(blk_text(program(sw), port, watch=key))
    return d, [sw[0], sw[1], sw[1], sw[1]]


def file_of(path):
    return C.parse(path.read_bytes()) if path.exists() else None


def ask_to_stop(path, got, done):
    """Step pressed as soon as the file is there; what the mode says as it waits at the block goes in *got*."""
    asked = False
    while not done.is_set():
        try:
            now = file_of(path)
            if now and not asked:
                with open(path, "r+b") as f:
                    f.seek(C.CTL)
                    f.write(b"\1\0\0\0")
                asked = True
            elif now and now["held"] is not None:
                got.append(now)
                with open(path, "r+b") as f:                    # let go of
                    f.seek(C.CTL)
                    f.write(bytes(8))
                return
        except OSError:
            pass
        time.sleep(0.001)


# ============================================================================ the text the runtimes read
@pytest.fixture(scope="module")
def spk():
    return T39._load("spkblocks2392", os.path.join(MODES, "spkblocks.py"))


@pytest.fixture(scope="module")
def mk():
    return T39._load("mkspk2392", os.path.join(MODES, "mkspkmodes.py"))


def test_only_a_watched_build_has_the_ids(spk, mk):
    port = mk.load_port(T39.LOONEY[0])
    prog = program(list(port["switches"])[:3])
    plain, watched = spk.blk_text(prog, port), spk.blk_text(prog, port, watch="w")
    assert "bwatch" not in plain and " at " not in plain
    assert [w for w in watched.split() if w == "at"] == ["at"] * len(HITS)
    names = spk.watch_names(prog)
    assert names["paths"] == [p for p, _b in BW.block_ids(prog)] and len(names["paths"]) == len(HITS)
    assert names["vars"] == ["hits", "big"] and names["timers"] == ["fuse", "spare"]


# ============================================================================ Godot: Looney Tunes and BoF
def _env(monkeypatch, folder):
    monkeypatch.setenv("PAD_BLK_DIR", folder)
    if sys.platform == "win32":
        monkeypatch.setenv("WSLENV", "PAD_BLK_DIR")


def test_godot(godot, spk, mk, tmp_path, monkeypatch):                                                  # noqa: F811
    (run, path), proj = godot
    d, hits = text_mode(tmp_path, spk.blk_text, mk.load_port(T39.LOONEY[0]))
    args = ["--headless", "--path", path(str(proj)), "--script", path(os.path.join(T39.GODOT_DIR, "BlocksStandIn.gd")),
            "--", path(os.path.join(T39.GODOT_DIR, "pad_blocks.gd")), path(str(d)), "none"] + hits
    out = run(args)                                             # as on a machine: nobody watches
    assert out.returncode == 0 and "SCRIPT ERROR" not in out.stdout + out.stderr, out.stdout + out.stderr
    assert not list(tmp_path.glob("blk_*"))
    _env(monkeypatch, path(str(tmp_path)))
    out = run(args)
    assert out.returncode == 0 and "SCRIPT ERROR" not in out.stdout + out.stderr, out.stdout + out.stderr
    file = tmp_path / "blk_w-1"
    played(file_of(file))
    file.unlink()
    got, done = [], threading.Event()
    t = threading.Thread(target=ask_to_stop, args=(file, got, done), daemon=True)
    t.start()
    try:
        out = run(args)
    finally:
        done.set()
        t.join(5)
    assert got and got[0]["hits"][got[0]["held"]] == 1, out.stdout + out.stderr
    played(file_of(file))


#: ask_to_stop for a runtime that maps its file: beside it on Linux, as the emulator's helper is. Argument: the file.
ASK = """import struct, sys, time
end = time.time() + 20
asked = 0
while time.time() < end:
    try:
        f = open(sys.argv[1], 'r+b')
    except OSError:
        continue
    b = f.read()
    if len(b) < 64 or not b[0]:
        continue
    held = struct.unpack_from('<I', b, 52)[0]
    if held:
        print('HELD', held - 1, struct.unpack_from('<I', b, 64 + 4 * (held - 1))[0])
        f.seek(48)
        f.write(bytes(8))
        break
    if not asked:
        f.seek(48)
        f.write(bytes([1, 0, 0, 0]))
        asked = 1
"""


def test_unity(standin, spk, mk, tmp_path):                                                             # noqa: F811
    run, path, exe = standin
    d, hits = text_mode(tmp_path, spk.blk_text, mk.load_port(T39.UNITY[0]))

    def go(env=""):
        out = run("%s mono '%s' '%s' none %s" % (env, path(str(exe)), path(str(d)), " ".join("'%s'" % h for h in hits)))
        text = out.stdout + out.stderr
        assert out.returncode == 0 and "a block failed" not in text and "can not be watched" not in text, text
        return text
    go()                                                        # as on a machine: nobody watches
    assert not list(tmp_path.glob("blk_*"))
    env = "PAD_BLK_DIR='%s'" % path(str(tmp_path))
    go(env)
    played(file_of(tmp_path / "blk_w-1"))
    (tmp_path / "ask.py").write_text(ASK)
    (tmp_path / "ask.sh").write_text(
        "d=$(mktemp -d)\npython3 '%s' $d/blk_w-1 &\nPAD_BLK_DIR=$d mono '%s' '%s' none '%s' $(yes '%s' | head -3000) "
        ">/dev/null\nwait\nrm -r $d\n" % (path(str(tmp_path / "ask.py")), path(str(exe)), path(str(d)), hits[0], hits[1]),
        newline="\n")
    out = run("bash '%s'" % path(str(tmp_path / "ask.sh")))
    word, _k, times = out.stdout.split()                        # stopped before a block, with its hit counted
    assert word == "HELD" and int(times) >= 1, out.stderr


class _ProcRun:
    """The P-ROC runtime on test_pad2039's stand-in game, with a clock of its own."""

    def __init__(self, tmp_path, monkeypatch, port, modes):
        monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "m.log"))
        self.pm = pm = T39._load("pad_padmodes_proc_t2392", os.path.join(MODES, "proc", "padmodes_proc.py"))
        # a watched run swaps padblocks_proc's own time for a WatchClock; that module can be shared with later tests
        # (its folder is on sys.path), whose clock would then stand still (PAD-2542)
        monkeypatch.setattr(pm.PBK, "time", pm.PBK.time)
        self.clock = [1000.0]
        monkeypatch.setattr(time, "time", lambda: self.clock[0])
        game = T39._Game(port)
        found, title = pm.load_modes(game, str(modes))
        monkeypatch.setattr(pm, "panel_layer", lambda g, m, secs, scr=None: ("panel", m["title"], secs, scr))
        self.r = pm._runtime_class(T39._Mode)(game, found, title)
        self.r.evt_game_starting()
        self.r.evt_ball_starting()
        self.wait(1)

    def wait(self, secs):
        for _ in range(int(secs * 20)):
            self.clock[0] += 0.05
            self.r.mode_tick()

    def hit(self, sws):
        for s in sws:
            self.r.pad_switch(T39._Sw(s))
            self.wait(1)


def test_proc(spk, mk, tmp_path, monkeypatch):
    port = mk.load_port(T39.RM)
    d, hits = text_mode(tmp_path, spk.blk_text, port)
    monkeypatch.delenv("PAD_BLK_DIR", raising=False)
    _ProcRun(tmp_path, monkeypatch, port, d).hit(hits)
    assert not list(tmp_path.glob("blk_*"))
    monkeypatch.setenv("PAD_BLK_DIR", str(tmp_path))
    run = _ProcRun(tmp_path, monkeypatch, port, d)
    run.hit(hits)
    file = tmp_path / "blk_w-1"
    got = file_of(file)
    played(got)
    # frozen: the helper says how long the game stood still; the mode's timer stands still with it
    run.clock[0] += 40
    with open(file, "r+b") as f:
        f.seek(56)
        f.write((40000).to_bytes(4, "little"))
    run.wait(1)
    assert 0 < got["timers"][0] - file_of(file)["timers"][0] < 1500
    assert "a block failed" not in (tmp_path / "m.log").read_text()


class _PinheckRig:
    """The Blocks of tools/pinheck_emu/blockwatch.py, with no emulator behind it."""

    def __init__(self):
        self.paths = {"spin": {"vars": (3,), "timers": (-1,), "on": True, "secs": None, "player": 1}}
        self.hits, self.stop, self.held, self.still = {"spin": [1, 0]}, set(), {}, False

    def files(self, _now):
        return self.paths

    def read(self, slug):
        return dict(self.paths[slug], hits=tuple(self.hits[slug]), held=self.held.get(slug))

    def control(self, slug, cmd):
        (self.stop.add if cmd else self.stop.discard)(slug)
        self.held.pop(slug, None)

    def paused(self):
        return self.still

    def turn(self, on):
        self.still = on


def test_a_pinheck_game_is_watched_over_a_socket(tmp_path):
    """The window's Server and the tab's SocketHelper: the run is checked, a pause ends with the app, a closed game
    ends the helper without an error."""
    pytest.importorskip("unicorn")
    import json
    from pinball_decryptor.webui.modes_blockwatch import SocketHelper
    sys.path.insert(0, os.path.join(ROOT, "tools", "pinheck_emu"))
    try:
        import blockwatch as PB
    finally:
        sys.path.pop(0)
    prg, rig = str(tmp_path / "GAME.PRG"), _PinheckRig()
    srv = PB.Server({"run": "r1"}, prg, lambda: rig)
    try:
        assert not list(SocketHelper(prg + ".watch.port", "r0", wait_s=0.1).stdout)   # another run's window
        h = SocketHelper(prg + ".watch.port", "r1", wait_s=5)
        assert json.loads(next(h.stdout)) == {"live": True}
        first = next(d for d in map(json.loads, h.stdout) if "mode" in d)
        assert first["mode"] == "spin" and first["hits"] == {"0": 1} and first["vars"] == [3]
        h.stdin.write("pause\n")
        for line in h.stdout:
            if json.loads(line).get("paused"):
                break
        assert rig.still
        h.stdin.close()                                         # the app closes: the game goes on
        assert not [ln for ln in h.stdout if json.loads(ln).get("live")]
        h.wait(5)
        t0 = time.monotonic()
        while rig.still and time.monotonic() - t0 < 5:
            time.sleep(0.01)
        assert not rig.still
    finally:
        srv.sock.close()


# ============================================================================ Jersey Jack
def test_jjp_is_watched_paused_and_stepped(tmp_path):
    """The real runtime around a fake game, the mode as Try it builds it, and the helper the Modes tab starts: the same
    checks as on the makers' emulators (scripts/proof_pad2392.py), a held game's clock and timers among them."""
    if not sys.platform.startswith("linux") or not shutil.which("gcc") or not shutil.which("g++"):
        pytest.skip("the runtime builds with gcc on Linux")
    from pinball_decryptor.plugins.jjp import block_modes as JB
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import proof_pad2392 as PP
    vm = os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "engine")
    jjp = os.path.join(ROOT, "tools", "jjp_emu")
    host, modes, blk = str(tmp_path / "host"), tmp_path / "modes", tmp_path / "blk"
    modes.mkdir()
    blk.mkdir()
    subprocess.run(["gcc", "-O1", "-w", "-std=gnu11", "-rdynamic", "-I" + vm, "-o", host,
                    os.path.join(ROOT, "tests", "jjp_watch_harness.c"), os.path.join(vm, "vm_engine.c"),
                    "-ldl", "-lpthread", "-lm"], check=True)
    prog = json.loads(json.dumps(PP.PROGRAM).replace("SHOT", "switch_target"))
    (modes / "w.cpp").write_text(JB.to_cpp(prog, "Watch proof", "w", watch="w"), encoding="utf-8")
    (modes / "w.mode").write_text(PP.MODE.replace("seconds = 0", "seconds = 600") + "code = w\n", encoding="utf-8")
    subprocess.run(["bash", os.path.join(jjp, "modes", "sdk", "build_code.sh"), str(modes / "w.cpp"),
                    str(modes / "w.so")], check=True, stdout=subprocess.DEVNULL)
    (blk / "watch.id").write_text("run-1", encoding="utf-8")
    with open(tmp_path / "log", "w", encoding="utf-8") as log:
        game = subprocess.Popen([host, str(modes), "90"], stdout=log, stderr=log, start_new_session=True,
                                env=dict(os.environ, PAD_BLK_DIR=str(blk)))
    try:
        (tmp_path / "pid").write_text(str(game.pid), encoding="utf-8")
        got = PP.drive([sys.executable, os.path.join(ROOT, "tools", "blkwatch_core.py"), str(blk), str(tmp_path / "pid"),
                        str(blk / "watch.id"), "run-1", "group"], "w", float(os.environ.get("PAD_FROZEN_S", "3")), 10)
        bad = [(what, seen) for what, ok, seen in got if not ok]
        assert len(got) > 8 and not bad, (bad, (tmp_path / "log").read_text(errors="replace")[-1500:])
        assert game.poll() is None
    finally:
        os.killpg(game.pid, signal.SIGKILL)
        game.wait()


# ============================================================================ which makers have it
def test_which_makers_show_the_running_block():
    class Maker:
        def __init__(self, key, era=""):
            self.key, self._era = key, era
    assert all(BW.offered(Maker(k)) for k in ("jjp", "pb", "spooky", "bof", "ap", "dp"))
    assert all(BW.offered(Maker("stern", e)) for e in ("spike2", "spike3"))
    assert not any(BW.offered(Maker(k)) for k in ("cgc", "pedretti", "williams"))
    assert not BW.offered(Maker("stern", "spike1"))


# ============================================================================ American Pinball and Dutch Pinball (PAD-2427)
def test_the_makers_made_from_spookys_modes_tab_watch_where_there_are_blocks():
    from pinball_decryptor.webui import modes_proc as P
    for key in P.MAKERS:
        src = P._rewrite(P._source(), key)
        assert ("WATCHES = True" in src) == (key in ("ap", "dp")), key
        assert "proc/blkwatch.sh" not in src


@pytest.mark.parametrize("label", ["houdini-21.10.25", "big_lebowski-1.15"])
def test_ap_and_dp_stage_a_watched_mode(label, tmp_path):
    mk = T39._load("mkproc2427", os.path.join(ROOT, "tools", "proc_modes", "mkprocmodes.py"))
    port = mk.load_port(label)
    modes = tmp_path / "modes"
    modes.mkdir()
    (modes / "1_w.mode").write_text("name = W\ntitle = W\nseconds = 0\npoints = 0\n")
    (modes / "1_w.blocks.json").write_text(json.dumps(program(list(port["switches"])[:3])))
    texts = {}
    for name, watch in (("plain", None), ("watched", BW.Watched())):
        mk.stage(str(modes), str(tmp_path / name), port, watch=watch)
        found = list((tmp_path / name).rglob("*.blk"))
        assert len(found) == 1
        texts[name] = found[0].read_text().splitlines()
    assert any(ln.startswith("bwatch ") for ln in texts["watched"])
    assert not any(ln.startswith("bwatch ") for ln in texts["plain"])


@pytest.mark.parametrize("rig, var", [("ap_emu", "AP"), ("dp_emu", "DP")])
def test_ap_and_dp_rigs_serve_the_watch_files(rig, var):
    with open(os.path.join(ROOT, "tools", rig, "run_game.sh"), encoding="utf-8") as f:
        run = f.read()
    assert run.index('rm -rf "$%s_RIG/blk"' % var) < run.index("PAD_BLK_DIR=$%s_RIG/blk" % var)
    with open(os.path.join(ROOT, "tools", rig, "blkwatch.sh"), "rb") as f:
        helper = f.read()
    assert b"\r" not in helper and helper.rstrip().endswith(b'"$1" group')


def test_the_spike_3_helper_is_asked_for_by_slot(monkeypatch):
    from pinball_decryptor.webui import emulate_core
    from pinball_decryptor.webui.emulate_core import spike3_watch_cmd
    monkeypatch.setattr(emulate_core, "linux_root_head", lambda: ["sudo", "-n"])      # a Linux without it has no rig
    assert [str(a) for a in spike3_watch_cmd(4)][-2:] == ["--watch", "4"]
