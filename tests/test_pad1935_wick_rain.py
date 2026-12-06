"""PAD-1935: John Wick VPX, a rain overlay over the playfield in multiball.

Mike: "Strange overlay during multiball ... some sort of rain overlay playfield
mesh, can we get rid of this?" (his video: a white, rain-streaked sheet over
the whole upper playfield).

It is `pluie` (French for rain), JPSalas's full-playfield flasher. The table's
own rules still run behind the machine (the shadow game), and their KIRILL
battle (StartBattle, case 12, started from the Continental lock) shows it,
sweeps two spotlights (StartSpots, Spots_Timer) and raises the table's return
lane posts (checkpost), which the machine does not have. The table's
multiball and wizard battles also tint the GI (ChangeGi) red, green or
yellow while the machine lights it. None of that is the machine's: the maps
neuter `pluie.visible = 1` and quiet the four Subs.
"""
import json
import os
import re
import sys

import pytest

EMU = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu")
VPX = os.path.join(EMU, "vpx")
for p in (EMU, VPX):
    if p not in sys.path:
        sys.path.insert(0, p)

import vpxshadow  # noqa: E402

# the table's own battle start and effects, as JPSalas wrote them
TRIBUTE = (
    "Sub Table1_Init\nEnd Sub\n"
    "Sub StartSpots\n    Spot1.visible = 1\n    Spot2.visible = 1\n    Spots.Enabled = 1\nEnd Sub\n"
    "Sub Spots_Timer()\n    Spot1.visible = 1\n    Spot2.visible = 1\nEnd Sub\n"
    "Sub checkpost()\n    TpostG.Enabled = 1\n    TpostD.Enabled = 1\nEnd Sub\n"
    "Sub ChangeGi(col) 'changes the gi color\n    Dim bulb\n    For each bulb in aGILights\n"
    "        SetLightColor bulb, col, -1\n    Next\nEnd Sub\n"
    "Sub StartBattle\n    Select Case NewBattle\n        Case 12 'KIRILL = Super Loops\n"
    "            Gate3.Open = 1\n"
    "            pluie.visible = 1: PlaySound \"Fx_rain\"' 1\n"
    "            checkpost\n            GiOff\n            StartSpots\n"
    "        Case 13\n            ChangeGi green\n    End Select\nEnd Sub\n"
    "Sub StopBattle2\n    Select Case NewBattle\n"
    "        Case 12:pluie.visible = 0:GiOn:StopSpots:checkpostoff: stopsound \"Fx_rain\"\n"
    "    End Select\nEnd Sub\n")
TITLES = ("john_wick_le", "john_wick_pro")
QUIET = ("StartSpots", "Spots_Timer", "checkpost", "ChangeGi")


def load(t):
    return json.load(open(os.path.join(VPX, t + ".shadow.json"), encoding="utf-8"))


@pytest.mark.parametrize("title", TITLES)
def test_the_tables_own_battle_never_shows_its_rain(title):
    out, rep = vpxshadow.patch(TRIBUTE, load(title))
    live = [ln for ln in out.splitlines()
            if re.search(r"\bpluie\.visible\s*=\s*1", ln, re.I) and not ln.strip().startswith("'")]
    assert live and all(ln.strip().startswith("If False Then pluie.visible = 1") for ln in live), live
    # the rain going off again at the battle's end is left alone
    assert "Case 12:pluie.visible = 0:GiOn:StopSpots" in out


@pytest.mark.parametrize("title", TITLES)
def test_its_spotlights_posts_and_gi_tint_are_quiet(title):
    out, rep = vpxshadow.patch(TRIBUTE, load(title))
    for name in QUIET:
        assert "quieted Sub %s (the machine runs that now)" % name in rep
        assert re.search(r"^Sub %s\b[^\n]*: End Sub" % name, out, re.M | re.I), name
    assert re.search(r"^Sub ChangeGi\(col\) : End Sub", out, re.M), "the empty stand-in keeps its argument"
    assert not [r for r in rep if r.startswith("WARNING: quiet_subs") and r.split()[3] in QUIET]


@pytest.mark.parametrize("title", TITLES)
def test_tables_from_an_older_patch_are_told(title):
    m = load(title)
    mark = [r for r in m["repatch"] if "PAD-1935" in r.get("since", "")]
    assert mark, "Patch again names this fix for a table patched before it"
    out, _ = vpxshadow.patch(TRIBUTE, m)
    assert mark[0]["absent"] in out, "the new script carries the mark"
    assert mark[0]["absent"] not in TRIBUTE
