"""PAD-2134 step 3: music modes and the other sound options on Jersey Jack games (tools/jjp_emu/jjpmodes.c and
padsounds.h), and the Service menu tab's mirror of the MUSIC MODES rows (plugins/jjp/service_menu.py)."""
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinball_decryptor.plugins.jjp import service_menu as SVC    # noqa: E402

JJP = os.path.join(ROOT, "tools", "jjp_emu")
HARNESS = os.path.join(ROOT, "tests", "pad2134_sounds_harness.c")
needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="the harness builds with gcc on Linux")


def _src(name="jjpmodes.c"):
    with open(os.path.join(JJP, name), encoding="utf-8") as f:
        return f.read()


def _define(src, name):
    m = re.search(r'#define %s "((?:[^"\\]|\\.)*)"' % name, src)
    assert m, name
    return m.group(1)


# ---- the rows: the same words on the machine and on the tab, within the machine's room --------------------------
def test_row_help_matches_the_machine_word_for_word():
    src = _src()
    assert _define(src, "PS_MODE_HELP") == SVC.MUSIC_HELP
    assert _define(src, "PS_LOUD_HELP") == SVC.LOUD_HELP
    assert '"musicmode | Music Mode | %s | %s | " PS_MODE_HELP " %s by default."' in src
    assert 'snprintf(label, sizeof label, "Mode %d Loudness", m);' in src
    assert 'cc_stock_row(key, label, "-12-12", "0", help);' in src


def test_row_lengths_fit_the_page():
    cc_help = int(re.search(r"#define CC_HELP_MAX (\d+)", _src()).group(1))
    cc_label = int(re.search(r"#define CC_LABEL_MAX (\d+)", _src()).group(1))
    longest = "x" * 20                                     # mode_sounds caps a mode's name at 20 characters
    assert len("%s %s by default." % (SVC.MUSIC_HELP, longest)) <= cc_help
    for m in range(1, SVC.MUSIC_MODES_MAX + 1):
        assert len("%s 0 by default." % (SVC.LOUD_HELP % m)) <= cc_help
        assert len("Mode %d Loudness" % m) <= cc_label
    assert len("Music Mode") <= cc_label
    assert 1 + SVC.MUSIC_MODES_MAX <= SVC.CC_MAX // 4      # at most nine rows of the page's 48


def test_music_names_as_the_machine_spells_them():
    assert SVC.music_names("") == []
    assert SVC.music_names("modes\t1\tOriginal\n") == []           # one mode: no row
    assert SVC.music_names("modes\t3\tOriginal|Rock, Loud|\n") == ["Original", "Rock  Loud", "Mode 3"]
    assert SVC.music_names("modes\t2\t , |" + "y" * 30 + "\n") == ["Original", "y" * 23]
    assert len(SVC.music_names("modes\t12\t" + "|".join("m%d" % i for i in range(12)) + "\n")) == 8


def _title(tmp_path, monkeypatch, cfg):
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path))
    d = tmp_path / "pad2134_title"
    d.mkdir()
    (d / "title.cfg").write_text("", encoding="utf-8")
    if cfg is not None:
        (d / "sounds.cfg").write_text(cfg, encoding="utf-8")
    return "pad2134_title"


def test_page_lists_the_music_modes_section(tmp_path, monkeypatch):
    label = _title(tmp_path, monkeypatch, "modes\t3\tOriginal|Rock|Calm\nset\t2\tmusic/main.ogg\ts001.ogg\n")
    pg = SVC.page(label)
    sec = [s for s in pg["sections"] if s["heading"] == SVC.MUSIC_HEADING]
    assert len(sec) == 1
    rows = sec[0]["rows"]
    assert [r["key"] for r in rows] == ["musicmode", "mloud1", "mloud2", "mloud3"]
    assert rows[0]["values"] == ["Original", "Rock", "Calm"] and rows[0]["default"] == "Original"
    assert rows[0]["help"] == "Picks the game's sound set. Original by default."
    assert rows[2]["label"] == "Mode 2 Loudness" and rows[2]["values"][0] == "-12" and rows[2]["values"][-1] == "12"
    assert rows[2]["help"] == "Turns music mode 2's sounds up or down, in dB. 0 by default."
    assert all(len(r["help"]) <= pg["help_max"] for r in rows)
    assert pg["rows"] >= 4


def test_page_has_no_music_section_without_modes(tmp_path, monkeypatch):
    label = _title(tmp_path, monkeypatch, "turn\tsfx/hit.wav\ts001.wav\n")
    assert SVC.MUSIC_HEADING not in [s["heading"] for s in SVC.page(label)["sections"]]


def test_the_machine_heads_the_rows_music_modes():
    src = _src()
    assert '!strcmp(r->key, "musicmode") || !strncmp(r->key, "mloud", 5) ? "MUSIC MODES"' in src
    assert SVC.MUSIC_HEADING == "MUSIC MODES"


