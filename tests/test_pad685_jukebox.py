"""PAD-685 (an owner rebuilding The Beatles: "a weighted song selection", 60 and more songs, any of them in any
song mode, never the same twice in a game, each with its own intro video): THE JUKEBOX.

The project lists its songs (``jukebox`` ``{"songs": [{"audio", "video", "weight"}]}``); a Write puts each
song's audio in the sound bank whole as a record of its own (the sounds in turn's road under a pseudo mode
of its own), each song's video in the video bank as ``PadJukebox<k>`` (the random clips' road), and
``jmode`` / ``jsong`` lines in sounds.cfg; pad_mode_runtime.c "the jukebox" draws a song at each song
mode's start and hands it every record and intro clip of that mode."""

import os
import re
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.plugins.stern import clip_variants as CV
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import jukebox as JB
from pinball_decryptor.plugins.stern import sound_modes as SMo

HERE = os.path.dirname(os.path.abspath(__file__))
SDK = os.path.join(HERE, "..", "tools", "spike2_emu", "modes", "sdk")
RUNTIME = os.path.join(SDK, "pad_mode_runtime.c")
PORT = os.path.join(SDK, "ports", "beatles-1.29.port")


class _Prof:
    game_dir, version, label = "beatles", "1.29", "The Beatles 1.29"

    def lcd(self, which):
        return "assets/lcd/auto_loaded/60ed7e5036b8ce09d35a3e101ea6fc1380b37d97"


class _Other:
    game_dir, version, label = "godzilla_le", "1.16", "Godzilla Premium/LE 1.16"


# ---- the project's record ------------------------------------------------------------------------
def test_the_record_keeps_each_song_s_audio_video_and_weight():
    box = JB.clean({"songs": [{"audio": "a.wav", "video": "a.mov", "weight": 3},
                              {"audio": "b.wav", "weight": 9}, {"audio": "c.wav", "weight": "x"},
                              {"video": "no audio.mov"}, {"audio": "  "}, "junk"]})
    assert [(s.audio, s.video, s.weight) for s in box.songs] == [
        ("a.wav", "a.mov", 3), ("b.wav", "", 3), ("c.wav", "", JB.DEFAULT_WEIGHT)]
    again = JB.clean(JB.to_json(box))
    assert [(s.audio, s.video, s.weight) for s in again.songs] == [
        ("a.wav", "a.mov", 3), ("b.wav", "", 3), ("c.wav", "", 2)]
    assert JB.to_json(JB.Jukebox()) is None
    assert len(JB.clean({"songs": [{"audio": "%d.wav" % i} for i in range(300)]}).songs) == JB.MAX_SONGS == 256    # PAD-1018: 128 -> 256


def test_the_record_lives_in_the_project_s_sidecar(tmp_path):
    JB.save(str(tmp_path), JB.Jukebox(songs=[JB.Song("a.wav", "a.mov", 1)]))
    assert [(s.audio, s.video, s.weight) for s in JB.load(str(tmp_path)).songs] == [("a.wav", "a.mov", 1)]
    JB.save(str(tmp_path), JB.Jukebox())
    assert not JB.load(str(tmp_path)).any


# ---- which titles ---------------------------------------------------------------------------------
def test_the_beatles_has_five_song_modes_and_nothing_else_has_a_jukebox():
    modes = JB.pool_modes(_Prof(), JB.DEFAULT_POOL)       # PAD-1007: the song modes' pool
    assert [m.name for m in modes] == ["All My Loving", "Drive My Car", "I Should Have Known Better",
                                       "Ticket to Ride", "It Won't Be Long"]
    assert [m.records for m in modes] == [(419, 848), (200, 417), (753, 669), (722, 431), (42, 667)]
    assert JB.title_refusal(_Prof()) == ""
    assert "not offered" in JB.title_refusal(_Other())
    assert JB.title_refusal(None) == JB.NO_TITLE


