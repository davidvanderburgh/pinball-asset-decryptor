"""PAD-2367: auto_launch, hold_ball, game_sounds, music_duck and hud on the games written in Python, with a stand-in
for each of their sound controllers (Spooky's procgame, American Pinball's, The Big Lebowski's dp)."""
import sys
import types

import pytest

from tests.test_pad2367_proc import _hit, _rt  # noqa: F401 - the same runtime on the same stand-in game


class _Chan:
    """A pygame channel: a new sound starts at full volume."""

    def __init__(self):
        self.snd, self.vol = None, 1.0

    def play(self, snd, *a):
        self.snd, self.vol = snd, 1.0

    def get_busy(self):
        return self.snd is not None

    def get_sound(self):
        return self.snd

    def get_volume(self):
        return self.vol

    def set_volume(self, v, right=None):
        self.vol = v


class _Snd:
    def __init__(self, secs=2.0):
        self.secs = secs

    def get_length(self):
        return self.secs


def _mixer():
    ch = [_Chan() for _ in range(8)]
    return types.SimpleNamespace(ch=ch, get_num_channels=lambda: 8, Channel=lambda i: ch[i],
                                 find_channel=lambda: next((c for c in ch[2:] if not c.get_busy()), None))


def _spooky(monkeypatch):
    mod = types.ModuleType("spk_sound_t")
    mod.mixer, mod.CH_VOICE = _mixer(), 1

    class SoundController(object):
        def __init__(self):
            self.volume, self.ducking_enabled, self.music_ducking_effect = 0.8, True, 1.0
            self.music_vol = 0.8
            self.sounds = {"ding": {"sound_list": [_Snd()], "is_voice": False},
                           "hello": {"sound_list": [_Snd()], "is_voice": True},
                           "mine": {"sound_list": [_Snd()], "is_voice": True}}

        def play(self, key):
            mod.mixer.find_channel().play(self.sounds[key]["sound_list"][0])

        def play_voice(self, key):
            self.__music_ducking(True)
            mod.mixer.ch[1].play(self.sounds[key]["sound_list"][0])

        def voice_over(self):
            mod.mixer.ch[1].snd = None
            self.__music_ducking(False)

        def __music_ducking(self, enable):
            self.music_ducking_effect = 0.3 if enable else 1.0
            self.__set_volume(self.volume)

        def __set_volume(self, v):
            self.music_vol = round(v * self.music_ducking_effect, 3)
    SoundController.__module__ = "spk_sound_t"
    monkeypatch.setitem(sys.modules, "spk_sound_t", mod)
    return SoundController(), mod.mixer


