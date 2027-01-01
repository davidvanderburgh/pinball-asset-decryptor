"""PAD-2725: a duel drawn as a race. What a machine's score feed says of its duel (the runtime's own C), what the app makes
of two machines' posts (core/duel_race.py), and what the page draws (static/js/core/duelrace.js, run in node)."""
import json
import os
import re
import shutil
import subprocess

import pytest

from pinball_decryptor.core import phone_page as PP
from tests import test_spike2_mode_roster as R

SDK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu", "modes", "sdk")
A, B, GAME = "192.168.1.31", "192.168.1.32", "Godzilla LE 1.17"
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

# ------------------------------------------------------------------------------------------------ the machine's side
MAIN = r"""
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define DU_NAME 24
enum { DU_IDLE, DU_OPEN, DU_ON, DU_FINAL };
enum { DU_EV_NONE, DU_EV_ON, DU_EV_THEIRS, DU_EV_RESULT, DU_EV_LEFT, DU_EV_QUIT };
struct mate { uint64_t id, score; unsigned game, ball; char name[DU_NAME]; };
struct duel_net { uint64_t id, score, last_mine, last_theirs; unsigned game, ball; int state, told, theirs; char name[DU_NAME];
                  struct mate rival; };
@POST@
static struct { struct duel_net net; struct duel_post post; } duel;
static void du_copy(char *to, const char *from, unsigned cap) { snprintf(to, cap, "%s", from); }
static unsigned long clock_ms = 5000;
static unsigned long pm_ms(void) { return clock_ms; }
static void live_duel(void);
@FNS@
static void live_duel(void) { char b[384]; duel_json(b, sizeof b); printf("{%s}\n", b); }
static void carried(void) { char b[384]; duel_json(b, sizeof b); }        /* a score of my own took it along */
static void pair(unsigned game)
{
    struct duel_net *n = &duel.net;
    n->id = 0x00ab; n->game = game; n->score = 10; n->ball = 1; n->state = DU_ON; n->told = 1; n->theirs = 0;
    strcpy(n->name, "GARAGE");
    n->rival.id = 0xffffffffffffffffull; n->rival.game = 9; n->rival.score = 20; n->rival.ball = 1;
    strcpy(n->rival.name, "DEN");
    duel_post_event(DU_EV_ON);
}
int main(void)
{
    struct duel_net *n = &duel.net;
    struct duel_post big;
    char b[384];
    printf("%u\n", duel_json_of(b, sizeof b, &duel.post));             /* no duel: nothing */
    memset(&big, 0, sizeof big);
    big.state = "lost"; big.id = big.his_id = big.score = big.his_score = ~0ull;
    big.game = big.his_game = ~0u; big.ball = big.his_ball = 255;
    memset(big.name, 'W', DU_NAME - 1); memset(big.his_name, 'W', DU_NAME - 1);
    printf("%u\n", duel_json_of(b, sizeof b, &big));
    pair(4);
    n->rival.score = 30; clock_ms += 400; duel_post_tick(clock_ms);      /* too soon after the last */
    clock_ms += 700; duel_post_tick(clock_ms);
    clock_ms += 5000; duel_post_tick(clock_ms);                          /* nothing new */
    n->rival.score = 31; duel_post_look(); carried(); clock_ms += 5000; duel_post_tick(clock_ms);
    n->state = DU_FINAL; n->score = 77; duel_post_tick(clock_ms);        /* my end: at once */
    n->last_mine = 77; n->last_theirs = 90; n->state = DU_IDLE; n->told = 0; duel_post_event(DU_EV_RESULT);
    duel_post_tick(clock_ms + 9000);
    printf("%u\n", duel_json_of(b, sizeof b, &duel.post) > 0);          /* said until the next game */
    duel_new_game();
    printf("%u\n", duel_json_of(b, sizeof b, &duel.post));
    pair(5); n->last_mine = 10; n->last_theirs = 20; duel_post_event(DU_EV_LEFT);
    duel_new_game(); pair(6); duel_post_event(DU_EV_QUIT);
    return 0;
}
"""


@pytest.fixture(scope="module")
def said(tmp_path_factory):
    with open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8") as f:
        src = f.read()
    at = src.index("struct duel_post {")
    post = src[at:src.index("} post;", at)] + "};"
    fns = "\n".join(R._lift(src, sig) for sig in (
        "static int feed_fmt(char *b, unsigned long cap, const char *f, ...)",
        "static unsigned duel_json_of(char *out, unsigned cap, const struct duel_post *p)",
        "static void duel_json(char *out, unsigned cap)\n{", "static void duel_new_game(void) {",
        "static void duel_post_look(void)", "static void duel_post_event(int ev)", "static void duel_post_tick(unsigned long now)"))
    return R._host_run(tmp_path_factory.mktemp("duel"), MAIN.replace("@POST@", post).replace("@FNS@", fns)).splitlines()


