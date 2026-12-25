"""The switch matrix takes its keys from the GAME's window too (item 118).

jjpkeys.py reports presses made in the game's nested display; the matrix maps
them through its own resolved keymap and applies them with the handlers its Tk
bindings use.  Pure: no Tk window, no X server."""
import importlib.util
import os
import sys
import types

import pytest

pytest.importorskip("tkinter")  # jjpsw imports tkinter at module load

JJPSW = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "tools", "jjp_emu", "jjpsw.py")


@pytest.fixture(scope="module")
def m():
    sys.path.insert(0, os.path.dirname(JJPSW))  # jjpsw imports its neighbour jjpslot
    spec = importlib.util.spec_from_file_location("jjpsw_gamekeys", JJPSW)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_game_window_uses_the_matrix_keymap(m):
    bindings = [(("1",), "Start", (3, 1)),
                (("Left", "a"), "L Flipper", (1, 1)),
                (("Return",), "Menu Enter", None)]           # unresolved: no key
    got = m.game_key_actions(bindings, ball_keys=[(("space",), "Plunge", "plunge")])
    assert got == {"1": ("switch", (3, 1)), "Left": ("switch", (1, 1)),
                   "a": ("switch", (1, 1)), "space": ("ball", "plunge")}


def test_a_press_in_the_game_window_is_the_matrix_key(m):
    """A press closes the switch until its release, Shift latches, a ball key goes to the feeder, and
    anything else is ignored - exactly what the matrix window does."""
    calls = []
    fake = types.SimpleNamespace(
        _gk_actions=m.game_key_actions([(("Left",), "L", (1, 1)), (("1",), "S", (3, 1))],
                                       ball_keys=[(("d",), "Drain", "drain")]),
        _gk_ready=False,
        feeder=types.SimpleNamespace(drain=lambda: calls.append("drain")),
        key_down=lambda k: calls.append(("down", k)),
        key_up=lambda k: calls.append(("up", k)),
        toggle=lambda k: calls.append(("toggle", k)),
        _keys_log=lambda msg: None)
    for line in ("ready :1 3", "press Left 0", "press 1 1", "press d 0",
                 "press Up 0", "garbage", "", "release Left", "release d"):
        m.MatrixUI._game_key_line(fake, line)
    assert fake._gk_ready is True
    assert calls == [("down", (1, 1)), ("toggle", (3, 1)), "drain", ("up", (1, 1))]


class _Clock:
    """root.after as a list of jobs the test runs by hand."""
    def __init__(self):
        self.jobs = {}
        self.n = 0

    def after(self, ms, fn):
        self.n += 1
        self.jobs[self.n] = (ms, fn)
        return self.n

    def after_cancel(self, job):
        self.jobs.pop(job, None)

    def run(self):
        jobs, self.jobs = self.jobs, {}
        for _ms, fn in jobs.values():
            fn()


def _held_ui(m):
    state = {}
    shm = types.SimpleNamespace(set_switch=lambda fb, mask, on: state.__setitem__((fb, mask), on))
    ui = types.SimpleNamespace(shm=shm, root=_Clock(), latched=set(), _held={}, pulse_ms=120)
    ui._key_open = lambda k: m.MatrixUI._key_open(ui, k)
    return ui, state


def test_two_held_keys_close_two_switches_at_once(m):
    """Holding both flipper keys must read as both buttons held (PAD-1948): a
    key closes its switch until it is let go, whatever the other keys do."""
    ui, state = _held_ui(m)
    left, right = (1, 1), (1, 2)
    m.MatrixUI.key_down(ui, left)
    m.MatrixUI.key_down(ui, right)
    assert state == {left: True, right: True}
    m.MatrixUI.key_up(ui, left)
    ui.root.run()
    assert state == {left: False, right: True}
    m.MatrixUI.key_up(ui, right)
    ui.root.run()
    assert state == {left: False, right: False} and not ui._held


def test_a_repeating_held_key_never_opens_its_switch(m):
    """The keyboard repeats a held key as release-then-press; the press takes
    the release back, so the switch stays closed throughout."""
    ui, state = _held_ui(m)
    key = (1, 1)
    seen = []
    ui.shm.set_switch = lambda fb, mask, on: seen.append(on)
    m.MatrixUI.key_down(ui, key)
    for _ in range(5):
        m.MatrixUI.key_up(ui, key)
        m.MatrixUI.key_down(ui, key)
        ui.root.run()
    assert seen == [True]
    m.MatrixUI.key_up(ui, key)
    ui.root.run()
    assert seen == [True, False]


def test_a_quick_tap_still_closes_the_switch_for_a_pulse(m):
    ui, _state = _held_ui(m)
    m.MatrixUI.key_down(ui, (1, 1))
    m.MatrixUI.key_up(ui, (1, 1))
    (ms, _fn), = ui.root.jobs.values()
    assert 100 <= ms <= 120


@pytest.fixture(scope="module")
def k():
    import importlib.util
    import os
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "tools", "jjp_emu", "jjpkeys.py")
    spec = importlib.util.spec_from_file_location("jjpkeys_undertest", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_game_window_reports_releases_too(k):
    ev = bytearray(k.XEVENT_SIZE)
    ev[k.KEYCODE_OFF] = 113
    ev[0] = k.KEY_RELEASE
    assert k.press_line(bytes(ev), {113: "Left"}) == "release Left"
    ev[0] = k.KEY_PRESS
    assert k.press_line(bytes(ev), {113: "Left"}) == "press Left 0"
