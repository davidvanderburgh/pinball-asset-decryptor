"""PAD-2492: sounds by music mode, the clip after a mode's end, video modes from a custom mode on American Pinball and
Dutch Pinball: the checkers, the P-ROC runtime with a stand-in game, the packages.  The rig proof is in the ticket."""
import ast
import os
import re
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tests"))
sys.path.insert(0, os.path.join(REPO, "tools", "jjp_emu"))
sys.path.insert(0, os.path.join(REPO, "tools", "proc_modes"))
import mkjjpmodes as JM  # noqa: E402
import mkprocmodes as PMK  # noqa: E402
import test_pad2367_proc as PT  # noqa: E402
from test_pad2358_dp_runtime import dp  # noqa: E402, F401 (a fixture)

MS = PMK.ms()
PORTS = {"spooky_unity": ("mkspkmodes", "beetlejuice"), "spooky_proc": ("mkspkmodes", "rick_and_morty"),
         "ap": ("mkprocmodes", "houdini"), "ap_screen": ("mkprocmodes", "bbq"), "dp": ("mkprocmodes", "big_lebowski")}


def _port(who):
    mk, word = PORTS[who]
    M = PMK if mk == "mkprocmodes" else MS
    label = next(x for x in M.port_labels() if x.startswith(word)) if hasattr(M, "port_labels") else None
    if label is None:
        d = os.path.join(REPO, "tools", "proc_modes" if M is PMK else os.path.join("spooky_emu", "modes"), "ports")
        label = sorted(f[:-5] for f in os.listdir(d) if f.startswith(word) and f.endswith(".json"))[-1]
    return M.load_port(label)


# ------------------------------------------------------------ the checkers
@pytest.mark.parametrize("who", sorted(PORTS))
def test_a_sound_by_music_mode_is_checked(who):
    port = _port(who)
    assert MS.check_value("sound_by_mode", "2 sound_start go.wav", port) is None
    for bad in ("1 sound_start go.wav", "9 sound_start go.wav", "2 picture go.wav", "2 sound_start", "x music a.wav"):
        assert MS.check_value("sound_by_mode", bad, port), bad


def test_jjp_checks_a_mode_folder_with_the_new_keys(tmp_path):
    (tmp_path / "title.cfg").write_text("game = GunsNRoses\ningame_state = 5\n")
    for f in ("go.wav", "go2.wav", "after.mp4"):
        (tmp_path / f).write_bytes(b"x" * 64)
    head = "name = A\nstart = switch_a\nshots = switch_b\npoints = 1000\nseconds = 9\nsound_start = go.wav\n"
    (tmp_path / "1_a.mode").write_text(head + "sound_by_mode = 2 sound_start go2.wav\nvideo_end = after.mp4\nvideo_end_at = 0 0 50 50\n")
    modes, bad = JM.check_modes(str(tmp_path))
    assert not [p for p in bad if "by_mode" in p or "video_end" in p]
    assert JM.by_mode_lines(modes[0]) == [(2, "sound_start", "go2.wav")]
    (tmp_path / "1_a.mode").write_text(head + "sound_by_mode = 2 sound_start gone.wav\nsound_by_mode = 3 music go.wav\nsound_by_mode = 3 music go2.wav\n")
    bad = "\n".join(JM.check_modes(str(tmp_path))[1])
    assert "there is no gone.wav" in bad and "twice for music mode 3" in bad


def test_the_jjp_runtime_calls_nothing_an_older_glibc_lacks():
    with open(os.path.join(REPO, "tools", "jjp_emu", "jjpmodes.c"), encoding="utf-8") as f:
        code = re.sub(r"/\*.*?\*/", "", f.read(), flags=re.S)
    assert not re.findall(r"\b(?:sscanf|strtoll?|strtoull?|atoi|atol)\(", code)          # __isoc23_* on a new one


