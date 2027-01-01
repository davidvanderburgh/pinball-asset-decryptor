"""PAD-2338: watch a Blocks mode run - the numbering, the watched build, the stop at a block, the helper, the page."""
import glob
import json
import os
import queue
import re
import shutil
import struct
import subprocess
import sys
import threading
import time

import pytest

from pinball_decryptor.core import block_watch as BW
from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import mode_tryit as MT

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
EXAMPLES = sorted(glob.glob(os.path.join(ROOT, "tests", "mode_examples", "blocks", "*.json")))
SHOTS = ["Left ramp", "Right ramp", "Building", "Big loop", "Maser target"]


def _load(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("program", data) if "scripts" not in data else data


def _at(program, path):
    here = program
    for part in path.split("/"):
        here = here[int(part)] if isinstance(here, list) else here[part]
    return here


def starter():
    return json.loads(json.dumps(BM.starter("RAMP RUSH", SHOTS)))


# ---- the numbering ---------------------------------------------------------------------------------
@pytest.mark.parametrize("path", EXAMPLES, ids=os.path.basename)
def test_a_path_is_the_editors_own_and_the_same_after_normalize(path):
    raw = _load(path)
    ids = BW.block_ids(raw)
    assert len(ids) > 5
    assert all(_at(raw, p) is b for p, b in ids)
    assert [p for p, _b in BW.block_ids(BM.normalize(raw))] == [p for p, _b in ids]


def test_a_damaged_file_keeps_its_places():
    p = {"scripts": ["x", {"hat": {"kind": "mode_start"}, "do": [None, {"op": "if", "then": [{"op": "log"}]}]}, 3]}
    assert [x for x, _b in BW.block_ids(p)] == ["scripts/1/hat", "scripts/1/do/1", "scripts/1/do/1/then/0"]
    assert BW.block_ids(None) == [] and BW.block_ids({"scripts": 4}) == []


# ---- the build -------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", EXAMPLES, ids=os.path.basename)
def test_only_the_watched_build_has_probes_and_nothing_else_differs(path):
    raw = _load(path)
    plain, seen = BM.to_c(raw, "demo"), BM.to_c(raw, "demo", probes=True)
    assert "blk_" not in plain and "blk_watch.h" not in plain
    ids = [int(x) for x in re.findall(r"\bblk_at\((\d+)\);", seen)]
    paths = BM.watch_names(raw)[0]
    assert ids and max(ids) < len(paths)
    assert {i for i, p in enumerate(paths) if p.endswith("/hat")} <= set(ids)
    # taking the probes out again gives the card's own file
    out = re.sub(r"static void blk_values\(void\)\n.*?(?=static const struct pm_mode )", "", seen, flags=re.S)
    out = re.sub(r"(?m)^(#define BLK_\w+ .*|#include \"blk_watch.h\"| *blk_at\(\d+\);)\n", "", out)
    assert out.replace(".tick = blk_tick,", ".tick = on_tick,") == plain


def _cc():
    if not sys.platform.startswith("linux"):
        pytest.skip("the desk harness needs a Linux linker")
    cc = shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")
    return cc or pytest.skip("no host C compiler")


def build(tmp_path, program, slug="demo"):
    (tmp_path / "dump").mkdir(exist_ok=True)
    src = tmp_path / (slug + ".c")
    src.write_text(BM.to_c(program, slug, probes=True), encoding="utf-8")
    exe = tmp_path / slug
    r = subprocess.run([_cc(), "-std=gnu17", "-Wall", "-Wextra", "-Wno-unused-parameter", "-I", SDK,
                        "-I", os.path.join(SDK, "examples"), '-DBLK_DIR="%s"' % (tmp_path / "dump"), "-o", str(exe),
                        os.path.join(SDK, "examples", "desk_harness.c"), str(src)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "warning" not in r.stderr.lower(), r.stderr
    return exe, tmp_path / "dump" / ("blk_" + slug)


@pytest.mark.parametrize("path", EXAMPLES, ids=os.path.basename)
def test_every_example_compiles_with_its_probes(tmp_path, path):
    raw = _load(path)
    build(tmp_path, raw)


def read(path, program):
    paths, names, timers = BM.watch_names(program)
    with open(path, "rb") as f:
        data = f.read()
    head = struct.unpack_from("<16I", data)
    nb, nv, nt = head[2:5]
    hits = struct.unpack_from("<%dI" % nb, data, 64)
    at = 64 + 4 * nb
    ms = struct.unpack_from("<%di" % nt, data, at)
    at = (at + 4 * nt + 7) & ~7
    assert len(data) == at + 8 * nv
    return head, {p: h for p, h in zip(paths, hits) if h}, dict(zip(names, struct.unpack_from("<%dq" % nv, data, at))), \
        dict(zip(timers, ms))


PLAY = ("new_game", "shot", "Left ramp", "shot", "Left ramp", "shot", "Left ramp", "shot", "Right ramp", "shot",
        "Building", "tick", 2)


def test_the_file_says_which_blocks_ran_and_what_the_variables_are(tmp_path):
    p = starter()
    exe, said = build(tmp_path, p)
    out = subprocess.run([str(exe)] + [str(a) for a in PLAY], capture_output=True, text=True, timeout=60).stdout
    assert "START (a block)" in out
    head, hits, var, _t = read(said, p)
    assert head[0] == 0x424C4B57 and head[5] == 1 and 0 < head[6] <= 35 and head[7] == 1 and head[13] == 0
    assert hits["scripts/0/hat"] == 3 and hits["scripts/0/do/0"] == 3 and hits["scripts/0/do/0/then/0"] == 1
    assert hits["scripts/1/hat"] == 1 and hits["scripts/2/hat"] == 2
    assert list(var) == ["combo"] and var["combo"] >= 2


def test_a_stop_with_nobody_there_lets_go_and_the_game_plays_on(tmp_path):
    p = starter()
    exe, said = build(tmp_path, p)
    subprocess.run([str(exe), "new_game", "shot", "Left ramp", "tick", "2"], capture_output=True, timeout=60)
    with open(said, "r+b") as f:
        f.seek(48)
        f.write(struct.pack("<I", 1))
    r = subprocess.run([str(exe)] + [str(a) for a in PLAY], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "START (a block)" in r.stdout
    assert read(said, p)[0][12:14] == (0, 0)


def test_stepping_goes_block_by_block_in_the_programs_order(tmp_path):
    p = starter()
    exe, said = build(tmp_path, p)
    subprocess.run([str(exe), "new_game", "shot", "Left ramp", "tick", "2"], capture_output=True, timeout=60)
    fd = os.open(said, os.O_RDWR)
    os.pwrite(fd, struct.pack("<I", 1), 48)
    order, paths = [], BM.watch_names(p)[0]
    run = subprocess.Popen([str(exe)] + [str(a) for a in PLAY], stdout=subprocess.PIPE, text=True)
    t0 = time.monotonic()
    while run.poll() is None and time.monotonic() - t0 < 50:
        held = struct.unpack("<I", os.pread(fd, 4, 52))[0]
        if held:
            order.append(paths[held - 1])
            os.pwrite(fd, struct.pack("<II", 1, 0), 48)      # Step
    os.close(fd)
    assert run.wait(5) == 0
    assert order[:2] == ["scripts/0/hat", "scripts/0/do/0"]
    at = order.index("scripts/0/do/0/then/0")
    assert order[at + 1] == "scripts/1/hat" and order[at + 2] == "scripts/1/do/0"


# ---- the helper beside the game --------------------------------------------------------------------
class Emulator:
    """The switch block with its Pause (a toggle, served a little later, as padglhost's is), and a game that can stop."""

    def __init__(self, dump):
        import padsw
        self.padsw, self.dump = padsw, dump
        self.path = str(dump / "padsw")
        with open(self.path, "wb") as f:
            f.write(struct.pack("<I", padsw.MAGIC) + bytes(4092))
        self.fd = os.open(self.path, os.O_RDWR)
        self.served, self.live = 0, True
        self.deaf = 0
        threading.Thread(target=self._serve, daemon=True).start()

    def u32(self, at):
        return struct.unpack("<I", os.pread(self.fd, 4, at))[0]

    @property
    def paused(self):
        return self.u32(self.padsw.OFF_PAUSED)

    def press(self):
        os.pwrite(self.fd, struct.pack("<I", self.u32(self.padsw.OFF_PAUSE_REQ) + 1), self.padsw.OFF_PAUSE_REQ)

    def _serve(self):
        while self.live:
            req = self.u32(self.padsw.OFF_PAUSE_REQ)
            if req != self.served:
                self.served = req
                if self.deaf:
                    self.deaf -= 1
                else:
                    time.sleep(0.02)
                    os.pwrite(self.fd, struct.pack("<I", 1 - self.paused), self.padsw.OFF_PAUSED)
            time.sleep(0.002)


def mode_file(path, hits=(0, 0, 0), var=(0,), cmd=0, held=0, timers=(-1,), on=1):
    head = [0x424C4B57, 1, len(hits), len(var), len(timers), on, 30, 1, 0, 0, 0, 0, cmd, held, 0, 0]
    data = struct.pack("<16I%dI%di" % (len(hits), len(timers)), *head, *hits, *timers)
    data += bytes(-len(data) % 8) + struct.pack("<%dq" % len(var), *var)
    with open(path, "wb") as f:
        f.write(data)


def ctl(path):
    with open(path, "rb") as f:
        return struct.unpack_from("<II", f.read(), 48)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    if not sys.platform.startswith("linux"):
        pytest.skip("the helper runs beside the game, on Linux")
    monkeypatch.syspath_prepend(os.path.join(ROOT, "tools", "spike2_emu"))
    emu = Emulator(tmp_path)
    mode_file(tmp_path / "blk_demo")
    env = dict(os.environ, PAD_SW_FILE=emu.path)
    run = subprocess.Popen([sys.executable, os.path.join(ROOT, "tools", "spike2_emu", "modes", "blkwatch.py")],
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
    emu.run, emu.lines = run, []

    def pump():
        for x in iter(run.stdout.readline, ""):
            emu.lines.append(json.loads(x))
    threading.Thread(target=pump, daemon=True).start()
    yield emu
    emu.live = False
    if run.poll() is None:
        run.kill()


def until(what, s=6):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        if what():
            return
        time.sleep(0.005)
    raise AssertionError("it never came")


def say(emu, line):
    emu.run.stdin.write(line + "\n")
    emu.run.stdin.flush()


def test_the_helper_tells_what_changed_and_only_that(rig, tmp_path):
    blk = tmp_path / "blk_demo"
    until(lambda: any("vars" in x for x in rig.lines))
    first = next(x for x in rig.lines if "vars" in x)
    assert first["mode"] == "demo" and first["on"] is True and first["secs"] == 30 and "hits" not in first
    mode_file(blk, hits=(2, 0, 1), var=(7,))
    until(lambda: any("hits" in x for x in rig.lines))
    assert [x for x in rig.lines if "hits" in x] == [{"mode": "demo", "hits": {"0": 2, "2": 1}, "vars": [7]}]
    os.remove(blk)
    until(lambda: {"gone": "demo"} in rig.lines)


def test_pause_step_resume(rig, tmp_path):
    blk = tmp_path / "blk_demo"
    until(lambda: rig.lines)
    say(rig, "pause")
    until(lambda: rig.paused)
    say(rig, "step demo")
    until(lambda: not rig.paused and ctl(blk) == (1, 0))
    mode_file(blk, hits=(1, 0, 0), held=1)                       # the game stopped before block 0
    until(lambda: rig.paused)
    assert ctl(blk) == (0, 1)                                    # held for as long as the game is frozen
    until(lambda: any(x.get("held") == 0 for x in rig.lines))
    say(rig, "pause")                                            # already stopped there: it stays
    time.sleep(0.2)
    assert rig.paused and ctl(blk) == (0, 1)
    say(rig, "resume")
    until(lambda: not rig.paused and ctl(blk) == (0, 0))


def test_the_game_windows_own_pause_key_lets_a_held_mode_go(rig, tmp_path):
    blk = tmp_path / "blk_demo"
    until(lambda: rig.lines)
    say(rig, "step demo")
    until(lambda: ctl(blk) == (1, 0))
    mode_file(blk, hits=(1, 0, 0), held=1)
    until(lambda: rig.paused and any(x.get("held") == 0 for x in rig.lines))
    rig.press()
    until(lambda: ctl(blk) == (0, 0))
    time.sleep(0.2)
    assert not rig.paused


def test_a_press_nobody_served_is_made_again(rig):
    until(lambda: rig.lines)
    rig.deaf = 1
    say(rig, "pause")
    until(lambda: rig.paused)
    time.sleep(1.8)
    assert rig.paused


def test_nothing_is_left_stopped_when_the_app_goes_away(rig, tmp_path):
    until(lambda: rig.lines)
    say(rig, "step demo")
    until(lambda: ctl(tmp_path / "blk_demo") == (1, 0))
    mode_file(tmp_path / "blk_demo", hits=(1, 0, 0), held=1)
    until(lambda: rig.paused)
    rig.run.stdin.close()
    assert rig.run.wait(6) == 0
    assert not rig.paused and ctl(tmp_path / "blk_demo") == (0, 0)


# ---- what the page is told -------------------------------------------------------------------------
def test_the_model_turns_reports_into_places_and_names():
    p = starter()
    paths, names, timers = BM.watch_names(p)
    w = BW.Watch({"demo": {"program": BM.normalize(p), "paths": paths, "vars": names, "timers": timers}})
    w.feed({"mode": "demo", "hits": {"0": 3, "2": 1}, "vars": [4], "on": True, "secs": 20, "player": 1, "held": None,
            "timers": []})
    s = w.state("demo", p)
    assert set(s["ran"]) == {paths[0], paths[2]} and s["vars"] == {"combo": 4} and s["secs"] == 20
    assert not s["stale"] and s["held"] == ""
    w.feed({"mode": "demo", "held": 2})
    w.feed({"paused": True})
    s = w.state("demo", p)
    assert s["held"] == paths[2] and s["paused"]
    p["scripts"][0]["do"].pop()
    assert w.state("demo", p)["stale"]


# ---- the app's side: the watched build, the helper's life beside the run, the page's one key ----------------------
class _Loop:
    """The UI loop, run by hand."""
    def __init__(self):
        self.todo = queue.Queue()

    def post(self, fn, *a):
        self.todo.put((fn, a))

    def after(self, _ms, fn, *a):
        self.todo.put((fn, a))

    def run(self, until, seconds=5):
        end = time.monotonic() + seconds
        while not until() and time.monotonic() < end:
            try:
                fn, a = self.todo.get(timeout=.05)
            except queue.Empty:
                continue
            fn(*a)
        assert until()


class _Proc:
    """The helper: what it is told, and lines to say."""
    def __init__(self, cmd, **_kw):
        self.cmd, self.told, self.lines, self.ended = cmd, [], queue.Queue(), False
        self.stdin = self
        self.stdout = iter(self.lines.get, None)

    def write(self, text):
        self.told.append(text.strip())

    def flush(self):
        pass

    def close(self):
        self.ended = True
        self.lines.put(None)

    def wait(self, _seconds=None):
        return 0

    def kill(self):
        raise AssertionError("it ends by itself")


def _host(tmp_path, compiles=True):
    from pinball_decryptor.webui.modes_blockwatch import BlockWatchMixin

    class Host(BlockWatchMixin):
        def __init__(self):
            self.ctx = type("C", (), {"loop": _Loop()})()
            self.keys, self.said, self.ran, self.procs = {}, [], [], []
            self._tryit, self._tryit_live = {"state": "idle"}, None
            self._tryit_base, self._code_slug = str(tmp_path / "base"), None
            self._init_blockwatch()
            self._watch_popen = self._start

        def _start(self, cmd, **kw):
            self.procs.append(_Proc(cmd, **kw))
            return self.procs[-1]

        def set(self, **kw):
            self.keys.update(kw)

        def get(self, key):
            return self.keys.get(key)

        def _say(self, text):
            self.said.append(text)

        def _tryit_cancelled(self):
            return False

        def _trial_modes(self, where):                  # PAD-2665: no other values are being tried
            return None

        def _rig_cmd(self, *a):
            return list(a)

        def compile_cmd(self, out, sources, arch="arm", live=False):
            self.live = live
            return [out] + list(sources)

        def _live_blocks_built(self, base_object, modes, arch="arm"):
            self.base_object = base_object

        def _run(self, cmd, cancel=None):
            self.ran.append(cmd)
            if compiles:
                with open(cmd[0], "wb") as f:
                    f.write(b"watched")
            return compiles, "" if compiles else "error: no"

    return Host()


def _built(tmp_path, **kw):
    project = str(tmp_path / "project")
    os.makedirs(project)
    slug = BM.new_blocks_mode(project, "RAMP RUSH", example="ramps")[0]
    host, stage = _host(tmp_path, **kw), tmp_path / "stage"
    stage.mkdir()
    (stage / MT.OBJECT_NAME).write_bytes(b"plain")
    codes = MT.code_mode_sources(project)
    return host, slug, BM.load(project, slug), host._watch_build(project, codes, str(stage)), stage


def _live(host, slug, program, modes):
    host._code_slug = slug
    host._watch_opened(slug, program)
    host._tryit, host._tryit_live = {"state": "live"}, {"watch": modes}
    host._watch_follow()
    end = time.monotonic() + 5
    while host._watch_proc is None and time.monotonic() < end:
        time.sleep(.01)
    return host.procs[-1]


def test_the_watched_build_takes_the_stages_place_and_leaves_the_project_alone(tmp_path):
    host, slug, _p, modes, stage = _built(tmp_path)
    assert list(modes) == [slug] and (stage / MT.OBJECT_NAME).read_bytes() == b"watched"
    assert all("project" not in os.path.relpath(src, str(tmp_path)).split(os.sep)[0] for src in host.ran[0][1:])


def test_a_watched_build_that_fails_leaves_the_plain_one(tmp_path):
    host, _s, _p, modes, stage = _built(tmp_path, compiles=False)
    assert modes is None and (stage / MT.OBJECT_NAME).read_bytes() == b"plain"
    assert "will not light up" in host.said[-1]


def test_the_helper_lives_as_long_as_the_run(tmp_path):
    host, slug, program, modes, _st = _built(tmp_path)
    proc = _live(host, slug, program, modes)
    assert proc.cmd == ["modes/tryit.sh", "watch"] and host.keys["watch"]["slug"] == slug
    host._watch_follow()
    assert len(host.procs) == 1                                     # one a run
    proc.lines.put("wsl: a warning\n")                             # not from the helper
    proc.lines.put(json.dumps({"paused": True, "stepping": False}) + "\n")
    host.ctx.loop.run(lambda: host.keys["watch"] and host.keys["watch"]["paused"])
    host.watch_step()
    assert proc.told == ["step " + slug] and host.keys["watch"]["stepping"]
    host.watch_resume()
    host.watch_pause()
    assert proc.told[1:] == ["resume", "pause"]
    host._tryit_live = None                                         # the run ended
    host._watch_follow()
    end = time.monotonic() + 5
    while not proc.ended and time.monotonic() < end:
        time.sleep(.01)
    assert proc.ended and host.keys["watch"] is None
    host.watch_pause()                                              # pressed as it ended: nothing to tell
    assert proc.told[1:] == ["resume", "pause"]


def test_an_edited_mode_and_another_mode_say_so(tmp_path):
    host, slug, program, modes, _st = _built(tmp_path)
    _live(host, slug, program, modes)
    edited = json.loads(json.dumps(program))
    edited["scripts"].pop()
    host._watch_opened(slug, edited)
    assert host.keys["watch"]["stale"]
    host._watch_opened(slug, program)
    assert not host.keys["watch"]["stale"]
    host._code_slug = "other"
    host._watch_opened("other", program)
    assert host.keys["watch"] == {"slug": "other", "absent": True}
    host.watch_step()                                               # it has no block here to stop at
    assert not host.procs[-1].told
    host._code_slug = None                                          # a form mode opened
    host._watch_follow()
    assert host.keys["watch"] is None
    host._watch_stop()
