"""PAD-2639: a light show for a song the owner added, on JJP, Spooky, Barrels of Fun and Pinball Brothers games.

The app: lights.show names the owner's file, and the Write says which file on the machine that is.  The page: the added
songs under the song they join.  The players (C, Python, C#, GDScript): the same show for the same song and file."""
import os
import shutil
import subprocess
import sys
import types
import wave

import pytest

from pinball_decryptor.core import staged_changes
from pinball_decryptor.plugins import maker_lights as ML
from pinball_decryptor.plugins import mode_sounds as MS
from tests import test_pad2134_proc_godot as SND
from tests import test_pad2139_maker_lights as M

GODOT = next((g for g in map(shutil.which, ("godot4", "godot")) if g), None)
LIGHTS = [{"lane": 1, "side": 0, "u": 500, "name": "BackboardLED1"}]
STEP = dict(fx="solid", ms=0, a="#ff0000", b="#000000", rate=0, blend=0)
REL = "sound/music/theme.wav"


def _wav(path, seconds=1.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\1\0" * int(8000 * seconds))
    return str(path)


def _show(name, song="theme", **k):
    return dict(name=name, loop=True, song=song, slot=ML.song_slot(song), blades=[], speakers=[dict(STEP)], **k)


def _lines(folder, *heads):
    with open(ML.path(str(folder)), encoding="utf-8") as f:
        return [ln for ln in f.read().splitlines() if ln.split(" ")[0] in heads]


# ---------------------------------------------------------------------------------------------------------- the app
@pytest.fixture
def staged(tmp_path):
    """(project, mode folder, the owner's two files, stage(turns, mode2)): what the Audio tab records for one song."""
    root, folder = tmp_path / "project", tmp_path / "modes"
    folder.mkdir()
    _wav(root / REL)
    a, b = _wav(tmp_path / "Night Drive.wav"), _wav(tmp_path / "Other.wav", 2.0)

    def stage(turns=(), mode2=""):
        staged_changes.save(str(root), {"sound_modes": {
            "count": 2, "names": ["Stock", "Loud"], "slots": {REL: {"2": mode2}} if mode2 else {},
            "turns": {REL: list(turns)} if turns else {}, "random": []}})
        log = []
        MS.sync(str(root), str(folder), log=lambda m, *k: log.append(m))
        return log
    return root, folder, (a, b), stage


def test_a_write_says_which_file_on_the_machine_each_show_is_for(staged):
    _root, folder, (a, b), stage = staged
    ML.save(str(folder), LIGHTS, [_show("Plain"), _show("A", ver="t2", file="Night Drive.wav"),
                                  _show("B", ver="2", file="Other.wav")])
    assert _lines(folder, "added", "play") == ["added t2 Night Drive.wav", "added 2 Other.wav"]   # no Write yet
    stage([a], b)
    have = ML.placed(str(folder))[ML.song_slot("theme")]
    assert {v: n for v, (n, _s) in have.items()} == {"t2": "Night Drive.wav", "2": "Other.wav"}
    assert _lines(folder, "play") == ["play 0 " + have["t2"][1], "play 2 " + have["2"][1]]
    for _n, s in have.values():
        assert (folder / "sounds" / s).is_file()
    # the page reads the shows back as it saved them, and its next save keeps the machine's names
    shows = ML.load(str(folder))
    assert [(s.get("ver"), s.get("file")) for s in shows] == [(None, None), ("t2", "Night Drive.wav"), ("2", "Other.wav")]
    with open(ML.path(str(folder)), "rb") as f:
        before = f.read()
    ML.save(str(folder), LIGHTS, shows)
    with open(ML.path(str(folder)), "rb") as f:
        assert f.read() == before


def test_a_show_follows_its_file_and_one_taken_out_never_plays(staged):
    _root, folder, (a, b), stage = staged
    ML.save(str(folder), LIGHTS, [_show("A", ver="t2", file="Night Drive.wav")])
    stage([a, b])
    assert _lines(folder, "play") == ["play 0 " + ML.placed(str(folder))[ML.song_slot("theme")]["t2"][1]]
    stage([b, a])                                                       # the owner moved it down a place
    assert _lines(folder, "play") == ["play 0 " + ML.placed(str(folder))[ML.song_slot("theme")]["t3"][1]]
    log = stage((), b)                                                  # only another file, for mode 2, is left
    assert _lines(folder, "play") == [] and _lines(folder, "added")
    assert any('"A" stays off' in m and "Night Drive.wav" in m for m in log)
    stage([a])
    assert _lines(folder, "play")
    stage()                                                             # nothing added at all any more
    assert _lines(folder, "play") == []


# ---------------------------------------------------------------------------------------------------------- the page
@pytest.mark.parametrize("mk", ["jjp", "spooky", "pb"])
def test_the_page_lists_an_added_song_under_the_song_it_joins(staged, mk):
    from pinball_decryptor.webui.tabs import lights as L
    root, _folder, (a, _b), stage = staged
    stage([a])
    info = types.SimpleNamespace(duration=90.0)
    slot = types.SimpleNamespace(rel_path=REL, abs_path=str(root / REL), duration=90.0, info=info)
    audio = types.SimpleNamespace(_scan_dir=str(root), _slots=[slot], _assign={})
    page = types.SimpleNamespace(_maker_port=None, _maker_label="x", _project_folder=lambda: str(root),
                                 window=types.SimpleNamespace(service=lambda name: audio))
    for name in ("_maker_at", "_maker_files"):
        setattr(page, name, types.MethodType(getattr(L.LightsTab, name), page))
    songs, files = L.LightsTab._maker_songs(page, mk)
    assert [(s["key"], s.get("ver")) for s in songs] == [("theme", None), ("theme", "t2")]
    assert "Night Drive" in songs[1]["name"] and songs[0]["id"] != songs[1]["id"]
    assert list(files) == [ML.song_slot("theme")]


# ---------------------------------------------------------------------------------------------------------- the players
SHOW_FILE = "\n".join(
    ["light 1 0 500 BackboardLED1"] +
    [line for name, extra in [
        ("0 plain", ["song song_a"]),
        ("1 in turn", ["song song_a", "added t2 My Song.ogg", "play 0 s004.ogg"]),
        ("2 mode 2", ["song song_a", "added 2 My Song.ogg", "play 2 s004.ogg"]),
        ("3 not on the machine", ["song song_a", "added t9 Gone.ogg"]),
        ("4 no plain one", ["song song_b", "added t2 B.ogg", "play 0 s005.ogg"]),
        ("5 no song", []),
    ] for line in ["show 1 " + name] + extra + ["speakers solid 0 ff0000 000000 0 0"]] + [""])
ASK = [("se_Song_A", 1, "", 0), ("song_a", 1, "s004.ogg", 1), ("music/song_a.wav", 2, "s004.ogg", 2),
       ("song_a", 3, "s004.ogg", 1), ("song_a", 2, "s009.ogg", 0), ("song_b", 1, "", -1), ("song_b", 2, "s005.ogg", 4),
       ("song_b", 1, "s006.ogg", -1), ("x", 1, "s004.ogg", -1), ("", 1, "s004.ogg", -1)]
WANT = [a[3] for a in ASK]


@pytest.fixture
def show_file(tmp_path):
    p = tmp_path / "lights.show"
    p.write_text(SHOW_FILE, encoding="utf-8", newline="\n")
    return str(p).replace("\\", "/")


def test_the_python_player_picks_the_files_own_show(show_file):
    shows = M.PY.load(show_file)[1]
    assert [M.PY.find(shows, n, m, f) for n, m, f, _w in ASK] == WANT


def test_the_c_player_picks_the_files_own_show(show_file, tmp_path):
    cc = M.T._cc()
    asks = "".join('    printf("%%d\\n", ls_find(&ls, "%s", %d, "%s"));\n' % (n, m, f) for n, m, f, _w in ASK)
    (tmp_path / "f.c").write_text('#include "lightshow.h"\nstatic ls_t ls;\nint main(void) {\n'
                                  '    if (ls_load(&ls, "%s") != 6) return 2;\n%s'
                                  '    printf("%%d %%d\\n", ls_song(&ls, "song_b"), ls_song(&ls, "x"));\n    return 0;\n}\n'
                                  % (show_file, asks), encoding="utf-8")
    r = subprocess.run([cc, "-std=gnu17", "-Wall", "-Wextra", "-Wno-unused-function", "-Wno-unused-const-variable",
                        "-I", M.LS, "-o", str(tmp_path / "f"), str(tmp_path / "f.c")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = subprocess.run([str(tmp_path / "f")], capture_output=True, text=True, check=True).stdout.split("\n")
    assert [int(x) for x in out[:len(ASK)]] == WANT and out[len(ASK)] == "1 0"


def test_the_unity_player_picks_the_files_own_show(show_file, tmp_path):
    mcs, mono = shutil.which("mcs"), shutil.which("mono")
    if not mcs or not mono:
        pytest.skip("no Mono here (mcs, mono): Ubuntu's mono-mcs runs this")
    asks = "".join('Console.WriteLine(LsCore.Find(S, "%s", %d, "%s"));' % a[:3] for a in ASK)
    (tmp_path / "f.cs").write_text(
        "using System; using System.Collections.Generic; using System.IO; public static class Run { public static void "
        "Main(string[] a) { var L = new List<LsCore.Light>(); var S = new List<LsCore.Show>(); "
        "LsCore.Parse(File.ReadAllText(a[0]), L, S); %s } }" % asks, encoding="utf-8")
    cs = os.path.join(M.ROOT, "tools", "spooky_emu", "modes", "unity", "PadLights.cs")
    r = subprocess.run([mcs, "-nologo", "-d:LS_CORE_ONLY", "-out:" + str(tmp_path / "f.exe"), cs, str(tmp_path / "f.cs")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    out = subprocess.run([mono, str(tmp_path / "f.exe"), show_file], capture_output=True, text=True, check=True).stdout
    assert [int(x) for x in out.split()] == WANT


#: lightshow.gd on a stand-in pad_modes.gd: a stream player's song, then a game whose songs are clips of one stream
_GD = """extends SceneTree
class Leds:
	var BackboardLED1 = 3
	func disable(_a, _b, _c = null): pass
class Aud:
	var music_player = null
class Rt:
	var _Leds = Leds.new()
	var _Audio = Aud.new()
	var host := ""
	var cm_ours = null
	var clip := {}
	func plog(s): print("LOG " + s)
	func _const_of(_o, n): return 3 if n == "BackboardLED1" else -1
	func clip_song(): return clip
class Ours:
	var playing := true
	var at := 0.0
	func get_playback_position(): return at
func _init() -> void:
	var a := OS.get_cmdline_user_args()
	var LS = load(a[0])
	var all: Array = LS.parse(FileAccess.get_file_as_string(a[1]))[1]
	for q in [%s]:
		print("@", LS.find(all, [LS.key(q[0])], q[1], q[2]))
	var ls = LS.new()
	var rt = Rt.new()
	print("LOG joined ", ls.join(rt, a[1]))
	rt.clip = {"at": [1, 0, 0], "paths": ["res://song_a.ogg"]}
	ls.hear()
	ls.play("", 1, 0)
	rt.clip = {"at": [2, 0, 0], "paths": ["res://song_a.ogg"]}
	ls.hear()
	rt.cm_ours = Ours.new()
	ls.play("s004.ogg", 2, 77)
	rt.clip = {"at": [2, 0, 1], "paths": ["res://song_a.ogg"]}      # the game's clip round again under ours
	ls.hear()
	rt.cm_ours.at = 9.0
	ls.play("s004.ogg", 2, 77)
	rt.clip = {"at": [2, 1, 0], "paths": ["res://song_a_loop.ogg"]}  # and on into its loop
	ls.hear()
	ls.play("s004.ogg", 2, 77)
	rt.clip = {}
	ls.hear()                                                        # ours plays out
	ls.play("s004.ogg", 2, 77)
	print("LOG still ", ls.cur)
	rt.cm_ours = null
	ls.hear()
	ls.play("", 1, 0)
	print("LOG end ", ls.cur)
	quit(0)
"""


@pytest.mark.skipif(not sys.platform.startswith("linux") or not GODOT, reason="a Godot 4 on Linux")
def test_the_godot_player_picks_the_files_own_show_and_keeps_it(show_file, tmp_path):
    (tmp_path / "run.gd").write_text(_GD % ", ".join('["%s", %d, "%s"]' % a[:3] for a in ASK), encoding="utf-8")
    r = subprocess.run([GODOT, "--headless", "--script", str(tmp_path / "run.gd"), "--",
                        os.path.join(M.ROOT, "tools", "spooky_emu", "modes", "godot", "lightshow.gd"), show_file],
                       capture_output=True, text=True, timeout=120)
    lines = r.stdout.split("\n")
    assert [int(x[1:]) for x in lines if x.startswith("@")] == WANT, r.stdout + r.stderr
    assert "SCRIPT ERROR" not in r.stderr, r.stderr
    said = [x[4:] for x in lines if x.startswith("LOG light show \"") or x.startswith("LOG still") or x.startswith("LOG end")]
    assert said[0] == 'light show "0 plain" on: its song started (song_a)'
    assert said[1].startswith('light show "0 plain" over')
    assert said[2] == 'light show "2 mode 2" on: its song started (song_a as s004.ogg)'
    assert said[3] == "still 2" and said[4].startswith('light show "2 mode 2" over') and said[5] == "end -1"


def test_a_spooky_proc_game_plays_the_show_of_the_file_it_picked(tmp_path, monkeypatch):
    """The real runtime on a stand-in SoundController: the jukebox-free song, mode by mode; and a song the game knows
    by another name than its file's (the tab lists files)."""
    monkeypatch.setattr(SND, "CFG", "modes\t2\tStock|Loud\nset\t2\tmusic/theme.ogg\ts010.ogg\n"
                                    "turn\tmusic/score_1.ogg\ts011.ogg\n")
    env = SND._setup(tmp_path, monkeypatch)
    P, snd = env.P, env.snd
    snd.register_music("main-play", "/game/music/score_1.ogg")
    (env.mode / "lights.show").write_text("\n".join(["light 1 0 500 BackboardLED1"] + [
        "show 1 %s\nsong %s\nspeakers solid 0 ff0000 000000 0 0" % s for s in [
            ("plain", "theme"), ("loud", "theme\nadded 2 A.ogg\nplay 2 s010.ogg"), ("score", "score_1"),
            ("turned", "score_1\nadded t2 B.ogg\nplay 0 s011.ogg")]]) + "\n")
    leds = types.SimpleNamespace(BackboardLED1=types.SimpleNamespace(name="BackboardLED1"))
    ctl = types.SimpleNamespace(enable=lambda *a, **k: None, disable=lambda *a, **k: None)
    game = types.SimpleNamespace(sound=snd, leds=leds, LEDs=ctl, tick=lambda: None)
    pl = P.make_lights(game, str(env.mode))
    assert pl is not None, env.lines
    if not pl.leds:
        pl.resolve()
    if pl.snd is None:
        pl.hook()

    def on(key):
        snd.play_music(key)
        return pl.shows[pl.cur].name if pl.cur >= 0 else ""
    assert on("theme") == "plain"
    P.SND["mode"] = 2
    assert on("theme") == "loud"
    P.SND["mode"] = 1
    assert on("theme") == "plain"
    assert [on("main-play"), on("main-play"), on("main-play")] == ["score", "turned", "score"]
    assert not [x for x in env.lines if "failed" in x or "has no music" in x]


def test_shows_follow_the_files_name_with_no_added_sounds_at_all(tmp_path, monkeypatch):
    monkeypatch.setattr(SND, "CFG", "")
    P = SND._load("pad2639_proc", SND.PROC)
    monkeypatch.setattr(P, "log", lambda s, *a: None)
    cls = SND._controller()
    pg = types.ModuleType("procgame")
    pg.sound = types.SimpleNamespace(SoundController=cls)
    monkeypatch.setitem(sys.modules, "procgame", pg)
    monkeypatch.setitem(sys.modules, "procgame.sound", pg.sound)
    (tmp_path / "lights.show").write_text("")
    play = cls.play_music
    P.hook_sounds(str(tmp_path))
    snd = cls()
    snd.register_music("main-play", "/game/music/score_1.ogg")
    assert P.SND["paths"] == {"main-play": "/game/music/score_1.ogg"} and cls.play_music is play
