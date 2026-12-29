"""PAD-2358: music modes, random clips and attract items inside The Big Lebowski's own framework (tools/proc_modes/
padmodes_dp.py). dp and pygame are stand-ins that keep sounds, sequences and layers the way the game does; the rig
proof is in the ticket."""
import importlib.util
import os
import struct
import sys
import threading
import types

import pytest

from pinball_decryptor.plugins.dp import cdmd
from pinball_decryptor.plugins.jjp import maker_attract as MA

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(REPO, *rel.split("/")))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Channel(object):
    def __init__(self, sound):
        self.sound, self.volume, self.queued = sound, None, None

    def get_sound(self):
        return self.sound

    def queue(self, sound):
        self.queued = sound


class Sound(object):
    def __init__(self, path):
        self.path, self.channels, self.stops = str(path), 0, 0

    def play(self, *_a):
        self.channels += 1
        return Channel(self)

    def stop(self):
        self.stops, self.channels = self.stops + 1, 0

    def get_num_channels(self):
        return self.channels


class SoundController(object):
    """dp.sound_controller.SoundController: key -> [Sound, ...], every call on a key's first."""
    instance = None

    def __init__(self):
        SoundController.instance = self
        self.sounds, self.sounds_duck_music, self.played = {}, [], []

    def set_duck_music_sound(self, sound, duck=True):
        if sound in self.sounds_duck_music:
            self.sounds_duck_music.remove(sound)
        if duck:
            self.sounds_duck_music.append(sound)

    def register_sound(self, key, sound_path, duck_music=False):
        s = Sound(sound_path)
        self.set_duck_music_sound(s, duck_music)
        self.sounds.setdefault(key, []).append(s)

    def play(self, key, loops=0, max_time=0, fade_ms=0, volume=1.0, pan=0.5):
        ch = self.sounds[key][0].play()
        self.set_channel_volume(ch, volume, pan)
        self.played.append(ch)
        return ch

    def set_channel_volume(self, channel, volume, pan=0.5):
        channel.volume = volume

    def get_sfx_volume(self):
        return 0.5


class MusicQueue(object):
    def __init__(self, items, channel):
        self.queue, self.queue_index, self.channel = items, 0, channel

    def get_current_item(self):
        return self.queue[self.queue_index]

    def progress_queue(self):
        self.queue_index += 1
        self.channel.queue(SoundController.instance.sounds["music_" + self.queue[self.queue_index].music.name][0])


class Animation(object):
    """dp.Animation: the frames of a .cdmd, its empty last ones dropped."""

    def load(self, path):
        with open(path, "rb") as f:
            data = f.read()
        n, self.width, self.height = cdmd.parse_header(data)
        self.path, self.mirror_x, self.mirror_y = path, False, False
        self.frames, self.frame_addresses = [None] * n, list(range(n))
        return self


class Layer(object):
    def __init__(self, *a, **k):
        self.a, self.k, self.at, self.text = a, k, (0, 0), None

    def set_target_position(self, x, y):
        self.at = (x, y)

    def set_text(self, t):
        self.text = t


class AnimatedLayer(Layer):
    def __init__(self, animation):
        Layer.__init__(self)
        self._animation, self.frame_pointer = animation, 0
        self.last_frame_index = 0                   # as the game's: a clip plays only after reset_last_frame()

    def reset_last_frame(self):
        self.last_frame_index = len(self._animation.frames) - 1

    @property
    def animation(self):
        return self._animation

    def next_frame(self):
        at = self.frame_pointer
        if at > self.last_frame_index:
            return None
        self.frame_pointer = min(at + 1, len(self._animation.frames) - 1)
        return self._animation, at


class Sequence(AnimatedLayer):
    has_anim = True

    def __init__(self, name, path):
        AnimatedLayer.__init__(self, None)
        self.name, self.path, self.anim_name = name, path, name + ".cdmd"

    def load_animation(self):
        if not self._animation:
            self._animation = Animation().load(self.path + self.anim_name)
            self.reset_last_frame()


class Mode(object):
    def __init__(self, priority, *_a):
        self.priority, self.handlers, self.layer = priority, {}, None

    def add_switch_handler(self, name, event_type, delay, handler):
        self.handlers[name] = handler


class Surface(object):
    def __init__(self, size=(8, 4), flags=0, depth=0):
        self.size, self.blits, self.flags = size, [], flags

    def get_size(self):
        return self.size

    def get_bitsize(self):
        return 32

    def fill(self, c):
        self.colour = c

    def blit(self, pic, at):
        self.blits.append((pic.size, at))


class Font(object):
    def __init__(self, px):
        self.px = px

    def size(self, text):
        return len(text) * self.px, self.px


