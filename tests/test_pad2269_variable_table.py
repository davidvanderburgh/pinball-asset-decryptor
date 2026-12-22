"""PAD-2269: the variables of a blocks mode are one table with columns that drag, and an Also in column naming the
other modes with a variable of the same name."""
import json
import os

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
    assert BM.var_uses(str(tmp_path), modes, "a") == [{"slug": "b", "title": "B", "name": "Level", "shared": False}]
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