def test_each_song_mode_s_start_is_a_site_of_the_beatles_port():
    with open(PORT, encoding="utf-8") as f:
        port = f.read()
    for m in JB.pool_modes(_Prof(), JB.DEFAULT_POOL):
        assert re.search(r"^site %s\s" % m.site, port, re.M), m.site
        assert len(m.intros) == len(m.clips) == 2 and len(m.records) == 2
    assert re.search(r"^site surface_set_video\s", port, re.M)
    assert re.search(r"^site sound_lookup\s", port, re.M)


def test_the_songs_are_made_like_the_longest_song_mode_record(tmp_path):
    (tmp_path / "audio").mkdir()
    for idx, size in ((848, 10), (667, 30), (669, 20), (5, 99)):
        (tmp_path / "audio" / ("idx%04d.wav" % idx)).write_bytes(b"x" * size)
    assert JB.host_slot(str(tmp_path), _Prof()) == "audio/idx0667.wav"
    assert JB.slot_rel(str(tmp_path), 848) == "audio/idx0848.wav"
    assert JB.slot_rel(str(tmp_path), 1) == ""


# ---- the build's files ------------------------------------------------------------------------------
def test_a_jukebox_song_is_a_file_in_turn_of_its_own_never_a_music_mode_s():
    k = SMo.juke_mode(3)
    assert SMo.is_juke(k) and SMo.is_turn(k) and not SMo.is_mode_turn(k) and not SMo.is_attract(k)
    assert SMo.turn_of(k) == 3
    assert not SMo.is_juke(SMo.mode_turn(8, 16)) and SMo.is_mode_turn(SMo.mode_turn(8, 16))
    assert SMo.who(k) == "Jukebox" and SMo.what("audio/idx0667.wav", k) == "song 3"
    m = SMo.Modes(jukebox=["a.wav", "b.wav"])
    assert m.any and m.files() == []                   # until a build names the slot they are made like
    m.juke_rel = "audio/idx0667.wav"
    assert m.files() == [("audio/idx0667.wav", SMo.juke_mode(1), "a.wav"),
                         ("audio/idx0667.wav", SMo.juke_mode(2), "b.wav")]
    assert m.level("audio/idx0667.wav", SMo.juke_mode(1)) == 0


def test_the_runtime_table_names_the_song_modes_and_the_songs():
    text = SMo.cfg_text(0, 0, [], True, jukebox={
        "modes": [("block_start_3", ["FeatureStarts.Spinner_Start", "Short.Spinner"],
                   [bytes.fromhex("46bf4c72d2500080"), bytes.fromhex("161b497d4c7a0000")])],
        "songs": [(3, b"\x01" * 8, "PadJukebox1"), (1, b"\x02" * 8, "")]})
    assert text.splitlines()[1:] == [
        "only",
        "jmode\tblock_start_3\tFeatureStarts.Spinner_Start,Short.Spinner\t46bf4c72d2500080,161b497d4c7a0000",
        "jsong\t3\t0101010101010101\tPadJukebox1",
        "jsong\t1\t0202020202020202\t-"]
    assert "jmode" not in SMo.cfg_text(0, 0, [], True, jukebox={"modes": [], "songs": []})


def _juke_modes(tmp_path, songs):
    m = SMo.Modes(jukebox=[s.audio for s in songs], juke_rel="audio/idx0667.wav")
    m.juke_plan = {"box": JB.Jukebox(songs=songs), "prof": _Prof()}
    return m


