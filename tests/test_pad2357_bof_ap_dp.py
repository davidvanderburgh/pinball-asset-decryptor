"""PAD-2357: practice mode, colour-blind inserts and spoken scores on Barrels of Fun, American Pinball and Dutch
Pinball. Stand-ins only; the rig proof is in the ticket."""
import importlib.util
import os
import re
import sys
import types
import zipfile

import pytest

from pinball_decryptor.core import accessibility as AC
from pinball_decryptor.core import practice as PRA
from pinball_decryptor.plugins import mode_access as MA

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DP_EMU = os.path.join(REPO, "tools", "dp_emu")
if DP_EMU not in sys.path:
    sys.path.insert(0, DP_EMU)
import mkdpmulti  # noqa: E402


def _src(*p):
    with open(os.path.join(REPO, *p), encoding="utf-8") as f:
        return f.read()


def _load(name, *p):
    spec = importlib.util.spec_from_file_location(name, os.path.join(REPO, *p))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ---------------------------------------------------------------------------- the lists
@pytest.mark.parametrize("key", ["bof", "ap", "dp"])
def test_both_lists_have_the_maker(key):
    m = types.SimpleNamespace(key=key, _era="")
    assert PRA.offered(m) and AC.offered(m)


# ---------------------------------------------------------------------------- a folder of settings only
def test_the_card_builder_and_the_app_agree_on_a_settings_folder(tmp_path):
    assert mkdpmulti.ALONE_KEYS == MA.ALONE_KEYS
    cfg = tmp_path / "title.cfg"
    for text, want in (("title = T\n", False), ("practice = off\n", False), ("practice = on\n", True),
                       ("colour_blind = red_green  # deuteranopia\n", True), ("# spoken_scores = on\n", False)):
        cfg.write_text(text)
        assert mkdpmulti.settings_on(str(tmp_path)) is want, text
        assert MA.settings_on(str(tmp_path)) is want, text
    assert not mkdpmulti.settings_on(str(tmp_path / "nowhere"))


def _menu(tmp_path, modes):
    sd = tmp_path / "sel"
    sd.mkdir()
    for n in ("dpselect", "dpprocsw", "padselect.sh", "font.ttf", "padvm_py.so"):
        (sd / n).write_bytes(b"x")
    a = types.SimpleNamespace(selector_dir=str(sd), video_mode=None, modes=str(modes))
    out = tmp_path / "u.zip"
    with zipfile.ZipFile(str(out), "w") as z:
        mkdpmulti._write_menu(z, "V", a, "conf", "builds", {}, None, None)
    with zipfile.ZipFile(str(out)) as z:
        return set(z.namelist())


def test_settings_and_words_ride_the_dutch_pinball_card(tmp_path):
    md = tmp_path / "modes"
    (md / "speak").mkdir(parents=True)
    (md / ".speak_cache").mkdir()
    (md / "title.cfg").write_text("spoken_scores = on\n")
    (md / "speak" / "speak_00_zero.wav").write_bytes(b"RIFF")
    (md / ".speak_cache" / "zero.wav").write_bytes(b"RIFF")
    names = _menu(tmp_path, md)
    assert {"V/pad/vm/modes/title.cfg", "V/pad/vm/modes/speak/speak_00_zero.wav"} <= names
    assert not any(".speak_cache" in n for n in names)


def test_a_folder_that_asks_for_nothing_is_still_refused(tmp_path):
    md = tmp_path / "modes"
    md.mkdir()
    (md / "title.cfg").write_text("practice = off\ncolour_blind = off\n")
    with pytest.raises(mkdpmulti.Refused):
        _menu(tmp_path, md)


