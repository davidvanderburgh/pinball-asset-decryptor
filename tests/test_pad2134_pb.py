"""PAD-2134: music modes and sounds on Pinball Brothers (tools/padvm/pbsounds.h, the settings page's rows in
pbmodes.h, and the port lookups mkpbmodes adds to padmodes.cfg)."""
import importlib.util
import json
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PADVM = os.path.join(ROOT, "tools", "padvm")


def _src(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


@pytest.fixture(scope="module")
def mk():
    spec = importlib.util.spec_from_file_location("pad2134_mkpbmodes", os.path.join(ROOT, "tools", "pb_modes",
                                                                                   "mkpbmodes.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def queen():
    with open(os.path.join(ROOT, "tools", "pb_modes", "ports", "queen-2.1G.json"), encoding="utf-8") as f:
        return json.load(f)


def test_the_runtime_is_built_in():
    assert '"pbsounds.h"' in _src("tools", "padvm", "build.py")
    h = _src("tools", "padvm", "pbmodes.h")
    assert '#include "pbsounds.h"' in h and "0x504d4437u" in h                  # PMD7: the page's rows grew
    assert "pbs_edge(sw, on);" in h and "pbs_tick(g);" in h and 'strcmp(k, "sndshot")' in h
    assert "pbs_mus_loaded(m, file);" in _src("tools", "padvm", "pb_lights.h")
    assert "pbs_mus_play(m)" in _src("tools", "padvm", "pb_lights.h")


def test_the_swaps_hook_the_mixer_and_say_each_one():
    s = _src("tools", "padvm", "pbsounds.h")
    for hook in ("SDL_RWFromFile", "Mix_LoadWAV_RW", "Mix_PlayChannelTimed", "Mix_Volume", "Mix_VolumeMusic"):
        assert re.search(r"^HOOK \w+ \*?%s\(" % hook, s, re.M), hook
    assert 'say("sounds: %s -> %s (music mode %d)"' in s
    assert "role != 1" in s or "role == 1" in s                                   # pinprog has the mixer
    assert "PS_RECENT 5" in s or "recent[5]" in s                                 # the jukebox skips its last five


def test_the_rows_fit_the_menu_box():
    h = _src("tools", "padvm", "pbmodes.h")
    assert "char title[36], item[12][32]" in h
    for t in ("MUSIC MODE  (%d of %d)" % (13, 13), "MODE %d LOUDNESS  (%d of %d)" % (8, 13, 13)):
        assert len(t) < 36, t
    assert '"MUSIC MODE  (%d of %d)"' in h and '"MODE %d LOUDNESS  (%d of %d)"' in h
    assert "pl_clamp(atoi(v), -12, 12)" in h and '"%+d dB"' in h
    assert "#define PS_MODES 8" in _src("tools", "padvm", "pbsounds.h")           # 8 names fit the 12 items


def test_the_page_saves_and_reads_the_rows():
    h = _src("tools", "padvm", "pbmodes.h")
    assert 'fprintf(f, "music_mode = %d\\n"' in h and 'fprintf(f, "mloud%d = %d\\n"' in h
    assert '"music_mode"' in h and '"mloud%d"' in h
    assert "+ ps_rows()" in h


def _mode_dir(tmp_path, text):
    (tmp_path / "sounds").mkdir()
    (tmp_path / "sounds" / "s001.ogg").write_bytes(b"OggS")
    (tmp_path / "sounds.cfg").write_text(text, encoding="utf-8")
    return str(tmp_path)


def test_shots_get_the_ports_switch_and_game_mode(mk, queen, tmp_path):
    d = _mode_dir(tmp_path, "modes\t2\tStock|Loud\n"
                            "shot\tleft ramp made\ts001.ogg\n"
                            "shot\tcaptive_ball\ts001.ogg\tcombo\n"
                            "shot\tleft ramp made\ts001.ogg\tnot a mode here\n"
                            "shot\tno such switch\ts001.ogg\n")
    ids = queen["switch_ids"]
    out = mk.sound_lines(d, queen)
    assert out[0] == "pbuttons %d %d" % (ids["left_button"], ids["right_button"])
    assert out[1:] == ["sndshot %d - 0 s001.ogg" % ids["left_ramp_made"],
                       "sndshot %d t %s s001.ogg combo" % (ids["captive_ball"], queen["game_mode_addr"]["combo"][1])]


def test_no_sounds_cfg_adds_nothing(mk, queen, tmp_path):
    assert mk.sound_lines(str(tmp_path), queen) == []
    d = _mode_dir(tmp_path, "set\t1\tAudio_Master_Files/Service_Up.ogg\ts001.ogg\n")
    assert mk.sound_lines(d, queen) == []                    # one music mode: no rows, so no buttons
