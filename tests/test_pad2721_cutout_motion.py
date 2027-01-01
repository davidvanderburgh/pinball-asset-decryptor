"""PAD-2721: how "Cut out the subject" shows what it made: the line round the subject (static/js/tabs/cutout_motion.js), the
click that flips before and after (static/js/core/wipe.js) and the strip a clip's frames fill in while it is cut."""

import json
import os
import shutil
import subprocess
import threading

import pytest
from PIL import Image

from pinball_decryptor.core import checksums, cutout, video
from pinball_decryptor.webui import cutout as WC
from tests import test_pad2462_cutout as T
from tests.test_pad2462_cutout import _finder, images, needs_ffmpeg  # noqa: F401
from tests.webui_harness import web_app

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")


# ------------------------------------------------------------------------------------------------ the page
@pytest.fixture(scope="module")
def js(tmp_path_factory):
    at = tmp_path_factory.mktemp("cutout")
    for name in ("tabs/cutout_motion", "core/moments", "core/dots", "core/wipe", "core/motion"):
        with open(os.path.join(T.JS, name + ".js"), encoding="utf-8") as f:
            text = f.read()
        for a in ("../core/", "./"):
            for b in ("moments", "dots", "motion", "ui"):
                text = text.replace('"%s%s.js"' % (a, b), '"./%s.mjs"' % b)
        (at / (name.split("/")[1] + ".mjs")).write_text(text, encoding="utf-8")
    (at / "ui.mjs").write_text("""
export const html = null, Icon = null, Seg = null, cx = null;
let kept = [], i = 0;
export const again = () => { i = 0; };
export const useEffect = () => {};
export const useRef = (v) => { const k = i++; return kept[k] ??= { current: v }; };
export const useState = (v) => { const k = i++; kept[k] ??= { v };
  return [kept[k].v, (to) => { kept[k].v = typeof to === "function" ? to(kept[k].v) : to; }]; };
export const fresh = () => { kept = []; i = 0; };
""", encoding="utf-8")

    def run(code):
        (at / "t.mjs").write_text('import * as C from "./cutout_motion.mjs";\nimport * as W from "./wipe.mjs";\n'
                                  'import * as U from "./ui.mjs";\nconst say = (x) => console.log(JSON.stringify(x));\n'
                                  + code, encoding="utf-8")
        got = subprocess.run(["node", str(at / "t.mjs")], capture_output=True, text=True, encoding="utf-8", timeout=30)
        assert got.returncode == 0, got.stderr
        return [json.loads(line) for line in got.stdout.splitlines()]
    return run


SHAPES = {
    "disc": (lambda x, y: (x - 20) ** 2 + (y - 15) ** 2 <= 100, 1),
    "ring": (lambda x, y: 36 <= (x - 20) ** 2 + (y - 15) ** 2 <= 144, 2),
    "cut off by the edge": (lambda x, y: (x - 20) ** 2 + (y - 29) ** 2 <= 100, 1),
    "all of it": (lambda x, y: True, 1),
    "nothing": (lambda x, y: False, 0),
    "a speck": (lambda x, y: 5 <= x <= 6 and 5 <= y <= 6, 0),
    "two that touch at a corner": (lambda x, y: (4 <= x < 12 and 4 <= y < 12) or (12 <= x < 20 and 12 <= y < 20), 2),
    "one cell wide": (lambda x, y: y == 9 and 3 <= x < 30, 1),
}


@needs_node
@pytest.mark.parametrize("shape", SHAPES)
def test_the_line_goes_all_the_way_round(js, shape):
    inside, count = SHAPES[shape]
    alpha = [255 if inside(x, y) else 0 for y in range(30) for x in range(40)]
    loops = js("say(C.outlines(%s, 40, 30));" % json.dumps(alpha))[0]
    assert len(loops) == count
    drawn = {tuple(c) for line in loops for c in line}
    for line in loops:
        assert min(y for _x, y in line) == line[0][1]                       # from the top
        for (x0, y0), (x1, y1) in zip(line, line[1:] + line[:1]):
            assert max(abs(x0 - x1), abs(y0 - y1)) == 1                     # no gap, and closed
    if count:
        there = {(x, y) for y in range(30) for x in range(40) if inside(x, y)}
        rim = {(x, y) for x, y in there if {(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)} - there}
        assert drawn == rim


@needs_node
def test_the_line_runs_round_stays_and_goes(js):
    start, half, full, going, gone = js(
        "for (const t of [0, C.ROUND / 2, C.ROUND, (C.OUT[0] + C.OUT[1]) / 2, C.MS]) say(C.lit(t, 100));")
    assert start == [0, 0] and half == [0, 50] and full == [0, 100] and going == [50, 100] and gone == [100, 100]


@needs_node
def test_a_cell_fills_by_its_own_frames(js):
    assert js("say([0, 10, 15, 20, 21, 30].map((at) => C.onTheWay([0, 20, 40], 1, at)));"
              "say([0, 1].map((at) => C.onTheWay([0, 20, 40], 0, at)));") == [[0, 0.45, 0.7, 0.95, 1, 1], [0, 1]]


WIPE = """
const box = { left: 0, width: 200 };
const ev = (x, more) => ({ clientX: x, clientY: 0, button: 0, pointerId: 1, preventDefault() {}, stopPropagation() {},
  currentTarget: { setPointerCapture() {}, hasPointerCapture: () => true }, ...more });
const use = (o) => { U.again(); const w = W.useWipe("x", o); w.props.ref.current = { getBoundingClientRect: () => box }; return w; };
const at = (o) => use(o).split;
const F = { flip: true, start: 0 };
"""


