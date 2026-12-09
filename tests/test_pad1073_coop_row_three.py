"""PAD-1073 (DoomWalrus666: "I would like for the service menu options to simply be Co-op/Team: Off, Classic,
Enhanced"): CO-OP PLAY is 0 Off, 1 Classic, 2 Enhanced, and at 1 or 2 the start menu has CO-OP PLAY, TEAM PLAY 2 VS 2
and TEAM PLAY 2 VS 1 all three; the entry picked says which game it is (pad_mode_runtime.c "PAD-1073")."""
import pathlib

from tests import test_spike2_mode_roster as R

REPO = pathlib.Path(__file__).resolve().parents[1]
RUNTIME = REPO / "tools" / "spike2_emu" / "modes" / "sdk" / "pad_mode_runtime.c"


def _src():
    return RUNTIME.read_text(encoding="utf-8")


def _fns(src, *sigs):
    return "\n".join(R._lift(src, s) for s in sigs)


ROW_FNS = ("static unsigned coop_row_mode(unsigned v)", "static int coop_switched_on(void)",
           "static int coop_row_styles(void)",           # Simon: an Off / On row (coop.cfg `switch`)
           "static int coop_alt_value(void)", "static int coop_regular_only(void)",   # Simon: ALTERNATIVE MODES
           "static int coop_alt_off(void)",
           "static int coop_classic(void)", "static unsigned team_menu_kinds(unsigned *kinds)\n{")

PRELUDE = r"""
#include <stdio.h>
#include <string.h>
static struct { unsigned teams_always, setting, style; int onoff; unsigned rowsty, style_default; int alt, rows; } coop;   /* rows: Simon (2026-12-02) */
static unsigned row;
static int coop_ch_n, coop_pick_on;                   /* PAD-1443: characters to pick */
static char team_name_2v2[] = "TEAM PLAY 2 VS 2", team_name_2v1[] = "TEAM PLAY 2 VS 1", team_name_coop[] = "CO-OP PLAY";
static char team_name_3v1[] = "TEAM PLAY 3 VS 1", team_name_std[] = "ENHANCED STANDARD";   /* PAD-1224 */
static char team_name_ecoop[] = "ENHANCED CO-OP";                                           /* PAD-1443 */
static char team_name_teams[] = "TEAM PLAY";                                                 /* PAD-1449 round 3 */
#define TEAM_TEAMS 9u
static struct { int frame; volatile int pending; volatile unsigned long seen_ms; volatile unsigned kind, own; } tm;
static struct { unsigned team; } smn;
static int sty_on;                                   /* PAD-1449 round 3: the style is asked on the menu */
static int sty_wanted(void) { return sty_on; }
static void *lb_start_game;
static unsigned alt_style_now(void) { return 0u; }   /* Nathan Hestley (2026-12-01): no DEFAULT STYLE row here */
"""

ROW_MAIN = PRELUDE + r"""
@FNS@
static void kinds(const char *tag)
{
    unsigned k[6], n = team_menu_kinds(k), i;
    printf(" %s:", tag);
    for (i = 0; i < n; i++) printf("%u", k[i]);
}
int main(void)
{
    unsigned v;
    char tag[8];
    for (v = 0; v <= 7; v++) printf("%u", coop_row_mode(v));
    coop.setting = (unsigned)(unsigned long)&row;
    for (v = 0; v <= 4; v++) {
        row = v;
        snprintf(tag, sizeof tag, "%u", v);
        kinds(tag);
        printf(",%d%d", coop_switched_on(), coop_classic());
    }
    coop.setting = 0;                                   /* PAD-1443: no row - every game on the start menu */
    kinds("none");
    coop_ch_n = 3;                                      /* ... and with characters the same (PAD-1449: the style is
                                                         * asked once a game is picked) */
    coop_pick_on = 1;
    kinds("chars");
    sty_on = 1;                                         /* PAD-1449 round 3: asked on an index menu, the game start
                                                         * wrapped - CO-OP PLAY and one TEAMS entry */
    tm.frame = 1;
    lb_start_game = &row;
    kinds("r3");
    tm.frame = 0;                                       /* ... an entry list keeps the three */
    kinds("list");
    coop.teams_always = 3;                              /* coop.cfg `teams 2v1`: its one team game */
    kinds("teams");
    printf("\n");
    return 0;
}
"""


