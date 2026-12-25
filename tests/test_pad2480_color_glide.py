"""PAD-2480: a preset, Undo, Redo or paste on the Color profile tab eases to the new look; a drag stays immediate."""
import json
import re
import shutil
import subprocess

import pytest

from tests.test_pad2294_motion import STATIC, read

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
JS = STATIC / "js"
COLOR, PANE = read(JS / "tabs" / "color.js"), read(JS / "tabs" / "color_pane.js")

LOOKS = """
const flat = () => ({ name: "A", gamma: [1, 1, 1], gain: [1, 1, 1], lift: 0, saturation: 1, brightness: 1, contrast: 1,
  ranges: [], curves: {} });
const R1 = [0, 60, 30, 20, 1.5, 1, 0.15], R2 = [120, 40, 10, -40, 0.5, 2, 0.3];
const other = () => ({ name: "B", gamma: [4, 0.25, 1.3], gain: [0.5, 1.2, 1], lift: 0.1, saturation: 0, brightness: 1.4,
  contrast: 0.8, ranges: [R1, R2], curves: { rgb: [[0, 0], [128, 90], [255, 255]] } });
"""


def run(script):
    src = 'import * as L from %s;\n' % json.dumps((JS / "core" / "lookease.js").as_uri())
    r = subprocess.run(["node", "--input-type=module"], input=src + LOOKS + script, capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_it_starts_and_ends_exactly_on_the_two_looks():
    got = run("""const a = flat(), b = other(), s = L.betweenLooks(a, b, 0), e = L.betweenLooks(a, b, 1);
      console.log(JSON.stringify({ s, e, b, same: e === b }));""")
    assert got["same"] and got["e"] == got["b"]
    s = got["s"]
    assert s["gamma"] == s["gain"] == [1, 1, 1] and (s["lift"], s["saturation"], s["brightness"], s["contrast"]) == (0, 1, 1, 1)
    assert s["name"] == "B"


def test_middle_shades_go_evenly_along_their_log_track():
    g = run("console.log(JSON.stringify(L.betweenLooks(flat(), other(), 0.5).gamma))")
    assert g[:2] == pytest.approx([2, 0.5])


def test_color_ranges_come_from_nothing_and_from_where_they_stood():
    got = run("""const a = flat(), b = other(), one = { ...other(), ranges: [R2] };
      console.log(JSON.stringify({ fresh: L.betweenLooks(a, b, 0).ranges, half: L.betweenLooks(a, b, 0.5).ranges,
        gone: L.betweenLooks(b, a, 0.5).ranges, moved: L.betweenLooks(b, one, 0.5).ranges,
        back: L.betweenLooks(one, b, 0).ranges, R1, R2 }));""")
    assert [r[3:6] for r in got["fresh"]] == [[0, 1, 1], [0, 1, 1]]
    assert got["half"][0][3:6] == [10, 1.25, 1] and got["half"][0][0] == 0
    assert got["gone"] == []
    assert got["moved"] == [got["R2"]]                 # the first one removed: the second one's sliders stay put
    assert got["back"][1] == got["R2"] and got["back"][0][3:6] == [0, 1, 1]


def test_lines_ease_from_the_line_on_screen_whatever_the_points():
    got = run("""const id = Array.from({ length: 256 }, (_, i) => i), up = id.map((v) => Math.min(255, v + 40));
      const a = { out: [id, id, id], ch: { r: up } }, b = { out: [up, id, id], ch: { rgb: up } };
      const s = L.mixLines(a, b, 0), h = L.mixLines(a, b, 0.5), e = L.mixLines(a, b, 1);
      console.log(JSON.stringify({ s: [s.out[0][100], s.ch.rgb[100], s.ch.r[100]], h: [h.out[0][100], h.ch.rgb[100], h.ch.r[100]],
        e: [e.out[0][100], e.ch.rgb[100], e.ch.r[100]] }));""")
    assert got == {"s": [100, 100, 140], "h": [120, 120, 120], "e": [140, 140, 100]}


def test_the_same_numbers_under_another_name_are_the_same_look():
    got = run("""const b = other(), c = { ...other(), name: "C" }, d = other(); d.curves.rgb[1][1] = 91;
      const e = other(); e.ranges.pop(); const f = other(); f.gamma[2] = 1.31;
      console.log(JSON.stringify([L.sameLook(b, c), L.sameLook(b, d), L.sameLook(b, e), L.sameLook(b, f), L.sameLook(b, flat())]));""")
    assert got == [True, False, False, False, False]


def test_no_time_at_all_without_a_page_to_show_it_on():
    assert run("console.log(JSON.stringify(L.lookMs()))") == 0


def test_buttons_ease_and_controls_that_are_dragged_or_typed_in_do_not():
    assert "JSON.stringify(clip.values)), { glide: true })" in PANE
    for button in ("update({ ranges: [] }, { glide: true })", "update({ curves: {} }, { glide: true })", "put(IDENT, { glide: true })",
                   "update({ saturation: v ? 0 : 1 }, { glide: true })"):
        assert button in COLOR, button
    assert not [ln for ln in COLOR.splitlines() if "onInput=" in ln and "glide" in ln]


def test_every_control_is_told_what_to_show():
    for src, n in ((COLOR, 1), (PANE, 2)):
        for part in ("Controls", "Ranges", "CurveEditor"):
            assert len(re.findall(r"<\$\{%s\} s=\$\{s\} p=\$\{p\} shown=\$\{shown\}" % part, src)) == n, part
