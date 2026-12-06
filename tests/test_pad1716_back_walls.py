"""PAD-1716: the back walls of the Spike 2 VPX tables follow the machine's back-panel LEDs.

Mike: "the lights on the back wall aren't registering. Those should register on all
games that have them". Each table's back wall was lit (or blinking, or dark) by its
own script; the machine has LEDs of its own for it (led_io.txt's backpanel group),
which the emulator showed lit in attract and as a game goes. GotG's is in
test_vpx_bridge (test_gotg_*); the others are here.
"""
import json
import os
import shutil
import subprocess
import sys

import pytest

EMU = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu")
VPX = os.path.join(EMU, "vpx")
for p in (EMU, VPX):
    if p not in sys.path:
        sys.path.insert(0, p)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_vpx_bridge import MINI_SHADOW, MINI_TRIBUTE  # noqa: E402

CSCRIPT = pytest.mark.skipif(not (sys.platform == "win32" and shutil.which("cscript")),
                             reason="runs the map's VBScript under cscript")


def load(f):
    return json.load(open(os.path.join(VPX, f), encoding="utf-8"))


JP = {"lamps": {"Lbackwall2": [[9, 33]], "Lbackwall3": [[9, 34]], "Lbackwall": [[9, 35]],
                "Lbackwall1": [[9, 36]], "Lbackwall001": [[9, 36]]},
      "calls": {}, "after_init": "PadJpBackOff", "mark": "Sub PadJpBackOff"}
WICK = {"lamps": {"Larche1": [[9, 35]], "Larche2": [[9, 36]], "Larche3": [[9, 37]]},
        "calls": {}, "after_init": "PadWickBackOff", "mark": "Sub PadWickBackOff"}   # PAD-1742: no arch arrow
# the back wall's weapon copies li041a-li047a, left to right, on BACKPANEL FLASH 1-7, and
# its top GI on BACKPANEL GI: the back wall's LED first, so each has a lamp number of its own
BOND_WEAPONS = {"li041a": [8, 35], "li042a": [8, 34], "li043a": [8, 33], "li044a": [8, 39],
                "li045a": [8, 37], "li046a": [8, 36], "li047a": [8, 38]}
BOND = {"lamps": dict({n: [[9, 45 + i]] for i, n in enumerate(sorted(BOND_WEAPONS), 1)},
                      gi022=[[9, 2]], gi030=[[9, 2]], gi031=[[9, 2]]),
        "calls": {}, "after_init": None, "mark": "' PAD-1716: the back wall's weapon copies light from the machine's BACKPANEL FLASH LEDs"}

BACK_WALLS = {
    "deadpool_pro.shadow.json": {
        "lamps": {}, "after_init": None, "mark": "Sub PadBackFlash(n, v)",
        "calls": {("PadDpBackGi", 0): [[9, 2]], ("PadBackFlash", 1): [[9, 3]], ("PadBackFlash", 2): [[9, 4]],
                  ("PadBackFlash", 3): [[9, 5]], ("PadBackFlash", 4): [[9, 6]], ("PadBackFlash", 5): [[9, 7]]}},
    "iron_maiden_le.shadow.json": {
        "lamps": {}, "after_init": None, "mark": "Sub PadMaidenBack(n, v)",
        "calls": {("PadMaidenBack", 0): [[9, 2]], ("PadMaidenFlash", 6): [[9, 6]], ("PadMaidenFlash", 7): [[9, 7]]}},
    "jurassic_park_le.shadow.json": JP,
    "jurassic_park_pro.shadow.json": JP,
    "jaws_le.shadow.json": {
        "lamps": dict({n: [[8, 72]] for n in ["f10", "f10a"] + ["f10a%d" % i for i in range(1, 6)]},
                      **{n: [[8, 74]] for n in ["f3a"] + ["f3a%d" % i for i in range(1, 6)]}),
        "calls": {("PadJawsBackFlash", 0): [[8, 73]]}, "after_init": "PadJawsBackOff", "mark": "Sub PadJawsBackOff"},
    "john_wick_le.shadow.json": WICK,
    "john_wick_pro.shadow.json": WICK,
    "james_bond_le.shadow.json": BOND,
    "james_bond_pro.shadow.json": BOND,
}


