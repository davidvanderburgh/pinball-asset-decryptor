"""PAD-2740 (Ben): a light of one color has a brightness on the Blocks page, 1 to 100 %.

The page itself is worked by scripts/shot_pad2740.py --prefix after; the light board's levels by scripts/proof_pad2740_rig.py.
"""
import json
import os
import pathlib
import shutil
import subprocess

import pytest

from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import mode_project as MP

JS = pathlib.Path(__file__).resolve().parents[1] / "pinball_decryptor" / "webui" / "static" / "js"


def _node(tmp_path, body):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    shutil.copy(JS / "core" / "lightfx.js", tmp_path / "lightfx.mjs")
    (tmp_path / "t.mjs").write_text('import * as L from "./lightfx.mjs";\n' + body, encoding="utf-8")
    r = subprocess.run([node, os.path.join(str(tmp_path), "t.mjs")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_every_percent_comes_back_as_typed(tmp_path):
    got = _node(tmp_path, "console.log(JSON.stringify([...Array(101).keys()].map((n) => [n, L.pctColour(n), L.levelPct(L.pctColour(n))])));")
    assert all(n == back for n, _c, back in got)
    colours = {n: c for n, c, _b in got}
    assert (colours[0], colours[25], colours[60], colours[100]) == ("#000000", "#404040", "#999999", "#ffffff")
    assert _node(tmp_path, 'console.log(JSON.stringify([L.pctColour(250), L.pctColour(-4)]));') == ["#ffffff", "#000000"]


def test_a_color_saved_before_reads_as_its_brightest_part(tmp_path):
    """what the machine does with a color on such a light (pad_mode_runtime.c lamp_write)"""
    assert _node(tmp_path, 'console.log(JSON.stringify(["#ffd000", "#800000", "#010000", "#000000"].map(L.levelPct)));') == [100, 50, 1, 0]


def test_only_a_game_with_no_color_light_makes_its_shows_of_levels(tmp_path):
    """James Bond 60th, Jurassic Park The Pin and the Star Wars Home Edition have one-color lights only"""
    def ch(key, version):
        p = MP.profile_for_card(key, version)
        return {"inserts": list(p.inserts), "one_colour": list(p.one_colour)}
    chs = [ch("james_bond_60th_le", "1.11"), ch("jurassic_park_the_pin", "1.05"), ch("star_wars_elg", "1.10"),
           ch("godzilla_le", "1.16"), {}, {"inserts": ["A"]}]
    got = _node(tmp_path, "console.log(JSON.stringify(%s.map(L.allOneColour)));" % json.dumps(chs))
    assert got == [True, True, True, False, False, False]


def test_a_dim_light_is_a_sound_program_and_keeps_its_level():
    do = [{"op": "light_shot", "insert": "MASER", "color": "#404040", "pattern": "pulse"},
          {"op": "show", "show": "own", "steps": [{"fx": "burst", "ms": 800, "a": "#ffffff", "b": "#1a1a1a"}]}]
    prog = BM.normalize({"name": "X", "seconds": 30, "scripts": [{"hat": {"kind": "mode_start"}, "do": do}]})
    assert not [t for t in BM.problems(prog) if "light" in t.lower()]
    c = BM.to_c(prog, "x")
    assert "0x404040" in c and "0x1a1a1a" in c.lower()
