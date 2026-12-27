"""PAD-2134: music modes and the other sound options on Spooky's Unity titles (tools/spooky_emu/modes/unity
PadSounds.cs, hooked into PadModes.cs, and the prebuilt PadModes.dll of every title): sounds.cfg read as
plugins/mode_sounds.py writes it, a Music Mode row and a Loudness row per music mode on the settings page (kept in
pad_settings.cfg), the game's clips swapped on their own source by the key's file name, turns, random, shots,
attract flipper sounds and the jukebox."""
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
UNITY = os.path.join(ROOT, "tools", "spooky_emu", "modes", "unity")
TITLES = ["scooby_doo", "beetlejuice", "halloween_78", "ultraman", "texas_chainsaw", "evil_dead"]

from pinball_decryptor.plugins import mode_sounds as MS       # noqa: E402


def _src(name):
    with open(os.path.join(UNITY, name), encoding="utf-8") as f:
        return f.read().replace("\r\n", "\n")


def test_the_build_compiles_padsounds_into_every_dll():
    assert '"$HERE/PadSounds.cs"' in _src("build.sh")


def test_padsounds_reads_every_line_mode_sounds_writes():
    """The runtime's line names are the parser's: a line the app writes is never one the machine skips."""
    with open(MS.__file__, encoding="utf-8") as f:
        py = f.read()
    body = py[py.index("def parse(text):"):py.index("def matches(")]
    want = set(re.findall(r'k == "(\w+)"', body))
    got = set(re.findall(r'case "(\w+)":', _src("PadSounds.cs")))
    assert want == got == {"modes", "set", "turn", "random", "mturn", "mrandom", "shot", "attract", "agap", "jpool",
                           "jsong"}
    s = _src("PadSounds.cs")
    assert 'CfgName = "sounds.cfg", Dir = "sounds"' in s and (MS.CFG_NAME, MS.DIR_NAME) == ("sounds.cfg", "sounds")
    assert "line.Split('\\t')" in s and 'StartsWith("#")' in s


def test_the_game_clip_is_matched_by_the_keys_file_name():
    s = _src("PadSounds.cs")
    assert "static string Stem(string key)" in s and "ToLowerInvariant()" in s
    assert "byStem.TryGetValue(name.ToLowerInvariant(), out key)" in s


def test_the_settings_page_gets_music_mode_and_loudness_rows():
    s, m = _src("PadSounds.cs"), _src("PadModes.cs")
    assert 'Label = "Music Mode"' in s and 'Label = "Mode " + m + " Loudness"' in s
    assert "LoudMin = -12, LoudMax = 12" in s and "public static bool Rowed { get { return names.Count >= 2; } }" in s
    # kept with the page's other rows, and the page opens for them alone
    assert '"music_mode = "' in s and '"mode" + m + "_loudness = "' in s
    assert "PadSounds.Read(modeDir);" in m and "if (!(HcOn || DfOn || CoOn || CpOn || IpOn || PrOn || PadQuiet.On || PadCaptions.On || PadSounds.Rowed || PadThemes.Rowed || PadAccess.Any)) return;" in m  # PAD-2488, PAD-2131, PAD-2164, PAD-2132, PAD-2138 rows
    assert "PadSounds.Saved(got);" in m and "PadSounds.SaveLines(sb);" in m and "PadSounds.AddRows(rows);" in m
    assert "PadLevels.CoOn || PadLevels.SvOn || PadLevels.PrOn || PadQuiet.On || PadCaptions.On || PadSounds.Rowed || PadThemes.Rowed || PadAccess.Any || ModeSetting.All.Count > 0) {" in m  # PAD-2488, PAD-2132, PAD-2138, PAD-2367
    # the page shows the label in capitals, the value under it; the value fits a line
    for label in ("Music Mode", "Mode 8 Loudness"):
        assert len(label.upper()) <= 63


def test_the_runtime_ticks_watches_and_hears_shots():
    m = _src("PadModes.cs")
    assert "PadSounds.Ready(this)" in m and "PadSounds.Tick()" in m and "PadSounds.Shot(sw)" in m
    assert m.index("if (!Playing()) return;\n        if (MenuAte(sw)) return;             // PAD-2369\n        try { PadSounds.Shot(sw); }") > 0
    s = _src("PadSounds.cs")
    # the voice and music channels and every other source of the game, listed again every 2 s
    assert "Glue.VoiceChannel()" in s and "Glue.MusicSources()" in s and "FindObjectsOfType<AudioSource>()" in s
    assert "Rescan = 2f" in s
    # our file on the game's own source, its loop kept; ours are never swapped again
    assert "src.clip = got; src.loop = loop; src.Play();" in s and "ours.Contains(c)" in s
    assert 'Loader.Log("sounds: " + key + " -> " + file + " (music mode " + Mode + ")"' in s


def test_pick_order_turns_random_and_the_jukebox():
    s = _src("PadSounds.cs")
    p = s[s.index("static string Pick("):s.index("static string Turn(")]
    assert p.index("mturns.TryGetValue") < p.index("Mode >= 2 && sets.TryGetValue") < p.index("songKeys.Contains") \
        < p.index("turns.TryGetValue(key")
    # never the same twice in a row at random; the game's own is the first in turn
    assert "if (n > 1 && was >= 0 && i >= was) i++;" in s and "var all = new List<string> { first };" in s
    # the jukebox: by weight, none of the last five
    assert "Recent = 5" in s and "!recent.Contains(x.File)" in s and "pool.Sum(x => x.Weight)" in s


def test_shots_by_the_games_switch_name_and_mode():
    s = _src("PadSounds.cs")
    assert "s.Num = PadRuntime.FindSwitch(s.Switch);" in s
    assert "Glue.RunningModes().Select(Norm)" in s and "running.Contains(Norm(s.Mode))" in s


def test_attract_flipper_sounds_wait_agap():
    s = _src("PadSounds.cs")
    assert 'PadPage.Flipper("left")' in s and 'PadPage.Flipper("right")' in s
    assert "if (now - attractAt < agap) return;" in s
    assert "!PadRuntime.Attract || PadPage.IsOpen || PadVideo.Any()" in s


def test_files_read_mp3_too():
    m = _src("PadModes.cs")
    assert 'ext == ".mp3" ? AudioType.MPEG' in m


@pytest.mark.parametrize("title", TITLES)
def test_every_prebuilt_dll_carries_the_sounds(title):
    with open(os.path.join(UNITY, "prebuilt", title, "PadModes.dll"), "rb") as f:
        data = f.read()
    assert data[:2] == b"MZ" and b"PadSounds" in data
    flat = data.replace(b"\x00", b"")
    for s in (b"Music Mode", b" Loudness", b"music_mode = ", b"_loudness = ", b"sounds.cfg", b"sounds: ",
              b" (music mode ", b"trace_sounds"):
        assert s in flat, (title, s)