# ---- the runtime's wiring -------------------------------------------------------------------------------------
def test_runtime_wiring():
    src = _src()
    assert "#define PS_LOG(...) lg(__VA_ARGS__)" in src and '#include "padsounds.h"' in src
    assert src.index("#define PS_LOG(") < src.index('#include "padsounds.h"')
    assert "ps_load(moddir);" in src.split("jjpmodes_init(void)")[1]
    assert "if (!ps_on)  " in src and src.index("if (!ps_on)  ") < src.index("if (!npm && !nst && !lsh && !pr_on && !ac_wanted() && !play_wanted()) { watch_only()")  # PAD-2132
    assert "want |= ps_on;" in src
    assert "ps_game_start();" in src.split("static int hk_game_start(void *a)")[1].split("\n}\n")[0]
    assert "ps_shot(si);" in src.split("static void on_switch(int si)")[1].split("\n}\n")[0]
    assert "ps_frame();" in src.split("void al_flip_display(void)\n{")[1].split("\n}\n")[0]
    assert "ps_rows();" in src.split("static void cc_stock(void)")[1].split("\n}\n")[0]
    assert "sga.get_sample = ps_real_get ? ps_get_sample : NULL;" in src
    assert "else if (sg_ours <= 0) ps_swap(v);" in src
    assert 'lg("sounds: %s -> %s (music mode %d)"' in src
    for fn in ("void *al_load_sample(const char *path)", "void al_destroy_sample(void *smp)",
               "bool al_set_sample(void *i, void *smp)", "bool al_set_sample_instance_gain(void *i, float g)",
               "bool al_set_audio_stream_gain(void *st, float g)",
               "void *al_load_audio_stream(const char *path, size_t bufc, unsigned samples)"):
        assert fn in src, fn
    # our own loads (the music modes' files) are never taken for the game's sounds
    assert "ps_loader = pthread_self(); ps_loading = 1;" in src


def test_header_has_no_game_in_it():
    code = re.sub(r"/\*.*?\*/", "", _src("padsounds.h"), flags=re.S)
    for word in ("sga.", "ses[", "cc_value", "lg(", "al_"):
        assert word not in code, word


# ---- padsounds.h on its own ------------------------------------------------------------------------------------
CFG = "\n".join([
    "modes\t3\tOriginal|Rock|Calm,Quiet",
    "set\t2\tmusic/Main.ogg\ts001.ogg",
    "set\t3\tmusic/main.ogg\ts002.ogg",
    "turn\tsfx/hit.wav\ts003.wav\ts004.wav",
    "mturn\t2\tsfx/boom.wav\ts005.wav\ts006.wav",
    "mrandom\t3\tsfx/boom.wav",
    "mturn\t3\tsfx/boom.wav\ts005.wav\ts006.wav\ts007.wav",
    "random\tsfx/zap.wav",
    "turn\tsfx/zap.wav\ts003.wav\ts004.wav\ts005.wav",
    "set\t2\tsystem/beep.wav\ts001.ogg",
    "set\t2\tmusic/gone.ogg\ts099.ogg",
    "jpool\tsongs\tmusic/song.ogg",
] + ["jsong\tsongs\t%d\ts1%02d.ogg" % (1 + i % 3, i) for i in range(8)] + [
    "shot\tsw_left_ramp\ts003.wav\tMultiball",
    "attract\ts003.wav",
    "attract\ts004.wav",
    "agap\t2",
    "nonsense\tline",
]) + "\n"


@pytest.fixture
def harness(tmp_path):
    exe = str(tmp_path / "h")
    subprocess.run(["gcc", "-O1", "-Wall", "-Wextra", "-Werror", "-o", exe, HARNESS, "-lpthread"], check=True)
    d = tmp_path / "title"
    (d / "sounds").mkdir(parents=True)
    for n in ["s%03d.ogg" % i for i in (1, 2)] + ["s%03d.wav" % i for i in range(3, 8)] + \
             ["s1%02d.ogg" % i for i in range(8)]:
        (d / "sounds" / n).write_bytes(b"x")
    (d / "sounds.cfg").write_text(CFG, encoding="utf-8")

    def run(*cmds):
        r = subprocess.run([exe, str(d)], input="\n".join(cmds) + "\n", capture_output=True, text=True, timeout=60,
                           check=True)
        out = r.stdout.splitlines()
        return out[0], out[1:], r.stderr
    return run


@needs_gcc
def test_cfg_read_and_refusals(harness):
    head, out, err = harness("names")
    assert head.startswith("used ") and " on 1 modes 3" in head
    assert out == ["Original|Rock|Calm Quiet"]
    assert "system/beep.wav is the machine's own sound (system/)" in err
    assert "s099.ogg is missing; that line is left out" in err
    assert "line 26 (nonsense) not used" in err or "(nonsense) not used" in err


@needs_gcc
def test_keys_match_the_path_end_case_ignored(harness):
    _, out, _ = harness("key /jjpe/assets/Music/MAIN.OGG", "key /jjpe/assets/music/main.ogg.bak",
                        "key /jjpe/assets/xmusic/main.ogg", "key /jjpe/system/beep.wav", "key C:\\a\\sfx\\hit.wav")
    assert out == ["music/main.ogg", "-", "-", "-", "sfx/hit.wav"]