def test_off_classic_enhanced_and_what_the_menu_offers(tmp_path):
    out = R._host_run(tmp_path, ROW_MAIN.replace("@FNS@", _fns(_src(), *ROW_FNS)), flags=("-no-pie",)).strip()
    # an older row's store: 3 reads Enhanced, 4-6 Classic, past that Off; at 1 or 2 all three games, CO-OP PLAY first
    # PAD-1224: Enhanced adds ENHANCED STANDARD (2) after CO-OP PLAY, and every row TEAM PLAY 3 VS 1 (5) last
    # PAD-1443: no row - CO-OP PLAY and the team games; PAD-1449: with characters too - ENHANCED CO-OP (6) and
    # ENHANCED STANDARD (2) are off the menu, the chooser asks NORMAL, CHARACTERS or ENHANCED once a game is picked
    # PAD-1449 round 3: where the menu asks, one TEAMS entry (9) whose step asks the team game first
    assert out == "01221110 0:,00 1:1435,11 2:12435,10 3:12435,10 4:1435,11 none:1435 chars:1435 r3:19 list:1435 teams:3"


MENU_PRELUDE = PRELUDE + r"""
static unsigned team_menu_kinds(unsigned *kinds);   /* Nathan Hestley (2026-12-01): the stock grid leaves every entry */
static unsigned team_menu_kinds_shown(unsigned *kinds) { return team_menu_kinds(kinds); }
#define TEAM_KIND 0x300u
#define TEAM_KIND_LAST 6u
#define MENU_KIND_AT 0u
#define MENU_CAPTION_AT 4u
#define MENU_NAME_AT 8u
#define FULL_REG_LAST 12                              /* PAD-2002: the runtime's frame macros */
#define FULL_SP(r) ((unsigned char *)((r) + 14))
#define HOOK_SP(r) ((unsigned char *)((r) + 6))
static unsigned sty_own_of_kind(unsigned k, unsigned f) { (void)k; (void)f; return 0; }   /* PAD-1449 */
static unsigned sty_own_of_index(unsigned i, unsigned s, const unsigned *c, unsigned n) { (void)i; (void)s; (void)c; (void)n; return 0; }
static unsigned sty_challenge_indices(unsigned *ch) { (void)ch; return 0; }
static void sty_menu_own(unsigned own) { tm.own = own; }
static void sty_menu_walk(pm_reg *b, unsigned l, unsigned r) { (void)b; (void)l; (void)r; }   /* PAD-1449 round 2 */
static int challenge_frame_keeps(unsigned c, int l, int r) { (void)c; (void)l; (void)r; return 0; }   /* PAD-1715 */
static void sty_menu_frame(unsigned c, int t, int o, unsigned m, unsigned i) { (void)c; (void)t; (void)o; (void)m; (void)i; }   /* round 4 */
static void sty_overlay_read(void) {}                  /* round 7: the game's Insider overlay */
static void sty_alt_off_tidy(void) {}                  /* Simon: ALTERNATIVE MODES Off's tidy-up */
static unsigned long pm_ms(void) { return 7; }
static void say(const char *f, ...) { (void)f; }
static const char *lettered = "-", *captioned = "-";   /* PAD-1449 round 3: the name line's and the caption's */
static int pm_message_set(unsigned id, const char *w) { if (id == 0x76) captioned = w; else lettered = w; return 1; }
static void pm_message_restore(unsigned id) { if (id == 0x76) captioned = "-"; else lettered = "-"; }
static long pm_port_value(const char *n, long d)
{
    static const struct { const char *n; long v; } t[] = {
        { "challenge_menu_count_reg", 4 }, { "challenge_menu_cap", 8 }, { "challenge_menu_entry", 12 },
        { "challenge_menu_list_at", 16 }, { "challenge_menu_pick_back", 0 },
        { "comp_menu_frame_list_at", 16 }, { "comp_menu_frame_count_at", 8 }, { "comp_menu_frame_count_last", 0 },
        { "comp_menu_frame_cap", 8 }, { "comp_menu_frame_cursor_reg", 5 }, { "comp_menu_frame_buttons_reg", 6 },
        { "comp_menu_end_index", 1 }, { "comp_menu_end_msg", 0x77 }, { "comp_menu_end_caption_msg", 0x76 } };
    unsigned i;
    for (i = 0; i < sizeof t / sizeof t[0]; i++) if (!strcmp(t[i].n, n)) return t[i].v;
    return d;
}
"""

MENU_FNS = ROW_FNS + ("static const char *team_kind_name(unsigned k)\n{", "static unsigned team_kind_of(unsigned kind)",
                      "static unsigned team_entry_at(const unsigned char *ent, unsigned kat, unsigned nat)",
                      "static unsigned *menu_count_of(pm_reg *r, unsigned char **fsp)",
                      "static void team_menu_built(pm_reg *r)", "static void team_menu_picked(pm_reg *r)")

