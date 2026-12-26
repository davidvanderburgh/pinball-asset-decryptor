"""PAD-2473: on the TV and the phone the scores of a League night count up, and the winner of a round and of the night gets
a moment, once.  Here: who won a round (core/league.py), what the two pages are sent, when a moment is played
(static/js/core/moment.js), how a number counts (countup.js), and a real page over real score posts."""

import json
import os
import re
import shutil
import subprocess
import time
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import phone_page as PP
from tests.test_pad2292_phone_page import LOCAL, _ask, _wait
from tests.test_pad2340_league import A, B, LeagueHub, _get, _names, _night, _on, _report, app, served, two  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "core")
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")


# ------------------------------------------------------------------------------------------------ who won a round
def test_a_round_of_two_machines_has_the_winner_of_each(two):  # noqa: F811
    assert two.view()["won"] == [] and two.view()["last"] == []
    first, second = two.rounds[0]
    two.type_scores(first["id"], [5, 9])
    assert two.view()["won"] == []                              # the other machine still plays
    two.type_scores(second["id"], [8, 2])
    view = two.view()
    assert len(view["won"]) == 1 and set(view["won"][0]) == {_names(two, first)[1], _names(two, second)[0]}
    # the next round is drawn by then: the finished one is in "last", with its scores
    assert view["round"] == 2 and all(m["round"] == 2 for m in view["matches"])
    assert [m["id"] for m in view["last"]] == [first["id"], second["id"]]
    assert [[p["score"] for p in m["players"]] for m in view["last"]] == [["5", "9"], ["8", "2"]]


def test_the_most_points_win_a_round_not_first_place():
    n = _night(4, ["Godzilla"], "groups", rounds=1)
    n.start()
    m = n.matches()[0]
    n.type_scores(m["id"], [100, 400, 400, 50])                 # a tie
    assert [set(w) for w in n.view()["won"]] == [set(_names(n, m)[1:3])]
    n = _night(5, ["Godzilla"], "best")
    n.start()
    for m in list(n.matches()):                                 # points over all the groups: one winner
        n.type_scores(m["id"], [{"P1": 500, "P2": 400, "P3": 300, "P4": 200, "P5": 100}[w] for w in _names(n, m)])
    assert n.view()["won"] == [["P1"]] == [n.winners()]


def test_rounds_count_in_their_order():
    n = _night(4, ["Godzilla"], "pairs")
    n.start()
    assert len(n.rounds) == 3
    for m in n.rounds[1]:                                       # round 2 is through before round 1
        n.type_scores(m["id"], [2, 1])
    assert n.view()["won"] == []
    for m in n.rounds[0]:
        n.type_scores(m["id"], [2, 1])
    view = n.view()
    assert len(view["won"]) == 2 and {m["round"] for m in view["last"]} == {2}


def test_scores_taken_out_and_a_night_ended_early(two):  # noqa: F811
    first, second = two.rounds[0]
    two.type_scores(first["id"], [5, 9])
    two.type_scores(second["id"], [8, 2])
    was = two.view()["won"]
    two.clear_scores(first["id"])
    assert two.view()["won"] == []
    two.type_scores(first["id"], [5, 9])
    assert two.view()["won"] == was
    two.finish()
    assert two.state == "done" and two.view()["won"] == was     # a round that was not played has no winner


def test_the_apps_own_page_is_sent_no_more_than_before(two):  # noqa: F811
    assert not {"won", "last"} & set(two.full_view())


# ------------------------------------------------------------------------------------------------ what the pages get
def test_the_shared_files_are_served_beside_both_pages(served):  # noqa: F811
    hub, server = served
    hub.phone = True
    for name, kind in PP.SHARED.items():
        for folder in ("/night/", "/p/"):
            code, body, head = _get(server, folder + name)
            assert code == 200 and head["Content-Type"] == kind, folder + name
            with open(os.path.join(CORE, name), "rb") as f:
                assert body == f.read()
    assert _get(server, "/night/dmd.js")[0] == _get(server, "/p/../dmd.js")[0] == 404
    hub.phone = hub.league = False
    assert _get(server, "/night/moment.js")[0] == _get(server, "/p/moment.js")[0] == 404


def test_a_shared_file_loads_only_files_served_beside_it():
    for name in PP.SHARED:
        with open(os.path.join(CORE, name), encoding="utf-8") as f:
            for wanted in re.findall(r'(?:from|import) "([^"]+)"', f.read()):
                assert wanted.startswith("./") and wanted[2:] in PP.SHARED, (name, wanted)


