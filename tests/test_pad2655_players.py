"""PAD-2655: the Players list: a saved name brings its handicap to the machine (core/players.py, core/player_names.py,
core/phone_page.py and webui/phone_host.py)."""
import json
import types

import pytest

from pinball_decryptor.core import player_names as PN, players as P
from pinball_decryptor.webui import phone_host
from tests import test_pad2467_names_runtime as NR, test_spike2_mode_roster as R
from tests.test_pad2292_phone_page import _ask, served         # noqa: F401 - the fixture
from tests.test_pad2608_live_pages import host                 # noqa: F401 - the fixture


def _store(tmp_path, first=(), now=lambda: 1000):
    return P.Players(str(tmp_path / "players.json"), first, now)


def _id(store, name):
    return next(e["id"] for e in store.all() if e["name"] == name)


def test_the_list_is_there_after_a_restart(tmp_path):
    s = _store(tmp_path, ["Ann", "", " Bob  Lee "])
    assert [(e["name"], e["level"]) for e in s.all()] == [("Ann", 0), ("Bob Lee", 0)]
    assert s.set_level(_id(s, "Ann"), 2) and s.set_level(_id(s, "Bob Lee"), -9)
    again = _store(tmp_path, ["Someone"])                  # the names typed before are only taken the first time
    assert again.all() == s.all() and again.levels(["ANN", "bob  lee", "Cy", ""]) == [2, -3, 0, 0]


def test_a_new_name_starts_with_no_handicap_and_is_kept_once(tmp_path):
    s = _store(tmp_path)
    assert len(s.keep(["Ann", "ann", "", "Bob"])) == 2 and s.keep(["ANN"]) == []
    assert s.add("  ") == P.NO_NAME and s.add("bob") == P.TAKEN and s.add("Cy") == ""
    s.keep(["n%d" % i for i in range(P.MOST + 5)])
    assert len(s.all()) == P.MOST and s.add("one more") == P.FULL


def test_rename_and_remove(tmp_path):
    s = _store(tmp_path, ["Ann", "Bob"])
    ann = _id(s, "Ann")
    s.set_level(ann, 2)
    assert s.rename(ann, "bob") == ("", P.TAKEN) and s.rename(ann, "") == ("", P.NO_NAME) and s.rename("nobody", "X") == ("", "")
    assert s.rename(ann, "ANN") == ("Ann", "") and s.rename(ann, "Annie") == ("ANN", "")
    assert s.level("Annie") == 2 and s.level("ann") == 2    # League night may still have the old name
    s.keep(["Ann"])
    assert s.level("Ann") == 0                              # somebody else now
    assert s.remove(ann) and not s.remove(ann) and s.level("Annie") == 0


@pytest.mark.parametrize("text", ["", "[]", "nonsense", '{"players": 5}', '{"players": [5, {"name": "Ann"}, {"id": 4, "name": "x"}]}',
                                  '{"players": [{"id": "a", "name": "\\n"}]}'])
def test_a_broken_file_is_an_empty_list(tmp_path, text):
    (tmp_path / "players.json").write_text(text, encoding="utf-8")
    s = _store(tmp_path, ["Not", "These"])
    assert s.all() == [] and s.add("Ann") == ""


def test_odd_values_in_the_file(tmp_path):
    (tmp_path / "players.json").write_text(json.dumps({"players": [
        {"id": "a", "name": "Ann", "level": 99, "since": "x", "aka": [1, "Annie"]}, {"id": "a", "name": "Twin"},
        {"id": "b", "name": "ANN"}, {"id": "c", "name": "Cy", "level": True, "aka": 5}]}), encoding="utf-8")
    assert [(e["id"], e["level"], e["since"], e["aka"]) for e in _store(tmp_path).all()] == [("a", 3, 0, ["Annie"]), ("c", 0, 0, [])]


# ------------------------------------------------------------------------------------------------ the suggestion
def _games(n, start=2000, title="Godzilla", **who):
    return [(title, start + i, [(name, score, [ball, ball, ball]) for name, (score, ball) in who.items()]) for i in range(n)]


