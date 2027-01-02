"""PAD-2829: "use saved progress?" at each player's first ball. The runtime's own functions (pad_mode_runtime.c "USE IT OR
NOT") are lifted and played through whole games; the tick, the generated mode and its place in the builds are tested
directly. The machine's side is proven in the emulator (scripts/proof_pad2829_rig.py)."""
import json
import os
import pathlib
import re

import pytest

from pinball_decryptor.plugins.stern import code_modes as CM
from pinball_decryptor.plugins.stern import mode_menus as MN
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import mode_tryit as MT
from pinball_decryptor.plugins.stern import mode_write as MW
from pinball_decryptor.plugins.stern import saved_progress as SP
from pinball_decryptor.plugins.stern import saved_question as SQ
from pinball_decryptor.webui import write_settings as WS
from tests import test_spike2_mode_roster as R

REPO = pathlib.Path(__file__).resolve().parents[1]
SDK = REPO / "tools" / "spike2_emu" / "modes" / "sdk"
RUNTIME = SDK / "pad_mode_runtime.c"

FNS = ("static int sv_key_ok(const char *k)",
       "static int sv_line_is(const char *b, long i, long e, const char *owner, const char *key)",
       "static int sv_get_in(const char *b, long n, const char *owner, const char *key, long long *v)",
       "static long sv_put_in(char *b, long n, long cap, const char *owner, const char *key, long long v)",
       "static int sv_has(const char *b, long n, const char *owner)",
       "static int sv_take_line(char *b, long *n, const char *owner, char *key, long long *v)",
       "static int sv_store(const char *owner, const char *key, long long value)",
       "static void sv_use(unsigned p, int on, const char *why)",
       "static void sv_game_begins(void)",
       "static int sv_next(int st, int login, int changed, int has)",
       "static void sv_shot(uint64_t mask)",
       "static void sv_ask_tick(void)",
       "static int sv_asking(void)",
       "int pm_saved_ask(int on)",
       "int pm_saved_use(unsigned player, int on)",
       "int pm_saved_using(unsigned player)",
       "int pm_start_busy(void)",
       "long long pm_saved_get(const char *key, unsigned player, long long dflt)",
       "int pm_saved_put(const char *key, unsigned player, long long value)",
       "unsigned pm_saved_stamp(unsigned player)")