def _patched(m):
    vs = pytest.importorskip("vpxshadow")
    keep = {k: m[k] for k in ("lamps", "lamp_calls", "extra_vbs", "after_init", "retrofit_timers") if k in m}
    out, _ = vs.patch(MINI_TRIBUTE, json.loads(json.dumps(dict(MINI_SHADOW, **keep))))
    return out


@pytest.mark.parametrize("f", sorted(BACK_WALLS))
def test_back_wall_lights_are_the_machines_back_panel_leds(f):
    m, want = load(f), BACK_WALLS[f]
    for name, leds in want["lamps"].items():
        assert m["lamps"][name]["leds"] == leds, name
        assert name not in m.get("dark", [])                      # mapped, not forced out
    calls = {(v["call"], v["arg"]): v["leds"] for k, v in m.get("lamp_calls", {}).items() if k != "_"}
    ours = {k: v for k, v in calls.items() if k[0] in {c for c, _ in want["calls"]}}
    assert ours == want["calls"]
    for call, _ in want["calls"]:
        assert "Sub %s(n, v)" % call in m["extra_vbs"]
    # the controller keys a light by its FIRST LED, the last one listed winning: no two
    # entries may share a first LED with different LEDs (one would light the other)
    first = {}
    for sect in (m["lamps"], m.get("lamp_calls", {}), m.get("retrofit_lights", {}).get("lights", {})):
        for k, v in sect.items():
            if k != "_" and isinstance(v, dict):
                first.setdefault(tuple(v["leds"][0]), set()).add(json.dumps(v["leds"]))
    assert {k: v for k, v in first.items() if len(v) > 1} == {}
    if want["after_init"]:
        assert m["after_init"] == [want["after_init"]] and "Sub %s\n" % want["after_init"] in m["extra_vbs"]
    out = _patched(m)
    for (call, arg), leds in want["calls"].items():
        n = 1000 + leds[0][0] * 100 + leds[0][1]
        assert 'PadCalls.Add "%d", Array(Array(GetRef("%s"), %d))' % (n, call, arg) in out
    for name, leds in want["lamps"].items():
        n = 1000 + leds[0][0] * 100 + leds[0][1]
        line = next(ln for ln in out.split("\n") if ln.strip().startswith('PadLamps.Add "%d",' % n))
        assert name in line.replace(",", " ").replace("(", " ").replace(")", " ").split(), line
    if want["after_init"]:
        init = out[out.rindex("Sub Table1_Init"):]
        init = init[:init.index("\nEnd Sub")]
        assert want["after_init"] in [ln.strip() for ln in init.split("\n")], want["after_init"]
    for sub in m.get("retrofit_timers", {}):
        if sub.startswith(("PadDpBack", "PadMaidenBack")):
            assert "Sub %s_Timer" % sub in m["extra_vbs"]


def test_bond_back_wall_copies_light_apart_from_the_playfield_weapons():
    """The playfield's weapon inserts keep their own LED alone (the back wall's
    BACKPANEL FLASH would light them if a copy were keyed under the same LED)."""
    pc = pytest.importorskip("padcontroller")
    for title in ("james_bond_le", "james_bond_pro"):
        g = pc.VpxMap(title).lamp_groups
        for i, n in enumerate(sorted(BOND_WEAPONS), 1):
            weapon = BOND_WEAPONS[n]
            assert g[1000 + weapon[0] * 100 + weapon[1]] == [tuple(weapon)], (title, n)
            assert g[1900 + 45 + i][0] == (9, 45 + i), (title, n)
        assert g[1901] == [(9, 1)] and g[1902][0] == (9, 2)


