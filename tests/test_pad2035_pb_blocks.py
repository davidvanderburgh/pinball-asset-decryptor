"""PAD-2035: Blocks modes on Pinball Brothers games. The game's runtime (tools/padvm/pbblocks.h in the PB preload) plays
the saved program as the update writes it into padmodes.cfg (tools/pb_modes/pbblocks.py): nothing is compiled.

Tk-free: the palette each port offers, the checker's answers, the cfg lines, the plugin's new/duplicate/delete, the
tab's RPCs and the editor's strings. The runtime is proven on the emulator (tools/pb_modes/proof_pbblocks.sh).
"""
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
import proof_pbblocks as P  # noqa: E402

PORTS = ("queen-2.1G", "alien-4.1.2", "abba-1.45", "predator-1.0.1")


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def modes_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PB_MODES_DIR", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.mark.parametrize("label", PORTS)
def test_every_pb_title_offers_the_whole_palette(label):
    """Every PB port has the game's places every block needs, so each game gets the full catalogue; the flippers
    block needs a board that switches one driver at a time (PAD-2369), which only the FAST Neuron does."""
    port = PM.load_port(label)
    cat = B.catalogue(port)
    ops = [o for o in B.OPS if o != "flippers" or port["proto"] == "fast"]
    assert cat == {"hats": list(B.HATS), "ops": ops, "values": list(B.VALUES), "conds": list(B.CONDS)}
    # PAD-2036: menus, shows; PAD-2038: place; PAD-2367: hold, sounds, duck; PAD-2369: variables, video, counts, flippers; PAD-2691: drop; PAD-2743: ball save; PAD-2711: my
    assert len(B.HATS) == 18 and len(B.OPS) == 48


def test_a_game_without_a_place_is_not_offered_its_blocks():
    port = PM.load_port("queen-2.1G")
    need = next(k for k, v in B.NEEDS.items() if v)
    addr = {k: v for k, v in port["addr"].items() if k not in B.NEEDS[need]}
    cat = B.catalogue(dict(port, addr=addr))
    assert need not in cat["hats"] + cat["ops"] + cat["values"] + cat["conds"]
    none = B.catalogue(dict(port, game_mode_addr={}))
    assert "played" not in none["hats"] and "played" not in none["conds"] and "stock" not in none["conds"]


def test_the_runtime_knows_the_same_words():
    """pbblocks.h's PB_W lists the op words in pbblocks.WORDS's order: the runtime reads them by index."""
    h = _read("tools", "padvm", "pbblocks.h")
    body = re.search(r"PB_W\[\]\s*=\s*\{(.*?)\};", h, re.S).group(1)
    assert re.findall(r'"([^"]*)"', body) == list(B.WORDS)


def test_the_preload_carries_the_interpreter():
    h = _read("tools", "padvm", "pbmodes.h")
    assert '#include "pbblocks.h"' in h and "0x504d4438u" in h        # "PMD7": PAD-2134 added music mode rows
    assert "pbblocks.h" in _read("tools", "padvm", "build.py")


@pytest.mark.parametrize("label", PORTS)
def test_the_proof_program_checks_and_reaches_padmodes_cfg(label, tmp_path):
    """The emulator proof's two modes use every hat, block, value and condition; they pass the check and every
    script lands in padmodes.cfg as a bs line."""
    port = PM.load_port(label)
    md = tmp_path / "modes"
    modes, problems = P.write_modes(port, str(md), with_media=False)
    assert problems == [] and len(modes) == 2
    blk, two, _nm = P.programs(port)
    used = {"hats": set(), "ops": set(), "values": set(), "conds": set()}
    J = B.jb()
    for prog in (blk, two):
        for s in prog["scripts"]:
            used["hats"].add(s["hat"]["kind"])

            def st(b, _p):
                used["ops"].add(b["op"])
                for v in J._values({k: x for k, x in b.items() if k not in ("then", "else")}):
                    used["values" if v.get("k") in B.VALUES else "conds"].add(v.get("k"))
            J._walk(s["do"], st, [])
    # PAD-2036's blocks are played by its own proof (tests/test_pad2036_pb_shows_menus.py), and the game_mode hat
    # and place_pass by PAD-2038's place proof (proof_pbmodes_place.py)
    new = {"menu_pick", "show", "game_show", "hud_gauge", "hud_progress", "menu_open", "menu_close"}
    place = {"game_mode", "place_pass"}
    # PAD-2369's by proof_pb2369.py (tests/test_pad2369_blocks_everywhere.py)
    new.add("my")         # PAD-2711: expanded before a build, tests/test_pad2711_my_blocks.py
    new.add("drop")       # PAD-2691's by proof_pad2691.py
    new |= {"var_changed", "video_done", "video_result", "video_playing", "online_add", "flippers"}
    new |= {"ball_saved", "ball_save_stop", "ball_save_on"}      # PAD-2743: scripts/proof_pad2743_spk.sh queen
    new.add("drop_hit")   # PAD-2789: tests/test_pad2789_drop_hit.py
    new.add("drops")      # PAD-2748: tests/test_pad2748_drop_state_makers.py
    assert used["hats"] == set(B.HATS) - new - place and used["ops"] == set(B.OPS) - new - place
    assert used["values"] == set(B.VALUES) - new and used["conds"] == set(B.CONDS) - new
    text = __import__("mkpbmodes").cfg_text(modes, port)
    bs = [ln for ln in text.splitlines() if ln.startswith("bs ")]
    assert len(bs) == len(blk["scripts"]) + len(two["scripts"])
    assert any(ln.startswith("bfile ") for ln in text.splitlines())


