"""PAD-2195: each block on the Blocks palette has a tooltip of its own, saying what it does.

Before, every When block, every block a script runs, every value and every condition said the same "drag it into a
script" line, so blocks that read alike could not be told apart by hovering. The editor's own template functions
are run in Node (its UI imports stubbed) on a Stern card with every optional block and on JJP / Pinball Brothers
cards, and every block they offer must get a description of its own.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

_TABS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "pinball_decryptor", "webui", "static", "js", "tabs")


def _src(name):
    with open(os.path.join(_TABS, name), encoding="utf-8") as f:
        return f.read()


_RUN = r"""
import { hatTemplates, stmtTemplates } from "./tabs/modes_blocks.js";
import { paletteHelp, paletteTip, PALETTE_HELP } from "./tabs/modes_palette_help.js";
const stern = { kit: "", shots: ["Left ramp", "Right ramp"], events: [{ name: "jackpot", label: "a jackpot" }],
  challenges: ["Ch"], roster: ["Rodan"], places: [{ id: 1, name: "M" }], done: [{ id: 1, name: "M", main: true }],
  spare: ["in", "out"], pulses: [{ name: "p" }], toys: [{ name: "t", actions: ["up", "down"] }], kickbacks: true,
  devices: [{ name: "lock" }], videos: [{ slug: "v" }], mechs: [{ name: "magnet" }], game_wizards: [{ name: "w" }] };
const jjp = (kit) => ({ kit, shots: ["sw1", "sw2"], places: [{ id: 1, name: "M" }], strips: [{ lamps: "l_%02d", first: 1, last: 3 }],
  lamps: ["l1"], coils: ["c1"], sounds: ["s"], played: ["m"] });
const out = {};
for (const [name, ch] of [["stern", stern], ["jjp", jjp("jjp")], ["pb", jjp("pb")], ["spk", jjp("spk")]]) {
  const rows = [];
  for (const h of hatTemplates(ch, [{ name: "t" }], [{ name: "m" }])) rows.push(["hat", h.kind, paletteHelp(ch, "hat", h), paletteTip(ch, "hat", h)]);
  for (const [, items] of stmtTemplates(ch, [{ name: "v" }], { timers: [{ name: "t" }], menus: [{ name: "m" }] }))
    for (const t of items) rows.push(["stmt", t.op, paletteHelp(ch, "stmt", t), paletteTip(ch, "stmt", t)]);
  out[name] = rows;
}
out.values = Object.keys(PALETTE_HELP.VALUES).concat(Object.keys(PALETTE_HELP.JJP_VALUES));
out.conds = Object.keys(PALETTE_HELP.CONDS);
out.all = Object.values(PALETTE_HELP).flatMap((m) => Object.values(m));
console.log(JSON.stringify(out));
"""


def _stub_imports(src, tmp):
    """Each module the editor imports, other than the help, as a module of do-nothing exports."""
    for m in re.finditer(r'import \{([^}]*)\} from "(\.\.?/[\w/]+\.js)"', src):
        if "palette_help" in m.group(2):
            continue
        path = tmp / "tabs" / m.group(2)
        path.parent.mkdir(parents=True, exist_ok=True)
        names = [n.strip() for n in m.group(1).split(",") if n.strip()]
        path.write_text("".join("export const %s = () => null;\n" % n for n in names), encoding="utf-8")


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    if shutil.which("node") is None:
        pytest.skip("needs Node.js")
    tmp = tmp_path_factory.mktemp("pad2195")
    (tmp / "tabs").mkdir()
    src = _src("modes_blocks.js")
    (tmp / "tabs" / "modes_blocks.js").write_text(src, encoding="utf-8")
    (tmp / "tabs" / "modes_palette_help.js").write_text(_src("modes_palette_help.js"), encoding="utf-8")
    _stub_imports(src, tmp)
    (tmp / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp / "run.js").write_text(_RUN, encoding="utf-8")
    run = subprocess.run([shutil.which("node"), str(tmp / "run.js")], capture_output=True, text=True,
                         timeout=60, cwd=str(tmp))
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


@pytest.mark.parametrize("card", ["stern", "jjp", "pb", "spk"])
def test_every_palette_block_says_what_it_does(got, card):
    rows = got[card]
    assert len(rows) > 25, rows
    missing = [(part, key) for part, key, what, _tip in rows if not what]
    assert not missing, missing
    # two blocks that look alike on the palette read differently on hover (PAD-2195: "some appear to be similar")
    whats = [what for _p, _k, what, _t in rows]
    dupes = {w for w in whats if whats.count(w) > 1}
    assert not dupes, dupes


def test_the_tooltip_also_says_how_to_place_it(got):
    tips = {(part, key): tip for part, key, _w, tip in got["stern"]}
    assert tips[("hat", "ball_end")].endswith("Press it to start a new script with it, or drag it under the scripts.")
    assert tips[("stmt", "score")] == ("Adds points to the player's score. "
                                       "Drag it into a script, or press it to add it to the script with the lit edge.")
    # the two the reporter's kind of question is about: the ball's end and a ball into the trough
    assert tips[("hat", "ball_end")] != tips[("hat", "drain")]


def test_jjp_cards_read_their_own_words(got):
    jjp = {(p, k): w for p, k, w, _t in got["jjp"]}
    stern = {(p, k): w for p, k, w, _t in got["stern"]}
    assert "lamp" in jjp[("stmt", "light_mode")] and "insert" in stern[("stmt", "light_mode")]
    pb = {(p, k): w for p, k, w, _t in got["pb"]}
    assert pb[("hat", "switch")] == "Runs each time any switch is hit while a ball is in play."


def test_every_value_and_condition_the_palette_offers_has_words():
    js = _src("modes_blocks.js")
    vals = js[js.index("function valueTemplates("):js.index("function comboNames(")]
    conds = js[js.index("const condTemplates ="):js.index("const VALUE_WORDS =")]
    help_js = _src("modes_palette_help.js")
    for k in set(re.findall(r'\bk: "(\w+)"', vals)) | {"num"}:
        assert re.search(r"\n  %s: \"" % k, help_js), k
    for k in set(re.findall(r'\bk: "(\w+)"', conds)):
        assert re.search(r"\n  %s: \"" % k, help_js), k


def test_the_words_are_short_and_plain(got):
    for what in got["all"]:
        assert len(what) <= 230, what
        assert "  " not in what and "—" not in what and ";" not in what, what
        for pointer in ("see the", "as the rows", "as with no", "below say"):
            assert pointer not in what.lower(), what


def test_the_rule_cards_add_a_rule_menu_says_what_each_does():
    js = _src("modes_rules.js")
    assert 'title: paletteHelp(ed.ch, "hat", h)' in js
    assert 'import { paletteHelp } from "./modes_palette_help.js"' in js