def test_the_phone_is_told_of_the_night(app):  # noqa: F811
    phone = app.window.service("network").phone
    assert phone.state()["night"] is None                       # League night is off
    app.do("add_players", ["Ann", "Bob"])
    app.do("add_machine", "Godzilla")
    app.do("set_rounds", 1)
    app.do("start")
    assert _wait(lambda: app.drain() or app.night()["link"])
    assert phone.state()["night"] == {"state": "on", "won": [], "winners": []}
    at = SimpleNamespace(port=int(re.search(r":(\d+)/night", app.night()["link"]).group(1)))
    assert _ask(at, "POST", "/scores", _report("Godzilla LE 1.17", [5, 9]), key=None)[0] == 204
    assert _wait(lambda: app.drain() or app.night()["state"] == "done")
    night = phone.state()["night"]
    assert night == {"state": "done", "won": [night["winners"]], "winners": app.night()["winners"]}


# ------------------------------------------------------------------------------------------------ when, and how it counts
def _node(tmp_path, script):
    for name in PP.SHARED:
        shutil.copy(os.path.join(CORE, name), tmp_path)
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp_path / "run.js").write_text("""
globalThis.STILL = { matches: false };
globalThis.matchMedia = () => STILL;
let now = 0, frames = [];
Object.defineProperty(globalThis, "performance", { value: { now: () => now } });
globalThis.requestAnimationFrame = (f) => frames.push(f);
const step = (ms) => { now += ms; const f = frames; frames = []; f.forEach((x) => x(now)); };
const box = () => ({ textContent: "", style: {}, offsetWidth: 40 });
const say = (x) => console.log(JSON.stringify(x));
""" + script, encoding="utf-8")
    run = subprocess.run([shutil.which("node"), str(tmp_path / "run.js")], capture_output=True, text=True, encoding="utf-8",
                         timeout=60)
    assert run.returncode == 0, run.stderr
    return [json.loads(line) for line in run.stdout.splitlines()]


@needs_node
def test_a_moment_is_for_what_came_since_the_last_look(tmp_path):
    got = _node(tmp_path, """
const { news } = await import("./moment.js");
const on = (...won) => ({ state: "on", won, winners: [] }), done = (winners, ...won) => ({ state: "done", won, winners });
say(news(null, on(["A"])));                                  // opened late, or loaded again
say(news(on(), on(["A", "B"])));
say(news(on(["A"]), on(["A"])));                             // the next poll
say(news(on(["A"]), on(["B"])));                             // a correction
say(news(on(["A"]), on()));                                  // the scores taken out
say(news(on(["A"]), done(["A"], ["A"], ["B"])));             // the last round and the night
say(news(on(["A"]), done(["A"], ["A"])));                    // ended early
say(news(on(["A"], ["B"]), { state: "setup", won: [], winners: [] }));
say(news(on(), on(["A"], ["B"], ["C"])));                    // after a long time away, the last two
""")
    a, b = {"round": 1, "names": ["A"]}, {"round": 2, "names": ["B"]}
    assert got == [[], [{"round": 1, "names": ["A", "B"]}], [], [], [], [b, {"round": 0, "names": ["A"]}],
                   [{"round": 0, "names": ["A"]}], [], [b, {"round": 3, "names": ["C"]}]]
    assert a not in got[-1]


@needs_node
def test_a_moment_is_played_once_and_what_comes_meanwhile_is_drawn_after_it(tmp_path):
    got = _node(tmp_path, """
const { follow } = await import("./moment.js");
const log = [], on = (n, ...won) => ({ state: "on", n, won, winners: [] });
let over;
const show = follow({ settle: 1, draw: (s) => log.push("draw " + s.n), ending: (s) => log.push("ending " + s.n),
  play: (list) => { log.push("play " + list.map((x) => x.round)); return new Promise((done) => { over = done; }); } });
const wait = () => new Promise((done) => setTimeout(done, 30));
await show(on(1));
show(on(2, ["A"]));
await wait();
await show(on(3, ["A"]));
await show(on(4, ["A"]));                                    // polls go on under the moment
over();
await wait();
await show(on(5, ["A"]));
say(log);
""")
    assert got == [["draw 1", "ending 2", "play 1", "draw 4", "draw 5"]]


@needs_node
def test_a_number_counts_up_to_exactly_what_it_is(tmp_path):
    got = _node(tmp_path, """
const { counter } = await import("./countup.js");
const count = counter({ ms: 1000, format: String });
const a = box(), seen = [];
count("a", a, 100n, "100", true);
say(a.textContent);                                          // the first draw
const big = 9007199254740993n * 1000n;
count("a", a, big, "the end", false);
for (let i = 0; i < 11; i++) { seen.push(a.textContent); step(100); }
say([seen[0], seen.slice(1, 10).every((t, i) => BigInt(t) > BigInt(i ? seen[i] : 0) && BigInt(t) < big), a.textContent]);
count("a", a, 5n, "5", false);
say(a.textContent);                                          // a correction is there at once
count("a", a, 1000n, "1000", false);
step(300);
const b = box();
count("a", b, 1000n, "1000", false);                         // drawn again in mid-count: it goes on
say(Number(b.textContent) > 5 && b.textContent === a.textContent);
step(2000);
say([b.textContent, frames.length]);
count("a", b, 1010n, "10.5", false);
step(2000);
say(b.textContent);
count("a", b, null, "-", false);
say(b.textContent);
STILL.matches = true;
count("c", a, 77n, "77", false);
say([a.textContent, frames.length]);                         // reduced motion
""")
    assert got == ["100", ["100", True, "the end"], "5", True, ["1000", 0], "10.5", "-", ["77", 0]]


