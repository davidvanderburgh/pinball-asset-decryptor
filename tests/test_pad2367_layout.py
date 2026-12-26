"""PAD-2367: the screen layout editor on Spooky, Pinball Brothers, Barrels of Fun, American Pinball and Dutch Pinball:
the places it shows are the runtimes' own, its calls write the keys, and a title that places nothing has no editor."""
import io
import os
import re
import tarfile

import pytest

from pinball_decryptor.core import screen_layout as SL
from pinball_decryptor.plugins.spooky import custom_modes as SM
from pinball_decryptor.webui import modes_places as MP
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(*rel):
    with open(os.path.join(ROOT, "tools", *rel), encoding="utf-8") as f:
        return f.read()


def _near(a, b):
    assert [round(float(x), 1) for x in a] == [round(float(x), 1) for x in b]


def test_unity_places_are_the_runtimes():
    s, g = _src("spooky_emu", "modes", "unity", "PadModes.cs"), SL.GEOMETRY["unity"]
    m = re.search(r'p == "top" \? ([\d.]+)f : p == "bottom" \? ([\d.]+)f : ([\d.]+)f', s)
    for word, y0 in zip(("top", "bottom", "middle"), m.groups()):        # Unity counts up from the bottom
        _near(g["panels"][word], (22, 100 * (1 - float(y0) - 0.27), 56, 27))
    for k in ("title", "value", "timer"):
        y0, y1 = [float(x) for x in re.search(r'%s = Text\("%s", ([\d.]+)f, ([\d.]+)f\)' % (k, k), s).groups()]
        _near(g["texts"][k + "_at"], (4, 100 * (1 - y1), 92, 100 * (y1 - y0)))


def test_godot_places_are_the_runtimes():
    s, g = _src("spooky_emu", "modes", "godot", "pad_modes.gd"), SL.GEOMETRY["godot"]
    for word, y in re.findall(r'"(top|middle|bottom)": ([\d.]+)', re.search(r"const PLACES := \{.*\}", s).group(0)):
        _near(g["panels"][word], (22, 100 * float(y), 56, 27))
    for k in ("title", "value", "timer"):
        y, h = re.search(r'_style\(labels\["%s"\].*w, h, ([\d.]+), ([\d.]+)\)' % k, s).groups()
        _near(g["texts"][k + "_at"], (4, 100 * float(y), 92, 100 * float(h)))


def test_proc_places_are_the_runtimes():
    s, g, u = _src("spooky_emu", "modes", "proc", "padmodes_proc.py"), SL.GEOMETRY["proc"], SL.GEOMETRY["unity_player"]
    for word, y in re.findall(r'"(top|middle|bottom)": ([\d.]+)', re.search(r"\nPLACES = \{.*\}", s).group(0)):
        _near(g["panels"][word], (22, 100 * float(y), 56, 27))
    for k in ("title", "value", "timer"):
        y, h = re.search(r'\("%s", .*, ([\d.]+), ([\d.]+), "f' % k, s).groups()
        _near(g["texts"][k + "_at"], (4, 100 * float(y), 92, 100 * float(h)))
    # Alice Cooper: the panel lines the game's own player draws, on 684 x 384
    for word, y in re.findall(r'"(top|middle|bottom)": (\d+)', re.search(r"\nUNITY_PLACES = \{.*\}", s).group(0)):
        assert abs(u["panels"][word][1] - int(y) / 384 * 100) < 0.05
    rows = eval(re.search(r"\nPANEL_ROWS = (\{.*\})", s).group(1))                          # noqa: S307
    assert {k + "_at": list(v) for k, v in rows.items()} == u["texts"]