def test_the_machine_says_its_duel(said):
    assert said[0] == "0" and 0 < int(said[1]) < 340                     # what LIVE_JSON_MAX has room for (test_pad1575)
    docs = [json.loads(line)["duel"] for line in said if line.startswith("{")]
    assert docs[0] == {"id": "00000000000000ab", "game": 4, "name": "GARAGE", "score": 10, "ball": 1, "over": False, "state": "on",
                       "rival": {"id": "f" * 16, "game": 9, "name": "DEN", "score": 20, "ball": 1, "over": False}}
    assert [(d["state"], d["score"], d["rival"]["score"]) for d in docs] == [
        ("on", 10, 20), ("on", 10, 30), ("over", 77, 31), ("lost", 77, 90), ("on", 10, 20), ("left", 10, 20), ("on", 10, 20),
        ("quit", 0 + 10, 20)]
    assert docs[3]["over"] and docs[3]["rival"]["over"]
    assert [line for line in said if not line.startswith("{")][2:] == ["1", "0"]


# ------------------------------------------------------------------------------------------------ the app's side
class Duel:
    """Two machines' posts of one duel, to a ScoreBoard with a clock."""

    def __init__(self, names=("GARAGE", "DEN")):
        self.now = [1000.0]
        self.board = PP.ScoreBoard(clock=lambda: self.now[0])
        self.names, self.score, self.ball, self.over = names, [0, 0], [1, 1], [False, False]

    def side(self, i):
        return {"id": "%016x" % (10 + i), "game": 5 + i, "name": self.names[i], "score": self.score[i], "ball": self.ball[i],
                "over": self.over[i]}

    def post(self, i, event, state="on", number=None, duel=True, **more):
        doc = {"source": "PAD score feed", "event": event, "game": GAME, "game_number": number or 5 + i, "players": 1,
               "scores": [self.score[i]], "player": 1, "ball": self.ball[i], **more}
        if duel:
            doc["duel"] = dict(self.side(i), state=state, rival=self.side(1 - i))
        return self.board.take((A, B)[i], doc)

    def one(self):
        got = self.board.duels()
        assert len(got) == 1
        return got[0]


def test_two_machines_make_one_race():
    d = Duel()
    d.post(0, "duel"), d.post(1, "duel")
    d.score = [5_000, 0]
    d.post(0, "score")
    d.score = [5_000, 18446744073709551615]
    d.post(1, "score")
    r = d.one()
    assert (r["state"], r["winner"], sorted(r["machines"])) == ("on", None, [A, B])
    assert [(s["name"], s["score"], s["ticks"]) for s in r["sides"]] == [("GARAGE", "5000", []), ("DEN", "18446744073709551615", [])]
    d.score, d.ball = [9_000, 18446744073709551615], [2, 1]
    d.post(0, "ball_start")
    assert d.one()["sides"][0]["ticks"] == ["9000"]


def test_a_late_post_never_takes_a_score_back():
    d = Duel()
    d.score = [900, 100]
    d.post(0, "score")
    d.score = [700, 100]
    d.post(1, "score")
    assert d.one()["sides"][0]["score"] == "900"


def test_one_machine_is_enough_and_names_the_winner():
    d = Duel()
    d.post(0, "game_start")
    d.score, d.over = [10, 40], [True, False]
    d.post(0, "game_end", "over")
    assert d.one()["state"] == "on" and d.one()["sides"][0]["over"]
    d.score, d.over = [10, 50], [True, True]
    d.post(0, "duel", "lost")
    r = d.one()
    assert (r["state"], r["winner"], r["machines"], r["sides"][1]["score"]) == ("won", 1, [A], "50")


def test_the_result_after_the_end_does_not_bring_the_game_back():
    d = Duel()
    d.post(0, "game_start")
    d.over, d.score = [True, True], [10, 5]
    d.post(0, "game_end", "over")
    before = d.board.all()
    assert d.post(0, "duel", "won") is True
    assert d.board.all() == before and not before[0]["playing"]
    assert d.one()["winner"] == 0


def test_level_at_the_end_is_a_tie():
    d = Duel()
    d.post(0, "duel")
    d.score, d.over = [70, 70], [True, True]
    d.post(0, "duel", "tied")
    assert (d.one()["state"], d.one()["winner"]) == ("tied", None)


@pytest.mark.parametrize("state, left", [("left", 1), ("quit", 0)])
def test_a_machine_that_goes_ends_it_without_a_winner(state, left):
    d = Duel()
    d.post(0, "duel"), d.post(0, "duel", state)
    assert (d.one()["state"], d.one()["left"], d.one()["winner"]) == ("left", left, None)
    d.now[0] += 9
    assert d.board.duels() == []


