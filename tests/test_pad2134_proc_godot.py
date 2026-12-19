"""PAD-2134: music modes and sound options in the Spooky P-ROC runtime (padmodes_proc.py) and the Spooky Godot
runtime (pad_modes.gd).  The P-ROC half runs the runtime on a stand-in procgame SoundController; the Godot half runs
the real pad_modes.gd headless on the stub autoloads of test_pad2130_spooky_godot.py."""
import importlib.util
import os
import random
import struct
import sys
import types
import uuid
import wave

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROC = os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")
GD = os.path.join(ROOT, "tools", "spooky_emu", "modes", "godot", "pad_modes.gd")
GODOT_TEST = os.path.join(ROOT, "tests", "test_pad2130_spooky_godot.py")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ------------------------------------------------------------------ P-ROC
class _Vol(object):
    def __init__(self, v):
        self.v = v

    def set_volume(self, v):
        self.v = v

    def get_volume(self):
        return self.v


def _controller(lists=False):
    """A fresh stand-in procgame.sound.SoundController class (the runtime patches the class).  *lists*: each music
    key holds a list of tracks, as Rick and Morty's procgame keeps them (others keep one dict)."""
    class SoundController(object):
        def __init__(self):
            self.sounds, self.music, self.played = {}, {}, []

        def register_sound(self, key, sound_file, channel=None, volume=0.5, is_voice=False):
            if os.path.isfile(sound_file) or sound_file.startswith("/game/"):
                self.sounds[key] = {"sound_list": [_Vol(volume)], "is_voice": is_voice, "file": sound_file}

        def register_music(self, key, music_file, volume=0.5, streaming_load=True):
            t = {"file": music_file, "volume": volume, "sound_obj": None if streaming_load else _Vol(volume)}
            self.music[key] = [t] if lists else t

        def play(self, key, loops=0, max_time=0, fade_ms=0, channel=None):
            if self.sounds.get(key, {}).get("is_voice"):
                return self.play_voice(key)
            self.played.append(self.sounds[key]["file"])

        def play_voice(self, key, action=0, tag=None):
            self.played.append(self.sounds[key]["file"])

        def play_music(self, key, loops=0, start_time=0, channel=None):
            e = self.music[key]
            self.played.append((e[0] if lists else e)["file"])
    return SoundController


CFG = "\n".join([
    "modes\t3\tGame's own|Spooky|Retro",
    "set\t2\tsound/fx/ding.wav\ts001.wav",
    "mturn\t3\tsound/fx/ding.wav\ts002.wav\ts003.wav",
    "turn\tVOICE/Hello.wav\ts004.wav",
    "jpool\tsongs\tmusic/theme.ogg",
    "jsong\tsongs\t3\ts010.ogg", "jsong\tsongs\t2\ts011.ogg", "jsong\tsongs\t1\ts012.ogg",
    "jsong\tsongs\t3\ts013.ogg", "jsong\tsongs\t2\ts014.ogg", "jsong\tsongs\t1\ts015.ogg",
    "jsong\tsongs\t3\ts016.ogg",
    "shot\tspinner\ts005.wav",
    "shot\tramp\ts006.wav\tGhost",
    "attract\ts007.wav",
    "attract\ts008.wav",
    "agap\t5",
    "set\t2\tsound/fx/gone.wav\tnot_there.wav",
    "",
])


@pytest.fixture
def proc(tmp_path, monkeypatch):
    return _setup(tmp_path, monkeypatch)