@pytest.fixture
def dp(monkeypatch, tmp_path):
    """(the dp half, the shared runtime, the title's folder) with the game's framework standing in."""
    d = types.ModuleType("dp")
    subs = {"sound_controller": {"SoundController": type("SoundController", (SoundController,), {})},
            "music_queue": {"MusicQueue": type("MusicQueue", (MusicQueue,), {})},
            "sequence": {"Sequence": type("Sequence", (Sequence,), {})}, "mode": {"Mode": Mode}}
    for n, names in subs.items():
        m = types.ModuleType("dp." + n)
        vars(m).update(names)
        setattr(d, n, m)
        monkeypatch.setitem(sys.modules, "dp." + n, m)
    d.SoundController = d.sound_controller.SoundController
    d.Main = types.SimpleNamespace(instance=types.SimpleNamespace(mute=False))
    d.Display = types.SimpleNamespace(instance=types.SimpleNamespace(size=(272, 102)))
    d.Animation, d.AnimatedLayer = Animation, AnimatedLayer
    d.FrameLayer = d.GroupedLayer = d.TextLayer = Layer
    pg = types.ModuleType("pygame")
    pg.mixer = types.SimpleNamespace(Sound=Sound)
    pg.Surface, pg.SRCALPHA = Surface, 0x10000
    pg.image = types.SimpleNamespace(load=lambda p: Surface((544, 102)))
    pg.transform = types.SimpleNamespace(smoothscale=lambda pic, size: Surface(size))
    monkeypatch.setitem(sys.modules, "dp", d)
    monkeypatch.setitem(sys.modules, "pygame", pg)
    modes = tmp_path / "modes"
    modes.mkdir()
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    pm = _load("pad_proc_t2358", "tools/spooky_emu/modes/proc/padmodes_proc.py")
    pm.MODE_DIR = str(modes)
    rt = _load("pad_dp_t2358", "tools/proc_modes/padmodes_dp.py")
    monkeypatch.setattr(rt, "_pm", lambda: pm)
    monkeypatch.setattr(rt, "log", pm.log)
    fonts = {"19px_clarendon_yellow": 19, "20px_cambriabold_white": 14, "10px_cambriabold_white": 6}
    monkeypatch.setattr(rt, "_fonts", lambda: sorted(fonts))
    monkeypatch.setattr(rt, "_font", lambda _m, n: Font(fonts[n]))
    monkeypatch.setattr(rt, "_font_ink", lambda n: (0, fonts[n]))
    return types.SimpleNamespace(rt=rt, pm=pm, dp=d, dir=modes, log=lambda: (tmp_path / "padmodes.log").read_text())


def _sounds(p, cfg, *files):
    (p.dir / "sounds").mkdir()
    for f in files:
        (p.dir / "sounds" / f).write_bytes(b"x")
    (p.dir / "sounds.cfg").write_text(cfg)
    p.rt.hook_sounds()
    return p.dp.SoundController()


def _names(sc):
    return [os.path.basename(c.sound.path) for c in sc.played]


def test_a_music_mode_plays_its_own_song_and_the_games_stays_in_the_others(dp):
    sc = _sounds(dp, "modes\t2\tMine|Yours\nset\t1\t/music/a/a.wav\tmine.wav\n", "mine.wav")
    sc.register_sound("music_a", "/game/assets/music/a/a.wav", True)
    sc.register_sound("music_b", "/game/assets/music/b/b.wav")
    own = sc.sounds["music_a"][0]
    assert list(dp.rt.SOUNDS) == ["music_a"]                # the rest is never looked at again
    dp.pm.SND["mode"] = 0
    sc.play("music_a")
    dp.pm.SND["mode"] = 1
    sc.play("music_a")
    assert _names(sc) == ["a.wav", "mine.wav"]
    # the game stops a song by its key: the one that played before the pick changed is stopped, or both would play
    assert own.stops == 1
    ours = sc.sounds["music_a"][0]
    assert ours in sc.sounds_duck_music                     # ducks as the game's own does
    dp.pm.SND["mode"] = 0
    sc.play("music_a")
    assert sc.sounds["music_a"] == [own] and ours.stops == 1
    sc.play("music_b")
    assert _names(sc)[2:] == ["a.wav", "b.wav"]


def test_only_our_sounds_take_the_modes_loudness(dp):
    sc = _sounds(dp, "set\t0\t/fx/a.wav\tmine.wav\n", "mine.wav")
    sc.register_sound("a", "/g/fx/a.wav")
    sc.register_sound("b", "/g/fx/b.wav")
    dp.pm.SND["mode"], dp.pm.SND["loud"] = 0, dict((i, -6.0) for i in range(8))
    assert sc.play("a", volume=0.8).volume == pytest.approx(0.8 * 10 ** (-6 / 20.0))
    assert sc.play("b", volume=0.8).volume == 0.8


