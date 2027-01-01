"""PAD-2816: a Jersey Jack game's "Send scores?" and its name page are one show: the name page's music from the question on,
and an effect of the owner's pick on the playfield's lights."""
import glob
import json
import os
import re
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pinball_decryptor.core import initials_lights as IL                           # noqa: E402
from pinball_decryptor.plugins.jjp import score_feed as JF                   # noqa: E402
from test_pad2645_jjp_initials import (END2, LABEL, ONE, ROOT, URL, _player, folder, on_linux, harness,  # noqa: E402,F401
                                       stock, stock_harness)

ASKED = "initials\n"
OURS = ("lp_arrow", "lp_arrow_w", "lp_gi_left", "lp_gobstopper", "lp_shot_1", "lp_shot_2", "lp_start_song")
NOT_OURS = ("lp_other_model", "lp_fl_pops", "lp_start_button", "lp_cab_left", "lp_topper_star")


def _songs(log):
    return re.findall(r"SONG (.*)", log)


def _looks(log):
    """Each `lamps` step: ({lamp: color or None}, whether our layer is on)."""
    out, now = [], {}
    for name, v, layer in re.findall(r"LAMP (\S+) (\w+)|LAYER (\d)", log):
        if layer:
            out.append((now, layer == "1"))
            now = {}
        else:
            now[name] = None if v == "game" else tuple(bytes.fromhex(v))
    return out


# ---- the music -------------------------------------------------------------------------------------------------------
@on_linux
def test_the_name_pages_music_plays_from_the_question_to_the_last_name(stock):
    _got, log = stock(END2 % "JIM,BEA" + "wait 300; lamps; press; ended; wait 200; attract; wait 300")
    assert _songs(log) == ["end", "names", "end"]                       # one song all the way: never started again
    at = [log.index(x) for x in ("SONG names", "SCREEN ask", "NAME 1", "NAME 2")]
    assert at == sorted(at) and log.rindex("SONG end") > at[-1]
    assert "STATE 13" in log                                           # asking the game what it would play leaves no trace


@on_linux
def test_it_is_the_song_the_game_has_for_that_moment(stock, monkeypatch):
    monkeypatch.setenv("H_SONG", "1")                                   # Elton John: one for each band song
    _got, log = stock(END2 % "JIM,BEA" + "press; ended; wait 200")
    assert _songs(log) == ["end", "names of the other band song", "end"]


@on_linux
@pytest.mark.parametrize("answer", ["right; press", "wait 1600", "diag"])
def test_without_a_yes_the_games_music_and_lights_come_back(stock, answer):
    _got, log = stock(END2 % "JIM,BEA" + "wait 100; lamps; " + answer + "; ended; wait 200; lamps")
    assert _songs(log) == ["end", "names", "end"]
    asked, after = _looks(log)
    assert asked[1] and not after[1] and not any(after[0].values()) and None in after[0].values()


@on_linux
def test_a_game_that_names_no_song_keeps_its_music(stock, monkeypatch):
    monkeypatch.setenv("H_SHY", "1")
    got, log = stock(END2 % "JIM,BEA" + "press; ended; wait 200; attract; wait 700")
    assert _songs(log) == ["end"] and "music stays as it is" in log and len(got) == 3


@on_linux
def test_our_own_name_page_has_both_too(stock):
    _got, log = stock(ONE + "lamps; press; wait 100; lamps; press; press; press; wait 4500; lamps")
    assert "SCREEN type 1" in log and _songs(log) == ["end", "names", "end"]
    assert [on for _lamps, on in _looks(log)] == [True, True, False]


# ---- the lights ------------------------------------------------------------------------------------------------------
@on_linux
def test_a_fire_on_the_playfield_alone(stock):
    _got, log = stock(END2 % "JIM,BEA" + "wait 400; lamps; press; ended; wait 200; lamps")
    (lit, on), (after, still) = _looks(log)
    assert on and not still and set(after.values()) == {None}
    assert {n for n, v in lit.items() if v is not None} == set(OURS) and all(lit[n] is None for n in NOT_OURS)
    for n in ("lp_arrow", "lp_gobstopper", "lp_shot_1", "lp_shot_2"):
        r, g, b = lit[n]
        assert r >= 55 and g < r and b == 0, (n, lit[n])
    assert lit["lp_arrow_w"] == (0, 0, 0)                               # the white half of an RGB lamp washes the color out
    assert len(set(lit["lp_gi_left"])) == 1 and lit["lp_gi_left"][0] > 0
    assert "6 playfield" not in log and "7 playfield lamps play" in log


