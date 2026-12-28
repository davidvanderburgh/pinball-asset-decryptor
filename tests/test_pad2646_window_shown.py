"""PAD-2646: a game that runs while Windows shows no window of it.  The app looks at the desktop itself, starts its own
Linux and the game once more when nothing else runs in there, and otherwise says so with a Restart WSL button."""

import subprocess
import sys
import time
import types

import pytest

from pinball_decryptor.webui import (emulate_cgc_core, emulate_jjp_core, emulate_pinball2000_core as p2k,
                                     wslg_windows as ww)
from tests.webui_harness import web_app

NS = "emulate_pinball2000"
SWE1 = "QEMU (Star Wars Episode I-0) (PAD-Runtime)"


def _idle(w, svc):
    end = time.time() + 10
    while svc._busy and time.time() < end:
        time.sleep(0.02)
    w.drain()
    assert not svc._busy


YES, NO = (lambda _h: True), (lambda _h: False)


# ------------------------------------------------------------------ the desktop
def test_only_a_visible_linux_window_of_that_name_counts():
    title = p2k.window_title({"title_name": "Star Wars Episode I"})

    def shown(text=SWE1, exe="msrdc.exe", visible=True, on=YES):
        return ww.shown(title, [(1, text, exe, visible)], on)
    assert shown() is True
    assert shown(SWE1.replace(") (PAD", ") - Press Ctrl-Alt-G to exit grab (PAD")) is True
    assert shown("QEMU (Revenge From Mars-0)") is False
    assert shown(exe="chrome.exe") is False
    assert shown(visible=False) is False
    assert shown(on=NO) is False
    assert ww.shown(title, [], YES) is False


@pytest.mark.parametrize("name", ["Medieval Madness", "Medieval Madness (CGC)", "Chicago Gaming",
                                  "Medieval Madness (PAD-Runtime)"])
def test_the_chicago_gaming_window_by_each_name_it_can_have(name):
    title = emulate_cgc_core.window_title({"title_name": "Medieval Madness (CGC)"})
    assert title.match(name)
    assert not title.match("Medieval Madness - virtual playfield")


def test_not_being_able_to_look_is_neither_yes_nor_no(monkeypatch):
    def broken():
        raise OSError("no desktop")
    monkeypatch.setattr(ww, "desktop_windows", broken)
    monkeypatch.setattr(ww.sys, "platform", "win32")
    assert ww.shown(ww.ANY) is None
    monkeypatch.setattr(ww.sys, "platform", "linux")
    assert ww.shown(ww.ANY) is None


def test_waiting_ends_with_the_window_the_time_or_a_cancel(monkeypatch):
    seen = [False, False, True]
    monkeypatch.setattr(ww.time, "sleep", lambda _s: None)
    monkeypatch.setattr(ww, "shown", lambda _t: seen.pop(0))
    assert ww.wait_shown(ww.ANY, 5) is True and not seen
    monkeypatch.setattr(ww, "shown", lambda _t: False)
    assert ww.wait_shown(ww.ANY, 0) is False
    assert ww.wait_shown(ww.ANY, 5, stop=lambda: True) is None


def test_a_hidden_run_and_a_test_are_never_looked_for(monkeypatch):
    monkeypatch.setattr(ww.sys, "platform", "win32")
    monkeypatch.setenv("PAD_HIDDEN", "0")
    monkeypatch.setenv("PAD_UI_NO_RIG", "1")
    assert not ww.can_look()
    monkeypatch.delenv("PAD_UI_NO_RIG")
    assert ww.can_look()
    monkeypatch.setenv("PAD_HIDDEN", "1")
    assert not ww.can_look()


# ------------------------------------------------------------------ what else runs in there
def _says(text):
    return lambda *a, **k: text.encode()


def test_not_being_sure_counts_as_busy():
    def broken(*_a, **_k):
        raise subprocess.TimeoutExpired("wsl.exe", 30)
    assert ww.busy("D", board=[], ask=_says("free\n")) == ""
    assert ww.busy("D", board=[], ask=_says("busy debugfs\n")) == "debugfs"
    assert ww.busy("D", board=[], ask=_says("")) == "?"
    assert ww.busy("D", board=[], ask=broken) == "?"


def test_the_look_ends_on_time_whatever_holds_the_pipe():
    child = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c','import time; time.sleep(6)']); time.sleep(6)"
    t = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        ww._ask([sys.executable, "-c", child], b"", 1)
    assert time.monotonic() - t < 4


