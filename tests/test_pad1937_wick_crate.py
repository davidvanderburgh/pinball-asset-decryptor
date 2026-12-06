"""PAD-1937: John Wick VPX, the open crate swallowed the ball like a VUK hole.

Mike: "The crate is acting like the hole for the VUK, when in fact the ball
should roll over the entire crate. The VUK hole should be much smaller and
above the crate below where it pops out ... It's a short ramp just above the
crate that leads the ball down."

PAD-1933 made the crate's kicker (Kexitcoffre, radius 35, low in the crate)
live all the time, so a ball that went into the open crate, or rolled back
down from the short lane above it, dropped in there. JPSalas's own script has
it live only while the crate is shut (it frees a ball the crate shuts on).
PadCrate now does the same. Headless VPX on the stock table, crate open:
firm shots rolled over the crate and up the lane into Krampcoude (the small
VUK hole at 802,952), soft ones rolled back out to the playfield, and a ball
the crate shut on was caught by the kicker.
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

# the table's own crate lines, as JPSalas wrote them: it already switches the
# kicker off when its own count opens the crate
TRIBUTE = (
    "Sub Table1_Init\nEnd Sub\n"
    "Sub Timercoffre_timer()\n    Rampcoffre.Collidable = 1\n    Kexitcoffre.Enabled = 1\nEnd Sub\n"
    "Sub Topencoffre_Hit()\n    Rampcoffre.Collidable = 0\n    Kexitcoffre.Enabled = 0\nEnd Sub\n"
    "Sub Kexitcoffre_hit\n    Kexitcoffre.destroyball\n    Krampcoude.createball\n"
    "    Krampcoude.kick 12, 45\nEnd Sub\n")


def load(t):
    return json.load(open(os.path.join(VPX, t + ".shadow.json"), encoding="utf-8"))


def sub(vbs, name):
    m = re.search(r"^Sub %s\b.*?^End Sub" % re.escape(name), vbs, re.S | re.M)
    assert m, name
    return m.group(0)


def test_the_open_crate_is_no_hole():
    out, _ = vpxshadow.patch(TRIBUTE, load("john_wick_le"))
    crate = sub(out, "PadCrate")
    opened, shut = crate.split("Else")
    assert "Rampcoffre.Collidable = 0" in opened and "Kexitcoffre.Enabled = 0" in opened
    assert "Rampcoffre.Collidable = 1" in shut and "Kexitcoffre.Enabled = 1" in shut
    # the crate starts shut, so its kicker starts live for a ball shut inside
    assert "Targetgun.IsDropped = 1 : Kexitcoffre.Enabled = 1" in out
    # a ball the crate shuts on still goes to the right VUK, not round the orbit
    assert "bsKrampcoude.AddBall Me" in sub(out, "Kexitcoffre_Hit")


def test_tables_from_an_older_patch_are_told():
    m = load("john_wick_le")
    mark = [r for r in m["repatch"] if "PAD-1937" in r.get("since", "")]
    assert mark, "Patch again names this fix for a table patched before it"
    out, _ = vpxshadow.patch(TRIBUTE, m)
    squash = lambda t: re.sub(r"\s+", " ", t).lower()      # noqa: E731
    assert squash(mark[0]["absent"]) in squash(out), "the new script carries the mark"
    assert squash(mark[0]["absent"]) not in squash(TRIBUTE)
    # a table patched before this fix (PAD-1933's PadCrate) lacks it
    old = sub(out, "PadCrate").replace(" : Kexitcoffre.Enabled = 0", "").replace(" : Kexitcoffre.Enabled = 1", "")
    assert squash(mark[0]["absent"]) not in squash(old)