# ---------------------------------------------------------------------------- Barrels of Fun's Build and Try it
def test_bof_build_makes_the_words_first(monkeypatch):
    from pinball_decryptor.webui import modes_bof as W
    calls = []

    def sync(d, log=None, **_k):
        log("making the words", "info")                    # as mode_access logs: a text and a level
        calls.append("words")
        return 34
    monkeypatch.setattr(MA, "sync", sync)
    monkeypatch.setattr(W.BM, "title_dir", lambda label: "x")
    monkeypatch.setattr(W.BM, "build", lambda label, out, log=None: calls.append("build"))
    ends = []
    me = types.SimpleNamespace(_bof_build={"lines": [], "modes": 0}, _bof_build_end=None, ctx=types.SimpleNamespace(
        loop=types.SimpleNamespace(post=lambda _f, ok, msg: ends.append((ok, msg)))))
    me._bof_access_words = types.MethodType(W.BofModesMixin._bof_access_words, me)
    W.BofModesMixin._bof_build_worker(me, "lab", "out")
    assert calls == ["words", "build"] and ends[0][0] is True
    assert me._bof_build["lines"] == ["making the words"]


def test_bof_goes_on_without_a_voice(monkeypatch):
    from pinball_decryptor.webui import modes_bof as W

    def sync(d, log=None, **_k):
        raise OSError("no voice")
    monkeypatch.setattr(MA, "sync", sync)
    monkeypatch.setattr(W.BM, "title_dir", lambda label: "x")
    said = []
    assert W.BofModesMixin._bof_access_words(None, "lab", lambda m, *_a: said.append(m)) == 0
    assert "no voice" in said[0]


def test_bof_try_it_makes_the_words_before_it_stages():
    body = _src("pinball_decryptor", "webui", "modes_bof.py").split("def bof_try(self):")[1]
    assert 0 < body.index("_bof_access_words") < body.index("stage_try")


# ---------------------------------------------------------------------------- the Godot runtime on BoF
def test_godot_remaps_the_lamp_command_and_not_twice():
    gd = _src("tools", "spooky_emu", "modes", "godot", "pad_modes.gd")
    hook = gd.split('const AC_BOF_LEDS := """')[1].split('"""')[0]
    assert "func generate_command(" in hook and "super(_board)" in hook
    assert "current_color = e[1]" in hook                  # the game reads back its own colour, not ours
    assert re.search(r"ac_hooked or ac_cvd == 0", gd)      # our modes' colours go through the hook once


# ---------------------------------------------------------------------------- the P-ROC runtime's LED hook
def _pm(tmp_path, monkeypatch, name):
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    return _load(name, "tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")


def test_rgb_leds_are_remapped_and_one_colour_lamps_are_not(tmp_path, monkeypatch):
    pm = _pm(tmp_path, monkeypatch, "pad_pm_2357a")

    class Led(object):
        def __init__(self, name, addrs):
            self.name, self.addrs, self.got = name, addrs, []

        def color(self, c):
            self.got.append(tuple(c) if isinstance(c, (list, tuple)) else c)

    class Flasher(Led):                                     # a second class: wrapped too, and only once
        pass
    leds = [Led("rgb", [1, 2, 3]), Led("white", [4]), Flasher("f", [5, 6, 7])]
    pm.ACCESS.update(cvd_on=True, cvd=1, hooked=False)
    pm.hook_leds(types.SimpleNamespace(leds=leds))
    red = AC.remap(0xff0000, "red_green") if isinstance(AC.PRESET_ORDER[0], str) else AC.remap(0xff0000, 1)
    want = ((red >> 16) & 255, (red >> 8) & 255, red & 255)
    assert want != (255, 0, 0)
    leds[0].color((255, 0, 0))
    leds[1].color([255])
    leds[2].color((255, 0, 0))
    assert leds[0].got == [want] and leds[1].got == [(255,)] and leds[2].got == [want]


