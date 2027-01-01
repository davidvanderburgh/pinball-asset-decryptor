"""PAD-2764: the boot menu glides from game to game, on the machine and in the Multi-boot
tab's preview, by the same numbers."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from pinball_decryptor.webui import multiboot_core as mt
from tests.test_pad2351_multiboot_motion import _card, _settle, snaps  # noqa: F401
from tests.webui_harness import web_app

ROOT = Path(__file__).resolve().parent.parent
SEL = ROOT / "tools" / "spike2_emu" / "codeselect"
GLIDE = Path(mt.__file__).resolve().parent / "static" / "js" / "core" / "menuglide.js"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="runs the menu program's own code")


def c_number(name, text):
    return float(re.search(r"#define %s\s+([\d.]+)f?" % name, text).group(1))


def run_js(body):
    src = "import * as G from %s;\n%s" % (json.dumps(GLIDE.as_uri()), body)
    out = subprocess.run(["node", "--input-type=module", "-e", src], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


# ------------------------------------------------------------ one set of numbers
@node
def test_the_page_moves_by_the_machines_numbers():
    c = (SEL / "motion.h").read_text() + (SEL / "motion.c").read_text()
    got = run_js("console.log(JSON.stringify([G.MOVE_MS, G.GROW_MS, G.LEAD_MS]))")
    assert got == [c_number(n, c) for n in ("MOVE_MS", "GROW_MS", "LEAD_MS")]


# Ten presses 70 ms apart and a look at the highlight every 10 ms: the same walk for both.
WALK = [(n, carousel, d) for n, carousel in ((3, 0), (4, 0), (7, 1)) for d in (1, -1)]


def walk_js():
    return run_js("""
const out = [];
for (const [n, carousel, d] of %s) {
  const m = { menu: [1360, 768, n, carousel] };
  let hl = 0, v = G.rest(0);
  const at = [];
  for (let t = 0; t < 1000; t += 10) {
    if (t %% 70 === 0 && t < 700) { hl = (hl + d + n) %% n; v = G.press(v, m, hl, t); }
    at.push(+G.posAt(v, t).toFixed(3));
  }
  out.push({ hl, done: G.doneAt(v, 1000), at });
}
console.log(JSON.stringify(out));""" % json.dumps(WALK))


def check_walk(got):
    for (n, carousel, d), w in zip(WALK, got):
        assert w["hl"] == 10 * d % n                    # ten fast presses, none lost
        assert w["done"] and round(w["at"][-1]) % n == w["hl"]
        # never a jump: a press starts from where the last move had got to
        far = 1.0 if carousel else n - 1.0
        assert max(abs(b - a) for a, b in zip(w["at"], w["at"][1:])) < 0.45 * max(1.0, far)
        if carousel:                                    # always the way the flipper pointed
            assert all((b - a) * d >= 0 for a, b in zip(w["at"], w["at"][1:]))
            assert w["at"][-1] == 10 * d


@node
def test_ten_fast_presses_on_the_page():
    check_walk(walk_js())


@node
@linux
@pytest.mark.skipif(not shutil.which("gcc"), reason="needs gcc")
def test_the_machine_walks_the_same_way(tmp_path):
    cases = ",".join("{%d,%d,%d}" % w for w in WALK)
    (tmp_path / "walk.c").write_text("""
#include <stdio.h>
#include "motion.h"
int main(void) {
  int w[][3] = {%s}, i, t;
  printf("[");
  for (i = 0; i < (int)(sizeof w / sizeof *w); i++) {
    struct motion m; int n = w[i][0], d = w[i][2], hl = 0;
    motion_rest(&m, n, w[i][1], 0);
    printf("%%s{\\"at\\":[", i ? "," : "");
    for (t = 0; t < 1000; t += 10) {
      if (t %% 70 == 0 && t < 700) { hl = (hl + d + n) %% n; motion_press(&m, d, hl, t); }
      printf("%%s%%.3f", t ? "," : "", motion_pos(&m, t));
    }
    printf("],\\"hl\\":%%d,\\"done\\":%%s}", hl, motion_done(&m, 1000) ? "true" : "false");
  }
  printf("]");
  return motion_pulse(-1) != 1 || motion_pulse(PULSE_MS) != 1 || motion_pulse(PULSE_MS / 2) < 1.1f;
}""" % cases)
    subprocess.run(["gcc", "-I", str(SEL), "-o", str(tmp_path / "walk"), str(tmp_path / "walk.c"),
                    str(SEL / "motion.c"), "-lm"], check=True)
    out = subprocess.run([str(tmp_path / "walk")], capture_output=True, text=True, check=True)
    got = json.loads(out.stdout)
    check_walk(got)
    for a, b in zip(got, walk_js()):
        assert all(abs(x - y) < 0.002 for x, y in zip(a["at"], b["at"]))


@node
def test_a_click_far_down_the_list_does_not_scroll_past_everything():
    far, near = run_js("""const m = { menu: [1360, 768, 12, 1] };
