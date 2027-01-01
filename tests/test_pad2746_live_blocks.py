"""PAD-2746: a Blocks mode changed while it is tried goes into the running game on the other makers' emulators. Each
runtime's stand-in game gets a changed program the way the emulator's helper hands it over."""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import time
import types
import zlib

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import test_pad2392_watch as W                                                                          # noqa: E402
from test_pad2392_watch import C, T39, godot, mk, spk, standin                                           # noqa: E402,F401
from pinball_decryptor.core import block_watch as BW                                                     # noqa: E402
from pinball_decryptor.core import live_blocks as LC                                                     # noqa: E402
from pinball_decryptor.webui.modes_livechange import LiveChangeMixin                                     # noqa: E402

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


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc") or not shutil.which("g++"),
                    reason="Jersey Jack's runtime is built with gcc, on Linux")
def test_jersey_jack_takes_a_modes_new_code(tmp_path):
    """The mode runtime's own source around a fake game: the new library waits for the run, goes in, and plays."""
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import proof_pad2392 as PP
    from pinball_decryptor.plugins.jjp import block_modes as JB
    jjp, vm = os.path.join(ROOT, "tools", "jjp_emu"), os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "engine")
    modes, blk, host = tmp_path / "modes", tmp_path / "blk", str(tmp_path / "host")
    modes.mkdir()
    blk.mkdir()
    subprocess.run(["gcc", "-O1", "-w", "-std=gnu11", "-rdynamic", "-I" + vm, "-o", host,
                    os.path.join(ROOT, "tests", "jjp_watch_harness.c"), os.path.join(vm, "vm_engine.c"),
                    "-ldl", "-lpthread", "-lm"], check=True)

    def built(name, big, shot):
        prog = json.loads(json.dumps(PP.PROGRAM).replace("SHOT", shot))
        prog["scripts"][1]["do"][0]["value"] = N(big)
        cpp, so = tmp_path / name / "w.cpp", tmp_path / name / "w.so"
        cpp.parent.mkdir()
        cpp.write_text(JB.to_cpp(prog, "Watch proof", "w", watch="w"), encoding="utf-8")
        subprocess.run(["bash", os.path.join(jjp, "modes", "sdk", "build_code.sh"), str(cpp), str(so)], check=True,
                       stdout=subprocess.DEVNULL)
        return so.read_bytes()
    first, new, other = built("a", -7, "switch_target"), built("b", 42, "switch_target"), built("c", 43, "switch_other")
    (modes / "w.so").write_bytes(first)
    (modes / "w.mode").write_text(PP.MODE.replace("seconds = 0", "seconds = 600") + "code = w\n", encoding="utf-8")

    def until(what, seconds=15):
        end = time.time() + seconds
        while time.time() < end:
            got = what()
            if got:
                return got
            time.sleep(0.05)
        raise AssertionError((tmp_path / "log").read_text(errors="replace")[-1500:])

    def big(want):
        """The running mode's variable, as the helper reads it."""
        seen = C.parse((blk / "blk_w").read_bytes()) if (blk / "blk_w").exists() else None
        return bool(seen and seen["on"] and want in seen["vars"])

    def hand(serial, data):
        (blk / "x").write_bytes(b"%d\n" % serial + data)
        os.replace(blk / "x", blk / "live_w.swap")

    def said(text):
        done = blk / "live_w.done"
        return done.exists() and done.read_text().startswith(text)
    with open(tmp_path / "log", "w", encoding="utf-8") as log:
        game = subprocess.Popen([host, str(modes), "90"], stdout=log, stderr=log, env=dict(os.environ, PAD_BLK_DIR=str(blk)))
    try:
        until(lambda: big(-7))
        hand(1, new)
        until(lambda: said("1 wait\n"))
        time.sleep(0.6)
        assert big(-7)                                          # the run goes on by the old rules
        (blk / "w.stop").write_text("")
        until(lambda: said("1 ok\n"))
        (blk / "w.start").write_text("")
        until(lambda: big(42))
        (blk / "w.stop").write_text("")
        hand(2, other)
        until(lambda: said("2 no the mode uses a switch that no mode used when the game started"))
        for n in range(3, 13):                                  # ten in a row, and the game still plays
            hand(n, new if n % 2 else first)
            until(lambda: said("%d ok" % n))
        (blk / "w.start").write_text("")
        until(lambda: big(-7))
        assert game.poll() is None and not list(blk.glob("*.so"))
    finally:
        game.kill()
        game.wait()