def _setup(tmp_path, monkeypatch, lists=False):
    P = _load("pad2134_proc", PROC)
    lines = []
    monkeypatch.setattr(P, "log", lambda s, *a: lines.append(s % a if a else s), raising=False)
    mode = tmp_path / "modes"
    (mode / "sounds").mkdir(parents=True)
    for n in [1, 2, 3, 4, 5, 6, 7, 8] + list(range(10, 17)):
        (mode / "sounds" / ("s%03d.%s" % (n, "ogg" if n >= 10 else "wav"))).write_bytes(b"x")
    (mode / "sounds.cfg").write_text(CFG)
    cls = _controller(lists)
    pg = types.ModuleType("procgame")
    pg.sound = types.SimpleNamespace(SoundController=cls)
    monkeypatch.setitem(sys.modules, "procgame", pg)
    monkeypatch.setitem(sys.modules, "procgame.sound", pg.sound)
    monkeypatch.setitem(P.LEVELS, "path", str(tmp_path / "pad_settings.cfg"))
    P.SND["rand"] = random.Random(7)
    P.hook_sounds(str(mode))
    snd = cls()
    snd.register_sound("ding", "/game/sound/fx/ding.wav", volume=0.5)
    snd.register_sound("hello", "/game/voice/hello.wav", volume=0.8, is_voice=True)
    snd.register_sound("other", "/game/sound/fx/other.wav")
    snd.register_music("theme", "/game/music/theme.ogg", volume=0.6)
    return types.SimpleNamespace(P=P, snd=snd, lines=lines, mode=mode)


def _name(p):
    return os.path.basename(p)


def test_proc_reads_the_cfg_and_leaves_a_missing_file_out(proc):
    P = proc.P
    assert P.SND["cfg"]["names"] == ["Game's own", "Spooky", "Retro"]
    assert any("not_there.wav is missing; left out" in ln for ln in proc.lines)
    assert sorted(P.SND["keys"]) == ["ding", "hello", "theme"]      # "other" has no line: never touched
    assert P.parse_sounds("modes\t9\t" + "|".join("m%d" % i for i in range(9)))["names"] == \
        ["m%d" % i for i in range(8)]                                 # 8 music modes at most
    assert P.sound_matches("VOICE/Hello.wav", "/game/voice/hello.wav")
    assert not P.sound_matches("ello.wav", "/game/voice/hello.wav")    # by whole path parts


def test_proc_music_mode_2_swaps_and_the_row_changes_it(proc):
    P, snd = proc.P, proc.snd
    snd.play("ding")
    assert _name(snd.played[-1]) == "ding.wav"                       # mode 1: the game's own
    P.SND["mode"] = 2
    P.SND["loud"][2] = 6
    snd.play("ding")
    assert _name(snd.played[-1]) == "s001.wav"
    assert "sounds: ding -> s001.wav (music mode 2, the mode's sound)" in proc.lines
    alt = "ding\0pad2134_s001.wav"
    assert abs(snd.sounds[alt]["sound_list"][0].get_volume() - min(1.0, 0.5 * 10 ** (6 / 20.0))) < 1e-9
    assert snd.sounds["ding"]["sound_list"][0].get_volume() == 0.5   # the game's own keeps its level
    # mode 3: the mode's own turn list, the game's own first (mode 3 has no set line)
    P.SND["mode"] = 3
    got = []
    for _ in range(4):
        snd.play("ding")
        got.append(_name(snd.played[-1]))
    assert got == ["ding.wav", "s002.wav", "s003.wav", "ding.wav"]
    snd.play("other")
    assert _name(snd.played[-1]) == "other.wav"


def test_proc_turn_plays_once_a_play_and_random_never_twice(proc):
    P, snd = proc.P, proc.snd
    got = []
    for _ in range(4):
        snd.play("hello")                     # play() hands the voice to play_voice(): one pick, not two
        got.append(_name(snd.played[-1]))
    assert got == ["hello.wav", "s004.wav", "hello.wav", "s004.wav"]
    assert len(snd.played) == 4
    t = P.SoundTurn(4, True, random.Random(3))
    seq = [t.pick() for _ in range(200)]
    assert all(a != b for a, b in zip(seq, seq[1:])) and set(seq) == {0, 1, 2, 3}


def test_proc_jukebox_draws_by_weight_and_never_one_of_the_last_five(proc):
    snd = proc.snd
    for _ in range(300):
        snd.play_music("theme")
    names = [_name(p) for p in snd.played]
    assert "theme.ogg" not in names                                   # a marked key is always a song
    for i in range(len(names)):
        assert names[i] not in names[max(0, i - 5):i]
    assert sum(n in ("s010.ogg", "s013.ogg", "s016.ogg") for n in names) > \
        sum(n in ("s012.ogg", "s015.ogg") for n in names)            # Common beats Rare
    assert "(music mode 1, jukebox song)" in proc.lines[-1]
    P = proc.P
    assert P.draw_song([(1, "a")], [0, 0], random.Random(1)) == 0     # one song: it plays again