def _prog(*do, hat=None):
    return {"vars": [], "timers": [], "scripts": [{"hat": hat or {"kind": "mode_start"}, "do": list(do)}]}


def test_the_check_says_what_a_pb_game_cannot_do():
    port = PM.load_port("queen-2.1G")
    names = PM.blocks_names(port, "")
    fire_only = next(c for c in port["coil_ids"] if c not in port["coil_holds"])
    out = B.problems(_prog({"op": "jjp_coil", "coil": fire_only, "ms": 500}), names, port)
    assert any("can only fire" in p for p in out)
    out = B.problems(_prog({"op": "jjp_coil", "coil": port["coil_holds"][0], "ms": 9000}), names, port)
    assert any("held 100 to 5000 ms" in p for p in out)
    out = B.problems(_prog({"op": "light_show", "strip": 0, "lamps": "NOPE_%02d", "first": 1, "last": 9}), names, port)
    assert any("lamps are not on" in p for p in out)
    out = B.problems(_prog({"op": "flippers", "on": False}), names, port)
    assert any("cannot run" in p for p in out)
    assert B.problems(_prog({"op": "score", "points": {"k": "num", "v": 5}}), names, port) == []


@pytest.mark.parametrize("label", ["abba-1.41", "abba-1.45"])
def test_abba_proof_watches_a_multiball_it_can_start(label, tmp_path, capsys):
    """ABBA has no skill shot: the played hat watches Super Trouper's multiball, which the proof's shots start"""
    port = PM.load_port(label)
    assert P.programs(port)[2]["played"] == "super_trooper_mb"
    assert P.main(label, str(tmp_path), with_media=False) == 0
    assert "PLAYED='65 46 70 55 52'" in capsys.readouterr().out


def test_a_mode_its_blocks_start_needs_no_start_shot():
    blk, two, _nm = P.programs(PM.load_port("queen-2.1G"))
    assert B.starts_itself(blk) and not B.starts_itself(two)
    assert B.modes_started(blk) == ["2_two"] and B.modes_started(two) == []  # PAD-2240: BLK starts TWO
    assert not B.starts_itself(_prog({"op": "score", "points": {"k": "num", "v": 5}}))


def test_new_duplicate_and_delete_carry_the_blocks(modes_home):
    fn = PM.new_mode("queen-2.1G", "Spin", "blocks")
    assert PM.mode_kind("queen-2.1G", fn) == "blocks" and PM.read_blocks("queen-2.1G", fn)["scripts"]
    v = PM.read_mode("queen-2.1G", fn)
    assert v["complete"] == "0" and not v.get("start")
    dup = PM.duplicate_mode("queen-2.1G", fn)
    assert PM.mode_kind("queen-2.1G", dup) == "blocks"
    PM.delete_mode("queen-2.1G", fn)
    assert not os.path.exists(PM.blocks_path("queen-2.1G", fn))
    form = PM.new_mode("queen-2.1G", "Plain")
    assert PM.mode_kind("queen-2.1G", form) == "form"
    with pytest.raises(ValueError):
        PM.save_blocks("queen-2.1G", form, {})
    with pytest.raises(ValueError):
        PM.new_mode("queen-2.1G", "X", "cpp")


def test_the_tab_makes_and_saves_a_blocks_mode(tmp_path, monkeypatch, modes_home):
    from tests.test_pb_custom_modes import _stand_in, _tab
    ports, upd = _stand_in(tmp_path, "queen-2.1G")
    monkeypatch.setattr(PM, "ports_dir", lambda: ports)
    t = _tab(upd)
    t._pb_publish = lambda **kw: t.state.setdefault("published", []).append(kw)
    t.pb_refresh()
    fn = t.pb_new("Spin", "blocks")
    st = t.state["pb"]
    assert st["kind"] == "blocks" and st["open"] == fn and st["blocks"]
    prog = _prog({"op": "score", "points": {"k": "num", "v": 7}})
    t.pb_blocks_save("other.mode", prog)                 # a mode no longer open: left alone
    assert not t.state.get("published")
    assert PM.read_blocks("queen-2.1G", fn) != B.jb().normalize(prog)
    t.pb_blocks_save(fn, prog)
    assert PM.read_blocks("queen-2.1G", fn)["scripts"][0]["do"][0]["op"] == "score"
    assert t.state["published"]


def test_the_editor_offers_blocks_on_pb():
    jjp = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_jjp.js")
    blocks = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js")
    assert "PB_KINDS" in jjp and 'R("blocks_save")' in jjp
    assert re.search(r'const isPb = \(ch\) => \[[^\]]*"pb"', blocks)      # PAD-2039: a list of kits, "pb" in it
    assert "Make a new mode: from blocks or with the form" in jjp
    # a game whose palette has no menus (PB) is not offered the Menus row
    assert re.search(r'\.includes\("menu_open"\)\s*\? \["Menus", html`<\$\{Menus\}[^\n]*: null', jjp)