def test_the_build_writes_each_song_mode_and_each_song_that_landed(tmp_path):
    video = tmp_path / "s1.mov"
    video.write_bytes(b"v")
    songs = [JB.Song("s1.wav", str(video), 3), JB.Song("s2.wav", "", 1), JB.Song("s3.wav", "gone.mov", 2)]
    params = [{"idx": i, "findkey": bytes([i % 256]) * 8} for m in JB.song_modes(_Prof()) for i in m.records]
    params += [{"idx": 900, "findkey": b"A" * 8, "grown": True},
               {"idx": 901, "findkey": b"B" * 8, "grown": True},
               {"idx": 902, "findkey": b"C" * 8, "grown": True}]
    used = [{"rel": "audio/idx0667.wav", "slot": 667, "mode": SMo.juke_mode(k), "host": 899 + k, "db": 0}
            for k in (1, 2, 3)]
    used[2]["bank"], used[2]["bank_idx"] = 4, 7          # a song in a sound bank has no key to swap in
    logs = []
    path = E._sound_modes_cfg("gr", {}, params, {}, used, _juke_modes(tmp_path, songs), True,
                              str(tmp_path / "out"), lambda t, lvl="info": logs.append((lvl, t)))
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    jm = [ln for ln in lines if ln.startswith("jmode")]
    assert jm[0] == "jmode\tblock_start_0\tFeatureStarts.Frenzy_Start,Feature_Starts_Short.Frenzy_Start_Short\t%s,%s" % (
        (bytes([419 % 256]) * 8).hex(), (bytes([848 % 256]) * 8).hex())
    assert len(jm) == 5
    assert [ln for ln in lines if ln.startswith("jsong")] == [
        "jsong\t3\t%s\tPadJukebox1" % (b"A" * 8).hex(),
        "jsong\t1\t%s\t-" % (b"B" * 8).hex()]                 # no video, and song 3 is in a bank
    assert not [ln for ln in lines if ln.startswith(("turn", "tsid", "random"))]
    assert any("song 3" in t and "left out" in t for lvl, t in logs if lvl == "warning")
    # the card's record names the songs that landed
    assert "#jsong\t1\t667\t900\t3\taudio/idx0667.wav\ts1.wav" in lines          # its weight with it
    assert not any(ln.startswith("#jsong\t3\t") for ln in lines)


def test_no_song_mode_in_the_bank_leaves_the_jukebox_off(tmp_path):
    songs = [JB.Song("s1.wav", "", 2)]
    params = [{"idx": 900, "findkey": b"A" * 8, "grown": True}]
    used = [{"rel": "audio/idx0667.wav", "slot": 667, "mode": SMo.juke_mode(1), "host": 900, "db": 0}]
    logs = []
    got = E._jukebox_lines(params, used, _juke_modes(tmp_path, songs), lambda t, lvl="info": logs.append(t))
    assert got is None and any("not put on this card" in t for t in logs)


def test_a_song_is_never_cut_to_its_slot_s_length(tmp_path, monkeypatch):
    """the game plays a record it is handed whole (emulator: a 55 s record in a 19.7 s opening's place,
    the body looked up 55 s later), so a song is not cut as a file in turn is"""
    cut = []
    monkeypatch.setattr(SMo, "convert", lambda project, rel, mode, src, log=None, eq=None: src)
    monkeypatch.setattr(SMo, "cut", lambda wav, frames: cut.append(frames) or wav)
    monkeypatch.setattr(E, "_wav_frames_44k", lambda wav: 44100 * 100)
    params = [{"idx": 667, "length": 44100 * 55, "chan": 2, "findkey": b"S" * 8},
              {"idx": 5, "length": 44100 * 90, "chan": 2, "findkey": b"H" * 8}]
    m = SMo.Modes(jukebox=["song.wav"], juke_rel="audio/idx0667.wav")
    _edits, grows, used = E._sound_modes_grow(str(tmp_path), params, {}, {}, m, lambda *a, **k: None)
    assert not cut
    assert used and used[0]["frames"] == 44100 * 100 and used[0]["mode"] == SMo.juke_mode(1)
    # a file in turn of the same slot still is
    m = SMo.Modes(turns={"audio/idx0667.wav": ["b.wav"]})
    E._sound_modes_grow(str(tmp_path), params, {}, {}, m, lambda *a, **k: None)
    assert len(cut) == 1 and 44100 * 54 < cut[0] <= 44100 * 55   # its slot's length as the card plays it


