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
