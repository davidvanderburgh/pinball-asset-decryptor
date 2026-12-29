"""PAD-2657: the moments on the TV page and the stream overlay: what the server tells about them (core/live_pages.py), and
when the pages show one and where its dots are (static/live/moments.js)."""

import json
import os
import shutil
import subprocess

import pytest

from pinball_decryptor.core import live_pages as LP, phone_page as PP
from tests.test_pad2608_live_pages import A, B, GAME, day, high, records, report  # noqa: F401

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
RECORDED = os.path.join(os.path.dirname(__file__), "data", "pad2657_game.json")


def crowned(records):                                                                       # noqa: F811
    return [(c["who"], c["score"]) for c in records.view()["champions"] if c["new"]]


# ------------------------------------------------------------------------------------------------ the server's side
def test_the_first_game_of_a_title_beats_nobody(records):                                   # noqa: F811
    records.heard(A, report([500, 900]))
    assert crowned(records) == []


def test_a_beaten_champion_is_told_until_the_next_game(records):                            # noqa: F811
    records.heard(A, report([500]))
    records.heard(A, report([700, 900], 2))                 # both better: one champion
    assert crowned(records) == [("", "900")]
    records.heard(A, report([700, 900], 2))                 # sent again
    records.heard(A, high(2, 900, "DAV", 2))
    assert crowned(records) == [("DAV", "900")]
    records.heard(A, report([100], 1, "Deadpool LE 1.14"))  # another title's game says nothing about this one
    assert crowned(records) == [("DAV", "900")]
    records.heard(B, report([20], 1))
    assert crowned(records) == []


def test_the_app_started_again_tells_no_old_news(records, day):                             # noqa: F811
    records.heard(A, report([500]))
    records.heard(A, report([900], 2))
    assert crowned(records) and not crowned(LP.Records(json.loads(json.dumps(records.keep())), today=day))
    records.clear()
    records.heard(A, report([1], 3))
    assert crowned(records) == []


def test_an_id_stays_when_the_initials_come(records):                                       # noqa: F811
    records.heard(A, report([500, 900]))
    before = records.view()
    records.heard(A, high(2, 900, "DAV"))
    now = records.view()
    ids = lambda v: [p["id"] for g in v["today"] for p in g["top"]] + [c["id"] for c in v["champions"]]     # noqa: E731
    assert ids(before) == ids(now) and len(set(ids(now))) == 2
    top = now["today"][0]["top"][0]
    assert (top["from"], top["player"], top["who"]) == (A, 2, "DAV")
    assert now["today"][0]["key"] == now["champions"][0]["key"]


# ------------------------------------------------------------------------------------------------ the page's side
@pytest.fixture(scope="module")
def js(tmp_path_factory):
    at = tmp_path_factory.mktemp("live")
    for where, name in ((PP.LIVE, "moments.js"), (os.path.join(PP.LIVE, "..", "js", "core"), "dots.js")):
        shutil.copy(os.path.join(where, name), at / name.replace(".js", ".mjs"))
    text = (at / "moments.mjs").read_text(encoding="utf-8").replace("./dots.js", "./dots.mjs")
    (at / "moments.mjs").write_text(text, encoding="utf-8")

    def run(code):
        (at / "t.mjs").write_text('import * as M from "./moments.mjs";\nconst say = (x) => console.log(JSON.stringify(x));\n' + code,
                                  encoding="utf-8")
        got = subprocess.run(["node", str(at / "t.mjs")], capture_output=True, text=True, encoding="utf-8", timeout=30)
        assert got.returncode == 0, got.stderr
        return [json.loads(line) for line in got.stdout.splitlines()]
    return run


@needs_node
def test_the_leader_first_and_equals_by_player(js):
    assert js('say(M.ranked(["0", "0", "0"])); say(M.ranked(["5", "18446744073709551615", "5", "18446744073709551614"]));') == [
        [0, 1, 2], [1, 3, 0, 2]]


@needs_node
def test_what_is_new_and_what_is_old_news(js):
    got = js('''
const s = (rows, kings) => ({ today: [{ top: rows.map((id) => ({ id })) }], champions: kings.map(([id, n]) => ({ id, new: n })) });
const w = M.watcher(), out = (x) => say([x.landed, x.crowned.map((c) => c.id)]);
out(w(s(["a"], [["k", true]]), 0));                 // the page was just opened
out(w(s(["b", "a"], [["b", true]]), 5000));
out(w(s(["b", "a"], [["b", true]]), 9000));         // the same, or only its initials
out(w(s(["b", "c", "a"], [["b", false], ["x", false]]), 12000));
out(w(s([], []), 13000));                           // cleared
out(w(s(["d"], [["d", true]]), 13000 + M.GAP + 1)); // the TV slept
''')
    assert got == [[[], []], [["b"], ["b"]], [[], []], [["c"], []], [[], []], [[], []]]


