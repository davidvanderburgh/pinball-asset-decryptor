"""PAD-2617: what the drawn controller and the drawn cabinet are told."""
import json
import os
import shutil
import subprocess

import pytest

from pinball_decryptor.core import remote_buttons as B
from pinball_decryptor.webui import gamepad_card as GC
from pinball_decryptor.webui.tabs.network import NetworkTab

JS = os.path.join(os.path.dirname(GC.__file__), "static", "js", "core")


# ---------------------------------------------------------------- the controller
class Card(GC.GamepadCardMixin):
    mfr = None

    def __init__(self):
        self.state = {}
        self._pad_init()

    def _pref(self, key, kind):
        return None

    def set(self, **kw):
        self.state.update(kw)

    def _pad_here(self):
        return True

    def _pad_sync(self):
        self._pad_paint()

    def row(self, control):
        return next(r for r in self.state["pad"]["rows"] if r["id"] == control)


@pytest.fixture
def card(monkeypatch):
    monkeypatch.setattr(GC.GP, "offered", lambda mfr: True)
    return Card()


def test_a_tap_that_is_over_before_the_page_draws_is_still_counted(card):
    card._pad_light("x", 1)
    card._pad_light("x", 0)
    assert (card.row("x")["held"], card.row("x")["taps"]) == (False, 1)
    card._pad_light("x", 1)
    assert (card.row("x")["held"], card.row("x")["taps"]) == (True, 2)
    assert card.row("a")["taps"] == 0


def test_the_counts_start_over_when_the_controller_goes(card):
    card._pad_light("lt", 1)
    card._pad_seen("", False)
    assert (card.row("lt")["held"], card.row("lt")["taps"]) == (False, 0)


# ---------------------------------------------------------------- the cabinet
class Net:
    """The tab's own press code on a plain dict of state."""
    _press_seq = 0
    _press_begin, _press_done, _press_run = NetworkTab._press_begin, NetworkTab._press_done, NetworkTab._press_run

    def __init__(self):
        self.s = {"address": "192.0.2.10"}
        self._scores_back = {}                                  # PAD-2715: _show_machine asks it

    def get(self, k):
        return self.s.get(k)

    def set(self, **kw):
        self.s.update(kw)


class Machine:
    def __init__(self, rc=0, door="open"):
        self.rc, self.door = rc, door

    def sh(self, script, timeout=20, check=True):
        if script == B.STATUS:
            return 0, "up 5000\nplat runtime\npad1 4990 %s back start left right\n" % self.door
        return self.rc, ""

    def close(self):
        pass


@pytest.mark.parametrize("machine, state", [(Machine(), "ok"), (Machine(door="closed"), "no"), (Machine(rc=1), "no")])
def test_a_press_is_sent_then_answered(monkeypatch, machine, state):
    from pinball_decryptor.core import remote_send
    monkeypatch.setattr(remote_send, "connect", lambda a: machine)
    net = Net()
    go = net._press_begin("left")
    assert net.s["buttons_press"] == {"name": "left", "state": "sent", "seq": 1}
    assert net._press_begin("right") is None and net.s["buttons_press"]["name"] == "left"
    text, _kind, _need = net._press_run("left", *go)
    net._press_done(not text)
    assert net.s["buttons_press"] == {"name": "left", "state": state, "seq": 1} and not net.s["buttons_busy"]
    net._press_begin("start")
    assert net.s["buttons_press"]["seq"] == 2


def test_a_press_that_ends_after_the_machine_was_changed_shows_nowhere():
    net = Net()
    net._press_begin("left")
    net.set(address="192.0.2.11", buttons_press=None)
    net._press_done(True)
    assert net.s["buttons_press"] is None


def test_another_machine_starts_with_no_press(monkeypatch):
    from pinball_decryptor.webui.tabs import network as N
    monkeypatch.setattr(N, "_machines_state", list)
    at = {"address": "192.0.2.10", "game": ""}
    monkeypatch.setattr(N.pad_ssh_key, "machine", lambda: dict(at))
    net = Net()
    net._known, net.phone = (lambda: True), type("P", (), {"refresh": lambda s: None})()
    net._press_begin("left")
    NetworkTab._show_machine(net)
    assert net.s["buttons_press"]["name"] == "left"
    at["address"] = "192.0.2.11"
    NetworkTab._show_machine(net)
    assert net.s["buttons_press"] is None


def test_a_press_the_machine_could_not_write_down_is_not_ok():
    res = B.press(Machine(rc=1), "left")
    assert (res["ok"], res["reason"], res["need"]) == (False, B.NOT_WRITTEN, "")
    assert B.press(Machine(), "left")["ok"]


# ---------------------------------------------------------------- the page
def test_the_flash_and_the_signs(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    src = open(os.path.join(JS, "press_art.js"), encoding="utf-8").read()
    src = src.split('from "./ui.js";', 1)[1]
    code = ("const html = () => null, tip = () => ({}), cx = () => '';\n" + src + """
let f = flashNext(null, 5, 0, 160); const first = f.until;
f = flashNext(f, 6, 100, 160); const tap = f.until;
f = flashNext(f, 6, 150, 160); const kept = f.until;
f = flashNext(f, 0, 900, 160); const over = f.until > 900;
console.log(JSON.stringify([first, tap, kept, over, signsOf("Xbox controller") === LETTERS,
  signsOf("Sony Interactive Entertainment DualSense Wireless Controller") === SIGNS, signsOf("Switch controller")]));""")
    js = tmp_path / "t.mjs"
    js.write_text(code, encoding="utf-8")
    out = subprocess.run([node, str(js)], capture_output=True, text=True, timeout=60)
    assert json.loads(out.stdout) == [0, 260, 260, False, True, True, None], out.stderr


def test_every_control_and_every_remote_button_has_its_place():
    src = open(os.path.join(JS, "press_art.js"), encoding="utf-8").read()
    pad, cab = src.split("function padShapes", 1)[1].split("function PadPart")[0], src.split("const CAB = {", 1)[1].split("};")[0]
    for c, _label in GC.GP.CONTROLS:
        assert " %s: " % c in pad, c
    for name in B.ALL_NAMES:
        assert " %s: " % name in cab, name