@needs_gcc
def test_set_per_mode_and_the_games_own_in_mode_1(harness):
    _, out, _ = harness("pick music/main.ogg 1", "pick music/main.ogg 2", "pick music/main.ogg 2",
                        "pick music/main.ogg 3", "pick music/main.ogg 9")
    assert out == ["-", "s001.ogg", "s001.ogg", "s002.ogg", "-"]


@needs_gcc
def test_turn_starts_with_the_games_own_then_each_file(harness):
    _, out, _ = harness(*["pick sfx/hit.wav 1"] * 6)
    assert out == ["-", "s003.wav", "s004.wav", "-", "s003.wav", "s004.wav"]


@needs_gcc
def test_mode_turn_only_in_its_mode(harness):
    _, out, _ = harness(*(["pick sfx/boom.wav 2"] * 3 + ["pick sfx/boom.wav 1"] * 2))
    assert out == ["-", "s005.wav", "s006.wav", "-", "-"]


@needs_gcc
def test_random_never_the_same_twice_in_a_row(harness):
    _, out, _ = harness(*(["pick sfx/zap.wav 1"] * 200 + ["pick sfx/boom.wav 3"] * 200))
    zap, boom = out[:200], out[200:]
    assert all(a != b for a, b in zip(zap, zap[1:]))
    assert all(a != b for a, b in zip(boom, boom[1:]))
    assert set(zap) == {"-", "s003.wav", "s004.wav", "s005.wav"}
    assert set(boom) == {"-", "s005.wav", "s006.wav", "s007.wav"}


@needs_gcc
def test_jukebox_never_one_of_the_last_five_and_reset_by_a_game(harness):
    _, out, _ = harness(*(["pick music/song.ogg 1"] * 300 + ["start"] + ["pick music/song.ogg 1"]))
    songs = out[:300]
    assert all(s.startswith("s1") for s in songs)
    for i in range(5, len(songs)):
        assert songs[i] not in songs[i - 5:i], i
    counts = {s: songs.count(s) for s in set(songs)}
    assert len(counts) == 8
    assert out[300] == "ok" and out[301].startswith("s1")


@needs_gcc
def test_a_voice_is_known_by_its_samples_data(harness):
    _, out, _ = harness("sample music/main.ogg 7", "of 1007", "of 7", "of 8", "sample sfx/hit.wav 7", "of 1007")
    assert out == ["ok", "music/main.ogg 7", "music/main.ogg 7", "- 0", "ok", "music/main.ogg 7"]


@needs_gcc
def test_attract_sounds_in_turn_agap_apart(harness):
    _, out, _ = harness("attract 10000", "attract 11000", "attract 12000", "attract 14000", "attract 16000")
    assert out == ["s003.wav", "-", "s004.wav", "s003.wav", "s004.wav"]


@needs_gcc
def test_loudness_gain(harness):
    _, out, _ = harness("gain 0", "gain 6", "gain -12", "gain 40")
    assert [float(x) for x in out] == pytest.approx([1.0, 1.9953, 0.2512, 3.9811], abs=1e-4)


@needs_gcc
def test_the_light_shows_are_told_which_file_a_voice_plays(harness):
    """PAD-2639: by voice, with the music mode; the game's own is none, and a full table drops its oldest."""
    _, out, _ = harness("on 1", "plays 1 music/main.ogg 2", "on 1", "plays 2 music/main.ogg 3", "on 2", "on 1",
                        "plays 1 music/main.ogg 1", "on 1", "own 2", "on 2")
    assert [x for x in out if x != "ok"] == ["- 0", "s001.ogg 2", "s002.ogg 3", "s001.ogg 2", "- 0", "- 0"]
    _, out, _ = harness(*["plays %d music/main.ogg 2" % i for i in range(1, 131)], "on 1", "on 2", "on 3", "on 130")
    assert [x for x in out if x != "ok"] == ["- 0", "- 0", "s001.ogg 2", "s001.ogg 2"]


@needs_gcc
def test_sticky_stream_pick_drop_and_stem(harness):
    _, out, _ = harness("sticky sfx/hit.wav 1", "sticky sfx/hit.wav 1", "pick sfx/hit.wav 1",
                        "sample music/main.ogg 7", "drop 7", "of 1007", "stem music/main.ogg")
    assert out[0] == out[1] == "-" and out[2] == "s003.wav"
    assert out[3:] == ["ok", "ok", "- 0", "main"]


@needs_gcc
def test_voices_started_together_take_one_pick(harness):
    """One play on two channels at once (Godfather's coin-up): both voices play the same file; the next play
    takes the next one in turn."""
    _, out, _ = harness("pick sfx/hit.wav 1", "together sfx/hit.wav 1", "together sfx/hit.wav 1")
    assert out[0] == "-"
    assert out[1] == out[2] != "-"