LIST_MAIN = MENU_PRELUDE + r"""
@FNS@
static unsigned r[64];
int main(void)
{
    unsigned *list = (unsigned *)((unsigned char *)(r + 14) + 16), i;
    coop.setting = (unsigned)(unsigned long)&row;
    row = 1;
    list[0] = 0; list[1] = 0xC1; list[2] = 0x1111;        /* Standard: kind 0, its caption, its name */
    list[3] = 5; list[4] = 0xC2; list[5] = 0x2222;        /* another of the game's */
    r[4] = 2;
    team_menu_built(r);
    team_menu_built(r);                                   /* an every-frame site: once */
    printf("%u", r[4]);
    for (i = 2; i < r[4]; i++)
        printf(" %x/%x/%s", list[3 * i], list[3 * i + 1], team_kind_name(team_entry_at((unsigned char *)(list + 3 * i), 0, 8)));
    for (i = 0x301; i <= 0x307; i++) {                    /* the pick hands over the kind: it says which */
        r[3] = i;
        team_menu_picked(r);
        printf(" %d%u%x", tm.pending, tm.kind, r[3]);
    }
    row = 0;                                              /* Off: no entry */
    r[4] = 2;
    team_menu_built(r);
    printf(" off %u\n", r[4]);
    return 0;
}
"""


def test_the_entry_lists_get_all_three_and_the_pick_says_which(tmp_path):
    out = R._host_run(tmp_path, LIST_MAIN.replace("@FNS@", _fns(_src(), *MENU_FNS)), flags=("-no-pie",)).strip()
    # row 1 is Classic: no ENHANCED STANDARD on the list; PAD-1224's TEAM PLAY 3 VS 1 last
    assert out == ("6 301/c1/CO-OP PLAY 304/c1/TEAM PLAY 2 VS 2 303/c1/TEAM PLAY 2 VS 1 305/c1/TEAM PLAY 3 VS 1"
                   " 110 120 130 140 150 160 06307 off 2")   # PAD-1443: 0x306 ENHANCED CO-OP; 0x307 none of ours


FRAME_FNS = ROW_FNS + ("static const char *team_kind_name(unsigned k)\n{", "static unsigned team_kind_of(unsigned kind)",
                       "static unsigned comp_frame_cursor(unsigned cursor, unsigned n, unsigned left, unsigned right)",
                       "static void team_frame_restore(void)\n{", "static const char *team_kind_caption(unsigned k)",
                       "static void team_menu_frame(pm_reg *r)")

FRAME_MAIN = MENU_PRELUDE + r"""
static unsigned long team_frame_sp;
static unsigned team_frame_at, team_frame_msg;
static unsigned team_frame_n, team_frame_kinds[6];
static unsigned team_frame_cap;
static char team_cap_coop[] = "CO-OP", team_cap_teams[] = "TEAMS";
static void team_frame_restore(void);
/* PAD-1572: the game's own list (no other object's copy): ours goes after the last entry */
static unsigned *frame_list_read(pm_reg *r, const char *n, unsigned *stack, unsigned cap, int *copy)
{ (void)r; (void)n; (void)cap; *copy = 0; return stack; }
static unsigned frame_append_at(const unsigned *l, unsigned cnt, int copy) { (void)l; (void)copy; return cnt; }
static void frame_own(const unsigned *l, unsigned at) { (void)l; (void)at; }
@FNS@
static unsigned r[64], r3[64];
int main(void)
{
    unsigned char *sp = (unsigned char *)(r + 14);
    unsigned *list = (unsigned *)(sp + 16), *count = (unsigned *)(sp + 8), c, i;
    coop.setting = (unsigned)(unsigned long)&row;
    row = 2;
    list[0] = 1; list[1] = 2; list[2] = 3;                /* the game's own game-mode indices, Standard's 1 first */
    *count = 3;
    r[5] = 0;
    team_menu_frame(r);
    printf("%u", *count);
    for (i = 3; i < *count; i++) printf(" %u", list[i]);
    for (c = 0; c <= 7; c++) {                            /* the cursor over every entry */
        r[5] = c;
        team_menu_frame(r);
        printf(" %u:%d%u:%s/%s", c, tm.pending, tm.pending ? tm.kind : 0, lettered, captioned);
    }
    printf(" %u|", *count);                              /* the same menu: nothing added again */
    /* PAD-1449 round 3: asked on the menu - CO-OP PLAY and one TEAMS entry; TEAMS' step took 2 VS 1 */
    coop.setting = 0;
    sty_on = 1;
    tm.frame = 1;
    lb_start_game = &row;
    sp = (unsigned char *)(r3 + 14);
    list = (unsigned *)(sp + 16);
    count = (unsigned *)(sp + 8);
    list[0] = 1; list[1] = 2; list[2] = 3;
    *count = 3;
    r3[5] = 0;
    team_menu_frame(r3);
    printf("%u", *count);
    for (c = 2; c <= 5; c++) {
        r3[5] = c;
        if (c == 5) { r3[5] = 4; smn.team = 3u; }
        team_menu_frame(r3);
        printf(" %u:%d%u:%s/%s", c, tm.pending, tm.pending ? tm.kind : 0, lettered, captioned);
    }
    printf("\n");
    return 0;
}
"""