def test_a_game_that_cant_do_it_says_why():
    d = os.path.join(REPO, "tools", "spooky_emu", "modes", "ports")
    pin = next(p for p in (MS.load_port(f[:-5]) for f in sorted(os.listdir(d)) if f.endswith(".json")) if MS.engine(p) == "pinheck")
    out = MS.keys_not_here(pin)
    assert {"video_end", "video_end_at"} <= set(out) and "sound_by_mode" not in out
    for who in PORTS:
        out = set(MS.keys_not_here(_port(who)))
        assert not out & {"video_end", "sound_by_mode", "video_mode", "picture", "video"}, who


# ------------------------------------------------------------ the P-ROC runtime
BODY = ("start = lane\nseconds = 20\nsound_start = a.wav\nsound_shot = s.wav\nmusic = m.wav\nsound_by_mode = 2 sound_start b.wav\n"
        "sound_by_mode = 2 music n.wav\nvideo_end = after.mp4\nvideo_end_at = 10 10 50 50\n")


@pytest.fixture
def run(tmp_path, monkeypatch):
    r = PT._rt(tmp_path, monkeypatch, BODY)
    r.pm = sys.modules[type(r).__module__] if type(r).__module__ in sys.modules else None
    g = type(r).pad_start.__globals__
    r.g = g
    monkeypatch.setitem(g["AV"].__dict__, "dmd_of", lambda game: type("D", (), {"movie_secs": staticmethod(lambda p: r.secs)}))
    r.secs = 6.0
    monkeypatch.setattr(type(r), "_pad_movie", lambda self, dmd, path, loop, at: (os.path.basename(path), at))
    r.text = lambda: (tmp_path / "padmodes.log").read_text()
    return r


@pytest.mark.parametrize("mode,start,shot,music", [(1, "a.wav", "s.wav", "m.wav"), (2, "b.wav", "s.wav", "n.wav"), (3, "a.wav", "s.wav", "m.wav")])
def test_the_music_mode_as_it_starts_picks_the_sounds(run, monkeypatch, mode, start, shot, music):
    snd = run.g["SND"]
    monkeypatch.setitem(snd, "cfg", {"names": ["ONE", "TWO", "THREE"]})
    monkeypatch.setitem(snd, "mode", mode)
    played = []
    monkeypatch.setattr(type(run), "pad_sound_file", lambda self, m, key, name: played.append((key, name)))
    run.pad_start(run.a)
    assert run.a["music"] == music and ("sound_start", start) in played
    snd["mode"] = 2 if mode != 2 else 1                                # changed mid-mode: still the ones it started with
    run.pad_sound(run.a, "sound_shot")
    assert played[-1] == ("sound_shot", shot) and run.a["music"] == music


@pytest.mark.parametrize("why", ["time ran out", "the ball ended", "tilt", "the game is over"])
def test_the_clip_plays_after_any_end_and_goes(run, why):
    run.pad_start(run.a)
    assert run.end_clip is None
    run.pad_stop(run.a, why)
    assert run.end_clip[1] == ("after.mp4", (10, 10, 50, 50)) or list(run.end_clip[1][1]) == [10, 10, 50, 50]
    run.clock[0] += 5.9
    run.mode_tick()
    assert run.end_clip is not None
    run.clock[0] += .2
    run.mode_tick()
    assert run.end_clip is None and "it has played" in run.text()


def test_another_mode_takes_the_clip_off_and_a_long_one_is_cut(run):
    run.secs = 300.0
    run.pad_start(run.a)
    run.pad_stop(run.a, "x")
    assert run.end_clip[2] - run.clock[0] == 30.0
    run.pad_start(run.a)
    assert run.end_clip is None and "a mode started" in run.text()


