"""PAD-2754: the Sound and video log on every maker with an emulator.

The file a game's hook writes, the helper that follows it, what the app keeps, and the rows made of it.
"""
import io
import json
import os
import re
import sys
import types
import wave

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "ap_emu"))

import playtail  # noqa: E402

from pinball_decryptor.core import play_log  # noqa: E402
from pinball_decryptor.webui import emulate_playlog as EP  # noqa: E402

JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs")


def _text(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


def _wav(path, secs=1.0):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * int(8000 * secs))


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "proj"
    _wav(str(p / "audio" / "sfx" / "bell.wav"), 1.5)
    _wav(str(p / "audio" / "a" / "hit.wav"))
    _wav(str(p / "audio" / "b" / "hit.wav"))
    (p / "video").mkdir()
    (p / "video" / "intro.mp4").write_bytes(b"x")
    return str(p)


# -- names -----------------------------------------------------------------
def test_a_path_the_game_opened_finds_the_project_file(project):
    f = play_log.Files(project)
    assert f.find("sound", "/game/assets/sound/sfx/BELL.ogg") == ("audio/sfx/bell.wav", False)
    assert f.find("sound", "C:\\g\\b\\hit.wav") == ("audio/b/hit.wav", False)
    assert f.find("sound", "hit.wav") == ("", True)          # two files of that name: neither is guessed
    assert f.find("video", "/x/intro.mp4") == ("video/intro.mp4", False)
    assert f.find("video", "/x/bell.mp4") == ("", False)     # a sound's file never names a clip


def test_rows_say_what_played(project, tmp_path):
    path = str(tmp_path / "played.jsonl")
    with open(path, "w", encoding="utf-8") as f:
        for ev in ({"t": 100.0, "k": "sound", "f": "sfx/bell.ogg", "ch": 2},
                   {"t": 101.0, "k": "music", "f": "zz/theme.ogg", "loop": 1},
                   {"t": 102.0, "k": "video", "f": "intro.mp4"},
                   {"t": 103.0, "k": "nonsense", "f": "x"}):
            f.write(json.dumps(ev) + "\n")
    lg = play_log.MakerLog(path, play_log.Files(project))
    assert lg.poll()
    bell, song, clip = lg.rows
    assert (bell["name"], bell["rel"], bell["secs"], bell["kind"]) == ("bell", "audio/sfx/bell.wav", 1.5, "sound")
    assert song["name"] == "theme" and song["rel"] == "" and song["loop"] and song["song"]
    assert "The Audio tab has no file for it." in song["tip"]
    assert clip["kind"] == "video" and clip["rel"] == "video/intro.mp4"
    assert not any(r.get("replaced") for r in lg.rows)


def test_numbers_go_on_over_a_new_run(project, tmp_path):
    path = str(tmp_path / "played.jsonl")
    line = json.dumps({"t": 1.0, "k": "sound", "f": "bell.wav"}) + "\n"
    with open(path, "w") as f:
        f.write(line * 3)
    lg = play_log.MakerLog(path, play_log.Files(project))
    lg.poll()
    os.remove(path)
    with open(path, "w") as f:
        f.write(line)
    lg.poll()
    assert [r["i"] for r in lg.rows] == [3]                  # an open page asks for rows after 2
    after = play_log.MakerLog(path, play_log.Files(project), carry=lg)
    after.poll()
    assert after.rows[0]["i"] > 3


def test_a_game_that_cannot_be_listened_to_says_why(project, tmp_path):
    path = str(tmp_path / "played.jsonl")
    with open(path, "w") as f:
        f.write(json.dumps({"t": 1.0, "log": "off", "why": "This game is not one the log knows."}) + "\n")
    lg = play_log.MakerLog(path, play_log.Files(project))
    lg.poll()
    assert lg.status == "off" and lg.note == "This game is not one the log knows."


# -- the helper beside the game ----------------------------------------------
def test_the_helper_numbers_lines_and_says_a_pause(tmp_path, monkeypatch):
    rig = tmp_path / "rig3"
    rig.mkdir()
    said = []
    now = [1000.0]
    f = playtail.Follow([str(rig)], said.append, clock=lambda: now[0])
    f.look()
    assert said == []
    log = rig / "played.jsonl"
    log.write_text(json.dumps({"s": 998.0, "k": "sound", "f": "a"}) + "\n" + '{"s": 999')
    monkeypatch.setattr(playtail, "frozen", lambda d: False)
    f.look()
    assert [(e["f"], e["n"], e["ago"]) for e in said] == [("a", 1, 2.0)]
    with open(log, "a") as h:                                 # the half line is finished later
        h.write('.0, "k": "sound", "f": "b"}\nbroken\n')
    f.look()
    assert [e["f"] for e in said] == ["a", "b"] and said[1]["n"] == 2 and said[1]["run"] == said[0]["run"]
    monkeypatch.setattr(playtail, "frozen", lambda d: True)
    f.look()
    f.look()
    assert said[2:] == [{"paused": True, "ago": 0}]


def test_what_the_app_keeps_has_no_line_twice(tmp_path):
    path = str(tmp_path / "played_emulate_ap_0.jsonl")

    class Proc:
        stdin = stdout = io.BytesIO()

    def raw(run, n, f):
        return (json.dumps({"k": "sound", "f": f, "run": run, "n": n, "ago": 1.0}) + "\n").encode()
    k = EP.Keep(Proc(), path)
    k.line(raw("r1", 1, "a"), now=50.0)
    k.line(raw("r1", 2, "b"), now=51.0)
    k = EP.Keep(Proc(), path)                                # the app was closed and opened: the helper tells it all again
    for n, f in ((1, "a"), (2, "b"), (3, "c")):
        k.line(raw("r1", n, f), now=60.0)
    evs = [json.loads(x) for x in _text(path).splitlines()]
    assert [e["f"] for e in evs] == ["a", "b", "c"] and evs[0]["t"] == 49.0
    k.line(raw("r2", 1, "z"), now=70.0)
    assert [json.loads(x)["f"] for x in _text(path).splitlines()] == ["z"]


