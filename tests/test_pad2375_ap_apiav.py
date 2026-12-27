"""PAD-2375: modes on Oktoberfest, Hot Wheels, Legends of Valhalla, Galactic Tank Force and BBQ Challenge.

The last three draw through apiav, American Pinball's own player, which takes JSON lines; padapiav.py stands in for
procgame's dmd module there.  Checked here against a player that only writes down what it is told."""
import importlib.util
import json
import os
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROC = os.path.join(ROOT, "tools", "proc_modes")
RUNTIME = os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc")
APIAV = ["bbq-24.07.04", "hot_wheels-21.10.24", "galactic_tank_force-25.08.28", "galactic_tank_force-26.07.27B"]
PICTURES = ["oktoberfest-22.09.19", "legends_of_valhalla-25.08.27", "legends_of_valhalla-26.08.22"]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mk():
    return _load("pad_mkprocmodes_t2375", os.path.join(PROC, "mkprocmodes.py"))


@pytest.fixture(scope="module")
def pm():
    return _load("pad_padmodes_proc_t2375", os.path.join(RUNTIME, "padmodes_proc.py"))


@pytest.fixture()
def av():
    return _load("pad_padapiav_t2375", os.path.join(RUNTIME, "padapiav.py"))


class _AV(object):
    def __init__(self):
        self.said = []

    def send(self, text):
        assert text.endswith("\r\n")
        self.said += [json.loads(x) for x in text.split("\r\n") if x]

    def take(self):
        out, self.said = self.said, []
        return out


class _SC(object):                      # beside _AV, in one module, as apiav's SoundController is beside AVController
    def __init__(self):
        self.calls, self.current_music_key = [], "main_play"

    def play(self, key, **_k):
        self.calls.append(("play", key))

    def play_music(self, key, loops=-1):
        self.calls.append(("music", key))
        self.current_music_key = key

    def stop_music(self):
        self.calls.append(("stop",))
        self.current_music_key = None


def _game(sound=None):
    return types.SimpleNamespace(av_controller=_AV(), sound=sound or _SC())


# ============================================================================ ports and starter modes
@pytest.mark.parametrize("label", APIAV + PICTURES)
def test_port_and_starter_modes(mk, label):
    port = mk.load_port(label)
    assert port["maker"] == "ap" and port["shots" if "shots" in port else "switches"]
    assert (port.get("screen") == "apiav") == (label in APIAV)
    modes, problems = mk.check(os.path.join(PROC, "examples", label), port)
    assert problems == [] and len(modes) == 2


@pytest.mark.parametrize("key,no", [("font_title = hw_bold", False), ("music_duck = 50", True)])
def test_what_an_apiav_title_takes(mk, tmp_path, key, no):
    port = mk.load_port("hot_wheels-21.10.24")
    src = os.path.join(PROC, "examples", "hot_wheels-21.10.24")
    for fn in os.listdir(src):
        with open(os.path.join(src, fn), encoding="utf-8") as f:
            text = f.read()
        (tmp_path / fn).write_text(text + ("\n%s\n" % key if fn.startswith("1_") else ""), encoding="utf-8")
    _m, problems = mk.check(str(tmp_path), port)
    assert any(key.split()[0] in p for p in problems) == no, problems


def test_the_tab_says_why_sounds_and_clips_are_not_swapped():
    from pinball_decryptor.plugins import mode_extras as ME
    for label in APIAV:
        assert ME.sounds_refusal("ap", label) == ""              # PAD-2497: music modes work, the rest does not
        assert "separate player" in ME.modes_only(ME.module("ap").load_port(label))
        assert "separate video player" in ME.clips_refusal("ap", label)
    for label in PICTURES + ["houdini-21.10.25"]:
        assert ME.sounds_refusal("ap", label) == ""
        assert ME.modes_only(ME.module("ap").load_port(label)) == ""
        assert "plays no clips" in ME.clips_refusal("ap", label)


# ============================================================================ which games it is for
def test_only_a_game_whose_sound_is_the_players_too(av):
    assert av.on(types.SimpleNamespace()) is None
    g = _game()
    assert av.on(g) is av.on(g) is not None and av.dmd_of(g) is av.DMD
    other = type("SoundController", (), {"__module__": "procgame.sound"})()      # Oktoberfest: an av_controller, unused
    assert av.on(_game(sound=other)) is None


def test_a_layer_has_what_the_games_own_code_reads(av):
    # Hot Wheels logs the fields of every mode's layer when its modes change, and stops when one is missing
    for x in (av.Layer(), av.FrameLayer(), av.GroupedLayer(10, 10)):
        for name in ("opaque", "enabled", "composite_op", "transition", "blendmode", "alpha", "tag", "target_x", "target_y",
                     "target_x_offset", "target_y_offset", "container_x_offset", "container_y_offset", "scale_x", "scale_y",
                     "container_x_scale", "container_y_scale"):
            getattr(x, name)
        x.reset()
        assert x.enabled is True and x.next_frame() is None and x.composite_next(None) is None


# ============================================================================ the screen
def _box(av, color=(0, 0, 0, 128)):
    f = av.Frame(100, 50)
    f.fill_rect(0, 0, 100, 50, color)
    layer = av.FrameLayer(frame=f)
    layer.set_target_position(10, 20)
    return layer