# ---- the intro videos -------------------------------------------------------------------------------
def test_the_intro_videos_are_made_like_the_first_song_mode_s_intro(tmp_path, monkeypatch):
    (tmp_path / "video").mkdir()
    (tmp_path / "video" / "FeatureStarts_Frenzy_Start.mov").write_bytes(b"x")
    a, b = tmp_path / "a.mov", tmp_path / "b.mov"
    a.write_bytes(b"a")
    b.write_bytes(b"b")
    JB.save(str(tmp_path), JB.Jukebox(songs=[JB.Song("1.wav", str(a)), JB.Song("2.wav", ""),
                                             JB.Song("3.wav", str(b)), JB.Song("4.wav", "gone.mov")]))
    assert CV.jukebox_clips(str(tmp_path), _Prof()) == (
        "video/FeatureStarts_Frenzy_Start.mov", [(1, str(a)), (3, str(b))])
    assert CV.jukebox_clips(str(tmp_path), _Other()) is None
    monkeypatch.setenv(JB.GATE_ENV, "0")
    assert CV.jukebox_clips(str(tmp_path), _Prof()) is None


def test_the_intro_videos_go_into_the_bank_by_name_and_not_into_clips_cfg(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import video_bank as VB
    added = []

    class _Parsed:
        class library:
            entries = []

    monkeypatch.setattr(VB, "parse", lambda bank: _Parsed())
    monkeypatch.setattr(VB, "add_clip", lambda bank, name, size, **kw: (added.append(name) or bank + b"+",
                                                                   {"path": "2.asset/%d.asset" % (200 + len(added))}))
    monkeypatch.setattr(CV, "jukebox_clips", lambda project, prof: ("video/x.mov", [(1, "a.mov"), (3, "b.mov")]))
    staged = tmp_path / "staged.mov"
    staged.write_bytes(b"s")
    calls = []

    def stage_fn(project, rel, files, log=None, cancel=None, **kw):
        calls.append((rel, list(files), kw))
        return [str(staged)] * len(files)

    vb = CV.build(str(tmp_path), _Prof(), b"bank", str(tmp_path / "out"), True, variants={},
                  stage_fn=stage_fn)
    assert added == ["PadJukebox1", "PadJukebox3"]
    assert calls == [("video/x.mov", ["a.mov", "b.mov"], {"tag": "juke", "first": 1, "what": "jukebox song"})]
    assert vb.bank == b"bank++" and len(vb.new) == 2 and vb.slots == []
    with open(vb.cfg, encoding="utf-8") as f:
        assert [ln for ln in f.read().splitlines() if not ln.startswith("#")] == ["only"]


# ---- the runtime -----------------------------------------------------------------------------------
def test_the_runtime_reads_the_jukebox_lines_and_swaps_at_the_lookup_and_the_surface():
    with open(RUNTIME, encoding="utf-8") as f:
        c = f.read()
    assert 'str_eq(f[0], "jmode")' in c and 'str_eq(f[0], "jsong")' in c
    assert "if (juke_live && r[1] && juke_lookup(r)) return;" in c
    assert "if (sv_juke) juke_set_video(r);" in c
    assert "juke_arm();" in c
    assert re.search(r"#define JUKE_SONGS\s+%d\b" % JB.MAX_SONGS, c)


_HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
@STATE@
@FUNCS@
int main(int argc, char **argv)
{
    /* <songs> <draws> <the pools drawn from in turn, "0" "01"...; "g" a new game, PAD-1012>
     * <weight[:pool[:same]]>... (PAD-1007, the song's number in several pools PAD-1012) */
    unsigned i, k = 0, n = (unsigned)atoi(argv[1]), draws = (unsigned)atoi(argv[2]), passed;
    const char *seq = argv[3];
    for (i = 0; i < n; i++) {
        char *c;
        jsong[i].weight = (unsigned char)strtoul(argv[4 + i], &c, 10);
        jsong[i].pool = (unsigned char)(*c == ':' ? strtoul(c + 1, &c, 10) : 0);
        jsong[i].same = (unsigned short)(*c == ':' ? atoi(c + 1) : 0);
    }
    n_jsong = n;
    for (i = 0; i < draws; k++) {
        char p = seq[k % strlen(seq)];
        if (p == 'g') { harness_game++; continue; }
        printf("%d ", juke_draw((unsigned)(p - '0'), &passed));
        i++;
    }
    printf("\n");
    return 0;
}
"""


def _c_function(src, signature_re):
    m = re.search(signature_re, src)
    assert m, signature_re
    i, depth = src.index("{", m.start()), 0
    for j in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[m.start():j + 1]
    raise AssertionError(signature_re)


def _rand_c(src):
    """PAD-1824: the runtime's seeded draw, lifted verbatim (rand_mix, rand_pick, rand_draw), and a stub for its
    per-game check: a seed from the clock, one generation. ``(struct, funcs)``: struct rdraw goes before the pickers'
    structs, the functions before the pickers."""
    rd = src[src.index("struct rdraw {"):src.index("};", src.index("struct rdraw {")) + 2]
    stub = ("static unsigned rand_seed, rand_gen = 1;\n"
            "static void rand_check(void) { if (!rand_seed) rand_seed = (unsigned)time(0) * 2654435761u | 1u; }\n"
            + "\n".join(re.findall(r"^#define RAND_\w+ .*$", src, re.M)) + "\n")
    return rd + "\n", stub + "\n".join(_c_function(src, r) for r in (
        r"static unsigned rand_mix\(", r"static unsigned rand_pick\(", r"static unsigned rand_draw\("))


@pytest.fixture(scope="module")
def draws(tmp_path_factory):
    if os.name == "nt" or sys.platform == "darwin":
        pytest.skip("the harness needs a host ELF C toolchain")
    cc = next((c for c in ("gcc", "cc", "clang") if shutil.which(c)), None)
    if not cc:
        pytest.skip("no host C compiler")
    with open(RUNTIME, encoding="utf-8") as f:
        src = f.read()
    defs = "\n".join(re.findall(r"^#define JUKE_\w+.*$", src, re.M))
    jsong = src[src.index("struct jsong {"):src.index("};", src.index("struct jsong {")) + 2]
    rd, rand = _rand_c(src)
    state = (defs + "\n" + rd + "typedef unsigned pm_str;   /* PAD-1284: a std::string as Spike 2 holds it */\n" + jsong + "\nstatic struct jsong jsong[JUKE_SONGS];\nstatic unsigned n_jsong;\n"
             "static short juke_recent[JUKE_RECENT * JUKE_POOLS];\nstatic unsigned n_juke_recent;\n"
             "static struct rdraw juke_rd[JUKE_POOLS];\n"
             # PAD-1012: the songs drawn this game; a harness "g" starts a new game
             "static unsigned char juke_in_game[JUKE_SONGS];\nstatic unsigned juke_in_game_of;\n"
             "static unsigned harness_game;\nstatic unsigned juke_game(void) { return harness_game; }\n")
    funcs = [rand] + [_c_function(src, r) for r in (r"static int juke_played_elsewhere\(unsigned i, unsigned pool\)",
                                           r"static short juke_draw\(unsigned pool, unsigned \*passed\)")]
    d = tmp_path_factory.mktemp("juke")
    (d / "h.c").write_text(_HARNESS.replace("@STATE@", state).replace("@FUNCS@", "\n".join(funcs)))
    exe = d / "h"
    # the runtime declares clock_gettime(int, void *) for itself; against <time.h> its
    # `struct { long s, ns; }` is a warning up to gcc 13 and an error from gcc 14 (Ubuntu 26.04)
    r = subprocess.run([cc, "-std=gnu17", "-O1", "-Wall", "-Wno-incompatible-pointer-types",
                       "-o", str(exe), str(d / "h.c")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr

    def run(weights, n, pools="0"):
        out = subprocess.run([str(exe), str(len(weights)), str(n), pools] + [str(w) for w in weights],
                             capture_output=True, text=True, check=True).stdout.split()
        return [int(x) for x in out]
    return run


def test_no_song_comes_back_within_five_draws(draws):
    got = draws([2] * 12, 600)
    assert set(got) == set(range(12))
    assert all(len(set(got[i:i + 6])) == 6 for i in range(len(got) - 5))


def test_fewer_songs_than_the_window_still_draws_every_time(draws):
    got = draws([1, 1, 1], 60)
    assert all(len(set(got[i:i + 3])) == 3 for i in range(len(got) - 2))    # none of the last two
    assert draws([1], 5) == [0, 0, 0, 0, 0]


def test_a_pool_draws_only_its_own_songs_and_never_one_of_its_own_last_five(draws):
    """PAD-1007: songs 0-7 the song modes' (pool 0), 8-9 the special modes' (pool 1), 10 the background's
    (pool 2); the three pools drawn in turn."""
    got = draws(["2"] * 8 + ["2:1", "2:1", "1:2"], 900, "012")
    assert {k for k in got[0::3]} == set(range(8))
    assert {k for k in got[1::3]} == {8, 9}
    assert {k for k in got[2::3]} == {10}
    songs = got[0::3]
    assert all(len(set(songs[i:i + 6])) == 6 for i in range(len(songs) - 5))    # the others' draws don't count
    special = got[1::3]
    assert all(a != b for a, b in zip(special, special[1:]))                     # two songs: never twice running


def test_three_full_pools_of_85_draw_every_song(draws):
    """PAD-1018: 256 songs in all - 86 for the song modes, 85 each for the special modes and the background
    music (the pools' songs past the old 128 included); each pool draws all of its own and only those."""
    got = draws(["2"] * 86 + ["2:1"] * 85 + ["2:2"] * 85, 6000, "012")
    assert set(got[0::3]) == set(range(86))
    assert set(got[1::3]) == set(range(86, 171))
    assert set(got[2::3]) == set(range(171, 256))


def test_a_pool_with_no_song_draws_none(draws):
    assert draws(["1", "1"], 3, "1") == [-1, -1, -1]


def test_a_common_song_comes_up_three_times_as_often_as_a_rare_one(draws):
    got = draws([3] * 10 + [1] * 10, 20000)
    common = sum(1 for k in got if k < 10)
    rare = len(got) - common
    assert 2.0 < common / rare < 3.5          # 3:1 weights, a little evened out by the five-song window


# ---- the Audio tab ---------------------------------------------------------------------------------
def _gui_offer(monkeypatch, juke):
    monkeypatch.setattr(SMo, "offer", lambda project, rels, probe=True: ("not here", {}))
    monkeypatch.setattr(SMo, "offer_turns", lambda project, rels, probe=True: ("not here", {}))
    monkeypatch.setattr(SMo, "offer_attract", lambda project, probe=True: "not here")
    monkeypatch.setattr(JB, "offer", lambda project, probe=True: juke)


def test_the_audio_tab_keeps_the_jukebox_s_songs(tmp_path, monkeypatch):
    from tests.test_webui_audio import _open, _project, _sidecar, _wav as wav
    from tests.webui_harness import web_app
    _gui_offer(monkeypatch, "")
    proj = _project(tmp_path)
    a, b = str(tmp_path / "mine" / "Hey Jude.wav"), str(tmp_path / "mine" / "Revolution.wav")
    wav(a)
    wav(b)
    v = tmp_path / "mine" / "Hey Jude intro.mp4"
    v.write_bytes(b"v")
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        st = w.state("audio")["jukebox"]
        assert st["n"] == 0 and st["why"] == ""
        w.answers.append([a, b])
        rows = w.call("audio.jukebox_action", "add")
        assert [g["audio"] for g in rows["songs"]] == ["Hey Jude.wav", "Revolution.wav"]
        assert [g["path"] for g in rows["songs"]] == [os.path.normpath(a), os.path.normpath(b)]   # PAD-998
        assert [g["weight_word"] for g in rows["songs"]] == ["Normal", "Normal"]
        w.answers.append(str(v))
        rows = w.call("audio.jukebox_action", "video:1")
        assert rows["songs"][0]["video"] == "Hey Jude intro.mp4" and rows["songs"][1]["video"] == ""
        rows = w.call("audio.jukebox_action", "weight:2:1")
        assert rows["songs"][1]["weight_word"] == "Rare"
        rows = w.call("audio.jukebox_action", "up:2")
        assert [g["audio"] for g in rows["songs"]] == ["Revolution.wav", "Hey Jude.wav"]
        assert _sidecar(proj)["jukebox"]["songs"] == [
            {"audio": os.path.normpath(b), "weight": 1},
            {"audio": os.path.normpath(a), "weight": 2, "video": os.path.normpath(str(v))}]
        assert w.state("audio")["jukebox"]["n"] == 2
        w.call("audio.jukebox_action", "play:2")
        assert w.state("audio")["panes"]["rep"]["name"] == "Jukebox song 2: Hey Jude.wav"
        rows = w.call("audio.jukebox_action", "off:1")
        assert [g["audio"] for g in rows["songs"]] == ["Hey Jude.wav"]
    with web_app(tmp_path / "again", mfr="stern", era="spike2") as w:      # a fresh session has them back
        _open(w, proj)
        assert w.call("audio.jukebox_open")["songs"][0]["video"] == "Hey Jude intro.mp4"


def test_clear_all_takes_every_song_out_once_the_person_says_yes(tmp_path, monkeypatch):
    # PAD-1002: Clear all… starts the jukebox over; a No keeps the songs
    from tests.test_webui_audio import _open, _project, _sidecar, _wav as wav
    from tests.webui_harness import web_app
    _gui_offer(monkeypatch, "")
    proj = _project(tmp_path)
    paths = [str(tmp_path / "mine" / ("%s.wav" % n)) for n in ("Hey Jude", "Revolution", "Get Back")]
    for f in paths:
        wav(f)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        w.answers.append(paths)
        assert len(w.call("audio.jukebox_action", "add")["songs"]) == 3
        w.answers.append("no")
        assert len(w.call("audio.jukebox_action", "clear")["songs"]) == 3
        assert "3 songs" in w.asked[-1]["message"]
        w.answers.append("yes")
        assert w.call("audio.jukebox_action", "clear")["songs"] == []
        assert "jukebox" not in _sidecar(proj)
        assert w.state("audio")["jukebox"]["n"] == 0
        n = len(w.asked)
        assert w.call("audio.jukebox_action", "clear")["songs"] == []    # nothing to clear: no question
        assert len(w.asked) == n
    with web_app(tmp_path / "again", mfr="stern", era="spike2") as w:      # and it stays empty
        _open(w, proj)
        assert w.call("audio.jukebox_open")["songs"] == []


def test_a_game_with_no_song_modes_shows_no_jukebox(tmp_path, monkeypatch):
    from tests.test_webui_audio import _open, _project
    from tests.webui_harness import web_app
    _gui_offer(monkeypatch, None)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, _project(tmp_path))
        assert w.state("audio")["jukebox"] is None
        assert w.call("audio.jukebox_action", "add")["songs"] == []


def test_the_page_has_the_jukebox_window():
    with open(os.path.join(HERE, "..", "pinball_decryptor", "webui", "static", "js", "tabs", "audio.js"),
              encoding="utf-8") as f:
        js = f.read()
    assert 'call("audio.jukebox_open")' in js and "function JukeboxModal" in js
    for a in ('"add"', "`video:${g.k}`", "`weight:${g.k}:${v}`", "`off:${g.k}`", "`play:${g.k}`", '"clear"'):
        assert a in js, a
    # PAD-998: the song plays in the pane behind the window, so its ▶ turns into ■ there and stops it (as the
    # Sounds on shots window's does)
    assert '<${RowPlay} path=${g.path} title="Play this song"' in js and '<${RowPlay} path=${r.path}' in js
    assert 'icon=${on ? "stop" : "play"}' in js and "stopPlayer(p); call(\"audio.stop\")" in js
    # PAD-1008: the ▶ sits before the song's (the sound's) name, as the intro video's button does, not in
    # the row's last column across the window
    assert ('<td><span class="nw"><${RowPlay} path=${g.path} title="Play this song" '
            'onPlay=${() => act(`play:${g.k}`)} /> ${g.audio}</span></td>') in js
    assert ('<td><span class="nw"><${RowPlay} path=${r.path} title="Play this sound" '
            'onPlay=${() => act(`play:${r.k}`)} /> ${r.sound}</span></td>') in js
    assert js.count("<${RowPlay}") == 2


# ---- back out of a card ----------------------------------------------------------------------------
def test_an_extract_of_the_card_has_the_jukebox_back(tmp_path):
    from pinball_decryptor.plugins.stern import media_share as MS
    from tests.test_webui_audio import _wav as wav
    proj = str(tmp_path / "proj")
    wav(os.path.join(proj, "audio", "idx0667.wav"), seconds=0.3)
    wav(os.path.join(proj, "audio", "idx0900.wav"), seconds=0.5, amp=900)      # song 1's record
    wav(os.path.join(proj, "audio", "idx0901.wav"), seconds=0.4, amp=700)      # song 2's
    os.makedirs(os.path.join(proj, "video"))
    with open(os.path.join(proj, "video", "PadJukebox1.mov"), "wb") as f:     # song 1's intro, decoded
        f.write(b"intro")
    m = _juke_modes(tmp_path, [JB.Song(r"C:\mine\Hey Jude.wav", r"C:\mine\Hey Jude.mp4", 3),
                               JB.Song(r"C:\mine\Dig It.wav", "", 1)])
    used = [{"rel": "audio/idx0667.wav", "slot": 667, "mode": SMo.juke_mode(k), "host": 899 + k, "db": 0,
             "lines": 1} for k in (1, 2)]
    cfg = SMo.cfg_text(0, 0, [], True, record=SMo.card_record(m, used))
    rec = SMo.read_card_record(cfg)
    assert [(j["k"], j["host"], j["weight"], j["name"]) for j in rec["jukebox"]] == [
        (1, 900, 3, "Hey Jude.wav"), (2, 901, 1, "Dig It.wav")]
    logs = []
    assert MS.readback("card.raw", proj, log=lambda t, lvl="info": logs.append(t),
                       padmode={"sounds.cfg": cfg.encode()})["music"] == 2
    box = JB.load(proj)
    assert [(os.path.basename(s.audio), os.path.basename(s.video), s.weight) for s in box.songs] == [
        ("Hey Jude.wav", "Hey Jude intro.mov", 3), ("Dig It.wav", "", 1)]
    assert all(os.path.isfile(s.audio) for s in box.songs) and os.path.isfile(box.songs[0].video)
    # a project with a jukebox of its own keeps it
    JB.save(proj, JB.Jukebox(songs=[JB.Song("mine.wav")]))
    assert MS.jukebox_from_card(proj, cfg) == 0
    assert [s.audio for s in JB.load(proj).songs] == ["mine.wav"]


def test_the_build_s_room_check_counts_the_intro_videos(tmp_path):
    class _Info:
        duration = 10.0
    (tmp_path / "video").mkdir()
    (tmp_path / "video" / "FeatureStarts_Frenzy_Start.mov").write_bytes(b"x")
    a = tmp_path / "a.mp4"
    a.write_bytes(b"a" * 1000)
    JB.save(str(tmp_path), JB.Jukebox(songs=[JB.Song("1.wav", str(a)), JB.Song("2.wav", "")]))
    got = CV.jukebox_size_bound(str(tmp_path), probe=lambda p: _Info(), rate=lambda p: 8e6)
    assert got == 10 * 1000000 + CV.CONTAINER_BYTES          # its length at the intro's own rate
    assert CV.jukebox_size_bound(str(tmp_path / "none")) == 0
    assert E._unsized_bytes(str(tmp_path / "none"), [], [], ()) == 0