# ---- the app's side: what differs, and what becomes of a save --------------------------------------
def _mode(points, sw):
    return {"name": "Ramps", "seconds": 20, "vars": [], "scripts": [
        {"hat": {"kind": "shot", "shot": sw, "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "shot", "shot": sw, "when": "running"},
         "do": [{"op": "score", "points": {"k": "num", "v": points}}]}]}


def _maker(name):
    if name in ("ap", "dp"):
        from pinball_decryptor.webui.modes_proc import _PM
        return _PM.maker(name)
    import importlib
    return importlib.import_module("pinball_decryptor.plugins.%s.custom_modes" % name)


@pytest.mark.parametrize("name,title", [("spooky", "beetlejuice"), ("spooky", "ultraman"), ("pb", ""), ("bof", ""),
                                        ("ap", "houdini"), ("dp", "big_lebowski")])
def test_only_what_the_blocks_changed_goes_in(name, title, tmp_path, monkeypatch):
    M = _maker(name)
    monkeypatch.setattr(M, "modes_root", lambda: str(tmp_path / "modes"))
    label = next(x["label"] for x in M.titles() if title in x["label"] and M.load_port(x["label"]))
    port = M.load_port(label)
    sw = list(port.get("switches") or port["shots"])[0]
    sw = sw if isinstance(sw, str) else sw[0]
    norm = M.blocks_module().normalize
    fn = M.new_mode(label, "Ramps", "blocks")

    def stage(folder, program=None):
        if program is not None:
            M.save_blocks(label, fn, norm(program))
        watch = BW.Watched()
        return LC.read(M.stage_try(label, str(tmp_path / folder), watch=watch)), watch
    first, watch = stage("a", _mode(1000, sw))
    again, _w = stage("b")
    assert list(first.blocks) == list(watch.modes) and len(first.blocks) == 1
    assert again.blocks == first.blocks and LC.why(first, again) == ""
    changed, _w = stage("b", _mode(7000, sw))
    assert LC.why(first, changed) == "" and changed.blocks != first.blocks
    M.save_blocks(label, M.new_mode(label, "Another", "blocks"), norm(_mode(3000, sw)))
    assert "a mode is new" in LC.why(first, stage("b")[0])


class _Base:
    def _watch_stop(self):
        self._watch_other = None


class _Tab(LiveChangeMixin, _Base):
    """The Modes tab as far as a change needs it; the helper is a list of what it was asked."""

    def __init__(self, folder):
        self.page, self.asked, self.posts, self.timers = {}, [], [], []
        self._trial, self._watch_other, self._watch_live, self._busy = None, None, False, False
        self._watch, self.now, self.folder = None, {}, folder
        self.ctx = types.SimpleNamespace(loop=types.SimpleNamespace(
            post=lambda f, *a: self.posts.append((f, a)), after=lambda _ms, f: self.timers.append(f)))
        self._init_livechange()

    def set(self, **k):
        self.page.update(k)

    def _say(self, _t):
        pass

    def _watch_show(self):
        pass

    def _bot_busy(self):
        return self._busy

    def _bot_elsewhere(self):
        return False

    def _watch_ask(self, line):
        self.asked.append(line)
        return True

    def start(self, **blocks):
        self._watch = BW.Watch({k: {"program": None} for k in blocks})
        self._watch_other = {"watched": BW.Watched()}
        self.now = LC.Staged(blocks, {"a.mode": "1"})
        self._change_begin("bof", "dune", LC.Staged(blocks, {"a.mode": "1"}), lambda _f, _w: self.now)
        self.turn()

    def save(self, rest="1", **blocks):
        self.now = LC.Staged(blocks, {"a.mode": rest})
        self._change_saved("bof", "dune", "Ramps")

    def turn(self):
        """Lets the workers finish, and the timer go once."""
        end = time.time() + 10
        while (self._change is not None and self._change["working"] and not self.posts) and time.time() < end:
            time.sleep(0.005)
        for f, a in self.posts[:]:
            self.posts.pop(0)
            f(*a)

    def tick(self):
        for f in self.timers[:]:
            self.timers.pop(0)
            f()

    def told(self):
        return (self.page["live_change"] or {}).get("text") or ""


@pytest.fixture
def tab(tmp_path):
    t = _Tab(tmp_path)
    yield t
    t._watch_stop()


def test_a_save_goes_to_the_helper_and_the_page_says_so(tab):
    tab.start(m=b"one")
    tab._watch_live = True
    tab.save(m=b"two")
    tab.turn()
    assert tab.asked == ["live m 1 " + base64.b64encode(b"two").decode()]
    assert tab._change_press("bof", "dune")                     # Try it does not start the game again for it
    tab._change_took({"took": "m", "serial": 1, "said": "wait"})
    assert "as soon as its run is over" in tab.told() and tab._change_press("bof", "dune")
    tab._change_took({"took": "m", "serial": 1, "said": "ok"})
    assert "are in the running game" in tab.told() and not tab._change_press("bof", "dune")
    tab.save(m=b"two")                                          # the same again: nothing to send
    tab.turn()
    assert len(tab.asked) == 1


def test_a_change_during_the_start_or_the_bot_waits(tab):
    tab.start(m=b"one")
    tab.save(m=b"two")
    assert not tab.asked and "once the game has started" in tab.told()
    tab._watch_live, tab._busy = True, True
    tab.tick()
    assert not tab.asked and "once the bot is done" in tab.told()
    tab._busy = False
    tab.tick()
    tab.turn()
    assert len(tab.asked) == 1


def test_a_change_only_a_start_can_take_says_why_and_try_it_starts(tab):
    tab.start(m=b"one")
    tab._watch_live = True
    tab.save(rest="2", m=b"two")
    tab.turn()
    assert not tab.asked and "start again, because" in tab.told() and tab.page["live_change"]["warn"]
    assert not tab._change_press("bof", "dune")
    tab.save(m=b"two")                                          # taken back: it goes in after all
    tab.turn()
    assert len(tab.asked) == 1
    tab._change_took({"took": "m", "serial": 1, "said": "no it has too many blocks"})
    assert "too many blocks" in tab.told() and not tab._change_press("bof", "dune")


def test_a_trial_another_title_and_a_game_that_ended_get_nothing(tab):
    tab._trial = ("x",)
    tab.start(m=b"one")
    tab._watch_live = True
    tab.save(m=b"two")
    assert tab._change is None and not tab.asked
    tab._trial = None
    tab.start(m=b"one")
    tab._change_saved("bof", "labyrinth", "Ramps")
    assert not tab.asked
    folder = tab._change["folder"]
    tab._watch_stop()
    tab.save(m=b"two")
    assert not tab.asked and tab.page["live_change"] is None and not os.path.exists(folder)


# ---- pinHeck: the modes are inside the game's program --------------------------------------------------
PH = os.path.join(ROOT, "tools", "spooky_emu", "modes", "pinheck")


def _blockwatch():
    pytest.importorskip("unicorn")
    sys.path.insert(0, os.path.join(ROOT, "tools", "pinheck_emu"))
    try:
        import blockwatch
    finally:
        sys.path.pop(0)
    return blockwatch


def test_pinheck_the_window_knows_the_runtimes_memory():
    """The places blockwatch.py counts from are the C's own, and every built runtime says where it is called."""
    PB = _blockwatch()
    with open(os.path.join(PH, "padblocks.c"), encoding="utf-8") as f:
        c = f.read()
    num = lambda n: int(re.search(r"#define %s\s+(0x[0-9A-Fa-f]+|\d+)u?\b" % n, c).group(1), 0)               # noqa: E731
    assert num("BLK_END") - num("BLK_RAM") == PB.BLK_SIZE and num("BLK_MAGIC") == PB.BK_MAGIC
    at, where = 0, {}
    size = {"u32": 4, "int": 4, "u8": 1, "char": 1}
    body = re.search(r"struct bglob \{(.*?)\n\};", c, re.S).group(1)
    for kind, names in re.findall(r"^    ((?:const )?(?:struct )?\w+) ([^;]+);", body, re.M):
        for n in names.split(","):
            name, many = re.match(r"\s*\**(\w+)(?:\[(\w+)\])?", n).groups()
            where[name] = at
            one = 4 if "*" in n else size.get(kind.split()[-1])
            if one is None:
                break
            at += one * ({"MAX_MODES": PB.MAX_MODES}.get(many) or int(many or 1))
        if "was_in_game" in where:
            break
    assert where["magic"] == 4
    assert where["last_balls"] - where["bm"] == PB.BM_LAST_BALLS
    assert where["was_in_game"] - where["bm"] == PB.BM_WAS_IN_GAME
    assert PB.SAVER_SIZE == 8 + 4 * 4 + 2 * num("SAVER_LAMPS")
    assert re.search(r"struct bsaver sv;[^\n]*\n\};", c)            # the last of struct bglob
    sys.path.insert(0, PH)
    try:
        import pinheck
    finally:
        sys.path.pop(0)
    for fn in os.listdir(os.path.join(PH, "prebuilt")):
        if fn.endswith(".map"):
            got = pinheck.watch_places(fn[len("padheck_"):-4])
            assert set(got) == {"at", "layout", "entry"}


def test_pinheck_changes_that_follow_each_other_go_in_as_the_last(monkeypatch):
    PB = _blockwatch()
    import threading
    b = object.__new__(PB.Blocks)
    b.conf, b.new, b.serials, b.answers, b.newest, b._making = {"entry": 1}, None, {}, {}, 0, threading.Lock()
    read = []

    def program(want):
        read.append(want["prg"])
        return "no it cannot" if want["prg"] == b"bad" else {"prg": want["prg"]}
    b._read_program = program

    def data(prg):
        return zlib.compress(json.dumps({"prg": base64.b64encode(prg).decode(), "slots": {}, "blocks": {}}).encode())

    def until(fn):
        end = time.time() + 5
        while not fn() and time.time() < end:
            time.sleep(0.01)
        return fn()
    with b._making:                                             # the first is still being read as the second comes
        assert b.put_live("one", 1, data(b"a")) == "" and b.put_live("two", 2, data(b"b")) == ""
    assert until(lambda: b.new)
    assert read == [b"b"] and b.new["serials"] == {"one": 1, "two": 2}
    assert b.put_live("one", 3, data(b"bad")) == ""
    assert until(lambda: b.said_live("one")) == (3, "no it cannot") and b.new is None
    assert b.put_live("one", 4, b"half") == "the change did not arrive whole"
    b.conf = {}
    assert b.put_live("one", 5, data(b"a"))


def test_pinheck_gets_the_whole_program():
    from pinball_decryptor.webui.modes_livechange import LiveChangeMixin
    seen = {}

    class Module:
        @staticmethod
        def check(_label):
            return [], seen.get("problems", [])

        @staticmethod
        def prg_change(label, stock, watched):
            watched.modes["m"] = {"paths": ["0", "1"]}
            watched.slots[3] = "m"
            return b"PRG", {"m": b"text"}, {"PRG": "x"}
    make, build = LiveChangeMixin._change_prg(Module, "jetsons", "stock.zip")
    got = make(None, BW.Watched())
    assert got.blocks == {"m": b"text"} and got.rest == {"PRG": "x"}
    sent = json.loads(zlib.decompress(build("m", b"text")))
    assert base64.b64decode(sent["prg"]) == b"PRG" and sent["slots"] == {"m": 3} and sent["blocks"] == {"m": 2}
    seen["problems"] = ["no start"]
    with pytest.raises(ValueError, match="no start"):
        make(None, BW.Watched())


# ---- Spike 3: the compiled mode goes into the jailed game's root ----------------------------------------
def test_spike3_hands_the_mode_over_once_the_game_is_up(tmp_path, monkeypatch, capsys):
    monkeypatch.syspath_prepend(os.path.join(ROOT, "tools", "spike3_emu"))
    L = pytest.importorskip("s3live")
    monkeypatch.setattr(L.s3keys, "game_pids", lambda _slot: [])
    with pytest.raises(SystemExit) as e:
        L.ready(1)
    assert e.value.code == 4 and "@@busy" in capsys.readouterr().out
    dump = tmp_path / "dump"
    dump.mkdir()
    assert not L.armed(str(dump))
    (dump / "mode.log").write_text("  66 [pad] armed: 1 mode(s)\n")
    assert L.armed(str(dump))
    (tmp_path / "one.so").write_bytes(b"ELF")
    L.put(str(tmp_path / "one.so"), str(dump / "pad_live_m.so"), 0o755)
    assert sorted(os.listdir(dump)) == ["mode.log", "pad_live_m.so"]
