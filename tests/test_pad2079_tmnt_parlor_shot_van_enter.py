"""PAD-2079: on a TMNT LE table a Pizza Parlor shot in Training put two balls in play.

The table pulsed VAN ENTER OPTO (84) as a shot ball reached the van (Trigger001). On the
machine only the plunger's shooter ramp feeds VAN ENTER, and the game serves a ball each
time it closes (rig, turtles_le 1.59: the trough fired 0.02 s after it). In Training the
game then let the shot ball back out of the lock, so two balls were in play. The Pro has
the same lock and no VAN ENTER, and served no ball. Now a parlor shot lands on the lock
without crossing VAN ENTER; a ball the plunger sends into the van still crosses it.
"""
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
VPX = ROOT / "tools" / "spike2_emu" / "vpx"
sys.path.insert(0, str(VPX))
MAPS = [VPX / "turtles_le.vpxmap.json", VPX / "turtles_le_glider.vpxmap.json"]
SRC = ("Option Explicit\n"
       "sub Trigger001_hit()\npizzavanshake\nEnd Sub\n"
       "Sub portalentre_hit()\nx = 1\nEnd Sub\n")


def _load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def _sub(text, name):
    i = text.lower().index("sub %s" % name.lower())
    return text[i:text.lower().index("end sub", i)]


@pytest.mark.parametrize("path", MAPS, ids=["le", "glider"])
def test_a_parlor_shot_does_not_cross_van_enter(path):
    ptl = pytest.importorskip("patch_turtles_le")
    m = _load(path)
    assert "trigger001_hit" not in {k.lower() for k in m["switch_extra"]}
    text, _ = ptl.patch_script(SRC, m)
    assert "1084" not in _sub(text, "Trigger001_hit"), "the parlor shot's trigger pulses nothing"
    assert "PulseSw 1088" in _sub(text, "portalentre_hit"), "the other added switches stay"
    assert ptl.VAN_ENTER_MARK in text
    # a ball the plunger sends up into the van still crosses VAN ENTER
    assert "vpmTimer.PulseSw 1084" in "\n".join(ptl.van_door_subs(m))


@pytest.mark.parametrize("path", MAPS, ids=["le", "glider"])
def test_tables_patched_before_get_patch_again(path, tmp_path):
    ptl = pytest.importorskip("patch_turtles_le")
    vset = pytest.importorskip("vpxsetup")
    m = _load(path)
    entry = m["repatch"][0]
    assert entry["absent"] == ptl.VAN_ENTER_MARK and "two balls" in entry["why"]
    script = tmp_path / (m["output"][:-4] + ".script.vbs")
    script.write_text("sub Trigger001_hit()\n\tvpmTimer.PulseSw 1084   ' PAD: VAN ENTER OPTO\n", encoding="utf-8")
    assert entry["why"] in vset.missed_fixes(str(tmp_path), m["output"], m["repatch"])
    text, _ = ptl.patch_script(SRC, m)
    script.write_text(text, encoding="utf-8")
    assert entry["why"] not in vset.missed_fixes(str(tmp_path), m["output"], m["repatch"])
