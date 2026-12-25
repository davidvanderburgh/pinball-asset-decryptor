"""PAD-2268: the Blocks editor's palette groups, sections and scripts fold away.

The editor's own fold helpers are run in Node (its UI imports stubbed): a fold is kept by name for the palette and the
sections, and by an id that follows a script through moves, adds and removes, so the right scripts stay folded. The
page itself is driven by scripts/drive_pad2268.py.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

from tests.test_pad2195_palette_tips import _TABS, _src, _stub_imports

_RUN = r"""
import { readShut, flipShut, keepIds, newIds, countBlocks, readScriptFolds, putScriptFolds, foldRows, foldIds } from "./tabs/modes_blocks.js";
const out = {};
out.read = [null, "", "junk", "{}", '["When", 3, null]'].map(readShut);
out.shut = flipShut(["Mechanisms"], ["When", "Mechanisms"], false);
out.open = flipShut(["Mechanisms", "When", "Balls and flippers"], ["When", "Mechanisms"], true);
const s = (k) => ({ hat: { kind: k }, do: [] });
const prog = { scripts: [s("a"), s("b"), s("c")] };
const ids = newIds(prog);
const go = (fn) => { const d = { scripts: prog.scripts.slice() }; return keepIds(d, ids, fn).map((x) => ids.indexOf(x)); };
out.move = go((d) => { d.scripts.splice(0, 0, d.scripts.splice(2, 1)[0]); });
out.remove = go((d) => { d.scripts.splice(1, 1); });
out.add = go((d) => { d.scripts.push(s("d")); });
out.same = go((d) => { d.scripts[1].do.push({ op: "score" }); });
// PAD-2522: the Script view puts in a program of new objects
const fresh = (list) => (d) => { d.scripts = JSON.parse(JSON.stringify(list)); };
out.replaced = go(fresh([s("a"), { ...s("b"), do: [{ op: "score" }] }, s("c")]));
out.typedAbove = go(fresh([s("new"), ...prog.scripts]));
out.otherKind = go(fresh([s("a"), s("x"), s("c")]));
const rows = foldRows(prog, ids, [ids[0], ids[2], 999]);
out.rows = rows;
const again = newIds(prog);
out.back = foldIds(prog, again, rows).map((x) => again.indexOf(x));
out.gone = foldIds({ scripts: [s("z")] }, [1], rows);
let kept = putScriptFolds([], "p", "one", rows);
kept = putScriptFolds(kept, "q", "one", [[1, "b"]]);
out.kept = putScriptFolds(kept, "p", "one", [[0, "a"]]);
out.dropped = putScriptFolds(kept, "p", "one", []);
let many = [];
for (let i = 0; i < 500; i++) many = putScriptFolds(many, "p".repeat(200), "m" + i, rows);
out.many = [many.length < 500, JSON.stringify(many).length <= 48000, many[many.length - 1][1]];
out.readFolds = [null, "junk", "{}", '[["p","one",[[0,"a"]]],["p",3,[]],["p","x",[1]]]'].map(readScriptFolds);
out.unique = new Set([...ids, ...newIds(prog)]).size;
out.count = countBlocks([{ op: "score" }, { op: "if", then: [{ op: "if", then: [{ op: "log" }] }], else: [{ op: "log" }] }]);
out.none = countBlocks(undefined);
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def folds(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not here")
    tmp = tmp_path_factory.mktemp("folds")
    (tmp / "tabs").mkdir()
    (tmp / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    src = _src("modes_blocks.js")
    _stub_imports(src, tmp)
    (tmp / "tabs" / "modes_blocks.js").write_text(src, encoding="utf-8")
    shutil.copy(os.path.join(_TABS, "modes_palette_help.js"), str(tmp / "tabs" / "modes_palette_help.js"))
    (tmp / "run.js").write_text(_RUN, encoding="utf-8")
    r = subprocess.run([node, "run.js"], cwd=str(tmp), capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def test_what_was_kept_is_read_whatever_it_holds(folds):
    assert folds["read"] == [[], [], [], [], ["When"]]


def test_expand_all_leaves_the_folds_of_groups_this_game_lacks(folds):
    assert folds["shut"] == ["Mechanisms", "When"]
    assert folds["open"] == ["Balls and flippers"]


def test_a_fold_follows_its_script(folds):
    assert folds["move"] == [2, 0, 1]
    assert folds["remove"] == [0, 2]
    assert folds["add"] == [0, 1, 2, -1]                # a new script has an id of its own, so it opens
    assert folds["same"] == [0, 1, 2]
    assert folds["unique"] == 6


def test_a_fold_follows_its_script_through_a_whole_new_program(folds):
    assert folds["replaced"] == [0, 1, 2]
    assert folds["typedAbove"] == [-1, 0, 1, 2]
    assert folds["otherKind"] == [0, -1, 2]


def test_folded_scripts_are_kept_per_mode_of_a_project(folds):
    """PAD-2522: opening another mode and coming back unfolded every script."""
    assert folds["rows"] == [[0, "a"], [2, "c"]]
    assert folds["back"] == [0, 2]
    assert folds["gone"] == []
    assert folds["kept"] == [["q", "one", [[1, "b"]]], ["p", "one", [[0, "a"]]]]
    assert folds["dropped"] == [["q", "one", [[1, "b"]]]]
    assert folds["many"] == [True, True, "m499"]
    assert folds["readFolds"] == [[], [], [], [["p", "one", [[0, "a"]]]]]


def test_both_editors_keep_folds_by_project_and_forget_a_deleted_mode():
    assert 'useModeProgram(c, s.project || "")' in _src("modes.js")
    assert re.search(r'useModeProgram\(\{.*\}, NS \+ ":" \+ j\.label\)', _src("modes_jjp.js"))
    for name in ("modes.js", "modes_jjp.js"):
        assert re.search(r"if \(gone[^)]*\) keepFolds\(", _src(name)), name
    # every maker's delete says it went through (No in its question gives nothing)
    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pinball_decryptor", "webui")
    for name, ns in (("jjp", "jjp"), ("pb", "pb"), ("spooky", "spk"), ("bof", "bof")):
        with open(os.path.join(web, "modes_%s.py" % name), encoding="utf-8") as f:
            body = f.read().split("def %s_delete(self" % ns)[1].split("    @rpc")[0]
        assert "return True" in body, name


def test_the_folded_line_counts_the_blocks_inside_ifs(folds):
    assert folds["count"] == 5 and folds["none"] == 0


def test_every_blocks_editor_folds_and_the_other_views_do_not():
    for name in ("modes_blocks.js", "modes_jjp.js"):
        src = _src(name)
        assert "<${Workspace}" in src and "fold=${pg.folds}" in src, name
    for name in ("modes_playfield.js", "modes_rules.js"):
        assert not re.search(r"<\$\{Script\}[^>]*fold=", _src(name)), name