@on_linux
@pytest.mark.parametrize("effect", [e[0] for e in IL.EFFECTS if e[0] != IL.NONE])
def test_every_effect_moves_in_its_color_at_the_slowest_and_the_fastest(stock, effect):
    for speed in ("slowest", "fast"):
        _got, log = stock("start; score 1 5; gameend JIM; " + "wait 120; lamps; " * 9 + "press; ended",
                          ASKED + "lights %s #0000ff %s\n" % (effect, speed))
        looks = [lit for lit, _on in _looks(log)]
        colored = [lit[n] for lit in looks for n in ("lp_arrow", "lp_shot_1", "lp_shot_2", "lp_gobstopper")]
        assert len(looks) == 9 and len(set(colored)) > 1, (effect, speed, colored)
        if effect in ("sparkle", "pulse", "chase"):
            assert all(r == g == 0 for r, g, _b in colored) and any(b for _r, _g, b in colored)


@on_linux
@pytest.mark.parametrize("line,lit", [("lights none #ff8000 normal\n", False), ("lights nonsense red 7\n", True), ("lights \n", True)])
def test_no_lights_and_a_line_that_makes_no_sense(stock, line, lit):
    _got, log = stock(END2 % "JIM,BEA" + "wait 300; lamps; press; ended; wait 100", ASKED + line)
    (looks, on), = _looks(log)
    assert on == lit == any(v is not None for v in looks.values()) == ("playfield lamps play" in log)
    assert "names" in _songs(log)                                       # the music is not the lights' business


@on_linux
def test_the_lights_word_does_not_hide_the_room_lights(stock):
    _got, log = stock(END2 % "JIM,BEA" + "press; ended", ASKED + "lights pulse #00ff00 slow\nlight 1 wled http://10.0.0.9/json/state\n")
    assert "playfield lamps play" in log


@on_linux
def test_nobody_is_asked_then_nothing_plays(stock):
    _got, log = stock("start; score 1 5000; gameend JIM; wait 300; lamps; ended; attract; wait 200", "")
    assert _songs(log) == ["end"] and "playfield lamps play" not in log


@on_linux
def test_the_lamps_of_every_title_are_playfield_lamps(stock):
    bad = re.compile(r"(^|_)(fl|flash|spot|cab|cabinet|topper|hotrail|backpanel|beacon)(_|$)|start_button|action_button|tilt_warning")
    seen = 0
    for path in sorted(glob.glob(os.path.join(ROOT, "tools", "jjp_emu", "**", "*.json"), recursive=True)):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        names = sorted(set(re.findall(r'"(lp_[a-z0-9_]+)"', text)))
        if len(names) < 60:
            continue
        seen += 1
        _got, log = stock("; ".join("ours " + n for n in names))
        ours = {n for n, v in re.findall(r"OURS (\S+) (\d)", log) if v == "1"}
        assert len(ours) >= 40, (path, len(ours), len(names))
        assert [n for n in ours if bad.search(n[3:])] == [], path
    assert seen >= 9


# ---- the setting -----------------------------------------------------------------------------------------------------
def test_the_pick_is_kept_through_every_other_save(folder):
    JF.save(LABEL, True, URL)
    JF.save_initials(LABEL, True)
    assert JF.initials_lights(LABEL) == IL.DEFAULT
    with open(JF.cfg_path(LABEL), encoding="utf-8") as f:
        assert "lights" not in f.read()                                 # as it comes: no line for it
    JF.save_initials_lights(LABEL, "effect", "chase")
    JF.save_initials_lights(LABEL, "color", "#00FF80")
    JF.save_initials_lights(LABEL, "speed", "slow")
    want = {"effect": "chase", "color": "#00ff80", "speed": "slow"}
    JF.save(LABEL, False)
    JF.save_live(LABEL, True)
    JF.save_initials(LABEL, False)
    JF.save_initials(LABEL, True)
    JF.save(LABEL, True)
    assert JF.initials_lights(LABEL) == want and JF.load(LABEL) == (True, URL) and JF.live_on(LABEL)
    with open(JF.cfg_path(LABEL), encoding="utf-8") as f:
        assert "\nlights chase #00ff80 slow\n" in f.read()
    for field, v in IL.DEFAULT.items():
        JF.save_initials_lights(LABEL, field, v)
    with open(JF.cfg_path(LABEL), encoding="utf-8") as f:
        assert "lights" not in f.read()


