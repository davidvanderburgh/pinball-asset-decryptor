"""PAD-2711: blocks of the user's own ("My blocks"): a named stack with inputs, used in any mode of the project, and one
change to it changes every place it is used. The page itself is driven by scripts/shot_pad2711.py, the emulator by
scripts/rig_pad2711.py."""
import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import block_watch as BW
from pinball_decryptor.core import my_blocks as MY
from pinball_decryptor.plugins.jjp import block_modes as JB
from pinball_decryptor.plugins.pb import custom_modes as PM
from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import mode_script as MS
from pinball_decryptor.webui.modes_bot_pages import PORTS_OF, modes_of
from pinball_decryptor.webui.modes_myblocks import MyBlocksMixin
from tests.test_pad1384_jjp_code_modes import _names

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs")


def N(v):
    return {"k": "num", "v": v}


IN1 = {"k": "input", "n": 1}
PAY = {"id": "pay_3f2a", "name": "Pay", "help": "Scores.", "inputs": [{"n": 1, "name": "points", "kind": "num", "value": N(1000)}],
       "do": [{"op": "score", "points": IN1}, {"op": "change", "var": "paid", "by": N(1)}],
       "vars": [{"name": "paid", "reset": "mode"}], "timers": [], "shows": [], "menus": []}


def call(block="pay_3f2a", **kw):
    return dict({"op": "my", "block": block}, **kw)


def mode(name, *do, blocks=(PAY,), **kw):
    return dict({"name": name, "seconds": 30, "scripts": [
        {"hat": {"kind": "shot", "shot": "Left ramp"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "any_shot"}, "do": list(do)}], "my_blocks": copy.deepcopy(list(blocks))}, **kw)


def by_hand(points, name="M"):
    """What a call of Pay is: an If that is always true with the stack in it."""
    return mode(name, {"op": "if", "cond": MY._TRUE, "then": [{"op": "score", "points": N(points)}, {"op": "change", "var": "paid", "by": N(1)}],
                       "else": None}, blocks=(), vars=[{"name": "paid", "reset": "mode"}])


# ============================================================================ a call becomes its stack
def test_a_call_becomes_its_stack_with_its_own_values():
    prog = mode("M", call(in1=N(750000)), {"op": "end_mode"}, call())
    was = copy.deepcopy(prog)
    out = MY.expand(prog)
    assert prog == was and MY.KEY not in out
    a, end, b = out["scripts"][1]["do"]
    assert a["then"][0] == {"op": "score", "points": N(750000)} and a["_my"] == "pay_3f2a"
    assert end == {"op": "end_mode"}                          # what follows keeps its place
    assert b["then"][0]["points"] == N(1000)                  # nothing given: the usual value
    assert out["vars"] == [{"name": "paid", "reset": "mode"}]
    assert MY.expand(out) is out                              # and there is nothing more to do


def test_a_variable_the_mode_has_is_the_modes_own():
    prog = mode("M", call(), vars=[{"name": "PAID", "reset": "ball", "init": 4}])
    assert MY.expand(prog)["vars"] == [{"name": "PAID", "reset": "ball", "init": 4}]


def test_shot_and_sound_inputs_and_a_block_in_a_block():
    inner = dict(PAY, id="light_aaaa", name="Light", vars=[], do=[{"op": "light", "shot": "@in2"}, {"op": "callout", "role": "@in3"}],
                 inputs=[{"n": 2, "name": "where", "kind": "shot", "value": "Left ramp"}, {"n": 3, "name": "say", "kind": "sound", "value": "12"}])
    outer = dict(PAY, do=[{"op": "if", "cond": {"k": "cmp", "op": ">", "a": IN1, "b": N(5)},
                           "then": [call("light_aaaa", in2="Right ramp")], "else": None}])
    prog = mode("M", call(in1=N(9)), blocks=(outer, inner))
    top = MY.expand(prog)["scripts"][1]["do"][0]["then"][0]
    assert top["cond"]["a"] == N(9)
    light, say = top["then"][0]["then"]
    assert light["shot"] == "Right ramp"
    assert say == {"op": "callout", "id": 12}                 # a callout that has a number and no role
    assert MY.used_ids(prog) == ["pay_3f2a", "light_aaaa"]


