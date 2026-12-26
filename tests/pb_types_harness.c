/* PAD-2367: tools/padvm/pbtypes.h on its own (tests/test_pad2367_types_pb.py builds and runs it in an empty folder).
 * Prints "ok" last, or the first check that failed. */
#include <errno.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define PM_PATH 96
#define PM_MAX 8
static struct { int game, whole; } PR;                            /* practice (pbmodes.h) */
typedef struct { char title[48]; int on, run_up; long total; } pm_mode_t;
static struct {
    volatile int32_t att_up, gt_table, gt_lit, gt_nrow, gt_ask;
    volatile uint32_t seq;
    struct { volatile int64_t v; char who[4]; } gt_row[10];
    char gt_whose[48], gt_who[32];
} S;
static struct { char dir[8]; pm_mode_t m[8]; __typeof__(S) *sh; } PM = {.dir = "."};
static char L[400];
static int started = -1;
__attribute__((format(printf, 1, 2))) static void say(const char *f, ...)
{
    va_list a;
    va_start(a, f); vsnprintf(L, sizeof L, f, a); va_end(a);
}
static uint32_t pm_hex(const char *v) { return (uint32_t)strtoul(v, NULL, 16); }
static void pm_file(char *o, const char *v) { snprintf(o, PM_PATH, "%s", v); }
static void pm_box(int *b, const char *v) { if (sscanf(v, "%d %d %d %d", b, b + 1, b + 2, b + 3) != 4) b[2] = 0; }
static void pm_start(int i, const char *why) { (void)why; started = i; PM.m[i].on = 1; }
#include "pbtypes.h"

#define CK(x) do { if (!(x)) { printf("line %d: %s [%s]\n", __LINE__, #x, L); return 1; } } while (0)
static double T = 100;
static void frame(int in_game, int l, int r) { gt_tick(in_game, 0, l, r, T); T += 0.05; }
static void tap(int l, int r) { frame(0, l, r); frame(0, 0, 0); }

/* PAD-2491: two modes with a table and no game type */
static void run(int m, int player, long total) { PM.m[m].run_up = player; PM.m[m].total = total; gt_ran(m); }
static int tables(void)
{
    memset(&GT, 0, sizeof GT); memset(&S, 0, sizeof S);
    CK(gt_cfg("scores", "Hunt", 1) && gt_cfg("table", "2 45 8 hunt", 1));
    CK(gt_cfg("type", "RUSH", 4));
    CK(gt_cfg("scores", "Dive", 5) && gt_cfg("table", "3 45 8 dive", 5));
    CK(GT.n == 1 && GT.ntab == 2 && GT.any && GT.t[0].pm == 4 && !GT.t[0].places && GT.t[GT_MAX + 1].places == 3);
    gt_load();
    CK(gt_game_start(0) == 0);
    run(1, 1, 5000); run(1, 1, 3000); run(5, 1, 800); run(4, 1, 99999); run(1, 2, 60); run(5, 2, 900);
    gt_game_end(T);
    CK(GT.nmade == 2 && GT.made[0].n == 2 && GT.made[1].n == 2);  /* once a player, for both places */
    frame(0, 0, 0); CK(!strcmp(S.gt_whose, "PLAYER 1 - PLACE 1"));
    for (int i = 0; i < 3; i++) tap(1, 1);
    frame(0, 0, 0); CK(!strcmp(S.gt_whose, "PLAYER 2 - PLACE 1"));
    for (int i = 0; i < 3; i++) tap(1, 1);
    CK(!GT.nmade && S.gt_table == GT_MAX + 1 && S.gt_lit == 1 && S.gt_row[0].v == 5000 && S.gt_row[1].v == 60);
    T += 9; frame(0, 0, 0); CK(S.gt_table == GT_MAX + 2 && S.gt_lit == 0 && S.gt_row[0].v == 900 && S.gt_row[1].v == 800);
    T += 9; frame(0, 0, 0); CK(!S.gt_table && !gt_up());
    int seen[2] = {0, 0};                                         /* both get their turns, with attract between them */
    for (int i = 0, was = 0; i < 6000; i++, was = S.gt_table) {
        frame(0, 0, 0);
        if (S.gt_table && !was) seen[S.gt_table - GT_MAX - 1]++;
    }
    CK(seen[0] >= 4 && seen[1] >= 4);
    PR.game = 1; gt_game_start(0); run(1, 1, 9000); gt_game_end(T); CK(!GT.nmade);        /* practice posts nothing */
    PR.game = 0; gt_game_start(0); run(1, 1, 5600); run(1, 2, 8000); run(1, 3, 70); gt_game_end(T);
    CK(GT.nmade == 2);                                            /* the third is off the table before it is asked for */
    frame(0, 0, 0); CK(!strcmp(S.gt_whose, "PLAYER 1 - PLACE 2"));
    frame(1, 0, 0); CK(!GT.nmade && !gt_up() && GT.t[GT_MAX].row[0].v == 8000 && GT.t[GT_MAX].row[1].v == 5600);
    return 0;
}