def test_proc_music_kept_as_a_list_of_tracks(tmp_path, monkeypatch):
    """Rick and Morty's procgame keeps each music key as a list of tracks: the swap reads and sets their volume."""
    t = _setup(tmp_path, monkeypatch, lists=True)
    P, snd = t.P, t.snd
    assert P.SND["keys"]["theme"][2] == 0.6                          # the game's own volume, read off the list
    P.SND["loud"][1] = 6
    snd.play_music("theme")
    got = _name(snd.played[-1])
    assert got.startswith("s01") and got.endswith(".ogg")             # a jukebox song, not the game's own
    alt = [k for k in snd.music if "\0pad2134_" in k]
    assert alt and all(isinstance(snd.music[k], list) for k in alt)
    assert abs(snd.music[alt[0]][0]["volume"] - min(1.0, 0.6 * 10 ** (6 / 20.0))) < 1e-9
    assert not any("Traceback" in ln for ln in t.lines)


def test_proc_rows_save_and_load(proc):
    P = proc.P
    rows = P.sound_rows()
    assert [r[0] for r in rows] == ["Music Mode", "Mode 1 Loudness", "Mode 2 Loudness", "Mode 3 Loudness"]
    assert rows[0][1] == ["Game's own", "Spooky", "Retro"] and rows[0][2] == 0
    assert rows[1][1][0] == "-12 dB" and rows[1][1][12] == "0 dB" and rows[1][1][-1] == "+12 dB" and rows[1][2] == 12
    rows[0][3](1)
    rows[3][3](12 - 4)
    assert P.SND["mode"] == 2 and P.SND["loud"][3] == -4
    assert P.sound_rows() == P.page_rows()[-4:] or [r[0] for r in P.page_rows()][-4:] == [r[0] for r in rows]
    P.save_levels()
    text = open(P.LEVELS["path"]).read()
    assert "musicmode = 2\nmloud1 = 0\nmloud2 = 0\nmloud3 = -4\n" in text
    P.SND["mode"], P.SND["loud"] = 1, [0] * 9
    P.load_sound_rows()
    assert P.SND["mode"] == 2 and P.SND["loud"][3] == -4
    assert "sounds: music mode 2 (Spooky), loudness +0 +0 -4 (%s)" % P.LEVELS["path"] in proc.lines


def test_proc_shot_and_attract_sounds(proc, monkeypatch):
    P = proc.P

    class Sw(object):
        def __init__(self, name):
            self.name = name

    class Base(object):
        System = 1

        def __init__(self, game, priority, mode_type):
            self.game, self.handlers = game, {}

        def add_switch_handler(self, name, event_type, delay, handler):
            self.handlers[name] = handler

    class Queue(list):
        def add(self, m):
            self.append(m)

    class Ghost(object):
        pass

    game = types.SimpleNamespace(switches=[Sw("spinner"), Sw("Ramp"), Sw("flipperLwL"), Sw("flipperLwR")],
                                 modes=Queue(), ball=0, current_player=lambda: None, sound=proc.snd)
    m = P._sounds_class(Base)(game)
    assert m in game.modes and sorted(m.handlers) == ["Ramp", "flipperLwL", "flipperLwR", "spinner"]
    assert m.handlers["spinner"](Sw("spinner")) is None               # never swallows the game's own handling
    assert _name(proc.snd.played[-1]) == "s005.wav"
    n = len(proc.snd.played)
    m.handlers["Ramp"](Sw("Ramp"))
    assert len(proc.snd.played) == n                                  # only in the game's Ghost mode
    game.modes.append(Ghost())
    m.handlers["Ramp"](Sw("Ramp"))
    assert _name(proc.snd.played[-1]) == "s006.wav"
    assert "sounds: Ramp hit in Ghost -> s006.wav (music mode 1)" in proc.lines
    t = [1000.0]
    monkeypatch.setattr(P.time, "time", lambda: t[0])
    n = len(proc.snd.played)
    m.handlers["flipperLwL"](Sw("flipperLwL"))
    m.handlers["flipperLwR"](Sw("flipperLwR"))                       # inside agap: no second sound
    t[0] += 5
    m.handlers["flipperLwR"](Sw("flipperLwR"))
    assert [_name(p) for p in proc.snd.played[n:]] == ["s007.wav", "s008.wav"]
    game.ball, game.current_player = 1, lambda: object()             # in a game: the flippers play nothing
    t[0] += 10
    m.handlers["flipperLwL"](Sw("flipperLwL"))
    assert len(proc.snd.played) == n + 2