@pytest.mark.parametrize("f", sorted(BACK_WALLS))
def test_a_table_patched_before_its_back_wall_followed_the_machine_patches_again(tmp_path, f):
    vs = pytest.importorskip("vpxsetup")
    m = load(f)
    mark = [k for k in m["repatch"] if "PAD-1716" in k["since"]]
    assert len(mark) == 1 and mark[0]["absent"] == BACK_WALLS[f]["mark"]
    name = m["output"]
    script = tmp_path / (name[:-4] + ".script.vbs")
    script.write_text("Sub PadLampsInit\nEnd Sub\n", encoding="utf-8")
    assert mark[0]["why"] in vs.missed_fixes(str(tmp_path), name, m["repatch"])
    script.write_text(_patched(m), encoding="utf-8")
    assert mark[0]["why"] not in vs.missed_fixes(str(tmp_path), name, m["repatch"])


def _ours(m, start):
    ev = m["extra_vbs"]
    return ev[ev.index(start):]


def _run(tmp_path, lines):
    vbs = tmp_path / "t.vbs"
    vbs.write_text("\n".join(lines) + "\n", encoding="latin-1")
    r = subprocess.run(["cscript", "//nologo", str(vbs)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout.splitlines()


T = "Class T : Public Enabled, Visible, State, Opacity, Image, IsDropped : End Class"


@CSCRIPT
def test_deadpool_back_wall_follows_the_leds_as_vbscript(tmp_path):
    m = load("deadpool_pro.shadow.json")
    objs = ["Fi00%d" % i for i in range(1, 7)] + ["Flasher00%d" % i for i in range(2, 7)]
    show = " & ".join('CInt(%s.Visible)' % o for o in objs)
    out = _run(tmp_path, [T, "Dim " + ", ".join(objs)] + ["Set %s = New T : %s.Visible = False" % (o, o) for o in objs] + [
        _ours(m, "' PAD-1716"),
        "Sub S(tag) : WScript.Echo tag & \" \" & %s : End Sub" % show,
        "PadDpBackTimer_Timer : S \"unseen\"",
        "PadDpBackGi 0, 1 : S \"gi\"",
        "Fi003.Visible = False : PadDpBackTimer_Timer : S \"put back\"",     # the table's GiOff
        "PadBackFlash 1, 1 : PadBackFlash 5, 1 : S \"battles\"",
        "PadBackFlash 1, 0 : PadDpBackGi 0, 0 : S \"out\""])
    assert out == ["unseen 0" + "0" * 10, "gi " + "-1" * 6 + "0" * 5, "put back " + "-1" * 6 + "0" * 5,
                   "battles " + "-1" * 6 + "-1000-1", "out " + "0" * 6 + "0000-1"], out


@CSCRIPT
def test_iron_maiden_back_wall_and_bullseye_follow_the_leds_as_vbscript(tmp_path):
    m = load("iron_maiden_le.shadow.json")
    out = _run(tmp_path, [
        T, "Dim backwall_gion, backwall_gioff, PharaohHeadPrim, GuardianPrim, tmrGIFade, Lamps",
        "Set backwall_gion = New T : Set backwall_gioff = New T : Set PharaohHeadPrim = New T",
        "Set GuardianPrim = New T : Set tmrGIFade = New T : tmrGIFade.Enabled = False",
        "backwall_gion.Opacity = 100 : backwall_gioff.Visible = False : PharaohHeadPrim.Image = \"GION_backwall\"",
        # the table's GiOff: the back wall's pictures and the fade it starts
        "Sub GiOff_orig : PharaohHeadPrim.Image = \"GIOFF_backwall\" : GuardianPrim.Image = \"GIOFF_backwall\" : "
        "backwall_gioff.Visible = True : tmrGIFade.Enabled = True : End Sub",
        "Sub GiOn_orig : tmrGIFade.Enabled = True : End Sub",
        "Sub Fade : backwall_gion.Opacity = backwall_gion.Opacity - 2 : End Sub",
        "Sub PadReassertLamps : End Sub",
        "Sub SetLamp(nr, v) : Lamps = Lamps & nr & \"=\" & v & \" \" : End Sub",
        _ours(m, "Dim PadGiS(3)"),
        "Sub S(tag) : WScript.Echo tag & \" \" & backwall_gion.Opacity & \" \" & CInt(backwall_gioff.Visible) & \" \" & "
        "PharaohHeadPrim.Image & \" \" & GuardianPrim.Image : End Sub",
        "PadMaidenGi 0, 1 : PadMaidenBack 0, 0 : S \"unseen\"",
        "PadMaidenBack 0, 1 : S \"lit\"",
        "PadMaidenGi 0, 0 : S \"gi off\"",
        "Fade : PadMaidenBackTimer_Timer : Fade : S \"fading\"",
        "tmrGIFade.Enabled = False : PadMaidenBackTimer_Timer : S \"faded\"",
        "PadMaidenBack 0, 0 : S \"out\"",
        "PadMaidenFlash 7, 1 : PadMaidenFlash 6, 1 : PadMaidenFlash 7, 0 : WScript.Echo Lamps"])
    assert out == ["unseen 100 0 GION_backwall ", "lit 100 0 GION_backwall GION_backwall",
                   "gi off 100 0 GION_backwall GION_backwall", "fading 98 0 GION_backwall GION_backwall",
                   "faded 100 0 GION_backwall GION_backwall", "out 0 -1 GIOFF_backwall GIOFF_backwall",
                   "7=1 6=1 7=0 "], out


@CSCRIPT
@pytest.mark.parametrize("f,objs,off,call,shown", [
    ("jurassic_park_pro.shadow.json", ["Lbackwall2", "Lbackwall3", "Lbackwall", "Lbackwall1", "Lbackwall001"],
     "PadJpBackOff", None, None),
    ("jaws_le.shadow.json", ["f10", "f10a"] + ["f10a%d" % i for i in range(1, 6)] + ["f3a"] + ["f3a%d" % i for i in range(1, 6)],
     "PadJawsBackOff", "PadJawsBackFlash", "Famityisland"),
    ("john_wick_pro.shadow.json", ["Larche1", "Larche2", "Larche3"], "PadWickBackOff", None, "Flasharche")])
def test_back_wall_lights_out_at_load_then_the_machines(tmp_path, f, objs, off, call, shown):
    """The table left them blinking (State 2) or lit from load; out once it is
    loaded, they then light as the machine's LEDs do (lamps, or the call)."""
    m = load(f)
    ev = m["extra_vbs"]
    ours = ev[ev.index("Sub " + off):]
    extra = [shown, "FlashArcheTimer"] if shown else []
    # what the map's own top-level lines after it touch (John Wick: the gun
    # target and the crate's exit, PAD-1904/1933), so the script runs through
    after = [o for o in ("Targetgun", "Kexitcoffre") if o + "." in ours]
    out = _run(tmp_path, [T, "Dim " + ", ".join(objs + extra + after)] +
               ["Set %s = New T" % o for o in after] +
               ["Set %s = New T : %s.State = 2" % (o, o) for o in objs] +
               ["Set %s = New T : %s.Visible = True : %s.Enabled = True" % (o, o, o) for o in extra] + [
        ours,
        off,
        "WScript.Echo " + " & ".join("%s.State" % o for o in objs) +
        (" & \" \" & CInt(%s.Visible)" % shown if shown else ""),
    ] + (["%s 0, 1 : WScript.Echo CInt(%s.Visible)" % (call, shown),
          "%s 0, 0 : WScript.Echo CInt(%s.Visible)" % (call, shown)] if call else []))
    assert out[0] == "0" * len(objs) + (" 0" if shown else ""), out
    if call:
        assert out[1:] == ["-1", "0"], out


# ---- The Beatles (a rebuilt table: patch_beatles.py and its .vpxmap.json) ----

def test_beatles_back_wall_strips_are_the_machines_back_panel_gi():
    """The tribute flashed its back wall's five light strips (and the two
    flashers under them) from its orbit roll-overs and its mode timer; the
    machine keeps BACK PANEL GI lit in attract and as a game goes."""
    pb = pytest.importorskip("patch_beatles")
    m = load("beatles.vpxmap.json")
    assert m["lamp_calls"]["BackPanelGI"]["leds"] == [[9, 2]]
    assert m["lamp_calls"]["BackPanelGI"]["call"] == "PadBackWall"
    assert {"ModeActiveTimer_Timer", "flash1_hit", "flash3_hit", "flash5_hit"} <= set(m["quiet_subs"]["subs"])
    assert not m["switch_subs"]["flash2_hit"]["keep"] and not m["switch_subs"]["flash4_hit"]["keep"]
    out, _ = pb.patch_script("Option Explicit\nSub UpdateLamps\nEnd Sub\nDim PuPlayer\n"
                             "sub flash1_hit\n\tstrip1.visible = 1\nEnd Sub\n"
                             "Sub flash4_hit\n\tStrip7.visible = 1\nEnd Sub\n"
                             "Sub ModeActiveTimer_Timer\n\tstrip9.visible = 1\nEnd Sub\n", m)
    assert "Case 5 : PadBackWall 0, 1 : FadingLevel(1902) = 1" in out
    assert "Sub PadBackWall(n, v)" in out
    assert "strip1.visible = 1" not in out and "Strip7.visible = 1" not in out and "strip9.visible = 1" not in out
    assert "PulseSw 1072" in out                                 # the orbit's switch still closes


@CSCRIPT
def test_beatles_back_wall_follows_back_panel_gi_as_vbscript(tmp_path):
    pb = pytest.importorskip("patch_beatles")
    out, _ = pb.patch_script("Option Explicit\nDim PuPlayer\n", load("beatles.vpxmap.json"))
    sub = out[out.index("Sub PadBackWall(n, v)"):]
    sub = sub[:sub.index("End Sub") + len("End Sub")]
    objs = ["Strip1", "Strip3", "Strip5", "Strip7", "Strip9", "f4", "f5"]
    got = _run(tmp_path, [T, "Dim " + ", ".join(objs)] + ["Set %s = New T" % o for o in objs] + [
        sub, "PadBackWall 0, 1 : WScript.Echo " + " & ".join("CInt(%s.Visible)" % o for o in objs),
        "PadBackWall 0, 0 : WScript.Echo " + " & ".join("CInt(%s.Visible)" % o for o in objs)])
    assert got == ["-1" * 7, "0" * 7], got


def test_beatles_patched_before_its_back_wall_followed_the_machine_patches_again(tmp_path):
    pb = pytest.importorskip("patch_beatles")
    vs = pytest.importorskip("vpxsetup")
    m = load("beatles.vpxmap.json")
    mark = [k for k in m["repatch"] if "PAD-1716" in k.get("since", "")]
    assert len(mark) == 1
    old = tmp_path / "The Beatles_007 (PAD).script.vbs"
    old.write_text("Sub PadShow(obj, v) : obj.Visible = (v = 1) : End Sub\n", encoding="utf-8")
    assert mark[0]["why"] in vs.missed_fixes(str(tmp_path), "The Beatles_007 (PAD).vpx", m["repatch"])
    out, _ = pb.patch_script("Option Explicit\nSub UpdateLamps\nEnd Sub\nDim PuPlayer\n", m)
    old.write_text(out, encoding="utf-8")
    assert mark[0]["why"] not in vs.missed_fixes(str(tmp_path), "The Beatles_007 (PAD).vpx", m["repatch"])
