"""PAD-2637: an expression light show of its own for each song the owner added (a music mode's file, the files a song
plays in turn or at random): the project's show, the lines the card gets, the song list, and the runtime's pick."""
import os
import re
import subprocess
import types

import pytest

from pinball_decryptor.core import staged_changes as SC
from pinball_decryptor.plugins.stern import cab_shows as CS
from pinball_decryptor.plugins.stern import cab_words as CW
from pinball_decryptor.plugins.stern import sound_modes as SMo
from pinball_decryptor.webui.tabs import lights as L
from tests import test_stern_block_modes as T

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RT = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
STEP = {"fx": "solid", "ms": 1000, "a": "#ff0000"}
OWN, MODE2, TURN2, M2T2 = ("%02x" % n * 8 for n in (1, 2, 3, 4))
REL = "audio/idx0010 - song.wav"


def _show(name, slot=10, **kw):
    return CS.norm_show(dict({"name": name, "slot": slot, "blades": [STEP]}, **kw))


def _files(text):
    return re.findall(r"^file (.*)$", text, re.M)


def test_a_show_says_which_added_file_it_is_for():
    s = _show("x", ver="m2t3", file="b.wav")
    assert (s["ver"], s["file"]) == ("m2t3", "b.wav") and CS.norm_show(s) == s
    for bad in ("1", "t1", "m1t2", "m2", "", 2, None):
        assert "ver" not in _show("x", ver=bad, file="b.wav")
    assert "ver" not in CS.norm_show({"name": "x", "slot": None, "ver": "2"})


def test_a_show_follows_its_file_to_another_place():
    files = {10: {"t2": "/p/a.wav", "t3": "C:\\p\\b.wav", "2": "/p/c.wav"}}
    assert CS.ver_now(_show("x"), files) == ""
    assert CS.ver_now(_show("x", ver="t2", file="a.wav"), files) == "t2"
    assert CS.ver_now(_show("x", ver="t2", file="b.wav"), files) == "t3"        # put in another order
    assert CS.ver_now(_show("x", ver="t2", file="new.wav"), files) == "t2"      # another file in its place
    assert CS.ver_now(_show("x", ver="t4", file="gone.wav"), files) is None
    assert CS.NO_FILE in CS.problems(_show("x", ver="t4", file="gone.wav"), {10}, None, files)
    assert CS.NO_FILE not in CS.problems(_show("x", ver="t2", file="a.wav"), {10}, None, files)


def test_the_projects_added_files_are_read_off_the_audio_tabs_record(tmp_path):
    a, b, c, d = (str(tmp_path / n) for n in ("a.wav", "b.wav", "c.wav", "d.wav"))
    SC.save(str(tmp_path), {SMo.STAGED_KEY: {"names": ["", "New Vegas"], "slots": {REL: {"2": a}},
                                             "turns": {REL: [b, c]}, "mode_turns": {REL: {"2": [d]}}}})
    assert CS.song_files(str(tmp_path)) == {10: {"2": a, "t2": b, "t3": c, "m2t2": d}}
    assert CS.song_files(None) == {}


def test_a_project_with_no_such_show_writes_the_file_it_always_did():
    shows, sids = [_show("a"), _show("b", 11)], {10: [5], 11: [6]}
    sounds = "mswap\t2\t%s\t%s\nturn\t2\t%s\t%s\n" % (OWN, MODE2, OWN, TURN2)
    text = CS.cfg_text(shows, sids, only=True)
    assert CS.cfg_text(shows, CS.SongIds(sids, {10: {bytes.fromhex(OWN)}}), only=True, sounds=sounds, files={}) == text
    assert "song " not in text[0] and "file " not in text[0]


def _ids(**kw):
    return CS.SongIds({10: [5]}, {10: {bytes.fromhex(OWN)}}, **kw)


def test_the_card_names_each_file_by_what_the_game_looks_up():
    sounds = "\n".join(["mswap\t2\t%s\t%s" % (OWN, MODE2), "turn\t2\t%s\t%s" % (OWN, TURN2),
                        "turn\t2\t%s\t%s" % (MODE2, M2T2), "turn\t2\t%s\t%s" % ("99" * 8, "98" * 8), ""])
    shows = [_show("own"), _show("two", ver="2"), _show("turn", ver="t2"), _show("both", ver="m2t2")]
    text, skipped = CS.cfg_text(shows, _ids(), False, sounds=sounds)
    assert not skipped
    assert re.findall(r"^show (.*)$", text, re.M) == ["5 0 own", "0 0 two", "0 0 turn", "0 0 both"]
    assert "song 0 5\n" in text
    assert sorted(_files(text)) == sorted(["0 1 2 key " + MODE2, "0 2 0 key " + TURN2, "0 3 2 key " + M2T2,
                                           "0 -1 0 key " + OWN])
    # a file with no show of its own plays the song's
    text, _s = CS.cfg_text([shows[0], shows[1]], _ids(), False, sounds=sounds)
    assert "0 -1 0 key " + TURN2 in _files(text) and "0 1 2 key " + MODE2 in _files(text)


