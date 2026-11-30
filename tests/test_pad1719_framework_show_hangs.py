"""PAD-1719: the framework's light shows 12 and 19 stop the game when one of ours starts them by number on every
Spike 2 title (the show reel, 2026-11-30: each played alone on every title's newest build), so every build refuses
them - the app's checks and the runtime alike - with no line in the port; a port's own ``show_hangs`` adds to them
(Guardians LE 1.15's 229)."""
import glob
import os
from types import SimpleNamespace

import pytest

from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import mode_project as MP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")


def _port(key):
    return MP.profile_from_port(os.path.join(SDK, "ports", key + ".port"))


def test_framework_hangs_are_twelve_and_nineteen():
    assert MP.FRAMEWORK_SHOW_HANGS == (12, 19)
    assert MP._show_hangs(None) == ()
    assert MP._show_hangs({"text": {}}) == (12, 19)                     # a derived port with no line of its own
    assert MP._show_hangs({"text": {"show_hangs": "229 # why"}}) == (12, 19, 229)
    assert MP._show_hangs({"text": {"show_plays": "12"}}) == (19,)            # a build that plays one of them


@pytest.mark.parametrize("key", ["rush_le-1.19", "rush_le-1.18", "rush_pro-1.19", "guardians_le-1.15",
                                 "guardians_le-1.14", "guardians-1.15"])
def test_rush_and_guardians_refuse_twelve_and_nineteen(key):
    p = _port(key)
    assert {12, 19} <= set(p.show_hangs)
    assert MP.show_checked(p, 12) == "hangs" and MP.show_checked(p, 19) == "hangs"
    assert not MP.game_show_ok(p, "#12") and not MP.game_show_ok(p, "#19") and MP.game_show_ok(p, "#13")
    spec = SimpleNamespace(show_start="#12", show_end="#19", show_hit="")
    said = MP.validate_shows(spec, p)
    assert sum("stops the game" in w for w in said) == 2
    prog = {"scripts": [{"hat": {"kind": "mode_start"}, "do": [{"op": "game_show", "name": "#19"}]}]}
    assert any("stops the game" in w for w in BM.problems(prog, **BM.card_checks(p)) if "light show 19" in w)


def test_guardians_le_also_refuses_its_own_229():
    for key in ("guardians_le-1.15", "guardians_le-1.14"):
        assert _port(key).show_hangs == (12, 19, 229)
        assert not MP.game_show_ok(_port(key), "#229") and MP.game_show_ok(_port(key), "#228")


def test_jurassic_park_1_16_plays_twelve_but_not_nineteen():
    for key in ("jurassic_park_le-1.16", "jurassic_park_pro-1.16"):
        p = _port(key)
        assert p.show_hangs == (19,)
        assert MP.game_show_ok(p, "#12") and not MP.game_show_ok(p, "#19")
    assert _port("jurassic_park_the_pin-1.05").show_hangs == (12, 19)       # it stops on both, as everywhere


def test_every_port_that_plays_shows_by_number_refuses_them():
    ports = [p for p in sorted(glob.glob(os.path.join(SDK, "ports", "*.port")))
             if "value show_count" in open(p, encoding="utf-8", errors="replace").read()]
    assert len(ports) > 60
    for path in ports:
        p = MP.profile_from_port(path)
        plays = MP.parse_numbers(MP.read_port(path)["text"].get("show_plays", ""))
        assert plays <= {12}, path                                         # only Jurassic Park 1.16's, measured
        for n in (12, 19):
            assert (n in p.show_hangs) != (n in plays), (path, n)
            assert MP.game_show_ok(p, "#%d" % n) == (n in plays), (path, n)


def test_the_runtime_refuses_them_with_no_port_line():
    src = open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8").read()
    body = src[src.index("static int show_hangs(int num)"):]
    body = body[:body.index("\n}\n")]
    assert '(num == 12 || num == 19) && !port_text_lists("show_plays", num)) return 1;' in body
    assert 'return port_text_lists("show_hangs", num);' in body
