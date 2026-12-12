"""PAD-2041: a Jersey Jack, Pinball Brothers or Spooky blocks mode has Spike 2's views and rules sheet.

The Modes tab's Rule cards, Story, Playfield, Shot table, Timeline, Node graph and Script pages, and Rules sheet...,
on the three other makers: the Script goes to blocks and back over each maker's own catalogue, each maker answers
the views' calls, the views word the makers' own blocks, and the sheet is made from a title's mode folder.
"""
import json
import os
import re
import shutil

import pytest

from pinball_decryptor.plugins.jjp import custom_modes as CM
from pinball_decryptor.plugins.pb import custom_modes as PM
from pinball_decryptor.plugins.spooky import custom_modes as SM
from pinball_decryptor.plugins.stern import mode_script as MS
from pinball_decryptor.plugins.stern import rules_sheet as RS
from pinball_decryptor.webui import modes_maker_views as MV
from tests.test_pad614_mode_views import _node

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs")
NODE = shutil.which("node")
KITS = {"jjp": lambda: CM.BM, "pb": PM._bm, "spk": lambda: SM.mk().spk().jb()}


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def _prog(a="sw10", b="sw11", lamp="L1"):
    """Every kind of thing a maker's mode says: its own lamp, hat, value and condition blocks."""
    return {"format": 1, "vars": [{"name": "bonus", "reset": "mode"}, {"name": "jackpots", "reset": "kept"}],
            "scripts": [
                {"hat": {"kind": "mode_start"}, "do": [
                    {"op": "set", "var": "bonus", "value": {"k": "num", "v": 0}},
                    {"op": "jjp_lamp", "lamp": lamp, "color": "#00ff40", "blink": 0}]},
                {"hat": {"kind": "any_shot"}, "do": [
                    {"op": "change", "var": "bonus", "by": {"k": "num", "v": 250000}},
                    {"op": "score", "points": {"k": "var", "name": "bonus"}}]},
                {"hat": {"kind": "shot", "shot": a, "when": "running"}, "do": [
                    {"op": "add_time", "seconds": {"k": "num", "v": 10}},
                    {"op": "score", "points": {"k": "num", "v": 1000000}}]},
                {"hat": {"kind": "shot", "shot": b, "when": "running"}, "do": [
                    {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": {"k": "hits", "shot": b},
                                          "b": {"k": "num", "v": 3}},
                     "then": [{"op": "change", "var": "jackpots", "by": {"k": "num", "v": 1}},
                              {"op": "score", "points": {"k": "num", "v": 5000000}},
                              {"op": "end_mode"}], "else": []}]},
                {"hat": {"kind": "seconds_left", "seconds": 5}, "do": [{"op": "log", "text": "5 seconds left"}]},
                {"hat": {"kind": "mode_end"}, "do": [{"op": "log", "text": "over"}]},
            ]}


# ------------------------------------------------------------ the Script, over each maker's blocks
@pytest.mark.parametrize("ns", sorted(KITS))
def test_the_script_goes_to_blocks_and_back_on_every_maker(ns):
    bm = KITS[ns]()
    text = MV.script_text(bm, _prog())["text"]
    assert 'jjp_lamp(lamp="L1", color="#00ff40", blink=0)' in text and "with on.any_shot():" in text
    assert MV.read_script(bm, text) == {"program": bm.normalize(_prog())}
    bad = MV.read_script(bm, "with on.nothing():\n    pass\n")
    assert bad["error"] and bad["line"] == 1
    assert MV.read_script(bm, "x = [" * 400)["error"]          # too deep to read: an error, not a crash


def test_a_makers_own_blocks_go_through_the_script():
    played = {"format": 1, "scripts": [
        {"hat": {"kind": "played", "mode": "Spin"}, "do": [
            {"op": "jjp_title", "value": None},
            {"op": "score_weapon", "points": {"k": "weapon_mult"}}]},
        {"hat": {"kind": "mode_start"}, "do": [
            {"op": "if", "cond": {"k": "played", "mode": "Spin"}, "then": [{"op": "end_mode"}], "else": []}]}]}
    bm = CM.BM
    prog = bm.normalize(played)
    assert bm.normalize(MS.from_script(MS.to_script(prog, defaults=bm.normalize({}), kit=bm), kit=bm)) == prog
    with pytest.raises(MS.ScriptError):                 # Stern's script does not know a JJP hat
        MS.from_script("with on.played(mode=\"Spin\"):\n    end_mode()\n")


# ------------------------------------------------------------ each maker answers the views' calls
@pytest.mark.parametrize("ns, module, mixin", [("jjp", "modes_jjp", "JjpModesMixin"), ("pb", "modes_pb", "PbModesMixin"),
                                               ("spk", "modes_spooky", "SpookyModesMixin")])