def test_spooky_sounds_are_silent_and_come_back(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = lane\ngame_sounds = speech\n")
    sc, mx = _spooky(monkeypatch)
    r.game.sound = sc
    sc.play("ding")                                 # already playing: it fades
    sc.play_voice("hello")
    _hit(r, "lane")
    r.clock[0] += 0.15
    r.mode_tick()
    assert mx.ch[2].vol == pytest.approx(0.5, abs=0.02) and mx.ch[1].vol == 1.0
    r.clock[0] += 0.2
    r.mode_tick()
    assert mx.ch[2].vol == 0
    sc.play("ding")                                 # a new one: silent at once, whatever was there before
    r.mode_tick()
    assert mx.ch[3].vol == 0
    r.pad_stop(r.a, "test")
    r.mode_tick()
    assert mx.ch[2].vol == 1.0 and mx.ch[3].vol == 1.0


def test_spooky_our_callout_is_heard_over_silent_ones(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = lane\ngame_sounds = none\nmusic_duck = 50\n")
    sc, mx = _spooky(monkeypatch)
    r.game.sound = sc
    _hit(r, "lane")
    sc.play_voice("hello")
    assert sc.music_vol == 0.8                      # nobody hears it: the music stays up
    r.mode_tick()
    assert mx.ch[1].vol == 0
    r.pad_sound(r.a, "sound_shot", "mine")
    r.mode_tick()
    assert mx.ch[2].snd is sc.sounds["mine"]["sound_list"][0] and mx.ch[2].vol == 0.8
    assert sc.music_vol == 0.4
    sc.voice_over()                                 # the silent one ends: ours still dips the music
    assert sc.music_vol == 0.4
    mx.ch[2].snd = None
    r.mode_tick()
    assert sc.music_vol == 0.8


@pytest.mark.parametrize("word,want", [("game", 0.24), ("light", 0.566), ("none", 0.8), ("50", 0.4), ("0", 0.0)])
def test_spooky_dip(tmp_path, monkeypatch, word, want):
    r = _rt(tmp_path, monkeypatch, "start = lane\nmusic_duck = %s\n" % word)
    sc, _mx = _spooky(monkeypatch)
    r.game.sound = sc
    _hit(r, "lane")
    sc.play_voice("hello")
    assert sc.music_vol == want
    sc.voice_over()
    assert sc.music_vol == 0.8
    r.pad_stop(r.a, "test")
    sc.play_voice("hello")
    assert sc.music_vol == 0.24                     # the game's own again


def _houdini(monkeypatch):
    mod = types.ModuleType("ap_sound_t")
    vol, on = {}, {}
    mod.TYPE_VOICE, mod.TYPE_FANFARE = 1, 3
    mod.vol, mod.on = vol, on
    mod.Mix_Playing = lambda i: i in on
    mod.Mix_HaltChannel = lambda i: on.pop(i, None)

    def mix_volume(i, v):
        was = vol.get(i, 128)
        if v >= 0:
            vol[i] = v
        return was
    mod.Mix_Volume = mix_volume

    class SoundController(object):
        def __init__(self):
            self.channels = [types.SimpleNamespace(key=None) for _ in range(8)]
            snd = lambda t, d=1.0: [types.SimpleNamespace(sound_type=t, duck=d, duck_speed=1, duration=2.0)]
            self.sounds = {"ding": snd(-1), "tada": snd(3, 0.5), "hello": snd(1, 0.3), "mine": snd(1, 0.3)}
            self.dips = []

        def _play(self, key, channel):
            s = self.sounds[key][0]
            if s.duck < 1:
                self.duck(s.duck, s.duck_speed, 0)
            self.channels[channel].key = key
            on[channel] = key

        def play(self, key):
            t = self.sounds[key][0].sound_type
            self._play(key, t if t > 0 else 4)

        def duck(self, value, speed, ch):
            self.dips.append(value)
    SoundController.__module__ = "ap_sound_t"
    monkeypatch.setitem(sys.modules, "ap_sound_t", mod)
    return SoundController(), mod


def test_houdini_tells_the_three_kinds_apart(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = lane\ngame_sounds = fx\nmusic_duck = none\n")
    sc, mod = _houdini(monkeypatch)
    r.game.sound = sc
    _hit(r, "lane")
    for k in ("ding", "tada", "hello"):
        sc.play(k)
    r.mode_tick()
    assert [mod.vol.get(i, 128) for i in (4, 3, 1)] == [128, 0, 0] and sc.dips == [1.0, 1.0]
    r.pad_sound(r.a, "sound_shot", "mine")          # our voice takes the voice channel from the silent one
    r.mode_tick()
    assert mod.on[1] == "mine" and mod.vol[1] == 128
    r.pad_stop(r.a, "test")
    r.mode_tick()
    assert mod.vol[3] == 128
    sc.play("hello")
    assert sc.dips[-1] == 0.3


def test_lebowski(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = lane\ngame_sounds = fx\nmusic_duck = 60\n")
    dp, mod = types.ModuleType("dp"), types.ModuleType("dp_sound_t")
    mod.pygame = types.SimpleNamespace(mixer=_mixer())
    mx = mod.pygame.mixer

    class MC(object):
        VOICE_MUSIC_VOLUME, SEQUENCE_MUSIC_VOLUME = 0.4, 0.5
        _voice_tween_volume = 1.0

    class SC(object):
        sounds = {"voice_hi": [_Snd()], "ding": [_Snd()], "voice_us": [_Snd()]}

        def get_voice_volume(self):
            return 0.7
    SC.__module__ = "dp_sound_t"
    MC.instance = MC()
    dp.MusicController = MC
    monkeypatch.setitem(sys.modules, "dp", dp)
    monkeypatch.setitem(sys.modules, "dp_sound_t", mod)
    sc, song = SC(), _Snd()
    r.game.sound = types.SimpleNamespace(_sc=lambda: sc, sounds=sc.sounds, play=lambda k: None)
    mx.ch[0].play(song)                             # its music is a channel like the others: left alone
    mx.ch[2].play(sc.sounds["voice_hi"][0])
    mx.ch[3].play(sc.sounds["ding"][0])
    _hit(r, "lane")
    r.clock[0] += 0.4
    r.mode_tick()
    assert [mx.ch[i].vol for i in (0, 2, 3)] == [1.0, 0, 1.0]
    assert MC.instance.VOICE_MUSIC_VOLUME == 1.0    # its voice lines are silent: nothing to dip for
    r.pad_sound(r.a, "sound_shot", "voice_us")
    for _ in range(9):
        r.mode_tick()
    assert mx.ch[4].vol == 0.7 and MC.instance._voice_tween_volume == pytest.approx(0.6)
    mx.ch[4].snd = None
    r.pad_stop(r.a, "test")
    for _ in range(12):
        r.mode_tick()
    assert MC.instance.__dict__["_voice_tween_volume"] == 1.0 and MC.instance.VOICE_MUSIC_VOLUME == 0.4
    assert mx.ch[2].vol == 1.0


# ------------------------------------------------------------------------------------------------ the balls
class _Coil(object):
    sent = []

    def __init__(self, name):
        self.name, self.default_pulse_time = name, 20

    def pulse(self, ms=None):
        self.sent.append(self.name)

    def enable(self):
        self.sent.append(self.name + "+")

    def disable(self):
        self.sent.append(self.name + "-")


def _coils(r, *names):
    _Coil.sent = []
    r.game.coils = [_Coil(n) for n in names]
    return r.game.coils


def test_the_ball_is_held_and_its_ejects_wait(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = lane\nhold_ball = yes\n")
    scoop, vuk, flip, auto, mag = _coils(r, "scoopEject", "vuk", "flipperLwLMain", "autoLaunch", "magnet")
    _hit(r, "lane")
    for c in (vuk, scoop, auto, flip):
        c.pulse()
    mag.enable()
    mag.disable()
    assert _Coil.sent == ["flipperLwLMain", "magnet-"]
    r.clock[0] += 59
    r.mode_tick()
    assert len(_Coil.sent) == 2
    r.clock[0] += 1
    r.mode_tick()
    assert _Coil.sent[2:] == ["vuk", "scoopEject"]  # in their order; the launch asked for is dropped
    scoop.pulse()
    assert _Coil.sent[-1] == "scoopEject" and "60 seconds are up" in r.text()


def test_a_held_ball_is_no_idle_pause(tmp_path, monkeypatch):
    """No switch can come from a held ball, so the pause would stop the very clock that lets it go."""
    r = _rt(tmp_path, monkeypatch, "start = lane\nhold_ball = yes\n")
    idle = type(r).mode_tick.__globals__["IDLE"]
    monkeypatch.setitem(idle, "on", True)
    monkeypatch.setitem(idle, "row", 1)
    _coils(r, "scoop")
    _hit(r, "lane")
    assert r.mix.hold_m is r.a
    for _ in range(2):
        r.clock[0] += 5
        r.mode_tick()
        assert not idle["paused"]
    r.mix.hold(r.a, False)
    r.clock[0] += 7
    r.mode_tick()
    assert idle["paused"] and "timers paused" in r.text()


@pytest.mark.parametrize("how", ["end", "blocks", "tilt", "ball"])
def test_the_ball_is_let_go(tmp_path, monkeypatch, how):
    r = _rt(tmp_path, monkeypatch, "start = lane\nhold_ball = yes\n")
    (scoop,) = _coils(r, "scoop")
    _hit(r, "lane")
    scoop.pulse()
    if how == "end":
        r.pad_stop(r.a, "test")
    elif how == "blocks":
        r.mix.hold(r.a, False)
    elif how == "tilt":
        r.game.game_tilted = True
    else:
        r.ball_live = False
    r.mode_tick()
    assert _Coil.sent == ["scoop"]


def test_a_ball_in_the_lane_is_launched_again_and_again(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = lane\nmultiball = 2\n")
    _coils(r, "launchLight", "autoLaunch")
    there = [True]
    lane = types.SimpleNamespace(name="shooterLane", number=9, is_active=lambda *a: there[0])
    r.game.switches.append(lane)
    r.game.trough.add_balls = lambda n: n
    _hit(r, "lane")
    r.balls[0] = 2
    at = []
    for _ in range(300):
        r.clock[0] += 0.1
        n = len(_Coil.sent)
        r.mode_tick()
        if len(_Coil.sent) > n:
            at.append(round(r.clock[0] - 1000, 1))
    assert at[:4] == [0.6, 3.1, 5.6, 8.1] and at[4] >= 18.0 and set(_Coil.sent) == {"autoLaunch"}
    there[0] = False
    r.mode_tick()
    n = len(_Coil.sent)
    r.clock[0] += 30
    r.mode_tick()
    assert len(_Coil.sent) == n


def test_by_hand_the_balls_wait_for_the_plunge(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = lane\nmultiball = 2\nauto_launch = no\n")
    got = []
    r.game.trough.add_balls = lambda n: got.append("auto")
    r.game.trough.launch_balls = lambda n, cb, stealth: got.append("hand %d" % n)
    _hit(r, "lane")
    assert got == ["hand 1"] and not r.a["launch"]


def test_the_free_part_of_the_screen(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = lane\n")
    free = r.mix.started.__func__.__globals__["hud_free"]
    box = r.mix.started.__func__.__globals__["hud_box"]
    assert free("0 80 100 20") == (0, 0, 100, 80.0) and free("") is None and free("0 0 100 100") is None
    assert free("0 0 100 15") == (0, 15.0, 100, 85.0)
    assert box((0, 0, 100, 100), free("0 80 100 20")) == (0, 0, 100, 80)
    assert box((10, 85, 20, 10), free("0 80 100 20")) == (0, 0, 100, 80)


def test_the_blocks_words(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = lane\ngame_sounds = fx\n")
    (scoop,) = _coils(r, "scoop")
    _hit(r, "lane")
    h = r.blocks.host
    h.hear(r.a, 1)
    assert r.mix.asked("mx_heard") is None
    h.hear(r.a, 0)
    assert r.mix.asked("mx_heard") == set()
    h.duck(r.a, 40)
    assert r.mix.asked("mx_duck") == 0.4
    h.hold(r.a, 1)
    scoop.pulse()
    assert _Coil.sent == []
    h.coil(r.a, "scoop", 0)                         # the mode's own coil goes through
    assert _Coil.sent == ["scoop"]
    h.hold(r.a, 0)
    assert _Coil.sent == ["scoop", "scoop"]
