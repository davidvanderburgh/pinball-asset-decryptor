"""PAD-2604: a challenge of the week - a mode board whose modes take turns, a week each. docs/plans/mode_boards.md has the
design. Here: the week's sums in Python and in the machine's C, the server's weeks, the card's lines and the page."""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinball_decryptor import mode_board_server as S                    # noqa: E402
from pinball_decryptor.core import weekly as W                          # noqa: E402
from pinball_decryptor.plugins import mode_boards as MB                 # noqa: E402

SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
URL = "http://192.168.1.60:8091/"
ROWS = [MB.mode("a", "SCOOP DASH", "a" * 16), MB.mode("b", "RAMP RUSH", "b" * 16), MB.mode("c", "LOOP FEVER", "c" * 16)]
SUNDAY = datetime.date(2027, 1, 3)
MONDAY = datetime.date(2027, 1, 4)


def at(day, hour=12):
    """A local time that day, in seconds."""
    return time.mktime((day.year, day.month, day.day, hour, 0, 0, 0, 0, -1))


class Clock:
    def __init__(self, day):
        self.now = at(day)

    def __call__(self):
        return self.now


@pytest.fixture
def kept(tmp_path):
    b = MB.new_weekly_board("Friday league", ROWS, URL, SUNDAY)
    inv = {n: MB.check_invite(MB.invite(b, n)) for n in ("Shop", "Basement")}
    path = str(tmp_path / "board.json")
    MB.save_board(path, b)
    clock = Clock(SUNDAY)
    return S.Boards([path], str(tmp_path / "state.json"), clock), inv, clock


def send(boards, inv, week, turn=0, points=5000, run="0123456789abcdef", **over):
    m = inv["weekly"]["modes"][turn]
    r = {"source": S.SOURCE, "v": 1, "board": inv["id"], "machine": inv["machine"], "rules": m["rules"][0],
         "week": week, "mode": m["mode"], "game": "G", "port": "g 1", "game_number": 1, "game_type": "standard", "time": 0,
         "run": run, "scores": [points + 1], "results": [{"player": 1, "points": points, "won": True, "seconds": 9}]}
    r.update(over)
    body = json.dumps({k: v for k, v in r.items() if v is not None}).encode()
    return boards.take(body, S.sign(inv[MB.SECRET], body))


# ---- the sums --------------------------------------------------------------------------------------------------------
def test_a_week_is_monday_to_sunday():
    w = W.week_of(MONDAY)
    assert W.week_of(SUNDAY) == w - 1 and W.monday(w) == MONDAY
    assert {W.week_of(MONDAY + datetime.timedelta(days=i)) for i in range(7)} == {w}
    assert W.week_at(at(SUNDAY, 23)) == w - 1 and W.week_at(at(MONDAY, 0)) == w
    assert [W.turn(w + i, w, 3) for i in (-1, 0, 1, 2, 3)] == [2, 0, 1, 2, 0]


# ---- the server ------------------------------------------------------------------------------------------------------
def test_each_week_has_its_own_scores_and_last_weeks_winner_is_kept(kept):
    boards, inv, clock = kept
    a, b = inv.values()
    w = W.week_of(SUNDAY)
    assert send(boards, a, w, points=5000)[0] == 200
    assert send(boards, b, w, points=9000)[0] == 200
    text = boards.week_text(a["id"])
    assert text == "PADWEEK1 %d|%d\ntop %d|9000|Basement|SCOOP DASH\n" % (w, clock.now, w)
    clock.now = at(MONDAY)
    row = boards.public(a["id"])
    assert row["entries"] == [] and row["week"]["last"]["machine"] == "Basement"
    assert row["week"]["number"] == w + 1 and row["week"]["from"] == "2027-01-04"
    assert send(boards, a, w + 1, 1, points=10, run="fedcba9876543210")[0] == 200
    assert boards.public(a["id"])["entries"][0]["points"] == 10             # not measured against last week's
    assert [ln.split("|")[2] for ln in boards.week_text(a["id"]).splitlines()[1:]] == ["Basement", "Shop"]


