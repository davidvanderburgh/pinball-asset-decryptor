"""PAD-2139: light shows on JJP, Spooky and Pinball Brothers games' cabinet lights.

The app side (plugins/maker_lights.py: which lamps, the file it writes), the shared player (tools/jjp_emu/lightshow.h: C for
JJP and the Pinball Brothers padvm; tools/spooky_emu/modes/proc/lightshow.py: Python for Spooky's P-ROC games) agreeing with Stern's runtime colour for colour,
and the wiring: the Lights tab offered on the makers' games, the builds carrying the file."""
import os
import subprocess
import sys

import pytest

from pinball_decryptor.plugins import maker_lights as ML
from pinball_decryptor.plugins.stern import cab_shows as CS
from tests import test_stern_block_modes as T

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LS = os.path.join(ROOT, "tools", "jjp_emu")                          # lightshow.h, beside jjpmodes.c
LSPY = os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc")    # lightshow.py, beside padmodes_proc.py
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
sys.path.insert(0, LSPY)
import lightshow as PY  # noqa: E402


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _slice(src):
    return src[src.index("/* ---- CAB FX BEGIN"):src.index("/* ---- CAB FX END */")]


def test_the_shared_header_is_sterns_pattern_arithmetic_unchanged():
    assert _slice(_read(os.path.join(LS, "lightshow.h"))) == _slice(_read(os.path.join(SDK, "pad_mode_runtime.c")))


def test_the_python_player_names_the_patterns_in_the_runtimes_order():
    names = _slice(_read(os.path.join(LS, "lightshow.h")))
    names = names[names.index("CX_NAMES[CX_N] = {"):]
    want = [w.strip(' "') for w in names[names.index("{") + 1:names.index("}")].replace("\n", " ").split(",")]
    assert list(PY.CX_NAMES) == want[:len(PY.CX_NAMES)] and want[len(PY.CX_NAMES):] == ["game", "rec"]
    assert set(ML.FX_KEYS) == set(PY.CX_NAMES) | {CS.REC}         # PAD-2688: a light by light pattern is a file, not a name


# ---- a title's lights --------------------------------------------------------------------------------------------
_GODFATHER_LIKE = (["lp_cab_%d" % i for i in range(1, 21)] + ["lp_rail_l_%d" % i for i in range(1, 9)]
                   + ["lp_rail_r_%d" % i for i in range(1, 9)] + ["lp_backpanel_%d" % i for i in range(1, 11)]
                   + ["lp_marquee_row_10_%02d" % i for i in range(1, 6)] + ["lp_pf_ring_%d" % i for i in range(1, 9)]
                   + ["lp_cab_spare_%d" % i for i in range(1, 6)] + ["lp_shooter_%d" % i for i in range(1, 3)])


def test_the_cabinet_and_backbox_strips_are_found_and_the_playfield_is_left_alone():
    L = ML.layout(_GODFATHER_LIKE)
    names = [l["name"] for l in L]
    assert len(L) == 20 + 8 + 8 + 10 + 5
    assert not any("pf" in n or "spare" in n or "shooter" in n for n in names)
    assert {l["lane"] for l in L if "backpanel" in l["name"] or "marquee" in l["name"]} == {1}
    assert {l["side"] for l in L if l["name"].startswith("lp_rail_l_")} == {-1}
    assert {l["side"] for l in L if l["name"].startswith("lp_rail_r_")} == {1}
    cab = [l for l in L if l["name"].startswith("lp_cab_")]
    assert [l["side"] for l in cab].count(-1) == 10 and [l["side"] for l in cab].count(1) == 10
    assert all(0 <= l["u"] <= 999 for l in L)