def test_a_panel_is_made_once_changed_and_hidden(av):
    g = _game()
    p, say = av.on(g), g.av_controller
    p.screen.show("runtime", _box(av))
    made = say.take()
    assert len(made) == 1
    r = made[0]["Rectangle"]
    assert (r["x"], r["y"], r["width"], r["height"]) == (10, 20, 100, 50) and r["fillColor"] == "00000080" and r["enabled"]
    p.screen.show("runtime", _box(av))
    assert say.take() == []                                       # nothing changed: nothing is sent
    p.screen.show("runtime", _box(av, (255, 0, 0)))
    assert say.take() == [{"setAttribute": {"id": r["id"], "fillColor": "FF0000FF"}}]
    p.screen.show("runtime", None)
    # hidden, never deleted: deleting one picture on Hot Wheels takes its texture from every other
    assert say.take() == [{"setAttribute": {"id": r["id"], "enabled": False}}]
    p.screen.show("runtime", _box(av))
    again = say.take()
    assert again == [{"setAttribute": {"id": r["id"], "enabled": True, "fillColor": "00000080"}}]


def test_a_hidden_layer_draws_nothing(av):
    layer = _box(av)
    layer.enabled = False
    g = _game()
    av.on(g).screen.show("runtime", av.GroupedLayer(1920, 1080, [layer]))
    assert g.av_controller.take() == []


def test_a_clip_is_deleted_when_it_goes(av):
    g = _game()
    clip = av.MovieLayer(movie_file_path="none.mp4", repeat=True)
    av.on(g).screen.show("attract", clip)
    v = g.av_controller.take()[0]["Video"]
    assert v["loop"] is True and v["pathname"] == "none.mp4"
    av.on(g).screen.show("attract", None)
    assert g.av_controller.take() == [{"setAttribute": {"id": v["id"], "deleted": True}}]


def test_a_clip_over_a_redrawn_panel_plays_on(av, monkeypatch):
    """PAD-2369: each draw sets the panel, then the panel with the clip over it. The player is told the last only: taken
    down and started again every draw, the clip stood on its first frame and the whole screen with it (BBQ Challenge)."""
    monkeypatch.setattr(av, "movie_facts", lambda p: (640, 360, 2.0))
    game = _game()
    cls = av.mode_class(game, type("M", (object,), {}), "runtime")
    m, dmd = cls(), av.dmd_of(game)
    clip = dmd.MovieLayer(repeat=True, movie_file_path="/c.mp4")
    for k in range(4):
        av.drawing(m, True)
        m.layer = panel = _box(av)
        m.layer = dmd.GroupedLayer(1366, 768, [panel, clip])
        assert not game.av_controller.said
        av.drawing(m, False)
        said = game.av_controller.take()
        assert [list(x)[0] for x in said] == (["Rectangle", "Video"] if k == 0 else []), said
    av.drawing(m, True)
    m.layer = panel
    av.drawing(m, False)
    assert [x["setAttribute"].get("deleted") for x in game.av_controller.take()] == [True]
    av.drawing(m, True)                     # the mode ended under an open menu: nothing left to draw
    m.layer = None
    av.drawing(m, False)
    assert [x["setAttribute"].get("enabled") for x in game.av_controller.take()] == [False]


def test_setting_a_modes_layer_shows_it(av):
    g = _game()

    class Mode(object):
        pass
    cls = av.mode_class(g, Mode, "runtime")
    m = cls()
    m.layer = None
    assert g.av_controller.take() == []
    m.layer = _box(av)
    assert "Rectangle" in g.av_controller.take()[0] and m.layer is not None


# ============================================================================ the sounds
def test_a_modes_music_takes_the_games_place_and_gives_it_back(av):
    g = _game()
    snd = av.on(g).sound
    snd.register_music("mine", "mine.ogg")
    snd.play_music("mine")
    said = g.av_controller.take()
    assert said[0]["Sound"]["pathname"] == "mine.ogg" and said[0]["Sound"]["loop"] is True
    assert said[1]["setAttribute"]["play"] is True and g.sound.calls == [("stop",)]
    assert snd.stop_music() == "main_play" and g.sound.calls[-1] == ("music", "main_play")
    assert g.av_controller.take()[0]["setAttribute"]["stop"] is True


# ============================================================================ the runtime on ApiLib's trough and lists
class _Timed(object):
    def autolaunch(self, **_k):
        pass

    def serve(self, **_k):
        pass


class _Flag(object):                     # procgame's Trough: a flag, no time
    def enable_ball_save(self, enable=True):
        pass


def test_only_apilibs_trough_times_its_ball_save(pm):
    assert pm._timed_trough(_Timed()) and not pm._timed_trough(_Flag()) and not pm._timed_trough(None)


def test_launch_coil_of_apilibs_trough():
    sys.path.insert(0, RUNTIME)
    try:
        import padmix_proc
    finally:
        sys.path.remove(RUNTIME)
    mix = object.__new__([c for c in vars(padmix_proc).values() if isinstance(c, type) and hasattr(c, "launch_coil")][0])
    coil = types.SimpleNamespace(name="autoFire", pulse=lambda *_a: None)
    mix.lane_coil = 0
    mix.rt = types.SimpleNamespace(game=types.SimpleNamespace(trough=types.SimpleNamespace(autolaunch_coil=coil), coils=[]))
    mix.launch_coil()
    assert mix.lane_coil is coil


def test_a_split_asset_list_is_read_whole(pm, monkeypatch, tmp_path):
    pytest.importorskip("yaml")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "asset_list.yaml").write_text(
        "AssetListFiles:\n  - config/more.yaml\nAudio:\n  Effects:\n    - key: a\n")
    (tmp_path / "config" / "more.yaml").write_text("Audio:\n  Effects:\n    - key: b\n  Voice:\n    - key: c\n")
    monkeypatch.setattr(pm, "_HERE", str(tmp_path / "pad"))
    got = pm._asset_list(None)["Audio"]
    assert [r["key"] for r in got["Effects"]] == ["a", "b"] and [r["key"] for r in got["Voice"]] == ["c"]
