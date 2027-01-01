"""PAD-2735: Rewind for every maker's emulator, and for games that are several programs.

tools/rewind/rwgroup.c takes a whole run back. Two programs that must always agree are taken back over and over here
(Linux, root: it holds other programs with ptrace). The rest is what stands around the game: the windows' link, the
switches the player holds, the tick on each Emulate tab and the files each package ships.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import types

import pytest

from tests.webui_harness import web_app

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(REPO, "tools")
REWIND = os.path.join(TOOLS, "rewind")
sys.path.insert(0, REWIND)
import rwctl  # noqa: E402
import rwlink  # noqa: E402


def _read(*parts):
    with open(os.path.join(REPO, *parts), encoding="utf-8") as f:
        return f.read()


# --- the daemon --------------------------------------------------------------

def test_the_shipped_daemon_is_built_from_these_sources():
    files = re.search(r'FILES="([^"]+)"', _read("tools", "rewind", "build.sh")).group(1).split()
    h = hashlib.sha256()
    for f in files:
        with open(os.path.join(REWIND, f), "rb") as fh:
            h.update(fh.read().replace(b"\r", b""))
    with open(os.path.join(REWIND, "rwgroup_x86_64"), "rb") as fh:
        assert b"rwgroup-src-" + h.hexdigest()[:16].encode() in fh.read(), \
            "run tools/rewind/build.sh: rwgroup_x86_64 is older than its source"


def _until(what, secs=10.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        got = what()
        if got:
            return got
        time.sleep(0.01)
    return None


@pytest.mark.skipif(not sys.platform.startswith("linux") or os.uname().machine != "x86_64" or os.geteuid() != 0,
                    reason="holds other programs: an x86 Linux and root")
def test_two_programs_go_back_together_and_still_agree(tmp_path):
    d = str(tmp_path)
    exe = os.path.join(d, "rwgroup")
    shutil.copy(os.path.join(REWIND, "rwgroup_x86_64"), exe)
    os.chmod(exe, 0o755)
    pair = subprocess.Popen([sys.executable, os.path.join(REPO, "tests", "rewind_pair.py"), d])
    daemon = None
    try:
        count = os.path.join(d, "count")
        assert _until(lambda: os.path.exists(count) and os.path.getsize(count) > 50)
        pids = [pair.pid] + [int(p) for p in subprocess.run(
            ["pgrep", "-P", str(pair.pid)], capture_output=True, text=True).stdout.split()]
        assert len(pids) > 1
        with open(os.path.join(d, "log"), "w") as log:
            daemon = subprocess.Popen(
                [exe, os.path.join(d, "rewind")] + [a for p in pids for a in ("--member", str(p))],
                stdout=log, stderr=log, env=dict(os.environ, PAD_REWIND_STEP_MS="200", PAD_REWIND_BACK_MS="1000"))
        ctl = rwctl.Ctl(os.path.join(d, "rewind"))
        assert _until(lambda: ctl.state()["on"] and ctl.state()["avail_ms"] > 0), _log(d)
        for _ in range(10):
            time.sleep(1.7)                     # longer than the way back: it gets past its first commands
            gen, end = ctl.state()["gen"], time.monotonic() + 20
            while ctl.state()["gen"] == gen and time.monotonic() < end:
                ctl.press()                     # too soon after the last one: there is nothing to go back to
                _until(lambda: ctl.state()["gen"] != gen, 0.5)
            assert ctl.state()["gen"] != gen, _log(d)
        size = os.path.getsize(count)
        assert _until(lambda: os.path.getsize(count) > size + 50), "the pair stopped counting"
        with open(count) as f:
            n = [int(x.split()[0]) for x in f.read().split("\n")[:-1]]
        assert sum(b <= a for a, b in zip(n, n[1:])) >= 5        # it did go back
        assert not os.path.exists(os.path.join(d, "wrong")), _log(d)
    finally:
        if daemon:
            daemon.terminate()
            daemon.wait(10)
        subprocess.run(["pkill", "-KILL", "-f", "rewind_pair.py " + d])
        pair.wait(10)


def _log(d):
    with open(os.path.join(d, "log")) as f:
        return f.read()[-3000:]


# --- what the player's hands do ----------------------------------------------

def test_held_switches_are_pressed_again_after_the_ones_let_go():
    h = rwlink.Hands(balls=(40, 41))
    for line in ("sw 11 1", "sw 12 1", "sw 12 0", "sw 40 0", "sw 41 1", "pause 0", "state", "balls 4 5"):
        h.sent(line)
    again = h.again()
    assert again == ["pause 0", "sw 12 0", "sw 11 1", "sw 41 1"]
    assert "sw 40 0" not in again          # a ball may lie there again


def test_the_link_runs_beside_the_rigs_own_script():
    cmd = ["wsl.exe", "-d", "X", "-u", "root", "--", "env", "PAD_SLOT=3", "bash", "/mnt/c/a b/tools/ap_emu/ctl.sh",
           "--stream"]
    assert rwlink.command(cmd) == cmd[:8] + ["python3", "/mnt/c/a b/tools/rewind/rwctl.py", "--stream",
                                             "/mnt/c/a b/tools/ap_emu"]


def test_the_link_tells_a_rewind_from_a_new_game():
    moved, none, shown = [], [], []
    link = rwlink.Link([], lambda _l: shown.append(link.run), moved.append, lambda: none.append(1))
    v = {"on": 1, "gen": 0, "none": 0, "back_ms": 0, "pid": 7, "ready": False}
    link.news(dict(v))
    assert shown == [{"ready": False}]
    link.news(dict(v, ready=True))
    assert not moved and link.run == {"ready": True}
    link.news(dict(v, ready=True, gen=1, back_ms=9800))
    assert rwlink.words(moved[0]) == "Back 10 seconds"
    link.news(dict(v, ready=True, gen=1, none=1))
    assert none == [1]
    link.news(dict(v, pid=8, gen=0))                # another game: nobody went back
    link.news(None)
    assert len(moved) == 1 and link.run is None
    assert link.press() is False


class _Rig:
    cmd = None
    hands = None

    def __init__(self):
        self.asked = []

    def ask(self, line):
        self.asked.append(line)


def test_a_window_without_a_history_has_no_button():
    class App(rwlink.Host):
        rig = _Rig()
        said = []

        def rewind_say(self, text):
            self.said.append(text)
    app = App()
    app.rewind_start()
    assert app.rewind_run() is None and app.rewind() is False and not app.said
    app.link = rwlink.Link([])
    app.link.v = {"on": 1, "ready": False}
    assert app.rewind() is False and app.said == [rwlink.NOTHING]
    app.rig.hands = rwlink.Hands()
    app.rig.hands.sent("sw 5 1")
    app._rewound({"back_ms": 1000})
    assert app.rig.asked == ["sw 5 1"] and app.said[-1] == "Back 1 second"


def test_a_window_file_is_written_again_when_it_is_not_the_one_last_written(tmp_path):
    """The program goes back ten seconds, its files do not (aprun.py)."""
    src = _read("tools", "ap_emu", "py", "aprun.py")
    ns = {"os": types.SimpleNamespace(stat=os.stat, rename=os.replace)}      # Linux's rename, on Windows too
    exec(src[src.index("_put_was = {}"):src.index("_ACTIVE = ")], ns)
    p = str(tmp_path / "active")
    ns["_put"](p, "1\n")
    was = dict(ns["_put_was"])
    ns["_put"](p, "1 2\n")
    time.sleep(0.02)
    ns["_put_was"].clear()
    ns["_put_was"].update(was)                      # what a rewind does to the program
    ns["_put"](p, "1\n")
    assert open(p).read() == "1\n"
    before = os.stat(p).st_mtime_ns
    ns["_put"](p, "1\n")
    assert os.stat(p).st_mtime_ns == before         # the same again costs nothing


# --- the tick ----------------------------------------------------------------

MAKERS = ("bof", "spooky", "ap", "pb", "dp", "pedretti", "cgc")
ALWAYS = ("spooky", "pedretti", "cgc")


@pytest.mark.parametrize("mfr", MAKERS)
def test_every_makers_start_takes_the_one_tick(monkeypatch, tmp_path, mfr):
    with web_app(tmp_path, mfr=mfr) as w:
        ns = "emulate_" + mfr
        svc = w.window.service(ns)
        state = w.state(ns)
        tip = state["tips"]["rewind"]
        assert "F8" in tip and "{" not in tip
        assert bool(state.get("rewind_needs_saves")) == (mfr not in ALWAYS)
        assert ("Allow save states" in tip) == (mfr not in ("pedretti", "cgc"))
        assert "PAD_REWIND=0" not in svc._saves_env()
        w.window.emulate_rewind_var.set(False)
        assert "PAD_REWIND=0" in svc._saves_env()


def test_a_spike3_start_takes_the_tick(monkeypatch):
    from pinball_decryptor.webui import emulate_core
    monkeypatch.setattr(emulate_core, "linux_root_head", lambda: [])     # a Linux that asks for a password has no command
    assert "--no-rewind" in emulate_core.spike3_launch_cmd("/c/x.raw", 3, 240, rewind=False)
    assert "--no-rewind" not in emulate_core.spike3_launch_cmd("/c/x.raw", 3, 240)
    assert "--no-rewind) export PAD_REWIND=0" in _read("tools", "spike3_emu", "s3launch.sh")
    js = _read("pinball_decryptor", "webui", "static", "js", "tabs", "emulate.js")
    assert "era3 || !s.rewind_offer" not in js


# --- help, packages, memory --------------------------------------------------

def test_every_makers_help_says_how():
    from pinball_decryptor.webui.help_content import HELP_CONTENT
    for key in ["Emulate", "Emulate Spike1"] + ["Emulate " + k for k in
                                                ("CGC", "Pedretti", "DP", "AP", "PB", "BoF", "Spooky")]:
        text = json.dumps(dict((s[0], s[1]) for s in HELP_CONTENT[key])["Rewind"])
        assert "F8" in text and "%s" not in text, key


@pytest.mark.parametrize("f", ["pinball_decryptor.iss", "build_linux.sh", "build_macos.sh"])
def test_every_package_ships_rewind(f):
    """The windows import rwlink.py, on a Mac too."""
    assert re.search(r"tools[\\/]rewind", _read("installer", f))


@pytest.mark.parametrize("rig", ["ap_emu", "dp_emu"])
def test_the_copies_are_not_added_to_a_games_memory(rig):
    """They share the game's memory: 24 GB was shown for a game using 2."""
    assert '$2 == "padsnap" {exit}' in _read("tools", rig, "status.sh")


def test_dutch_pinballs_flipper_keys_reach_a_boxed_games_window():
    sys.path[:0] = [os.path.join(REPO, "tools", d) for d in ("cgc_emu", "dp_emu", "ap_emu")]
    import cgcview
    import dppf
    for key in ("LShift", "RShift"):
        assert set(dppf.key_codes(key)) & set(cgcview.SCANCODES.values()), key


def test_the_rewind_button_is_gone_on_a_run_that_keeps_no_history():
    with open(os.path.join(REPO, "tools", "spike2_emu", "pfpage", "pf.css"), encoding="utf-8") as f:
        assert ".btn[hidden], #kp-f8[hidden] { display: none; }" in f.read()