def test_what_cannot_be_made_is_said_of_the_call():
    loop = dict(PAY, id="loop_1111", name="Loop", do=[{"op": "score", "points": N(1)}, call("loop_1111")])
    shot = dict(PAY, id="shot_2222", name="Aim", do=[{"op": "light", "shot": "@in1"}], inputs=[{"n": 1, "name": "where", "kind": "shot", "value": ""}])
    wrong = []
    MY.expand(mode("M", call("loop_1111"), {"op": "end_mode"}, call("shot_2222"), call("gone_3333"), blocks=(loop, shot)), wrong)
    assert [p for p, _t in wrong] == [["scripts", 1, "do", i] for i in (0, 2, 3)]
    said = " ".join(t for _p, t in wrong)
    assert "Loop uses itself" in said and "Aim has no shot picked for where" in said and "not in this project any more" in said


def test_blocks_that_grow_without_end_are_stopped():
    blocks = [dict(PAY, id="b_%d" % i, name="B%d" % i, inputs=[], vars=[], do=[call("b_%d" % (i + 1))] * 10) for i in range(8)]
    blocks.append(dict(PAY, id="b_8", name="B8", inputs=[], vars=[], do=[{"op": "end_mode"}]))
    wrong = []
    MY.expand(mode("M", call("b_0"), blocks=blocks), wrong)
    assert len(wrong) == 1 and "too big" in wrong[0][1]


@pytest.mark.parametrize("bad", [None, 7, "x", [], {"id": "a"}, {"id": "A b", "name": "x", "do": []}, {"id": "a", "name": " ", "do": []}])
def test_a_damaged_definition_is_left_out(bad):
    assert MY.clean([bad, PAY]) == [PAY]
    prog = mode("M", call())
    prog[MY.KEY] = bad
    MY.expand(prog)                                           # and nothing raises
    MY.embed(prog)