def test_a_whole_duel_two_emulated_machines_played():
    """Their own posts as the app got them: 6,606,920 against 3,243,620, and the lead changes on the way."""
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "pad2725_duel.jsonl"), encoding="utf-8") as f:
        posts = [json.loads(line) for line in f if line.strip()]
    now = [0.0]
    board, leads = PP.ScoreBoard(clock=lambda: now[0]), []
    for at, source, doc in posts:
        now[0] = at
        board.take(source, doc)
        for r in board.duels():
            score = {s["name"]: int(s["score"]) for s in r["sides"]}
            if len(set(score.values())) == 2 and leads[-1:] != [max(score, key=score.get)]:
                leads.append(max(score, key=score.get))
    (r,) = board.duels()
    assert (r["state"], r["sides"][r["winner"]]["name"]) == ("won", "DEN")
    assert sorted((s["name"], s["score"], len(s["ticks"])) for s in r["sides"]) == [("DEN", "6606920", 2), ("GARAGE", "3243620", 2)]
    assert len(leads) >= 3 and leads[-1] == "DEN"


def test_the_next_game_takes_a_finished_race_away_and_a_lost_start_does_too():
    for event in ("game_start", "score"):
        d = Duel()
        d.post(0, "duel")
        d.over = [True, True]
        d.post(0, "duel", "tied")
        d.post(0, event, number=6, duel=False)
        assert d.board.duels() == []


def test_a_race_nobody_tells_about_goes():
    d = Duel()
    d.post(0, "duel")
    d.now[0] += 21 * 60
    assert d.board.duels() == []


@pytest.mark.parametrize("bad", [None, 7, {}, {"id": "x"}, {"id": "a" * 16, "game": 1, "score": -1, "ball": 1},
                                 {"id": "a" * 16, "game": True, "score": 1, "ball": 1}])
def test_what_is_not_a_duel_draws_nothing(bad):
    d = Duel()
    good = dict(d.side(0), state="on", rival=d.side(1))
    for duel in (bad, dict(good, rival=bad), dict(good, state="huh"), dict(good, rival=d.side(0)), dict(good, state="won")):
        d.board.take(A, {"source": "PAD score feed", "event": "score", "game": GAME, "game_number": 5, "scores": [1], "duel": duel})
        assert d.board.duels() == []
    d.names = ("<b>", "DEN")
    d.post(0, "duel")
    assert d.one()["sides"][0]["name"] == ""                             # only what a display can show


def test_two_cards_with_one_name_are_numbered():
    d = Duel(("PAD", "PAD"))
    d.post(0, "duel")
    assert [s["name"] for s in d.one()["sides"]] == ["", ""]


# ------------------------------------------------------------------------------------------------ the page's side
CORE = os.path.join(PP.LIVE, "..", "js", "core")


@pytest.fixture(scope="module")
def js(tmp_path_factory):
    at = tmp_path_factory.mktemp("race")
    for name in ("duelrace.js", "moments.js", "dots.js"):
        with open(os.path.join(CORE, name), encoding="utf-8") as f:
            text = re.sub(r'"\./(\w+)\.js"', r'"./\1.mjs"', f.read())
        (at / name.replace(".js", ".mjs")).write_text(text, encoding="utf-8")
    start = """import * as D from "./duelrace.mjs";
const say = (x) => console.log(JSON.stringify(x, (k, v) => typeof v === "bigint" ? String(v) : v));
const t = (s, ...v) => { let i = 0; return s.replace(/\\{\\}/g, () => v[i++]); }, dg = (s) => BigInt(s).toLocaleString("en");
const race = (a, b, more = {}) => ({id: "x", game: "Godzilla", state: "on", winner: null, left: null, machines: [],
  sides: [a, b].map((score, i) => ({name: ["GARAGE", "DEN"][i], score, ball: 2, over: false, ticks: []})), ...more});
const now = (r, more = {}) => ({scores: r.sides.map((s) => BigInt(s.score)), top: D.ceiling(r.sides.map((s) => s.score)),
  places: D.onTop(r) ? [1, 0] : [0, 1], front: D.onTop(r), arrow: true, hide: null, ...more});
"""

    def run(code):
        (at / "t.mjs").write_text(start + code, encoding="utf-8")
        got = subprocess.run(["node", str(at / "t.mjs")], capture_output=True, text=True, encoding="utf-8", timeout=30)
        assert got.returncode == 0, got.stderr
        return [json.loads(line) for line in got.stdout.splitlines()]
    return run