int main(void)
{
    PM.sh = &S;
    CK(gt_cfg("tm_title", "PICK ONE", -1) && gt_cfg("tm_rgb3", "11223344", -1) && GT.rgb[3] == 0x11223344u);
    CK(gt_cfg("tm_hint", "none", -1) && !GT.hint[0]);
    CK(!gt_cfg("title", "x", 0) && !gt_cfg("seconds", "9", 0));
    CK(gt_cfg("type", "FINAL", 2) && gt_cfg("type_over", "1", 2) && gt_cfg("table", "2 45 8 2_final", 2));
    CK(gt_cfg("table_title", "FINAL SCORES", 2) && gt_cfg("table_rgb", "000000c8 ffffffff ffdc00ff", 2));
    CK(gt_cfg("type", "RUSH", 4) && GT.n == 2 && GT.any && GT.t[1].places == 0 && GT.t[0].over);
    gt_load();

    /* picked: not the whole game starts once on each player's first ball, only in play */
    CK(gt_game_start(2) == 0 && !strcmp(gt_playing(), "RUSH"));
    gt_ball(1, 1, 0); CK(started < 0);
    gt_ball(1, 1, 1); CK(started == 4);
    started = -1; PM.m[4].on = 0;
    gt_ball(1, 1, 1); CK(started < 0);
    gt_ball(2, 1, 1); CK(started == 4);
    started = -1; PM.m[4].on = 0;
    gt_ball(3, 2, 1); CK(started < 0);
    gt_game_end(T); CK(!gt_playing() && !gt_entering());

    /* the whole game: the best run of each player asks for initials */
    CK(gt_game_start(1) == 1);
    gt_ball(1, 1, 1); CK(started < 0);                            /* practice's ball rules start that one */
    PM.m[2].run_up = 1; PM.m[2].total = 5000; gt_ran(2);
    PM.m[2].total = 4000; gt_ran(2);
    PM.m[4].run_up = 1; PM.m[4].total = 99999; gt_ran(4);         /* another mode's total does not count */
    PM.m[2].run_up = 2; PM.m[2].total = 7000; gt_ran(2);
    gt_game_end(T);
    CK(GT.nmade == 2 && gt_up());
    frame(0, 0, 0);
    CK(S.gt_ask == 1 && !strcmp(S.gt_whose, "PLAYER 1 - PLACE 2") && !strcmp(S.gt_who, "[A]  -  -"));
    tap(0, 1); CK(!strcmp(S.gt_who, "[B]  -  -"));
    tap(1, 1); CK(!strcmp(S.gt_who, "B  [B]  -"));
    tap(1, 0); tap(1, 0); CK(!strcmp(S.gt_who, "B  [<]  -"));
    tap(1, 1); CK(!strcmp(S.gt_who, "[<]  -  -"));                /* the last one taken back */
    tap(0, 1); tap(1, 1); tap(1, 1); tap(1, 1);
    CK(GT.nmade == 1 && GT.t[0].nrow == 1 && !strcmp(GT.t[0].row[0].who, "AAA"));
    frame(0, 0, 0); CK(!strcmp(S.gt_whose, "PLAYER 2 - PLACE 1"));
    for (int i = 0; i < 30; i++) frame(0, 0, 1);                  /* held: it runs */
    CK(S.gt_who[1] > 'C');
    frame(0, 0, 0);
    frame(1, 0, 0);                                               /* a game starts: kept as typed */
    CK(!GT.nmade && !S.gt_ask && !S.gt_table && !strcmp(GT.t[0].row[0].who, "---") && GT.t[0].row[0].v == 7000);

    /* a third total: too low; 20 s with no press; the new place is lit, then the table waits its turn */
    CK(gt_place(&GT.t[0], 5000) == -1 && gt_place(&GT.t[0], 7000) == 1);
    gt_game_start(1); PM.m[2].run_up = 1; PM.m[2].total = 6000; gt_ran(2); gt_game_end(T);
    frame(0, 0, 0); tap(1, 1);
    T += 21; frame(0, 0, 0);
    CK(!GT.nmade && S.gt_table == 1 && S.gt_lit == 1 && S.gt_nrow == 2 && !strcmp(S.gt_row[1].who, "A"));
    T += 9; frame(0, 0, 0); CK(!S.gt_table);
    T += 30; frame(0, 0, 0); CK(!S.gt_table);
    S.att_up = 1; T += 20; frame(0, 0, 0); CK(!S.gt_table);       /* an attract item is up */
    S.att_up = 0; frame(0, 0, 0); CK(S.gt_table == 1 && S.gt_lit == -1);
    gt_tick(0, 1, 0, 0, T); CK(!S.gt_table);                      /* a menu opens */

    /* the file: read back as it was, a line that is no row passed over */
    struct gt_row was[2];
    memcpy(was, GT.t[0].row, sizeof was);
    GT.t[0].nrow = 0; gt_load();
    CK(GT.t[0].nrow == 2 && !memcmp(&was[0].v, &GT.t[0].row[0].v, 8) && !strcmp(GT.t[0].row[1].who, "A"));

    /* attract_champions = off: only right after a place was made */
    GT.quiet = 1; T += 500; frame(0, 0, 0); CK(!S.gt_table);
    if (tables()) return 1;
    printf("ok\n");
    return 0;
}
