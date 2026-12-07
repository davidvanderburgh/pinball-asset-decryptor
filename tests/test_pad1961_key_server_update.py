"""PAD-1961: a running Key Server follows PAD's updates.

The Key Server is a program of its own and outlives the app, so an update
left it running the old version's code (David's ran v1.730's a day after
v1.731 added "Keys on other PCs"), and from the renamed <app>.old folder,
which Windows treats as a new tray icon: hidden.  An update's close now quits
it and notes how it ran, the updated app starts it again from the installed
path, and an older one still running is swapped for the new one.  The tray
icon's "shown" is carried over from the key server's older paths."""

import json
import types

import pytest

from pinball_decryptor import __version__
from pinball_decryptor import app as app_mod
from pinball_decryptor.keyserver import core

# the real ones, taken at import: conftest stands both in for every test, so
# no test quits the developer's own Key Server
QUIT_FOR_UPDATE = core.quit_for_update
RESTART_AFTER_UPDATE = core.restart_after_update


class _KeyServer:
    """The key server on this PC, as ask_local sees it."""

    def __init__(self, version=None, shown=False, running=True,
                 quits=True):
        self.version, self.shown = version, shown
        self.running, self.quits = running, quits
        self.asked = []

    def __call__(self, what, timeout=1.5, **more):
        self.asked.append(what)
        if not self.running:
            return None
        if what == "quit":
            if self.quits:
                self.running = False
            return {"pad_keys": 1, "ok": 1}
        reply = {"pad_keys": 1, "view": {}}
        if self.version is not None:            # older ones did not say
            reply["version"], reply["shown"] = self.version, self.shown
        return reply


class _Popen:
    def __init__(self):
        self.cmds = []

    def __call__(self, cmd, **kw):
        self.cmds.append(cmd)


# ------------------------------------------------------------- the reply
def test_the_view_says_its_version_and_whether_its_window_shows(tmp_path):
    d = core.Directory(labels_path=str(tmp_path / "l.json"),
                       read=lambda: [], local={"127.0.0.1"})
    d.on_view = lambda: {"keys": []}
    reply = d.answer({"pad_keys": 1, "local": "view"}, "127.0.0.1")
    assert reply["version"] == __version__ and reply["shown"] is False
    d.on_shown = lambda: True
    assert d.answer({"pad_keys": 1, "local": "view"},
                    "127.0.0.1")["shown"] is True


# -------------------------------------------------------- an update's close
def test_an_updates_close_quits_it_and_notes_how_it_ran(tmp_path):
    note = tmp_path / "restart.json"
    ks = _KeyServer(version="1.732.0", shown=True)
    line = QUIT_FOR_UPDATE(ask=ks, path=str(note))
    assert ks.asked == ["view", "quit"] and not ks.running
    assert json.loads(note.read_text()) == {"hidden": False}
    assert "Key Server" in line


def test_with_none_running_the_close_does_nothing(tmp_path):
    note = tmp_path / "restart.json"
    ks = _KeyServer(running=False)
    assert QUIT_FOR_UPDATE(ask=ks, path=str(note)) is None
    assert not note.exists() and ks.asked == ["view"]


# ---------------------------------------------------- the updated app's start
def test_the_updated_app_starts_it_again_as_it_was(tmp_path):
    note = tmp_path / "restart.json"
    for hidden in (True, False):
        note.write_text(json.dumps({"hidden": hidden}))
        pop = _Popen()
        line = RESTART_AFTER_UPDATE("1.733.0", ask=_KeyServer(running=False),
                                    popen=pop, path=str(note))
        assert pop.cmds == [core.start_command(hidden=hidden)]
        assert "Started the Key Server again" in line
        assert not note.exists()                # once


def test_none_running_and_no_note_starts_nothing(tmp_path):
    pop = _Popen()
    assert RESTART_AFTER_UPDATE("1.733.0", ask=_KeyServer(running=False),
                                popen=pop,
                                path=str(tmp_path / "none.json")) is None
    assert pop.cmds == []


