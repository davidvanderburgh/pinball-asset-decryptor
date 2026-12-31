"""PAD-2322: a block dragged over the scripts is taken wherever it is let go, and lands on the line that is lit.

Only the 5 px line between two blocks took a drop, and it stayed lit after the pointer had left it. The drop area's own
handlers are run in Node on a made-up page; scripts/shot_pad2322.py drags in the real one.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

from tests.test_pad2195_palette_tips import _src
from tests.test_pad612_mode_views import _UI, _stage

_RUN = r"""
const ui = await import("./core/ui.js");
const B = await import("./tabs/modes_blocks.js");
const line = (gap, i, top) => ({ dataset: { bkGap: gap, i: String(i) }, getBoundingClientRect: () => ({ top, bottom: top + 5 }) });
const lines = [line("scripts/0/do", 0, 100), line("scripts/0/do/0/then", 0, 140), line("scripts/0/do", 1, 170), line("scripts/1/do", 0, 300)];
const zone = { contains: (x) => x === "in it", querySelector: (q) => (q === ".bk-scripts" ? { getBoundingClientRect: () => ({ top: 60 }) } : null),
  querySelectorAll: () => lines, getBoundingClientRect: () => ({ left: 0, right: 500, top: 0, bottom: 600 }) };
const out = { near: [90, 118, 125, 160, 400].map((y) => { const l = B.nearestLine(y, lines.map((x) => ({ ...x.getBoundingClientRect(), at: x.dataset.bkGap + "#" + x.dataset.i }))); return l.at; }) };
const c = { slug: "d", blocks: { program: { name: "D", scripts: [] }, choices: {} } };
const ed = B.useEd(B.useModeProgram(c), {});
let lit = "unset";
ed.setOver = (x) => { lit = x; };
const z = B.dropZone(ed);
let stopped = 0;
const e = { currentTarget: zone, clientX: 50, clientY: 118, dataTransfer: {}, preventDefault: () => { stopped++; }, stopPropagation: () => {} };
z.onDragOver(e); z.onDrop(e);
out.foreign = [stopped, lit];                                  // nothing of ours is dragged: a file, say
lit = { path: ["scripts", 0, "do"], i: 0 };
z.onDragLeave({ ...e, clientX: -4 });
out.idle = lit !== null;
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not here")
    tmp = tmp_path_factory.mktemp("drop")
    stubs = _stage(tmp, ("modes_blocks.js", "modes_myblocks.js", "modes_shownum.js", "modes_palette_help.js", "modes_views.js"))
    names = set().union(*stubs.values()) - {"useState", "useRef", "useEffect", "call", "html"}
    (tmp / "core" / "ui.js").write_text(_UI + "".join("export const %s = () => null;\n" % n for n in sorted(names)), encoding="utf-8")
    js = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pinball_decryptor", "webui", "static", "js")
    for name in ("colsort.js", "blockmotion.js", "motion.js", "undomark.js", "lightfx.js"):      # PAD-2349: the last two
        shutil.copy(os.path.join(js, "core", name), str(tmp / "core" / name))
    (tmp / "tabs" / "modes_dialogs.js").write_text("export const PlayButton = () => null;\n", encoding="utf-8")
    (tmp / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp / "run.js").write_text(_RUN, encoding="utf-8")
    r = subprocess.run([node, "run.js"], cwd=str(tmp), capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def test_the_nearest_line_takes_it(got):
    assert got["near"] == ["scripts/0/do#0", "scripts/0/do#0", "scripts/0/do/0/then#0", "scripts/0/do#1", "scripts/1/do#0"]


def test_a_file_dragged_over_is_left_alone(got):
    assert got["foreign"] == [0, "unset"]


def test_the_line_follows_the_pointer(got):
    """A dragleave and the next dragover come together: what is lit is compared with what is set by then, not with the
    last drawing, or the line went out while a drop still landed."""
    assert got["idle"] is True                                  # a leave that is not one of our drags touches nothing
    src = _src("modes_blocks.js")
    assert "ed.setOver((now) => (sameAim(to, now) ? now : to))" in src
    assert "e.currentTarget.contains(e.relatedTarget)" in src


def test_every_view_with_blocks_takes_drops_through_the_one_area():
    src = _src("modes_blocks.js")
    assert len(re.findall(r"onDrop[:=]", src)) == 1
    assert 'class="bk-ws" ...${dropZone(ed)}' in src
    assert 'class="bk-script" ...${fold ? {} : dropZone(ed)}' in src
    assert "...${dropZone(ed)}" in _src("modes_rules.js")
    assert "wsDrop" not in src + _src("modes_jjp.js")


def test_a_block_on_the_strip_starts_a_script_at_once():
    """It went to the end of the last script, then to a list of every When, which read as the drop not working. Now it
    lands, and Change on the When picks another; scripts/shot_pad2322.py --part strip does both in the page."""
    src = _src("modes_blocks.js")
    assert "if (scripts && y >= strip) return { hat: true };" in src
    assert src.count("openMenu({ x, y }") == 0                  # no list in the way of a drop
    assert 'h.kind === "mode_start") || hats[0]' in src
    assert 'hatMenu(ed, (hat) => ed.set(["scripts", si, "hat"], hat))' in src
    assert "hatMenu(ed, (hat) => ed.startScript(hat))" in src    # and its + button, with no block
