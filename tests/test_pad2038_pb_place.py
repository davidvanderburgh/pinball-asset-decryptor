"""PAD-2038: a Pinball Brothers mode can start in the place of one of the game's own modes, as on Spike 2: the form's
"Starts in place of the game's mode" row and the Blocks hat "When the game starts one of its modes" with its "Let the
game's mode run" statement. The update finds the game's two mode starts (timed_mode_begin, mb_mode_start) and every
call to them (tools/pb_modes/mkpbmodes.py); the preload (tools/padvm/pbmodes.h) routes those calls through PAD.

Tk-free: the ports' finds, the checker, the cfg lines, the palette, the form and the tab's names. The runtime is proven
on the emulator (tools/pb_modes/proof_pbmodes_place.sh).
"""
import os
import re
import sys

import pytest

from pinball_decryptor.plugins.pb import custom_modes as PM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools", "pb_modes")
sys.path.insert(0, TOOLS)
import mkpbmodes as M  # noqa: E402
import pbblocks as B  # noqa: E402
import proof_pbmodes_place as P  # noqa: E402

ALL = sorted(f[:-5] for f in os.listdir(os.path.join(TOOLS, "ports")) if f.endswith(".json"))
LATEST = ("queen-2.1G", "alien-4.1.2", "abba-1.45", "predator-1.0.1")


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


def _write(d, name, text):
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def test_every_pb_build_lets_every_one_of_its_modes_be_replaced():
    assert len(ALL) == 8
    for label in ALL:
        port = PM.load_port(label)
        assert {"tm_begin", "mb_start"} <= set(port["addr"]), label
        assert port["place_modes"] == sorted(port["game_modes"]), label
        calls = [int(x, 16) for x in port["place_calls"]]
        assert 10 <= len(calls) <= 64 and calls == sorted(set(calls)), label     # PM_CALLS in pbmodes.h is 64


@pytest.mark.parametrize("label", ALL)
def test_the_finder_finds_the_same_starts_again(label):
    """Re-run the finder on the game's update where this machine has it (Alien 4.1.2 loads the mode a few
    instructions before the call, past a store or a stack fix-up)."""
    port = PM.load_port(label)
    upd = os.path.join(os.environ.get("PAD_PB_IMAGES", "D:/Pinball/images/Pinball Brothers"), port.get("update_name") or "?")
    if not os.path.isfile(upd):
        pytest.skip("no %s here" % upd)
    prog = M.Prog(PM.program_of(upd))
    gm = {n: (k, int(v, 16)) for n, (k, v) in port["game_mode_addr"].items()}
    found, calls, place = M._mode_starts(prog, gm, int(port["addr"]["ball_save_mode"], 16))
    assert {k: "%x" % v for k, v in found.items()} == {k: port["addr"][k] for k in ("tm_begin", "mb_start")}
    assert ["%x" % c for c in calls] == port["place_calls"] and place == port["place_modes"]


def test_a_form_mode_in_place_of_a_game_mode_reaches_padmodes_cfg(tmp_path):
    port = PM.load_port("queen-2.1G")
    md = str(tmp_path / "m")
    _write(md, "title.cfg", "game = %s\n" % port["game"])
    _write(md, "1_a.mode", "name = a\ntitle = A\nin_place_of = skill_shot\nseconds = 8\n")
    modes, problems = M.check(md, port)
    assert problems == []
    text = M.cfg_text(modes, port)
    assert "calls " + " ".join(port["place_calls"]) in text.splitlines()
    assert "place t %s" % port["game_mode_addr"]["skill_shot"][1] in text.splitlines()
    multi = port["game_mode_addr"]["redmb"][1]
    _write(md, "1_a.mode", "name = a\ntitle = A\nin_place_of = redmb\nseconds = 8\n")
    assert "place m %s" % multi in M.cfg_text(M.check(md, port)[0], port).splitlines()


def test_a_build_whose_starts_were_not_found_refuses_in_place_of(tmp_path):
    port = dict(PM.load_port("queen-2.1G"), place_calls=[], place_modes=[])
    md = str(tmp_path / "m")
    _write(md, "title.cfg", "game = %s\n" % port["game"])
    _write(md, "1_a.mode", "name = a\ntitle = A\nin_place_of = skill_shot\nseconds = 8\n")
    _modes, problems = M.check(md, port)
    assert any("in_place_of" in p for p in problems)
    assert "in_place_of" not in dict(PM.form_groups(port))["Starts"]
    assert "in_place_of" in dict(PM.form_groups(PM.load_port("queen-2.1G")))["Starts"]
    assert "game_mode" not in B.catalogue(port)["hats"] and "place_pass" not in B.catalogue(port)["ops"]


