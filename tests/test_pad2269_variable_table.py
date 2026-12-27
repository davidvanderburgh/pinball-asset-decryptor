"""PAD-2269: the variables of a blocks mode are one table with columns that drag, and an Also in column naming the
other modes with a variable of the same name."""
import json
import os
import pathlib
import shutil
import subprocess

import pytest

from pinball_decryptor.plugins.stern import block_modes as BM
from tests.test_webui_modes import _project, _svc, preview_on  # noqa: F401 - a fixture
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _write(project, slug, text):
    path = BM.blocks_path(str(project), slug)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def test_var_uses_lists_the_other_modes_and_skips_an_unreadable_one(tmp_path):
    for slug, name, shared in (("a", "level", True), ("b", "Level", False)):
        _write(tmp_path, slug, json.dumps({"name": slug.upper(), "vars": [{"name": name, "shared": shared}, {"name": ""}]}))
    _write(tmp_path, "c", "not json")
    modes = [("a", "a"), ("b", "b"), ("c", "c"), ("gone", "gone")]
    assert BM.var_uses(str(tmp_path), modes, "a") == [{"slug": "b", "title": "B", "name": "Level", "shared": False, "uses": 0}]
    assert [u["slug"] for u in BM.var_uses(str(tmp_path), modes)] == ["a", "b"]


def test_names_that_share_one_number_compare_equal():
    assert BM.var_ident("Maser won") == BM.var_ident("maser_won") == "maser_won"
    assert BM.shared_ident("Maser won") == "pad_shared_maser_won"


def test_the_page_gets_the_other_modes_variables(tmp_path, preview_on):  # noqa: F811
    with web_app(tmp_path, mfr="stern") as w:
        _project(w, tmp_path / "proj")
        _svc(w)._opener = lambda *_a: None
        for name, slug in (("First One", "first_one"), ("Second One", "second_one")):
            assert w.call("modes.new_blocks_mode", name) == slug
            prog = w.state("modes")["code"]["blocks"]["program"]
            prog["vars"] = [{"name": "level", "reset": "game", "shared": slug == "first_one"}]
            w.call("modes.blocks_save", slug, prog)
        uses = w.state("modes")["code"]["blocks"]["var_uses"]
        assert [(u["slug"], u["name"], u["shared"]) for u in uses] == [("first_one", "level", True)]


def test_the_table_drags_by_the_apps_own_grip_and_keeps_its_widths():
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js"), encoding="utf-8") as f:
        js = f.read()
    table = js[js.index("function VarTable("):js.index("// PAD-1404: its menus - a name")]
    assert "col-grip" in table and "localStorage.setItem(VAR_COLS" in table
    assert "ed.varUses = b.var_uses" in js


def test_a_title_sorts_the_view_and_rows_stay_put_while_edited():
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    mod = pathlib.Path(ROOT, "pinball_decryptor", "webui", "static", "js", "core", "colsort.js")
    out = subprocess.run([node, "--input-type=module", "-e", """
const { nextSort, sortedOrder, keepOrder } = await import("data:text/javascript," + encodeURIComponent(process.argv[1]));
const id = (x) => x, a = nextSort(null, "name"), b = nextSort(a, "name");
console.log(JSON.stringify([a, b, nextSort(b, "name"), nextSort(b, "reset"), nextSort(null, "shared", true),
  sortedOrder(["b10", "B2", "", "a"], id, false), sortedOrder(["b10", "B2", "", "a"], id, true), sortedOrder(["b", "a"], null),
  keepOrder([1, 0, 2], ["b", "a", "c"], ["b", "z", "c"]), keepOrder([1, 0], ["b", "a"], ["b", "a", "new"]),
  keepOrder([1, 0, 2], ["b", "a", "c"], ["a", "c"]), keepOrder([1, 0, 2], ["b", "a", "c"], ["b", "a"]),
  keepOrder([1, 0], ["b", "a"], ["b", "x", "a"])]));
""", mod.read_text(encoding="utf-8")], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == [
        {"key": "name", "desc": False}, {"key": "name", "desc": True}, None, {"key": "reset", "desc": False}, {"key": "shared", "desc": True},
        [3, 1, 0, 2], [0, 1, 3, 2], [0, 1],         # an empty one is last either way
        [1, 0, 2], [1, 0, 2],                       # typed over: stays; added: last
        [0, 1], [1, 0], None]                       # taken out: the others stay; put back by Undo: sort again
