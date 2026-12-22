"""PAD-2223: the Blocks tab's warnings, on the row each is about.  Each checker (Stern, JJP, Pinball Brothers,
Spooky) also says which rows a line is about, as paths into the program (["scripts", 0, "do", 2] for a block,
["scripts", 0, "hat"] for a When block). The page sends them as blocks.marks, and the editor shows an icon on
those rows with the warning as its tooltip.
"""
import importlib.util
import os
import sys

from pinball_decryptor.core import row_marks as RM
from pinball_decryptor.plugins.jjp import block_modes as JB
from pinball_decryptor.plugins.pb import custom_modes as PM
from pinball_decryptor.plugins.stern import block_modes as BM
from tests.test_webui_modes import _project, _svc, preview_on  # noqa: F401 - a fixture
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _lit(shot, color, pattern="blink"):
    return {"op": "light_shot", "shot": shot, "color": color, "pattern": pattern}


def _stern():
    return {"name": "X", "seconds": 30, "vars": [], "timers": [], "scripts": [
        {"hat": {"kind": "mode_start"}, "do": [
            _lit("A", "#ff0000"), _lit("W", "#ffffff"), _lit("W", "#000000"),
            {"op": "if", "cond": {"k": "true"},
             "then": [{"op": "change", "var": "nope", "by": {"k": "num", "v": 1}}]}]},
        {"hat": {"kind": "timer_done", "timer": "gone"}, "do": []}]}


def _paths(marks, start):
    return [m["paths"] for m in marks if m["text"].startswith(start)]


def test_row_marks_tags_each_line_once_and_merges_by_text():
    at, out = {}, ["a"]
    RM.mark(at, out, 0, ["scripts", 0, "hat"])
    out += ["b", "a"]
    RM.mark(at, out, 1, ["scripts", 0, "do", 0])
    RM.mark(at, out, 0, ["scripts", 9, "hat"])          # a line already tagged keeps its row
    assert RM.marks_of(out, at) == [{"text": "a", "paths": [["scripts", 0, "hat"], ["scripts", 0, "do", 0]]},
                                    {"text": "b", "paths": [["scripts", 0, "do", 0]]}]
    got = RM.merge([{"text": "a", "paths": [["x"]]}], [{"text": "a", "paths": [["y"], ["x"]]}, {"text": "c", "paths": [["z"]]}])
    assert got == [{"text": "a", "paths": [["x"], ["y"]]}]


def test_stern_notes_name_their_rows_and_the_white_insert_one_says_black_clears_it():
    prog = _stern()
    nm = BM.note_marks(prog, ["W"])
    assert [m["text"] for m in nm] == BM.notes(prog) + BM.white_shot_notes(prog, ["W"])
    assert _paths(nm, "No block starts the mode yet") == [[]]           # about the whole mode: no row
    assert _paths(nm, "No block starts a timer") == [[["scripts", 1, "hat"]]]
    white = [m for m in nm if m["text"].startswith("W is lit")]
    assert white[0]["paths"] == [["scripts", 0, "do", 1]]               # the white row, not the black one
    assert "set this light to black (off)" in white[0]["text"]


def test_stern_problems_name_their_rows_inside_an_if_too():
    marks = []
    out = BM.problems(_stern(), marks=marks)
    assert [m["text"] for m in marks] == out
    assert _paths(marks, "Script 1 has an If with no condition") == [[["scripts", 0, "do", 3]]]
    assert _paths(marks, "Script 1 sets a variable that is not there") == [[["scripts", 0, "do", 3, "then", 0]]]
    assert _paths(marks, "Script 2's When names a timer") == [[["scripts", 1, "hat"]]]
    assert BM.problems(_stern()) == out                                  # no marks asked: the same lines


def test_jjp_pb_and_spooky_problems_name_their_rows():
    jp = {"vars": [], "scripts": [{"hat": {"kind": "played"}, "do": [
        {"op": "if", "cond": {"k": "true"}, "then": [{"op": "change", "var": "nope", "by": {"k": "num", "v": 1}}]}]}]}
    marks = []
    out = JB.problems(jp, marks=marks)
    assert out == [m["text"] for m in marks]
    assert _paths(marks, "Script 1 (when the game starts a mode): no game mode") == [[["scripts", 0, "hat"]]]
    assert _paths(marks, "Script 1 (when the game starts a mode): Change a variable") == [[["scripts", 0, "do", 0, "then", 0]]]

    sys.path.insert(0, os.path.join(ROOT, "tools", "pb_modes"))
    try:
        import pbblocks as B
    finally:
        sys.path.pop(0)
    port = PM.load_port("queen-2.1G")
    pp = {"vars": [], "timers": [], "scripts": [{"hat": {"kind": "mode_start"}, "do": [
        {"op": "score", "points": {"k": "num", "v": 5}}, {"op": "flippers", "on": False}]}]}
    marks = []
    assert B.problems(pp, PM.blocks_names(port, ""), port, marks=marks) == [m["text"] for m in marks]
    assert marks and all(m["paths"] == [["scripts", 0, "do", 1]] for m in marks)

    spec = importlib.util.spec_from_file_location("pad_mkspkmodes_t2223",
                                                  os.path.join(ROOT, "tools", "spooky_emu", "modes", "mkspkmodes.py"))
    mk = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mk)
    sp = mk.load_port("scooby_doo-2025.12.01.09")
    sprog = {"vars": [], "timers": [], "scripts": [{"hat": {"kind": "mode_start"}, "do": [
        {"op": "score", "points": {"k": "num", "v": 5}}, {"op": "menu_open", "menu": "x"}]}]}
    marks = []
    assert mk.spk().problems(sprog, mk.blocks_names(sp, ""), sp, marks=marks) == [m["text"] for m in marks]
    assert len(marks) == 2 and all(m["paths"] == [["scripts", 0, "do", 1]] for m in marks)


def test_the_blocks_page_sends_the_marks(tmp_path, preview_on):  # noqa: F811
    with web_app(tmp_path, mfr="stern") as w:
        _project(w, tmp_path / "proj")
        _svc(w)._opener = lambda *_a: None
        assert w.call("modes.new_blocks_mode", "Ramp Frenzy") == "ramp_frenzy"
        prog = w.state("modes")["code"]["blocks"]["program"]
        prog["scripts"].append({"hat": {"kind": "timer_done", "timer": "gone"}, "do": []})
        w.call("modes.blocks_save", "ramp_frenzy", prog)
        b = w.state("modes")["code"]["blocks"]
        si = len(prog["scripts"]) - 1
        hat = [m for m in b["marks"] if ["scripts", si, "hat"] in m["paths"]]
        assert {m["kind"] for m in hat} == {"problem", "note"}
        assert all(m["text"] in b["problems"] + b["notes"] for m in b["marks"])


def test_the_editor_shows_an_icon_on_each_marked_row():
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js"), encoding="utf-8") as f:
        js = f.read()
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "modes_jjp.js"), encoding="utf-8") as f:
        jjp = f.read()
    assert js.count("<${RowWarn} list=${warn} />") == 4                 # an If, any other block, a When block, a folded script (PAD-2268)
    assert js.count(" data-bk-path=$") == 3 and "ed.marks = rowMarks(b.marks)" in js and "ed.marks = rowMarks(b.marks)" in jjp
    assert "Show the row" in js and "MarkNote" in jjp
    assert 'title=""' not in js[js.index("function RowWarn"):js.index("function Stmt(")]