def test_what_a_weekly_board_refuses(kept):
    boards, inv, clock = kept
    a = inv["Shop"]
    w = W.week_of(SUNDAY)
    assert send(boards, a, None)[0] == 400                                  # says no week
    assert send(boards, a, w + 2, 2)[0] == 422
    assert send(boards, a, w, 1)[0] == 409                                  # another week's mode
    clock.now = at(MONDAY)
    assert send(boards, a, w, points=70)[0] == 200                          # a game that ended on Sunday night
    clock.now = at(MONDAY + datetime.timedelta(days=2))
    assert send(boards, a, w, points=90, run="fedcba9876543210")[0] == 422


def test_an_ordinary_board_has_no_week(tmp_path):
    b = MB.new_board(ROWS[0], URL)
    MB.invite(b, "Shop")
    path = str(tmp_path / "b.json")
    MB.save_board(path, b)
    boards = S.Boards([path])
    assert boards.week_text(b["id"]) is None and "week" not in boards.public(b["id"])


# ---- the board, its invite and the card's lines ------------------------------------------------------------------------
def test_the_card_gets_a_line_for_each_mode_it_has(kept):
    _boards, inv, _clock = kept
    joined = MB.join(None, inv["Shop"])
    again = MB.normal(json.loads(json.dumps(joined)))
    assert again == joined
    bid, w = inv["Shop"]["id"], W.week_of(SUNDAY)
    lines = MB.cfg_lines(joined, ROWS[:2], weekly=True)
    assert lines[0].startswith("board ") and lines[1:] == [
        "weekly %s|%d|3" % (bid, w), "weekmode %s|0|%s|SCOOP DASH" % (bid, "a" * 16), "weekmode %s|1|%s|RAMP RUSH" % (bid, "b" * 16)]
    row = MB.public(joined, ROWS[:2], True, SUNDAY)[0]
    assert row["weeks"] == [{"from": "2026-12-28", "mode": "SCOOP DASH"}, {"from": "2027-01-04", "mode": "RAMP RUSH"}]
    assert len(row["missing"]) == 1 and "LOOP FEVER" in row["missing"][0] and inv["Shop"][MB.SECRET] not in json.dumps(row)


def test_a_maker_without_weeks_says_so(kept):
    joined = MB.join(None, kept[1]["Shop"])
    assert MB.cfg_lines(joined, ROWS) == [] and MB.public(joined, ROWS)[0]["why"] == MB.WEEKLY_WHY


@pytest.mark.parametrize("rows,title", [(ROWS[:1], "x"), (ROWS * 5, "x"), (ROWS, ""),
                                        ([ROWS[0], MB.mode("d", "D", "d" * 16, "", "No.")], "x")])
def test_a_set_that_cannot_take_turns(rows, title):
    with pytest.raises(MB.BoardError):
        MB.new_weekly_board(title, rows, URL)