console.log(JSON.stringify([G.press(G.rest(0), m, 6, 0), G.press(G.rest(0), m, 11, 0)]))""")
    assert far is None and near["to"] == -1


# ------------------------------------------------------------ the pieces, from the real program
def _menu(tmp_path, n):
    """A menu of *n* games with a picture each: the second a clip, the third filling its tile."""
    from PIL import Image
    lines = []
    for i in range(n):
        name = "art%d%s.png" % (i, "-full" if i == 2 else "")
        Image.new("RGB", (375, 446) if i == 2 else (330, 180), (40 * i % 256, 90, 200 - 20 * i)).save(tmp_path / name)
        if i == 1:
            a, b = (Image.new("RGB", (330, 180), c) for c in ((200, 0, 0), (0, 200, 0)))
            a.save(tmp_path / "anim1.gif", save_all=True, append_images=[b], duration=100)
        lines.append("image=/dev/sda%d|GAME %d|1.%d|%s|%s||" % (i + 3, i + 1, i, name, "anim1.gif" if i == 1 else ""))
    conf = tmp_path / "images.conf"
    conf.write_text("\n".join(lines + ["default=0", ""]))
    return conf


@node
@linux
@pytest.mark.skipif(not os.path.exists(FONT) or not shutil.which("make") or not shutil.which("gcc"),
                    reason="needs gcc and a font")
@pytest.mark.parametrize("n", [3, 7])
def test_the_pieces_make_the_menu_the_program_draws(tmp_path, n):
    """Standing still, the page's list of pieces is the menu the program draws itself."""
    from PIL import Image, ImageChops

    from pinball_decryptor.webui import multiboot_panel as mbp
    conf = _menu(tmp_path, n)
    built = subprocess.run(["make", "-s", "-C", str(SEL), "PLATFORM=jjp", "BUILD=%s" % tmp_path,
                            str(tmp_path / "jjpselect")], capture_output=True, text=True)
    if built.returncode:
        pytest.skip("no JJP menu program here: " + built.stderr[-200:])
    ppm, pam, load = tmp_path / "m.ppm", tmp_path / "s.pam", tmp_path / "l.ppm"
    out = subprocess.run([str(tmp_path / "jjpselect"), "--conf", str(conf), "--media", str(tmp_path), "--font", FONT,
                          "--snapshot", str(ppm), "--highlight-card", "1", "--sheet-out", str(pam),
                          "--loading-out", str(load), "--input", "none"], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    sheet = mbp.read_sheet(str(pam))
    png, w, h = mbp._png_of(str(pam))
    W, H = sheet["menu"][:2]
    assert w == W and h > H and sheet["menu"][2:] == [n, int(n > 4)]
    assert set(sheet["clip"]) == {1} and [sheet["art"][i][8] for i in range(3)] == [0, 0, 1]
    pic, words = mt.loading_place(out.stdout + out.stderr)
    assert pic[2:] == [330, 180] and words > pic[1] + pic[3]

    m = {k: sheet[k] for k in ("menu", "tile", "words", "parts", "back")}
    m["look"] = [[look[i] for i in range(n)] for look in sheet["look"]]
    m["art"] = [sheet["art"].get(i) for i in range(n)]
    rest, end = run_js("""const m = %s;
console.log(JSON.stringify([G.row(m, 1), G.grow(m, 1, { pic: %s, words: %d }, 1, 1)]))"""
                       % (json.dumps(m), json.dumps(pic), words))
    want = Image.open(ppm).convert("RGB")
    with Image.open(png) as img:
        pieces = img.convert("RGBA")
    got = pieces.crop((0, 0, W, H))
    top, x0 = sheet["tile"][2], {c["card"]: c["x"] for c in rest["clips"]}
    cx, cy, cw, ch = sheet["clip"][1]
    got.paste((200, 0, 0, 255), (x0[1] + cx, top + cy, x0[1] + cx + cw, top + cy + ch))
    for d in rest["list"]:
        part = pieces.crop((d["sx"], d["sy"], d["sx"] + d["sw"], d["sy"] + d["sh"]))
        if d["a"] < 1:
            part.putalpha(part.getchannel("A").point(lambda v, a=d["a"]: int(v * a)))
        over = Image.new("RGBA", (W, H))
        over.paste(part, (d["x"], d["y"]))
        got = Image.alpha_composite(got, over)
    a, b = sheet["words"]
    row = (0, top, W, a)
    diff = ImageChops.difference(got.convert("RGB").crop(row), want.crop(row)).convert("L")
    bad = sum(diff.histogram()[24:])
    assert bad < W * (a - top) * 0.002, "%d pixels differ" % bad
    # and the grown card ends where the loading screen has its picture
    at = [d for d in end if d["from"] == "sheet" and d["sw"] == 330][-1]
    assert [at["x"], at["y"], at["w"], at["h"]] == pic and end[0]["x"] < 0


# ------------------------------------------------------------ asking for the pieces, and for less
def test_an_older_menu_program_is_asked_for_what_it_knows():
    line = mt.snapshot_commands("sel", "c", "m", "p", 0, 0, cwd="/", over="o.pam", sheet="s.pam")[0][1][-1]
    first, second, last = re.split(r"; el(?:if|se) ", line)
    assert "--sheet-out" in first.split("then", 1)[1] and "--over-out" in first.split("then", 1)[1]
    assert "--over-out" in second.split("then", 1)[1] and "--sheet-out" not in second.split("then", 1)[1]
    assert "--over-out" not in last and "--sheet-out" not in last
    plain = mt.snapshot_commands("sel", "c", "m", "p", 0, 0, cwd="/")[0][1][-1]
    assert "grep -q -e --" not in plain and "-out" not in plain


def test_only_this_forms_pieces_are_kept(tmp_path):
    for name in ("sheet_aa.pam", "sheet_bb.pam", "mine.pam"):
        (tmp_path / name).write_text("")
    assert [os.path.basename(p) for p in mt.stale_frames(str(tmp_path), "aa")] == ["sheet_bb.pam"]


def test_where_the_loading_screen_has_its_picture():
    said = "[select] loading: /x/l.ppm 1360x768, card 2 boots image 1 (A (B)), picture 511,200,338,190 words 400\n"
    assert mt.loading_place(said) == ([511, 200, 338, 190], 400)
    assert mt.loading_place(said.replace("511,200,338,190", "0,0,0,0")) == (None, 400)
    assert mt.loading_place("loading: l.ppm 1360x768, card 2 boots image 1 (A)") is None
    assert mt.rolled_image(said) == 1


def _sheet(path, n):
    """The smallest picture read_sheet takes."""
    with open(path, "wb") as fh:
        head = ["P7", "# menu 68 38 %d %d" % (n, n > 4), "# tile 10 20 4 12 2 14 1 9", "# words 30 36", "# ground 0b0e13",
                "# ring 0 38 10 20 0 0"]
        head += ["# look%d %d 0 0" % (on, i) for i in range(n) for on in (0, 1)]
        fh.write(("\n".join(head) + "\nWIDTH 68\nHEIGHT 40\nDEPTH 4\nMAXVAL 255\nTUPLTYPE RGB_ALPHA\nENDHDR\n").encode())
        fh.write(b"\0" * (68 * 40 * 4))


def test_the_page_gets_the_pieces_and_loses_them_with_the_form(tmp_path, snaps, monkeypatch):  # noqa: F811
    from pinball_decryptor.webui import multiboot_panel as mbp
    asked = []
    plain = mbp._GLOBALS["snapshot_commands"]

    def commands(*a, sheet=None, **k):
        asked.append(sheet)
        if sheet:
            _sheet(sheet, 6)
        return plain(*a, **k)
    monkeypatch.setitem(mbp._GLOBALS, "snapshot_commands", commands)
    with web_app(tmp_path, mfr="stern") as w:
        panel = _card(w, tmp_path, 6)
        assert w.state("multiboot")["preview"]["move"] is None          # no pieces: it changes in one step
        assert w.run(panel._draw_ahead)
        _settle(w, panel, lambda: len(panel._pv_cache) == 6)
        end = time.time() + 20
        while time.time() < end:
            pv = w.state("multiboot")["preview"]
            if pv["move"] and len(pv["near_hl"]) == 5:
                break
            w.drain()
            time.sleep(0.01)
        pv = w.state("multiboot")["preview"]
        assert pv["move"]["menu"] == [68, 38, 6, 1] and os.path.isfile(pv["move"]["src"])
        assert len(pv["move"]["look"][1]) == 6 and pv["frame"]["hl"] == 0
        assert pv["near_hl"] == [1, 5, 2, 4, 3]
        assert [bool(a) for a in asked] == [True, False, False, False, False]      # once a form
        w.run(lambda: setattr(panel, "_pv_fp", "another"))
        w.run(lambda: panel._dirty("preview"))
        w.drain()
        assert w.state("multiboot")["preview"]["move"] is None


def test_start_says_where_the_card_grows_to(tmp_path, snaps, monkeypatch):  # noqa: F811
    from PIL import Image
    with web_app(tmp_path, mfr="stern") as w:
        panel = _card(w, tmp_path, 3)
        pv = mt.preview_dir_for(w.run(panel.form).out)
        path = mt.loading_path(pv, panel._pv_fp, 0)
        Image.new("RGB", (68, 38)).save(path, "PPM")
        panel._pv_places[panel._pv_fp, 0] = ([5, 6, 7, 8], 20)
        w.run(lambda: panel._blackout(path))
        w.drain()
        black = w.state("multiboot")["preview"]["black"]
        assert black["pic"] == [5, 6, 7, 8] and black["words"] == 20 and black["hl"] == 0
        assert not black["rolling"] and not black["group"] and os.path.isfile(black["src"])
