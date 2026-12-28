"""PAD-2493: a mode picked from a list, what ends it, and its scoring shots lit: the keys, the shot-to-insert ties and
what is written into the copy of a mode that goes on the game (JJP, Spooky, Pinball Brothers, Barrels of Fun,
American Pinball, Dutch Pinball)."""
import glob
import importlib.util
import json
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TIES = os.path.join(ROOT, "tools", "mode_ties")
PORTS = [p for d in ("bof_emu/modes", "jjp_emu/modes", "pb_modes", "proc_modes", "spooky_emu/modes",
                   "dp_emu/modes", "cgc_emu/modes", "pedretti_emu/modes", "padvm/s1")
         for p in sorted(glob.glob(os.path.join(ROOT, "tools", *d.split("/"), "ports", "*.json")))]


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "tools", *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def ties():
    return _load("pad_ties_t2493", "mode_ties", "ties.py")


@pytest.fixture(scope="module")
def spk():
    return _load("pad_mkspkmodes_t2493", "spooky_emu", "modes", "mkspkmodes.py")


@pytest.fixture(scope="module")
def jjp():
    return _load("pad_mkjjpmodes_t2493", "jjp_emu", "mkjjpmodes.py")


def _port(part):
    p = next(p for p in PORTS if os.path.basename(p).startswith(part))
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def test_every_tie_names_a_switch_and_lamps_of_every_version_of_its_game(ties):
    games = set()
    for p in PORTS:
        with open(p, encoding="utf-8") as f:
            port = json.load(f)
        if "switches" not in port:
            continue
        assert ties.check(port) == [], p
        if ties.load(port):
            games.add(port["game"])
    assert games == {f[:-5] for f in os.listdir(TIES) if f.endswith(".json")}
    assert len(games) >= 32


@pytest.mark.parametrize("v, want", [
    ("", (None, "drain", "")), ("drain", (None, "drain", "")), ("Clock", (None, "clock", "")),
    ("event multiball_end", (None, "event", "multiball_end"))])
def test_ends_on_reads(ties, v, want):
    assert ties.parse_ends_on(v) == want


@pytest.mark.parametrize("v", ["event", "event nope", "never", "event ball_start", "event last_ball"])
def test_ends_on_refuses(ties, v):
    assert ties.parse_ends_on(v)[0]


def test_light_shots_reads(ties):
    assert ties.parse_light_shots("#FF0000") == (None, "#ff0000", "blink")
    assert ties.parse_light_shots("00ff00 chase") == (None, "#00ff00", "chase")
    assert ties.parse_light_shots("off")[1] is None and ties.parse_light_shots("")[1] is None
    assert ties.parse_light_shots("red")[0] and ties.parse_light_shots("#ff0000 strobe")[0]


def test_only_a_place_a_ball_sits_in_holds_it(ties):
    assert ties.rests("juno_scoop") and ties.rests("rightVuk") and ties.rests("left_eject")
    assert not ties.rests("left_orbit") and not ties.rests("scoop_target") and not ties.rests("top_saucer_shield_single_drop")


def _mode(d, text, title="", fn="a.mode"):
    (d / fn).write_text("name = A\n" + text, encoding="utf-8")
    (d / "title.cfg").write_text(title, encoding="utf-8")


def test_the_staged_mode_names_the_lamps_and_the_buttons(tmp_path, spk):
    port = _port("beetlejuice")
    _mode(tmp_path, "start = juno_scoop\nshots = left_orbit\nseconds = 20\nstarts_on = select\nselect_title = PICK\n"
                    "light_shots = #ff0000 pulse\n")
    modes, problems = spk.check_modes(str(tmp_path), port)
    assert problems == []
    lines = spk.mode_file(str(tmp_path), modes[0], port).decode("utf-8").splitlines()
    assert "shot_lamps = LEFT ORBIT ARROW" in lines or any(ln.startswith("shot_lamps = ") for ln in lines)
    assert "shot_lamp_color = #ff0000" in lines and "shot_lamp_pattern = pulse" in lines
    assert "select_hold = juno_scoop" in lines
    b = next(ln for ln in lines if ln.startswith("select_buttons = ")).split(" = ")[1].split()
    assert len(b) == 3 and all(x in port["switches"] for x in b)


def test_a_mode_with_none_of_the_keys_goes_on_as_the_persons_own_file(tmp_path, spk):
    port = _port("beetlejuice")
    _mode(tmp_path, "start = juno_scoop\nshots = left_orbit\nseconds = 20\n")
    modes, _p = spk.check_modes(str(tmp_path), port)
    assert spk.mode_file(str(tmp_path), modes[0], port) == os.path.join(str(tmp_path), "a.mode")


def test_a_title_line_ties_a_shot_over_pads_own(tmp_path, jjp):
    port = _port("GunsNRoses")
    lamp = port["lamps"][0]
    shot = port["switches"][0]
    _mode(tmp_path, "start = %s\nshots = %s\nseconds = 20\nlight_shots = #00ff00\n" % (shot, shot),
          "shot_lamp = %s %s\n" % (shot, lamp))
    modes, problems = jjp.check_modes(str(tmp_path), port)
    assert problems == []
    jjp.write_shot_lamps(str(tmp_path), modes, port)
    text = (tmp_path / jjp.SHOT_LAMPS_CFG).read_text(encoding="utf-8")
    assert [x for x in text.splitlines() if not x.startswith("#")] == [" ".join(["a.mode", "#00ff00", "blink", lamp])]


@pytest.mark.parametrize("text, says", [
    ("starts_on = select\nseconds = 20\n", "needs start switches"),
    ("start = juno_scoop\nends_on = clock\nseconds = 0\n", "nothing would end"),
    ("start = juno_scoop\nseconds = 20\nends_on = event ball_start\n", "once the ball is over"),
    ("start = juno_scoop\nseconds = 20\nlight_shots = #ff0000\n", "no shot to light"),
    ("start = juno_scoop\nseconds = 20\nstarts_on = select\nselect_title = %s\n" % ("X" * 33), "32 characters")])
def test_the_check_says_what_could_never_happen(tmp_path, spk, text, says):
    _mode(tmp_path, text)
    problems = spk.check_modes(str(tmp_path), _port("beetlejuice"))[1]
    assert any(says in p for p in problems), problems


def test_a_lamp_named_with_spaces_goes_on_the_game_as_one_word(ties):
    seen = 0
    for name in ("beetlejuice", "scooby", "evil_dead"):
        port = _port(name)
        for sw in ties.load(port):
            lamps, missing = ties.lit({"shots": sw, "light_shots": "#ff0000"}, port)
            assert lamps and not missing and not [x for x in lamps if " " in x]
            assert set(lamps) <= {ties.token(x) for x in port["lamps"]}
            seen += 1
    assert seen > 10


def test_a_listed_mode_cannot_run_inside_another(ties):
    m = {"name": "A", "start": "x", "starts_on": "select", "inside": "b"}
    assert any("never opens" in p for p in ties.problems("a.mode", m, {"switches": ["x"]}))
    assert not any("never opens" in p for p in ties.problems("a.mode", dict(m, inside=""), {"switches": ["x"]}))
