"""PAD-1715: every Godzilla showcase video mode pays the game for how far the player got, not a flat floor.

David at the machine: "The first couple video modes seem to not give an actual score back to the game. They all seem to
have the same score at the end of them. The Tokyo Twilight one seemed to work". One score scale of 10 for all four
left Bay Run's full clear (7,750 video points) at 250,000 + 77,500, under the 500,000 floor: every play of it paid the
floor exactly, and Block City and Titan Clash short of flawless the same or within a hair of it.
"""
import importlib.util
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module")
def gen():
    pytest.importorskip("numpy")
    pytest.importorskip("PIL")
    spec = importlib.util.spec_from_file_location("make_godzilla_video_modes",
                                                  os.path.join(ROOT, "scripts", "make_godzilla_video_modes.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def paid(p, video_score, kills=0):
    """vm_pays.h for a play that is not flawless: the start, the play's points scaled, each kill, then the floor."""
    pts = p["start_score"] + video_score * p["score_scale"]
    pts += kills * sum(a["amount"] for a in p["awards"] if a["when"] == "each_kill" and a["award"] == "score")
    return max(pts, p["floor"])


# each mode's full clear as the test player scores it (vm_cli --bot, every seed alike)
CLEARS = {"tokyo_twilight": 18900, "titan_clash": 26600, "block_city": 22050, "bay_run": 7750}


@pytest.mark.parametrize("mode", sorted(CLEARS))
def test_a_full_clear_pays_well_above_the_floor_and_alike_in_every_mode(gen, mode):
    p = gen.pays("a", "b", mode + "_best", CLEARS[mode])
    clear = paid(p, CLEARS[mode])
    assert clear >= 4 * p["floor"], (mode, clear)
    assert abs(clear - p["start_score"] - gen.CLEAR_PAYS) <= gen.CLEAR_PAYS // 50, (mode, clear)


@pytest.mark.parametrize("mode", sorted(CLEARS))
def test_how_far_the_player_got_changes_what_the_game_is_paid(gen, mode):
    p = gen.pays("a", "b", mode + "_best", CLEARS[mode])
    quarter, half, clear = (paid(p, CLEARS[mode] * k // 4) for k in (1, 2, 4))
    assert p["floor"] < quarter < half < clear, (mode, quarter, half, clear)


def test_every_mode_in_the_generator_gives_its_own_clear_score(gen):
    src = open(os.path.join(ROOT, "scripts", "make_godzilla_video_modes.py"), encoding="utf-8").read()
    for mode, clear in CLEARS.items():
        assert '"%s_best", %d)' % (mode, clear) in src, mode
