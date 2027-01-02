"""PAD-2776: the phone page, TV pages, alerts and the rest go on in the tray while PAD is closed.

The hand-over tests run the tray as the program it is, in a process of its own, with a machine that posts throughout."""

import collections
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import types

import pytest

from pinball_decryptor.core import config, pages_handover as H, pages_state as S, phone_firewall as FW, phone_page as PP, remote_buttons
from pinball_decryptor.keyserver import winexe
from pinball_decryptor.tray import FLAG, HELPER, TITLE, icon, launch, pages
from pinball_decryptor.webui import pages_tray_host, phone_host
from pinball_decryptor.webui.loop import UiLoop

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAME = "Godzilla LE 1.17"

#: the tray with no icon, on a port of the test's, which notes every post it hears and what it has loaded at its end
TRAY = r"""
import json, os, sys, threading, time
settings, port, heard, args = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4:]
import subprocess
ran, popen = [], subprocess.Popen.__init__
def note(self, args, *a, **k):
    ran.append(str(args))
    popen(self, args, *a, **k)
subprocess.Popen.__init__ = note
from pinball_decryptor.core import config
config.SETTINGS_FILE = settings
from pinball_decryptor.tray import icon
from pinball_decryptor.core import phone_page
from pinball_decryptor.webui import phone_host
phone_host.PhoneHost.port, phone_host.PhoneHost.bind = port, "127.0.0.1"
icon.face = icon.NoFace
take = phone_page.ScoreBoard.take
one = threading.Lock()
def hears(self, source, doc, *a, **k):
    with one, open(heard + ".tray", "a") as f:
        f.write("%f tray %s\n" % (time.monotonic(), doc.get("mark")))
    return take(self, source, doc, *a, **k)
phone_page.ScoreBoard.take = hears
code = icon.main(args)
with open(heard + ".end", "w") as f:
    json.dump({"modules": sorted(sys.modules), "ran": ran}, f)
sys.exit(code)
"""


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Net:
    """What the pages ask of the Network tab."""

    def __init__(self, loop):
        self.state, self.lines, self.fronts, self.mfr = {}, [], [], None
        self.ctx = types.SimpleNamespace(loop=loop, bus=types.SimpleNamespace(publish=lambda *a, **k: None),
                                         store=types.SimpleNamespace(get=lambda *a: "en"),
                                         host=types.SimpleNamespace(bring_to_front=lambda: self.fronts.append(1)))
        self.window = types.SimpleNamespace(service=lambda name: None)
        self.tray = self.phone = None

    def set(self, **k):
        self.state.update(k)

    def get(self, k, d=None):
        return self.state.get(k, d)

    def log(self, text, level="info"):
        self.lines.append(text)

    def toast(self, *a):
        pass

    def refresh_subs(self):
        pass

    def shown(self):
        return False

    def pages_kept(self):
        return self.tray.on

    def serve(self, given):
        self.phone.drop()
        self.phone = phone_host.PhoneHost(self, given)


class Pad:
    """PAD's window, as far as the pages go."""

    def __init__(self, place):
        self.loop = UiLoop("test-pad")
        self.loop.start()
        self.net = Net(self.loop)

        def build():
            net = self.net
            net.tray = pages_tray_host.PagesTray(net, start=place.start)
            given = net.tray.take()
            net.phone = phone_host.PhoneHost(net, given)
            net.tray.began(given)
            return given
        self.given = self.loop.call(build, timeout=30)

    def close(self, updating=False):
        self.loop.call(lambda: self.net.tray.close(updating), timeout=40)
        self.loop.stop()