def test_the_pick_is_kept_with_the_feed_cleared_and_in_a_campaign(folder, monkeypatch):
    JF.save_initials_lights(LABEL, "effect", "none")
    assert os.path.isfile(JF.cfg_path(LABEL)) and JF.initials_lights(LABEL)["effect"] == "none"
    JF.save(LABEL, True, URL)
    JF.save_initials(LABEL, True)
    JF.save_initials_lights(LABEL, "color", "#123456")
    want = JF.initials_lights(LABEL)
    from pinball_decryptor.plugins.stern import online_coop as OC
    monkeypatch.setattr(JF._F, "online_wanted", lambda label: {"url": "http://10.0.0.9/report"})
    monkeypatch.setattr(OC, "cfg_lines", lambda oc: ["online Ghost Hunt"])
    JF.save(LABEL, True)                                                # written as a campaign's file
    with open(JF.cfg_path(LABEL), encoding="utf-8") as f:
        text = f.read()
    assert "# own %s initials lights:none:#123456:normal\n" % URL in text and "\nlights" not in text
    assert JF.initials_lights(LABEL) == want and JF.load(LABEL) == (True, URL) and JF.initials_on(LABEL)


@pytest.mark.parametrize("field,value", [("effect", "lava"), ("color", "red"), ("color", None), ("speed", 3), ("what", "fire")])
def test_what_is_no_setting_is_refused(folder, field, value):
    with pytest.raises(IL.LightsError):
        JF.save_initials_lights(LABEL, field, value)
    assert JF.initials_lights(LABEL) == IL.DEFAULT


def test_the_machine_knows_every_effect_and_speed():
    with open(os.path.join(ROOT, "tools", "jjp_emu", "jjp_initials.c"), encoding="utf-8") as f:
        c = f.read()
    fx = re.search(r"const fx\[\] = \{(.*?)\}", c)[1]
    assert set(re.findall(r'"(\w+)"', fx)) == {e[0] for e in IL.EFFECTS}
    assert re.findall(r'\{ "(\w+)", (\d+) \}', c[c.index("speeds[] ="):c.index("speeds[] =") + 300]) == [
        (v, str(n)) for v, _word, n in IL.SPEEDS]


def test_the_network_tab_sets_it_for_a_jersey_jack_game(folder):
    from pinball_decryptor.webui.tabs import modes as M
    JF.save(LABEL, True, URL)
    said, changed, state = [], [], {}
    tab = types.SimpleNamespace(_title_feed=lambda: (JF, LABEL), _say=said.append, _title_feed_changed=changed.append,
                                set=lambda **kw: state.update(kw), FEED_URL_TIP="", _feed_published=lambda: None)
    M.ModesTab._publish_feed_title(tab)
    assert state["feed_lights"] is None                                 # nobody is asked: no row
    JF.save_initials(LABEL, True)
    M.ModesTab._publish_feed_title(tab)
    assert state["feed_lights"]["effect"] == "fire" and state["feed_lights"]["label"] == IL.LABEL
    set_it = getattr(M.ModesTab.set_score_feed_lights, "__wrapped__", M.ModesTab.set_score_feed_lights)
    assert set_it(tab, "effect", "chase") and set_it(tab, "speed", "fast") and changed == [LABEL] * 2
    assert "lights: chase" in said[0] and "lights speed: fast" in said[1]
    assert set_it(tab, "effect", "lava") is False and set_it(tab, "nothing", "x") is False
    M.ModesTab._publish_feed_title(tab)
    assert state["feed_lights"]["effect"] == "chase" and state["feed_lights"]["has_color"]


def test_a_maker_whose_machines_cannot_ask_has_no_lights_row(folder, monkeypatch):
    from pinball_decryptor.plugins.spooky import score_feed as SP
    from pinball_decryptor.webui.tabs import modes as M
    assert not hasattr(SP, "save_initials_lights")
    tab = types.SimpleNamespace(_title_feed=lambda: (SP, "x"), _say=lambda s: None)
    set_it = getattr(M.ModesTab.set_score_feed_lights, "__wrapped__", M.ModesTab.set_score_feed_lights)
    assert set_it(tab, "effect", "chase") is False


def test_every_catalog_has_the_words():
    for lang in ("de", "es", "fr"):
        with open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "i18n", lang + ".json"), encoding="utf-8") as f:
            d = json.load(f)
        assert re.sub(r"\b\d+\b", "{}", JF.INITIALS_TIP) in d, lang