@needs_node
def test_who_leads_what_is_said_and_how_far_the_bars_go(js):
    assert js("""say([D.leader(race("5", "5")), D.leader(race("18446744073709551615", "18446744073709551614")), D.leader(race("1", "2"))]);
say([D.onTop(race("5", "5"), 1), D.onTop(race("6", "5"), 1)]);
say([race("1", "2"), race("2", "2"), race("1", "2", {state: "won", winner: 1}), race("2", "2", {state: "tied"}),
  race("1", "2", {state: "left", left: 0})].map((r) => D.saying(r, t)));
say([["0", "0"], ["900", "0"], ["950", "0"], ["39850120", "1"], ["18446744073709551615", "0"]].map(D.ceiling));
say([[0, 1], [0.5, 1]].map(([k]) => D.between(0n, 1000n, k)).concat(D.between(3n, 18446744073709551615n, 1)));""") == [
        [None, 0, 1], [1, 0], ["DEN leads", "Scores level", "DEN wins", "A tie", "GARAGE left"],
        [1000, 1000, 2000, 50000000, 50000000000000000000], ["0", "500", "18446744073709551615"]]


@needs_node
def test_the_winner_is_shown_once_and_only_to_who_saw_the_race(js):
    assert js("""const on = race("1", "2"), won = race("1", "2", {state: "won", winner: 1});
say([D.finished(null, won), D.finished(on, won), D.finished(won, won), D.finished({...on, id: "y"}, won), D.finished(on, {...on, state: "left", left: 1})]);
""") == [[False, True, False, False, False]]


@needs_node
def test_everything_fits_the_display_at_every_size(js):
    """Names of 23 letters and scores of 20 figures too: no two words touch, and nothing is cut."""
    got = js("""for (const long of [false, true]) for (const [w, h] of [[2370, 930], [1180, 480], [790, 260], [560, 300], [362, 480], [200, 60]]) {
  const r = long ? race("18446744073709551615", "18446744073709551614") : race("48211340", "61000120");
  if (long) r.sides.forEach((s) => { s.name = "W".repeat(23); });
  const g = D.plan(r, t, dg, w, h);
  if (!g) { say([long, w, null]); continue; }
  const f = D.frame(r, g, now(r), t, dg);
  say([long, w, g.cols * g.p <= w && g.rows * g.p <= h, f.words.every((x) => x.who[0] + x.who[2] < x.score[0] && x.score[0] + x.score[2] <= g.cols),
    [0, 1].map((i) => D.laneAt(g, i) + 19 + g.bar < g.rows)]);
}""")
    assert [x for x in got if x[2] is not None and x[2:] != [True, True, [True, True]]] == []
    assert [x[1] for x in got if not x[0] and x[2]] == [2370, 1180, 790, 560, 362]


@needs_node
def test_bars_and_ball_notches_are_where_the_scores_are(js):
    bars = js("""const r = race("25000000", "40000000");
r.sides[1].ticks = ["20000000"];
const g = D.plan(r, t, dg, 790, 300), f = D.frame(r, g, now(r), t, dg);
const row = (i) => { const y = D.laneAt(g, i) + 19 + 2; return [...f.dots.slice(y * g.cols + 4, (y + 1) * g.cols - 4)]; };
say([row(0), row(1)]);""")[0]
    wide = len(bars[0])
    assert sum(1 for v in bars[0] if v) == round(wide * 0.8) - 1 and bars[0][round(wide * 0.4)] == 0       # of 50 million
    assert sum(1 for v in bars[1] if v) == round(wide * 0.5)
    assert set(bars[0]) == {0, 3} and set(bars[1]) == {0, 2}                                                # the leader is brighter


@needs_node
def test_the_new_leader_passes_in_front(js):
    got = js("""const r = race("1", "2"), g = D.plan(r, t, dg, 790, 300);
say([0, 0.25, 0.5, 0.75, 1].map((k) => { const f = D.frame(r, g, now(r, {places: [k, 1 - k]}), t, dg); return f.words.map((w) => w.who[1]); }));
const half = D.frame(r, g, now(r, {places: [0.5, 0.5]}), t, dg).dots, alone = D.frame(race("1", "2"), g, now(r, {places: [3, 0.5]}), t, dg).dots;
const y = D.laneAt(g, 0.5); say(half.slice(y * g.cols, (y + 7) * g.cols).join() === alone.slice(y * g.cols, (y + 7) * g.cols).join());""")
    garage, den = zip(*got[0])
    assert list(garage) == sorted(garage) and list(den) == sorted(den, reverse=True) and garage[0] == den[-1]
    assert got[1] is True


@needs_node
def test_a_letter_without_dots_is_left_to_plain_words(js):
    assert js("""say(D.plan(race("1", "2"), (s) => "決" + s, dg, 800, 300));""") == [None]


def test_the_words_of_the_race_are_all_translated():
    with open(os.path.join(CORE, "duelrace.js"), encoding="utf-8") as f:
        assert set(re.findall(r'\bt\("((?:[^"\\]|\\.)*)"', f.read())) == set(PP.RACE_TEXT)