@pytest.mark.parametrize("row, is_busy", [
    ({"state": "running", "run": {"distro": "D"}}, True),
    ({"state": "active", "run": None}, True),               # held, and it does not say where
    ({"state": "running", "run": {"distro": "Ubuntu"}}, False),
    ({"state": "running", "mine": True, "run": {"distro": "D"}}, False),
    ({"state": "free", "run": None}, False),
])
def test_a_rig_in_that_linux_is_left_alone(row, is_busy):
    assert bool(ww.busy("D", board=[dict({"slot": 2, "distro": ""}, **row)], ask=_says("free"))) is is_busy


def test_the_look_inside_is_a_program():
    compile(ww._LOOK, "look", "exec")


def test_jjp_looks_for_its_windows_and_not_for_a_process():
    title = emulate_jjp_core._RIG_WINDOW_RE
    assert ww.shown(title, [(1, "JJP Wonka - emulated (Ubuntu)", "msrdc.exe", True)], YES) is True
    assert ww.shown(title, [(1, "xterm (Ubuntu)", "msrdc.exe", True)], YES) is False


# ------------------------------------------------------------------ the tab
@pytest.fixture
def tab(monkeypatch, tmp_path):
    """A Pinball 2000 start whose window shows as ``t.windows`` says, start by start."""
    from pinball_decryptor.core import runtime
    from pinball_decryptor.webui.tabs import emulate_cgc as mod
    t = types.SimpleNamespace(windows=[], ran=[], busy="", distro=runtime.DISTRO, cancel_in=None, rc=[])
    cls = mod.EmulateCGCTab
    monkeypatch.setattr(p2k, "rig_available", lambda kind=None: True)
    monkeypatch.setattr(p2k, "platform_ok", lambda: True)
    monkeypatch.setattr(p2k, "in_box", lambda: False)
    monkeypatch.setattr(p2k, "kinds_to_try", lambda path: ["p2k"])
    monkeypatch.setattr(p2k, "rig_distro", lambda: t.distro)
    monkeypatch.setattr(p2k, "rig_cmd_root", lambda *a, **k: [a[0]] + list(k.get("env") or ()))
    monkeypatch.setattr(cls, "_refuse_off", lambda self: False)
    monkeypatch.setattr(cls, "_status_of", lambda self, kind: {
        "running": "1", "title_name": "Star Wars Episode I", "_kind": kind})

    def stream(self, cmd, **_k):
        t.ran.append(cmd[0])
        t.env = cmd[1:]
        return t.rc.pop(0) if t.rc else 0
    monkeypatch.setattr(cls, "_run_streaming", stream)

    real = subprocess.run

    def run(cmd, **k):
        if cmd[0] != "stop.sh":
            return real(cmd, **k)
        t.ran.append(cmd[0])
        return types.SimpleNamespace(returncode=0, stdout=b"")
    monkeypatch.setattr(mod.subprocess, "run", run)
    monkeypatch.setattr(ww, "restart_distro", lambda d: t.ran.append("restart " + d) or True)
    monkeypatch.setattr(ww, "busy", lambda d, mark="": t.marks.append(mark) or t.busy)
    t.marks = []
    monkeypatch.setattr(ww, "can_look", lambda: True)

    def wait_shown(title, secs=0, stop=None):
        if t.cancel_in == len(t.ran):
            t.svc._cancelling = True
        return None if stop() else t.windows.pop(0)
    monkeypatch.setattr(ww, "wait_shown", wait_shown)
    chips = tmp_path / "swe1.zip"
    chips.write_bytes(b"PK")

    def start(w):
        t.svc = w.window.service(NS)
        w.run(t.svc.file_var.set, str(chips))
        w.run(t.svc._start_async)
        _idle(w, t.svc)
        return w.state(NS)
    t.start = start
    return t


def test_a_window_that_shows_changes_nothing(tab, tmp_path):
    tab.windows = [True]
    with web_app(tmp_path, mfr="pinball2000") as w:
        assert tab.start(w)["window_note"] == ""
    assert tab.ran == ["watch.sh"]


def test_not_knowing_restarts_nothing(tab, tmp_path):
    tab.windows = [None]
    with web_app(tmp_path, mfr="pinball2000") as w:
        assert tab.start(w)["window_note"] == ""
    assert tab.ran == ["watch.sh"]