def test_a_title_with_no_cabinet_strips_is_refused_in_words():
    port = {"lamps": ["lp_pf_%d" % i for i in range(30)] + ["lp_cab_1", "lp_cab_2"]}
    why = ML.title_refusal("jjp", "Wonka-v1", port)
    assert why == ML.NO_LIGHTS % "Wonka-v1"
    assert ML.title_refusal("jjp", "", port) == ML.NO_CARD
    assert ML.title_refusal("spooky", "x", None) == ML.NO_PORT % "x"
    assert ML.title_refusal("spooky", "x", {"lamps": _GODFATHER_LIKE}, can_run=False) == ML.NO_RUN % "x"
    assert ML.title_refusal("jjp", "Godfather", {"lamps": _GODFATHER_LIKE}) == ""


def test_song_keys_match_a_jjp_sound_and_its_file():
    for name in ("se_BG_Main", "sound/music/BG_Main.ogg", "C:\\x\\BG_MAIN.wav", " bg_main.OGG "):
        assert ML.song_key(name) == "bg_main" == PY.key(name)
    assert ML.song_key("se_") == PY.key("se_") == "se_"


def _shows():
    out = []
    for i, fx in enumerate(k for k in ML.FX_KEYS if k != CS.REC):      # that one: tests/test_pad2688_maker_patterns.py
        st = dict(fx=fx, ms=1000, a=0xff8040, b=0x102030, rate=130, blend=300)
        prev = dict(fx="rainbow", ms=700, a=0x20ff80, b=0, rate=90, blend=0)
        out.append(dict(name="Show %d" % i, loop=bool(i % 2), song="song_%d" % i, blades=[prev, st],
                        speakers=[st] if i % 3 else []))
    return out


def test_the_file_reads_back_as_it_was_written(tmp_path):
    lights, shows = ML.layout(_GODFATHER_LIKE), _shows()
    ML.save(str(tmp_path), lights, shows)
    with open(ML.path(str(tmp_path)), encoding="utf-8") as f:
        got_lights, got_shows = ML.parse(f.read())
    assert ML.load(str(tmp_path)) == got_shows
    assert [l["name"] for l in got_lights] == [l["name"] for l in lights]
    assert [s["song"] for s in got_shows] == [s["song"] for s in shows]
    assert [len(s["blades"]) for s in got_shows] == [2] * len(shows)
    ML.save(str(tmp_path), lights, [])
    assert not os.path.exists(ML.path(str(tmp_path)))        # no shows: no file, the game's lights stay its own


# ---- the runtimes' player against each other, colour for colour -------------------------------------------------
_TIMES = [0, 1, 37, 299, 300, 700, 701, 1000, 1350, 1699, 1700, 2500, 9000]


def _c_driver(path, nl, ns):
    return "\n".join([
        '#include "lightshow.h"',
        "static ls_t ls;",
        "int main(void) {",
        '    static const unsigned long times[] = { %s };' % ", ".join(str(t) for t in _TIMES),
        '    int s, k; unsigned t;',
        '    if (ls_load(&ls, "%s") != %d || ls.nl != %d) return 2;' % (path.replace("\\", "/"), ns, nl),
        '    printf("%d %d %d\\n", ls_find(&ls, "se_SONG_3", 1, 0), '
        'ls_find(&ls, "music/song_4.ogg", 1, ""), ls_find(&ls, "x", 1, 0));',
        "    for (s = 0; s < ls.ns; s++) for (t = 0; t < sizeof times / sizeof times[0]; t++) {",
        '        printf("%d\\n", ls_done(&ls, s, times[t]));',
        "        for (k = 0; k < ls.nl; k++) {",
        "            unsigned c = ls_colour(&ls, s, k, times[t]);",
        '            if (c == LS_GAME) printf("game\\n"); else printf("%06x\\n", c);',
        "        } }",
        "    return 0;",
        "}", ""])


def _py_run(path):
    lights, shows = PY.load(path)
    out = ["%d %d %d" % (PY.find(shows, "se_SONG_3"), PY.find(shows, "music/song_4.ogg"), PY.find(shows, "x"))]
    for s in shows:
        for t in _TIMES:
            out.append("%d" % PY.done(s, t))
            for k in range(len(lights)):
                c = PY.show_colour(lights, s, k, t)
                out.append("game" if c is None else "%06x" % c)
    return out