def test_a_stronger_player_is_suggested_a_harder_game(tmp_path):
    s = _store(tmp_path, ["Ann", "Bob"])
    ann, bob = _id(s, "Ann"), _id(s, "Bob")
    apart = dict(Ann=(200, 60000), Bob=(100, 30000))
    assert P.suggest(s.all(), _games(5, **apart)) == {ann: -2, bob: 2}
    assert P.suggest(s.all(), _games(4, **apart)) == {}     # too few games
    assert P.suggest(s.all(), _games(9, Ann=(200, 60000))) == {}                            # nobody to compare with
    assert P.suggest(s.all(), _games(9, Ann=(100, 30000), Bob=(110, 31000))) == {}          # close enough
    assert P.suggest(s.all(), _games(9, Ann=(None, 30000), Bob=(None, 1000))) == {}         # no game was finished
    assert P.suggest(s.all(), _games(9, Ann=(200, 60000), Guest=(100, 30000))) == {ann: -2}


def test_only_games_with_the_level_they_have_count(tmp_path):
    s = _store(tmp_path, ["Ann", "Bob"], now=lambda: 5000)
    before = _games(9, Ann=(200, 60000), Bob=(100, 30000))
    s.set_level(_id(s, "Ann"), -2)
    s.set_level(_id(s, "Bob"), 2)
    assert P.suggest(s.all(), before) == {}
    even = _games(9, start=6000, Ann=(150, 45000), Bob=(150, 45000))
    assert P.suggest(s.all(), before + even) == {}          # it works: leave it


def test_a_suggestion_stays_in_range(tmp_path):
    s = _store(tmp_path, ["Ann", "Bob"])
    assert set(P.suggest(s.all(), _games(9, Ann=(10 ** 9, 600000), Bob=(1000, 3000))).values()) == {-3, 3}


# ------------------------------------------------------------------------------------------------ what a machine is told
def test_the_answer_without_handicaps_is_as_it_was(monkeypatch):
    book = PN.Book(["Ann", "Bob"])
    monkeypatch.setattr(book, "_want", lambda *a: None)
    assert book.answer(["Ann", "Bob"], levels=[0, 0]) == book.answer(["Ann", "Bob"]) == {
        "rev": PN.rev_of(["Ann", "Bob"]), **{k: v for k, v in book.answer(["Ann", "Bob"]).items() if k != "rev"}}
    assert "levels" not in book.answer(["Ann", "Bob"], levels=[0, 0])


def test_a_changed_handicap_is_a_new_answer(monkeypatch):
    book = PN.Book(["Ann", "Bob"])
    monkeypatch.setattr(book, "_want", lambda *a: None)
    one, two = book.answer(["Ann", "Bob"], levels=[2, -2]), book.answer(["Ann", "Bob"], levels=[1, -2])
    assert one["levels"] == [2, -2] and len({one["rev"], two["rev"], PN.rev_of(["Ann", "Bob"])}) == 3


# ------------------------------------------------------------------------------------------------ the server
def test_a_machine_says_it_takes_handicaps(served):         # noqa: F811
    hub, server = served
    seen = []
    hub.names_for = lambda address, game, plain=False, levels=False: seen.append(levels)
    post = dict(source="PAD score feed", v=1, game="Godzilla", game_number=1, players=1, player=1, ball=1, scores=[0], event="game_start")
    _ask(server, "POST", "/scores", post, X_PAD_Names="1", X_PAD_Levels="1")
    assert server.board.view()["levels"] is True
    _ask(server, "POST", "/scores", post, X_PAD_Names="1")
    assert seen == [True, False] and server.board.view()["levels"] is False


def test_a_phone_changes_a_player(served):                  # noqa: F811
    hub, server = served
    done = []
    hub.players_list = lambda: {"rev": 1, "players": []}
    hub.change_player = lambda *a: done.append(a) or ("no" if a[0] == "b" else "")
    assert _ask(server, "GET", "/p/players", key="")[0] == 403 and _ask(server, "POST", "/p/player", {"id": "a", "level": 1}, key="")[0] == 403
    assert json.loads(_ask(server, "GET", "/p/players")[1]) == {"rev": 1, "players": []}
    for body in ({"id": "a"}, {"level": 1}, {"id": "a", "level": "1"}, {"id": "a", "level": True}, {"id": "a", "remove": False},
                 {"id": "a", "level": 1, "name": "x"}, {"id": 5, "remove": True}, {"id": "a", "name": None}):
        assert _ask(server, "POST", "/p/player", body)[0] == 400
    assert done == []
    assert json.loads(_ask(server, "POST", "/p/player", {"id": "a", "level": -1})[1]) == {"ok": True, "reason": ""}
    assert json.loads(_ask(server, "POST", "/p/player", {"id": "b", "name": "Cy"})[1]) == {"ok": False, "reason": "no"}
    assert json.loads(_ask(server, "POST", "/p/player", {"id": "a", "remove": True})[1])["ok"]
    assert done == [("a", "level", -1), ("b", "name", "Cy"), ("a", "remove", True)]


