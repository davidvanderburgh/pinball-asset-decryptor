"""PAD-1933: John Wick VPX, a ball in the open crate is flung round the orbit.

Mike: "when the ball goes above the crate where it would normally drop into a
VUK, it gets thrown around the orbit, almost flung ... on that far right side,
around the orbit going left."

JPSalas's table empties its crate by teleport: Kexitcoffre_hit makes a new
ball in the VUK hole (Krampcoude) and kicks it at power 45, straight up the
lane above it and round the whole top orbit, with no switch made (headless
VPX: two shots into the open crate ended down the far left side). On the
machine the crate's ball drops into the right VUK. The maps make the crate's
floor a feeder of the VUK: RIGHT VUK OPTO is made, and the game's RIGHT VUK
coil lifts the ball onto the right wire (headless VPX: both shots rode the
wire down to the right flipper).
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

# the table's own crate exit and VUK, as JPSalas wrote them
TRIBUTE = (
    "Sub Table1_Init\nEnd Sub\n"
    "Sub Kexitcoffre_hit\n    Kexitcoffre.destroyball\n    Krampcoude.createball\n"
    "    Krampcoude.kick 12, 45\nEnd Sub\n"
    "sub Krampcoude_hit\n    Krampcoude.destroyball\n    Krampcoude1.createball\nend sub\n")
VUK = {"john_wick_le": 1088, "john_wick_pro": 1083}


def load(t):
    return json.load(open(os.path.join(VPX, t + ".shadow.json"), encoding="utf-8"))


def sub(vbs, name):
    m = re.search(r"^Sub %s\b.*?^End Sub" % re.escape(name), vbs, re.S | re.M)
    assert m, name
    return m.group(0)


@pytest.mark.parametrize("title", sorted(VUK))
def test_open_crate_drops_its_ball_into_the_right_vuk(title):
    m = load(title)
    assert "Kexitcoffre" in m["saucers"]["Krampcoude"]["feeders"]
    out, rep = vpxshadow.patch(TRIBUTE, m)
    assert "renamed Sub Kexitcoffre_Hit -> Kexitcoffre_Hit_orig" in rep
    body = sub(out, "Kexitcoffre_Hit")
    assert "bsKrampcoude.AddBall Me" in body, "the crate's ball goes into the VUK's stack"
    assert "Kexitcoffre_Hit_orig" not in body, "the table's teleport and its power-45 kick never run"
    assert "Krampcoude.Kick" not in body and "Krampcoude.kick" not in body
    # the VUK's stack makes RIGHT VUK OPTO and kicks onto the wire, lifted
    assert "bsKrampcoude.InitSw 0,%d," % VUK[title] in out
    assert "bsKrampcoude.InitKick Krampcoude1, 90, 3" in out and "bsKrampcoude.KickZ = 5" in out
    # a second ball while one waits in the VUK leaves as the coil kicks it
    assert "vpmCreateBall Krampcoude1 : Krampcoude1.Kick 90, 3, 5 : Exit Sub" in body


@pytest.mark.parametrize("title", sorted(VUK))
def test_tables_from_an_older_patch_are_told(title):
    m = load(title)
    mark = [r for r in m["repatch"] if "PAD-1933" in r.get("since", "")]
    assert mark, "Patch again names this fix for a table patched before it"
    out, _ = vpxshadow.patch(TRIBUTE, m)
    squash = lambda t: re.sub(r"\s+", " ", t).lower()      # noqa: E731
    assert squash(mark[0]["absent"]) in squash(out), "the new script carries the mark"
    assert squash(mark[0]["absent"]) not in squash(TRIBUTE)