@pytest.mark.parametrize("theirs,shown,hidden", [
    (None, False, True),            # v1.731 and before: no version, no state
    ("1.732.0", False, True),
    ("1.732.0", True, False),       # its window was open: open again
])
def test_an_older_one_running_is_swapped_for_this_version(
        tmp_path, theirs, shown, hidden):
    ks, pop = _KeyServer(version=theirs, shown=shown), _Popen()
    line = RESTART_AFTER_UPDATE("1.733.0", ask=ks, popen=pop,
                                path=str(tmp_path / "none.json"))
    assert "quit" in ks.asked and not ks.running
    assert pop.cmds == [core.start_command(hidden=hidden)]
    assert line.startswith("Restarted the Key Server on v1.733.0")
    assert ("v" + theirs if theirs else "an older version") in line


@pytest.mark.parametrize("theirs", ["1.733.0", "1.740.0"])
def test_the_same_or_a_newer_one_is_left_alone(tmp_path, theirs):
    ks, pop = _KeyServer(version=theirs), _Popen()
    note = tmp_path / "restart.json"
    note.write_text('{"hidden": true}')
    assert RESTART_AFTER_UPDATE("1.733.0", ask=ks, popen=pop,
                                path=str(note)) is None
    assert "quit" not in ks.asked and pop.cmds == []
    assert not note.exists()


def test_one_that_will_not_quit_is_not_started_twice(tmp_path, monkeypatch):
    monkeypatch.setattr(core.time, "sleep", lambda s: None)
    clock = iter(range(0, 1000))
    monkeypatch.setattr(core.time, "time", lambda: next(clock))
    ks, pop = _KeyServer(quits=False), _Popen()
    line = RESTART_AFTER_UPDATE("1.733.0", ask=ks, popen=pop,
                                path=str(tmp_path / "none.json"))
    assert pop.cmds == [] and "still running" in line


# --------------------------------------------------------------- the app
class _Window:
    def __init__(self, order):
        self.order, self.log = order, []

    def stop_all_preview_playback(self):
        pass

    def emulate_shutdown(self):
        self.order.append("emulators")

    def close(self):
        self.order.append("close")

    def append_log(self, text, level):
        self.log.append((level, text))


class _App:
    _on_close = app_mod.App._on_close
    _quit_key_server_for_update = app_mod.App._quit_key_server_for_update

    def __init__(self):
        self.order = []
        self.window = _Window(self.order)
        self.ctx = types.SimpleNamespace(dialogs=types.SimpleNamespace(
            cancel_all=lambda: self.order.append("cancel")))

    def _save_session_state(self):
        pass

    def _restart_wsl_for_update(self):
        self.order.append("wsl")


def test_an_updates_close_quits_the_key_server_before_wsl(monkeypatch):
    monkeypatch.setattr(app_mod.sys, "platform", "win32")
    monkeypatch.setattr(core, "quit_for_update",
                        lambda: app.order.append("keys") or "the keys line")
    app = _App()
    app._restart_wsl_on_close = True
    app._on_close()
    assert app.order == ["emulators", "close", "keys", "wsl", "cancel"]
    assert ("info", "the keys line") in app.window.log


def test_an_ordinary_quit_leaves_the_key_server_running(monkeypatch):
    # before Windows is faked: the module reads the platform on import
    monkeypatch.setattr("pinball_decryptor.core.disk_giveback."
                        "start_after_close", lambda: None)
    monkeypatch.setattr(app_mod.sys, "platform", "win32")
    monkeypatch.setattr(core, "quit_for_update",
                        lambda: app.order.append("keys"))
    app = _App()
    app._on_close()
    assert "keys" not in app.order


