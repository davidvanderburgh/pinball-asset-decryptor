"""PAD-2747: the Practice menu lists the game's own modes on Spooky, BoF, American Pinball and Dutch Pinball too."""
import os
import re
import sys

import pytest

from pinball_decryptor.plugins import title_store as TS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODES = os.path.join(ROOT, "tools", "spooky_emu", "modes")
sys.path.insert(0, MODES)
sys.path.insert(0, os.path.join(MODES, "proc"))
import practice_games as PG  # noqa: E402

PROC = ("alice_cooper", "rick_and_morty", "big_lebowski", "galactic_tank_force", "bbq", "hot_wheels", "houdini",
        "legends_of_valhalla", "oktoberfest")
GODOT = ("labyrinth", "dune", "winchester", "bonjovi", "legends_of_tera")
UNITY = {"halloween_78": "pc", "ultraman": "pc", "texas_chainsaw": "pc", "beetlejuice": "bj", "evil_dead": "ed",
         "scooby_doo": "scooby"}


def _read(*path):
    with open(os.path.join(MODES, *path), encoding="utf-8") as f:
        return f.read()


def _ports(key):
    SM = TS.store(key)
    return {t["label"]: SM.load_port(t["label"]) for t in SM.titles()}


def test_every_game_of_the_list_has_a_runtime():
    assert set(PG.GAMES) == set(PROC) | set(GODOT) | set(UNITY)


@pytest.mark.parametrize("game", sorted(PG.GAMES))
def test_names_and_ids_fit_the_menu(game):
    ids, names = zip(*PG.GAMES[game])
    assert len(set(ids)) == len(ids) and len(set(names)) == len(names)
    assert len(ids) <= 64                                            # what a runtime keeps of a repeated title.cfg line
    for i, n in PG.GAMES[game]:
        assert re.fullmatch(r"\w+", i), i
        assert n == n.upper() and 0 < len(n) <= 31 and not set(n) & set("#|"), n


@pytest.mark.parametrize("game", PROC)
def test_a_python_game_starts_exactly_what_its_menu_lists(game):
    import padown_proc
    assert set(padown_proc.STARTERS[game]) == {i for i, _ in PG.GAMES[game]}


@pytest.mark.parametrize("game", [g for g in UNITY if g not in ("beetlejuice", "scooby_doo")])
def test_a_unity_game_has_a_start_for_each_line(game):
    src = _read("unity", "own_%s.cs" % UNITY[game])
    tcm, rest = src.split("#else") if "#else" in src else ("", src)
    src = tcm if game == "texas_chainsaw" else rest
    for i, _ in PG.GAMES[game]:
        if re.match(r"incidental[0-5]$", i) or i.startswith("sub"):   # numbered, or a name of the game's own door list
            continue
        assert '"%s"' % i in src[src.index("void Start("):], i


def test_the_numbered_unity_modes_are_numbers():
    for game, word in (("beetlejuice", "mode"), ("scooby_doo", "case")):
        assert all(re.fullmatch(word + r"\d+", i) for i, _ in PG.GAMES[game])


@pytest.mark.parametrize("game", GODOT)
def test_a_godot_game_has_its_starter(game):
    assert '"%s":' % game in _read("godot", "pad_own.gd")


@pytest.mark.parametrize("key", ("spooky", "bof", "ap", "dp"))
def test_every_title_offers_its_own_modes_or_says_why_not(key):
    none = {t.split("-")[0] for t, port in _ports(key).items() if not PG.of(port)}
    # pinHeck games run closed board code, and Alice's Adventures in Wonderland closed rules: nothing there to start
    allowed = {"rob_zombie", "jetsons", "dominos", "dominos_spectacular"} if key == "spooky" else \
        {t.split("-")[0] for t in _ports("dp") if t.startswith("AAIW")} if key == "dp" else set()
    assert none <= allowed, none - allowed


def test_a_mode_an_older_version_lacks_is_not_on_its_menu():
    new = {i for i, _ in PG.of({"game": "legends_of_tera", "version": "2025.10.08"})}
    old = {i for i, _ in PG.of({"game": "legends_of_tera", "version": "2025.03.01"})}
    assert new - old == {"toon_earthquake", "factory_mayhem"} and old < new


@pytest.mark.parametrize("key,start", [("spooky", "evil_dead"), ("spooky", "alice_cooper"), ("bof", "dune"), ("ap", "bbq")])
def test_the_lines_are_staged_only_with_practice_on(tmp_path, key, start):
    SM = TS.store(key)
    port = [p for t, p in _ports(key).items() if t.startswith(start)][-1]
    for state in ("on", "off"):
        src, out = tmp_path / ("src_" + state), tmp_path / ("out_" + state)
        src.mkdir()
        (src / "title.cfg").write_text("coop = on\npractice = %s\n" % state)
        SM.mk().stage(str(src), str(out), port)
        cfg = next(os.path.join(d, "title.cfg") for d, _, fs in os.walk(out) if "title.cfg" in fs)
        with open(cfg, encoding="utf-8") as f:
            lines = [ln for ln in f.read().splitlines() if ln.startswith("practice_game")]
        assert lines == (PG.cfg_lines(port) if state == "on" else [])


