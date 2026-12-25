"""PAD-2351: the Multi-boot preview changes games as promptly as the machine's
own menu does, and the size bar's bands slide when an image comes or goes.

The machine's menu CUTS: a flipper press puts the next game up in one frame
(60 frames a second off the emulator).  So the preview doesn't slide either;
it has the next pictures drawn, and fetched, before a press asks for them."""
import json
import os
import re
import shutil
import subprocess
import time
import types
from pathlib import Path

import pytest

from pinball_decryptor.webui import multiboot_core as mt
from tests.webui_harness import web_app

STATIC = Path(mt.__file__).resolve().parent / "static"
node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


# ------------------------------------------------------------ drawing ahead
@pytest.fixture
def snaps(monkeypatch, tmp_path):
    """The selector stood in for: every snapshot writes a small picture.
    ``snaps.drawn`` is the cards in order, ``snaps.bad`` those that fail."""
    from PIL import Image

    from pinball_decryptor.webui import multiboot_panel as mbp
    for name in ("AUTO", "PLAN", "PROBE"):
        monkeypatch.setenv("PAD_MULTIBOOT_" + name, "0")
    monkeypatch.setattr(mt._mac, "enabled", lambda: False)
    rec = types.SimpleNamespace(drawn=[], bad=set())

    def commands(_binary, _conf, _media, ppm, highlight, frame, *_a, **_k):
        return [("frame %d" % frame, ["snap", str(highlight), ppm])]

    def popen(argv, **_kw):
        assert argv[0] == "snap", argv
        hl = int(argv[1])
        rec.drawn.append(hl)
        if hl not in rec.bad:
            Image.new("RGB", (68, 38), (hl * 20, 0, 0)).save(argv[2], "PPM")
        rc = 1 if hl in rec.bad else 0
        return types.SimpleNamespace(stdout=iter([b"x\n"]), wait=lambda: rc)
    monkeypatch.setitem(mbp._GLOBALS, "snapshot_commands", commands)
    monkeypatch.setitem(mbp._GLOBALS, "preview_highlight", lambda _f, hl: hl)
    monkeypatch.setitem(mbp._GLOBALS, "runtime",
                        types.SimpleNamespace(rehead=lambda argv: argv))
    monkeypatch.setitem(mbp._GLOBALS, "subprocess",
                        types.SimpleNamespace(Popen=popen, PIPE=subprocess.PIPE,
                                              STDOUT=subprocess.STDOUT))
    for name in ("_GLOBALS", "mt"):
        where = getattr(mbp, name)
        put = monkeypatch.setitem if isinstance(where, dict) else monkeypatch.setattr
        put(where, "PREVIEW_AUDIO_CTL_FILE", str(tmp_path / "ctl.json"))
    return rec


def _card(w, tmp_path, n):
    """*n* games with the first one's picture up, as the pipeline leaves it."""
    from PIL import Image
    os.environ["PAD_UI_NO_RIG"] = "0"       # the harness put it back on 1
    for i in range(n):
        p = tmp_path / ("g%d_pro-1_00_0.Release.8G.sdcard.raw" % i)
        p.write_bytes(b"\0" * 16)
        w.answers.append(str(p))
        w.call("multiboot.add_choice", "_add_image")
        w.drain()
    panel = w.window._multiboot_panel

    def up():
        panel._out_var.set(str(tmp_path / "menu.multi.raw"))
        panel._hl_var.set("0")
        form = panel.form()
        fp = mt.preview_fingerprint(form)
        ppm = mt.frame_path(mt.preview_dir_for(form.out), fp, 0, 0)
        os.makedirs(os.path.dirname(ppm), exist_ok=True)
        Image.new("RGB", (68, 38)).save(ppm, "PPM")
        panel._pv_fp, panel._pv_bin, panel._pv_visual = fp, "selector", "v"
        panel._pv_idle = False
        panel._auto_preview.set(True)
        panel._pv_cache[fp, 0, 0] = ppm
        assert panel.load_frame(ppm, 0, 0, 1)
    w.run(up)
    return panel


def _settle(w, panel, done):
    end = time.time() + 20
    while time.time() < end:
        w.drain()
        if w.run(lambda: not panel._pv_busy and done()):
            return
        time.sleep(0.01)
    raise AssertionError("never settled")


def test_the_cards_beside_the_pick_are_drawn_and_handed_to_the_page(tmp_path, snaps):
    with web_app(tmp_path, mfr="stern") as w:
        panel = _card(w, tmp_path, 6)
        assert w.run(panel._draw_ahead)
        _settle(w, panel, lambda: len(panel._pv_cache) == 6)
        assert snaps.drawn == [1, 5, 2, 4, 3]           # nearest first
        pv = w.state("multiboot")["preview"]
        assert len(pv["near"]) == 5 and len(set(pv["near"])) == 5
        assert all(os.path.isfile(p) for p in pv["near"])
        assert pv["frame"]["src"] not in pv["near"]
        # a press shows the picture the page already has, and draws nothing
        w.call("multiboot.flip", 1)
        w.drain()
        now = w.state("multiboot")["preview"]
        assert now["hl"] == 1 and now["frame"]["src"] == pv["near"][0]
        w.drain()
        assert snaps.drawn == [1, 5, 2, 4, 3]


