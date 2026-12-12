"""PAD-2036: Pinball Brothers Blocks modes gain Spike 2's light shows (drawn ones over the lamps' places, and the
game's own), the HUD's gauge, the panel's number and menus picked with the flippers."""
import json
import os
import re
import sys

import pytest

from pinball_decryptor.plugins.pb import custom_modes as PM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools", "pb_modes")
sys.path.insert(0, TOOLS)
import pbblocks as B  # noqa: E402
import proof_pb2036 as P  # noqa: E402

PORTS = sorted(f[:-5] for f in os.listdir(os.path.join(TOOLS, "ports")) if f.endswith(".json"))
PROVEN = ("queen-2.1G", "alien-4.1.2", "abba-1.45", "predator-1.0.1")
NEW = {"hats": {"menu_pick"}, "ops": {"show", "game_show", "hud_gauge", "hud_progress", "menu_open", "menu_close"},
       "values": {"menu_pick"}}


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


def _prog(*do, hat=None, **extra):
    return dict({"vars": [], "timers": [], "scripts": [{"hat": hat or {"kind": "mode_start"}, "do": list(do)}]}, **extra)


@pytest.mark.parametrize("label", PORTS)
def test_every_port_places_its_lamps_and_names_its_shows(label):
    port = PM.load_port(label)
    xy = port["lamp_xy"]
    assert len(xy) >= 20 and all(0 <= x <= 300 and 0 <= y <= 600 for x, y in xy.values())
    assert set(xy) <= set(port["lamp_ids"])
    assert port["game_shows"] and all(isinstance(i, int) for i in port["game_shows"].values())
    assert {"leff_start", "leff_stop"} <= set(port["addr"])
    assert None not in B.menu_buttons(port)


@pytest.mark.parametrize("label", PORTS)
def test_the_palette_offers_the_new_blocks(label):
    cat = B.catalogue(PM.load_port(label))
    for k, v in NEW.items():
        assert v <= set(cat[k])


def test_a_game_without_places_shows_or_buttons_is_not_offered_them():
    port = PM.load_port("queen-2.1G")
    assert "show" not in B.catalogue(dict(port, lamp_xy={}))["ops"]
    assert "game_show" not in B.catalogue(dict(port, game_shows={}))["ops"]
    sw = {k: v for k, v in port["switch_ids"].items() if k.lower() != "left_button"}
    cat = B.catalogue(dict(port, switch_ids=sw))
    assert "menu_open" not in cat["ops"] and "menu_pick" not in cat["hats"] and "menu_pick" not in cat["values"]


def test_the_runtime_knows_the_new_words():
    h = _read("tools", "padvm", "pbblocks.h")
    body = re.search(r"PB_W\[\]\s*=\s*\{(.*?)\};", h, re.S).group(1)
    assert re.findall(r'"([^"]*)"', body) == list(B.WORDS)
    for w in ("pick", "fx", "gshow", "gauge", "prog", "mopen", "mclose", "pk"):
        assert w in B.WORDS
    assert '"leff_start"' in _read("tools", "padvm", "pbmodes.h")
    # a held menu hides the flippers and Action from the game on both boards
    assert "pm_menu_hides(sw)" in _read("tools", "padvm", "padvm_pbio.c")
    assert "pm_menu_hides(sw)" in _read("tools", "padvm", "pbio_fast.h")
    assert "any open menu: the clock stands still" in h


def test_the_check_says_what_is_wrong():
    port = PM.load_port("queen-2.1G")
    names = PM.blocks_names(port, "")
    n = lambda v: {"k": "num", "v": v}                                   # noqa: E731
    out = B.problems(_prog({"op": "game_show", "name": "no_such_show"}), names, port)
    assert out
    out = B.problems(_prog({"op": "hud_gauge", "count": 40, "value": n(1)}), names, port)
    assert out
    out = B.problems(_prog({"op": "show", "show": "mine", "name": "Nope"}), names, port)
    assert out
    gs = sorted(port["game_shows"])[0]
    ok = _prog({"op": "show", "show": "rainbow"}, {"op": "game_show", "name": gs},
               {"op": "hud_gauge", "value": n(2)}, {"op": "hud_progress", "value": n(5)})
    assert B.problems(ok, names, port) == []


@pytest.mark.parametrize("label", PROVEN)
def test_the_proof_mode_uses_every_new_block_and_reaches_padmodes_cfg(label, tmp_path, capsys):
    """The emulator proof's mode SHO (proof_pb2036.sh plays it) passes the check and lands as padmodes.cfg lines."""
    assert P.main(label, str(tmp_path)) == 0
    port = PM.load_port(label)
    prog = P.program(port)
    used = {"hats": set(), "ops": set(), "values": set()}
    J = B.jb()
    for s in prog["scripts"]:
        used["hats"].add(s["hat"]["kind"])

        def st(b, _p):
            used["ops"].add(b["op"])
            for v in J._values({k: x for k, x in b.items() if k not in ("then", "else")}):
                used["values"].add(v.get("k"))
        J._walk(s["do"], st, [])
    for k, v in NEW.items():
        assert v - {"menu_close"} <= used[k], k
    cfg = (tmp_path / "vm" / "padmodes.cfg").read_text(encoding="utf-8").splitlines()
    first = lambda w: [ln for ln in cfg if ln.split(" ", 1)[0] == w]  # noqa: E731
    assert first("bxy") and first("bgi") and len(first("bfx")) == 2 and len(first("bmenu")) == 2
    assert first("bbuttons")[0].split()[1:] == [str(x) for x in B.menu_buttons(port)]
    bs = " ".join(first("bs"))
    for w in ("fx 0", "gshow", "gauge 5", "prog", "mopen 0", "mopen 1", "pk 0", "pick 1"):
        assert w in bs, w
    assert "SW_A=" in capsys.readouterr().out


def test_the_editor_gets_light_shows_game_shows_and_the_playfield():
    port = PM.load_port("queen-2.1G")
    ch = PM.blocks_names(port, "")
    assert {s["key"] for s in ch["light"]["shows"]} >= {"rainbow", "beams"}
    assert {g["name"] for g in ch["game_shows"]} == set(port["game_shows"])
    assert all(g["kind"] == "game" for g in ch["game_shows"])
    assert "light" not in PM.blocks_names(dict(port, lamp_xy={}), "")
    from pinball_decryptor.webui import modes_pb

    class Tab(modes_pb.PbModesMixin):
        _pb_label = "queen-2.1G"
    pf = Tab().pb_blocks_playfield()
    assert pf["plain"] and pf["w"] == 300 and pf["h"] == 600 and len(pf["inserts"]) == len(port["lamp_xy"])
    assert not pf["art"] and all(not i["mono"] for i in pf["inserts"])
    js = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_jjp.js")
    assert 'playfield_rpc: R("blocks_playfield")' in js and "LightShowsView" in js
    assert "The game's light shows" in _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js")


def test_the_shows_kept_in_a_jjp_program_survive_a_save():
    from pinball_decryptor.plugins.jjp import block_modes as JB
    prog = _prog(shows=[{"name": "Twirl", "repeat": 0, "steps": [{"fx": "rainbow", "ms": 500}]}])
    out = JB.normalize(json.loads(json.dumps(prog)))
    assert out["shows"][0]["name"] == "Twirl" and out["shows"][0]["steps"]