@needs_node
def test_a_champion_waits_for_its_name_and_its_turn(js):
    got = js('''
let now = 0, timers = [];
const later = (go, ms) => { const t = { go, at: now + ms }; timers.push(t); return t; }, stop = (t) => { timers = timers.filter((x) => x !== t); };
const tick = async (to) => { for (;;) { const t = timers.filter((x) => x.at <= to).sort((a, b) => a.at - b.at)[0];
  if (!t) break; now = t.at; stop(t); t.go(); await new Promise((r) => setTimeout(r)); } now = to; };
const make = () => { now = 0; timers = []; return M.crowning({ clock: () => now, later, stop,
  play: async (c) => { say([now, c.who, c.id]); await new Promise((r) => later(r, 5000)); } }); };
const c = (key, who, id = key) => ({ key, who, id });
let q = make();
q.take([c("a", "DAV"), c("b", "")], [c("a", "DAV"), c("b", "")]);
await tick(3000); say(q.has("a")); await tick(7000); say(q.has("a"));
q.take([], [c("a", "DAV"), c("b", "KAT")]);         // b's initials
await tick(20000);
q = make(); q.take([c("a", "")], [c("a", "")]); await tick(60000);                          // nobody typed any
q = make(); q.take([c("a", "")], [c("a", "")]); q.take([], []); await tick(60000);          // cleared
q = make(); q.take([c("a", "")], [c("a", "")]); await tick(1000);
q.take([c("a", "NEW", "a2")], [c("a", "NEW", "a2")]); await tick(60000); say(q.has("a"));   // beaten while it waited
''')
    assert got == [[1500, "DAV", "a"], True, False, [7000, "KAT", "b"], [30000, "", "a"], [2500, "NEW", "a2"], False]


@needs_node
@pytest.mark.parametrize("w, h", [(1920, 1080), (1280, 720), (1024, 768), (900, 1600), (390, 844)])
def test_the_champion_fits_every_screen(js, w, h):
    got = js('''
for (const [head, game, who, score] of [["New champion", "Godzilla LE", "DAV", "1,204,877,310"], ["Nuevo campe\\u00f3n", "X", "A", "7"],
    ["Nouveau champion", "The Mandalorian Premium", "Alexandra", "18\\u202f446\\u202f744\\u202f073\\u202f709"]]) {
  const s = M.scene({ head, game, who, score }, %d, %d);
  say(s && [s.p, s.cols, s.rows, Math.min(...s.dots.map((d) => d[0])), Math.max(...s.dots.map((d) => d[0])),
    Math.min(...s.dots.map((d) => d[1])), Math.max(...s.dots.map((d) => d[1])), s.box.who[3], s.box.score[3], s.box.who[1] + s.box.who[3] < s.box.score[1]]);
}''' % (w, h))
    for one in got:
        p, cols, rows, left, right, top, low, who, score, apart = one
        assert p >= 2 and 1 < left and right < cols - 2 and 1 < top and low < rows - 2 and apart
        assert who >= 7 and score >= 7
    assert w < 1024 or got[0][7] >= 21                     # initials are big across a room


@needs_node
def test_a_letter_without_dots_and_the_lights_round_the_edge(js):
    got = js('''
say(M.scene({ head: "New champion", game: "X", who: "\\u5c71", score: "1" }, 1920, 1080));
const e = M.edge(160, 90, 0), n = M.edge(160, 90, 1);
say([e.length, new Set(e.map(String)).size, e.every(([x, y]) => x === 0 || y === 0 || x === 159 || y === 89), String(e) === String(n)]);''')
    assert got == [None, [124, 124, True, False]] or got == [None, [125, 125, True, False]]


# ------------------------------------------------------------------------------------------------ the recorded game
def test_the_recorded_game_has_every_moment(records):                                       # noqa: F811
    """What a Godzilla LE in the emulator posted for a game of two (scripts/proof_pad2657_rig.py)."""
    with open(RECORDED, encoding="utf-8") as f:
        docs = [d for _t, d in json.load(f)]
    lead = [d["scores"].index(max(d["scores"])) for d in docs if len(d.get("scores") or ()) == 2 and max(d["scores"]) > 0]
    assert lead[0] == 0 and lead[-1] == 1                   # the lead changes
    end = [d for d in docs if not d.get("event")]
    assert len(end) == 1
    records.heard(B, report([max(end[0]["scores"]) - 1], game=docs[0]["game"]))
    seen = []
    for d in docs:
        records.heard(A, d)
        seen.append(len(records.view()["today"][0]["top"]))
    assert seen[0] == 1 and seen[-1] == 3 and crowned(records) == [("", str(max(end[0]["scores"])))]