# ---------------------------------------------------------------------------- The Big Lebowski, joined for real
@pytest.fixture
def tbl(tmp_path, monkeypatch):
    """padmodes_dp.py on a stand-in dp.main.Main, with only title.cfg in its modes folder."""
    md = tmp_path / "modes"
    md.mkdir()
    (md / "title.cfg").write_text("title = T\npractice = on\ncoop = on\ncompetition = on\nspoken_scores = on\n"
                                  "colour_blind = red_green\nhandicap = on\n")
    (md / "speak").mkdir()
    for _i, n in AC.word_files():
        (md / "speak" / os.path.basename(n)).write_bytes(b"RIFF")
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    monkeypatch.setenv("PAD_MODES_DIR", str(md))
    pm = _load("pad_pm_2357b", "tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")
    pm.MODE_DIR = str(md)
    m = _load("pad_dp_2357", "tools", "proc_modes", "padmodes_dp.py")
    monkeypatch.setattr(m, "_pm", lambda: pm)

    class Mode(object):
        def __init__(self, priority=0, *_a):
            self.priority = priority

        def __getattr__(self, name):                       # delay, cancel_delayed, add_switch_handler...
            if name.startswith("_"):
                raise AttributeError(name)
            return lambda *a, **k: None

    class Queue(list):
        add = list.append

    class Player(object):
        def __init__(self):
            self.score, self.name = 0, "P"

    class Main(object):
        def __init__(self):
            self.modes, self.players, self.ball, self.balls_per_game = Queue(), [Player()], 0, 3
            self.switches, self.coils, self.lamps, self.leds, self.flippers_enabled = {}, {}, {}, {}, True
            self.current_player_index, self.extra = 0, 10

        def current_player(self):
            return self.players[0]

        def get_balls_per_game(self):
            return self.extra

        def enable_flippers(self, on):
            self.flippers_enabled = on

        def tick(self):
            pass
        reset = start_game = ball_starting = ball_ended = game_ended = tick

    class Tilt(object):
        tilted = False

        def tilt(self):
            self.tilted = True

    class BallSave(object):
        is_active, left = False, 0

        def enable(self, t):
            self.is_active, self.left = True, t

        def disable(self):
            self.is_active, self.left = False, 0

        def time_left(self):
            return self.left
    Tilt.instance, BallSave.instance = Tilt(), BallSave()
    main = Main()
    dp, dpm = types.ModuleType("dp"), types.ModuleType("dp.mode")
    dpm.Mode, dp.mode = Mode, dpm
    dp.Main = types.SimpleNamespace(instance=main)
    dp.SoundController = types.SimpleNamespace(instance=types.SimpleNamespace(get_voice_volume=lambda: 0.4))
    tilt, save = types.ModuleType("game.modes.tilt"), types.ModuleType("game.modes.ballsave")
    tilt.Tilt, save.BallSave = Tilt, BallSave
    for k, v in (("dp", dp), ("dp.mode", dpm), ("game.modes.tilt", tilt), ("game.modes.ballsave", save)):
        monkeypatch.setitem(sys.modules, k, v)
    m._join(main)
    return types.SimpleNamespace(m=m, pm=pm, main=main, tilt=Tilt.instance, save=BallSave.instance,
                                 log=lambda: (tmp_path / "padmodes.log").read_text(encoding="utf-8"))


def test_settings_alone_join_the_big_lebowski(tbl):
    assert tbl.m._state["rt"], tbl.log()
    page = tbl.m._state["page"]
    assert page in tbl.main.modes and tbl.m._state["rt"] in tbl.main.modes
    assert tbl.pm.PRACTICE["on"] and tbl.pm.ACCESS["cvd_on"] and tbl.pm.ACCESS["sp_on"]
    assert tbl.pm.COOP["on"] and tbl.pm.COMP["on"] and tbl.pm.LEVELS["hc_on"]
    assert tbl.pm.ACCESS["volume"]() == 0.4


def test_a_ball_end_and_a_tilt_reach_the_page_once(tbl, monkeypatch):
    said = []
    monkeypatch.setattr(tbl.pm, "ac_ball_end", lambda g: said.append("end"))
    tbl.main.ball = 1
    tbl.main.ball_ended()
    assert said == ["end"]
    tbl.tilt.tilt()
    assert said == ["end", "end"]


def test_a_practice_game_is_one_ball_even_when_bowling(tbl):
    assert tbl.main.get_balls_per_game() == 10
    tbl.pm.PRACTICE["game"], tbl.main.ball, tbl.main.balls_per_game = 0, 1, 1
    assert tbl.main.get_balls_per_game() == 1
    tbl.pm.PRACTICE["game"] = None
    assert tbl.main.get_balls_per_game() == 10


def test_the_games_own_ball_save_is_used(tbl):
    g = tbl.pm._state["game"]
    g.enable_ball_saver(1, 15)
    assert g.ball_save.is_active() and g.ball_save.time_remaining() == 15
    g.ball_save.disable()
    assert not g.ball_save.is_active()
