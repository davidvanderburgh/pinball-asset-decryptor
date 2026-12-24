"""PAD-2304: a note on the Blocks page can be hidden and looked at again (Ben: "Maybe the warning rolls up and is hidden
but can be expanded later for review"), and the one about nothing starting the mode is not said when another of the
project's blocks modes starts it.

The page's own helpers are run in Node (its UI imports stubbed), as test_pad2268_block_folds does. The page itself is
driven by scripts/shot_pad2304.py.
"""
import json
import os
import shutil
import subprocess

import pytest

from pinball_decryptor.plugins.stern import block_modes as BM
from tests.test_pad2195_palette_tips import _TABS, _src, _stub_imports
from tests.test_pad2223_row_marks import _project, _svc, preview_on, web_app  # noqa: F401

_RUN = r"""
import { readHidden, flipHidden, splitNotes } from "./tabs/modes_blocks.js";
const out = {};
out.read = [null, "", "junk", "{}", '[["p","m","t"], ["p","m"], "x", ["p","m",3]]'].map(readHidden);
let l = flipHidden([], "P", "m", "A", true);
l = flipHidden(l, "P", "m", "B", true);
l = flipHidden(l, "P", "m", "A", true);
out.twice = l;
out.back = flipHidden(l, "P", "m", "B", false);
const marks = [{ text: "A", kind: "note", paths: [["scripts", 0, "do", 0]] }, { text: "A", kind: "problem", paths: [["scripts", 1, "hat"]] },
  { text: "C", kind: "note", paths: [["scripts", 0, "hat"]] }];
out.split = splitNotes(l, "P", "m", ["A", "C"], marks);
out.mode = splitNotes(l, "P", "other", ["A", "C"], marks).slice(0, 2);
out.project = splitNotes(l, "Q", "m", ["A", "C"], marks).slice(0, 2);
out.none = splitNotes([], "P", "m", undefined, undefined);
let many = [], long = [];
for (let i = 0; i < 250; i++) many = flipHidden(many, "P", "m", "n" + i, true);
for (let i = 0; i < 100; i++) long = flipHidden(long, "P", "m", i + "x".repeat(1000), true);
out.many = [many.length, many[0][2], many[many.length - 1][2]];
out.long = [JSON.stringify(long).length, long[long.length - 1][2].slice(0, 2)];
// the reopened case: NOTES[k] is the checker's own notes with k scripts above the one the note is about
const kept = flipHidden([], "P", "m", NOTES[0][0], true);
out.moved = NOTES.map((n) => splitNotes(kept, "P", "m", n, n.map((text) => ({ text, kind: "note", paths: [] }))));
out.movedBack = flipHidden(kept, "P", "m", NOTES[2][0], false);
console.log(JSON.stringify(out));
"""


def _rerun_notes(above):
    """The checker's notes on two scripts that change the variable they run on, with *above* more scripts over them."""
    def rerun(var):
        return {"hat": {"kind": "var_changed", "var": var, "test": "any"},
                "do": [{"op": "change", "var": var, "by": {"k": "num", "v": 1}}]}
    start = {"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [{"op": "start_mode"}]}
    more = {"hat": {"kind": "mode_start"}, "do": [{"op": "score", "points": {"k": "num", "v": 5}}]}
    return BM.notes({"name": "M", "seconds": 30, "vars": [{"name": "level", "start": 0}, {"name": "other", "start": 0}],
                     "scripts": [more] * above + [start, rerun("level"), rerun("other")]})


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not here")
    tmp = tmp_path_factory.mktemp("hidden")
    (tmp / "tabs").mkdir()
    (tmp / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    src = _src("modes_blocks.js")
    _stub_imports(src, tmp)
    (tmp / "tabs" / "modes_blocks.js").write_text(src, encoding="utf-8")
    shutil.copy(os.path.join(_TABS, "modes_palette_help.js"), str(tmp / "tabs" / "modes_palette_help.js"))
    (tmp / "run.js").write_text("const NOTES = %s;\n" % json.dumps([_rerun_notes(k) for k in range(3)]) + _RUN, encoding="utf-8")
    r = subprocess.run([node, "run.js"], cwd=str(tmp), capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def test_a_hidden_note_stays_hidden_when_its_script_gets_another_number(page):
    """Ben: "I have tried to hide this warning multiple times but it keeps expanding on its own after some time"."""
    said = [_rerun_notes(k) for k in range(3)]
    assert [n[0].split(" runs")[0] for n in said] == ["Script 2", "Script 3", "Script 4"]
    for notes, (shown, away, marks) in zip(said, page["moved"]):
        assert away == [notes[0]]                           # still said by its number now
        assert shown == [notes[1]] and [m["text"] for m in marks] == shown      # another variable's is a note of its own
    assert page["movedBack"] == []


def test_what_was_kept_is_read_whatever_it_holds(page):
    assert page["read"] == [[], [], [], [], [["p", "m", "t"]]]


def test_a_note_is_hidden_once_and_can_come_back(page):
    assert page["twice"] == [["P", "m", "B"], ["P", "m", "A"]]
    assert page["back"] == [["P", "m", "A"]]


def test_a_hidden_note_takes_its_row_icon_along_but_a_problem_always_shows(page):
    shown, away, marks = page["split"]
    assert (shown, away) == (["C"], ["A"])
    assert [(m["text"], m["kind"]) for m in marks] == [("A", "problem"), ("C", "note")]
    assert page["none"] == [[], [], []]


def test_only_that_mode_of_that_project_hides_it(page):
    assert page["mode"] == page["project"] == [["A", "C"], []]


def test_the_kept_list_stays_small_and_drops_the_oldest(page):
    assert page["many"] == [200, "n50", "n249"]
    assert page["long"][0] <= 48000 and page["long"][1] == "99"


def _start(slug=None):
    return {"op": "start_mode", **({"mode": slug} if slug else {})}


def _set(w, slug, *blocks):
    prog = BM.load(_svc(w).project(), slug)
    prog["scripts"] = [{"hat": {"kind": "mode_end"}, "do": list(blocks)}]
    BM.save(_svc(w).project(), slug, prog)


def test_the_note_goes_only_when_another_mode_starts_this_one(tmp_path, preview_on):  # noqa: F811
    with web_app(tmp_path, mfr="stern") as w:
        _project(w, tmp_path / "proj")
        _svc(w)._opener = lambda *_a: None
        for name in ("Two", "Three", "One"):                # One is the open mode
            assert w.call("modes.new_blocks_mode", name) == name.lower()
        svc, project = _svc(w), _svc(w).project()
        slugs = ["one", "two", "three"]
        _set(w, "one", {"op": "score", "points": {"k": "num", "v": 5}})

        def said():
            _p, notes = svc._blocks_check(BM.load(project, "one"))
            return BM.NOTHING_STARTS in notes

        for blocks in ([_start()], [_start("three")], [{"op": "end_mode", "mode": "one"}]):
            _set(w, "two", *blocks)
            assert BM.started_by(project, slugs, "one") == [] and said()
        cond = {"k": "cmp", "op": ">", "a": {"k": "num", "v": 2}, "b": {"k": "num", "v": 1}}
        _set(w, "two", {"op": "if", "cond": cond, "then": [], "else": [_start("one")]})
        assert BM.started_by(project, slugs, "one") == ["two"] and not said()
        path = os.path.join(project, "modes", "two", "blocks.json")
        assert os.path.isfile(path)
        with open(path, "w", encoding="utf-8") as f:
            f.write("not json")
        assert BM.started_by(project, slugs, "one") == [] and said()
        assert BM.started_by(project, ["one"], "one") == []