def test_the_card_names_a_sound_banks_file_by_its_sound_id():
    key = SMo.bank_turn_key(10).hex()
    sounds = "bsid\t2\t5\t900\ntsid\t2\t%s\t5\t901\n" % key
    text, skipped = CS.cfg_text([_show("own"), _show("two", ver="2"), _show("turn", ver="t2")], _ids(), False, sounds=sounds)
    assert not skipped
    assert {"0 1 2 sid 900", "0 2 0 sid 901", "0 -1 0 key " + OWN} <= set(_files(text))


def test_a_show_whose_file_is_not_on_the_card_is_left_out_and_said():
    text, skipped = CS.cfg_text([_show("own"), _show("two", ver="2")], _ids(), False, sounds="")
    assert skipped == ["two"] and "file " not in text


def test_the_song_list_has_the_added_songs_under_the_song_they_join(tmp_path):
    paths = {}
    for name in ("New Vegas", "Fallout 4", "short"):
        paths[name] = str(tmp_path / (name + ".wav"))
        _wav(paths[name], 1.0 if name == "short" else L.SONG_MIN_SECONDS + 1)
    audio = types.SimpleNamespace(_slots=[types.SimpleNamespace(rel_path=REL)])
    files = {10: {"2": paths["New Vegas"], "t2": paths["Fallout 4"], "t3": paths["short"]}, 99: {"2": paths["short"]}}
    rows = L._added_songs(audio, files, ["", "New Vegas"])
    assert [(r["id"], r["name"], r["file"]) for r in rows] == [
        ("10|2", "idx0010 - song - New Vegas", "New Vegas.wav"),
        ("10|t2", "idx0010 - song - file 2 in turn: Fallout 4", "Fallout 4.wav")]
    both = L._with_added([{"slot": 12, "name": "b"}, {"slot": 10, "name": "a"}, {"slot": -65537, "name": "c"}], rows)
    assert [r["id"] for r in both] == ["10", "10|2", "10|t2", "12", "-65537"]
    assert L._added_name("m2t3", []) == "Custom A, file 3 in turn"
    assert [L._song_id(s) for s in (_show("x"), _show("x", ver="2"), {"slot": None})] == ["10", "10|2", ""]


@pytest.mark.parametrize("ext", ["mp3", "flac", "m4a", "ogg"])
def test_an_added_song_is_listed_whatever_its_format(tmp_path, ext):
    """silentcorp_co: songs added to music modes were not in the list. Only a WAV's or OGG's length was read, so an
    MP3 counted as 0 seconds long and was left out as too short."""
    from pinball_decryptor.core import audio as A
    if not A.find_ffmpeg():
        pytest.skip("no ffmpeg")
    wav, song = str(tmp_path / "a.wav"), str(tmp_path / ("New Vegas." + ext))
    _wav(wav, L.SONG_MIN_SECONDS + 4)
    subprocess.run([A.find_ffmpeg(), "-y", "-v", "error", "-i", wav, song], check=True)
    info = types.SimpleNamespace(duration=30.0)
    slot = types.SimpleNamespace(rel_path=REL, abs_path=wav, duration=30.0, info=info)
    audio = types.SimpleNamespace(_slots=[slot], _assign={})
    rows = L._added_songs(audio, {10: {"2": song}}, ["", "Mode A"])
    assert [r["id"] for r in rows] == ["10|2"] and abs(rows[0]["seconds"] - 24) < 0.5
    audio._assign = {REL: song}                         # the song's own replacement: its length too, not the game's
    assert abs(L._songs(audio)[0]["seconds"] - 24) < 0.5
    assert abs(L._plain_songs(audio)[0]["seconds"] - 24) < 0.5
    assert L.peaks(L._wav_for(song))


def test_a_file_added_to_a_listed_song_is_never_left_out_for_its_length(tmp_path):
    short, odd = str(tmp_path / "short.wav"), str(tmp_path / "odd.mp3")
    _wav(short, 1.0)
    open(odd, "wb").write(b"not a song")
    audio = types.SimpleNamespace(_slots=[types.SimpleNamespace(rel_path=REL)])
    files = {10: {"2": short, "3": odd, "4": str(tmp_path / "gone.mp3")}}
    assert L._added_songs(audio, files, []) == []
    assert [r["ver"] for r in L._added_songs(audio, files, [], {10})] == ["2", "3"]


def _wav(path, secs):
    import wave
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * int(8000 * secs))


def test_a_show_made_in_words_keeps_its_song():
    import inspect
    assert '("ver", "file", "when")' in inspect.getsource(CW)


def _between(rt, a, b):
    return rt[rt.index(a):rt.index(b, rt.index(a))]