def test_which_machines_give_the_handicap():
    mfr = lambda key, era="": types.SimpleNamespace(key=key, current_era=era)       # noqa: E731
    assert P.offered(mfr("stern", "spike2")) and P.offered(mfr("stern", "spike3"))
    assert all(P.offered(mfr(key)) for key in ("jjp", "pb", "bof", "spooky", "ap", "dp", "cgc"))        # PAD-2690
    assert P.offered(mfr("stern", "spike1")) and P.offered(mfr("pedretti"))                             # PAD-2736
    assert not P.offered(mfr("stern", "sam")) and not P.offered(mfr("williams")) and not P.offered(None)


# ------------------------------------------------------------------------------------------------ the app's side
def _feed(h, **headers):
    post = dict(source="PAD score feed", v=1, game="Godzilla", game_number=1, players=2, player=1, ball=1, scores=[0, 0],
                event="game_start")
    code, body, _head = _ask(h.server, "POST", "/scores", post, key="", X_PAD_Names="1", **headers)
    return json.loads(body) if code == 200 else None


def test_saved_names_bring_their_handicaps(host, monkeypatch):          # noqa: F811
    monkeypatch.setattr(PN.Book, "_want", lambda *a: None)
    h = host()
    h.turn(True)
    h._snap = dict(h._snap, levels=True, host="127.0.0.1")
    assert _feed(h, X_PAD_Levels="1") is None                           # nobody typed: the answer it always got
    h.type_names(["Ann", "Bob"])
    assert "levels" not in _feed(h, X_PAD_Levels="1")
    ids = {e["name"]: e["id"] for e in h.players.all()}
    h.change_player(ids["Ann"], "level", 2)
    h.change_player(ids["Bob"], "level", -2)
    assert _feed(h, X_PAD_Levels="1")["levels"] == [2, -2]
    assert "levels" not in _feed(h)                                     # a card without Handicap per player
    game = h.server.board.view("127.0.0.1")
    assert h._names_state(game, str)["note"] == phone_host.NO_HANDICAP
    h.change_player(ids["Ann"], "name", "Annie")
    assert h.book.typed == ["Annie", "Bob"] and _feed(h, X_PAD_Levels="1")["levels"] == [2, -2]
    again = host()
    assert [(e["name"], e["level"]) for e in again.players.all()] == [("Annie", 2), ("Bob", -2)]


def test_the_phones_read_the_list_when_it_changed(host):                # noqa: F811
    h = host()
    was = h.players_list()["rev"]
    h.publish_players()
    assert h.players_list() == {"rev": was, "players": []}
    assert h.add_player("Ann") == "" and h.add_player("ann") == P.TAKEN
    got = h.players_list()
    assert got["rev"] != was and [(e["name"], e["level"], e["thumb"]) for e in got["players"]] == [("Ann", 0, "")]


