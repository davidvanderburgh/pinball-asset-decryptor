"""PAD-2139: light shows on JJP, Spooky and Pinball Brothers games' cabinet lights.

The app side (plugins/maker_lights.py: which lamps, the file it writes), the shared player (tools/jjp_emu/lightshow.h: C for
JJP and the Pinball Brothers padvm; tools/spooky_emu/modes/proc/lightshow.py: Python for Spooky's P-ROC games) agreeing with Stern's runtime colour for colour,
and the wiring: the Lights tab offered on the makers' games, the builds carrying the file."""
import os
import subprocess
import sys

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
    assert set(ML.FX_KEYS) == set(PY.CX_NAMES)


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
    for i, fx in enumerate(ML.FX_KEYS):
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
        '    printf("%d %d %d\\n", ls_find(&ls, "se_SONG_3"), ls_find(&ls, "music/song_4.ogg"), ls_find(&ls, "x"));',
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


# ---- the wiring --------------------------------------------------------------------------------------------------
def test_the_lights_tab_is_offered_on_each_makers_games():
    src = _read(os.path.join(ROOT, "pinball_decryptor", "webui", "window.py"))
    assert '"Expression Lights": g("modes") or g("jjp_modes") or g("spooky_modes") or g("pb_modes")' in src


def test_each_makers_build_carries_the_shows():
    for rel in (("tools", "jjp_emu", "mkjjpmodes.py"), ("tools", "spooky_emu", "modes", "mkspkmodes.py"),
                ("tools", "pb_modes", "mkpbmodes.py")):
        src = _read(os.path.join(ROOT, *rel))
        assert 'LIGHTS_FILE = "lights.show"' in src, rel
    assert CS.SHOWS_MAX == 32 and CS.STEPS_MAX == 128           # the players' LS_SHOWS / LS_STEPS