def test_a_card_that_will_not_draw_is_tried_once(tmp_path, snaps):
    snaps.bad.add(1)
    with web_app(tmp_path, mfr="stern") as w:
        panel = _card(w, tmp_path, 3)
        w.run(panel._draw_ahead)
        _settle(w, panel, lambda: len(snaps.drawn) == 2)
        w.run(panel._draw_ahead)
        _settle(w, panel, lambda: True)
        assert snaps.drawn == [1, 2]


def test_drawing_ahead_gives_way(tmp_path, snaps):
    with web_app(tmp_path, mfr="stern") as w:
        panel = _card(w, tmp_path, 6)

        def refused(name, value):
            was = getattr(panel, name)
            setattr(panel, name, value)
            try:
                return not panel._draw_ahead()
            finally:
                setattr(panel, name, was)
        assert w.run(refused, "_busy", True)
        assert w.run(refused, "_pv_idle", True)
        assert w.run(refused, "_pv_debounce_job", "job")
        w.run(panel._auto_preview.set, False)
        assert not w.run(panel._draw_ahead)
        w.run(panel._auto_preview.set, True)
        # another form: these pictures are not of it
        w.run(lambda: setattr(panel, "_pv_fp", "other"))
        assert not w.run(panel._draw_ahead)
        assert snaps.drawn == []
        w.run(lambda: setattr(panel, "_pv_fp", panel._current_key()[0]))
        assert w.run(panel._draw_ahead)             # ...and it was only those
        _settle(w, panel, lambda: len(panel._pv_cache) == 6)


def test_a_waiting_size_check_goes_before_all_but_the_two_beside(tmp_path, snaps):
    with web_app(tmp_path, mfr="stern") as w:
        panel = _card(w, tmp_path, 6)
        w.run(lambda: (setattr(panel, "_plan_job", "job"), panel._draw_ahead()))
        _settle(w, panel, lambda: panel._pv_ahead_job is not None)
        assert snaps.drawn == [1, 5]
        w.run(lambda: (setattr(panel, "_plan_job", None), panel._draw_ahead()))
        _settle(w, panel, lambda: len(panel._pv_cache) == 6)


# -------------------------------------------------------------- the size bar
def test_a_band_keeps_its_key_when_its_place_changes():
    from pinball_decryptor.webui.multiboot_panel import band_keys
    before = band_keys([("Image 1 - a.raw", 1, "image"), ("Image 2 - b.raw", 1, "image"),
                        ("Image 3 - a.raw", 1, "image"), ("Free for updates", 1, "free")],
                       ["a.raw", "b.raw", "a.raw"])
    after = band_keys([("Image 1 - b.raw", 1, "image"), ("Free for updates", 9, "free")], ["b.raw"])
    assert len(set(before)) == 4
    assert after == [before[1], before[3]]


def _js(script):
    src = "import * as M from %s;\n" % json.dumps((STATIC / "js" / "core" / "bandslide.js").as_uri())
    r = subprocess.run(["node", "--input-type=module"], input=src + script, capture_output=True,
                       text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


BANDS = """const b = (key, pct, kind = "image") => ({ key, pct, kind });
const out = (l) => console.log(JSON.stringify(l.map((x) => [x.key, x.pct, !!x.fresh, !!x.gone])));
"""


@node
def test_an_added_image_opens_from_nothing():
    assert _js(BANDS + """out(M.slideBands([b("a", 40), b("free", 60, "free")],
        [b("a", 40), b("b", 40), b("free", 20, "free")]));""") == [
        ["a", 40, False, False], ["b", 40, True, False], ["free", 20, False, False]]


@node
def test_a_removed_image_shuts_where_it_was():
    assert _js(BANDS + """out(M.slideBands([b("a", 30), b("b", 30), b("c", 30), b("free", 10, "free")],
        [b("a", 30), b("c", 30), b("free", 40, "free")]));""") == [
        ["a", 30, False, False], ["b", 0, False, True], ["c", 30, False, False], ["free", 40, False, False]]
    assert _js(BANDS + 'out(M.slideBands([b("a", 50), b("b", 50)], [b("b", 50)]));')[0] == ["a", 0, False, True]


@node
def test_another_card_and_a_first_measurement_do_not_slide():
    assert _js(BANDS + 'out(M.slideBands([], [b("a", 50)]));') == [["a", 50, False, False]]
    assert _js(BANDS + """out(M.slideBands([b("a", 50), b("free", 50, "free")],
        [b("z", 20), b("free", 80, "free")]));""") == [["z", 20, False, False], ["free", 80, False, False]]


def test_nothing_moves_with_reduced_motion():
    css = (STATIC / "css" / "tabs" / "multiboot.css").read_text(encoding="utf-8")
    block = css[css.index("@media (prefers-reduced-motion: reduce)"):]
    assert ".mb-bar > i, .mb-bar .b-over { transition: none; }" in block
    assert ".mb-clip { display: none; }" in block           # a GIF plays on whatever the CSS says
    js = (STATIC / "js" / "tabs" / "multiboot.js").read_text(encoding="utf-8")
    assert "still() ? next : slideBands" in js
    # the band that is going stays a little longer than it takes to shut
    slow = int(re.search(r"--dur-slow:\s*(\d+)ms", (STATIC / "css" / "app.css").read_text(encoding="utf-8"))[1])
    gone = int(re.search(r"GONE_MS = (\d+)", (STATIC / "js" / "core" / "bandslide.js").read_text(encoding="utf-8"))[1])
    assert slow < gone <= 2 * slow