def test_the_c_and_python_players_paint_every_light_alike(tmp_path):
    lights, shows = ML.layout(_GODFATHER_LIKE), _shows()
    ML.save(str(tmp_path), lights, shows)
    path = ML.path(str(tmp_path))
    cc = T._cc()
    (tmp_path / "ls.c").write_text(_c_driver(path, len(lights), len(shows)), encoding="utf-8")
    r = subprocess.run([cc, "-std=gnu17", "-Wall", "-Wextra", "-Wno-unused-function", "-Wno-unused-const-variable",
                        "-I", LS, "-o", str(tmp_path / "ls"), str(tmp_path / "ls.c")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    want = subprocess.run([str(tmp_path / "ls")], capture_output=True, text=True, check=True).stdout.split("\n")[:-1]
    got = _py_run(path)
    assert want[0] == "3 4 -1"
    assert len(want) == len(got)
    bad = [(i, w, g) for i, (w, g) in enumerate(zip(want, got)) if w != g]
    assert not bad, bad[:10]
    assert "game" in want and len(set(want)) > 150          # lanes with no steps, and shows ending, give the lights back


_CS_DRIVER = """
using System; using System.Collections.Generic; using System.IO;
public static class Run {
    public static int Main(string[] a) {
        var L = new List<LsCore.Light>(); var S = new List<LsCore.Show>();
        LsCore.Parse(File.ReadAllText(a[0]), L, S);
        ulong[] times = { %s };
        Console.Write(LsCore.Find(S, "se_SONG_3", 1, "") + " " + LsCore.Find(S, "music/song_4.ogg", 1, null) + " " + LsCore.Find(S, "x", 1, "") + "\\n");
        foreach (var s in S) foreach (var t in times) {
            Console.Write((LsCore.Done(s, t) ? "1" : "0") + "\\n");
            for (int k = 0; k < L.Count; k++) {
                uint c = LsCore.ShowColour(L, s, k, t);
                Console.Write((c == LsCore.GAME ? "game" : c.ToString("x6")) + "\\n");
            }
        }
        return 0;
    }
}
"""


def test_the_unity_player_paints_every_light_as_the_others(tmp_path):
    """PadLights.cs's core (LsCore), compiled alone, against the Python player (itself checked against the C)."""
    import shutil
    mcs, mono = shutil.which("mcs"), shutil.which("mono")
    if not mcs or not mono:
        pytest.skip("no Mono here (mcs, mono): Ubuntu's mono-mcs runs this")
    lights, shows = ML.layout(_GODFATHER_LIKE), _shows()
    ML.save(str(tmp_path), lights, shows)
    path = ML.path(str(tmp_path))
    (tmp_path / "run.cs").write_text(_CS_DRIVER % ", ".join(str(t) for t in _TIMES), encoding="utf-8")
    cs = os.path.join(ROOT, "tools", "spooky_emu", "modes", "unity", "PadLights.cs")
    r = subprocess.run([mcs, "-nologo", "-d:LS_CORE_ONLY", "-out:" + str(tmp_path / "run.exe"), cs,
                        str(tmp_path / "run.cs")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    got = subprocess.run([mono, str(tmp_path / "run.exe"), path], capture_output=True, text=True,
                         check=True).stdout.split("\n")[:-1]
    want = _py_run(path)
    assert got[0] == "3 4 -1"
    assert len(want) == len(got)
    bad = [(i, w, g) for i, (w, g) in enumerate(zip(want, got)) if w != g]
    assert not bad, bad[:10]


# ---- the wiring --------------------------------------------------------------------------------------------------
def test_the_lights_tab_is_offered_on_each_makers_games():
    src = _read(os.path.join(ROOT, "pinball_decryptor", "webui", "window.py"))
    assert '"Expression Lights": g("modes") or g("jjp_modes") or g("spooky_modes") or g("pb_modes") or g("bof_modes")' in src


def test_each_makers_build_carries_the_shows():
    for rel in (("tools", "jjp_emu", "mkjjpmodes.py"), ("tools", "spooky_emu", "modes", "mkspkmodes.py"),
                ("tools", "pb_modes", "mkpbmodes.py")):
        src = _read(os.path.join(ROOT, *rel))
        assert 'LIGHTS_FILE = "lights.show"' in src, rel
    assert ML.SHOWS_MAX == CS.SHOWS_MAX == 128 and CS.STEPS_MAX == 128           # the players' LS_SHOWS / LS_STEPS


def test_proc_player_wraps_each_music_call_on_its_own(tmp_path):
    """Spooky P-ROC: each music call the player wraps still reaches its own method (Alice Cooper's ball start calls
    play_music(key, loops=...); a closure shared in the loop sent it to fadeout_music and crashed the game)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("pm2139", os.path.join(LSPY, "padmodes_proc.py"))
    pm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pm)
    calls = []

    class Sound(object):
        music = {"foyer": 1, "base-music-bgm": 2}

        def play_music(self, key, loops=0, start_time=0.0):
            calls.append(("play", key, loops))

        def stop_music(self):
            calls.append(("stop",))

        def fadeout_music(self, time_ms=450):
            calls.append(("fade", time_ms))

    class Led(object):
        def __init__(self, n):
            self.name = n

    class Leds(object):
        BackboardLED1 = Led("BackboardLED1")

    class Ctl(object):
        def __init__(self):
            self.on = {}

        def enable(self, name, priority=0, color=None):
            self.on[name] = color

        def disable(self, name, priority=0):
            self.on.pop(name, None)

    class Game(object):
        def __init__(self):
            self.sound, self.leds, self.LEDs = Sound(), Leds(), Ctl()

        def tick(self):
            pass

    mdir = tmp_path / "modes"
    mdir.mkdir()
    (mdir / "lights.show").write_text("light 1 0 500 BackboardLED1\nshow 1 one\nsong foyer\n"
                                      "blades solid 0 ff0000 000000 0 0\nspeakers solid 0 ff0000 000000 0 0\n")
    pm.log = lambda msg: None
    g = Game()
    pl = pm.make_lights(g, str(mdir))
    assert pl is not None
    g.sound.play_music("foyer", loops=-1)
    g.sound.fadeout_music(time_ms=300)
    g.sound.play_music("base-music-bgm", loops=-1)
    g.sound.stop_music()
    assert calls == [("play", "foyer", -1), ("fade", 300), ("play", "base-music-bgm", -1), ("stop",)]


def test_the_page_is_named_as_the_maker_names_it():
    """JJP calls its cabinet light strips Hot Rails; "Expression lights" is Stern's name."""
    from pinball_decryptor.plugins import maker_lights as ML
    assert ML.page_name("jjp") == "Hot rails"
    assert ML.page_name("spooky") == "Backboard lights" and ML.page_name("bof") == "Speaker lights"
    assert ML.page_name("pb") == "Backbox lights" and ML.page_name("") == "Expression lights"
    assert set(ML.PAGE_NAMES) == set(ML.MAKERS)             # no maker falls back to Stern's name
    assert ML.lane_words("spooky")[1] == "Backboard" and ML.lane_words("bof")[1] == "Speakers"
    assert ML.where("bof", [{"name": "SPEAKER_LEFT1"}]) == "around the game's speakers"
    assert ML.where("bof", [{"name": "TOPPER_ROW1_1"}]) == "around the game's speakers and on its topper"
    assert ML.lane_lights("bof", 1) == "speaker lights" and ML.lane_lights("jjp", 1) == "backbox lights"
    web = os.path.join(ROOT, "pinball_decryptor", "webui")
    with open(os.path.join(web, "window.py"), encoding="utf-8") as f:
        assert "svc.rail_label()" in f.read()
    with open(os.path.join(web, "tabs", "lights.py"), encoding="utf-8") as f:
        src = f.read()
    assert '"page": ML.page_name(mk)' in src and "JJP_INTRO if mk == \"jjp\"" in src
    with open(os.path.join(web, "static", "js", "tabs", "lights.js"), encoding="utf-8") as f:
        assert "s.maker.page" in f.read()