MAIN = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define pm_snprintf snprintf
#define say(...) ((void)0)
#define str_eq(a, b) (!strcmp(a, b))
#define str_starts(a, b) (!strncmp(a, b, strlen(b)))
#define SAVED_MAX 400
#define SAVED_KEY_MAX 48
#define SAVED_OWNER_MAX 40
#define SAVED_TMP_MAX 200
#define SV_ASK_MOST_MS 90000ul
enum { SV_USE, SV_ASK, SV_FRESH };
static void str_copy(char *d, unsigned cap, const char *s, unsigned n) { (void)n; snprintf(d, cap, "%s", s); }
static char sv_buf[SAVED_MAX + 1], sv_tmp[SAVED_TMP_MAX + 1];
static long sv_len, sv_tmp_len;
static int sv_on = 1, sv_dirty, sv_asks, sv_over = 1;
static unsigned sv_gen, sv_fresh_n, sv_fresh_no[5], sv_games, sv_overs, sv_balls, sv_up;
static unsigned long sv_dirty_at, sv_start_ms, sv_ask_ms, sv_ask_at;
static unsigned char sv_st[5];
static char sv_for[5][SAVED_OWNER_MAX];
static volatile int sv_ball;
/* the machine */
static unsigned long now_ms = 1000;
static unsigned player, fired[3];
static const char *who[5] = { "m", "p1", "p2", "p3", "p4" };
static int film, coop_steps, attract;
static struct { int holding; } ci;
static unsigned long pm_ms(void) { return now_ms; }
static unsigned pm_player(void) { return player; }
static int pm_in_game(void) { return player != 0 && !attract; }
static int pm_start_film(void) { return film; }
static int pm_event(const char *n) { return !strcmp(n, "game_start") ? 0 : !strcmp(n, "game_over") ? 1 : 2; }
static unsigned event_count(int id) { return fired[id]; }
static int sv_coop_busy(void) { return coop_steps; }
static const char *pm_shot_name(uint64_t b) { return b == 2 ? "right flipper button" : b == 4 ? "left orbit" : 0; }
static void sv_owner(unsigned p, char *out, unsigned cap) { snprintf(out, cap, "%s", who[p]); }
@FNS@
static int due;
static void tick(void) { now_ms += 16; sv_ask_tick(); due = pm_saved_ask(1); }
static void game(void) { player = 1; fired[0]++; fired[2]++; tick(); }
static void over(void) { player = 0; fired[1]++; tick(); }
static void ball(unsigned p) { player = p; fired[2]++; tick(); }
static void show(const char *what)
{
    printf("%s: due %d using %d %d chapter %lld %lld all %lld busy %d\n", what, due, pm_saved_using(1), pm_saved_using(2),
           pm_saved_get("chapter", 1, 0), pm_saved_get("chapter", 2, 0), pm_saved_get("all", 0, 0), pm_start_busy());
}
int main(void)
{
    unsigned s;
    char kept[SAVED_MAX + 1];
    tick();
    game(); show("nothing saved");
    pm_saved_put("chapter", 1, 3); pm_saved_put("all", 0, 7); over();
    game(); show("asked");
    pm_saved_put("early", 1, 9);                               /* a change while the question is up */
    sv_shot(2); tick(); show("a flipper");                     /* a button is not the ball */
    s = pm_saved_stamp(1);
    pm_saved_use(1, 1); tick(); show("yes");
    printf("early kept %lld, stamp %s\n", pm_saved_get("early", 1, 0), s == pm_saved_stamp(1) ? "same" : "new");
    pm_saved_put("chapter", 1, 5); ball(1); show("ball 2"); over();
    game(); pm_saved_use(1, 1); tick();
    attract = 1; fired[1]++; tick(); pm_saved_put("chapter", 1, 6); show("saved at the game over, the player still up");
    for (s = 0; s < 9; s++) tick();
    printf("in the store %d\n", strstr(sv_buf, "p1 chapter 6\n") != 0);
    attract = 0; game(); show("the next game after that"); pm_saved_use(1, 1); tick(); pm_saved_put("chapter", 1, 5); over();
    strcpy(kept, sv_buf);
    game(); pm_saved_put("early", 1, 1); s = pm_saved_stamp(1);
    pm_saved_use(1, 0); tick(); show("no");
    printf("stamp %s, early %lld\n", s == pm_saved_stamp(1) ? "same" : "new", pm_saved_get("early", 1, 0));
    pm_saved_put("chapter", 1, 1); pm_saved_put("all", 0, 8);
    ball(1); show("no, ball 2");
    printf("p1 untouched %d\n", strstr(sv_buf, "p1 chapter 5\n") && strstr(sv_buf, "p1 early 9\n"));
    over();
    game(); show("asked again");
    sv_shot(4); tick(); show("the ball is in play"); over();
    game(); pm_saved_use(1, 0); pm_saved_put("chapter", 1, 1);
    who[1] = "u77"; tick(); show("logs in, nothing saved");    /* this game stays what they picked */
    over(); who[1] = "p1";
    sv_len = sv_put_in(sv_buf, sv_len, SAVED_MAX, "u77", "chapter", 40); sv_buf[sv_len] = 0;
    game(); pm_saved_use(1, 1); sv_shot(4); tick();
    who[1] = "u77"; tick(); show("logs in with the ball in play");
    ball(1); show("their next ball"); pm_saved_use(1, 0); tick(); show("their no");
    over(); who[1] = "p1";
    coop_steps = 1; game(); show("co-op first"); coop_steps = 0; tick(); show("then the question");
    for (s = 0; s < 7000; s++) tick();                         /* 112 s */
    tick(); show("never answered");
    (void)kept;
    return 0;
}
"""


def test_whole_games_of_yes_no_and_logins(tmp_path):
    src = RUNTIME.read_text(encoding="utf-8")
    code = MAIN.replace("@FNS@", "\n".join(R._lift(src, sig + "\n{") for sig in FNS))
    out = dict(ln.split(": ", 1) if ": " in ln else (ln, "") for ln in R._host_run(tmp_path, code).splitlines())
    assert out["nothing saved"] == "due 0 using 1 1 chapter 0 0 all 0 busy 0"
    assert out["asked"] == out["a flipper"] == "due 1 using 2 1 chapter 3 0 all 7 busy 1"
    assert out["yes"] == "due 0 using 1 1 chapter 3 0 all 7 busy 0"
    assert "early kept 9, stamp same" in out
    assert out["ball 2"] == "due 0 using 1 1 chapter 5 0 all 7 busy 0"                   # asked once a game
    assert out["saved at the game over, the player still up"].startswith("due 0 using 1 1 chapter 6")
    assert "in the store 1" in out
    assert out["the next game after that"].startswith("due 1 using 2 1 chapter 6")
    assert out["no"] == "due 0 using 0 1 chapter 0 0 all 7 busy 0"
    assert "stamp new, early 0" in out                                                  # blocks read their values again
    assert out["no, ball 2"] == "due 0 using 0 1 chapter 1 0 all 8 busy 0"              # this game's own; everyone's kept
    assert "p1 untouched 1" in out
    assert out["asked again"] == "due 1 using 2 1 chapter 5 0 all 8 busy 1"
    assert out["the ball is in play"] == "due 0 using 1 1 chapter 5 0 all 8 busy 0"
    assert out["logs in, nothing saved"] == "due 0 using 0 1 chapter 1 0 all 8 busy 0"
    assert out["logs in with the ball in play"].startswith("due 0 using 1 1")            # their flippers stay theirs
    assert out["their next ball"] == "due 1 using 2 1 chapter 40 0 all 8 busy 1"
    assert out["their no"] == "due 0 using 0 1 chapter 0 0 all 8 busy 0"
    assert out["co-op first"].startswith("due 0 using 2 1") and out["then the question"].startswith("due 1 using 2 1")
    assert out["never answered"].startswith("due 0 using 1")                             # a minute and a half: yes


def test_the_modes_game_and_ball_begin_with_the_answer():
    src = RUNTIME.read_text(encoding="utf-8")
    tick = R._lift(src, "static void on_tick(pm_reg *r)\n{")
    assert tick.index("sv_ask_tick();") < tick.index("events_deliver();")
    deliver = R._lift(src, "static void events_deliver(void)\n{")
    assert deliver.index("if (asking &&") < deliver.index("event_delivered[id] = ")      # held back, not lost
    assert src.index("sv_shot(mask);") < src.index("EACH_MODE(m) if (m->shot) HL_CB(m, m->shot(mask));")
    c = (SDK / "saved_question.c").read_text(encoding="utf-8")
    assert '"%s"' % MN.names(SQ.SLUG, 1)["node"] in c
    # the kit may not name the store's calls: saved_progress.mode_uses would then say every mode keeps progress
    assert SP.USES not in (SDK / "examples" / "intricate_kit.h").read_text(encoding="utf-8")


def _project(tmp_path, keeps=True):
    project = str(tmp_path / "proj")
    folder = MP.mode_folder(project, "story")
    os.makedirs(folder)
    with open(os.path.join(folder, "story.c"), "w", encoding="utf-8") as f:
        f.write('#include "pad_mode.h"\n#define MODE_NAME "STORY"\n'
                + ('void x(void) { pm_saved_put("a", 1, 1); }\n' if keeps else ""))
    return project


def test_the_question_goes_on_the_card_with_the_tick_and_comes_off_without(tmp_path):
    project = _project(tmp_path)
    slugs = lambda: [s for s, _c in MW.code_mode_list(project)]                 # noqa: E731
    assert slugs() == ["story"] and not SQ.load(project)
    assert SQ.save(project, True) is False and SQ.load(project)
    assert slugs() == ["story", SQ.SLUG]
    # never one of the owner's modes, in any list of them
    assert CM.code_slugs(project) == ["story"] and [s for s, _k, _n in MT.list_all(project)] == ["story"]
    assert sorted(s for s, _p in MT.code_mode_sources(project)) == [SQ.SLUG, "story"]
    assert [s for s, _c in MT.code_modes_with_assets(project)] == [SQ.SLUG]     # its panel goes through the set
    assert not SP.mode_uses(project, SQ.SLUG) and SP.project_wants(project)
    assert sorted(os.listdir(SQ.folder(project))) == ["assets.json", "generated.txt", "intricate_kit.h", "saved_question.c"]
    assert not SQ.refresh(project)                                              # nothing to write again
    assert SQ.save(project, False) is True
    assert slugs() == ["story"] and not os.path.isdir(SQ.folder(project))


def test_no_mode_that_saves_means_no_question(tmp_path):
    project = _project(tmp_path, keeps=False)
    SQ.save(project, True)
    assert [s for s, _c in MW.code_mode_list(project)] == ["story"]
    assert SQ.problem(project, None) == SQ.NO_MODE


def test_a_mode_of_the_owners_in_that_folder_is_left_alone(tmp_path):
    project = _project(tmp_path)
    own = SQ.folder(project)
    os.makedirs(own)
    with open(os.path.join(own, SQ.SLUG + ".c"), "w", encoding="utf-8") as f:
        f.write("/* mine */\n")
    SQ.save(project, True)
    with pytest.raises(MW.ModeWriteError, match="a mode of your own has it"):
        MW.code_mode_list(project)
    with pytest.raises(MT.TryItError, match="a mode of your own has it"):
        MT.code_mode_sources(project)
    assert open(os.path.join(own, SQ.SLUG + ".c"), encoding="utf-8").read() == "/* mine */\n"
    SQ.save(project, False)
    assert SQ.SLUG in [s for s, _c in MW.code_mode_list(project)]


def test_its_panel_has_two_rows_and_other_menus_keep_five():
    small = MN.menu_screens(SQ.SLUG, [{"title": SQ.TITLE, "color": SQ.COLOR, "rows": SQ.ROWS}])
    big = MN.menu_screens("story", [{"title": "PICK", "color": SQ.COLOR}])
    assert len([s for s in small if "_Hi" not in s["name"] and "_R" in s["name"]]) == 2
    assert small[0]["art_rgba"].shape[0] == MN.panel_h(2) < big[0]["art_rgba"].shape[0] == MN.PANEL_H
    foot = next(s for s in small if s["name"].endswith("_Foot"))
    assert small[0]["y"] < foot["y"] < small[0]["y"] + MN.panel_h(2)


def test_write_lists_it_among_what_the_card_gets(tmp_path):
    project = _project(tmp_path)
    assert not any("saved progress" in str(row) for row in WS_rows(project))
    SQ.save(project, True)
    assert any("Ask about saved progress" in str(row) for row in WS_rows(project))


def WS_rows(project):
    return [words(project) for _key, _tab, words in WS.SPIKE2 if "saved_question" in repr(words.__closure__ and
                                                                                         [c.cell_contents for c in words.__closure__])]


def test_the_saved_assets_say_their_rows(tmp_path):
    project = _project(tmp_path)
    SQ.save(project, True)
    MW.code_mode_list(project)
    with open(os.path.join(SQ.folder(project), "assets.json"), encoding="utf-8") as f:
        assert json.load(f)["menus"] == [{"title": SQ.TITLE, "color": SQ.COLOR, "rows": 2}]


def _asked(tmp_path, *args):
    """saved_question.c played on the desk harness, the player up with something saved: (the answer, all it printed)"""
    import subprocess
    from tests.test_stern_block_modes import _cc
    exe = tmp_path / "harness"
    r = subprocess.run([_cc(), "-std=gnu17", "-Wall", "-Wextra", "-Wno-unused-parameter", "-I", str(SDK),
                        "-I", str(SDK / "examples"), "-o", str(exe), str(SDK / "examples" / "desk_harness.c"),
                        str(SDK / "saved_question.c")], capture_output=True, text=True)
    assert r.returncode == 0 and "warning" not in r.stderr.lower(), r.stderr
    r = subprocess.run([str(exe), "new_game", "ms", "300"] + [str(a) for a in args], capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stderr
    return re.findall(r"SAVEDUSE 1 (\d)", r.stdout), r.stdout


@pytest.mark.parametrize("shots", [True, False], ids=["button shots", "buttons read directly"])
def test_start_goes_on_adding_players_and_action_answers(tmp_path, monkeypatch, shots):
    monkeypatch.setenv("HARNESS_ASK", "1")
    monkeypatch.setenv("HARNESS_NO_BUTTON_SHOTS", "0" if shots else "1")
    got, out = _asked(tmp_path, "tap", "start", "tap", "start", "ms", 200)
    assert got == [], "a group's second press of Start answered for player 1"
    got, out = _asked(tmp_path, "tap", "start", "tap", "right", "ms", 100, "tap", "action", "ms", 100)
    assert got == ["0"]
    assert "ACTION PICKS" in out and "buttons flippers + Action," in out
    assert _asked(tmp_path, "tap", "action", "ms", 100)[0] == ["1"]


def test_with_no_action_button_the_launch_or_the_time_answers(tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_ASK", "1")
    monkeypatch.setenv("HARNESS_NO_ACTION", "1")
    monkeypatch.setenv("HARNESS_NO_BUTTON_SHOTS", "1")
    got, out = _asked(tmp_path, "tap", "right", "tap", "start", "ms", 100, "shot", "Left ramp", "ms", 100)
    assert got == ["0"] and "LAUNCH PICKS" in out
    assert _asked(tmp_path, "secs", 16)[0] == ["1"]


def test_launching_the_ball_answers_at_once(tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_ASK", "1")
    got, out = _asked(tmp_path, "lane", 1, "ms", 1000, "tap", "right", "ms", 1000)
    assert got == []
    got, out = _asked(tmp_path, "lane", 1, "ms", 1000, "tap", "right", "lane", 0, "ms", 500)
    assert got == ["0"] and "the ball was launched" in out
