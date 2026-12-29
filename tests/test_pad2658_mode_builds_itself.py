"""PAD-2658: a mode made from a sentence puts itself together, each block with the words that led to it.

The model's answers are typed in, so nothing is downloaded or run. The page's own part runs in Node;
scripts/shot_pad2658.py films it in the real page.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

from pinball_decryptor.core import mode_words as W
from pinball_decryptor.core import mode_writer
from pinball_decryptor.plugins import mode_from_words as G
from pinball_decryptor.plugins.stern import mode_from_words as F
from pinball_decryptor.plugins.stern import mode_project as MP
from tests import test_pad2630_mode_writer_makers as makers
from tests.test_pad612_mode_views import _UI, _stage

PRO = MP.profile("godzilla_pro_1_17")
JS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pinball_decryptor", "webui", "static", "js")
THREE = "40 seconds, every shot scores 500,000, the left ramp scores 5 million and the right ramp adds 10 seconds"
THREE_SAID = ("NAME RAMPS\nTIME 40\nSTART Left ramp x1\nON every shot: score 500000\nON Left ramp: score 5000000\n"
              "ON Right ramp: add 10 seconds")

_folders = makers._folders
_any_machine = makers._any_machine


def _write(text, said):
    trace = {}
    program, missing, _notes = F.write(text, PRO, (), run=lambda *_a: said, trace=trace)
    return program, missing, trace


def _cut(text, spans):
    return [text[a:b] for a, b in spans]


def _at(program, path):
    x = program
    for p in path:
        x = x[p]
    return x


# ---- the words ------------------------------------------------------------------------------------------------------
def test_each_block_has_the_words_that_led_to_it():
    program, missing, trace = _write(THREE, THREE_SAID)
    assert missing == []
    said = [(_at(program, s["path"]), " ".join(_cut(THREE, s["words"]))) for s in trace["steps"]]
    text = [w for _b, w in said]
    for words in ("every shot", "the left ramp", "the right ramp", "scores 500,000", "scores 5 million", "adds 10 seconds"):
        assert words in text, text
    score = next(w for b, w in said if '5000000' in json.dumps(b) and b.get("op"))
    assert score == "scores 5 million"


def test_the_steps_are_every_block_once_and_in_the_order_they_snap():
    program, _missing, trace = _write(THREE, THREE_SAID)
    want = []

    def stack(blocks, path):
        for i, b in enumerate(blocks or []):
            want.append(path + [i])
            stack(b.get("then"), path + [i, "then"])
            stack(b.get("else"), path + [i, "else"])
    for i, s in enumerate(program["scripts"]):
        want.append(["scripts", i, "hat"])
        stack(s["do"], ["scripts", i, "do"])
    assert [s["path"] for s in trace["steps"]] == want
    assert G._WORDS not in json.dumps(program)                    # the words stay out of the mode's file


@pytest.mark.parametrize("text, part", [
    ("45 seconds, every shot scores 500,000 and the living room scores 1 million", "living room"),
    ("“45 seconds” — every shot scores 500,000 & the living room scores 1 million", "living room"),
    ("🎉 45 seconds, every shot scores 500,000 and the living room scores 1 million", "living room")])
def test_the_words_it_could_not_do_are_marked_where_they_were_typed(text, part):
    program, missing, trace = _write(text, "TIME 45\nON every shot: score 500000\nON living room: score 1000000")
    assert program is None and missing
    lost = _cut(text, trace["lost"])
    assert any(part in w for w in lost), lost
    assert not any("every shot" in w for w in lost)


def test_places_survive_the_tidying():
    text = "The  LEFT & right ramps — 2x"
    s = W.Sentence(text, W.Shots(["Left ramp", "Right ramp"]))
    assert len(s._from) == len(s.text)
    for i, c in enumerate(s.text):
        if c.isalnum() and text[s._from[i]].isalnum():
            assert text[s._from[i]].lower() == c.lower(), (i, c)


# ---- the window's state ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("mfr, era, key", makers.PAGES)
def test_every_makers_page_gets_what_it_shows(mfr, era, key, tmp_path, monkeypatch):
    from tests.webui_harness import web_app
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        svc, label = makers._open_title(w, monkeypatch, key, tmp_path)
        monkeypatch.setattr(svc, "jjp_build_code", lambda *_a: None, raising=False)
        card = G.Card(key, makers.MODS[key], label)
        a = makers._shots(card)[0]
        makers._answer(monkeypatch, "NAME Quick Shot\nTIME 30\nSTART %s x1\nON %s: score 5000000"
                       % (card.start_shot(card.taken()), a))
        w.call("modes.words_open")
        text = "30 seconds, the %s scores 5 million" % a.lower()
        w.call("modes.words_start", text, "")
        done = makers._finish(w, svc)
        assert done["state"] == "made" and done["text"] == text
        if not card.blocks:
            assert done["built"] is None                          # a form has no blocks to land
        else:
            steps = done["built"]["steps"]
            assert steps and "scores 5 million" in [" ".join(_cut(text, s["words"])) for s in steps]
            for s in steps:
                assert _at(done["built"]["program"], s["path"])

        makers._answer(monkeypatch, "TIME 30\nON %s: score 5000000\nON living room: score 1000000" % a)
        w.call("modes.words_open")
        text += " and the living room scores 1 million"
        w.call("modes.words_start", text, "")
        done = makers._finish(w, svc)
        assert done["state"] == "missing" and not done.get("built")
        assert any("living room" in x for x in _cut(text, done["lost"])), done


# ---- the page -------------------------------------------------------------------------------------------------------
_RUN = r"""
const A = await import("./tabs/modes_arrive.js");
const inp = JSON.parse(process.argv[2]);
const out = { pace: {}, most: A.MOST };
for (let n = 1; n <= A.MOST; n++) out.pace[n] = A.paceFor(n);
out.land = A.arrivals(inp.steps);
out.few = A.arrivals(inp.steps, 4);
out.many = A.arrivals(Array.from({ length: 90 }, (_, i) => ({ path: ["scripts", i % 9, "do", i], words: [[i, i + 1]] }))).map((l) => l.paths.length);
out.stages = out.land.map((_, i) => A.partly(inp.program, out.land.slice(0, i + 1).flatMap((l) => l.paths)));
const iff = { scripts: [{ hat: { kind: "x" }, do: [{ op: "a" }, { op: "if", then: [{ op: "b" }], else: [{ op: "c" }] }] }] };
out.iff = A.partly(iff, [["scripts", 0, "hat"], ["scripts", 0, "do", 0], ["scripts", 0, "do", 1], ["scripts", 0, "do", 1, "then", 0]]);
out.cut = A.pieces("🎉 the living room", [[6, 17]]);
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not here")
    tmp = tmp_path_factory.mktemp("arrive")
    stubs = _stage(tmp, ("modes_blocks.js", "modes_shownum.js", "modes_palette_help.js", "modes_views.js", "modes_arrive.js"))
    names = set().union(*stubs.values()) - {"useState", "useRef", "useEffect", "call", "html"}
    (tmp / "core" / "ui.js").write_text(_UI + "".join("export const %s = () => null;\n" % n for n in sorted(names)), encoding="utf-8")
    for name in ("colsort.js", "blockmotion.js", "motion.js", "undomark.js"):
        shutil.copy(os.path.join(JS, "core", name), str(tmp / "core" / name))
    (tmp / "tabs" / "modes_dialogs.js").write_text("export const PlayButton = () => null;\n", encoding="utf-8")
    (tmp / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp / "run.js").write_text(_RUN, encoding="utf-8")
    program, _missing, trace = _write(THREE, THREE_SAID)
    r = subprocess.run([node, "run.js", json.dumps({"program": program, "steps": trace["steps"]})], cwd=str(tmp),
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    return dict(json.loads(r.stdout), program=program, steps=trace["steps"])


def test_the_blocks_land_one_at_a_time_up_to_the_whole_mode(page):
    assert [x["paths"] for x in page["land"]] == [[s["path"]] for s in page["steps"]]

    def count(x):
        return sum(1 + count_do(s["do"]) for s in x["scripts"])

    def count_do(blocks):
        return sum(1 + count_do(b.get("then") or []) + count_do(b.get("else") or []) for b in blocks)
    assert [count(x) for x in page["stages"]] == list(range(1, len(page["steps"]) + 1))
    assert page["stages"][-1] == page["program"]


def test_a_mode_of_any_size_is_built_in_under_five_seconds(page):
    # the wait before the first, one pace each and one more for the last one's words
    assert max(300 + (int(n) + 1) * ms for n, ms in page["pace"].items()) < 5000
    assert len(page["many"]) == page["most"] and sum(page["many"]) == 90
    assert len(page["few"]) == 4
    assert [p for x in page["few"] for p in x["paths"]] == [s["path"] for s in page["steps"]]


def test_an_if_keeps_its_place_for_what_is_still_to_come(page):
    ops = page["iff"]["scripts"][0]["do"]
    assert [b["op"] for b in ops] == ["a", "if"] and [b["op"] for b in ops[1]["then"]] == ["b"] and ops[1]["else"] == []


def test_the_marks_count_whole_letters(page):
    assert [p["text"] for p in page["cut"]] == ["🎉 the ", "living room"]


def test_it_lands_with_the_editors_own_motion():
    with open(os.path.join(JS, "tabs", "modes_arrive.js"), encoding="utf-8") as f:
        src = f.read()
    assert re.search(r'import \{[^}]*\blift\b[^}]*\} from "../core/blockmotion.js"', src)
    assert ".animate(" not in src and "@keyframes" not in src
    with open(os.path.join(JS, "..", "css", "tabs", "modes.css"), encoding="utf-8") as f:
        css = f.read()
    assert not re.search(r"\.nmw-(arrive|said|lit|lost)[^{]*\{[^}]*animation", css)