def test_no_runtime_method_hides_another():
    """pad_sound(self) hid behind pad_sound(self, m, key): the video modes on Houdini never started."""
    for rel in ("tools/spooky_emu/modes/proc/padmodes_proc.py", "tools/spooky_emu/modes/proc/padvideo_proc.py", "tools/proc_modes/padmodes_dp.py"):
        with open(os.path.join(REPO, *rel.split("/")), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for c in [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
            names = [n.name for n in c.body if isinstance(n, ast.FunctionDef) and
                     not any(isinstance(d, ast.Attribute) and d.attr == "setter" for d in n.decorator_list)]
            assert len(names) == len(set(names)), (rel, c.name, sorted({n for n in names if names.count(n) > 1}))


# ------------------------------------------------------------ The Big Lebowski's sound
def test_a_modes_music_hushes_the_games_songs_until_the_last_one_lets_go(dp, monkeypatch):  # noqa: F811
    class S(object):
        def __init__(self, v):
            self.v = v

        def get_volume(self):
            return self.v

        def set_volume(self, v):
            self.v = v

        def stop(self):
            self.stopped = True
    sc = dp.dp.SoundController()
    song, fx, bed = S(.7), S(.9), S(1)
    sc.sounds = {"music_main": [song], "strike": [fx]}
    d = dp.rt.DpSound()
    monkeypatch.setattr(d, "loop", lambda path: bed)
    d.register_music("k", "song.wav")
    d.play_music("k")
    assert (song.v, fx.v) == (0.0, .9)
    d.hush("video mode", True)
    d.stop_music()
    assert song.v == 0.0 and bed.stopped                                # the video mode still wants it quiet
    d.hush("video mode", False)
    assert song.v == .7


# ------------------------------------------------------------ the packages
def _video_mode(label, maker, tmp_path, monkeypatch):
    from pinball_decryptor.plugins import proc_modes as PM
    from pinball_decryptor.plugins.spooky import video_modes as SV
    monkeypatch.setenv(PM.MAKERS[maker]["env"], str(tmp_path / "all"))
    slug, fn = SV.new_video_mode(label, "Dash Proof", "chase")
    SV.build(label, slug, log=lambda *_: None)
    d = SV._cm(label).title_dir(label)
    with open(os.path.join(d, fn), encoding="utf-8") as f:
        assert re.search(r"(?m)^video_mode *= *%s$" % re.escape(slug), f.read())
    return slug, d


def _label(who):
    p = _port(who)
    d = os.path.join(REPO, "tools", "proc_modes", "ports")
    return next(f[:-5] for f in sorted(os.listdir(d)) if f.endswith(".json") and PMK.load_port(f[:-5]) == p)


@pytest.mark.parametrize("who,lib", [("dp", "libpadvm.so"), ("ap", "libpadvm.so"), ("ap_screen", "padvm_pbio.so")])
def test_a_package_carries_the_video_mode_and_its_player(who, lib, tmp_path, monkeypatch):
    label = _label(who)
    slug, d = _video_mode(label, "dp" if who == "dp" else "ap", tmp_path, monkeypatch)
    files = {rel: src for rel, src, _m in PMK.pad_files(d, PMK.load_port(label))}
    names = {os.path.basename(r) for r in files}
    assert lib in names and slug + ".vmcfg" in names and slug + ".vmpack" in names, sorted(names)
    if who == "ap_screen":                                              # only a custom mode starts it, never the game's own shot
        cfg = files["vm/%s.vmcfg" % slug].decode()
        assert "\nby mode\n" in cfg and "\ndraw native\n" in cfg


def test_the_shared_record_is_the_c_one():
    """padvideo_proc.py's NativeLink offsets against padvm_pbio.c's shared_t."""
    with open(os.path.join(REPO, "tools", "padvm", "padvm_pbio.c"), encoding="utf-8") as f:
        src = f.read()
    body = re.search(r"typedef struct \{(.*?)\} shared_t;", src, re.S).group(1)
    consts = {k: int(v) for k, v in re.findall(r"#define\s+(\w+)\s+(\d+)\b", src)}
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    size = {"uint32_t": 4, "int32_t": 4, "float": 4, "char": 1, "uint8_t": 1, "int": 4, "int64_t": 8, "uint64_t": 8, "double": 8}
    at, off = 0, {}
    for decl in body.split(";"):
        m = re.match(r"\s*(?:volatile\s+)?(\w+)\s+(.*)", decl.strip(), re.S)
        if not m:
            continue
        w = size[m.group(1)]
        for v in re.split(r",(?![^\[]*\])", m.group(2)):
            name, dims = re.match(r"\s*(\w+)((?:\[[^\]]+\])*)", v).groups()
            n = 1
            for x in re.findall(r"\[([^\]]+)\]", dims):
                n *= eval(x, {}, consts)
            at = (at + w - 1) // w * w
            off[name] = at
            at += w * n
    with open(os.path.join(REPO, "tools", "spooky_emu", "modes", "proc", "padvideo_proc.py"), encoding="utf-8") as f:
        cls = re.search(r"class NativeLink\(object\):.*?\n    def ", f.read(), re.S).group(0)
    ns = {}
    for names, vals in re.findall(r"(?m)^    ([A-Z_, 0-9]+?) = ([\d, x a-f]+)$", cls):
        for n, v in zip(names.split(", "), vals.split(", ")):
            ns[n] = int(v, 0)
    assert ns["CUE_SEQ"] == off["cue_seq"] and ns["CUES"] == off["cues"] and ns["NCUES"] == consts["NCUES"]
    assert ns["START"] == 4 and at <= ns["SIZE"]
    for n in ("START", "STOP", "DONE", "SCORE", "SLUG", "ALIVE"):
        hit = [k for k, v in off.items() if v == ns[n]]
        assert hit, (n, ns[n], off)


def test_the_page_offers_new_video_mode_where_the_runtime_plays_one():
    """The button is drawn for every maker whose custom modes start a video mode (it was missing on AP and DP)."""
    js = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "pinball_decryptor", "webui", "static", "js", "tabs", "modes_jjp.js")
    with open(js, encoding="utf-8") as f:
        line = next(x for x in f if "<${SpkNewVideo}" in x)
    assert all('"%s"' % ns in line for ns in ("spk", "pb", "bof", "apm", "dpm"))


# ------------------------------------------------------------ our own clip reader on a game with the real procgame.dmd
class _Cap(object):
    """A 4-frame, 10 a second film of 8x6."""
    made = []

    def __init__(self, path):
        self.n, self.released = 0, False
        self.made.append(self)

    def isOpened(self):
        return True

    def get(self, what):
        return {"w": 8, "h": 6, "fps": 10.0, "n": 4}[what]

    def grab(self):
        self.n += 1
        return self.n <= 4

    def retrieve(self):
        n = self.n
        return True, type("Px", (), {"ctypes": type("C", (), {"data_as": lambda s, t: n})(), "strides": (24, 3, 1)})()

    def release(self):
        self.released = True


@pytest.fixture
def reader(monkeypatch):
    import types
    monkeypatch.syspath_prepend(os.path.join(REPO, "tools", "spooky_emu", "modes", "proc"))
    import padvideo_proc as PV
    shown, now = [], [100.0]
    cv2, sdl2, ext = types.ModuleType("cv2"), types.ModuleType("sdl2"), types.ModuleType("sdl2.ext")
    for k, v in (("WIDTH", "w"), ("HEIGHT", "h")):
        setattr(cv2, "CAP_PROP_FRAME_" + k, v)
    cv2.CAP_PROP_FPS, cv2.CAP_PROP_FRAME_COUNT, cv2.VideoCapture = "fps", "n", _Cap
    sdl2.SDL_CreateTexture = lambda *a: "texture"
    sdl2.SDL_PIXELFORMAT_BGR24, sdl2.SDL_TEXTUREACCESS_STREAMING = 1, 1
    sdl2.SDL_UpdateTexture = lambda tex, rect, px, pitch: shown.append((px, pitch))
    ext.TextureSprite, sdl2.ext = (lambda t: ("sprite", t)), ext
    man = types.ModuleType("procgame.dmd.sdl2_displaymanager")
    man.sdl2_DisplayManager = type("DM", (), {"inst": staticmethod(lambda: type("I", (), {"texture_renderer": "r"})())})
    for name, mod in (("cv2", cv2), ("sdl2", sdl2), ("sdl2.ext", ext), ("procgame", types.ModuleType("procgame")),
                      ("procgame.dmd", types.ModuleType("procgame.dmd")), ("procgame.dmd.sdl2_displaymanager", man)):
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.setattr(PV, "time", type("T", (), {"time": staticmethod(lambda: now[0])}))
    _Cap.made = []

    def theirs(self, **k):
        raise AssertionError("the game's own player was used")
    dmd = type("Dmd", (), {"Layer": type("Layer", (), {"__init__": lambda self, opaque=False: setattr(self, "opaque", opaque)}),
                           "Frame": type("Frame", (), {"__init__": lambda self, w, h: None}), "MovieLayer": theirs})()
    return PV, dmd, shown, now


def test_our_clip_is_never_given_to_the_players_the_game_shares(reader):
    PV, dmd, shown, now = reader
    v, told = PV.movie(dmd, "a.mp4", opaque=True), []
    v.add_frame_listener(-1, lambda: told.append(1))
    assert (v.get_width(), v.get_height(), v.frame_count, v.duration, v.opaque) == (8, 6, 4, 0.4, True)
    for t, frame in ((0, 1), (0.05, 1), (0.21, 3), (0.31, 4)):          # by the clock, a frame skipped where one is due
        now[0] = 100.0 + t
        assert v.next_frame() is v.frame and shown[-1] == (frame, 24)
    now[0] = 101.0
    assert v.next_frame() is v.frame and v.next_frame() is v.frame      # past its end the last frame stays up
    assert told == [1] and _Cap.made[0].released and v.frame_pointer >= v.frame_count - 1


def test_our_looped_clip_starts_again_and_a_late_one_catches_up_slowly(reader):
    PV, dmd, shown, now = reader
    v = PV.movie(dmd, "a.mp4", repeat=True)
    v.next_frame()
    now[0] = 900.0                                                      # the game stood still for minutes
    v.next_frame()
    assert _Cap.made[0].n <= 1 + PV.CLIP_CATCH_UP and len(_Cap.made) == 2
    v.next_frame()
    assert shown[-1][0] == 1 and v.frame_pointer == 1


def test_a_game_with_no_opencv_keeps_its_own_player(reader, monkeypatch):
    PV, dmd, shown, now = reader
    monkeypatch.setitem(sys.modules, "cv2", None)
    lines = []
    type(dmd).MovieLayer = lambda self, **k: k
    assert PV.movie(dmd, "a.mp4", repeat=True, log=lines.append) == {
        "opaque": False, "hold": True, "repeat": True, "movie_file_path": "a.mp4"}
    assert "the game's own player shows it" in lines[0]


def test_a_video_mode_can_be_copied_to_american_and_dutch_pinball():
    """core/mode_files.py's copy to another game asks the runtime that plays the video modes there."""
    from types import SimpleNamespace

    from pinball_decryptor.core import mode_files as MF
    from pinball_decryptor.plugins import proc_modes as PM
    for kind in ("ap", "dp"):
        labels = [f[:-5] for f in os.listdir(PM.maker(kind).ports_dir()) if f.endswith(".json")]
        assert labels and any(MF._plays_video(SimpleNamespace(cap=kind + "_modes", label=x)) for x in labels), kind
    assert not MF._plays_video(SimpleNamespace(cap="cgc_modes", label="x"))