def test_every_maker_answers_the_views(ns, module, mixin):
    import importlib
    cls = getattr(importlib.import_module("pinball_decryptor.webui." + module), mixin)
    for name in ("blocks_script", "blocks_read_script", "blocks_playfield", "sheet_source"):
        assert hasattr(cls, "%s_%s" % (ns, name)) or hasattr(cls, "_%s_%s" % (ns, name)), name
    tab = cls.__new__(cls)
    got = getattr(tab, "%s_blocks_read_script" % ns)(getattr(tab, "%s_blocks_script" % ns)(_prog())["text"])
    assert got["program"] == KITS[ns]().normalize(_prog())
    src = _read("pinball_decryptor", "webui", module + ".py")
    assert 'choices["playfield_rpc"] = "modes.%s_blocks_playfield"' % ns in src


@pytest.mark.parametrize("ns, module, mixin", [("jjp", "modes_jjp", "JjpModesMixin"),
                                               ("spk", "modes_spooky", "SpookyModesMixin")])
def test_a_field_with_no_places_is_a_plain_outline(ns, module, mixin):
    import importlib
    cls = getattr(importlib.import_module("pinball_decryptor.webui." + module), mixin)
    pf = getattr(cls.__new__(cls), "%s_blocks_playfield" % ns)()
    assert pf["plain"] and pf["inserts"] == [] and not pf["art"] and pf["why"].endswith("from the list.")


# ------------------------------------------------------------ the pages
def test_a_makers_blocks_mode_has_spike2s_pages_in_its_order():
    js = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_jjp.js")
    order = re.search(r'\["cards", "story", "playfield", \.\.\.\(shows \? \["shows"\] : \[\]\), "table", "timeline", '
                      r'"graph", "script"\]', js)
    assert order, "the views' order is Spike 2's"
    for view in ("RuleCardsView", "StoryView", "PlayfieldView", "LightShowsView", "ShotTableView", "TimelineView",
                 "NodeGraphView", "ScriptView"):
        assert view in js
    assert 'script_rpc: R("blocks_script")' in js and 'read_script_rpc: R("blocks_read_script")' in js
    assert 'call("modes.sheet_open", NS)' in js and "RulesSheetDialog" in js
    script = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_script.js")
    assert 'c.script_rpc || "modes.blocks_script"' in script and 'c.read_script_rpc || "modes.blocks_read_script"' in script


_WORDS = r"""
const V = await import("./tabs/modes_views.js");
const [prog, form] = JSON.parse(process.argv[2]);
const ch = { kit: "jjp" };
const f = V.formOf(form);
console.log(JSON.stringify({
  form: f,
  arrows: V.storyArrows(V.withForm(prog, f), ch),
  hats: [V.hatWords({ kind: "any_shot" }, ch), V.hatWords({ kind: "played", mode: "Spin", how: "start" }, ch),
         V.hatWords({ kind: "ball_end" }, ch)],
  words: prog.scripts[0].do.map((b) => V.stmtWords(b, ch)),
  lit: V.lights(prog).lamps,
  isJjp: ["jjp", "pb", "spk", "stern", ""].map((k) => V.isJjp({ kit: k })),
}));
"""


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
def test_the_views_word_a_makers_mode(tmp_path):
    form = {"start": "sw20 sw21", "start_count": "3", "shots": "sw10 sw11", "seconds": "25", "complete": "4"}
    got = _node(tmp_path, _WORDS, [_prog(), form])
    assert got["form"] == {"seconds": 25, "ends_on_drain": True, "start_words": ["sw20 or sw21 is hit 3 times"],
                           "end_words": ["4 scoring shots are made"]}
    ins = [a["words"] for a in got["arrows"]["ins"]]
    outs = [a["words"] for a in got["arrows"]["outs"]]
    assert ins[0] == "sw20 or sw21 is hit 3 times"
    assert outs[0] == "The clock runs out (25 seconds)" and "4 scoring shots are made" in outs
    assert outs[-1] == "The ball drains"
    assert got["hats"][0] == "When a scoring shot is made" and got["hats"][2] == "When the ball ends"
    assert "Spin" in got["hats"][1]
    assert got["words"][1].startswith("Light L1")
    assert got["lit"]["L1"]["color"] == "#00ff40"
    assert got["isJjp"] == [True, True, True, False, False]


