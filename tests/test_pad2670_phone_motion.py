"""PAD-2670: the phone page moves with the game: what the server tells it (the game's id, the title's best scores), and which
moments it makes of that, in what order (static/js/core/gamemoments.js)."""

import json
import os
import re
import shutil
import subprocess

import pytest

from pinball_decryptor.core import phone_page as PP
from tests.test_pad2608_live_pages import A, B, GAME, day, high, host, live, records, report  # noqa: F401

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
CORE = os.path.join(PP.STATIC, "..", "js", "core")


# ------------------------------------------------------------------------------------------------ the server's side
def test_a_game_keeps_its_id_from_its_start_to_its_report():
    board = PP.ScoreBoard()
    seen = []
    for doc in (live("ball_start", 7, scores=[5], player=1, ball=1), live("game_end", 7, scores=[9]), report([9], 7),
                live("game_start", 8, scores=[0], player=1, ball=1)):
        board.take(A, doc)
        seen.append(board.view()["id"])
    assert seen == [A + "/7"] * 3 + [A + "/8"]
    board.take(B, report([3], 8))
    assert board.view(B)["id"] == B + "/8" and board.view(A)["id"] == A + "/8"


def test_a_game_gone_silent_shows_the_last_ones_scores_under_their_id():
    now = [0.0]
    board = PP.ScoreBoard(clock=lambda: now[0])
    board.take(A, report([9], 7))
    board.take(A, live("ball_start", 8, scores=[1], player=1, ball=1))
    now[0] = PP.GAME_SILENT + 1
    assert (board.view()["id"], board.view()["last"]) == (A + "/7", ["9"])


def test_the_best_scores_of_one_title(records, day):                                         # noqa: F811
    assert records.of(GAME) is None
    records.heard(A, report([500, 900], 1))
    records.heard(A, report([700], 1, "Deadpool LE 1.14"))
    got = records.of(GAME)
    assert [p["score"] for p in got["today"]] == ["900", "500"] and got["champion"]["score"] == "900" and not got["champion"]["new"]
    records.heard(B, report([1000], 2))
    got = records.of(GAME)
    assert got["champion"]["new"] and got["champion"]["id"] == B + "/2/1/1000"
    assert got["champion"] == next(c for c in records.view()["champions"] if c["key"] == got["key"])


def test_the_phone_page_alone_keeps_the_scores_and_gets_them(host):                          # noqa: F811
    h = host()
    h.kept["on"] = True
    h.score_posted(A, report([500, 900]))
    assert h.live.records.any() and not h.live.on
    h.kept["on"] = False
    h.score_posted(A, report([5000], 2))
    assert h.live.records.of(GAME)["champion"]["score"] == "900"


def test_the_topper_hears_a_game_only_while_its_own_pages_are_on(host):                     # noqa: F811
    h = host()
    h.kept["on"] = True
    h.score_posted(A, report([500, 900]))
    assert h.live.records.any() and h.live.topper.games() == []
    h.live.do("turn", True)
    h.score_posted(A, report([700], 2))
    assert len(h.live.topper.games()) == 1


# ------------------------------------------------------------------------------------------------ the page's side
@pytest.fixture(scope="module")
def js(tmp_path_factory):
    at = tmp_path_factory.mktemp("phone")
    for name in ("gamemoments", "moments", "dots"):
        with open(os.path.join(CORE, name + ".js"), encoding="utf-8") as f:
            (at / (name + ".mjs")).write_text(re.sub(r'(from "\./\w+)\.js"', r'\1.mjs"', f.read()), encoding="utf-8")

    def run(code):
        (at / "t.mjs").write_text('import * as G from "./gamemoments.mjs";\nconst say = (x) => console.log(JSON.stringify(x));\n'
                                  'const g = (id, x) => ({ id, playing: true, player: 1, ball: 1, modes: [], last: [], names: [], ...x });\n' + code,
                                  encoding="utf-8")
        got = subprocess.run(["node", str(at / "t.mjs")], capture_output=True, text=True, encoding="utf-8", timeout=30)
        assert got.returncode == 0, got.stderr
        return [json.loads(line) for line in got.stdout.splitlines()]
    return run


def news(js, had, now, ms=1000):
    return js("say(G.gameNews(%s, %s, %s));" % (had, now, ms))[0]