def test_pb_and_lebowski_text_places_are_the_runtimes():
    s = _src("padvm", "pbmodes.h")
    boxes = re.search(r"own\[3\]\[4\] = \{(.*?)\};", s).group(1)
    got = [[int(n) for n in b.split(",")] for b in re.findall(r"\{([\d, ]+)\}", boxes)]
    assert got == list(SL.GEOMETRY["freewpc"]["texts"].values())
    s = _src("proc_modes", "padmodes_dp.py")
    s = s[s.index("def dp_placed"):]
    for k in ("title", "value", "timer"):
        b = re.search(r'\("%s", [^(]*(?:\(\)[^(]*|\([^)]*\)[^(]*)*?\((\d+, \d+, \d+, \d+)\)\)' % k, s).group(1)
        assert [int(n) for n in b.split(",")] == SL.GEOMETRY["dp_display_controller"]["texts"][k + "_at"]


def test_every_title_that_takes_places_has_the_editor():
    from pinball_decryptor.plugins import proc_modes as PRM
    from pinball_decryptor.plugins.bof import custom_modes as BM
    from pinball_decryptor.plugins.pb import custom_modes as PM
    n = 0
    for api in (SM, PM, BM, PRM.maker("ap"), PRM.maker("dp")):
        for t in api.titles():
            port = api.load_port(t["label"])
            takes = "panel_at" in api.title_form(port)
            assert takes == (port["game"] not in ("dominos", "rob_zombie", "AAIW")), t["label"]
            assert bool(MP.layout(api, t["label"])) == takes, t["label"]
            if takes:
                form = [k for _g, ks in api.form_groups(port) for k in ks]
                assert {"panel_at", "title_at", "value_at", "timer_at", "multiball_until", "start_at"} <= set(form)
                n += 1
    assert n > 15


def test_dragging_writes_the_keys(tmp_path, monkeypatch):
    from pinball_decryptor.core import preview
    monkeypatch.setattr(preview, "enabled", lambda feature: feature == "modes")
    monkeypatch.setenv("PAD_SPOOKY_MODES_DIR", str(tmp_path / "spooky_modes"))
    p = tmp_path / "v2025.12.01.09.scooby"
    with tarfile.open(str(p), "w:gz") as t:
        t.addfile(tarfile.TarInfo("game"), io.BytesIO(b""))
    with web_app(tmp_path, mfr="spooky") as w:
        if "spooky" not in {m.key for m in w.window.manufacturers}:
            pytest.skip("no spooky plugin (its crypto dependency is missing)")
        w.call("ui.select_tab", "modes")
        w.run(lambda: w.window.extract_input_var.set(str(p)))
        w.drain()
        svc = w.window.service("modes")
        w.run(svc.spk_refresh)
        st = lambda: w.state("modes")["spk"]                                               # noqa: E731
        el = lambda scr, k: next(e for e in st()["layout"][scr]["elements"] if e["key"] == k)   # noqa: E731
        assert el("mode", "panel_at")["box"] == [22.0, 37.0, 56.0, 27.0]
        w.call("modes.spk_place", "mode", "title_at", [10, 5, 80, 50.128])
        assert st()["form"]["title_at"] == "10 5 80 50.13" and el("mode", "title_at")["set"]
        w.call("modes.spk_place_many", "title", [["panel_at", [0, 60, 100, 40]], ["timer_at", [90, 0, 10, 20]]])
        assert st()["title_cfg"]["panel_at"] == "0 60 100 40" and st()["title_cfg"]["timer_at"] == "90 0 10 20"
        assert el("mode", "panel_at")["where"] == "title"                 # the open mode follows every mode's
        w.call("modes.spk_place", "mode", "title_at", None)
        assert not st()["form"].get("title_at") and st()["check"]["ok"], st()["check"]
        w.call("modes.spk_panel_word", "title", "top")
        assert st()["title_cfg"]["panel"] == "top" and not st()["title_cfg"].get("panel_at")
        for bad in ("game_type_at", "screen#a#b#0"):
            with pytest.raises(Exception, match="not a place"):
                w.run(lambda b=bad: svc.spk_place("mode", b, [0, 0, 1, 1]))