def test_the_index_menus_get_all_three_and_the_cursor_says_which(tmp_path):
    out = R._host_run(tmp_path, FRAME_MAIN.replace("@FNS@", _fns(_src(), *FRAME_FNS)), flags=("-no-pie",)).strip()
    # row 2 is Enhanced: PAD-1224's ENHANCED STANDARD after CO-OP PLAY, TEAM PLAY 3 VS 1 last
    # PAD-1449 round 3: the caption over ours says CO-OP or TEAMS (ENHANCED STANDARD keeps Standard's)
    old, new = out.split("|")
    assert old == ("8 1 1 1 1 1 0:00:-/- 1:00:-/- 2:00:-/- 3:11:CO-OP PLAY/CO-OP 4:12:ENHANCED STANDARD/-"
                   " 5:14:TEAM PLAY 2 VS 2/TEAMS 6:13:TEAM PLAY 2 VS 1/TEAMS 7:15:TEAM PLAY 3 VS 1/TEAMS 8")
    # ... and asked on the menu: CO-OP PLAY and one TEAM PLAY entry (9), the team game its step took (3) kept
    assert new == "5 2:00:-/- 3:11:CO-OP PLAY/CO-OP 4:19:TEAM PLAY/TEAMS 5:13:TEAM PLAY/TEAMS"


def test_the_pick_not_the_row_sizes_the_team_game():
    src = _src()
    disp = R._lift(src, "static void on_team_dispatch(pm_reg *r)\n{")
    assert "kind = tm.kind;" in disp and "if (kind == 1u || kind == 6u) {" in disp   # PAD-1443: ENHANCED CO-OP
    assert "tm.size = kind;" in disp and "added = coop_team_fill(0, 0, 0, 0);\n    tm.size = 0;" in disp
    assert "return coop.teams_always ? coop.teams_always : tm.size;" in R._lift(
        src, "static unsigned coop_teams_kind(void)")                   # PAD-1224: the kind; its most players
    assert "return team_kind_most(coop_teams_kind());" in R._lift(src, "static unsigned coop_teams_switched_on(void)")
    assert "return !while_at || coop_row_mode(value) != 0u;" in R._lift(
        src, "static int insider_holding(unsigned while_at, unsigned value)")


def test_the_app_says_off_classic_enhanced():
    """The runtime still reads an older card's three-value row (above); the app's row is Off / On now (Simon,
    2026-11-27, agreed with daveyvandy), On to start with."""
    from pinball_decryptor.plugins.stern import coop_play as CP
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.webui import help_content
    from pinball_decryptor.webui.tabs import modes as M
    key, values, names, opts = E._CoopMenu(lambda *a: None).wanted()
    assert (values, names, opts) == (2, (), {"default": 2, "help_text": CP.MENU_HELP, "onoff": True})      # 2: On (counted from 1)
    assert (CP.MENU_OFF, CP.MENU_ON) == (0, 1)
    assert len(CP.MENU_HELP) <= 63 and CP.MENU_HELP.startswith("On: co-op games on the start menu")
    text = str(help_content.__dict__)                  # PAD-1443: no row - the start menu's games, named
    for entry in ("CO-OP PLAY", "TEAM PLAY 2 VS 2", "TEAM PLAY 2 VS 1"):
        assert "- **%s:**" % entry in text
    for entry in ("CO-OP PLAY", "TEAM PLAY", "NORMAL", "CHARACTERS", "ENHANCED"):   # PAD-1449: the styles asked
        assert entry in M.ModesTab.COOP_TIP
    assert "ENHANCED CO-OP" not in M.ModesTab.COOP_TIP and "- **ENHANCED CO-OP:**" not in text
    assert "- **1 (Classic):**" not in text and "Switch it on and off in the service menu" not in text
