"""PAD-2700: the playfield's lamps while a Spike 1 game asks "Send scores?" and the players' initials: a fire, or another
effect of the owner's pick, on the lamps of the game's own light table."""
import json
import os
import re
import shutil
import subprocess
import sys
import types

import pytest

from pinball_decryptor.plugins.stern import score_feed as SF
from pinball_decryptor.plugins.stern import spike1_initials_lights as IL
from pinball_decryptor.plugins.stern import spike1_score_feed as F
from pinball_decryptor.plugins.stern import spike1_video_modes as S1V

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S1 = os.path.join(REPO, "tools", "padvm", "s1")
ENGINE = os.path.join(REPO, "pinball_decryptor", "core", "video_mode", "engine")
on_linux = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="needs gcc on Linux")
EFFECT = {e[0]: e[2] for e in IL.EFFECTS}
#: the harness's lamps: light n has LEDs 3n and on, RGB when n is odd
RGB, ONE = (3, 5, 11, 13), (6, 8, 12)
OURS = {3 * n + k for n in RGB for k in range(3)} | {3 * n for n in ONE}


@pytest.fixture
def project(tmp_path):
    p = str(tmp_path / "proj")
    os.makedirs(p)
    SF.save(p, True)
    F.save_initials(p, True)
    return p


# ---- the page --------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def machine(tmp_path_factory):
    made = {}

    def run(effect, *words, rate=8, lamps=None):
        if (effect, rate, lamps) not in made:
            exe = made[effect, rate, lamps] = str(tmp_path_factory.mktemp("lights") / "harness")
            subprocess.run(["gcc", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-Wno-unused-variable", "-I", S1, "-I", ENGINE,
                            "-DSHOW=%d" % EFFECT[effect], "-DRATE=%d" % rate, *(["-DLAMPS=" + lamps] if lamps else []), "-o", exe,
                            os.path.join(REPO, "tests", "s1_initials_harness.c"), "-lutil"], check=True)
        out = subprocess.run([made[effect, rate, lamps], *words], check=True, capture_output=True, text=True, timeout=60,
                             cwd=str(tmp_path_factory.mktemp("run"))).stdout
        assert "BAD " not in out and "KEPT" not in out and "TWICE" not in out and "LEAKS 0" in out, out
        head = re.search(r"LIGHTS layers (\d+) calls (\d+) held (\d+)", out)
        leds = {int(a): tuple(map(int, b)) for a, *b in re.findall(r"LED (\d+) changes (\d+) from (\d+) to (\d+)", out)}
        return out, tuple(map(int, head.groups())), leds
    return run


@on_linux
@pytest.mark.parametrize("effect", ["fire", "sparkle", "pulse", "chase", "rainbow"])
def test_every_lamp_moves_and_is_given_back(machine, effect):
    out, (layers, calls, held), leds = machine(effect, "s=500,70", "k=------srs", "lights", "over")
    assert layers == 1 and held == 0 and "LAYER 249" in out
    moving = OURS - ({3 * n + 2 for n in RGB} if effect == "fire" else set())      # a fire has no blue
    assert set(leds) == OURS and all(leds[i][0] >= 8 for i in moving), leds


@on_linux
def test_a_fire_is_red_to_yellow_and_never_out(machine):
    _out, _head, leds = machine("fire", "s=500", "k=----------", "lights", "over")
    for n in RGB:
        red, green, blue = (leds[3 * n + k] for k in range(3))
        assert red[1] >= 80 and red[2] == 255 and green[2] < 160 and blue[1:] == (0, 0)
    assert all(leds[3 * n][2] > 150 and leds[3 * n][1] < 60 for n in ONE)


@on_linux
def test_the_picked_color_is_the_one_shown(machine):
    _out, _head, leds = machine("pulse", "s=500", "k=------", "lights", "over")
    assert all(tuple(leds[3 * n + k][2] for k in range(3)) == (0x20, 0x80, 0xFF) for n in RGB)


@on_linux
@pytest.mark.parametrize("words", [["k=s"], ["k=ls"], ["k="], ["k=--", "die"], ["k=ssss", "over"], ["nobuttons"]])
def test_the_lamps_go_back_however_the_page_ends(machine, words):
    _out, (layers, calls, held), _leds = machine("fire", "s=500", *words, "lights", "over")
    assert held == 0 and layers == (words != ["nobuttons"])


@on_linux
def test_no_layer_to_spare_leaves_the_page_as_it_was(machine):
    out, (layers, calls, _held), _leds = machine("fire", "s=500", "k=ssss", "nolayer", "lights", "over", "read")
    assert (layers, calls) == (1, 0) and "no light layer" in out and '"score":500' in out.replace(" ", "")


