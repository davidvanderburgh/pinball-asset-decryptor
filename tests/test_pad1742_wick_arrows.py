"""PAD-1742: John Wick VPX, the red arrows at the back of the table stay dark.

Mike: "can you remove the red arrow that blinks at rear of the table. Its not in
the real game." JPSalas & marty's John_Wick_Legend.vpx has two red arrow-shaped
bulbs, Light001 and Light002, on the left ramp's entrance (Ramp013). Both are
saved blinking (State 2) and only the table's own light shows (aLights, quieted
by the bridge) ever touch them, so they blinked all game. The machine has no
insert there, so the map holds them dark like the table's other extra lights.
"""
import json
import os
import re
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

MAPS = ("john_wick_pro.shadow.json", "john_wick_le.shadow.json")
ARROWS = ("Light001", "Light002")
CSCRIPT = pytest.mark.skipif(not (sys.platform == "win32" and shutil.which("cscript")),
                             reason="runs the map's VBScript under cscript")


def load(f):
    return json.load(open(os.path.join(VPX, f), encoding="utf-8"))


def _patched(m):
    vs = pytest.importorskip("vpxshadow")
    keep = {k: m[k] for k in ("lamps", "lamp_calls", "extra_vbs", "dark") if k in m}
    out, _ = vs.patch(MINI_TRIBUTE, json.loads(json.dumps(dict(MINI_SHADOW, **keep))))
    return out


@pytest.mark.parametrize("f", MAPS)
def test_the_red_arrows_are_dark_and_nothing_lights_them(f):
    m = load(f)
    for name in ARROWS:
        assert name in m["dark"], name
        assert name not in m["lamps"], name
        assert name not in m.get("lamp_calls", {})
        assert name not in m.get("retrofit_lights", {}).get("lights", {})
        code = "\n".join(ln.split("'")[0] for ln in m.get("extra_vbs", "").split("\n"))
        assert not re.search(r"\b%s\b" % name, code)                # no sub of ours lights them


@pytest.mark.parametrize("f", MAPS)
def test_a_table_patched_before_patches_again(tmp_path, f):
    vs = pytest.importorskip("vpxsetup")
    m = load(f)
    marks = [k for k in m["repatch"] if "PAD-1742" in k["since"]]
    assert len(marks) == 2                     # the left ramp's arrows, then the arch arrow + stand-ins
    name = m["output"]
    script = tmp_path / (name[:-4] + ".script.vbs")
    for mark in marks:
        assert mark["absent"] in m["extra_vbs"]
        old = _patched(m).replace(mark["absent"], "")            # a script from before the fix
        script.write_text(old, encoding="utf-8")
        assert mark["why"] in vs.missed_fixes(str(tmp_path), name, m["repatch"])
        script.write_text(_patched(m), encoding="utf-8")
        assert mark["why"] not in vs.missed_fixes(str(tmp_path), name, m["repatch"])


# ---- PAD-1742, again: Mike's videos. The arrow he meant is the arch's Flasharche, a
# flasher whose image is a red arrow, shown by PAD-1716 for BACKPANEL FLASH (9/42) so
# it blinked in attract; and two stand-in lights the map cloned for BUILDING SPOTLIGHT
# (9/40) and RIGHT VUK FLASH (8/54), round glows by the right ramp the machine lacks.
GONE_LEDS = ([9, 42], [9, 40], [8, 54])


def _mapped_leds(m):
    for sect in (m["lamps"], m.get("lamp_calls", {}), m.get("retrofit_lights", {}).get("lights", {})):
        for k, v in sect.items():
            if k != "_" and isinstance(v, dict):
                for led in v["leds"]:
                    yield k, led


@pytest.mark.parametrize("f", MAPS)
def test_the_arch_arrow_and_the_two_stand_ins_light_from_nothing(f):
    m = load(f)
    assert [(k, led) for k, led in _mapped_leds(m) if led in GONE_LEDS] == []
    lights = m["retrofit_lights"]["lights"]
    assert "PadBuildingSpotlight" not in lights and "PadRightVukFlash" not in lights
    assert all("Flasharche" not in v.get("show", []) for k, v in m["lamp_calls"].items() if k != "_")
    code = "\n".join(ln.split("'")[0] for ln in m["extra_vbs"].split("\n"))
    assert not re.search(r"Flasharche\.Visible\s*=(?!\s*False)", code, re.I)   # ours only hide it
    assert not re.search(r"FlashArcheTimer\.Enabled\s*=(?!\s*False)", code, re.I)
    assert "PadWickBackOff" in m["after_init"] and "checkarche" in m["quiet_subs"]