# ------------------------------------------------------------------------------------------------ the machine's reader
MAIN = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define NM_NAME_MAX 100
#define NM_VOICE_MAX 48
@RANKS@
@FNS@
static int rd(const char *s, unsigned n, struct nm_set *o)
{
    char *c = malloc(n ? n : 1);
    int r;
    memcpy(c, s, n);
    r = nm_read(c, n, o);
    free(c);
    return r;
}
static void show(const char *levels)
{
    char b[600];
    struct nm_set o;
    int r;
    snprintf(b, sizeof b, "{\"rev\":7,\"names\":[\"Ann\",\"Bob\"],\"levels\":%s}", levels);
    r = rd(b, (unsigned)strlen(b), &o);
    printf("%d %d %d %d %d\n", r, r ? o.level[0] : 0, r ? o.level[1] : 0, r ? o.level[2] : 0, r ? o.level[3] : 0);
}
int main(void)
{
    static const char GOOD[] = "{\"rev\":7,\"names\":[\"Ann\",\"Bob\"],\"levels\":[2,-2, 0 ,3]}", odd[] = "{}[]\",:-0123 \377";
    char b[200];
    char names[3][16] = {"standard", "competition", "team"};
    struct nm_set o;
    unsigned i, k, n;
    show("[2,-2]"); show("[ -3 , 3 , 1 , -1 ]"); show("[9,-9,4000000000,-99999999999]"); show("[]"); show("null"); show("5");
    show("[1,2,3,1,2,3]"); show("[\"x\",2]"); show("[1.5,2]"); show("[-,2]"); show("[null,[1],{\"a\":3},2]"); show("[1,2");
    srand(2655);
    for (i = 0; i < 300000; i++) {
        n = sizeof GOOD - 1;
        memcpy(b, GOOD, n);
        for (k = 1u + (unsigned)rand() % 4u; k--; )
            b[(unsigned)rand() % n] = rand() & 1 ? odd[(unsigned)rand() % (sizeof odd - 1)] : (char)rand();
        n -= (unsigned)rand() % 4u;
        if (!rd(b, n, &o)) continue;
        for (k = 0; k < 4; k++) if (o.level[k] < -3 || o.level[k] > 3) { printf("out of range\n"); return 1; }
    }
    printf("ranked %d %d %d %d\n", nm_ranked(FEED_RANK_STANDARD, names, 3), nm_ranked(FEED_RANK_CHALLENGE, names, 3),
           nm_ranked(FEED_TYPES + 1 - 1, names, 3), nm_ranked(FEED_TYPES + 1 - 2, names, 3));
    return 0;
}
"""


def test_the_machine_reads_the_handicaps(tmp_path):
    import re
    src = NR.RUNTIME.read_text(encoding="utf-8")
    i = src.index("struct nm_set {")
    fns = "\n".join([src[i:src.index("};", i) + 2]] + [R._lift(src, sig) for sig in (
        "static int str_eq(const char *a, const char *b)", "static int str_starts(const char *s, const char *prefix)\n{",
        "static const char *nm_ws(const char *p, const char *end)",
        "static const char *nm_str(const char *p, const char *end, char *out, unsigned cap)",
        "static const char *nm_skip(const char *p, const char *end)",
        "static const char *nm_list(const char *p, const char *end, char out[4][NM_NAME_MAX])",
        "static const char *nm_levels(const char *p, const char *end, signed char out[4])\n{",
        "static int nm_read(const char *body, unsigned len, struct nm_set *o)",
        "static int nm_ranked(int rank, char (*names)[16], unsigned n)")])
    ranks = re.findall(r"^#define (?:FEED_TYPES|FEED_RANK_STANDARD|FEED_RANK_CHALLENGE) .*$", src, re.M)
    main = MAIN.replace("@FNS@", fns).replace("@RANKS@", "\n".join(ranks))
    out = R._host_run(tmp_path, main, flags=("-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=undefined"))
    assert out.splitlines() == ["1 2 -2 0 0", "1 -3 3 1 -1", "1 3 -3 3 -3", "1 0 0 0 0", "1 0 0 0 0", "1 0 0 0 0", "1 1 2 3 1",
                                "1 0 2 0 0", "1 0 2 0 0", "1 0 2 0 0", "1 0 0 0 2", "0 0 0 0 0", "ranked 0 1 1 0"]


# ------------------------------------------------------------------------------------------------ the levels, before Start
EARLY = r"""
#include <stdio.h>
#include <stdarg.h>
#include <string.h>
#include <errno.h>
#include <stdlib.h>
#define NM_NAME_MAX 100
#define NM_VOICE_MAX 48
#define NM_TURN_MS 4000
#define LIVE_TIMEOUT_MS 1500ul
enum { FEED_IDLE, FEED_CONNECTING, FEED_SENDING, FEED_READING };
#define FEED_EINPROGRESS EINPROGRESS
#define FEED_EALREADY EALREADY
#define FEED_EINTR EINTR
#define FEED_EISCONN EISCONN
#define FEED_EAGAIN EAGAIN
@SET@
static struct {
    int on;
    struct nm_set s;
    unsigned start_seq, game;
    unsigned long start_ms, ans_ms, early_ms;
} nm = { 1 };
static struct {
    int on, nopick, game_event, open, ranked, level[5], from[5];
    unsigned game, named, own;
    unsigned long fresh_ms, rank_ms;
} hand = { 1, 0, 1 };
static struct { int port; unsigned char ip[4]; const char *host, *title; } feed = { 80, {127, 0, 0, 1}, "app", "Godzilla" };
static struct { char resp[1024]; } lv;
static unsigned long clk = 100000;
static int in_game, rank, up, asks, wrote, had;     /* up: the app 0 gone, 1 there, 2 slow */
static const char *answer = "";
static unsigned long pm_ms(void) { return clk; }
static int pm_in_game(void) { return in_game; }
static int nm_game_ranked(void) { return rank; }
static int ph_attract(int g, unsigned long now) { (void)now; return !g && !in_game; }
static unsigned ph_escape(char *o, unsigned cap, const char *s) { return (unsigned)snprintf(o, cap, "%s", s); }
static int feed_fmt(char *o, unsigned n, const char *f, ...) { va_list a; int r; va_start(a, f); r = vsnprintf(o, n, f, a); va_end(a); return r; }
static int feed_errno(void) { return errno; }
static int feed_status(const char *r, unsigned n) { return n > 11 ? atoi(r + 9) : 0; }
static void nm_voices_new(void) {}
static void hand_records(unsigned p, int l) { (void)p; (void)l; wrote++; }
static void hand_line_show(unsigned p) { (void)p; }
static int f_socket(int a, int b, int c) { (void)a; (void)b; (void)c; asks++; had = 0; return 9; }
static int f_connect(int f, const void *a, unsigned n) { (void)f; (void)a; (void)n; errno = up == 2 ? EINPROGRESS : ECONNREFUSED; return up == 1 ? 0 : -1; }
static long f_send(int f, const void *b, unsigned long n, int g) { (void)f; (void)g; if (!strstr(b, "GET /names?game=Godzilla ") || !strstr(b, "X-PAD-Levels: 1\r\n")) exit(3); return (long)n; }
static long f_read(int f, void *b, unsigned long n) { (void)f; (void)n; if (had++) return 0; strcpy(b, answer); return (long)strlen(answer); }
static int f_close(int f) { (void)f; return 0; }
#define socket f_socket
#define connect f_connect
#define send f_send
#define read f_read
#define close f_close
#define say(...) (void)0
@FNS@
static void wait_ms(unsigned long ms) { while (ms >= 16) { clk += 16; ms -= 16; nm_early_step(in_game); } }
static void app(const char *json) {
    static char b[600];
    if (json) snprintf(b, sizeof b, "HTTP/1.0 200 OK\r\nContent-Length: %u\r\n\r\n%s", (unsigned)strlen(json), json);
    else strcpy(b, "HTTP/1.0 204 No Content\r\n\r\n");
    answer = b;
}
static void lvl(const char *what) { hand_names_check(); printf("%s %d %d\n", what, hand.level[1], hand.level[2]); }
static void counted(void) {                             /* what hand_game_check and the live events do at the game's game_start */
    int k;
    hand.game++;
    for (k = 1; k <= 4; k++) hand.level[k] = hand.from[k] = 0;
    hand.named = hand.own = 0; hand.ranked = 0; hand.rank_ms = 0; hand.fresh_ms = clk | 1;
    nm.start_seq = 40 + hand.game; nm.start_ms = clk; nm.game = hand.game;
}
static void over(void) { in_game = 0; wait_ms(4000); }
#define AB "{\"rev\":7,\"names\":[\"Ann\",\"Bob\"],\"levels\":[2,-2]}"
#define BA "{\"rev\":8,\"names\":[\"Bob\",\"Ann\"],\"levels\":[-2,2]}"
int main(void)
{
    int n;
    up = 1; app(AB); wait_ms(100);
    lvl("attract");
    in_game = 1; lvl("before its game_start");
    counted(); lvl("before its answer");
    nm_answer(answer, (unsigned)strlen(answer), 200, nm.start_seq); lvl("answered");
    hand.level[2] = 1; hand.own = 4; lvl("a pick wins");
    n = asks; wait_ms(20000); printf("asked in a game %d\n", asks - n);
    over(); lvl("over");
    in_game = 1; lvl("the pick is gone");
    counted(); app(BA); lvl("names changed at Start");
    nm_answer(answer, (unsigned)strlen(answer), 200, nm.start_seq); lvl("corrected");
    over(); in_game = 1; counted(); nm_no_answer(nm.start_seq); lvl("start lost, asked before");
    over(); rank = 1; in_game = 1; counted(); lvl("ranked");
    over(); rank = 0; in_game = 1; counted(); lvl("not yet ranked");
    rank = 1; clk += 300; lvl("ranked later"); rank = 0; lvl("stays ranked");
    over(); app(0); wait_ms(4000); in_game = 1; counted(); lvl("nobody");
    over(); app(AB); wait_ms(4000); up = 0; n = asks; wait_ms(60000);
    printf("gone %d asks %s\n", asks - n, nm.s.rev ? "kept" : "forgotten");
    in_game = 1; counted(); lvl("app gone"); nm_no_answer(nm.start_seq); lvl("app gone, lost");
    up = 2; in_game = 0; n = asks; wait_ms(30000); printf("slow %s\n", asks - n >= 2 && asks - n <= 4 ? "ok" : "bad");
    up = 1; wait_ms(12000); hand.game_event = 0; hand.fresh_ms = clk | 1; in_game = 1; clk += 40; lvl("no game_start event");
    hand.on = 0; in_game = 0; n = asks; wait_ms(20000); printf("no handicaps %d\n", asks - n);
    return 0;
}
"""


def test_the_levels_are_there_before_start_is_pressed(tmp_path):
    """Godzilla read player 1's ball save and mode times as Start was pressed, before the answer to the game's start:
    their first ball was played without their handicap."""
    src = NR.RUNTIME.read_text(encoding="utf-8")
    i = src.index("struct nm_set {")
    k = src.index("#define NM_ASK_MS")
    state = src[k:src.index("} nme;", k) + 6]
    early = "\n".join(line for line in src.splitlines() if line.startswith("#define NM_EARLY_MS"))
    fns = "\n".join([early] + [R._lift(src, sig) for sig in (
        "static int str_eq(const char *a, const char *b)", "static int str_starts(const char *s, const char *prefix)\n{",
        "static void str_copy(char *", "static const char *nm_ws(const char *p, const char *end)",
        "static const char *nm_str(const char *p, const char *end, char *out, unsigned cap)",
        "static const char *nm_skip(const char *p, const char *end)",
        "static const char *nm_list(const char *p, const char *end, char out[4][NM_NAME_MAX])",
        "static const char *nm_levels(const char *p, const char *end, signed char out[4])\n{",
        "static int nm_read(const char *body, unsigned len, struct nm_set *o)",
        "static unsigned nm_body(const char *resp, unsigned len, unsigned *want)",
        "static int nm_whole(", "static void nm_forget(const char *why)", "static int nm_level(unsigned p)\n{",
        "static int nm_levels_hold(unsigned game, unsigned long since)\n{",
        "static void nm_answer(const char *resp, unsigned len, int status, unsigned seq)\n{",
        "static void nm_start_lost(void)", "static void nm_no_answer(unsigned seq)\n{", "static void hand_names_check(void)",
        "static void hand_game_gone(void)")] + [state] + [R._lift(src, sig) for sig in (
            "static void nme_close(unsigned long wait)", "static void nme_failed(void)", "static void nm_early_step(int in_game)\n{")])
    out = R._host_run(tmp_path, EARLY.replace("@SET@", src[i:src.index("};", i) + 2]).replace("@FNS@", fns),
                      flags=("-g", "-Wno-implicit-fallthrough", "-fsanitize=address,undefined", "-fno-sanitize-recover=undefined"))
    assert out.splitlines() == [
        "attract 0 0", "before its game_start 2 -2", "before its answer 2 -2", "answered 2 -2", "a pick wins 2 1",
        "asked in a game 0", "over 0 0", "the pick is gone 2 -2", "names changed at Start 2 -2", "corrected -2 2",
        "start lost, asked before -2 2", "ranked 0 0", "not yet ranked -2 2", "ranked later 0 0", "stays ranked 0 0",
        "nobody 0 0", "gone 12 asks forgotten", "app gone 0 0", "app gone, lost 0 0", "slow ok", "no game_start event 2 -2",
        "no handicaps 0"]


def test_a_machine_asks_who_plays_next_between_games(host, monkeypatch):          # noqa: F811
    monkeypatch.setattr(PN.Book, "_want", lambda *a: None)
    h = host()
    h.turn(True)
    asked = lambda **kw: _ask(h.server, "GET", "/names?game=Godzilla", key="", X_PAD_Names="1", **kw)[:2]     # noqa: E731
    assert asked(X_PAD_Levels="1")[0] == 204
    h.type_names(["Ann", "Bob"])
    h.change_player(h.players.all()[0]["id"], "level", 2)
    code, body = asked(X_PAD_Levels="1")
    assert code == 200 and json.loads(body) == _feed(h, X_PAD_Levels="1")        # the very answer its game's start gets
    assert "levels" not in json.loads(asked()[1])