def test_sounds_in_turn_start_with_the_games_own(dp):
    sc = _sounds(dp, "turn\t/fx/a.wav\t1.wav\t2.wav\n", "1.wav", "2.wav")
    sc.register_sound("a", "/g/fx/a.wav")
    for _i in range(4):
        sc.play("a")
    assert _names(sc) == ["a.wav", "1.wav", "2.wav", "a.wav"]


def test_a_key_with_several_sounds_keeps_them_all(dp):
    """The game shuffles a key's files; each of them still plays, and only the one with a sound of ours changes."""
    sc = _sounds(dp, "set\t0\t/fx/a2.wav\tmine.wav\n", "mine.wav")
    dp.pm.SND["mode"] = 0
    for n in ("a1", "a2", "a3"):
        sc.register_sound("a", "/g/fx/%s.wav" % n)
        sc.play("a")                                        # a pick between two registrations loses none of them
    del sc.played[:]
    for _i in range(80):
        sc.play("a")
    assert set(_names(sc)) == {"a1.wav", "mine.wav", "a3.wav"}


def test_the_song_queue_hands_on_the_picked_song(dp):
    """MusicQueue gives its next song to the mixer itself, without play()."""
    sc = _sounds(dp, "set\t0\t/music/b.wav\tmine.wav\n", "mine.wav")
    dp.pm.SND["mode"] = 0
    items = [types.SimpleNamespace(loops=0, music=types.SimpleNamespace(name=n)) for n in "ab"]
    for n in "ab":
        sc.register_sound("music_" + n, "/g/music/%s.wav" % n)
    q = dp.dp.music_queue.MusicQueue(items, sc.play("music_a"))
    q.progress_queue()
    assert os.path.basename(q.channel.queued.path) == "mine.wav"


def test_a_missing_file_leaves_the_games_own(dp, monkeypatch):
    sc = _sounds(dp, "set\t0\t/fx/a.wav\tmine.wav\n", "mine.wav")
    monkeypatch.setattr(dp.rt, "_our_sound", lambda _f: 1 / 0)
    dp.pm.SND["mode"] = 0
    sc.register_sound("a", "/g/fx/a.wav")
    sc.play("a")
    assert _names(sc) == ["a.wav"] and "would not load" in dp.log()


def test_no_sounds_cfg_leaves_the_game_alone(dp):
    play = dp.dp.SoundController.play
    dp.rt.hook_sounds()
    dp.rt.hook_clips()
    assert dp.dp.SoundController.play is play
    assert "load_animation" not in vars(dp.dp.sequence.Sequence)


def _clip(path, n, size=(4, 2)):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    cdmd.write_cdmd(str(path), [b"\1" * (size[0] * size[1] * 3)] * n, n, *size)


def test_a_random_clip_has_the_games_length(dp, tmp_path, monkeypatch):
    game = tmp_path / "game" / "assets" / "sequences" / "a"
    _clip(game / "a.cdmd", 5)
    for name, n, size in (("short.cdmd", 3, (4, 2)), ("long.cdmd", 9, (4, 2)), ("wide.cdmd", 5, (8, 2))):
        _clip(dp.dir / "clips" / name, n, size)
    (dp.dir / "clips.cfg").write_text("assets/sequences/a/a.cdmd\tshort.cdmd\tlong.cdmd\twide.cdmd\n")
    monkeypatch.setattr(dp.pm, "CLIPS_STICKY", -1)
    dp.rt.hook_clips()
    s = dp.dp.sequence.Sequence("a", str(game) + os.sep)
    s.load_animation()
    s.load_animation()                                      # the game asks each time it starts one
    anims, _bag = s.pad_clips
    assert [os.path.basename(a.path) for a in anims] == ["a.cdmd", "short.cdmd", "long.cdmd"]
    assert [len(a.frames) for a in anims] == [5, 5, 5] and anims[1].frame_addresses == [0, 1, 2, 2, 2]
    assert "wide.cdmd is 8x2" in dp.log()
    seen = []
    for _i in range(3):                                     # a round of the bag: each of the three once
        s.frame_pointer = 0
        shown = {s.next_frame()[0].path for _f in range(5)}
        assert len(shown) == 1                              # never changes in the middle of a play
        seen += shown
    assert sorted(seen) == sorted(a.path for a in anims)


def _attract(dp, *items):
    dp.pm.AT_CLIPS = ("cdmd",)
    dp.rt._state["main"] = None
    at = dp.pm.load_attract({"attract_item": "\n".join(items), "attract_every": "5"}, str(dp.dir))
    game = types.SimpleNamespace(switches=[], modes=None, ball=0)
    return dp.rt.make_attract(game, at)