@pytest.mark.parametrize("label", LATEST)
def test_the_palette_and_the_tab_offer_the_game_modes(label):
    port = PM.load_port(label)
    cat = B.catalogue(port)
    assert "game_mode" in cat["hats"] and "place_pass" in cat["ops"]
    names = PM.blocks_names(port, "")
    assert [p["name"] for p in names["places"]] == port["place_modes"]
    assert PM.names_for(port, "in_place") == port["place_modes"]


def _prog(*do):
    return {"vars": [], "timers": [], "scripts": [{"hat": {"kind": "game_mode", "mode": 0, "name": "skill_shot"},
                                                   "do": list(do)}]}


def test_the_check_warns_like_spike_2():
    port = PM.load_port("queen-2.1G")
    names = PM.blocks_names(port, "")
    assert B.problems(_prog({"op": "start_mode"}), names, port) == []
    assert any("starts nothing" in p for p in B.problems(_prog({"op": "log", "text": "x"}), names, port))
    assert B.problems(_prog({"op": "place_pass"}), names, port) == []
    loose = {"vars": [], "timers": [], "scripts": [{"hat": {"kind": "mode_start"}, "do": [{"op": "place_pass"}]}]}
    assert any("does nothing here" in p for p in B.problems(loose, names, port))


@pytest.mark.parametrize("label", LATEST)
def test_the_proof_modes_check_and_reach_padmodes_cfg(label, tmp_path):
    port = PM.load_port(label)
    gm = P.target(port)
    assert gm in port["place_modes"]
    assert P.write(port, str(tmp_path), gm) == {"form": [], "blocks": []}
    form = (tmp_path / "form" / "vm" / "padmodes.cfg").read_text(encoding="utf-8").splitlines()
    blocks = (tmp_path / "blocks" / "vm" / "padmodes.cfg").read_text(encoding="utf-8").splitlines()
    kind, addr = port["game_mode_addr"][gm]
    assert "place %s %s" % (kind[0], addr) in form
    bs = [ln for ln in blocks if ln.startswith("bs place ")]
    assert len(bs) == 1 and bs[0].startswith("bs place %s:%s " % (kind[0], addr)) and " pass" in bs[0]


def test_the_runtime_hooks_the_calls_and_names_the_starts():
    h = _read("tools", "padvm", "pbmodes.h")
    assert '"tm_begin"' in h and '"mb_start"' in h and "pm_place_hook" in h and "#define PM_CALLS 64" in h
    assert re.search(r"0xe8.*0xe9|0xe9.*0xe8", h)                     # only 5-byte calls and tail jumps are moved
    w = _read("tools", "padvm", "pbblocks.h")
    body = re.search(r"PB_W\[\]\s*=\s*\{(.*?)\};", w, re.S).group(1)
    words = re.findall(r'"([^"]*)"', body)                          # later tickets add words after these
    assert words[words.index("place"):words.index("place") + 2] == ["place", "pass"]


def test_the_editor_explains_the_new_blocks_plainly():
    js = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js")
    assert "Runs when the game is about to start this one of its own modes" in js
    assert "Plays the game's own mode after all." in js
    assert "The game's own modes this one starts instead of" in _read(
        "pinball_decryptor", "webui", "static", "js", "tabs", "modes_jjp.js")


def test_the_editor_saves_and_reads_the_place_script(tmp_path, monkeypatch):
    """The Blocks editor saves through the plugin: a game-mode script must survive the save (the shared JJP blocks
    module does not know the hat and dropped the script)."""
    monkeypatch.setenv("PAD_PB_MODES_DIR", str(tmp_path / "home"))
    fn = PM.new_mode("queen-2.1G", "Encore Skill", "blocks")
    prog = {"format": 1, "vars": [], "scripts": [
        {"hat": {"kind": "game_mode", "mode": 7, "name": "skill_shot"}, "do": [{"op": "place_pass"}]}]}
    PM.save_blocks("queen-2.1G", fn, prog)
    back = PM.read_blocks("queen-2.1G", fn)["scripts"]
    assert back[0]["hat"]["kind"] == "game_mode" and back[0]["do"] == [{"op": "place_pass"}]