@on_linux
def test_the_speed_changes_how_fast_it_goes(machine):
    def moves(rate):
        return machine("chase", "s=500", "k=----------", "lights", "over", rate=rate)[2][18][0]
    assert moves(8) * 1.7 < moves(16)


@on_linux
@pytest.mark.parametrize("effect", ["fire", "sparkle", "pulse", "chase", "rainbow"])
def test_the_slower_speeds_fade_from_step_to_step(machine, effect):
    """Each speed takes twice the time of the next, and its lamps glide: no change is a jump."""
    def jump(rate):
        out = machine(effect, "s=500", "k=----------", "lights", "over", rate=rate)[0]
        return int(re.search(r"JUMP (\d+)", out)[1])
    jumps = [jump(rate) for rate in (1, 2, 4)]
    assert jumps[0] < jumps[1] < jumps[2] <= 128 and jumps[0] <= 32, jumps


def test_every_speed_is_half_the_next():
    n = [s[2] for s in IL.SPEEDS]
    assert [s[0] for s in IL.SPEEDS] == ["slowest", "slower", "slow", "normal", "fast"] and n == [1, 2, 4, 8, 16]


@on_linux
@pytest.mark.parametrize("rate", [1, 4, 8, 16])
@pytest.mark.parametrize("effect", ["fire", "sparkle", "pulse", "chase", "rainbow"])
def test_a_playfield_of_color_lamps_never_floods_the_node_bus(machine, effect, rate):
    """70 RGB lamps: at most what the game's own busiest shows send (Game of Thrones: 680 to 790 a second), and every lamp gets its turn."""
    lamps = [n for n in range(3, 143, 2)]
    out, _head, leds = machine(effect, "s=500", "k=----------", "lights", "over", rate=rate, lamps=",".join(map(str, lamps)))
    assert int(re.search(r"BUSIEST (\d+)", out)[1]) <= 760
    moved = sum(3 * n in leds and max(leds[3 * n + k][0] for k in range(3)) >= 8 for n in lamps)
    assert moved == len(lamps) or (effect, rate) == ("sparkle", 1) and moved > len(lamps) / 2      # drawn at random, twice a second


def test_no_lights_leave_the_lamp_calls_out():
    with open(os.path.join(S1, "s1_initials.h"), encoding="utf-8") as f:
        text = f.read()
    lit = text.index("#if S1_INI_SHOW\n")
    assert "g_leda" not in text[:lit] and "s1_lamps.h" not in text[:lit]
    assert text[text.rindex("#else"):].replace("\n", " ").split("#endif")[0] == "#else static void ini_lights(void) {} "


# ---- the choice ------------------------------------------------------------------------------------------------------
def test_fire_as_it_comes_and_a_pick_is_kept(project):
    assert IL.choice(project) == IL.DEFAULT and IL.said(project) == "fire on the playfield lights"
    IL.choose(project, "effect", "pulse")
    IL.choose(project, "color", "#00FF80")
    SF.save(project, False, "")                                             # the feed's tick off: the picks stay
    SF.save(project, True, "")
    assert IL.choice(project) == {"effect": "pulse", "color": "#00ff80", "speed": "normal"}
    r = IL.row(project)
    assert r["has_color"] and r["has_speed"]
    IL.choose(project, "effect", "none")
    assert IL.said(project) == "" and not IL.row(project)["has_color"] and not IL.row(project)["has_speed"]


@pytest.mark.parametrize("field,value", [("effect", "lava"), ("color", "red"), ("color", None), ("speed", 3), ("what", "fire")])
def test_what_is_no_setting_is_refused_and_not_believed(project, field, value):
    from pinball_decryptor.core import staged_changes
    with pytest.raises(IL.LightsError):
        IL.choose(project, field, value)
    data = staged_changes.load(project)
    data[SF.STAGED_KEY]["lights"] = {field: value}
    staged_changes.save(project, data)
    assert IL.choice(project) == IL.DEFAULT


def test_the_network_tab_sets_it(project):
    from pinball_decryptor.webui import write_settings
    from pinball_decryptor.webui.tabs import modes as M
    said, shown = [], []
    tab = types.SimpleNamespace(_project_feed=lambda: F, _title_feed=lambda: None, project=lambda: project,
                                _say=said.append, _publish_feed=shown.append)
    set_it = getattr(M.ModesTab.set_score_feed_lights, "__wrapped__", M.ModesTab.set_score_feed_lights)
    assert "fire on the playfield lights" in write_settings._feed_spike1(project)
    assert set_it(tab, "effect", "chase") and set_it(tab, "speed", "fast") and shown == [project] * 2
    assert "lights: chase" in said[0] and "lights speed: fast" in said[1]
    assert M.ModesTab._feed_lights(project)["effect"] == "chase"
    assert set_it(tab, "effect", "lava") is False and set_it(tab, "nothing", "x") is False
    tab._project_feed = lambda: SF                                           # Spike 2 has no such page
    assert set_it(tab, "effect", "none") is False