def test_the_runtimes_keep_every_line():
    assert re.search(r'\{ "practice_game", 64 \}', _read("unity", "PadModes.cs"))
    assert re.search(r'"practice_game": 64', _read("godot", "pad_modes.gd"))


# ---------------------------------------------------------------- faults the emulator runs found
class _Mode(object):
    def __init__(self, trough):
        self.on, self.trough, self.sent = False, trough, 0

    def start(self):
        self.on = True

    def stop(self):
        self.on = False
        self.trough.serve()
        self.trough.drain_callback = None            # Hot Wheels' Redline: "put back" what it never kept

    def is_started(self):
        return self.on

    def add_ball(self):
        self.sent += 1


class _Trough(object):
    def __init__(self):
        self.served, self.drain_callback = 0, "the game's"

    def serve(self):
        self.served += 1


class _Game(object):
    def __init__(self, name):
        self.trough = _Trough()
        self.registered_modes = {name: _Mode(self.trough)}


def test_a_mode_that_keeps_the_balls_lets_go_of_them():
    import padown_proc
    g = _Game("Redline")
    m = g.registered_modes["Redline"]
    m.start()
    padown_proc.STOPS["hot_wheels"]["redline"](g)
    assert not m.on and g.trough.served == 0
    assert g.trough.drain_callback == "the game's"     # the last ball ends the game
    g.trough.serve()
    assert g.trough.served == 1                        # and the next game gets its ball


def test_a_stopped_modes_intro_sends_out_no_ball():
    import padown_proc
    g = _Game("DuckDerby")
    m = g.registered_modes["DuckDerby"]
    padown_proc.STARTERS["oktoberfest"]["duck_derby"][0](g)
    m.add_ball()
    m.on = False
    m.add_ball()
    assert m.sent == 1


@pytest.mark.parametrize("menu,want", (({"open": True, "armed": None}, "regular"), ({"open": False, "armed": None}, "bowling")))
def test_lebowskis_own_game_menu_does_not_pick_for_the_practice_menu(monkeypatch, menu, want):
    from types import SimpleNamespace as NS
    monkeypatch.syspath_prepend(os.path.join(ROOT, "tools", "proc_modes"))
    import padmodes_dp as DP
    under = NS(on=True)
    under.is_enabled, under.disable = lambda: under.on, lambda: setattr(under, "on", False)
    main = NS(game_mode="bowling")
    main.reset_game_mode = lambda: setattr(main, "game_mode", "regular")
    here = NS(instance=NS(is_active=True))
    monkeypatch.setitem(sys.modules, "game", NS(Main=NS(instance=main)))
    monkeypatch.setitem(sys.modules, "game.modes", NS(Attract=here, AttractMenu=NS(instance=under),
                                                      highscore=NS(HighscoreMatch=here)))
    monkeypatch.setattr(DP, "_pm", lambda: NS(PRACTICE=menu))
    DP._regular_game()
    assert main.game_mode == want and under.on == (want == "bowling")


def test_a_toon_cut_off_in_its_intro_still_ends():
    own, run = _read("godot", "pad_own.gd"), _read("godot", "pad_modes.gd")
    body = own.split("func unstick(", 1)[1].split("\nfunc ", 1)[0]
    assert "finishing_up" in body and "num_balls_in_play > 0" in body and "t.call(over)" in body
    assert '"wrap_up"' in body and '"ending_finished"' in body      # Factory Mayhem and Tazmania end with the second
    count = own.split("func _recount(", 1)[1].split("\nfunc ", 1)[0]      # Factory Mayhem counts its last ball away
    assert "tr.num_balls_in_play = 1" in count and "tr.check_switches()" in count and "_recount(m, now)" in body
    play = run.split("func pr_play(", 1)[1].split("\nfunc ", 1)[0]
    assert play.index("own.unstick(") < play.index("if pr_ball_at < 0.0:")      # the ball is ending: nothing below runs


def test_evil_deads_held_balls_wait_and_midnight_madness_ends():
    lane = _read("unity", "PadMix.cs")
    assert "Practice.DrainingOwn ? RestOwn : Rest" in lane      # Hero From The Sky keeps two balls in the lanes for 7.5 s
    assert "m.timeOver()" in _read("unity", "own_ed.cs").split("void SaveOff()", 1)[1].split("public static", 1)[0]


def test_the_initials_after_the_last_ball_are_no_ball():
    track = _read("unity", "PadModes.cs").split("public void Track(", 1)[1].split("internal bool Playing", 1)[0]
    assert "(of <= 0 || ball <= of)) OnBallStart();" in track