def test_a_missing_window_starts_linux_and_the_game_once_more(tab, tmp_path):
    from pinball_decryptor.core import runtime
    tab.windows = [False, True]
    with web_app(tmp_path, mfr="pinball2000") as w:
        assert tab.start(w)["window_note"] == ""
    assert tab.ran == ["watch.sh", "stop.sh", "restart " + runtime.DISTRO, "watch.sh"]
    assert "%s=%s" % (ww.RUN_MARK, tab.marks[0]) in tab.env


def test_still_missing_says_so_and_does_not_go_round_again(tab, tmp_path):
    tab.windows = [False, False]
    with web_app(tmp_path, mfr="pinball2000") as w:
        assert tab.start(w)["window_note"] == ww.NOT_SHOWN
    assert tab.ran.count("watch.sh") == 2


@pytest.mark.parametrize("why", ["busy", "distro", "app"])
def test_other_work_in_there_is_never_ended(tab, tmp_path, monkeypatch, why):
    tab.windows = [False]
    if why == "busy":
        tab.busy = "debugfs"
    elif why == "distro":
        tab.distro = "Ubuntu"
    with web_app(tmp_path, mfr="pinball2000") as w:
        if why == "app":
            monkeypatch.setattr(w.window, "is_running", lambda: True)
        assert tab.start(w)["window_note"] == ww.NOT_SHOWN
    assert tab.ran == ["watch.sh"]


@pytest.mark.parametrize("after, ran", [(1, 1), (4, 4)])
def test_cancel_is_heard_while_it_looks(tab, tmp_path, after, ran):
    tab.windows, tab.cancel_in = [False, False], after
    with web_app(tmp_path, mfr="pinball2000") as w:
        assert tab.start(w)["window_note"] == ""
        assert not tab.svc._started_here
    assert len(tab.ran) == ran


def test_a_second_start_that_fails_is_a_failed_start(tab, tmp_path):
    tab.windows, tab.rc = [False], [0, 6]
    with web_app(tmp_path, mfr="pinball2000") as w:
        assert tab.start(w)["window_note"] == ""
        assert tab.svc._boot.failed


@pytest.mark.parametrize("window, reads", [(True, "On the desktop"), (False, "Not showing"), (None, "—")])
def test_the_window_row(tab, tmp_path, window, reads):
    with web_app(tmp_path, mfr="pinball2000") as w:
        svc = w.window.service(NS)
        w.run(svc._apply, {"running": "1", "attract": "1", "_window": window})
        assert {c["key"]: c["value"] for c in w.state(NS)["cells"]}["window"] == reads


@pytest.mark.parametrize("ns, mfr", [(NS, "pinball2000"), ("emulate_cgc", "cgc"), ("emulate_ap", "ap"),
                                     ("emulate_bof", "bof"), ("emulate_dp", "dp"), ("emulate_pb", "pb"),
                                     ("emulate_spooky", "spooky")])
def test_the_button_stops_the_game_then_restarts_wsl(tmp_path, monkeypatch, ns, mfr):
    from pinball_decryptor.webui import compat, emulate_jjp_common as common
    ran = []
    monkeypatch.setattr(common.RigTabMixin, "_refuse_off", lambda self: False)
    with web_app(tmp_path, mfr=mfr) as w:
        svc = w.window.service(ns)
        monkeypatch.setattr(svc._pad_rig()[0], "rig_cmd_root", lambda *a, **k: ["rig", a[0]])
        monkeypatch.setattr(common.subprocess, "run", lambda cmd, **k: ran.append(cmd) or types.SimpleNamespace(
            returncode=0, stdout=b""))
        w.run(lambda: svc.set(window_note=ww.NOT_SHOWN))
        monkeypatch.setattr(compat.messagebox, "askyesno", lambda *a, **k: False)
        assert w.run(svc.restart_wsl) is False and not ran
        monkeypatch.setattr(compat.messagebox, "askyesno", lambda *a, **k: True)
        w.run(svc.restart_wsl)
        _idle(w, svc)
        assert w.state(ns)["window_note"] == "" and not w.state(ns)["window_fixing"]
    assert [c for c in ran if c in (["rig", "stop.sh"], ["wsl.exe", "--shutdown"])] == [
        ["rig", "stop.sh"], ["wsl.exe", "--shutdown"]]