def test_proc_no_cfg_leaves_the_game_alone(tmp_path, monkeypatch):
    P = _load("pad2134_proc_none", PROC)
    monkeypatch.setattr(P, "log", lambda *a: None, raising=False)
    cls = _controller()
    pg = types.ModuleType("procgame")
    pg.sound = types.SimpleNamespace(SoundController=cls)
    monkeypatch.setitem(sys.modules, "procgame", pg)
    monkeypatch.setitem(sys.modules, "procgame.sound", pg.sound)
    before = dict(cls.__dict__)
    P.hook_sounds(str(tmp_path))
    assert dict(cls.__dict__) == before and not P.snd_rows_on() and P.sound_rows() == []
    assert P.sound_settings_text() == ""


# ------------------------------------------------------------------ Godot
def test_godot_source_wires_the_sounds_in():
    src = open(GD, encoding="utf-8").read()
    for needle in ["_snd_join()", "elif snd_rows_on():", "return rows + snd_rows()", "snd_put(row, i)",
                   "text += snd_settings_text()", "snd_tick()"]:
        assert needle in src, needle
    # Godot 4.1 (Looney Tunes) has no Ogg loader for a file: called by name, never named outright
    assert "AudioStreamOggVorbis.load_from_file" not in src and '"AudioStreamOggVorbis", "load_from_file"' in src
    assert 'plog("sounds: %s -> %s (music mode %d, %s)"' in src


def _wav(path, seconds=2.0, rate=22050):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", 4000 if (i // 50) % 2 else -4000) for i in range(int(rate * seconds))))


AUDIO = """
    extends Node
    var active_voice_key = null
    var music_player = null
    var voice_player = null
    var sfx := {}
    var voice_lines := {}
    var own_ding = null
    var own_hello = null
    func _wav(p):
        var s := AudioStreamWAV.new()
        s.format = AudioStreamWAV.FORMAT_16_BITS
        s.mix_rate = 22050
        var d := PackedByteArray()
        d.resize(88200)
        s.data = d
        s.take_over_path(p)
        return s
    func _init():
        own_ding = _wav("res://assets/sounds/sfx/ding.wav")
        own_hello = _wav("res://assets/sounds/voice/hello.wav")
        sfx["ding"] = own_ding
        sfx["plain"] = _wav("res://assets/sounds/sfx/plain.wav")
        voice_player = AudioStreamPlayer.new()
        music_player = AudioStreamPlayer.new()
    func _ready():
        add_child(voice_player)
        add_child(music_player)
    func play_sfx(_n):
        pass
    func play_voice(_n, _how):
        pass
"""