def test_the_runtime_starts_the_show_of_the_file_that_plays(tmp_path):
    """The runtime's own pick, driven by hand: request 1 plays song 0 (files 0, 1, 2), whose own show is 0."""
    rt = open(RT, encoding="utf-8").read()
    code = "\n".join([
        "#include <stdio.h>\n#include <string.h>",
        "#define CABS_REQS 16\n#define CAB_SIDS 8\n#define REQ_SIZE 8\ntypedef unsigned long pm_addr;",
        "static unsigned long now; static unsigned long pm_ms(void) { return now; }",
        "static unsigned mode = 1; static unsigned sndm_mode(void) { return mode; }",
        "static unsigned char cab_of_req[CABS_REQS]; static volatile unsigned cabs_pending; static int cabs_live = 1;",
        "static struct { int on, show; unsigned request; } cab_run;",
        "static void cabs_stop(const char *w) { (void)w; cab_run.on = 0; }",
        "static void cabs_start_at(int s, unsigned r, unsigned long t) { (void)t; cab_run.on = 1; cab_run.show = s; cab_run.request = r; }",
        "static long cab_voice_count(unsigned r) { return r ? 1 : -1; }",
        "static int key_is(const unsigned char *a, const unsigned char *b) { return !memcmp(a, b, 8); }",
        "static pm_addr data(const char *n) { (void)n; return 4096; }",
        "static volatile unsigned long cabs_pending_at;",
        _between(rt, "#define CAB_SONGS ", "static const unsigned *req_own_list(")
        .replace("static int key_hex(const char *p, unsigned char out[8]);", ""),
        "static const unsigned LIST[] = { 5, 0 };",
        "static const unsigned *req_own_list(unsigned r, unsigned char *p) { (void)r; (void)p; return LIST; }",
        _between(rt, "static int cab_req_plays(", "/* the sound worker's thread, once the bank files"),
        _between(rt, "static int cab_ver_show(", "/* every tick: the files noted since the last one */"),
        _between(rt, "static void cab_files_tick(void)", "\n}\n") + "\n}",
        "static void add(int show, unsigned m, int key) { cab_ver[n_cab_ver].show = (short)show; cab_ver[n_cab_ver].m = m;",
        "    memset(cab_ver[n_cab_ver++].key, key, 8); }",
        "static void ask(void) { cab_wait.request = 1; cab_wait.at = now; }",
        "static void hear(int key) { unsigned char k[8]; memset(k, key, 8); cabs_heard(k); }",
        "static void tick(const char *w) { cab_files_tick(); printf(\"%s %d\\n\", w, cab_run.on ? cab_run.show : -1); }",
        "int main(void) {",
        "    cab_song[0].sid[0] = 5; cab_song[0].n_sid = 1; cab_vreq[1] = 1; cab_of_req[1] = 1;",
        "    add(-1, 0, 1); add(1, 2, 2); add(2, 0, 3); add(-1, 0, 4); add(3, 3, 2);",
        "    now = 1000; ask(); tick(\"waits\");",
        "    now += 10; hear(3); tick(\"in_turn\");",
        "    now += 5000; hear(4); tick(\"goes_on_to_one_with_none\");",
        "    now += 5000; mode = 2; ask(); hear(2); tick(\"mode2\");",
        "    now += 5000; mode = 3; ask(); hear(2); tick(\"mode3_same_file\");",
        "    now += 5000; mode = 1; ask(); hear(1); tick(\"own\");",
        "    now += 5000; hear(9); tick(\"another_sound\");",
        "    now += 5000; ask(); hear(3); tick(\"in_turn\"); cab_run.on = 0; ask(); tick(\"waits\"); now += 301; tick(\"last_time\");",
        "    cab_run.on = 0; cabs_pending = 1; hear(1); tick(\"held_for_the_new_request\"); cabs_pending = 0; ask(); tick(\"then\");",
        "    now += 5000; cab_of_req[1] = 0; ask(); hear(1); tick(\"no_show_at_all\");",
        "    return 0; }", ""])
    (tmp_path / "p.c").write_text(code, encoding="utf-8")
    r = subprocess.run([T._cc(), "-std=gnu17", "-Wall", "-Wno-unused-function", "-Wno-unused-variable", "-o",
                        str(tmp_path / "p"), str(tmp_path / "p.c")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = subprocess.run([str(tmp_path / "p")], capture_output=True, text=True, check=True).stdout.split("\n")
    assert [x for x in out if x] == [
        "waits -1", "in_turn 2", "goes_on_to_one_with_none 0", "mode2 1", "mode3_same_file 3", "own 0",
        "another_sound 0", "in_turn 2", "waits -1", "last_time 2", "held_for_the_new_request -1", "then 0",
        "no_show_at_all -1"]


def test_the_runtime_takes_as_many_shows_as_the_app_makes():
    rt = open(RT, encoding="utf-8").read()
    assert re.search(r"#define CABS_MAX\s+(\d+)", rt).group(1) == str(CS.SHOWS_MAX) == "128"
