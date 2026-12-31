"""PAD-2306: a block, a script or a rule card is duplicated in one press, and a block dragged with Ctrl held is copied.

The editor's own edits are run in Node (its UI imports stubbed). The page itself is driven by scripts/shot_pad2306.py.
"""
import json
import re
import os
import shutil
import subprocess

import pytest

from tests.test_pad2195_palette_tips import _src
from tests.test_pad612_mode_views import _UI, _stage

_RUN = r"""
globalThis.document = { querySelector: () => null };           // showRow looks for the copy to flash it
const ui = await import("./core/ui.js");
const B = await import("./tabs/modes_blocks.js");
const iff = { op: "if", cond: { k: "cmp", op: "=", a: { k: "var", name: "drops" }, b: { k: "num", v: 1 } },
  then: [{ op: "light_shot", shot: "Left ramp", color: "#000000", pattern: "solid", rate: null }], else: null };
const c = { slug: "drops", blocks: { program: { name: "DROPS", scripts: [
  { hat: { kind: "mode_start" }, do: [iff, { op: "log", text: "last" }] },
  { hat: { kind: "ball_end" }, do: [] }] }, choices: { shots: ["Left ramp"] } } };
const pg = B.useModeProgram(c);
const ed = B.useEd(pg, c.blocks.choices);
const wait = () => new Promise((r) => setTimeout(r, 650));
const now = async () => { await wait(); return ui.saved.at(-1)[2].scripts; };
const out = { iff };
ed.duplicate(["scripts", 0, "do"], 0);
out.block = await now();
ed.set(["scripts", 0, "do", 1, "then", 0, "color"], "#ff0000");
out.changed = await now();
pg.undo(); pg.undo();
ed.duplicate(["scripts", 0, "do", 0, "then"], 0);
out.inner = await now();
pg.undo();
ed.duplicateScript(0);
out.script = await now();
pg.undo();
out.undone = await now();
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not here")
    tmp = tmp_path_factory.mktemp("dup")
    stubs = _stage(tmp, ("modes_blocks.js", "modes_myblocks.js", "modes_shownum.js", "modes_palette_help.js",
                         "modes_views.js"))        # PAD-2267: the blocks file reads its bit checks from it
    names = set().union(*stubs.values()) - {"useState", "useRef", "useEffect", "call", "html"}
    (tmp / "core" / "ui.js").write_text(_UI + "".join("export const %s = () => null;\n" % n for n in sorted(names)), encoding="utf-8")
    # the real column sorter: the blocks file imports it (PAD-2269) and it imports nothing
    js = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pinball_decryptor", "webui", "static", "js")
    for name in ("colsort.js", "blockmotion.js", "motion.js", "undomark.js", "lightfx.js"):      # PAD-2349: the last two
        shutil.copy(os.path.join(js, "core", name), str(tmp / "core" / name))
    (tmp / "tabs" / "modes_dialogs.js").write_text("export const PlayButton = () => null;\n", encoding="utf-8")
    (tmp / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp / "run.js").write_text(_RUN, encoding="utf-8")
    r = subprocess.run([node, "run.js"], cwd=str(tmp), capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def test_the_copy_goes_right_under_with_all_it_holds(got):
    do = got["block"][0]["do"]
    assert do == [got["iff"], got["iff"], {"op": "log", "text": "last"}]
    assert len(got["inner"][0]["do"]) == 2 and got["inner"][0]["do"][0]["then"] == got["iff"]["then"] * 2


def test_changing_the_copy_leaves_the_first_alone(got):
    first, second = got["changed"][0]["do"][:2]
    assert first == got["iff"] and second["then"][0]["color"] == "#ff0000"


def test_a_script_is_copied_with_its_blocks_and_undo_takes_it_back(got):
    assert [s["hat"]["kind"] for s in got["script"]] == ["mode_start", "mode_start", "ball_end"]
    assert got["script"][0] == got["script"][1]
    assert got["undone"][0]["do"][0] == got["iff"] and len(got["undone"]) == 2


def test_every_block_script_and_rule_card_has_the_button():
    src = _src("modes_blocks.js")
    assert src.count('title="Duplicate this block"') == 2       # an If, and every other block
    assert "ed.duplicateScript(si)" in src and "ed.duplicateScript(si)" in _src("modes_rules.js")
    assert len(re.findall(r"ed\.dropAt\([^;]*copyKey\(e\)\)", src)) == 1      # every drop goes through one place (PAD-2322)