DRIVER = """
    extends Node
    var P = null
    func press(n):
        Warden.sw_active.emit(n)
    func release(n):
        Warden.sw_inactive.emit(n)
    func tap(n):
        press(n)
        release(n)
    func _ready():
        P = get_node("/root/PadModes")
        var run: String = OS.get_cmdline_user_args()[0]
        print("STORY start ding ours %s" % (Audio.sfx["ding"] != Audio.own_ding))
        if run == "first":
            press(86)
            press(80)
            P.page_tick()
            P.page_held_at -= 6.0
            P.page_tick()
            release(80)
            release(86)
            tap(80)                    # Music Mode: Game's own -> Spooky
            print("STORY after row ding ours %s, plain own %s" % [Audio.sfx["ding"] != Audio.own_ding,
                Audio.sfx["plain"].resource_path.ends_with("plain.wav")])
            press(86)
            press(80)
            release(80)
            release(86)
            print("STORY saved %s" % FileAccess.get_file_as_string("user://pad_settings.cfg").replace("\\n", "|"))
            P.page_last -= 21.0
            P.page_tick()
        Audio.voice_player.stream = Audio.own_hello
        Audio.voice_player.play()
        for i in 4:
            await get_tree().process_frame
        print("STORY voice ours %s" % (Audio.voice_player.stream != Audio.own_hello))
        tap(18)
        P.snd_att_t -= 10.0           # the page hold played one already: the gap has passed
        tap(86)
        tap(86)
        if run != "first" and "pad2134_t_" in OS.get_user_data_dir():
            OS.execute("rm", ["-rf", OS.get_user_data_dir()])
        print("STORY END")
        get_tree().quit()
"""

GCFG = "\n".join([
    "modes\t2\tGame's own|Spooky",
    "set\t2\tsfx/ding.wav\ts001.wav",
    "set\t2\tvoice/hello.wav\ts002.wav",
    "shot\tspinner\ts003.wav",
    "attract\ts001.wav",
    "agap\t5",
    "",
])


@pytest.fixture(scope="module")
def g2130():
    return _load("pad2134_g2130", GODOT_TEST)


@pytest.fixture(scope="module")
def godot(g2130):
    g = g2130._godot()
    if g is None:
        pytest.skip("no Godot 4 here (Linux: PAD_GODOT or godot on PATH; Windows: /opt/Godot_v4* in WSL Ubuntu)")
    return g


def test_godot_music_mode_2_swaps_and_the_row_changes_it(godot, g2130, tmp_path, monkeypatch):
    user_dir = "pad2134_t_%s" % uuid.uuid4().hex[:10]
    root = str(tmp_path / "proj")
    monkeypatch.setitem(g2130.STUBS, "audio.gd", AUDIO)
    monkeypatch.setattr(g2130, "DRIVER", DRIVER)
    monkeypatch.setattr(g2130, "MODES", {})
    monkeypatch.setattr(g2130, "TITLE", "")
    g2130._project(root, user_dir)
    d = os.path.join(root, "pad", "modes")
    os.remove(os.path.join(d, "title.cfg"))
    os.makedirs(os.path.join(d, "sounds"))
    for n in (1, 2, 3):
        _wav(os.path.join(d, "sounds", "s%03d.wav" % n))
    with open(os.path.join(d, "sounds.cfg"), "w", encoding="utf-8", newline="\n") as f:
        f.write(GCFG)

    first = "\n".join(g2130._story(godot, root, "first"))
    assert "sounds: 2 music mode(s) (Game's own / Spooky), 2 sound(s) changed by a mode" in first
    assert "sounds: music mode 1 (Game's own), loudness +0 +0 (nothing saved)" in first
    assert "sounds: 1 of the game's effects have music modes or sound options" in first
    assert "STORY start ding ours false" in first
    assert "settings page: Music Mode = Spooky" in first
    assert "sounds: ding -> s001.wav (music mode 2, the mode's sound)" in first
    assert "STORY after row ding ours true, plain own true" in first
    assert "musicmode = 2|mloud1 = 0|mloud2 = 0|" in first
    assert "music mode 2 (Spooky)" in first.split("settings page: CLOSED", 1)[1].split("\n", 1)[0]
    assert "sounds: hello.wav -> s002.wav (music mode 2, the mode's sound)" in first
    assert "STORY voice ours true" in first
    assert "sounds: spinner hit -> s003.wav (music mode 2)" in first
    assert "flipper_button_ll in attract -> s001.wav (music mode 1)" in first      # the hold that opens the page
    assert first.count("in attract -> s001.wav (music mode 2)") == 1                 # agap 5 s: one of two

    again = "\n".join(g2130._story(godot, root, "again"))
    assert "sounds: music mode 2 (Spooky), loudness +0 +0 (" in again
    assert "STORY start ding ours true" in again and "STORY voice ours true" in again