# ============================================================================ every maker's build
def _tool(name, *path):
    p = os.path.join(ROOT, "tools", *path)
    sys.path.insert(0, os.path.dirname(p))
    spec = importlib.util.spec_from_file_location(name, p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_stern_builds_what_the_stack_builds_by_hand():
    own = BM.normalize(mode("M", call(in1=N(5000))))
    assert BM.to_c(own, "m") == BM.to_c(by_hand(5000), "m")
    assert BM.to_c(own, "m", probes=True) == BM.to_c(by_hand(5000), "m", probes=True)
    assert BM.problems(own) == BM.problems(by_hand(5000))


def test_jersey_jack_builds_what_the_stack_builds_by_hand():
    assert JB.to_cpp(mode("M", call(in1=N(5000))), "M", "m") == JB.to_cpp(by_hand(5000), "M", "m")
    assert JB.problems(mode("M", call(in1=N(5000))), _names()) == JB.problems(by_hand(5000), _names())


@pytest.mark.parametrize("label", ["queen-2.1G", "alien-4.1.2"])
def test_pinball_brothers_builds_what_the_stack_builds_by_hand(label):
    B, port = _tool("pbblocks_t2711", "pb_modes", "pbblocks.py"), PM.load_port(label)
    assert B.cfg_lines(mode("M", call(in1=N(5000))), port, []) == B.cfg_lines(by_hand(5000), port, [])


@pytest.mark.parametrize("label", ["rick_and_morty-2022.09.02", "scooby_doo-2025.12.01.09",
                                   "legends_of_tera-2025.10.08", "jetsons-V004"])
def test_spooky_builds_what_the_stack_builds_by_hand(label):
    S = _tool("mkspkmodes_t2711", "spooky_emu", "modes", "mkspkmodes.py")
    port, norm = S.load_port(label), S.spk().jb().normalize
    assert S.spk().blk_text(norm(mode("M", call(in1=N(5000)))), port) == S.spk().blk_text(norm(by_hand(5000)), port)


def test_a_problem_inside_a_block_is_said_of_its_call():
    bad = dict(PAY, do=[{"op": "score", "points": N(5)}, {"op": "change", "var": "", "by": N(1)}], vars=[])
    marks = []
    texts = BM.problems(mode("M", {"op": "end_mode"}, call(), blocks=(bad,)), marks=marks)
    mine = [t for t in texts if "(in your block Pay)" in t]
    assert mine
    assert [m["paths"] for m in marks if m["text"] in mine] == [[["scripts", 1, "do", 1]]] * len(mine)


def test_the_call_is_the_row_that_lights_while_it_runs():
    ids = [p for p, _b in BW.block_ids(mode("M", {"op": "end_mode"}, call(), {"op": "end_mode"}))]
    assert ids == ["scripts/0/hat", "scripts/0/do/0", "scripts/1/hat", "scripts/1/do/0",
                   "scripts/1/do/1", "scripts/1/do/1", "scripts/1/do/1", "scripts/1/do/2"]


# ============================================================================ text, copies, packs
@pytest.mark.parametrize("kit", [None, JB])
def test_save_as_text_and_back(kit):
    norm = (kit or BM).normalize
    prog = norm(mode("M", call(in1=N(750000)), call()))
    text = MS.to_script(prog, kit=kit)
    assert "my(" in text and "750000" in text
    assert MS.from_script(text, kit=kit) == prog


@pytest.fixture
def projects(tmp_path):
    made = []
    for n in ("a", "b"):
        p = str(tmp_path / n)
        os.makedirs(p)
        with open(os.path.join(p, ".extract_source.json"), "w", encoding="utf-8") as f:
            json.dump({"input_path": "D:\\cards\\godzilla_pro-1_15_0_spike2.raw", "input_name": "godzilla_pro-1_15_0_spike2.raw",
                       "size": 1, "mtime": 1, "card_version": "1.15.0"}, f)
        made.append(p)
    return made


class Tab(MyBlocksMixin):
    """The Stern page's part that the hooks ask for."""

    def __init__(self, project):
        self.p, self.said, self.window = project, [], None

    def project(self):
        return self.p

    def _blocks_modes(self):
        return [(s, s.upper()) for s in sorted(os.listdir(MP.modes_dir(self.p))) if os.path.isfile(BM.blocks_path(self.p, s))] \
            if os.path.isdir(MP.modes_dir(self.p)) else []

    def toast(self, text, _kind="info"):
        self.said.append(text)

    def _refresh_list(self):
        pass

    def save(self, slug, program):
        BM.save(self.p, slug, self._mine_saved("stern", slug, program))

    def open(self, slug):
        return self._mine_open("stern", slug, BM.load(self.p, slug))


@pytest.fixture
def two(projects):
    """One project with ONE and TWO, both using Pay."""
    a, _b = projects
    tab = Tab(a)
    one = BM.new_blocks_mode(a, "ONE", program=mode("ONE", call(in1=N(250000)), blocks=()))[0]
    other = BM.new_blocks_mode(a, "TWO", program=mode("TWO", call(in1=N(750000)), blocks=()))[0]
    tab.save(one, mode("ONE", call(in1=N(250000))))
    prog, mine = tab.open(other)
    assert [d["id"] for d in mine["blocks"]] == ["pay_3f2a"] and mine["uses"] == {"pay_3f2a": ["ONE", "TWO"]}
    tab.save(other, prog)
    return tab, one, other


@pytest.mark.parametrize("how", ["copy", "pack"])
def test_a_mode_takes_its_blocks_to_another_project(two, projects, how, tmp_path):
    tab, one, _other = two
    a, b = projects
    if how == "copy":
        MP.copy_modes(a, b, slugs=[one])
    else:
        z = str(tmp_path / "m.zip")
        MP.export_modes(a, z, slugs=[one])
        MP.import_modes(z, b)
    there = Tab(b)
    prog, mine = there.open(one)
    assert mine["blocks"] == MY.load(MP.modes_dir(a)) == MY.load(MP.modes_dir(b))
    assert BM.to_c(prog, one) == BM.to_c(BM.load(a, one), one)
    assert "score" in BM.to_c(prog, one) and "250000" in BM.to_c(prog, one)


def test_the_list_file_is_no_mode_and_travels_with_none(two, projects, tmp_path):
    import zipfile
    tab, one, other = two
    a, _b = projects
    assert os.path.isfile(os.path.join(MP.modes_dir(a), MY.LIBRARY_NAME))
    assert MY.LIBRARY_NAME not in repr(MP.list_modes(a)) and [k for k, _n in tab._blocks_modes()] == [one, other]
    z = str(tmp_path / "m.zip")
    MP.export_modes(a, z)
    assert not [n for n in zipfile.ZipFile(z).namelist() if MY.LIBRARY_NAME in n]


# ============================================================================ one change, everywhere
def test_changing_the_block_changes_every_mode_that_uses_it(two):
    tab, one, other = two
    prog, _mine = tab.open(one)
    prog["my_blocks"][0]["do"].append({"op": "add_time", "seconds": N(5)})
    tab.save(one, prog)
    assert tab._mine_others == [other]                        # and a running game is given it (PAD-2704)
    there = BM.load(tab.p, other)
    assert there["my_blocks"] == BM.load(tab.p, one)["my_blocks"] == MY.load(MP.modes_dir(tab.p))
    assert there["scripts"][1]["do"] == [call(in1=N(750000))]  # its own value stays
    assert MY.expand(there)["scripts"][1]["do"][0]["then"][-1] == {"op": "add_time", "seconds": N(5)}
    tab.save(one, prog)
    assert tab._mine_others == []


def test_taking_an_input_out_takes_its_value_out_of_the_other_modes(two):
    tab, one, other = two
    prog, _mine = tab.open(one)
    d = prog["my_blocks"][0]
    d["inputs"] = [{"n": 2, "name": "more", "kind": "num", "value": N(7)}]
    d["do"][0]["points"] = {"k": "input", "n": 2}
    tab.save(one, prog)
    assert BM.load(tab.p, other)["scripts"][1]["do"] == [call()]
    assert MY.expand(BM.load(tab.p, other))["scripts"][1]["do"][0]["then"][0]["points"] == N(7)


def test_a_block_in_use_stays_and_an_unused_one_goes(two):
    tab, one, other = two
    assert tab.my_block_delete("stern", "pay_3f2a") is False
    assert "ONE" in tab.said[-1] and "TWO" in tab.said[-1]
    for slug in (one, other):
        prog = BM.load(tab.p, slug)
        prog["scripts"][1]["do"] = [{"op": "end_mode"}]
        tab.save(slug, prog)
        assert MY.KEY not in BM.load(tab.p, slug)
    assert MY.load(MP.modes_dir(tab.p))                       # no mode uses it, and it is still offered
    assert tab.my_block_delete("stern", "pay_3f2a") is True
    assert not os.path.exists(os.path.join(MP.modes_dir(tab.p), MY.LIBRARY_NAME))


def test_a_mode_that_comes_with_another_block_of_that_id_changes_nothing_here(two):
    tab, one, other = two
    changed = dict(PAY, do=[{"op": "score", "points": N(1)}])
    slug = BM.new_blocks_mode(tab.p, "THREE", program=mode("THREE", call(in1=N(3)), blocks=(changed,)))[0]
    was = BM.load(tab.p, one)
    prog, mine = tab.open(slug)
    assert [d["name"] for d in mine["blocks"]] == ["Pay", "Pay 2"]
    assert BM.load(tab.p, one) == was
    assert MY.expand(prog)["scripts"][1]["do"][0]["then"] == [{"op": "score", "points": N(1)}]
    assert tab.open(slug) == (prog, mine)                     # settled: opening it again changes nothing


def test_a_file_carries_blocks_to_another_project():
    inner = dict(PAY, id="in_1111", name="In", do=[{"op": "end_mode"}], inputs=[], vars=[])
    outer = dict(PAY, id="out_2222", name="Out", do=[call("in_1111")], vars=[])
    text = MY.export_text([PAY, inner, outer], ["out_2222"])
    library, names, error = MY.import_text([PAY], text)
    assert (names, error) == (["In", "Out"], "") and library == [PAY, inner, outer]
    assert MY.import_text(library, text)[0] == library        # again: nothing twice
    for bad in ("", "[]", '{"kind": "other"}', json.dumps({"kind": MY.FILE_KIND, "blocks": [7]})):
        assert MY.import_text([PAY], bad) == ([PAY], [], "That file has no blocks of your own in it.")


class Window:
    def __init__(self, path):
        self.path = path

    def ask_save(self, *_a, **_k):
        return self.path

    ask_open = ask_save


def test_the_pages_file_buttons(two, projects, tmp_path):
    tab, _one, _other = two
    tab.window = Window(str(tmp_path / "Pay.myblocks.json"))
    assert tab.my_blocks_save_file("stern", ["pay_3f2a"]) == tab.window.path
    os.makedirs(MP.modes_dir(projects[1]))
    there = Tab(projects[1])
    there.window = tab.window
    assert there.my_blocks_load_file("stern") == 1 and there.said == ["Loaded Pay"]
    assert MY.load(MP.modes_dir(projects[1])) == MY.load(MP.modes_dir(projects[0]))


ENV = {"jjp": "PAD_JJP_MODES_DIR", "spk": "PAD_SPOOKY_MODES_DIR", "pb": "PAD_PB_MODES_DIR", "bof": "PAD_BOF_MODES_DIR",
       "apm": "PAD_AP_MODES_DIR", "dpm": "PAD_DP_MODES_DIR"}


def test_every_maker_with_blocks_is_here():
    assert set(ENV) == set(PORTS_OF)


@pytest.mark.parametrize("page", sorted(ENV))
def test_every_makers_page_and_check(page, tmp_path, monkeypatch):
    """One block in two modes of a title: the check says what it says of the stack put there by hand, a change to the
    block reaches the other mode, and a used block stays."""
    monkeypatch.setenv(ENV[page], str(tmp_path))
    mod = modes_of(page)
    label = next(t["label"] for t in mod.titles() if mod.load_port(t["label"]))

    class Page(MyBlocksMixin):
        def __init__(self):
            self.said = []
            setattr(self, "_%s_label" % page, label)

        def toast(self, text, _kind="info"):
            self.said.append(text)
    tab = Page()
    mod.title_dir(label)
    for fn, _n in tab._mine_home(page).modes:                   # an example of the maker's own
        mod.delete_mode(label, fn)
    files = [mod.new_mode(label, n, how="blocks") for n in ("ONE", "TWO")]
    start = mod.read_blocks(label, files[0])["scripts"]

    def program(block):
        return {"name": "M", "scripts": start + [{"hat": {"kind": "any_shot"}, "do": [block]}]}
    for fn in files:
        mod.save_blocks(label, fn, dict(by_hand(5), scripts=start + by_hand(5)["scripts"][1:]))
    by_hand_says = mod.check(label)[1]
    for fn, v in zip(files, (5, 5)):
        mod.save_blocks(label, fn, tab._mine_saved(page, fn, dict(program(call(in1=N(v))), my_blocks=[PAY])))
    assert mod.check(label)[1] == by_hand_says
    prog, mine = tab._mine_open(page, files[0], mod.read_blocks(label, files[0]))
    assert mine["uses"] == {"pay_3f2a": ["ONE", "TWO"]} and mine["page"] == page
    prog["my_blocks"][0]["do"].append({"op": "end_mode"})
    mod.save_blocks(label, files[0], tab._mine_saved(page, files[0], prog))
    assert tab._mine_others == [files[1]]
    assert mod.read_blocks(label, files[1])["my_blocks"][0]["do"][-1] == {"op": "end_mode"}
    assert tab.my_block_delete(page, "pay_3f2a") is False and "used in ONE, TWO" in tab.said[-1]


def test_a_maker_whose_modes_are_forms_has_none_of_it():
    tab = Tab("")
    assert tab._mine_open("cgm", "x", {"a": 1}) == ({"a": 1}, None) and tab.my_block_delete("cgm", "x") is False


# ============================================================================ the page
_RUN = r"""
const M = await import("./tabs/modes_myblocks.js");
const N = (v) => ({ k: "num", v });
const prog = { scripts: [{ hat: {}, do: [{ op: "score", points: N(500) }, { op: "light", shot: "Left ramp" },
  { op: "if", cond: { k: "cmp", op: ">", a: { k: "hits", shot: "Left ramp" }, b: N(3) }, then: [{ op: "callout", id: 12 }], else: null }] }] };
const out = {};
const list = M.candidates(prog.scripts[0].do);
out.kinds = list.map((c) => [c.kind, c.places.length]);
const pick = (kind) => ({ ...list.find((c) => c.kind === kind), input: kind });
const def = M.makeBlock(prog, ["scripts", 0, "do"], 0, 3, { id: "p_0001", name: "P", help: "", picks: [pick("num"), pick("shot"), pick("sound")] });
out.def = JSON.parse(JSON.stringify(def)); out.stack = JSON.parse(JSON.stringify(prog.scripts[0].do));
out.next = [M.nextN([]), M.nextN(def.inputs), M.nextN([{ n: 9 }])];
out.free = [M.freeBlockName("Pay", ["pay", "Pay 2"]), M.freeBlockName("Pay", [])];
out.filled = M.fill(def.do, { 1: N(7), 2: "Orbit", 3: "15" });
const other = { scripts: [{ hat: {}, do: [M.callOf(def)] }], vars: [{ name: "Paid" }] };
M.bring(other, { blocks: [{ ...def, vars: [{ name: "paid" }, { name: "more" }] }] });
out.brought = [other.my_blocks.length, other.vars.map((v) => v.name)];
out.out = M.outOf(prog, ["my_blocks", 0, "do", 1], ["scripts", 0, "do"], def.do[1]);
M.dropInput(prog, "p_0001", 2);
out.dropped = [def.inputs.map((i) => i.n), prog.scripts[0].do[0], def.do[1]];
out.sound = M.soundOps(def, 3, [def]);
console.log(JSON.stringify(out));
"""


def test_the_pages_own_functions(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not here")
    from tests.test_pad612_mode_views import _stage
    _stage(tmp_path, ("modes_myblocks.js", "modes_views.js"))
    (tmp_path / "core" / "ui.js").write_text("".join("export const %s = () => null;\n" % n for n in (
        "html", "render", "useState", "Button", "Field", "Select", "Check", "Note", "Modal")), encoding="utf-8")
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp_path / "run.js").write_text(_RUN, encoding="utf-8")
    r = subprocess.run([node, "run.js"], cwd=str(tmp_path), capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    got = json.loads(r.stdout)
    assert got["kinds"] == [["num", 1], ["shot", 2], ["num", 1], ["sound", 1]]
    assert got["stack"] == [{"op": "my", "block": "p_0001", "in1": N(500), "in2": "Left ramp", "in3": "12"}]
    assert got["def"]["do"][0]["points"] == IN1 and got["def"]["do"][2]["then"] == [{"op": "callout", "role": "@in3"}]
    assert got["next"] == [1, 4, 1] and got["free"] == ["Pay 3", "Pay"]
    assert got["filled"][1]["shot"] == "Orbit" and got["filled"][2]["then"] == [{"op": "callout", "id": 15}]
    assert got["brought"] == [1, ["Paid", "more"]]
    assert got["out"] == {"op": "light", "shot": "Left ramp"}
    assert got["dropped"] == [[1, 3], {"op": "my", "block": "p_0001", "in1": N(500), "in3": "12"}, {"op": "light", "shot": "Left ramp"}]
    assert got["sound"] == ["callout"]
    # the page's stack and the app's agree: what the page made is what the builder reads
    prog = {"scripts": [{"hat": {"kind": "any_shot"}, "do": got["stack"]}], "my_blocks": [got["def"]]}
    assert MY.clean([got["def"]]) and MY.expand(prog)["scripts"][0]["do"][0]["then"][0]["points"] == N(500)