def test_every_catalog_has_the_words():
    words = [IL.LABEL, IL.TIP, IL.COLOR_TIP, IL.SPEED_TIP] + [e[1] for e in IL.EFFECTS] + [s[1] for s in IL.SPEEDS]
    for lang in ("de", "es", "fr"):
        with open(os.path.join(REPO, "pinball_decryptor", "webui", "static", "i18n", lang + ".json"), encoding="utf-8") as f:
            d = json.load(f)
        assert [w for w in words if w not in d] == [], lang


# ---- the lamps and the build -----------------------------------------------------------------------------------------
PORTS = ("GOT_LE-1_37", "WN-1_55", "WWE_LE-1_35", "can_crusher-1_01_0", "ghostbusters_le-1_17", "primus-1_03_0")


def _fake(monkeypatch, lights):
    """A game program whose light table is *lights*: ``{name: (number, type, [leds])}``."""
    class Elf:
        syms = {"light_table_data": 0x1000, **{n: 1 for n in IL._NEED}, IL._ALLOC + "hjPFvjEj": 1}

        def read_u32(self, at):
            return 0x2000 + (at - 0x1000) // 8 * 16

        def read_vaddr(self, at, n):
            leds = {v[0]: v[2] for v in lights.values()}[(at - 0x2000) // 16]
            return leds[(at - 0x2000) % 16 // 2].to_bytes(2, "little")
    tool = types.SimpleNamespace(s1elf=lambda: types.SimpleNamespace(_Elf=lambda raw: Elf()), _rev=lambda e: {},
                                 _lights=lambda e, r: {k: (v[0], k, v[1]) for k, v in lights.items()})
    monkeypatch.setattr(IL, "_modes_tool", lambda: tool)
    return Elf


@pytest.mark.parametrize("port", PORTS)
def test_flashers_buttons_and_the_backbox_stay_the_games(port, monkeypatch):
    with open(os.path.join(S1, "ports", port + ".json"), encoding="utf-8") as f:
        ids = json.load(f)["lamp_ids"]
    _fake(monkeypatch, {k: (n, 1, [n]) for k, n in ids.items()})
    got = dict((name, n) for n, name in IL.lamps(b""))
    assert len(got) >= 20 and all(ids[k] == n for k, n in got.items())
    for name in got:
        assert not re.search(r"_fl$|^fl_|flash|flood|start|tournament|lockdown|topper|tilt|game_over|match_|ball_in_play", name), name
    assert set(ids) - set(got) and len(got) < 256


def test_an_led_two_lights_share_is_taken_once_and_not_from_a_flasher(monkeypatch):
    _fake(monkeypatch, {"arrow": (1, 2, [10, 11, 12]), "extra_ball": (2, 2, [10, 11, 12]), "left_fl": (3, 1, [20]),
                        "left_again": (4, 1, [20]), "sigil": (5, 1, [30])})
    assert IL.lamps(b"") == [(1, "arrow"), (5, "sigil")]


def test_the_build_gets_the_pick(project, monkeypatch):
    elf = _fake(monkeypatch, {"arrow": (4, 2, [10, 11, 12]), "sigil": (7, 1, [30])})
    IL.choose(project, "effect", "sparkle")
    IL.choose(project, "speed", "slow")
    text = IL.defines(project, b"")
    assert text.splitlines() == ["#define S1_INI_SHOW 2", "#define S1_INI_SHOW_RGB 0xFF8000", "#define S1_INI_SHOW_SPEED 4",
                                 "#define S1_INI_SHOW_LAMPS {4,7}"]
    assert text in S1V.data_header("x", "x", b"", b"", 0, [], (1, 0), S1V.NO_WIRING, {"ask": 9}, feed={"initials": True, "lights": text})
    IL.choose(project, "effect", "none")
    assert IL.defines(project, b"") == ""
    IL.choose(project, "effect", "fire")
    monkeypatch.setattr(elf, "syms", {"light_table_data": 0x1000})          # a program without the calls
    said = []
    assert IL.defines(project, b"", lambda m, k="": said.append(m)) == "" and "stay as they are" in said[0]