@needs_node
def test_a_turn_a_mode_and_a_game_over(js):
    ball = {"kind": "ball", "ball": 1, "player": 2}
    assert news(js, '{ game: g("a/1") }', 'g("a/1", { player: 2 })') == [ball]
    assert news(js, '{ game: g("a/1") }', 'g("a/1", { player: 2, modes: ["X"] })') == [ball, {"kind": "mode", "name": "X"}]
    assert news(js, '{ game: g("a/1", { modes: ["X", "Y"] }) }', 'g("a/1", { modes: ["Y"] })') == []
    over = 'g("a/1", { playing: false, last: ["5", "18446744073709551615", "7"] })'
    assert news(js, '{ game: g("a/1") }', over) == [{"kind": "over", "player": 2, "score": "18446744073709551615"}]
    assert news(js, "{ game: %s }" % over, over) == []


@needs_node
def test_a_new_game_starts_with_ball_one(js):
    done = '{ game: g("a/1", { playing: false, last: ["5"] }) }'
    assert news(js, done, 'g("a/2")') == [{"kind": "ball", "ball": 1, "player": 1}]
    assert news(js, "{ game: null }", 'g("a/2")') == [{"kind": "ball", "ball": 1, "player": 1}]
    assert news(js, "{ game: null }", 'g("a/2", { ball: 3, modes: ["X"] })') == []            # the app was opened in mid-game


@needs_node
def test_what_is_no_news(js):
    over = 'g("a/1", { playing: false, last: ["5"] })'
    assert news(js, "null", over) == []                                                       # the page was just opened
    assert news(js, '{ game: g("a/1") }', over, "G.GAP + 1") == []                            # the phone was locked
    assert news(js, '{ game: g("b/1") }', over) == []                                         # another machine's game
    assert news(js, '{ game: g("a/2") }', over) == []                                         # game 2 went silent: 1 is old
    assert news(js, '{ game: g("a/1") }', 'g("a/1", { playing: false, last: ["0"] })') == []
    assert news(js, '{ game: g("a/1") }', "null") == []


@needs_node
def test_a_machine_that_only_sends_reports_has_game_overs(js):
    a, b = ('g("a/%d", { playing: false, last: ["%d"] })' % x for x in ((1, 5), (2, 9)))
    assert news(js, "{ game: %s }" % a, b) == [{"kind": "over", "player": 1, "score": "9"}]
    assert news(js, "{ game: null }", a) == [{"kind": "over", "player": 1, "score": "5"}]


@needs_node
def test_one_moment_at_a_time_and_no_stale_ones(js):
    got = js('''
const show = G.stage(), seen = []; let on = 0, most = 0;
const play = (name) => async () => { on++; most = Math.max(most, on); seen.push(name); await new Promise((d) => setTimeout(d, 15)); on--; };
const all = [show("ball", play("ball 1")), show("mode", play("mode")), show("ball", play("ball 2")), show("over", play("over")), show("land", play("land")),
  show("crown", async () => { throw new Error("x"); }).catch(() => seen.push("failed")), show("ball", play("ball 3"))];
await Promise.all(all);
say([seen, most]);
''')
    assert got == [[["ball 1", "over", "land", "ball 3", "failed"], 1]]


@needs_node
def test_the_strip_takes_the_biggest_dots(js):
    got = js('''
say(G.broken("Jet  Fighter Attack"));
const one = G.stripOf([["Ball 2 Kat"], ["Ball 2", "Kat"]], 720, 110), two = G.stripOf(G.broken("We Will Rock You Super Jackpot"), 720, 110);
const inside = (s) => s.dots.every(([x, y]) => x > 0 && x < s.cols && y > 0 && y < s.rows);
say([inside(one), inside(two), new Set(two.dots.map((d) => d[1])).size > 7]);
say([G.stripOf([["\\u0406\\u0432\\u0430\\u043d \\u4e00"]], 720, 110), G.stripOf([["x".repeat(300)]], 720, 110)]);
const p = G.panelOf([{ text: "Game over", most: 1 }, { text: "Alexandra Whitfield", most: 2 }, { text: "18,446,744,073,709,551,615", most: 2 }], 680, 1400);
say([inside(p), p.cols * p.p <= 680]);
''')
    assert got == [[["Jet Fighter Attack"], ["Jet", "Fighter Attack"], ["Jet Fighter", "Attack"]], [True, True, True], [None, None], [True, True]]


def test_every_file_the_page_loads_is_served_with_it():
    for name in ("phone.js", "phone.html"):
        with open(os.path.join(PP.STATIC, name), encoding="utf-8") as f:
            text = f.read()
        wanted = set(re.findall(r'from "\./([\w.]+)"', text)) | set(re.findall(r'(?:src|href)="/p/([\w.]+)"', text)) - {"phone.js", "phone.css"}
        assert wanted and wanted <= set(PP.SHARED)
    for name in PP.SHARED:
        with open(os.path.join(CORE, name), encoding="utf-8") as f:
            assert set(re.findall(r'^import .* from "\./([\w.]+)"', f.read(), re.M)) <= set(PP.SHARED), name