@pytest.mark.parametrize("f", MAPS)
def test_the_patched_lamp_code_keys_nothing_on_those_leds(f):
    out = _patched(load(f))
    for b, n in GONE_LEDS:
        assert '"%d"' % (1000 + b * 100 + n) not in out, (b, n)
    assert "PadWickArch" not in out


@CSCRIPT
@pytest.mark.parametrize("f", MAPS)
def test_arrows_saved_blinking_go_dark_and_stay_dark_as_vbscript(tmp_path, f):
    """The bridge's own lamp code, as patched for John Wick: both arrows start
    blinking (their saved state); PadLampsInit puts them out, and the reassert
    every few ticks puts them out again after the table's light show (a
    LightSeq ending restores a light's saved state)."""
    out = _patched(load(f))
    body = out[out.index("Dim PadLamps, PadLampState"):]
    body = body[:body.index("End Sub", body.index("Sub PadReassertLamps")) + len("End Sub")]
    names = set()
    for ln in body.split("\n"):
        if ln.strip().startswith(("PadLamps.Add", "PadDark = Array")):
            names |= set(re.findall(r"\b[A-Za-z_]\w*\b", ln[ln.index("Array("):]))
    names -= {"Array"}
    names |= {"Larche1", "Larche2", "Larche3", "FlashArcheTimer", "Flasharche"}   # PadWickBackOff's
    names = sorted(names, key=str.lower)
    names = [n for i, n in enumerate(names) if n.lower() not in {x.lower() for x in names[:i]}]
    ev = load(f)["extra_vbs"]
    # the lamp subs only, to the end of PadWickBackOff: the car and crate code
    # after it (PAD-1904) runs table objects at load that this stand-in lacks,
    # and the script died there before it echoed a line
    ev = ev[:ev.index("End Sub", ev.index("Sub PadWickBackOff")) + len("End Sub")]
    lines =["Class T : Public Enabled, Visible, State, Color, ColorFull, Intensity, Name : End Class",
             "Dim " + ", ".join(names)]
    lines += ["Set %s = New T : %s.State = 1" % (n, n) for n in names]
    lines += ["Light001.State = 2 : Light002.State = 2",
              ev[ev.index("Sub PadGiChange"):],
              body,
              "WScript.Echo \"saved \" & Light001.State & Light002.State",
              "PadLampsInit",
              "WScript.Echo \"init \" & Light001.State & Light002.State",
              "Light001.State = 2 : Light002.State = 2",     # the table's light show ends
              "PadReassertLamps",
              "WScript.Echo \"reassert \" & Light001.State & Light002.State"]
    vbs = tmp_path / "t.vbs"
    vbs.write_text("\n".join(lines) + "\n", encoding="latin-1")
    r = subprocess.run(["cscript", "//nologo", str(vbs)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines() == ["saved 22", "init 00", "reassert 00"], r.stdout


TABLE = os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop", "virtual pinball tables",
                     "originals", "John_Wick_Legend.vpx")


@pytest.mark.skipif(not os.path.exists(TABLE), reason="the John Wick table is not on this PC")
def test_the_real_table_saves_the_arrows_red_and_blinking():
    """What the map is for: on the table itself the two are red, saved blinking,
    and its script never names them (only its aLights collection holds them)."""
    import struct
    import vpxfile
    t = vpxfile.VpxTable(TABLE)
    try:
        found = {}
        for d in t.items:
            if struct.unpack_from("<i", d, 0)[0] != 7:          # a Light
                continue
            f = {}
            for tag, p, _ in vpxfile.item_records(d):
                f.setdefault(tag, p)
            name = vpxfile.unwide(f["NAME"]).strip("\x00")
            if name in ARROWS:
                found[name] = (struct.unpack_from("<i", f["STAT"])[0],
                               struct.unpack_from("<I", f["COLR"])[0] & 0xFFFFFF)
        assert found == {n: (2, 0x0000FF) for n in ARROWS}     # blinking, red (COLORREF)
        for name in ARROWS:
            assert not re.search(r"\b%s\b" % name, t.script(), re.I)
    finally:
        t.ole.close()