@needs_node
def test_a_click_flips_and_a_drag_drags(js):
    got = js(WIPE + """
const click = (x) => { use(F).props.onPointerDown(ev(x)); use(F).props.onPointerMove(ev(x + 2)); use(F).props.onPointerUp(ev(x + 2)); return at(F); };
say([at(F), click(100), click(100)]);
use(F).props.onPointerDown(ev(100)); const down = at(F);
use(F).props.onPointerMove(ev(150)); const moved = at(F);
use(F).props.onPointerUp(ev(150));
say([down, moved, at(F)]);
use(F).props.onKeyDown(ev(0, { key: " " })); const space = at(F);
use(F).props.onKeyDown(ev(0, { key: "Enter" })); const enter = at(F);
use(F).props.onKeyDown(ev(0, { key: "ArrowRight" }));
say([space, enter, at(F)]);
""")
    assert got == [[0, 100, 0], [0, 75, 75], [0, 100, 100]]


@needs_node
def test_the_other_wipes_still_move_the_line_to_the_press(js):
    assert js(WIPE + """
const start = at();
use().props.onPointerDown(ev(40)); const down = at();
use().props.onPointerMove(ev(41)); const moved = at();
use().props.onKeyDown(ev(0, { key: " " }));
say([start, down, moved, at(), "onPointerUp" in use().props]);
""") == [[50, 20, 20.5, 20.5, False]]


# ------------------------------------------------------------------------------------------------ the clip
@needs_ffmpeg
def test_the_frames_are_seen_in_order_and_the_clip_is_the_same(tmp_path):
    film = str(tmp_path / "f.mp4")
    T._film(film)
    plan, seen = cutout.plan_clip(film), []

    def _broken(n, raw):
        raise RuntimeError("no room")
    made = [cutout.cut_clip(film, str(tmp_path), plan, None, seen=s)
            for s in (None, lambda n, raw: seen.append((n, len(raw))), _broken)]
    assert seen == [(n, 320 * 240 * 4) for n in range(20)]
    md5 = [subprocess.run([video.find_ffmpeg(), "-v", "error", "-i", p, "-map", "0", "-f", "framemd5", "-"],
                          capture_output=True, check=True).stdout for p in made]
    assert len(set(md5)) == 1 and md5[0].count(b"\n") > 20


def test_the_strip_has_the_first_and_the_last_frame():
    assert WC.strip_frames(1) == [0] and WC.strip_frames(0) == [0] and WC.strip_frames(4) == [0, 1, 2, 3]
    many = WC.strip_frames(240)
    assert len(many) == WC.STRIP == len(set(many)) and (many[0], many[-1]) == (0, 239)


@needs_ffmpeg
def test_the_strip_fills_while_the_clip_is_cut(tmp_path, monkeypatch):
    folder = T.tv._project(tmp_path, ("video/fly.mov",))
    T._slot(folder / "video/fly.mov", "prores.mov")
    checksums.generate_checksums(str(folder))
    film = tmp_path / "mine" / "My film.mp4"
    T._film(film)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        fly = T.tv._rels(T.tv._scan(w, folder))[0]
        tab = w.window.service("video")
        tab._assign[fly] = str(film)
        assert w.call("video.cutout_open", fly) is True
        T._state(w, "try", "video")
        temp = tab._cut["dir"]
        go, real = threading.Event(), cutout.cut_clip

        def _held(*a):
            """The clip stands still after its fifth frame until the strip was looked at."""
            def _seen(n, raw):
                a[-1](n, raw)
                if n == 4:
                    go.wait(30)
            return real(*a[:-1], _seen)
        monkeypatch.setattr(cutout, "cut_clip", _held)
        try:
            assert w.call("video.cutout_clip") is True
            strip = T.tv._wait(w, lambda st: sum(map(bool, ((st.get("cutout") or {}).get("strip") or {}).get("got", []))) == 3
                               and st["cutout"]["strip"]["at"] == 4)["cutout"]["strip"]
            assert strip["want"] == [0, 2, 4, 6, 8, 11, 13, 15, 17, 19] and (strip["w"], strip["h"]) == (320, 240)
            assert [bool(p) for p in strip["got"]] == [True] * 3 + [False] * 7
            with Image.open(strip["got"][0]) as im:
                assert im.size == (200, 150) and im.mode == "RGBA"
                assert im.getpixel((2, 2))[3] == 0 and im.getpixel((100, 75))[3] == 255
        finally:
            go.set()
        T.tv._wait(w, lambda st: tab._assign[fly].endswith("My film (cut out).mov"))
        T.tv._wait(w, lambda st: not os.path.isdir(temp))


def test_a_second_try_leaves_no_folder_behind(images, monkeypatch):                              # noqa: F811
    w, _root, tab, me = images
    tab._assignments[T.PNG] = me
    folders, real = [], WC.pad_temp.mkdtemp

    def _mkdtemp(*a, **k):
        folders.append(real(*a, **k))
        return folders[-1]
    monkeypatch.setattr(WC.pad_temp, "mkdtemp", _mkdtemp)
    assert w.call("images.cutout_open", T.PNG) is True
    T._state(w, "edit")
    job = tab._cut
    with Image.open(me) as im:
        WC.CutoutMixin._cut_pictures(job, im.convert("RGBA"), T.np.ones((im.height, im.width), T.np.float32))
    assert len(folders) == 2 and not os.path.isdir(folders[0]) and os.path.isdir(folders[1])
    w.call("images.cutout_close")
    T._gone(w)
    assert not os.path.isdir(folders[1])