# ---- the machine -----------------------------------------------------------------------------------------------------
HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define FEED_HOST_MAX 96
#define FEED_PATH_MAX 160
#define WK_TOPS 4
#define WK_BIG_NAME 12
static int str_starts(const char *s, const char *p) { return !strncmp(s, p, strlen(p)); }
@PARSE@
#define MB_FMT snprintf
#include "mode_board.h"
struct wk_top { int week; long long points; char who[21], mode[40]; };
@LIFTED@
static void show(void) { printf(" %s%s", mb.b[0].mode[0] ? mb.b[0].mode : "-", mb_week_waits("scoop dash") ? "+" : ""); }
int main(int argc, char **argv)
{
    static char line[4096], body[MB_JSON_MAX];
    long long scores[4] = { 5, 0, 0, 0 };
    char id[33], t[48];
    struct wk_top top[WK_TOPS];
    FILE *f = fopen(argv[1], "rb");
    int y, m, d, w, turn, bad = 0, n = 0;
    unsigned len;
    while (fscanf(f, "%d %d %d %d %d", &y, &m, &d, &w, &turn) == 5) {
        n++;
        if (mb_week_of(mb_days(y, m, d)) != w || mb_turn(w, 2975, 5) != (unsigned)turn) bad++;
    }
    fclose(f);
    printf("days %d wrong %d\n", n, bad);
    f = fopen(argv[2], "rb");
    while (fgets(line, sizeof line, f)) {
        const char *no = str_starts(line, "board ") ? mb_line(line + 6) : str_starts(line, "weekly ") ? mb_weekly_line(line + 7)
                         : mb_weekmode_line(line + 9);
        printf("line %s\n", no ? no : "kept");
    }
    fclose(f);
    w = atoi(argv[4]);
    mb_new_game();
    printf("week");
    show();
    printf(" %d", mb_note("SCOOP DASH", 1, 5, 0, 1) + mb_note("", 1, 5, 0, 1));     /* no week: nothing counts */
    mb_week_set(w); show();
    printf(" %d", mb_note("SCOOP DASH", 1, 5, 0, 1));
    mb_game_id(id, "seed", 4);
    mb_json(body, sizeof body, 0, "G", "p", 1, "standard", 0l, id, 1, scores);
    mb_week_set(w + 1); show();
    printf(" %d", mb_played(0));                                                     /* last week's run is dropped */
    mb_week_set(w + 2); show();
    mb_week_set(0); show();
    printf("\nbody %s\n", body);
    f = fopen(argv[3], "rb");
    len = (unsigned)fread(line, 1, sizeof line - 1, f);
    fclose(f);
    memset(top, 0, sizeof top);
    printf("read %ld", wk_read(line, len, top));
    for (n = 0; n < WK_TOPS; n++) if (top[n].week) printf(" [%d %lld %s/%s]", top[n].week, top[n].points, top[n].who, top[n].mode);
    printf("\nbad %ld %ld\n", wk_read("PADWEEK1 x|1\n", 13, top), wk_read("<html>", 6, top));
    wk_title(t, sizeof t, "SCOOP DASH", 27); printf("title %s", t);
    wk_title(t, sizeof t, "THE LONG RAMP RUSH", 27); printf(";%s", t);
    wk_title(t, sizeof t, "THE LONG RAMP RUSH OF DOOM", 27); printf(";%s\n", t);
    printf("big");
    for (n = 0; n < 6; n++) {
        static const char *const who[] = { "MICK'S BASEMENT ARCA", "SHOP", "DAVES ARCADE", "DAVES ARCADE BAR", "THELONGESTNAMEOFALL", "A LONGESTNAMEOF" };
        wk_big_name(t, who[n]); printf(" [%s]", t);
    }
    printf("\n");
    return 0;
}
'''


def _lift(src, name):
    """A static function of the runtime, whole."""
    start = re.search(r"^static [a-z ]+\b%s\(" % name, src, re.M).start()
    return src[start:src.index("\n}\n", start) + 3]


def test_the_machine_has_the_same_weeks_and_reads_the_server(kept, tmp_path):
    cc = shutil.which("gcc")
    if not cc or os.name == "nt":
        pytest.skip("needs gcc")
    with open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8") as f:
        src = f.read()
    (tmp_path / "h.c").write_text(HARNESS.replace("@PARSE@", _lift(src, "feed_parse_url")).replace("@LIFTED@", "\n".join(
        _lift(src, n) for n in ("wk_words", "wk_number", "wk_top_read", "wk_read", "wk_title", "wk_big_name"))), encoding="utf-8")
    subprocess.run([cc, "-Wall", "-Werror", "-Wno-unused-function", "-fsanitize=address,undefined", "-I", SDK,
                    "-o", str(tmp_path / "h"), str(tmp_path / "h.c")], check=True)
    day, last = datetime.date(2024, 1, 1), datetime.date(2045, 1, 1)
    with open(tmp_path / "days", "w") as f:
        while day < last:
            w = W.week_of(day)
            f.write("%d %d %d %d %d\n" % (day.year, day.month, day.day, w, W.turn(w, 2975, 5)))
            day += datetime.timedelta(days=1)
    boards, inv, clock = kept
    a, w = inv["Shop"], W.week_of(SUNDAY)
    lines = MB.cfg_lines(MB.join(None, a), ROWS[:2], weekly=True)
    lines += ["weekmode %s|7|%s|X" % (a["id"], "a" * 16), "weekly %s|5|2" % ("0" * 16)]
    (tmp_path / "cfg").write_text("".join(ln + "\n" for ln in lines), encoding="utf-8")
    send(boards, a, w, points=1234567, machine="Shop")
    (tmp_path / "week.txt").write_text(boards.week_text(a["id"]) + "top %d|5|dave's  Caf\u00e9 of many letters|m\n" % (w + 1),
                                       encoding="utf-8")
    out = subprocess.run([str(tmp_path / "h"), str(tmp_path / "days"), str(tmp_path / "cfg"), str(tmp_path / "week.txt"),
                          str(w)], check=True, capture_output=True).stdout.decode("utf-8").splitlines()
    assert out[0] == "days 7671 wrong 0"
    assert out[1:7] == ["line kept"] * 4 + ["line the line is not one the app writes", "line its board is not on the line before"]
    # no week: none; this week's; the other's week (the first waits); a week whose mode this machine has not; no week again
    assert out[7] == "week - 0 SCOOP DASH 1 RAMP RUSH+ 0 -+ -"
    body = json.loads(out[8][5:])
    assert body["week"] == w and body["mode"] == "SCOOP DASH" and body["rules"] == "a" * 16
    raw = out[8][5:].encode()
    assert boards.take(raw, S.sign(a[MB.SECRET], raw))[0] in (200, 202)
    assert out[9] == "read %d [%d 1234567 SHOP/SCOOP DASH] [%d 5 DAVE'S  CAF OF MANY/M]" % (clock.now, w, w + 1)
    assert out[10] == "bad 0 0"
    assert out[11] == "title THIS WEEK: SCOOP DASH;WEEKLY: THE LONG RAMP RUSH;WEEKLY: THE LONG RAMP RUSH"
    # Bond's page draws a name as big as initials: 12 letters, cut at a word where there is one
    assert out[12] == "big [MICK'S] [SHOP] [DAVES ARCADE] [DAVES ARCADE] [THELONGESTNA] [A LONGESTNAM]"


def test_the_machines_limit_is_the_servers():
    with open(os.path.join(SDK, "mode_board.h"), encoding="utf-8") as f:
        assert "#define MB_WEEK_MODES %d " % MB.WEEK_MODES_MAX in f.read()


# ---- the page --------------------------------------------------------------------------------------------------------
class Page:
    """The Mode boards card with a project's modes given."""

    def __init__(self, weekly=True):
        from pinball_decryptor.webui.tabs.network_boards import BoardsCard

        class Card(BoardsCard):
            kept = {"boards": []}

            def _boards_at(self):
                self._boards_weekly = weekly
                return (lambda: self.kept), (lambda s: setattr(self, "kept", s)), (lambda: ROWS)

            def set(self, **kw):
                self.said = kw["boards"]

            def _publish_feed(self):
                pass

            refresh_subs = _publish_feed

        self.card = Card()


def test_the_page_makes_and_joins_a_weekly_board(tmp_path):
    path, inv = str(tmp_path / "b.json"), str(tmp_path / "i.json")
    c = Page().card
    c._publish_boards()
    assert c.said["weekly"]["modes"] == [m["name"] for m in ROWS] and c.said["weekly"]["max"] == 12
    assert not c.boards_start_week("League", ["SCOOP DASH"], URL, path)
    assert c.said["kind"] == "err" and not os.path.exists(path)
    assert c.boards_start_week("League", ["RAMP RUSH", "SCOOP DASH"], URL, path)
    assert [t["mode"] for t in c.said["own"]["weeks"]] == ["RAMP RUSH", "SCOOP DASH"]
    assert c.boards_invite("Shop", inv) and c.boards_join(inv)
    assert c.said["joined"][0]["weeks"][0]["mode"] == "RAMP RUSH" and c.said["joined"][0]["ok"]
    other = Page(weekly=False).card
    other._publish_boards()
    assert other.said["weekly"] is None and not other.boards_join(inv) and MB.WEEKLY_WHY in other.said["note"]