def test_the_updated_apps_start_restarts_it_before_clearing_old(
        monkeypatch):
    """The startup tidy runs the restart first: an old key server may be
    running from the <app>.old folder it is about to delete."""
    import threading
    order = []
    monkeypatch.setattr(app_mod.sys, "platform", "win32")
    monkeypatch.setattr(app_mod.update_slots, "installed_app_dir",
                        lambda: "C:\\PAD")
    monkeypatch.setattr(app_mod.update_slots, "clear_leftovers",
                        lambda d, v: order.append("clear") or ([], []))
    monkeypatch.setattr(core, "restart_after_update",
                        lambda v: order.append("keys " + v) or "restarted")
    from pinball_decryptor.core import old_versions
    monkeypatch.setattr(old_versions, "prune_old_appimages",
                        lambda *a: ([], []))
    monkeypatch.setattr(old_versions, "prune_old_installers",
                        lambda *a: ([], []))
    monkeypatch.setattr(old_versions, "running_appimage", lambda: None)
    log = []
    done = threading.Event()

    class _Root:
        def after(self, ms, fn):
            fn()
            done.set()

    fake = types.SimpleNamespace(
        _settings={}, root=_Root(),
        window=types.SimpleNamespace(
            append_log=lambda t, lvl: log.append(t)))
    app_mod.App._prune_old_versions(fake, installers=True)
    assert done.wait(10)
    assert order == ["keys " + __version__, "clear"]
    assert log[0] == "restarted"


# ------------------------------------------------------------ the tray icon
PROG = "{6D809377-6AF0-444B-8957-A3773F02200E}"
EXE = r"C:\Program Files\Pinball Asset Decryptor\python\PAD Key Server.exe"
DAVIDS = [   # his records on 2026-12-07
    ("123", PROG + r"\Pinball Asset Decryptor\python\PAD Key Server.exe",
     "PAD Key Server", None),
    ("197", PROG + r"\Pinball Asset Decryptor.old\python\pythonw.exe",
     "PAD Key Server", 1),
    ("473", PROG + r"\Pinball Asset Decryptor\python\pythonw.exe",
     "PAD Key Server", 1),
    ("999", PROG + r"\Other\python\PAD Key Server.exe", "Something else", 0),
]


def test_a_shown_icon_at_an_older_path_is_shown_at_the_new_one():
    assert core.icon_to_promote(DAVIDS, EXE, "PAD Key Server") == "123"
    # Explorer writes 0 for a live icon by itself: not a choice of his
    recs = [(n, p, t, 0 if n == "123" else v) for n, p, t, v in DAVIDS]
    assert core.icon_to_promote(recs, EXE, "PAD Key Server") == "123"


def test_without_a_remembered_choice_only_a_clear_one_is_carried():
    # hidden at some older path: no guessing which they meant
    recs = DAVIDS + [("555", PROG + r"\X\pythonw.exe", "PAD Key Server", 0)]
    assert core.icon_to_promote(recs, EXE, "PAD Key Server") is None
    # never shown anywhere
    recs = [(n, p, t, None) for n, p, t, v in DAVIDS]
    assert core.icon_to_promote(recs, EXE, "PAD Key Server") is None
    # already shown
    recs = [(n, p, t, 1) for n, p, t, v in DAVIDS]
    assert core.icon_to_promote(recs, EXE, "PAD Key Server") is None


def test_the_remembered_choice_wins():
    other = r"C:\Program Files\Pinball Asset Decryptor.old\python\x.exe"
    recs = [(n, p, t, 0 if n == "123" else v) for n, p, t, v in DAVIDS]
    # hidden by the user at this very path: kept hidden
    assert core.icon_to_promote(recs, EXE, "PAD Key Server",
                                {"exe": EXE, "shown": False}) is None
    # shown at the path before: shown here too
    assert core.icon_to_promote(recs, EXE, "PAD Key Server",
                                {"exe": other, "shown": True}) == "123"
    # hidden at the path before: left hidden, whatever older records say
    assert core.icon_to_promote(recs, EXE, "PAD Key Server",
                                {"exe": other, "shown": False}) is None


class _Reg:
    """Enough of winreg for NotifyIconSettings."""
    HKEY_CURRENT_USER, KEY_SET_VALUE, REG_DWORD = "HKCU", 2, 4

    def __init__(self, records):
        self.keys = {n: {"ExecutablePath": p, "InitialTooltip": t,
                         **({"IsPromoted": v} if v is not None else {})}
                     for n, p, t, v in records}

    class _K:
        def __init__(self, reg, name):
            self.reg, self.name = reg, name

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def OpenKey(self, parent, sub, *a):
        if isinstance(parent, self._K):
            return self._K(self, sub)
        name = sub.split("\\")[-1]
        return self._K(self, None if name == "NotifyIconSettings" else name)

    def EnumKey(self, k, i):
        names = sorted(self.keys)
        if i >= len(names):
            raise OSError
        return names[i]

    def QueryValueEx(self, k, v):
        if v not in self.keys[k.name]:
            raise OSError
        return self.keys[k.name][v], 1

    def SetValueEx(self, k, v, _r, _t, value):
        self.keys[k.name][v] = value