# ------------------------------------------------------------ the rules sheet
def test_a_makers_rules_sheet_is_made_from_its_mode_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PB_MODES_DIR", str(tmp_path))
    label = "queen-2.1G"
    if not PM.load_port(label):
        pytest.skip("no Queen port here")
    sw = PM.blocks_names(PM.load_port(label), PM.title_dir(label))["shots"]
    for fn in PM.mode_files(label):                     # a title starts with modes of its own: only these two
        PM.delete_mode(label, fn)
    fn = PM.new_mode(label, "Spin Frenzy", "blocks")
    PM.write_mode(label, fn, dict(PM.read_mode(label, fn), start=sw[0], start_count="3", shots=sw[1]))
    PM._bm().save(PM.blocks_path(label, fn), _prog(sw[3], sw[4]))
    fn2 = PM.new_mode(label, "Ramp Rush", "form")
    PM.write_mode(label, fn2, dict(PM.read_mode(label, fn2), start=sw[5], shots=" ".join(sw[1:3]), seconds="30"))
    sheet = RS.build_maker(PM, label, "Queen 2.1G")
    assert sheet["title"] == "Queen Custom Modes" and sheet["intro"].startswith("2 custom modes for Queen 2.1G.")
    blk, form = sheet["rows"]
    assert blk["name"] == "SPIN FRENZY" and blk["start"] == "%s 3, in one ball" % sw[0]
    assert blk["stages"] and all(s in blk["stages"][0] for s in (sw[1], sw[3])), blk["stages"]
    assert form["start"] == "%s 1" % sw[5] and form["stages"][0].startswith("%s, %s (30" % (sw[1], sw[2]))
    assert "One mode at a time" not in sheet["foot"] and "A drain or tilt ends a mode." in sheet["foot"]
    # the person's words and settings, kept beside the .mode files
    from pinball_decryptor.webui.modes_sheet import _MakerSheet
    src = _MakerSheet(PM, label, "Queen 2.1G")
    src.save_words(fn[:-5], {"tag": "NEW", "start": "Spin the ramp 3 times"})
    st = src.settings()
    st.update(title="Queen Mods", off=[fn2[:-5]])
    src.save_settings(st)
    assert os.path.isfile(os.path.join(PM.title_dir(label), fn[:-5] + ".sheet.json"))
    with open(os.path.join(PM.title_dir(label), "rules_sheet.json"), encoding="utf-8") as f:
        assert json.load(f)["title"] == "Queen Mods"
    again = src.build()
    assert again["title"] == "Queen Mods" and [r["slug"] for r in again["rows"]] == [fn[:-5]]
    assert again["rows"][0]["start"] == "Spin the ramp 3 times" and again["rows"][0]["tag"] == "NEW"
    assert "<html" in RS.to_html(again, again["paper"]).lower()
    assert RS.to_pdf(again, again["paper"])[:5] == b"%PDF-"


def test_the_sheet_dialog_opens_on_a_maker(monkeypatch):
    from pinball_decryptor.webui import modes_sheet as MSH

    class Tab(MSH.RulesSheetMixin):
        def __init__(self):
            self._init_sheet()
            self.store = {}

        def set(self, **kw):
            self.store.update(kw)

        def get(self, k):
            return self.store.get(k)

        def _post(self, fn, *a):
            fn(*a)

        def project(self):
            return None

    built = {"title": "T", "intro": "", "foot": "", "paper": "letter", "rows": [], "modes": [], "left": [],
             "settings": {"title": "", "off": [], "order": []}}

    class Src:
        folder = "x"

        def build(self):
            return built

    tab = Tab()
    tab._pb_sheet_source = lambda: Src()
    monkeypatch.setattr(MSH.threading, "Thread", lambda target, **k: type("T", (), {"start": lambda s: target()})())
    tab.sheet_open("pb")
    assert tab.store["sheet"]["title"] == "T" and not tab.store["sheet"]["busy"]
    tab.sheet_open("nobody")                             # not a maker: nothing opens
    tab.sheet_close()
    assert tab.store["sheet"] is None


def test_the_desk_does_not_loop_on_another_makers_value():
    from pinball_decryptor.plugins.stern import blocks_sim as BS
    sim = BS.Sim({"scripts": []})
    assert sim.val({"k": "weapon_mult"}) == 0 and sim.cond({"k": "played", "mode": "Spin"}) is False


def test_a_maker_mode_its_blocks_start_reads_its_start_from_them():
    bm = SM.mk().spk().jb()
    prog = bm.normalize({"format": 1, "scripts": [
        {"hat": {"kind": "shot", "shot": "spinner", "when": "not_running"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "shot", "shot": "leftOrbit", "when": "running"}, "do": [
            {"op": "score", "points": {"k": "num", "v": 1000}},
            {"op": "change", "var": "n", "by": {"k": "num", "v": 1}},
            {"op": "if", "cond": {"k": "played", "mode": "Spin"}, "then": [{"op": "end_mode"}], "else": []}]}],
        "vars": [{"name": "n", "reset": "mode"}]})
    row = RS.maker_rules({"kind": "blocks", "form": {"name": "Two"}, "program": prog})
    assert row["start"] == "spinner 1"                   # one count: these games have no difficulty levels
    assert len(row["stages"]) <= RS.MAKER_STAGES and len(set(row["stages"])) == len(row["stages"])
    # the form's own start still wins
    row = RS.maker_rules({"kind": "blocks", "form": {"name": "Two", "start": "leftInlane", "start_count": "2"},
                          "program": prog})
    assert row["start"] == "leftInlane 2, in one ball"