def test_an_attract_picture_keeps_its_shape_on_black(dp):
    (dp.dir / "p.png").write_bytes(b"x")
    a = _attract(dp, "p.png 4")
    assert a.begin(0, 0.0) and a.until == 4.0
    black = a.layer.a[2][0].a[1]
    assert a.layer.opaque and black.size == (272, 102) and black.colour == (0, 0, 0, 255)
    assert black.flags                      # The Big Lebowski dies on a full-screen picture without an alpha channel
    assert black.blits == [((272, 51), (0, 25))]


def test_an_attract_text_takes_the_biggest_font_that_fits(dp):
    a = _attract(dp, "text 5 HELLO|THERE", "text 5 A LINE TOO WIDE FOR IT")
    assert a.begin(0, 0.0)
    assert [t.text for t in a.layer.a[2][1:]] == ["HELLO", "THERE"]
    assert a.layer.a[2][1].a[2].px == 19
    assert a.begin(1, 0.0) and a.layer.a[2][1].a[2].px == 6


def test_an_attract_clip_ends_on_its_last_frame(dp):
    _clip(dp.dir / "c.cdmd", 3, (272, 102))
    a = _attract(dp, "c.cdmd")
    assert a.begin(0, 0.0) and not a.clip_over() and a.clip.hold
    for _i in range(3):
        a.clip.next_frame()
    assert a.clip_over()


# ------------------------------------------------------------------------------------------------- the app's side
def test_the_attract_tab_takes_pictures_and_clips(monkeypatch, manufacturers_by_key, tmp_path):
    monkeypatch.setenv("PAD_DP_MODES_DIR", str(tmp_path / "dp_modes"))
    CM = MA.maker(manufacturers_by_key["dp"])
    label = "big_lebowski-1.15"
    port = CM.load_port(label)
    assert MA.exts(CM, label) == {"picture_file": ("png",), "video_file": ("cdmd",)}
    assert CM.mk().media_exts(port, "video_file") == ("cdmd",)     # PAD-2492: a mode's too
    made = []
    monkeypatch.setattr("pinball_decryptor.core.video.probe_video_duration", lambda _p: made and 500 or 2.0)

    def convert(src, dst, w, h, n, fit=False):
        made.append((w, h, n, fit))
        _clip(dst, n, (w, h))
        return True, ""
    monkeypatch.setattr(cdmd, "video_to_cdmd", convert)
    os.makedirs(CM.title_dir(label), exist_ok=True)
    src = tmp_path / "trip.mp4"
    src.write_bytes(b"x")
    item, why = MA.bring_in(CM, label, str(src))
    assert why is None and item["file"] == "trip.cdmd" and made == [(272, 102, 60, True)]
    with open(os.path.join(CM.title_dir(label), "trip.cdmd"), "rb") as f:
        assert struct.unpack("<3I", f.read(16)[4:]) == (60, 272, 102)
    item, why = MA.bring_in(CM, label, str(src))
    assert item is None and "at most 120 seconds" in why
    MA.write(CM, label, [{"kind": "clip", "file": "trip.cdmd", "seconds": 0, "text": ""}], every=30)
    assert CM.mk().check(CM.title_dir(label), port)[1] == []


@pytest.mark.parametrize("weekly", [False, True])
def test_the_games_start_starts_the_mode_boards(dp, monkeypatch, weekly):
    """PAD-2629: this loader has its own join, and it never started them: a board joined here posted nothing."""
    bid, up = "ab" * 8, []
    (dp.dir / "title.cfg").write_text("game = big_lebowski\n")
    (dp.dir / "scorefeed.cfg").write_text("off\ntitle big_lebowski-1.15\n"
        + "board http://127.0.0.1:9/|%s|%s|%s|Shop floor|KAIJU RUSH\n" % (bid, "cd" * 32, "a" * 16)
        + ("weekly %s|2974|2\nweekmode %s|0|%s|KAIJU RUSH\nweekmode %s|1|%s|RANSOM\n" % (
            bid, bid, "a" * 16, bid, "b" * 16) if weekly else ""))
    main = types.SimpleNamespace(modes=type("Queue", (list,), {"add": lambda self, m: self.append(m)})())
    rt = types.SimpleNamespace(priority=1)
    for name, fake in {"DpGame": lambda m: types.SimpleNamespace(main=m), "_stock": lambda g, m: None,
                       "_make_trace": lambda m, t: None, "make_runtime": lambda *a: rt, "_hook_game": lambda m, r: None,
                       "make_attract": lambda g, at: up.extend(at["items"])}.items():
        monkeypatch.setattr(dp.rt, name, fake)
    monkeypatch.setattr(dp.pm, "hook_leds", lambda g: None)
    monkeypatch.setattr(threading.Thread, "start", lambda self: None)       # nothing is sent from here
    dp.rt._join(main)
    assert dp.pm._state["boards"].boards[0]["machine"] == "Shop floor"
    assert main.modes == [rt]                               # a folder with only a board runs too
    assert [i["week"]["id"] for i in up] == ([bid] if weekly else [])