# -- the tabs ------------------------------------------------------------------
def test_every_tab_with_a_log_has_its_card_and_a_page():
    for ns in EP.TABS:
        if ns in ("emulate", "emulate_pedretti", "emulate_pinball2000"):   # its own row; the last two are emulate_cgc.js
            continue
        assert "LogCard" in _text(JS, ns + ".js"), ns
    page = _text(JS, "emulate_log.js")
    allowed = re.search(r"emulate[a-z_0-9|()\[\]?]*", page)
    assert allowed and "got.clips === false" in page


def test_the_log_is_asked_for_only_by_a_tab_that_has_it():
    class T(EP.PlayLogMixin):
        pass
    t = T.__new__(T)
    assert t._plog_env() == []
    t.PLAYLOG = "ap"
    assert t._plog_env() == ["PAD_PLAYLOG=1"]
    assert isinstance(EP.resolver_for("ap", ""), play_log.Files)
    assert type(EP.resolver_for("ap:no_such", "")) is play_log.Files


# ---- Spike 3 ------------------------------------------------------------------------------------------------------
def test_a_spike3_start_gets_the_64_bit_stage_and_names_its_files_by_its_own_rig(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import mode_runtime as MR
    from pinball_decryptor.plugins.stern import spike3_card
    from pinball_decryptor.webui import emulate_log as ELW
    said = []

    class Tab(ELW.EmulateLogMixin):
        _elog_rig = 1

        def _log(self, line):
            said.append(line)

    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(spike3_card, "card_title", lambda card: ("fallout_le", "0.83.0"))
    stage = Tab()._elog_stage3("card.raw")
    assert os.path.basename(stage) == "pad_soundlog_stage_1"
    so = [f for f in os.listdir(stage) if f.endswith(".so")]
    with open(os.path.join(stage, so[0]), "rb") as f, open(MR.prebuilt_object("a64"), "rb") as g:
        assert f.read() == g.read()
    with open(os.path.join(stage, "game.port"), "rb") as f, \
            open(MR.port_file("fallout_le", "0.83", "a64"), "rb") as g:
        assert f.read() == g.read()
    monkeypatch.setattr(spike3_card, "card_title", lambda card: ("some_title", "9.9"))
    assert Tab()._elog_stage3("card.raw") is None and "no port for some_title" in said[-1]


def test_the_spike3_rig_reads_the_stage_by_the_names_the_app_gives_it():
    """The app's folder, the launcher's option and what s3run.sh copies out of it are one contract."""
    from pinball_decryptor.plugins.stern import mode_tryit as MT
    with open(os.path.join(ROOT, "tools", "spike3_emu", "s3run.sh"), encoding="utf-8") as f:
        run = f.read()
    with open(os.path.join(ROOT, "tools", "spike3_emu", "s3launch.sh"), encoding="utf-8") as f:
        assert "--soundlog) export PAD_S3_SOUNDLOG=" in f.read()
    block = run[run.index('if [ -n "${PAD_S3_SOUNDLOG:-}" ]'):run.index("# PAD-1796: PAD_S3_REC=<host")]
    assert "$PAD_S3_SOUNDLOG/%s" % MT.OBJECT_NAME in block and "$PAD_S3_SOUNDLOG/%s" % MT.PORT_NAME in block
    # before the preload list is used, after the card's own modes were looked at
    assert run.index("PAD_S3_MODE_SO:+not }preloaded") < run.index(block) < run.index("PAD_S3_PRELOAD_FRONT")


def test_a_spike3_clip_is_named_from_the_same_map_as_a_spike2_one():
    sys.path.insert(0, os.path.join(ROOT, "tools", "spike2_emu"))
    import clipwatch
    names = {"./assets/lcd/a/7.asset": ["video/intro.mp4", "intro"]}
    for path in ("./assets/lcd/a/7.asset", "/games/fallout_le/assets/lcd/a/7.asset",
                 "/games/pad/img2/fallout_le/assets/lcd/a/7.asset"):
        assert clipwatch.named(names, path) == ["video/intro.mp4", "intro"]
    assert clipwatch.named(names, "/games/fallout_le/assets/lcd/b/7.asset") is None


# ---- Spooky and Barrels of Fun ---------------------------------------------------------------------------------------
def _names(maker, project, rels, mfr=None):
    for rel in rels:
        path = os.path.join(project, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _wav(path)
    import importlib
    cls = importlib.import_module("pinball_decryptor.plugins.%s.play_names" % maker).Names
    names = cls("")
    for rel in rels:
        names._stem.setdefault(("sound", os.path.splitext(rel.rsplit("/", 1)[-1])[0].lower()), []).append(rel)
    return names


def test_a_looney_sound_is_found_under_the_engine_copys_name(tmp_path):
    import hashlib
    res = "res://assets/sounds/sfx/Zip_hb5.wav"
    rel = "_extracted_assets/audio/Zip_hb5.wav-%s.wav" % hashlib.md5(res.encode()).hexdigest()
    other = "_extracted_assets/audio/Zip_hb5.wav-%s.wav" % hashlib.md5(b"res://other/Zip_hb5.wav").hexdigest()
    got = _names("spooky", str(tmp_path), [other, rel]).resolve("sound", {"f": res})
    assert (got["rel"], got["name"]) == (rel, "Zip_hb5")


def test_a_beetlejuice_sound_is_found_without_the_word_the_game_puts_in_front(tmp_path):
    names = _names("spooky", str(tmp_path), ["a/audio/pop_3.wav", "a/audio/sfx_bell.wav", "a/audio/bell.wav"])
    assert names.find("sound", "/audio/sfx_pop_3") == ("a/audio/pop_3.wav", False)
    assert names.find("sound", "/audio/sfx_bell") == ("a/audio/sfx_bell.wav", False)      # its own name comes first
    assert names.find("sound", "/audio/sfx_gone") == ("", False)


def test_a_bof_sound_is_found_by_its_res_path(tmp_path):
    from pinball_decryptor.plugins.bof.play_names import Names

    class Maker:
        def game_paths(self, project):
            return {"audio/hit-0a1b2c.wav": "assets/Sounds/hit.wav", "audio/hit-ffffff.wav": "assets/voice/hit.wav"}
    names = Names(str(tmp_path), None)
    names._res = {res.lower(): rel for rel, res in Maker().game_paths("").items()}
    got = names.resolve("sound", {"f": "res://assets/voice/hit.wav"})
    assert (got["rel"], got["name"]) == ("audio/hit-ffffff.wav", "hit")


@pytest.mark.parametrize("maker,folder", [("cgc", "new_audio"), ("pedretti", "sounds")])
def test_a_library_sound_is_found_by_its_number(maker, folder, monkeypatch):
    """Cactus Canyon's and Arabian Nights' projects put the number in front of a recording's name."""
    import importlib
    Names = importlib.import_module("pinball_decryptor.plugins.%s.play_names" % maker).Names
    rels = [folder + "/0012_bart laughs.wav", folder + "/0013_shot.wav", "other/0012_bart laughs.wav"]
    monkeypatch.setattr(Names, "_rels", lambda self: [("sound", rel) for rel in rels])
    names = Names("")
    got = names.resolve("sound", {"f": "bart laughs.wav", "id": 12})
    assert (got["rel"], got["name"]) == (folder + "/0012_bart laughs.wav", "bart laughs")


def test_a_pulp_fiction_sound_is_found_by_its_place_in_the_bank(tmp_path):
    from pinball_decryptor.plugins.cgc.play_names import Names
    bank = tmp_path / "data" / "pfspeech"
    bank.mkdir(parents=True)
    (bank / "pfspeech.manifest.json").write_text(json.dumps({"buffers": [
        {"bnk_offset_hex": "0x10", "compressed_size_bytes": 16, "wav_filename": "jules.wav"},
        {"bnk_offset_hex": "0x20", "compressed_size_bytes": 16, "wav_filename": "vincent.wav"}]}))
    names = Names(str(tmp_path), None)
    asked = []
    names.find = lambda kind, path: asked.append(path) or ("", False)
    for at in (0x10, 0x1f, 0x20, 0x30):
        names.resolve("sound", {"f": "data/pfspeech.bnk", "at": at})
    assert [p.rsplit("/", 1)[-1] for p in asked] == ["jules.wav", "jules.wav", "vincent.wav", "pfspeech.bnk"]


def test_chicago_gamings_listener_is_the_one_its_source_makes():
    import hashlib
    src = (_text("tools", "cgc_emu", "cgc_playlog.c") + _text("tools", "ap_emu", "padplaylog.c")).replace("\r", "")
    assert hashlib.sha256(src.encode("utf-8")).hexdigest() == _text("tools", "cgc_emu", "cgc_playlog.sha256").split()[0]


def test_a_chicago_gaming_save_from_before_the_log_says_so():
    run = _text("tools", "cgc_emu", "run_game.sh")
    assert "This save was made without the log" in run
    # a save keeps the listener, under the name the launcher looks for it by
    assert " playlog " in re.search(r"\$\(ls -d (.*) 2>", _text("tools", "cgc_emu", "cgcsavestate.sh")).group(0)
    assert 'rigfiles.tar" playlog/cgc_playlog.so' in run
    # and a saved boot made with the log switched the other way is not used
    assert '"playlog"' in _text("tools", "cgc_emu", "cgcwarm.py")


def _hooks(tmp_path, monkeypatch):
    sys.path.insert(0, os.path.join(ROOT, "tools", "proc_modes"))
    import importlib
    log = tmp_path / "played.jsonl"
    log.write_text("")
    monkeypatch.setenv("PAD_PLAYLOG_FILE", str(log))
    import padplaylog
    mod = importlib.reload(padplaylog)
    return mod, lambda: [json.loads(x) for x in log.read_text().splitlines()]


def test_an_older_procgames_clip_is_told_once_a_play(tmp_path, monkeypatch):
    hook, lines = _hooks(tmp_path, monkeypatch)

    class Movie:
        def __init__(self, filename):
            self.filename = filename

    class MovieLayer:
        def __init__(self, movie=None, repeat=False):
            self.movie, self.repeat, self.frame_pointer = movie, repeat, 0

        def next_frame(self):
            self.frame_pointer += 1

        def reset(self):
            self.frame_pointer = 0
    layers, movie = type(sys)("layers"), type(sys)("movie")
    layers.MovieLayer, movie.Movie = MovieLayer, Movie
    hook.hook_movies(layers, movie)
    clip = MovieLayer(Movie("dmd/intro.webm"))
    for _ in range(3):
        clip.next_frame()
    assert [(e["k"], os.path.basename(e["f"])) for e in lines()] == [("video", "intro.webm")]
    clip.reset()
    clip.next_frame()
    assert len(lines()) == 2


def test_alices_clips_are_told_by_their_file(tmp_path, monkeypatch):
    hook, lines = _hooks(tmp_path, monkeypatch)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "asset_list.json").write_text(json.dumps([{"key": "lab", "file": "rooms/lab.webm"}]))
    monkeypatch.chdir(tmp_path)

    class Client:
        sent = []

        def quick_video(self, animation, loop=False):
            self.sent.append(animation)
            return 7
    hook.hook_alice(Client)
    hook.hook_alice(Client)                                     # twice in is still one line a clip
    assert Client().quick_video("lab", loop=True) == 7 and Client.sent == ["lab"]
    (ev,) = lines()
    assert ev["k"] == "video" and ev["f"].replace("\\", "/").endswith("assets/dmd/rooms/lab.webm") and ev["loop"] == 1


def test_a_pinheck_window_says_what_it_started_only_when_asked():
    import pinball_decryptor.webui.emulate_spooky_core as spk
    assert "--play-log" not in spk.pinheck_cmd(["py"], "g.zip", "ctl", None)
    assert "--play-log" in spk.pinheck_cmd(["py"], "g.zip", "ctl", None, True)
    sys.path.insert(0, os.path.join(ROOT, "tools", "pinheck_emu"))
    import audio
    snd = audio.Clip("SFX/A.WAV", [0], 1, False, "D/SFX/A.WAV")
    assert snd.path == "D/SFX/A.WAV"


def test_what_a_pinheck_game_plays_reaches_the_list(tmp_path):
    keep = EP.Keep(None, str(tmp_path / "played.jsonl"))
    keep.line(json.dumps({"s": 5.0, "k": "video", "f": "DMD/A.VID"}).encode())
    lg = play_log.MakerLog(str(tmp_path / "played.jsonl"), play_log.Files(""))
    lg.poll()
    assert [(r["name"], r["kind"]) for r in lg.rows] == [("A", "video")]


def test_the_launchers_stay_stock_without_the_log():
    """Every launcher empties the rig's list and hooks the game only through playlog.sh, which does nothing unasked."""
    for rig in ("ap_emu", "spooky_emu", "spooky_emu/proc", "bof_emu", "pb_emu", "pbio_emu", "dp_emu", "cgc_emu",
                "cgcpf_emu", "pedretti_emu", "p2k_emu"):
        text = _text("tools", *(rig.split("/") + ["run_game.sh"]))
        assert "playlog.sh" in text and "playlog_begin" in text and "PLAYLOG_ENV" in text, rig
    sh = _text("tools", "ap_emu", "playlog.sh")
    begin = sh[sh.index("playlog_begin() {"):]
    assert begin.index('[ "${PAD_PLAYLOG:-0}" = 1 ] || return 0') < begin.index('PLAYLOG_ENV="PAD_')
    spooky = _text("tools", "spooky_emu", "run_game.sh")
    assert '[ "$ENGINE" != godot ] && [ -n "$PLAYLOG_ENV" ]' in spooky


def test_lebowskis_sounds_and_clips_are_told_once_a_play(tmp_path, monkeypatch):
    """The game hands pygame a sound's bytes, keeps a song going by queueing it again, and steps its clips itself."""
    hook, lines = _hooks(tmp_path, monkeypatch)

    class Sound:
        def __init__(self, src):
            self.src = src

    class Channel:
        def __init__(self):
            self.now = self.then = None

        def get_sound(self):
            return self.now

        def get_queue(self):
            return self.then

        def play(self, sound, *a, **k):
            self.now = sound

        def queue(self, sound):
            if self.now is None:
                self.now = sound
            else:
                self.then = sound
    chan = Channel()
    mixer = types.ModuleType("pygame.mixer")
    mixer.Sound, mixer.Channel, mixer.find_channel = Sound, lambda n: chan, lambda *a: chan
    mixer.music = types.SimpleNamespace(load=lambda *a: None, play=lambda *a: None)
    pygame = types.ModuleType("pygame")
    pygame.mixer = mixer

    class SoundController:
        def __init__(self):
            self.sounds = {}

        def register_sound(self, key, path):
            self.sounds.setdefault(key, []).append(mixer.Sound(b"RIFF"))

    class Sequence:
        path, anim_name = "assets/sequences/intro/", "intro.cdmd"

        def __init__(self):
            self.frame_pointer, self.animation = 0, types.SimpleNamespace(frames=[1, 2, 3])

        def next_frame(self):
            self.frame_pointer += 1
    dp, sc, seq = (types.ModuleType(n) for n in ("dp", "dp.sound_controller", "dp.sequence"))
    sc.SoundController, seq.Sequence, dp.sound_controller, dp.sequence = SoundController, Sequence, sc, seq
    for m in (pygame, mixer, dp, sc, seq):
        monkeypatch.setitem(sys.modules, m.__name__, m)
    said = []
    hook.hook_dp(said.append)
    assert said == ["play log: sounds, clips"]
    game = sc.SoundController()
    game.register_sound("song", "assets/music/song/song.wav")
    (song,) = game.sounds["song"]
    for _ in range(4):
        mixer.Channel(1).queue(song)
    clip = seq.Sequence()
    for _ in range(3):
        clip.next_frame()
    assert [(e["k"], os.path.basename(e["f"])) for e in lines()] == [("music", "song.wav"), ("video", "intro.cdmd")]


def test_the_listener_knows_the_ways_a_clip_is_opened():
    c = _text("tools", "ap_emu", "padplaylog.c")
    assert "gst_object_get_parent" in c and "forget(" in c              # a file set late, an address used again
    assert "int av_read_frame(" in c and "RTLD_NOLOAD" in c              # Alice, and a plug-in's own FFmpeg
    for so in ("padplaylog.so", "padplaylog_unity.so"):
        assert os.path.isfile(os.path.join(ROOT, "tools", "ap_emu", "prebuilt", so))


def test_the_unity_listener_hands_the_engine_its_own_lookup():
    """dlsym is wrapped in the Unity build alone, and its last call keeps the caller's return address (RTLD_NEXT)."""
    c = _text("tools", "ap_emu", "padplaylog.c")
    at = c.index("#ifdef PAD_UNITY")
    unity = c[at:c.index("#else", at)]
    assert "void *dlsym(" in unity and c.count("void *dlsym(") == 1
    assert unity.rstrip().endswith("return real_dlsym(handle, name);\n}")
    assert "-DPAD_UNITY" in _text("tools", "ap_emu", "build_prebuilt.sh")


def test_a_run_that_can_be_saved_has_the_log_too():
    """box.sh copies only the tools it is told of: without these the launchers' playlog lines find nothing there."""
    rigs = _text("tools", "xbox_emu", "boxrigs.sh")
    for f in ("playlog.sh", "padplaylog.c", "pad_playlog.gd", "prebuilt"):
        assert " ap_emu/" + f in rigs and os.path.exists(os.path.join(ROOT, "tools", "ap_emu", f)), f
    assert " spike2_emu/prebuilt.sh" in rigs
    # a saved game's list is not this run's, and a save from a run without one says so
    load = _text("tools", "xbox_emu", "boxload.sh")
    assert "--exclude=played.jsonl" in load and "This save was made without the log" in load
    from pinball_decryptor.webui.box_saves import BoxSavesMixin
    import inspect
    assert "self._plog_env()" in inspect.getsource(BoxSavesMixin._slots_cmd)


# -- Stern Spike 1 ---------------------------------------------------------
def _s1(monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(ROOT, "tools", "spike1_emu"))
    import s1heard
    return s1heard


def test_the_spike1_listener_is_the_one_its_source_makes(monkeypatch):
    import hashlib
    heard = _s1(monkeypatch)
    with open(os.path.join(ROOT, "tools", "spike1_emu", "s1heard.c"), "rb") as f:
        assert hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest() == heard.SOURCE, \
            "run: python tools/spike1_emu/s1heard.py build"
    assert len(heard._code()) > 500


def _program(heard, spare):
    """A program of 0x10000 bytes: two callers of the routine a sound's place goes through."""
    import struct
    text = bytearray(0x400)

    def bl(at, to):
        struct.pack_into("<I", text, at - 0x8000, 0xEB000000 | (((to - at - 8) >> 2) & 0xFFFFFF))
    bl(0x8110, 0x8000)                      # the play step
    bl(0x8210, 0x8000)                      # a font reader
    names = [(heard.PLACE, 0x8000, 40), (heard.STARTS[0], 0x8100, 0x80), ("font", 0x8200, 0x80)]
    strtab, syms = b"\0", bytes(16)
    for name, at, size in names:
        syms += struct.pack("<IIIBBH", len(strtab), at, size, 0x12, 0, 1)
        strtab += name.encode() + b"\0"
    at = 0x400
    shoff = at + len(syms) + len(strtab)
    head = struct.pack("<16sHHIIIIIHHHHHH", b"\x7fELF\x01\x01\x01" + bytes(9), 2, 40, 1, 0x8000, 52, shoff, 0, 52, 32, 2,
                       40, 4, 0)
    load = struct.pack("<8I", 1, 0, 0x8000, 0x8000, 0x400, 0x400, 5, 0x8000)
    other = struct.pack("<8I", spare, 0, 0, 0, 0, 0, 6, 4)
    body = bytearray(text)
    body = bytearray(head + load + other).ljust(0x100, b"\0") + body[0x100:]
    sec = bytes(40) + struct.pack("<10I", 0, 1, 6, 0x8000, 0, 0x400, 0, 0, 4, 0) + \
        struct.pack("<10I", 0, 2, 0, 0, at, len(syms), 3, 0, 4, 16) + \
        struct.pack("<10I", 0, 3, 0, 0, at + len(syms), len(strtab), 0, 0, 1, 0)
    return bytes(body) + syms + strtab + sec


@pytest.mark.parametrize("spare", [0x6474E551, 4])
def test_only_the_step_that_plays_goes_through_the_spike1_listener(spare, monkeypatch):
    import struct
    heard = _s1(monkeypatch)
    raw = _program(heard, spare)
    new = heard.put(raw)
    assert new[0x210:0x214] == raw[0x210:0x214] and new[0x110:0x114] != raw[0x110:0x114]
    seg = heard._headers(new)[1]
    d = struct.unpack_from("<I", new, 0x110)[0] & 0xFFFFFF
    assert seg[1] == 1 and 0x8110 + 8 + d * 4 == seg[3]
    assert struct.unpack_from("<I", new, seg[2] + 12)[0] == 0x8000      # which goes on to the game's own
    assert heard.put(new) is new                                        # never twice
    with pytest.raises(ValueError):
        heard.put(_program(heard, 7))                                   # no header to spare


def test_a_spike1_recording_is_named_by_its_place_and_found_by_its_number(tmp_path, monkeypatch):
    (tmp_path / "played.jsonl").write_text(
        '{"s": 5, "k": "sound", "f": "image.bin", "at": 77}\n{"s": 6, "k": "sound", "f": "image.bin", "at": 78}\n')
    (tmp_path / "played.map.json").write_text('{"77": "idx0021-t2.wav"}')
    monkeypatch.setenv("S1_WORK", str(tmp_path))
    said = []
    playtail.Follow(playtail.folders("spike1", 0), said.append, lambda: 7.0).look()
    assert [e["f"] for e in said] == ["idx0021-t2.wav", "image.bin"]
    from pinball_decryptor.plugins.stern.play_names1 import Names
    rels = ["audio/idx0021.wav", "audio/idx0021-t2 - winter is coming.wav", "audio/idx0191 - VOfx_OP_robot.wav"]
    monkeypatch.setattr(Names, "_rels", lambda self: [("sound", r) for r in rels])
    names = Names(str(tmp_path))
    assert names.resolve("sound", said[0])["rel"] == "audio/idx0021-t2 - winter is coming.wav"
    assert names.resolve("sound", {"f": "image.bin", "id": 191})["name"] == "idx0191 - VOfx_OP_robot"
    assert names.resolve("sound", {"f": "image.bin", "id": 7}) == {"name": "idx0007", "rel": ""}


# ---- Jersey Jack ---------------------------------------------------------------------------------------------------
@pytest.fixture
def jjpplays(monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(ROOT, "tools", "jjp_emu"))
    import jjpplays
    return jjpplays


def _jjp_file(root, rel, plain, game, front, back):
    """*plain* as the game keeps it on its disk: front padding and the older cipher, or both ends and the newer one."""
    from pinball_decryptor.plugins.jjp import crypto, crypto_v3
    body = b"\0" * front + plain + b"\0" * back
    if back:
        p, body = crypto_v3._seeded_prng(rel, game), bytearray(body)
        crypto_v3._unshuffle(body, front)                       # its own undoing
        body = bytes(body)
    else:
        p = crypto.PRNG()
        p.set_seeds_for_crypto(rel)
    at = root + rel
    os.makedirs(os.path.dirname(at), exist_ok=True)
    with open(at, "wb") as f:
        f.write(crypto.xor_keystream(body, p))


def _riff(n, seed):
    return b"RIFF" + (n - 8).to_bytes(4, "little") + b"WAVEfmt " + bytes((i * seed) % 251 for i in range(n - 16))


def test_a_jersey_jack_sound_played_from_memory_is_named_from_the_running_game(tmp_path, jjpplays):
    root = str(tmp_path)
    a, b = _riff(9000, 7), _riff(9000, 11)                     # the same length: only the contents tell them apart
    base = "/jjpe/gen1/GunsNRoses/edata/sound/"
    _jjp_file(root, base + "fx/a.wav", a, "GunsNRoses", 300, 0)
    _jjp_file(root, base + "music/b.wav", b, "GunsNRoses", 300, 0)
    plays = jjpplays.Plays(root)
    told = lambda d: {"k": "sound", "f": "/mem:%d:%016x" % (len(d), jjpplays.fnv(d[:4096]))}
    assert jjpplays.line(plays, told(a)) == {"k": "sound", "f": base + "fx/a.wav"}
    assert jjpplays.line(plays, told(b)) == {"k": "music", "f": base + "music/b.wav"}
    assert jjpplays.line(plays, told(_riff(9000, 13))) == {"k": "sound"}      # none of its files: no made-up name
    assert jjpplays.line(plays, {"k": "video", "f": "/jjpe/x.webm"}) == {"k": "video", "f": "/jjpe/x.webm"}


def test_the_newer_jersey_jack_cipher_is_named_too(tmp_path, jjpplays):
    d = _riff(9000, 7)
    rel = "/jjpe/gen1/Sonic/edata/sound/fx/ring.wav"
    _jjp_file(str(tmp_path), rel, d, "Sonic", 120, 64)
    assert jjpplays.Plays(str(tmp_path)).name("/mem:%d:%016x" % (len(d), jjpplays.fnv(d[:4096]))) == rel


def test_the_helper_names_lines_as_it_passes_them_on(tmp_path):
    (tmp_path / "played.jsonl").write_text(json.dumps({"s": 1.0, "k": "sound", "f": "/mem:1:2"}) + "\n")
    said = []
    playtail.Follow([str(tmp_path)], said.append, named=lambda _run, ev: dict(ev, f="/x.wav")).look()
    assert said[0]["f"] == "/x.wav"


def test_a_jersey_jack_game_gets_the_listener_only_when_asked():
    sh = _text("tools", "jjp_emu", "run_game.sh")
    block = sh[sh.index("THE SOUND AND VIDEO LOG"):sh.index("padspeed\"", sh.index("THE SOUND AND VIDEO LOG"))]
    assert "playlog_begin" in block and "playlog_off" in block
    assert block.index('PAD_PLAYLOG:-0}" = 1') < block.index("playlog_begin")
    # last in the list, after the modes runtime, so a clip a mode changes is listed as what really plays
    assert sh.index('[ -z "${PAD_PLAYLOG_FILE:-}" ] || export LD_PRELOAD') > sh.index('\'"$MODS_ENV"\'')


# ---- Stern SAM ----------------------------------------------------------------------------------------------------
def _sam_game():
    """A game file with the one step the listener looks for, a sound table of two effects, and its checksums."""
    import struct
    from pinball_decryptor.plugins.pinmame_classic import sam_play_log as L
    d = bytearray(b"\xff" * 0x200000)
    d[:0x80000] = b"\0" * 0x80000
    struct.pack_into("<8I", d, 0x26590, L.PUSH, L.MOV, L.LDR | 0x74, 0xE4D3E001, 0xE35E0007, 0xE3C034FF, 0xE2833512,
                     0xE1A0F00E)
    return d, L


def test_a_sam_game_sends_what_it_plays_out_of_its_port(monkeypatch):
    import struct
    d, L = _sam_game()
    assert L.find(d) == 0x26590
    was = bytes(d)
    monkeypatch.setattr(L.sam_sound, "fix_checksums", lambda image, changes, trailer: seen.append(changes))
    seen = []
    L.patch(d)
    jump, to = struct.unpack_from("<2I", d, 0x26590)
    at = to - L.F.FLASH
    assert jump == L.F.JUMP and was[at:at + 4 * len(L.STUB)] == b"\xff" * (4 * len(L.STUB))
    code = struct.unpack_from("<%dI" % len(L.STUB), d, at)
    assert code[1] & 0xFFF == 0x74 and code[L.BACK] == 0x26590 + 8 and code[24:26] == (L.PUSH, L.MOV)
    for i, w in enumerate(code[:L.BACK]):                                  # every jump stays inside the piece
        if w & 0x0E000000 == 0x0A000000:
            off = (w & 0xFFFFFF) - ((w & 0x800000) << 1)
            assert i + 2 + off in (15, 27, 28, 33, 35), i
    assert sum(delta for _a, _b, delta in seen[0]) == sum(d) - sum(was)
    two = bytearray(was)
    two[0x30000:0x30020] = was[0x26590:0x265B0]
    with pytest.raises(L.F.NotFound):
        L.find(two)


def _heard(monkeypatch, songs=()):
    from pinball_decryptor.plugins.pinmame_classic import sam_play_log as L
    S = L.sam_sound
    samples = [S.Sample(0x1000 * (i + 1), n, 2, 2) for i, n in enumerate((6000, 12000 * 30, 12000, 12000, 12000))]
    bank = S.SoundBank("v18", 0, 0, samples)
    monkeypatch.setattr(S, "read_bank", lambda data: bank)
    monkeypatch.setattr(S, "songs", lambda data, b: list(songs))
    now = [0.0]
    return L.Heard(b"", now=lambda: now[0]), now, L


def _sent(L, voice, off):
    import struct
    five = bytes([voice]) + struct.pack("<I", L.sam_sound.bank_pointer(off))
    return L.MARK + five + bytes([sum(five) & 0xFF])


def test_sam_lines_are_read_whole_from_among_the_games_own_printing(monkeypatch):
    h, _now, L = _heard(monkeypatch)
    wire = b"OK\r\n" + _sent(L, 3, 0x1000) + L.MARK + b"junk.." + _sent(L, 1, 0x9999000) + _sent(L, 2, 0x3000)
    got = [ev for i in range(len(wire)) for ev in h.feed(wire[i:i + 1])]
    assert got == [{"k": "sound", "id": 0, "ch": 3}, {"k": "sound", "id": 2, "ch": 2}]


def test_sam_music_going_round_and_a_song_in_pieces_are_one_line(monkeypatch):
    from pinball_decryptor.plugins.pinmame_classic.sam_sound import Song
    h, now, L = _heard(monkeypatch, [Song(77, (2, 3, 4))])
    assert len(h.feed(_sent(L, 0, 0x2000))) == 1
    now[0] = 30.0                                                          # the same 30 s again as it ends
    assert h.feed(_sent(L, 0, 0x2000)) == []
    now[0] = 100.0                                                         # and started again later: a line
    assert len(h.feed(_sent(L, 0, 0x2000))) == 1
    assert len(h.feed(_sent(L, 3, 0x1000))) == len(h.feed(_sent(L, 3, 0x1000))) == 1       # an effect twice is two
    got = []
    for k in range(3):
        now[0] = 200.0 + k
        got += h.feed(_sent(L, k % 2, 0x3000 + 0x1000 * k))
    assert got == [{"k": "music", "f": "song00 - sound0077", "ch": 0}]


def test_a_sam_sound_is_found_by_its_number_and_a_song_by_its_sound(tmp_path):
    from pinball_decryptor.plugins.stern.play_names_sam import Names
    os.makedirs(tmp_path / "audio")
    os.makedirs(tmp_path / "music")
    _wav(str(tmp_path / "audio" / "00m01s000 - idx0021 - get ready.wav"))
    _wav(str(tmp_path / "music" / "song01 - sound0077 - Band - Title.wav"))
    n = Names(str(tmp_path))
    assert n.resolve("sound", {"id": 21})["rel"] == "audio/00m01s000 - idx0021 - get ready.wav"
    assert n.resolve("sound", {"f": "song00 - sound0077"})["rel"] == "music/song01 - sound0077 - Band - Title.wav"
    assert n.resolve("sound", {"id": 5}) == {"name": "idx0005", "rel": ""}


def test_the_sam_player_adds_the_listener_only_when_asked():
    from pinball_decryptor.webui import emulate_sam_core as sam
    assert "--play-log" not in sam.player_cmd("x.bin")[0] and "--play-log" in sam.player_cmd("x.bin", play_log=True)[0]


def test_a_sam_game_that_cannot_be_listened_to_still_plays(tmp_path):
    import zipfile
    from pinball_decryptor.plugins.pinmame_classic import sam_play
    at = str(tmp_path / "g.zip")
    with zipfile.ZipFile(at, "w") as zf:
        zf.writestr("g.bin", b"\0" * 64)
    was, said = open(at, "rb").read(), []
    assert sam_play._listen(at, said.append) is None
    assert said[0]["log"] == "off" and "can't be listed" in said[0]["why"] and open(at, "rb").read() == was


# ---- Pinball 2000 -------------------------------------------------------------------------------------------------
@pytest.fixture
def p2k(monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(ROOT, "tools", "p2k_emu"))
    sys.modules.pop("playlog", None)
    import playlog
    yield playlog
    sys.modules.pop("playlog", None)


def _flash(*programs):
    """A sound flash with these track programs, numbered from 0."""
    b = bytearray(b"\xff" * 0x20000)
    table = 0x10048
    b[0x10040:0x10043] = table.to_bytes(3, "big")
    b[0x10046:0x10048] = len(programs).to_bytes(2, "big")
    at = table + 3 * len(programs)
    for i, prog in enumerate(programs):
        b[table + 3 * i:table + 3 * i + 3] = at.to_bytes(3, "big")
        b[at:at + len(prog)] = prog
        at += len(prog)
    return bytes(b)


def _step(wait, step, *args):
    return wait.to_bytes(2, "big") + bytes((step,) + args)


def _play(wait, address, times=1):
    return _step(wait, 1, 0, *address.to_bytes(3, "big"), times)


END = _step(0, 0)


def _board(p2k, flash):
    out = []
    return p2k.Board(p2k.Tracks(flash), out.append), out


def test_a_pinball_2000_track_says_each_recording_as_its_turn_comes(p2k):
    board, out = _board(p2k, _flash(b"\x01\x01" + _play(0, 0x41BB0C) + _play(10, 0x800040) + END))
    for w in (0x3A, 0, 0xAA, 0xACE1, 0x55AA, 0x609F, 0, 0xFF7F, 0x8100):      # the first words are the board's own
        board.word(w, 1000)
    board.tick(1000)
    assert out == [{"k": "sound", "f": "u109_01bb0c", "ch": 2}]
    board.tick(1000 + 10 * p2k.FRAME - 1)
    assert len(out) == 1
    board.tick(1000 + 10 * p2k.FRAME)
    assert out[1]["f"] == "u110_000040"


def test_pinball_2000_music_is_listed_once_and_stops_when_told(p2k):
    song = b"\x01\x01" + _step(0, 14, 0) + _play(0, 0x400010) + _play(5, 0x400020) + _step(5, 15) + END
    one = b"\x01\x01" + _step(0, 14, 0) + _play(0, 0x30000) + _step(5, 15) + END
    board, out = _board(p2k, _flash(song, one))
    board.word(0xACE1, 0)
    for w in (0, 0xFF7F, 0x8000):
        board.word(w, 0)
    board.tick(50 * p2k.FRAME)
    for w in (0, 0xFF7F, 0x8000):                       # asked for again while it plays
        board.word(w, 50 * p2k.FRAME)
    board.tick(99 * p2k.FRAME)
    assert [(e["k"], e["f"], e.get("loop")) for e in out] == [("music", "u109_000010", None), ("music", "u109_000020", None)]
    for w in (1, 0xFF7F, 0x8000):
        board.word(w, 100 * p2k.FRAME)
    board.tick(100 * p2k.FRAME)
    assert out[-1] == {"k": "music", "f": "flash_030000", "ch": 0, "loop": 1}
    for w in (0, 0xFF7F, 0x8000, 0x55AE, 0x0100):       # started, and stopped before its first turn
        board.word(w, 200 * p2k.FRAME)
    board.tick(300 * p2k.FRAME)
    assert len(out) == 3


def test_a_pinball_2000_track_can_wait_for_another(p2k):
    ready = b"\x02\x01\x00\x01"
    board, out = _board(p2k, _flash(ready, b"\x01\x01" + _play(0, 0x400030) + END, b"\x01\x00" + _step(0, 5, 1) + END))
    for w in (0xACE1, 0, 0xFF7F, 0x8080):
        board.word(w, 0)
    board.tick(9999)
    assert out == []
    for w in (2, 0xFF7F, 0x8000):
        board.word(w, 9999)
    board.tick(9999)
    board.tick(9999)
    assert [(e["f"], e["ch"]) for e in out] == [("u109_000030", 1)]


def test_the_pinball_2000_ring_is_followed_round_and_over_a_reset(p2k):
    mem = bytearray(4 + 2 * p2k.RING + p2k.STATE.size + 64)

    def put(words, end, came, played=0):
        for i, w in enumerate(words):
            at = 4 + 2 * ((end - len(words) + i) % p2k.RING)
            mem[at:at + 2] = w.to_bytes(2, "little")
        p2k.STATE.pack_into(mem, 4 + 2 * p2k.RING, end, 0, p2k.RATE, played, came)
    ring = p2k.Ring.__new__(p2k.Ring)
    ring.pid, ring.at, ring.came, ring.end = "1", None, 0, 0
    ring.read = lambda at, size: bytes(mem[at:at + size])
    ring.places = lambda: [(0, len(mem))]
    assert not ring.find()
    put([0x0E, 0xACE1, 5], 3, 3, 77)
    assert ring.find() and ring.at == 4
    assert ring.words() == ([0x0E, 0xACE1, 5], 77, False)
    assert ring.words() == ([], 77, False)
    put([6, 7], 5, 5)
    assert ring.words()[0] == [6, 7]
    put([0xACE1, 9], 2, 7)                              # the board was reset: the ring starts over
    assert ring.words() == ([0xACE1, 9], 0, True)
    ring.came, ring.end = 65535, 65535
    put([1, 2, 3], 2, 65538)                            # round the end
    assert ring.words()[0] == [1, 2, 3] and not ring.words()[2]


def test_the_pinball_2000_listener_is_for_the_emulator_the_rig_fetches():
    """Where its counters are is this release's: a newer one is checked, then named here."""
    assert "0.20261111.64" in _text("tools", "p2k_emu", "encore.py")
    assert "0.20261111.64" in _text("tools", "p2k_emu", "playlog.py")
    assert "playlog_off" in _text("tools", "p2k_emu", "run_game.sh")
    assert r"p2k_emu/playlog\.py" in _text("tools", "p2k_emu", "p2kpath.sh")


def test_every_maker_with_an_emulator_has_the_log():
    from pinball_decryptor.webui import tabs
    import importlib
    import pkgutil
    for m in pkgutil.iter_modules(tabs.__path__):
        if m.name.startswith("emulate_"):
            mod = importlib.import_module("pinball_decryptor.webui.tabs." + m.name)
            for c in vars(mod).values():
                if isinstance(c, type) and c.__module__ == mod.__name__ and hasattr(c, "PLAYLOG"):
                    if c.__name__.endswith("Tab"):
                        assert c.PLAYLOG, c.__name__