def _until(what, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = what()
        if got:
            return got
        time.sleep(0.02)
    raise AssertionError("waited %s s" % seconds)


class Place:
    """A settings folder, a port, and the trays that were started for them."""

    def __init__(self, tmp_path):
        self.folder, self.port, self.heard = tmp_path, _free_port(), tmp_path / "heard.txt"
        self.trays, self.pads = [], []

    def file(self, name, doc):
        (self.folder / name).write_text(json.dumps(doc))

    def start(self, app_open=False):
        code = self.folder / "tray_test.py"
        code.write_text(TRAY)
        p = subprocess.Popen([sys.executable, str(code), config.SETTINGS_FILE, str(self.port), str(self.heard)]
                             + (["--app-open"] if app_open else []), cwd=REPO, env=dict(os.environ, PYTHONPATH=REPO))
        self.trays.append(p)
        return p

    def pad(self):
        self.pads.append(Pad(self))
        return self.pads[-1]

    def post(self, mark, conn=None, **doc):
        c = conn or http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("POST", "/scores", json.dumps(dict({"source": "PAD score feed", "game": GAME, "mark": mark}, **doc)),
                  {"Content-Type": "application/json"})
        answer = c.getresponse()
        answer.read()
        if conn is None:
            c.close()
        return answer.status

    def serving(self):
        try:
            return self.post("?", event="x", game_number=1) < 500
        except OSError:
            return False

    def marks(self):
        """Each post that was heard, in turn: who heard it, and its mark. A file for each program, as two can't add to one."""
        lines = []
        for who in ("pad", "tray"):
            try:
                with open("%s.%s" % (self.heard, who)) as f:
                    lines += [line.split() for line in f]
            except OSError:
                pass
        return [line[1:] for line in sorted(lines, key=lambda one: float(one[0])) if line[2] != "?"]

    def ends(self, i=0):
        assert self.trays[i].wait(25) == 0
        return json.loads((self.folder / "heard.txt.end").read_text())


@pytest.fixture
def place(tmp_path, monkeypatch):
    p = Place(tmp_path)
    monkeypatch.setattr(config, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr(phone_host.PhoneHost, "port", p.port)
    monkeypatch.setattr(phone_host.PhoneHost, "bind", "127.0.0.1")
    monkeypatch.setattr(phone_host.PhoneHost, "_look", lambda self, what: None)
    take = PP.ScoreBoard.take

    one = threading.Lock()

    def hears(self, source, doc, *a, **k):
        with one, open(str(p.heard) + ".pad", "a") as f:
            f.write("%f pad %s\n" % (time.monotonic(), doc.get("mark")))
        return take(self, source, doc, *a, **k)
    monkeypatch.setattr(PP.ScoreBoard, "take", hears)
    p.file("phone_page.json", {"on": True, "key": "k" * 20, "names": ["Ann", "Bob"]})
    p.file("tray_settings.json", {"on": True})
    yield p
    for pad in p.pads:
        if not pad.net.tray._over.is_set():
            pad.net.tray.on = False
            pad.close()
    for t in p.trays:
        if t.poll() is None:
            t.kill()
        t.wait(10)


def _board(pad):
    return pad.loop.call(lambda: pad.net.phone.server.board.all(), timeout=10)


# ---------------------------------------------------------------------------------------- the pages change hands
def test_a_game_goes_on_through_closing_and_opening_and_no_post_is_lost(place):
    place.start()
    _until(place.serving)
    sent, refused, stop = [], [], threading.Event()

    def machine(name, keep):
        conn = None
        n = 0
        while not stop.is_set():
            n += 1
            mark = "%s%d" % (name, n)
            try:
                if keep and conn is None:
                    conn = http.client.HTTPConnection("127.0.0.1", place.port, timeout=15)
                status = place.post(mark, conn, event="score", game_number=7, players=2, player=2, ball=3, scores=[500, n])
            except (OSError, http.client.HTTPException):
                # a connection that was open and idle may be closed: the next one has to work, as for the machines
                if conn is None:
                    refused.append(mark)
                conn = None
                n -= 1
                continue
            (sent if status == 204 else refused).append(mark)
            time.sleep(0.004)
    machines = [threading.Thread(target=machine, args=a) for a in (("new", False), ("kept", True))]
    for t in machines:
        t.start()
    try:
        for _round in range(3):
            pad = place.pad()
            assert pad.given is not None and pad.net.phone.server is not None
            time.sleep(0.25)
            pad.close()
            time.sleep(0.25)
    finally:
        stop.set()
        for t in machines:
            t.join(20)
    assert not refused and len(sent) > 60
    heard = collections.Counter(mark for _who, mark in place.marks())
    assert set(sent) <= set(heard) and max(heard.values()) == 1
    assert {who for who, _mark in place.marks()} == {"pad", "tray"}
    assert len(place.trays) == 1                            # the same one all along
    pad = place.pad()
    m, = _board(pad)
    assert (m["playing"], m["player"], m["ball"], m["scores"][0]) == (True, 2, 3, "500")
    pad.loop.call(pad.net.tray.set_on, False, timeout=10)   # the tick goes off: the tray ends, PAD keeps the pages
    place.ends()
    assert place.post("last", event="score", game_number=7, players=2, player=2, ball=3, scores=[500, 9]) == 204


def test_the_tray_loads_no_card_tools_and_starts_only_the_voice(place):
    place.file("live_pages.json", {"on": True})
    place.start()
    _until(place.serving)
    for n in range(1, 4):
        assert place.post("s%d" % n, event="ball_start", game_number=1, players=1, player=1, ball=n, scores=[n]) == 204
    assert place.post("e", game_number=1, game_type="standard", players=1, scores=[900]) == 204
    place.post("h", event="high_score", game_number=1, player=1, initials="ANN", score=900)
    link = H.connect("x", lambda *_: {}, lambda _link: None)
    link.tell(do="quit")
    end = place.ends()
    bad = [m for m in end["modules"] if re.search(
        r"pinball_decryptor\.(plugins\.|core\.(executor|wsl_|rawdevice|ext4|ssh_|machine_screen|machine_check|elevated))|webview", m)]
    assert not bad
    # the computer's own voice says a player's name for the pages; nothing else is started, WSL least of all
    assert not [r for r in end["ran"] if "pad_speak_" not in r] and not [r for r in end["ran"] if "wsl" in r.lower()]


def test_a_post_that_comes_after_letting_go_is_not_taken_twice(place):
    """Linux still hands over what arrives after a connection is shut: taken here with no answer, it was sent again."""
    pad = place.pad()
    _until(place.serving)
    conn = http.client.HTTPConnection("127.0.0.1", place.port, timeout=15)
    assert place.post("one", conn, event="score", game_number=1, scores=[1]) == 204
    server = pad.net.phone.server
    mine = next(iter(server._open))
    assert server.note(mine, True) and server.note(mine, False)
    _state, listener = pad.loop.call(pad.net.phone.release, timeout=20)
    assert not server.note(mine, True)
    with pytest.raises((OSError, http.client.HTTPException)):
        place.post("two", conn, event="score", game_number=1, scores=[2])
    assert [mark for _who, mark in place.marks()] == ["one"]
    listener.close()


def test_the_page_of_no_maker_is_the_one_the_makers_modules_give():
    from pinball_decryptor.core import phone_page, remote_buttons
    flat = phone_page.NO_MAKER
    assert flat["parts"] == phone_page.parts(None)
    assert flat["words"] + ("host",) == phone_page.buttons_words(None, "host")
    assert flat["no_buttons"] == remote_buttons.NOT_ON_CARD


def test_everything_in_memory_comes_back_the_same(place):
    pad = place.pad()
    _until(place.serving)
    place.post("a", event="ball_start", game_number=3, players=2, player=1, ball=1, scores=[10, 0])
    phone = pad.net.phone
    phone._over = frozenset({("m", 1)})
    before = pad.loop.call(S.dump, phone, timeout=10)
    state, listener = pad.loop.call(phone.release, timeout=20)
    assert json.loads(json.dumps(state)) == state
    other = pad.loop.call(lambda: phone_host.PhoneHost(pad.net, (state, listener)), timeout=10)
    pad.net.phone = other
    after = pad.loop.call(S.dump, other, timeout=10)
    assert after["parts"] == before["parts"] and after["snap"] == before["snap"]
    assert phone.server is None and place.post("b", event="ball_end", game_number=3, scores=[20, 0]) == 204


def test_a_snapshot_of_another_version_or_clock_is_left_out(place):
    pad = place.pad()
    _until(place.serving)
    state = pad.loop.call(S.dump, pad.net.phone, timeout=10)
    assert S.restore(pad.net.phone, state)
    assert not S.restore(pad.net.phone, dict(state, format=99))
    assert not S.restore(pad.net.phone, dict(state, now=state["now"] - 3600))
    assert not S.restore(pad.net.phone, None)


def test_pad_that_ends_without_a_word_leaves_the_pages_to_the_tray(place):
    place.start()
    _until(place.serving)
    link = H.connect("x", lambda *_: {}, lambda _link: None)
    answer, listener = link.ask("take", timeout=9)
    assert answer["state"]["format"] == S.FORMAT and listener is not None
    link.close()                                            # gone before it said "got": nothing was closed meanwhile
    listener.close()
    assert place.post("x", event="score", game_number=1, scores=[1]) == 204
    link = H.connect("x", lambda *_: {}, lambda _link: None)
    _answer, listener = link.ask("take", timeout=9)
    link.tell(do="got")
    time.sleep(0.2)
    listener.close()
    link.close()
    _until(place.serving)


def test_pad_open_first_starts_the_tray_which_waits(place):
    pad = place.pad()
    _until(lambda: pad.net.tray.link is not None and pad.net.tray.holds)
    assert place.post("x", event="score", game_number=1, scores=[1]) == 204
    assert place.marks()[-1] == ["pad", "x"]
    pad.close()
    assert place.post("y", event="score", game_number=1, scores=[2]) == 204
    assert place.marks()[-1] == ["tray", "y"] and len(place.trays) == 1


def test_an_update_ends_the_tray(place):
    place.start()
    _until(place.serving)
    pad = place.pad()
    pad.close(updating=True)
    assert not H.running()
    place.ends()


def test_a_second_window_leaves_the_pages_with_the_first(place):
    place.start()
    _until(place.serving)
    one = place.pad()
    two = place.pad()
    assert one.net.tray.holds and not two.net.tray.holds and two.given is None
    two.close()
    assert place.post("x", event="score", game_number=1, scores=[1]) == 204
    assert place.marks()[-1] == ["pad", "x"]
    one.close()
    assert place.post("y", event="score", game_number=1, scores=[1]) == 204
    assert place.marks()[-1] == ["tray", "y"]


def test_the_pages_off_hands_over_nothing_and_still_works(place):
    place.file("phone_page.json", {"on": False, "key": "k" * 20})
    place.start()
    _until(H.running)
    pad = _until(lambda: place.pad() if os.path.exists(H.run_path()) else None)
    assert pad.given is None and pad.net.phone.server is None
    pad.loop.call(pad.net.phone.turn, True, timeout=10)
    assert place.serving()
    pad.close()
    assert place.post("y", event="score", game_number=1, scores=[1]) == 204
    assert place.marks()[-1] == ["tray", "y"]


def test_quit_in_the_tray_stops_the_pages_and_stays_quit(place, monkeypatch):
    monkeypatch.setattr(icon, "TO_READ", 0.1)
    monkeypatch.setattr(pages_tray_host, "EVERY", 0.1)
    said = []

    class Face(icon.NoFace):
        def say(self, text):
            said.append(text)
    program = icon.Program(make_face=Face)
    t = threading.Thread(target=program.run, daemon=True)
    t.start()
    _until(place.serving)
    assert program.line() == "The pages are on"
    program.quit()
    t.join(20)
    assert not t.is_alive() and said == [icon.IS_OFF] and not place.serving()

    program = icon.Program(app_open=True, make_face=Face)
    monkeypatch.setattr(H, "running", lambda: program is not None)
    t = threading.Thread(target=program.run, daemon=True)
    t.start()
    _until(lambda: program.pages)
    pad = place.pad()
    _until(lambda: pad.net.tray.holds and place.serving())
    assert program.line() == "PAD is open and has the pages"
    program.open()                                          # a click on the icon
    _until(lambda: pad.net.fronts)
    program.quit()
    t.join(20)
    monkeypatch.setattr(H, "running", lambda: False)
    assert said[-1] == icon.PAD_HAS and place.serving()
    _until(lambda: pad.net.state["tray"]["note"])
    time.sleep(0.4)
    assert pad.net.state["tray"]["note"].endswith(pages_tray_host.QUIT) and not place.trays
    pad.close()
    assert not place.serving() and not place.trays


def test_the_tick_is_off_by_default_and_then_nothing_is_started(place):
    os.remove(pages_tray_host.settings_path())
    pad = place.pad()
    _until(place.serving)
    assert pad.net.state["tray"] == {"on": False, "note": "", "bad": False}
    pad.close()
    assert not place.trays and not place.serving()


# ---------------------------------------------------------------------------------------- the line
def test_only_who_has_the_key_is_heard(place):
    heard = []
    line = H.Listener("1", lambda link, doc, listener: heard.append(doc) or {}, lambda link: None)
    lock = H.lock()
    try:
        with open(H.run_path()) as f:
            at = json.load(f)
        H._write_private(H.run_path(), dict(at, token="0" * 64))
        assert H.connect("1", lambda *_: {}, lambda _link: None) is None
        H._write_private(H.run_path(), at)
        link = H.connect("1", lambda *_: {}, lambda _link: None)
        link.ask("hello")
        link.close()
        assert [d["do"] for d in heard] == ["hello"]
        if os.name == "posix":
            assert os.stat(H.run_path()).st_mode & 0o077 == 0
    finally:
        line.close()
        lock.close()
    assert not os.path.exists(H.run_path()) and not H.running()


def test_one_tray_at_a_time(place):
    first = H.lock()
    assert first is not None and H.lock() is None and H.running()
    first.close()
    assert not H.running()


def test_the_port_in_use_is_waited_for(place, monkeypatch):
    monkeypatch.setattr(pages, "AGAIN", 50)
    other = pages.listen(place.port, "127.0.0.1")
    loop = UiLoop("test-tray")
    loop.start()
    p = pages.Pages(loop)
    try:
        _until(lambda: p.status() == "port")
        other.close()
        _until(lambda: p.status() == "on")
    finally:
        loop.call(p.stop, timeout=10)
        loop.stop()


# ---------------------------------------------------------------------------------------- small things that must agree
def test_the_phones_buttons_are_the_machines():
    assert sorted(PP.BUTTONS) == sorted(remote_buttons.ALL_NAMES)


def test_every_way_in_knows_the_flags():
    for name in ("Pinball Asset Decryptor.pyw", "pinball_decryptor/__main__.py", "installer/pyinstaller_entry.py"):
        with open(os.path.join(REPO, name), encoding="utf-8") as f:
            text = f.read()
        assert '"%s"' % FLAG in text and '"%s"' % HELPER in text, name


def test_the_build_and_the_start_name_the_same_exe(tmp_path, monkeypatch):
    assert winexe.PAGES == TITLE
    with open(os.path.join(REPO, "installer", "build.ps1"), encoding="utf-8") as f:
        assert '"%s.exe"' % TITLE in f.read()
    monkeypatch.setattr(launch.sys, "platform", "win32")
    for name in ("python.exe", "pythonw.exe", TITLE + ".exe"):
        (tmp_path / name).write_bytes(b"")
    monkeypatch.setattr(launch.sys, "executable", str(tmp_path / "python.exe"))
    assert os.path.basename(launch.program()[0]) == TITLE + ".exe"
    assert os.path.basename(launch.program(quiet=True)[0]) == "pythonw.exe"


def test_an_appimage_starts_itself_and_not_the_folder_it_runs_from(monkeypatch):
    monkeypatch.setattr(launch.sys, "frozen", True, raising=False)
    monkeypatch.setattr(launch.sys, "platform", "linux")
    monkeypatch.setenv("APPIMAGE", "/home/a/PAD.AppImage")
    started = []
    launch.start(app_open=True, popen=lambda cmd, **k: started.append((cmd, k)))
    (cmd, k), = started
    assert cmd == ["/home/a/PAD.AppImage", FLAG, "--app-open"] and k["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


def test_the_firewall_is_asked_about_both_programs(monkeypatch):
    look = FW.look_script("C:\\PAD\\pythonw.exe", "C:\\PAD\\PAD Pages.exe", "c:\\pad\\PYTHONW.exe")
    assert "$who = @('c:\\pad\\PYTHONW.exe', 'C:\\PAD\\PAD Pages.exe')" in look
    assert "'C:\\PAD\\PAD Pages.exe') -contains" in FW.open_script("C:\\PAD\\pythonw.exe", 8765, "C:\\PAD\\PAD Pages.exe")