def test_keep_icon_shown_marks_davids_record_and_remembers(tmp_path):
    choice = tmp_path / "icon.json"
    reg = _Reg(DAVIDS)
    assert core.keep_icon_shown("PAD Key Server", exe=EXE, winreg=reg,
                                path=str(choice))
    assert reg.keys["123"]["IsPromoted"] == 1
    assert reg.keys["999"]["IsPromoted"] == 0
    got = json.loads(choice.read_text())
    assert got["shown"] is True and got["exe"].endswith("PAD Key Server.exe")
    # he hides it later: the next start leaves it hidden and remembers that
    reg.keys["123"]["IsPromoted"] = 0
    assert not core.keep_icon_shown("PAD Key Server", exe=EXE, winreg=reg,
                                    path=str(choice))
    assert reg.keys["123"]["IsPromoted"] == 0
    assert json.loads(choice.read_text())["shown"] is False


def test_keep_icon_shown_keeps_noting_until_stopped(tmp_path):
    choice = tmp_path / "icon.json"
    reg = _Reg(DAVIDS)

    class _Stop:
        n = 0

        def wait(self, s):
            self.n += 1
            if self.n == 2:
                reg.keys["123"]["IsPromoted"] = 0       # he hides it
            return self.n >= 3

    assert core.keep_icon_shown("PAD Key Server", exe=EXE, winreg=reg,
                                path=str(choice), stop=_Stop())
    assert json.loads(choice.read_text())["shown"] is False


def test_keep_icon_shown_gives_up_when_windows_never_lists_it(
        monkeypatch, tmp_path):
    monkeypatch.setattr(core.time, "sleep", lambda s: None)
    reg = _Reg(DAVIDS[1:])
    assert not core.keep_icon_shown("PAD Key Server", exe=EXE, wait=0,
                                    winreg=reg,
                                    path=str(tmp_path / "icon.json"))
    assert not (tmp_path / "icon.json").exists()


# ------------------------------------------------- a PC whose server is silent
def test_a_silent_pc_that_is_on_is_told_apart(tmp_path):
    """chuwiwuwi on 2026-12-07: its Key Server did not answer, while its
    usbipd did.  The window says the PC is on and what to do there."""
    probed = []
    o = core.Others(path=str(tmp_path / "others.json"),
                    ask=lambda h: None, find=lambda: {},
                    configured=lambda: "100.72.6.77", local={"192.168.4.162"},
                    probe=lambda h: probed.append(h) or h == "100.72.6.77")
    o.add("10.0.0.9")
    o.check()
    rows = {r["host"]: r for r in o.rows()}
    assert rows["100.72.6.77"]["note"] == core.OTHER_SILENT_UP
    assert rows["10.0.0.9"]["note"] == core.OTHER_SILENT
    assert sorted(probed) == ["10.0.0.9", "100.72.6.77"]


def test_a_pc_that_answers_is_not_probed(tmp_path):
    probed = []
    o = core.Others(path=str(tmp_path / "others.json"),
                    ask=lambda h: {"pad_keys": 1, "keys": []},
                    find=lambda: {}, configured=lambda: "100.72.6.77",
                    local={"192.168.4.162"}, probe=probed.append)
    o.check()
    assert probed == []


def test_usbip_answers_on_a_real_port(monkeypatch):
    import socket
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    monkeypatch.setattr(core, "USBIP_PORT", srv.getsockname()[1])
    try:
        assert core.usbip_answers("127.0.0.1")
    finally:
        srv.close()
    assert not core.usbip_answers("127.0.0.1", timeout=0.5)
