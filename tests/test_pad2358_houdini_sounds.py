"""PAD-2358: Houdini's procgame keeps a sound key as a plain list of Sound objects, each with its own volume and no
get_volume() (Rick and Morty's keeps a dict with a "sound_list")."""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_pad2134_proc_godot as base  # noqa: E402


class HoudiniSound(object):
    def __init__(self, path, volume, voice):
        self.path, self.volume, self.sound_type, self.duck = path, volume, 2 if voice else 4, 0.3
        self.heard = volume

    def set_volume(self, v):
        self.heard = v


class SoundController(object):
    def __init__(self):
        self.sounds, self.music, self.played = {}, {}, []

    def register_sound(self, key, sound_file, channel=None, volume=0.4, is_voice=False, duck=1.0):
        self.sounds.setdefault(key, []).append(HoudiniSound(sound_file, volume, is_voice))

    def register_music(self, key, music_file, volume=0.5, streaming_load=True):
        self.music.setdefault(key, []).append({"file": music_file, "volume": volume, "sound_obj": None})

    def play(self, key, loops=0, max_time=0, fade_ms=0, channel=None):
        self.played.append(self.sounds[key][0])

    def play_music(self, key, loops=0, position=0, channel=0, fade_ms=0):
        self.played.append(self.music[key][0])


@pytest.fixture
def houdini(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "_controller", lambda lists=False: type("SoundController", (SoundController,), {}))
    return base._setup(tmp_path, monkeypatch)


def test_a_music_mode_swaps_a_sound_at_the_games_volume(houdini):
    P, snd = houdini.P, houdini.snd
    P.SND["mode"] = 2
    P.SND["loud"][2] = -6
    snd.play("ding")
    ours = snd.played[-1]
    want = 0.5 * 10 ** (-6 / 20.0)
    assert os.path.basename(ours.path) == "s001.wav"
    assert ours.heard == pytest.approx(want) and ours.volume == pytest.approx(want)
    assert snd.sounds["ding"][0].heard == 0.5            # the game's own keeps its level


def test_a_swapped_voice_is_still_a_voice(houdini):
    snd = houdini.snd
    for _ in range(4):
        snd.play("hello")
    ours = [s for s in snd.played if os.path.basename(s.path) == "s004.wav"]
    assert ours and all(s.sound_type == 2 for s in ours)


def test_a_shot_sound_plays(houdini):
    P, snd = houdini.P, houdini.snd
    P.SND["loud"][1] = 0
    P._snd_play_file(types.SimpleNamespace(sound=snd), str(houdini.mode / "sounds" / "s005.wav"), "leftInlane hit")
    assert os.path.basename(snd.played[-1].path) == "s005.wav" and snd.played[-1].heard == 1.0
    assert any("leftInlane hit -> s005.wav" in ln for ln in houdini.lines)