@needs_node
def test_the_display_holds_long_names_and_many_winners(tmp_path):
    got = _node(tmp_path, """
const { pages, scene, lit } = await import("./moment.js");
say(pages(["A", "B", "C"]).length);
say(pages(["A", "B", "C", "D", "E"]));
for (const names of [["AL"], ["M".repeat(%d)], ["BARTHOLOMEW", "MAXIMILIAN"]]) {
  const s = scene("WINNERS OF THE NIGHT", names);
  let out = 0;
  for (let t = 0; t < 4000; t += 50) for (const [x, y] of lit(s, t, 3900, true)) out += x < 0 || y < 0 || x >= s.cols || y >= 33;
  say([out, s.dots.every(([x, , ms]) => x > 0 && x < s.cols - 1 && ms < 3000)]);
}
""" % 24)
    assert got == [3, [["A", "B"], ["C", "D"], ["E"]], [0, True], [0, True], [0, True]]


# ------------------------------------------------------------------------------------------------ the real pages
@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    try:
        pw = sync_api.sync_playwright().start()
    except Exception as e:                                      # noqa: BLE001
        pytest.skip("no playwright: %s" % e)
    b = None
    for kw in ({}, {"channel": "msedge"}, {"channel": "chrome"}):
        try:
            b = pw.chromium.launch(**kw)
            break
        except Exception:                                       # noqa: BLE001
            continue
    if b is None:
        pw.stop()
        pytest.skip("no browser for playwright")
    yield b
    b.close()
    pw.stop()


WATCH = """
window.moments = []; window.seen = [];
new MutationObserver((all) => { for (const m of all) {
  for (const n of m.addedNodes) if (n.className === "moment") moments.push(n);
  for (const n of document.querySelectorAll(".score")) if (n.textContent.length > 4) seen.push(n.textContent);
} }).observe(document, { childList: true, subtree: true, characterData: true });
"""


class PhoneToo(LeagueHub):
    """The phone page's state carries the night too."""
    def state(self):
        view = self.night.view()
        return {"title": "Godzilla", "parts": {"screen": False, "buttons": False}, "scores": None, "offers": [], "buttons": [], "note": "",
                "names": {"names": [], "from": "", "game": ""}, "night": {k: view[k] for k in ("state", "won", "winners")}}

    def page_text(self):
        return {"lang": "en", "words": {}}

    league_text = page_text


@pytest.mark.parametrize("where, still", [("/night", False), ("/night", True), ("/p", False)])
def test_a_round_scored_by_the_machines_plays_its_moment_once(browser, two, where, still):  # noqa: F811
    hub = PhoneToo(two)
    hub.phone = True
    server = PP.PhoneServer(hub, port=0, bind="127.0.0.1", home=PP._Home(read=lambda: dict(LOCAL))).start()
    ctx = browser.new_context(reduced_motion="reduce" if still else "no-preference")
    try:
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.clock.install()
        page.add_init_script(WATCH)

        def go(ms):                                             # the page's clock runs ahead; its fetches take real time
            for _ in range(ms // 100):
                page.clock.run_for(100)
                time.sleep(0.01)

        page.goto("http://127.0.0.1:%d%s%s" % (server.port, where, "#k=" + hub.KEY if where == "/p" else ""))
        go(3000)
        assert page.evaluate("moments.length") == 0
        two.take(A, _report("Godzilla LE 1.17", [5000, 9000]))
        go(5000)
        assert page.evaluate("moments.length") == 0             # one of the two games
        two.take(B, _report("Deadpool LE 1.17", [81234, 2000]))
        assert two.view()["round"] == 2
        go(16000)
        # one moment, gone again, with the names of both winners
        assert page.evaluate("moments.length") == 1 and page.locator(".moment").count() == 0
        said = page.evaluate("moments[0].querySelector('.moment-said').textContent")
        assert said == "Round 1 winners " + ", ".join(two.view()["won"][0])
        if where == "/night":
            seen = set(page.evaluate("seen"))
            assert {"5,000", "9,000", "81,234", "2,000"} <= seen
            assert (seen == {"5,000", "9,000", "81,234", "2,000"}) is still    # it counted, or not with reduced motion
            assert "Round 2 of 2" in page.inner_text("body")
        page.reload()
        go(6000)
        assert page.evaluate("moments.length") == 0
        assert not errors
    finally:
        ctx.close()
        server.close()
