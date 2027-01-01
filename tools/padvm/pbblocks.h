/* pbblocks.h - a Pinball Brothers mode made of blocks (PAD-2035): the Modes tab's Blocks program, played inside the game.
 *
 *   The app writes the program (the mode's <name>.blocks.json, the Jersey Jack block format) into padmodes.cfg as
 *   compact lines under its mode (tools/pb_modes/pbblocks.py says how): bvars, btimers, bfile, bstock and one `bs` a
 *   script. Here each `bs` line becomes a row of numbers once, at load (words are PB_W's indexes, texts places in the
 *   mode's own string pool, the game's modes PM.gm's), and the scripts are walked when their When block happens:
 *     start, end            pm_start / pm_end of the mode
 *     shot, switch, combo   a switch made (pm_switch), while it runs, while not, or both
 *     anyshot               one of its scoring shots (pm_shot, after the shot's points)
 *     every, left           while it runs (pm_tick)
 *     played                one of the game's own modes or multiballs starts or ends (pm_tick's watch of them)
 *     ballend, drain        the ball ends (bonus, tilt, next ball, game over) / a ball drains (the game's live balls)
 *     timer                 one of its timers runs out
 *   Nothing here sleeps or allocates after load: it runs between two of the game's tasks, like the rest of pbmodes.h.
 *   A lamp a block lights is the mode's until it gives it back (lamp off, lights off, the mode's end for those lit while
 *   it ran, the game's end): its mode and colour are painted again every tick, as pbmodes.h does for a mode's lamps.
 *   The screen's words, counters and awards and a full-screen clip go to vidprog in padmodes.shared (pm_shared_t).
 *   PAD-2036: Spike 2's drawn light shows (bfx tables painted over the lamps' places, bxy, its pattern maths as Spike 2's
 *   _SHOW_C has it), the game's own light shows (its leff_start / leff_stop), the HUD's gauge, the panel's number and
 *   menus (bmenu, driven by the bbuttons; a held menu hides the buttons from the game and turns its coils off).
 */
#include <ctype.h>

#define PB_VARS 32
#define PB_TIMERS 8
#define PB_FILES 16
#define PB_SCRIPTS 64
#define PB_CODE 8192
#define PB_STRS 6144
#define PB_HELD 160
#define PB_SHOWS 8
#define PB_SLAMPS 64
#define PB_COMBOS 8
#define PB_STEPS 6
#define PB_ALTS 8
#define PB_LAMPS_MAX 1024
#define PB_FXT 24                                                 /* PAD-2036: drawn shows' tables */
#define PB_FXS 256                                                /* their steps, all told */
#define PB_XY 320                                                 /* placed lamps */
#define PB_GI 64
#define PB_MENUS 2
#define PB_MITEMS 12
#define PB_LEFFS 8

#include "../jjp_emu/blkshow.h"                                    /* PAD-2369: drawn shows */
#include "../jjp_emu/blk_rt.h"                                      /* PAD-2392 */

static void pm_start(int i, const char *why);
static void pm_earned(int i, int up, const char *why, int picked);
static void pm_end(int i, int result, const char *why);
static int pm_eligible(int i);
static int pm_may(pm_mode_t *m, int up);

/* the words of the cfg's block lines: tools/pb_modes/pbblocks.py's WORDS, in the same order (a test holds them so) */
static const char *const PB_W[] = {
    "start", "end", "shot", "anyshot", "switch", "every", "left", "played", "ballend", "drain", "timer", "combo",
    "startm", "endm", "addt", "sett", "setl", "mb", "save", "score", "set", "chg", "if", "gsnd", "lamp",
    "lampoff", "title", "coil", "log", "light", "unlight", "alloff", "fade", "show", "showoff", "sethits",
    "tstart", "tstop", "words", "hud", "ctr", "award", "panel", "snd", "music", "clip",
    "n", "v", "h", "sc", "tot", "sl", "b", "p", "tl", "cc", "cs", "o",
    "cmp", "and", "or", "not", "run", "can", "lit", "stock", "pl", "f",
    "pick", "fx", "gshow", "gauge", "prog", "mopen", "mclose", "pk", "place", "pass",
    "startn", "endn", "logn", "at", "st", "ap", "hold", "hear", "duck",
    "vchg", "vdone", "vres", "vplay", "onadd", "flip", "drop",
    "saver", "saveoff", "saved", "saveon", "dhit", "dst", NULL};
enum {
    PBW_START, PBW_END, PBW_SHOT, PBW_ANYSHOT, PBW_SWITCH, PBW_EVERY, PBW_LEFT, PBW_PLAYED, PBW_BALLEND, PBW_DRAIN,
    PBW_TIMER, PBW_COMBO,
    PBW_STARTM, PBW_ENDM, PBW_ADDT, PBW_SETT, PBW_SETL, PBW_MB, PBW_SAVE, PBW_SCORE, PBW_SET, PBW_CHG, PBW_IF,
    PBW_GSND, PBW_LAMP, PBW_LAMPOFF, PBW_TITLE, PBW_COIL, PBW_LOG, PBW_LIGHT, PBW_UNLIGHT, PBW_ALLOFF, PBW_FADE,
    PBW_SHOW, PBW_SHOWOFF, PBW_SETHITS, PBW_TSTART, PBW_TSTOP, PBW_WORDS, PBW_HUD, PBW_CTR, PBW_AWARD, PBW_PANEL,
    PBW_SND, PBW_MUSIC, PBW_CLIP,
    PBW_N, PBW_V, PBW_H, PBW_SC, PBW_TOT, PBW_SL, PBW_B, PBW_P, PBW_TL, PBW_CC, PBW_CS, PBW_O,
    PBW_CMP, PBW_AND, PBW_OR, PBW_NOT, PBW_RUN, PBW_CAN, PBW_LIT, PBW_STOCK, PBW_PL, PBW_F,
    PBW_PICK, PBW_FX, PBW_GSHOW, PBW_GAUGE, PBW_PROG, PBW_MOPEN, PBW_MCLOSE, PBW_PK,
    PBW_PLACE, PBW_PASS,                                          /* PAD-2038: last, so the others keep their numbers */
    PBW_STARTN, PBW_ENDN,                                         /* PAD-2240: start / end another of your modes */
    PBW_LOGN,                                                     /* PAD-2413: a log line of a number */
    PBW_AT,                                                       /* PAD-2392: Try it: this block runs now */
    PBW_ST, PBW_AP,                                               /* PAD-2367: a setting row, start_all modes played */
    PBW_HOLD, PBW_HEAR, PBW_DUCK,                                 /* PAD-2367: hold_ball, game_sounds, music_duck */
    PBW_VCHG, PBW_VDONE, PBW_VRES, PBW_VPLAY,                     /* PAD-2369: a variable changed, its video mode */
    PBW_ONADD, PBW_FLIP,                                          /* PAD-2369: an online count, the flippers */
    PBW_DROP,                                                     /* PAD-2691: drop targets */
    PBW_SAVER, PBW_SAVEOFF, PBW_SAVED, PBW_SAVEON,                /* PAD-2743: the full ball save, its stop, a ball saved, is one on */
    PBW_DHIT,                                                     /* PAD-2789: a drop target hit */
    PBW_DST,                                                      /* PAD-2748: are drop targets up, partly down or down */
    PBW_COUNT};

enum { PB_OWN_LAMP, PB_OWN_LIT, PB_OWN_SHOW };                    /* a held lamp's: a lamp block, the lit mode, show s */
#define PB_OWN_FX (PB_OWN_SHOW + PB_SHOWS)                        /* PAD-2036: the drawn show's */

/* PAD-2036: a drawn show's step (Spike 2's struct fx_step): its pattern, ms, two colours 0xRRGGBB (8 bits a channel), the
 * place it centres on (x 0-300, y 0-600), its pace, the GI (0 the game's, 1 dark, 2 flashing), its blend in from the last */
typedef bs_step_t pb_step_t;                                       /* PAD-2369: shared with Jersey Jack (blkshow.h) */

typedef struct {
    int l, owner, run;                                            /* run: taken while the mode ran (given back at its end) */
    uint32_t mode, rgb;                                           /* what it shows */
    uint32_t s_mode, s_rgb, s_leff, s_leff_rgb;                   /* the game's, given back */
    uint32_t f_from, f_to;
    double f0, f1;                                                /* a fade: from f_from at f0 to f_to at f1 */
} pb_held_t;

typedef struct {
    int on, run, fx, ms, size, n, ids[PB_SLAMPS];
    uint32_t c1, c2;
    double t0;
} pb_show_t;

typedef struct {
    int hat, a0, a1, a2, a3, body, end;                            /* the When word, its numbers, where the body is */
} pb_script_t;

typedef struct {
    int ms, when, nsteps, nalts[PB_STEPS], alts[PB_STEPS][PB_ALTS];
} pb_combo_t;

typedef struct pb_prog {
    char setk[32][24]; int nset;                                  /* PAD-2367: bset: the setting rows st reads, by key */
    long long code[PB_CODE];
    int ncode;
    char str[PB_STRS];
    int nstr;
    pb_script_t s[PB_SCRIPTS];
    int ns;
    pb_combo_t cb[PB_COMBOS];
    int ncb;
    int nvars, kept[PB_VARS], ntimers, nfiles, stock[PM_GM], nstock;   /* kept: 0 mode, 1 kept, 2 saved, 3 saved_all */
    char skey[PB_VARS][PS_KEY_MAX];                                     /* PAD-2133: a saved variable's key (bsave) */
    int nsaved, sv_p;                                                   /* ... how many; whose values it holds (-9: none) */
    unsigned sv_stamp;                                                  /* ... the store's clear count then */
    long long sv_last[PB_VARS];                                         /* ... each one's value as read or put */
    long long vlast[PB_VARS];                                           /* PAD-2369: as the last tick saw them (vchg) */
    int vknown, vid_over, flip_off;                                     /* PAD-2369: vlast taken, a play just over, flippers */
    int start[PB_VARS];                                                 /* PAD-2266: where each starts (bstart) */
    char file[PB_FILES][PM_PATH];
    void *chunk[PB_FILES];
    char title0[48], music0[PM_PATH];
    int panel0;
    /* the state */
    long long var[PB_VARS];
    double t_end[PB_TIMERS];
    double every_next[PB_SCRIPTS];
    int left_done[PB_SCRIPTS];
    int hits[256];
    int cstep[PB_COMBOS], chain;
    double cat[PB_COMBOS];
    pb_held_t held[PB_HELD];
    int nheld;
    pb_show_t show[PB_SHOWS];
    int lit, lit_sw, lit_lamp, lit_mode;
    uint32_t lit_rgb;
    int hold_coil;
    double hold_end, award_until;
    int ending;
    /* PAD-2036 */
    pb_step_t step[PB_FXS];
    int nstep, fxt_first[PB_FXT], fxt_n[PB_FXT], fxt_rep[PB_FXT], nfxt;
    int xy_l[PB_XY], xy_x[PB_XY], xy_y[PB_XY], nxy, gi_l[PB_GI], ngi;
    bs_run_t fx; int fx_t;                                        /* the show running, its table */
    int leff[PB_LEFFS], nleff;
    struct { int hold, def, secs, n; uint32_t rgb; char title[36], item[PB_MITEMS][32]; } menu[PB_MENUS];
    int nmenu;
    long long picked[PB_MENUS];
    struct pc_code *pc;                                                 /* PAD-2495: its own code, no scripts */
    blk_rt watch;                                                       /* PAD-2392: Try it's build only */
    int nwatch;
    char wkey[48];
} pb_t;

static struct {
    int live, up, depth, last_live, ball_done, clip_of;
    const char *end_why;                                          /* PAD-2495: why the mode ending now ends */
    int sw;                                                       /* ... and the switch being handled */
    int pass;                                                     /* PAD-2038: a place script let the game's mode run */
    unsigned char played[4][PM_GM];
    /* PAD-2036: the buttons a menu is driven with, and the menu open (menu_i: its mode, -1 none) */
    int btn[3];
    volatile int menu_i, menu_held;
    int menu_k, menu_sel, menu_secs;
    double menu_dead, menu_last;
    int keeps;                                                    /* PAD-2746: the saved values' store is open */
} PB = {.clip_of = -1, .btn = {-1, -1, -1}, .menu_i = -1};
/* PAD-2493: the list of modes a start shot opens is a menu too, of no mode's (menu_i = PB_LIST); pbselect.h fills it */
#define PB_LIST PM_MAX
#define PB_LIST_RGB 0xffd24a
static struct { char title[40], item[PB_MITEMS][40]; int n, mode[PB_MITEMS]; } PB_L;
static void sel_closed(int pick), sel_moved(void);
static long cd_pts(long v);                                       /* PAD-2496: pbcards.h */

/* PAD-2495: a mode's own code, pbcode.h */
struct pc_code;
static void pc_open(pm_mode_t *m, pb_t *b, const char *name);
static void pc_hat(int i, int hat);
static void pc_ball(int i, const char *what);
static void pc_idle(int i, int sw);
static void pc_tick(int i, double now, int live);
static void pc_game_mode(int i, int g, int on);
static int pc_place(int i, int g);

static void pb_buttons(const char *v) { sscanf(v, "%d %d %d", &PB.btn[0], &PB.btn[1], &PB.btn[2]); }

/* ------------------------------------------------------------------------------------------ load */
/* the player up, 0 before the game's places are known: a script's dry walk runs while the cfg is read */
static int pb_up(void)
{
    return PM.player_up ? *PM.player_up : 0;
}

static int pb_gm_ref(const char *t)
{
    if (t[1] != ':') return -1;
    return pm_gm_add(t[0], strtoul(t + 2, NULL, 16) + pb_bias);   /* bias: 0 while the cfg is read */
}

/* a text word: ' and the text, percent-encoded -> its place in the string pool */
static long long pb_text_tok(pb_t *b, const char *t)
{
    int at = b->nstr;
    for (t++; *t && b->nstr < PB_STRS - 1; t++) {
        int c = (unsigned char)*t;
        if (c == '%' && isxdigit((unsigned char)t[1]) && isxdigit((unsigned char)t[2])) {
            char h[3] = {t[1], t[2], 0};
            c = (int)strtol(h, NULL, 16);
            t += 2;
        }
        b->str[b->nstr++] = (char)c;
    }
    if (b->nstr >= PB_STRS - 1) return -1;
    b->str[b->nstr++] = 0;
    return at;
}

static const char *pb_str(pb_t *b, long long at)
{
    return at >= 0 && at < b->nstr ? b->str + at : "";
}

typedef struct { int i; pb_t *b; int pc, end, bad; } pb_x;

static long long pb_tok(pb_x *x)
{
    if (x->pc >= x->end) { x->bad = 1; return 0; }
    return x->b->code[x->pc++];
}

static void pb_body(pb_x *x, int ex);
static int pb_walk;                                               /* 1 while a script is only read through */

/* a mode's line of the cfg: 1 if it was one of the blocks' */
static int pb_cfg(pm_mode_t *m, const char *k, const char *v)
{
    if (strcmp(k, "bvars") && strcmp(k, "btimers") && strcmp(k, "bfile") && strcmp(k, "bstock") && strcmp(k, "bs")
        && strcmp(k, "bxy") && strcmp(k, "bgi") && strcmp(k, "bfx") && strcmp(k, "bmenu") && strcmp(k, "bbuttons")
        && strcmp(k, "bsave") && strcmp(k, "bstart") && strcmp(k, "bwatch") && strcmp(k, "bset")
        && strcmp(k, "bcode")) return 0;
    if (role != 1) return 1;                                     /* vidprog draws what pinprog shares: no program */
    if (!m->b) {
        m->b = calloc(1, sizeof(pb_t));
        if (!m->b) return 1;
        m->b->hold_coil = -1;
        m->b->sv_p = -9;
    }
    pb_t *b = m->b;
    if (!strcmp(k, "bvars")) {
        int w[PB_VARS];
        b->nvars = pm_list(v, w, PB_VARS);
        for (int i = 0; i < b->nvars; i++) b->kept[i] = w[i] < 0 || w[i] > 3 ? 1 : w[i];
    } else if (!strcmp(k, "bstart")) {                            /* PAD-2266: after bvars, one each */
        pm_list(v, b->start, PB_VARS);
        for (int i = 0; i < PB_VARS; i++) b->var[i] = b->start[i];
    } else if (!strcmp(k, "bsave")) {                              /* PAD-2133: <variable> <key> */
        int i = -1, off = 0;
        char key[PS_KEY_MAX];
        if (sscanf(v, "%d %47s%n", &i, key, &off) == 2 && i >= 0 && i < PB_VARS && ps_key_ok(key)) {
            snprintf(b->skey[i], sizeof b->skey[i], "%s", key);
            b->nsaved++;
        } else say("modes: %s: bsave %s: want <variable> <key>", m->title, v);
    } else if (!strcmp(k, "bwatch")) {                             /* PAD-2392: <blocks> <key> */
        if (sscanf(v, "%d %47[A-Za-z0-9_-]", &b->nwatch, b->wkey) != 2) b->nwatch = 0;
    } else if (!strcmp(k, "btimers")) {
        b->ntimers = atoi(v) < 0 ? 0 : atoi(v) > PB_TIMERS ? PB_TIMERS : atoi(v);
    } else if (!strcmp(k, "bcode")) {                             /* PAD-2495 */
        pc_open(m, b, v);
    } else if (!strcmp(k, "bfile")) {
        if (b->nfiles < PB_FILES) pm_file(b->file[b->nfiles++], v);
        PM.files = 1;
    } else if (!strcmp(k, "bxy")) {                               /* PAD-2036: id x y ... */
        int l, x, y, off = 0;
        while (b->nxy < PB_XY && sscanf(v, "%d %d %d%n", &l, &x, &y, &off) == 3) {
            if (l >= 0 && l < PB_LAMPS_MAX) { b->xy_l[b->nxy] = l; b->xy_x[b->nxy] = x; b->xy_y[b->nxy++] = y; }
            v += off;
        }
    } else if (!strcmp(k, "bgi")) {
        int w[PB_GI];
        b->ngi = pm_list(v, w, PB_GI);
        for (int j = 0; j < b->ngi; j++) b->gi_l[j] = w[j];
    } else if (!strcmp(k, "bfx")) {                               /* repeat n, then n steps of 9 numbers */
        int rep, n, off = 0;
        if (b->nfxt >= PB_FXT || sscanf(v, "%d %d%n", &rep, &n, &off) != 2) return 1;
        v += off;
        int first = b->nstep, got = 0;
        for (int j = 0; j < n && b->nstep < PB_FXS; j++) {
            pb_step_t *st = &b->step[b->nstep];
            unsigned a, c;
            if (sscanf(v, "%d %d %u %u %d %d %d %d %d%n", &st->fx, &st->ms, &a, &c, &st->x, &st->y, &st->rate, &st->gi,
                       &st->blend, &off) != 9) break;
            v += off;
            st->a = a; st->b = c;
            if (st->fx < 0 || st->fx >= BS_COUNT) continue;
            if (st->ms < 50) st->ms = 50;
            b->nstep++, got++;
        }
        b->fxt_first[b->nfxt] = first; b->fxt_n[b->nfxt] = got; b->fxt_rep[b->nfxt++] = rep;
    } else if (!strcmp(k, "bbuttons")) {
        sscanf(v, "%d %d %d", &PB.btn[0], &PB.btn[1], &PB.btn[2]);
    } else if (!strcmp(k, "bmenu")) {                             /* hold default seconds rgb n 'title 'item ... */
        int hold, def, secs, n, off = 0;
        unsigned rgb;
        char t[256];
        if (b->nmenu >= PB_MENUS || sscanf(v, "%d %d %d %u %d%n", &hold, &def, &secs, &rgb, &n, &off) != 5) return 1;
        v += off;
        typeof(b->menu[0]) *mn = &b->menu[b->nmenu];
        mn->hold = hold; mn->secs = secs < 3 ? 3 : secs; mn->rgb = rgb; mn->n = 0;
        for (int j = -1; j < n && sscanf(v, "%255s%n", t, &off) == 1; j++) {
            v += off;
            int at = b->nstr;
            if (pb_text_tok(b, t) < 0) break;
            if (j < 0) snprintf(mn->title, sizeof mn->title, "%s", b->str + at);
            else if (mn->n < PB_MITEMS) snprintf(mn->item[mn->n++], sizeof mn->item[0], "%s", b->str + at);
            b->nstr = at;                                         /* kept in the menu, not the pool */
        }
        if (mn->n < 1) snprintf(mn->item[mn->n++], sizeof mn->item[0], "OK");
        mn->def = def >= 1 && def <= mn->n ? def : 1;
        b->nmenu++;
    } else if (!strcmp(k, "bset")) {                              /* PAD-2367: bset 'key 'key... */
        int off = 0;
        while (b->nset < 32 && sscanf(v, " '%23s%n", b->setk[b->nset], &off) == 1) { b->nset++; v += off; }
    } else if (!strcmp(k, "bstock")) {
        char t[40];
        int off = 0;
        while (b->nstock < PM_GM && sscanf(v, "%39s%n", t, &off) == 1) {
            int g = pb_gm_ref(t);
            if (g >= 0) b->stock[b->nstock++] = g;
            v += off;
        }
    } else {                                                      /* bs <hat> <body> */
        if (b->ns >= PB_SCRIPTS) { say("modes: %s: more than %d scripts, the rest left out", m->title, PB_SCRIPTS); return 1; }
        int start = b->ncode, nstr = b->nstr, bad = 0, off = 0;
        char t[256];
        static unsigned char words[PB_CODE];
        memset(words, 0, sizeof words);
        while (!bad && sscanf(v, "%255s%n", t, &off) == 1) {
            v += off;
            long long tok;
            if (b->ncode >= PB_CODE) { bad = 1; break; }
            if (t[0] == '\'') tok = pb_text_tok(b, t), bad = tok < 0;
            else if ((t[0] == 't' || t[0] == 'm') && t[1] == ':') tok = pb_gm_ref(t), bad = tok < 0;
            else if (t[0] == '-' || isdigit((unsigned char)t[0])) tok = strtoll(t, NULL, 10);
            else {
                tok = -1;
                for (int w = 0; PB_W[w]; w++) if (!strcmp(PB_W[w], t)) { tok = w; break; }
                bad = tok < 0;
                words[b->ncode - start] = tok == PBW_SAVED || tok == PBW_SAVER;
            }
            b->code[b->ncode++] = tok;
        }
        for (int c = start; c < b->ncode; c++) if (words[c - start]) PM.want_saved = 1;      /* PAD-2743 */
        pb_script_t *s = &b->s[b->ns];
        pb_x x = {(int)(m - PM.m), b, start, b->ncode, bad};
        s->hat = (int)pb_tok(&x);
        s->a0 = s->a1 = 0;
        switch (s->hat) {
        case PBW_SHOT: case PBW_PLAYED: s->a0 = (int)pb_tok(&x); s->a1 = (int)pb_tok(&x); break;
        case PBW_SWITCH: case PBW_EVERY: case PBW_LEFT: case PBW_TIMER: case PBW_PICK: case PBW_SAVED: s->a0 = (int)pb_tok(&x); break;
        case PBW_VCHG:                                            /* PAD-2369: vchg <var> <test> <value> <when> */
            s->a0 = (int)pb_tok(&x); s->a1 = (int)pb_tok(&x); s->a2 = (int)pb_tok(&x); s->a3 = (int)pb_tok(&x);
            if (s->a0 < 0 || s->a0 >= PB_VARS) x.bad = 1;
            break;
        case PBW_PLACE:                                           /* PAD-2038: place t:<hex> */
            s->a0 = (int)pb_tok(&x);
            if (s->a0 >= 0 && s->a0 < PM.ngm) PM.gm[s->a0].claimed = 1; else x.bad = 1;
            break;
        case PBW_DHIT:                                            /* PAD-2789: dhit <when> <n>, then <switch> <made = down?> each */
            s->a0 = (int)pb_tok(&x); s->a1 = (int)pb_tok(&x);
            s->a2 = x.pc;                                         /* where its switches stand in the code */
            for (int k = 0; k < 2 * s->a1 && !x.bad; k++) (void)pb_tok(&x);
            break;
        case PBW_COMBO: {
            if (b->ncb >= PB_COMBOS) { x.bad = 1; break; }
            pb_combo_t *c = &b->cb[b->ncb];
            s->a0 = b->ncb;
            (void)pb_tok(&x);                                     /* its number: they come in order */
            c->ms = (int)pb_tok(&x);
            c->when = (int)pb_tok(&x);
            c->nsteps = (int)pb_tok(&x);
            if (c->nsteps < 1 || c->nsteps > PB_STEPS) { x.bad = 1; break; }
            for (int k = 0; k < c->nsteps && !x.bad; k++) {
                int n = (int)pb_tok(&x);
                c->nalts[k] = 0;
                for (int j = 0; j < n; j++) {
                    int sw = (int)pb_tok(&x);
                    if (c->nalts[k] < PB_ALTS) c->alts[k][c->nalts[k]++] = sw;
                }
            }
            if (!x.bad) b->ncb++;
            break;
        }
        case PBW_START: case PBW_END: case PBW_ANYSHOT: case PBW_BALLEND: case PBW_DRAIN:
        case PBW_VDONE: break;
        default: x.bad = 1;
        }
        s->body = x.pc;
        s->end = b->ncode;
        pb_walk = 1;
        pb_body(&x, 0);                                           /* walked once, doing nothing: it reads to its end */
        pb_walk = 0;
        if (bad || x.bad || x.pc != b->ncode) {
            say("modes: %s: a script of its blocks cannot be read (%s): left out", m->title, bad ? t : "its shape");
            b->ncode = start;
            b->nstr = nstr;
            return 1;
        }
        b->ns++;
    }
    return 1;
}

/* after load: what the mode's settings had, that its blocks change while it runs */
static void pb_loaded(pm_mode_t *m)
{
    pb_t *b = m->b;
    if (!b) return;
    snprintf(b->title0, sizeof b->title0, "%s", m->title);
    snprintf(b->music0, sizeof b->music0, "%s", m->music);
    b->panel0 = m->panel;
    if (b->nwatch && blk_rt_open(&b->watch, b->wkey, b->nwatch, b->nvars, b->ntimers) && !now_frozen)
        now_frozen = b->watch.f + 14;
    if (b->pc) return;                                            /* PAD-2495: pc_open said it */
    say("modes: %s: blocks, %d script%s, %d variable%s, %d timer%s, %d file%s of its own", m->title, b->ns,
        b->ns == 1 ? "" : "s", b->nvars, b->nvars == 1 ? "" : "s", b->ntimers, b->ntimers == 1 ? "" : "s",
        b->nfiles, b->nfiles == 1 ? "" : "s");
    if (b->nfxt || b->nmenu)
        say("modes: %s: %d drawn light show%s (%d steps) over %d placed lamps, %d GI; %d menu%s", m->title, b->nfxt,
            b->nfxt == 1 ? "" : "s", b->nstep, b->nxy, b->ngi, b->nmenu, b->nmenu == 1 ? "" : "s");
}

/* ------------------------------------------------------------------------------------------ lamps */
static void pb_paint(int l, uint32_t mode, uint32_t rgb)
{
    if (PM.lamp_colors) ac_set(0, l, rgb, 1);
    if (PM.lamp_modes[l] != mode) PM.lamp_set((unsigned)l, (unsigned)mode);
    if (PM.leff_modes && PM.leff_colors) { PM.leff_modes[l] = mode; ac_set(1, l, rgb, 1); }
}

static pb_held_t *pb_take(pb_t *b, int l, int owner, int run)
{
    if (l < 0 || l >= PB_LAMPS_MAX) return NULL;
    for (int k = 0; k < b->nheld; k++)
        if (b->held[k].l == l) { b->held[k].owner = owner; b->held[k].run = run; b->held[k].f1 = 0; return &b->held[k]; }
    if (b->nheld >= PB_HELD) return NULL;
    pb_held_t *h = &b->held[b->nheld++];
    memset(h, 0, sizeof *h);
    h->l = l; h->owner = owner; h->run = run;
    h->s_mode = PM.lamp_modes[l];
    h->s_rgb = PM.lamp_colors ? ac_orig(0, l) : 0;
    if (PM.leff_modes && PM.leff_colors) { h->s_leff = PM.leff_modes[l]; h->s_leff_rgb = ac_orig(1, l); }
    h->mode = h->s_mode; h->rgb = h->s_rgb;
    return h;
}

static void pb_give_at(pb_t *b, int k)
{
    pb_held_t *h = &b->held[k];
    if (PM.lamp_colors) ac_put(0, h->l, h->s_rgb);
    PM.lamp_set((unsigned)h->l, (unsigned)h->s_mode);
    if (PM.leff_modes && PM.leff_colors) { PM.leff_modes[h->l] = h->s_leff; ac_put(1, h->l, h->s_leff_rgb); }
    b->held[k] = b->held[--b->nheld];
}

/* lamps back to the game: which -1 every one, else those of an owner (show s: PB_OWN_SHOW + s); run: only those
 * taken while the mode ran */
static void pb_give(pb_t *b, int which, int only_run, int lamp)
{
    for (int k = b->nheld - 1; k >= 0; k--) {
        pb_held_t *h = &b->held[k];
        if (lamp >= 0 && h->l != lamp) continue;
        if (which >= 0 && h->owner != which) continue;
        if (only_run && !h->run) continue;
        pb_give_at(b, k);
    }
}

static uint32_t pb_mix(uint32_t a, uint32_t c, double f)
{
    uint32_t out = 0;
    if (f < 0) f = 0;
    if (f > 1) f = 1;
    for (int sh = 0; sh <= 16; sh += 8) {
        int x = (int)((a >> sh) & 15), y = (int)((c >> sh) & 15);
        out |= (uint32_t)((int)(x + (y - x) * f + 0.5) & 15) << sh;
    }
    return out;
}

static double pb_tri(double t)                                    /* 0 at 0 and 1, 1 at 0.5: a smooth enough wave */
{
    t -= (long)t;
    if (t < 0) t += 1;
    return 1 - (t < 0.5 ? 1 - 2 * t : 2 * t - 1);
}

static void pb_show_paint(pb_t *b, int s, double now)
{
    pb_show_t *w = &b->show[s];
    double t = w->ms > 0 ? (now - w->t0) * 1000.0 / w->ms : 0;
    t -= (long)t;
    int n = w->n, cnt = (int)(t * (n + 1));
    for (int k = 0; k < n; k++) {
        uint32_t c = w->c2;
        double f = 0;
        int solid = 0;
        switch (w->fx) {
        case 0: solid = -1; break;                                                         /* dark */
        case 1: c = w->c1; solid = 1; break;                                               /* fill */
        case 2: { int head = (int)(t * n); if (((head - k) % n + n) % n < w->size) c = w->c1; solid = 1; break; }
        case 3: f = pb_tri(t - (double)k / n); c = pb_mix(w->c2, w->c1, f); solid = 1; break;
        case 4: if (k < cnt) c = w->c1; solid = 1; break;                                  /* rise */
        case 5: if (k < n - cnt) c = w->c1; solid = 1; break;                              /* drain */
        case 6: f = pb_tri(t); c = pb_mix(w->c2, w->c1, f); solid = 1; break;              /* breathe */
        }
        for (int j = 0; j < b->nheld; j++)
            if (b->held[j].l == w->ids[k] && b->held[j].owner == PB_OWN_SHOW + s) {
                b->held[j].rgb = c;
                b->held[j].mode = solid < 0 || !(c & 0x0f0f0f) ? 0 : 1;
            }
    }
}

/* ------------------------------------------------------------------------------------------ PAD-2036: drawn shows */
/* the patterns are blkshow.h's, 8 bits a channel, over the lamps' places; painted 4 bits */
static uint32_t fx_4bit(uint32_t c)                               /* 8 bits a channel -> the game's 0-15 */
{
    uint32_t out = 0;
    for (int sh = 0; sh <= 16; sh += 8) out |= ((((c >> sh) & 255u) * 15u + 127u) / 255u) << sh;
    return out;
}

static int pb_held_at(pb_t *b, int l)
{
    for (int k = 0; k < b->nheld; k++) if (b->held[k].l == l) return k;
    return -1;
}

static void pb_fx_stop(pb_t *b)
{
    b->fx.on = 0;
    pb_give(b, PB_OWN_FX, 0, -1);
}

/* a drawn show (table t) from its start: the placed lamps no block holds are taken (the game's state kept for after) */
static void pb_fx_start(pm_mode_t *m, pb_t *b, int t, double now)
{
    if (t < 0 || t >= b->nfxt || b->fxt_n[t] < 1) return;
    pb_fx_stop(b);
    b->fx_t = t;
    bs_start(&b->fx, b->fxt_rep[t], m->on, now);                  /* on and on only while the mode runs */
    int took = 0;
    for (int k = 0; k < b->nxy; k++)
        if (pb_held_at(b, b->xy_l[k]) < 0 && pb_take(b, b->xy_l[k], PB_OWN_FX, 0)) took++;
    say("modes: %s: drawn light show %d, %d step(s) over %d placed lamps (%d taken), %s", m->title, t + 1, b->fxt_n[t],
        b->nxy, took, b->fx.forever ? "until the mode ends" : b->fx.left > 1 ? "more than once" : "once");
}

static void pb_fx_tick(pm_mode_t *m, pb_t *b, double now)
{
    if (!b->fx.on) return;
    const pb_step_t *steps = &b->step[b->fxt_first[b->fx_t]];
    unsigned t = 0;
    if (!bs_tick(&b->fx, steps, b->fxt_n[b->fx_t], now, &t)) {
        pb_fx_stop(b);
        say("modes: %s: drawn light show over, %.0f ms", m->title, (now - b->fx.t0) * 1000.0);
        return;
    }
    const pb_step_t *st = &steps[b->fx.step];
    for (int k = 0; k < b->nxy; k++) {
        uint32_t c = fx_4bit(bs_now(&b->fx, steps, b->xy_x[k], b->xy_y[k], k, t));
        pb_paint(b->xy_l[k], c ? 1u : 0u, c);
    }
    for (int k = 0; k < b->ngi; k++) {
        int l = b->gi_l[k], at = pb_held_at(b, l);
        if (st->gi == BS_GI_KEEP) { if (at >= 0 && b->held[at].owner == PB_OWN_FX) pb_give_at(b, at); continue; }
        if (at >= 0 && b->held[at].owner != PB_OWN_FX) continue;  /* a block's own lamp stays its */
        if (at < 0 && !pb_take(b, l, PB_OWN_FX, 0)) continue;
        int lit = bs_gi_lit(st, t);
        pb_paint(l, lit ? 1u : 0u, lit ? 0x0f0f0fu : 0u);
    }
}

/* ------------------------------------------------------------------------------------------ PAD-2036: menus */
/* PAD-2240: may mode j start now, asked by mode i's blocks? As pm_eligible, but the asker (and the mode it runs
 * inside) is not in the way: one mode starting another runs beside it, as a mode inside another does. */
static int pb_eligible_beside(int j, int i)
{
    pm_mode_t *o = &PM.m[j];
    int up_i = PM.m[i].inside;
    if (o->on) return 0;
    if (o->inside >= 0) return PM.m[o->inside].on;
    for (int k = 0; k < PM.n; k++)
        if (k != i && k != up_i && PM.m[k].on && PM.m[k].inside < 0) return 0;
    return 1;
}

static void pb_run(int i, int s);

/* PAD-2369: the flippers off while any mode has them off (a FAST Neuron: a line for each driver; the other boards'
 * one switch is every coil's, so their editor has no such block) */
static void pb_flips(void)
{
    int off = 0;
    for (int i = 0; i < PM.n; i++) if (PM.m[i].b && PM.m[i].b->flip_off) off = 1;
    if (!PM.fast) return;
    if (PB.menu_held && !C.ok) off = 1;                            /* a menu with no video mode installed: only these */
    fast_flippers(off, PB.btn[0], PB.btn[1], PB.menu_held && C.ok);
}

static void pb_menu_share(void)
{
    if (!PM.sh) return;
    if (PB.menu_i < 0) { PM.sh->menu.on = 0; PM.sh->seq++; return; }
    if (PB.menu_i == PB_LIST) {
        snprintf(PM.sh->menu.title, sizeof PM.sh->menu.title, "%s", PB_L.title);
        for (int j = 0; j < PB_L.n; j++) snprintf(PM.sh->menu.item[j], sizeof PM.sh->menu.item[j], "%s", PB_L.item[j]);
        PM.sh->menu.n = PB_L.n;
        PM.sh->menu.sel = PB.menu_sel;
        PM.sh->menu.rgb = PB_LIST_RGB;
        PM.sh->menu.secs = PB.menu_secs;
        PM.sh->menu.on = 1;
        PM.sh->seq++;
        return;
    }
    pb_t *b = PM.m[PB.menu_i].b;
    typeof(b->menu[0]) *mn = &b->menu[PB.menu_k];
    snprintf(PM.sh->menu.title, sizeof PM.sh->menu.title, "%s", mn->title);
    for (int j = 0; j < mn->n && j < PB_MITEMS; j++) snprintf(PM.sh->menu.item[j], sizeof PM.sh->menu.item[j], "%s", mn->item[j]);
    PM.sh->menu.n = mn->n;
    PM.sh->menu.sel = PB.menu_sel;
    PM.sh->menu.rgb = mn->rgb;
    PM.sh->menu.secs = PB.menu_secs;
    PM.sh->menu.on = 1;
    PM.sh->seq++;
}

static void pb_menu_open(int i, int k, double now)
{
    pb_t *b = PM.m[i].b;
    if (k < 0 || k >= b->nmenu) return;
    if (PB.menu_i >= 0) { say("modes: %s: menu %d not opened: another is open", PM.m[i].title, k + 1); return; }
    if (PB.btn[0] < 0 || PB.btn[1] < 0 || PB.btn[2] < 0) { say("modes: %s: no buttons for a menu", PM.m[i].title); return; }
    PB.menu_k = k;
    PB.menu_sel = b->menu[k].def - 1;
    PB.menu_dead = now + b->menu[k].secs;
    PB.menu_secs = b->menu[k].secs;
    PB.menu_last = now;
    PB.menu_held = b->menu[k].hold != 2 && !playing;              /* not while a video mode has the coils */
    PB.menu_i = i;
    if (PB.menu_held) { if (PM.fast && !C.ok) pb_flips(); else coils(0); }
    pb_menu_share();
    say("modes: %s: menu %d \"%s\" open, %d choice(s), %s", PM.m[i].title, k + 1, b->menu[k].title, b->menu[k].n,
        PB.menu_held ? "the ball held (the flippers and coils off)" : "the flippers still flip");
}

/* the open menu shut: pick 1 its choice picked (its When-picked scripts run), 0 closed with none */
static void pb_menu_close(int pick)
{
    int i = PB.menu_i, k = PB.menu_k;
    if (i < 0) return;
    int back = PB.menu_held;
    PB.menu_held = 0;
    if (back) { if (PM.fast && !C.ok) pb_flips(); else coils(1); }
    PB.menu_i = -1;
    pb_menu_share();
    if (i == PB_LIST) { sel_closed(pick); return; }
    pb_t *b = PM.m[i].b;
    if (!pick) { say("modes: %s: menu %d closed", PM.m[i].title, k + 1); return; }
    b->picked[k] = PB.menu_sel + 1;
    say("modes: %s: menu %d: picked %lld \"%s\"", PM.m[i].title, k + 1, b->picked[k], b->menu[k].item[PB.menu_sel]);
    for (int s = 0; s < b->ns; s++) if (b->s[s].hat == PBW_PICK && b->s[s].a0 == k) pb_run(i, s);
}

/* a button made while a menu is open: 1 when the menu took it */
static int pb_menu_key(int sw)
{
    if (PB.menu_i < 0 || sw < 0) return 0;
    int n = PB.menu_i == PB_LIST ? PB_L.n : PM.m[PB.menu_i].b->menu[PB.menu_k].n;
    if (sw == PB.btn[0]) PB.menu_sel = (PB.menu_sel + n - 1) % n;
    else if (sw == PB.btn[1]) PB.menu_sel = (PB.menu_sel + 1) % n;
    else if (sw == PB.btn[2]) { pb_menu_close(1); return 1; }
    else return 0;
    if (PB.menu_i == PB_LIST) sel_moved();                        /* PAD-2496 */
    pb_menu_share();
    return 1;
}

/* the board's thread: a button the game is not to see while a menu is open (Action always; the flippers when held) */
static int pm_menu_hides(int sw)
{
    if (PB.menu_i < 0 || sw < 0) return 0;
    return sw == PB.btn[2] || (PB.menu_held && (sw == PB.btn[0] || sw == PB.btn[1]));
}

static void pb_menu_tick(double now)
{
    if (PB.menu_i < 0) return;
    pm_mode_t *m = PB.menu_i == PB_LIST ? NULL : &PM.m[PB.menu_i];
    if (m && m->on && m->clock) m->t_end += now - PB.menu_last;     /* any open menu: the clock stands still (JJP, Spike 2) */
    PB.menu_last = now;
    int secs = (int)(PB.menu_dead - now + 0.999);
    if (secs != PB.menu_secs) { PB.menu_secs = secs < 0 ? 0 : secs; pb_menu_share(); }
    if (now >= PB.menu_dead) { say("modes: %s: the menu's time ran out", m ? m->title : "the list"); pb_menu_close(1); }
}

/* ------------------------------------------------------------------------------------------ the screen */
static void pb_line(int k, int owner, const char *s, uint32_t rgb)
{
    if (!PM.sh || k < 0 || k >= 8) return;
    snprintf(PM.sh->line[k].s, sizeof PM.sh->line[k].s, "%s", s);
    PM.sh->line[k].rgb = rgb;
    PM.sh->line[k].mode = s[0] ? owner + 1 : 0;
    PM.sh->seq++;
}

static void pb_num(char *out, size_t cap, const char *text, int has, long long v)
{
    char d[32], c[40];
    snprintf(d, sizeof d, "%lld", v < 0 ? -v : v);
    int n = (int)strlen(d), k = 0;
    if (v < 0) c[k++] = '-';
    for (int i = 0; i < n; i++) { c[k++] = d[i]; if ((n - i - 1) % 3 == 0 && i < n - 1) c[k++] = ','; }
    c[k] = 0;
    if (!has) snprintf(out, cap, "%s", text);
    else if (text[0]) snprintf(out, cap, "%s %s", text, c);
    else snprintf(out, cap, "%s", c);
}

static void pb_clip(int i, int f, int loop)
{
    pm_mode_t *m = &PM.m[i];
    if (!PM.sh) return;
    if (f < 0 || f >= m->b->nfiles) {
        if (PB.clip_of >= 0) say("modes: %s: the clip off", m->title);
        PM.sh->clip_on = 0; PB.clip_of = -1;
    } else {
        snprintf(PM.sh->clip, sizeof PM.sh->clip, "%s", m->b->file[f]);
        PM.sh->clip_loop = loop;
        PM.sh->clip_on = 1;
        PM.sh->clip_seq++;
        PB.clip_of = i;
        say("modes: %s: clip %s over the screen, %s", m->title, m->b->file[f], loop ? "looping" : "once");
    }
    PM.sh->seq++;
}

/* ------------------------------------------------------------------------------------------ sounds, coils */
static void pb_sound(int i, int f)
{
    pb_t *b = PM.m[i].b;
    if (f < 0 || f >= b->nfiles || !pm_mix()) return;
    int ch = pm_channel();
    if (ch < 0) { say("modes: no mixer channel for %s", b->file[f]); return; }
    if (!b->chunk[f]) {
        char p[700];
        pm_path(p, sizeof p, b->file[f]);
        void *rw = mx.RWFromFile(p, "rb");
        b->chunk[f] = rw ? mx.LoadWAV_RW(rw, 1) : NULL;
        if (!b->chunk[f]) { say("modes: cannot load %s (%s)", p, mx.GetError()); return; }
    }
    mx.Volume(ch, mx.Volume(2, -1));
    int got = mx.PlayChannelTimed(ch, b->chunk[f], 0, -1);
    say("modes: %s: sound file %s playing on channel %d", PM.m[i].title, b->file[f], got);
}

/* PAD-2691: drop targets stood up, or knocked down.  One entry a coil, fired a third of a second apart so two never pull
 * at once; a coil at most once a second.  One already where it was asked to be is left alone, and one that did not get
 * there is tried again, three times in all.  Only with a ball in play and no tilt. */
#define PB_DROPS 24
#define PB_DROP_SW 8
typedef struct { int on, up, coil, down_is, n, sw[PB_DROP_SW], tries, of; double due; } pb_drop_t;
static pb_drop_t pb_dq[PB_DROPS];
static double pb_dgap, pb_dlast[256];

static void pb_drop_ask(int of, int up, int coil, int down_is, int n, const int *sw)
{
    int at = -1;
    for (int k = 0; k < PB_DROPS; k++) {
        pb_drop_t *d = &pb_dq[k];
        if (!d->on) { if (at < 0) at = k; continue; }
        int same = d->coil == coil;
        for (int a = 0; a < d->n; a++) for (int c = 0; c < n; c++) if (d->sw[a] == sw[c]) same = 1;
        if (same) { d->on = 0; if (at < 0) at = k; }              /* the newest word on a target is the one that counts */
    }
    if (at < 0) { say("modes: too many drop targets at once: coil %d left out", coil); return; }
    pb_drop_t *d = &pb_dq[at];
    memset(d, 0, sizeof *d);
    d->on = 1; d->of = of; d->up = up; d->coil = coil; d->down_is = down_is; d->n = n;
    memcpy(d->sw, sw, (size_t)n * sizeof *sw);
}

/* 1 its targets are where they were asked to be, 0 one is not, -1 the board has not said about all of them */
static int pb_drop_there(const pb_drop_t *d)
{
    int there = d->n ? 1 : -1;
    for (int k = 0; k < d->n; k++) {
        if (d->sw[k] < 0 || d->sw[k] > 255 || !PL.told[d->sw[k]]) there = -1;
        else if (((PL.down[d->sw[k]] != 0) == (d->down_is != 0)) == (d->up != 0)) return 0;
    }
    return there;
}

static void pb_drop_tick(int live)
{
    double now = now_s();
    for (int k = 0; k < PB_DROPS; k++) {
        pb_drop_t *d = &pb_dq[k];
        if (!d->on) continue;
        const char *who = PM.m[d->of].title, *way = d->up ? "up" : "down";
        if (!live) { say("modes: %s: drop targets, coil %d: left alone (no ball in play)", who, d->coil); d->on = 0; continue; }
        if (now < d->due || now < pb_dgap) continue;
        int there = pb_drop_there(d);
        if (there == 1 || (there < 0 && d->tries)) {
            say("modes: %s: drop targets, coil %d: %s%s", who, d->coil, there < 0 ? "asked " : d->tries ? "" : "already ", way);
            d->on = 0;
            continue;
        }
        if (d->tries >= 3) { say("modes: %s: drop targets, coil %d: not %s after 3 tries", who, d->coil, way); d->on = 0; continue; }
        if (d->coil < 256 && pb_dlast[d->coil] > 0 && now - pb_dlast[d->coil] < 1.0) continue;
        d->tries++;
        say("modes: %s: drop targets %s: coil %d fires (try %d)", who, way, d->coil, d->tries);
        pm_coil(d->coil);
        if (d->coil < 256) pb_dlast[d->coil] = now;
        d->due = now + 1.0;
        pb_dgap = now + 0.3;
    }
}

static void pb_coil(int i, int coil, int ms)
{
    pb_t *b = PM.m[i].b;
    if (ms <= 0) { pm_coil(coil); return; }
    if (!PM.sol_general) { say("modes: no coil hold (the cfg has no place for it)"); return; }
    if (ms < 100) ms = 100;
    if (ms > 5000) ms = 5000;
    PM.sol_general((unsigned)coil, 60, 40, 25, (unsigned)(ms - 40));
    b->hold_coil = coil;
    b->hold_end = now_s() + ms / 1000.0;
    say("modes: %s: coil %d held %d ms", PM.m[i].title, coil, ms);
}

/* ------------------------------------------------------------------------------------------ the walk */
/* ------------------------------------------------------------------------------------------ a mode's ball save (PAD-2743)
 * With its light, its grace, its limit and its stop. The game's own ball save does the saving: its timer is kept at what
 * ours has left, light and grace together, and a longer one of the game's own goes on when ours is over. The light is
 * ours for as long as it runs: lit, blinking at the end, dark in the grace. Its timer counts whole seconds. */
#define BV_LAMPS 8
static struct {
    int on, hand, most, n, nl, state;
    double flash, grace, end, game_end;
    char who[40];
    pb_held_t l[BV_LAMPS];
    unsigned seen;                                                /* PM.saved_n already told */
    double hand_at;                                               /* the ball given back is the player's to launch, since */
    int hand_in;
} BV;

static int bv_lit(void) { return BV.on && now_s() < BV.end; }

static double bv_left(void) { uint8_t *t = pm_save_timer(); return t ? *t : 0; }

static void bv_set(double secs)
{
    uint8_t *t = pm_save_timer();
    int s = secs <= 0 ? 0 : secs > 250 ? 250 : (int)(secs + 0.999);
    if (t) *t = (uint8_t)s;
    else if (s && PM.save_add) PM.save_add((unsigned)s);
}

static void bv_ask(double now)
{
    double want = (BV.end + BV.grace > BV.game_end ? BV.end + BV.grace : BV.game_end) - now, left = bv_left();
    if (left < want || left > want + 1) bv_set(want);
}

static void bv_light(int on)                                      /* -1: back to the game */
{
    for (int k = 0; k < BV.nl; k++) {
        pb_held_t *h = &BV.l[k];
        if (on >= 0) { pb_paint(h->l, on ? 1 : 0, 0xffffff); continue; }
        if (PM.lamp_colors) ac_put(0, h->l, h->s_rgb);
        PM.lamp_set((unsigned)h->l, (unsigned)h->s_mode);
        if (PM.leff_modes && PM.leff_colors) { PM.leff_modes[h->l] = h->s_leff; ac_put(1, h->l, h->s_leff_rgb); }
    }
}

static void bv_over(const char *why, int ball_ended)
{
    if (!BV.on) return;
    bv_light(-1);
    BV.on = 0;
    double own = BV.game_end - now_s();
    if (!ball_ended && pm_save_timer()) bv_set(own > 0 ? own : 0);
    say("modes: ball save of %s over (%s): %d saved", BV.who, why, BV.n);
    if (!ball_ended && own > 0) say("modes: ball save: the game's own has %.0f s left", own);
}

static void bv_tick(double now)
{
    if (!BV.on) return;
    double left = BV.end - now;
    if (left + BV.grace <= 0) { bv_over("its time is up", 0); return; }
    if (left + BV.grace > 1 && bv_left() < left + BV.grace - 1) bv_ask(now);      /* its last second is a whole one */
    int state = left <= 0 ? 0 : left > BV.flash ? 1 : 2 + (int)((long long)(now * 8) % 2);
    if (state != BV.state) {
        int a = state > 2 ? 2 : state, c = BV.state > 2 ? 2 : BV.state;
        if (a != c) say("modes: ball save: the light %s", a == 0 ? "is out" : a == 1 ? "is on" : "blinks");
        BV.state = state;
    }
    bv_light(state == 1 || state == 3);
}

/* a: seconds, flash ms, grace ms, launched by the player, keep one that runs, at most (0 no limit) */
static void bv_start(pm_mode_t *m, const int *a, const int *l, int nl)
{
    double now = now_s();
    if (a[4] && bv_lit()) { say("modes: %s: ball save: one is running with %.1f s left, kept as it is", m->title, BV.end - now); return; }
    if (!PM.save_add || !PM.tm_running || !PM.ball_save_mode) { say("modes: %s: ball save refused: this game has no ball save to ask", m->title); return; }
    if (a[0] < 1 || !PM.live_balls || *PM.live_balls < 1) { say("modes: %s: ball save refused: no ball is in play", m->title); return; }
    double game_end = now + bv_left();                            /* the game's own, which ours never cuts short */
    if (BV.on) { bv_light(-1); game_end = BV.game_end; }
    snprintf(BV.who, sizeof BV.who, "%s", m->title);
    BV.nl = nl;
    for (int k = 0; k < nl; k++) {
        pb_held_t *h = &BV.l[k];
        h->l = l[k];
        h->s_mode = PM.lamp_modes[l[k]];
        h->s_rgb = PM.lamp_colors ? ac_orig(0, l[k]) : 0;
        if (PM.leff_modes && PM.leff_colors) { h->s_leff = PM.leff_modes[l[k]]; h->s_leff_rgb = ac_orig(1, l[k]); }
    }
    BV.flash = a[1] / 1000.0; BV.grace = a[2] / 1000.0; BV.hand = a[3]; BV.most = a[5];
    BV.n = 0; BV.end = now + a[0]; BV.game_end = game_end; BV.state = -1; BV.on = 1;
    bv_ask(now);
    say("modes: %s: ball save %d s, flashing its last %d ms, grace %d ms, light %d, %s%.0d%s%s", m->title, a[0], a[1], a[2],
        nl ? l[0] : -1, a[5] ? "at most " : "no limit", a[5], a[5] ? " saved" : "", a[3] ? ", launched by the player" : "");
    bv_tick(now);
}

static void bv_stop(pm_mode_t *m)
{
    double now = now_s();
    if (!BV.on) return;
    if (BV.end > now + BV.flash) { BV.end = now + BV.flash; bv_ask(now); }
    say("modes: %s: ball save stopped: %d ms of its light left, then %d ms of grace", m->title,
        BV.end > now ? (int)((BV.end - now) * 1000 + 0.5) : 0, (int)(BV.grace * 1000 + 0.5));
    bv_tick(now);
}

static int pb_when(int when, int ran);

/* the game gave a drained ball back, whoever's ball save it is */
static void bv_saved(double now)
{
    for (int i = 0; i < PM.n; i++) {
        pb_t *b = PM.m[i].b;
        for (int s = 0; b && s < b->ns; s++) if (b->s[s].hat == PBW_SAVED && pb_when(b->s[s].a0, PM.m[i].on)) pb_run(i, s);
    }
    if (!BV.on) return;
    BV.n++;
    say("modes: ball save of %s: ball %d saved", BV.who, BV.n);
    if (BV.hand) { BV.hand_at = now; BV.hand_in = 0; }
    if (BV.most > 0 && BV.n >= BV.most) bv_over("its limit is reached", 0); else bv_ask(now);
}

/* the ball it gave back waits for the plunge: until it has left the lane, or 15 s with no ball seen there */
static int bv_hand(double now)
{
    if (BV.hand_at <= 0) return 0;
    int in = PG.lane >= 0 && PG.lv[PG.lane];
    if (in && !BV.hand_in) { BV.hand_in = 1; say("modes: ball save: the ball waits in the lane for the player"); }
    else if (!in && (BV.hand_in || now - BV.hand_at > 15)) {
        say("modes: ball save: %s", BV.hand_in ? "the player launched it" : "no ball was seen in the lane");
        BV.hand_at = 0;
    }
    return BV.hand_at > 0;
}

static long long pb_val(pb_x *x)
{
    pm_mode_t *m = &PM.m[x->i];
    pb_t *b = x->b;
    long long w = pb_tok(x), k;
    switch (w) {
    case PBW_N: return pb_tok(x);
    case PBW_V: k = pb_tok(x); return k >= 0 && k < b->nvars ? b->var[k] : 0;
    case PBW_H: k = pb_tok(x); return k >= 0 && k < 256 ? b->hits[k] : 0;
    case PBW_ST: k = pb_tok(x); return k >= 0 && k < b->nset ? ms_value(&PM.m[x->i], b->setk[k]) : 0;   /* PAD-2367 */
    case PBW_AP: return pw_count(&PM.m[x->i], *PM.player_up);
    case PBW_PK: k = pb_tok(x); return k >= 0 && k < PB_MENUS ? b->picked[k] : 0;
    case PBW_VRES:                                                /* PAD-2369: 0 won, 1 its score, 2 what it paid */
        k = pb_tok(x);
        return k == 0 ? m->vid_out == 1 : k == 1 ? m->vid_score : k == 2 ? m->vid_paid : 0;
    case PBW_SC: return m->hits;
    case PBW_TOT: return m->total;
    case PBW_SL: { if (!m->on || !m->clock) return 0; int s = (int)(m->t_end - now_s() + 0.999); return s < 0 ? 0 : s; }
    case PBW_B: return PM.live_balls ? *PM.live_balls : 1;
    case PBW_P: return pb_up();
    case PBW_TL: {
        k = pb_tok(x);
        if (k < 0 || k >= b->ntimers || !b->t_end[k]) return 0;
        long long ms = (long long)((b->t_end[k] - now_s()) * 1000.0);
        return ms < 0 ? 0 : ms;
    }
    case PBW_CC: return b->chain;
    case PBW_CS: k = pb_tok(x); return k >= 0 && k < b->ncb ? b->cstep[k] : 0;
    case PBW_O: {
        long long op = pb_tok(x), a = pb_val(x), c = pb_val(x);
        switch (op) {
        case 0: return a + c;
        case 1: return a - c;
        case 2: return a * c;
        case 3: return c ? a / c : 0;
        case 4: return a & c;                       /* PAD-2267: bits */
        case 5: return a | c;
        case 6: return a ^ c;
        case 7: return a & ~c;
        case 8: return c < 0 || c > 63 ? 0 : (long long)((unsigned long long)a << c);
        case 9: return c < 0 || c > 63 ? 0 : a >> c;
        }
        return 0;
    }
    }
    x->bad = 1;
    return 0;
}

static int pb_gm_on(int g)
{
    return g >= 0 && g < PM.ngm && PM.gm[g].was;
}

/* PAD-2748: dst <0 up, 1 partly down, 2 down> <how many> then <switch> <made = down?> each.  Every number is read whatever the
 * answer: the program goes on behind them.  A switch the board has not said anything about yet: none of the three. */
static int pb_sw_now(int sw)                                      /* 1 made, 0 open, -1 the board has not said */
{
    if (sw < 0 || sw > 255) return -1;
    if (PL.told[sw]) return PL.down[sw] != 0;                      /* it moved since the modes were loaded */
    return ph_seen[sw] || ph_net_fd >= 0 ? ph_level(sw) != 0 : -1; /* as the board reported it when the game asked */
}

static int pb_drop_state(pb_x *x)
{
    static int said;
    long long want = pb_tok(x), n = pb_tok(x), down = 0, known = 1;
    for (long long k = 0; k < n && !x->bad; k++) {
        long long sw = pb_tok(x), down_is = pb_tok(x);
        int is = pb_sw_now((int)sw);
        if (is < 0) known = 0;
        else down += is == (down_is != 0);
    }
    if (x->bad || n < 1) return 0;
    if (!known) {
        if (!pb_walk && !said++) say("modes: %s: a drop target's switch is not known yet: it is neither up nor down", PM.m[x->i].title);
        return 0;
    }
    return want == (down == n ? 2 : down ? 1 : 0);
}

static int pb_cond(pb_x *x)
{
    pm_mode_t *m = &PM.m[x->i];
    pb_t *b = x->b;
    long long w = pb_tok(x);
    switch (w) {
    case PBW_CMP: {
        long long op = pb_tok(x), a = pb_val(x), c = pb_val(x);
        return op == 0 ? a < c : op == 1 ? a <= c : op == 2 ? a == c : op == 3 ? a != c : op == 4 ? a >= c : a > c;
    }
    case PBW_AND: { int a = pb_cond(x), c = pb_cond(x); return a && c; }
    case PBW_OR: { int a = pb_cond(x), c = pb_cond(x); return a || c; }
    case PBW_NOT: return !pb_cond(x);
    case PBW_RUN: return m->on;
    case PBW_CAN: { int up = pb_up(); return up >= 1 && up <= 4 && pm_eligible(x->i) && pm_may(m, up); }
    case PBW_LIT: return b->lit;
    case PBW_SAVEON: return bv_lit();                             /* PAD-2743 */
    case PBW_DST: return pb_drop_state(x);                        /* PAD-2748 */
    case PBW_VPLAY: return playing != 0;
    case PBW_STOCK: for (int k = 0; k < b->nstock; k++) if (pb_gm_on(b->stock[k])) return 1; return 0;
    case PBW_PL: { long long g = pb_tok(x); int up = pb_up();
                   return g >= 0 && g < PM_GM && up >= 1 && up <= 4 && PB.played[up - 1][g]; }
    case PBW_F: return 0;
    }
    x->bad = 1;
    return 0;
}

/* PAD-2392: what the watched mode's variables, timers and clock are now */
static void pb_watch_say(pm_mode_t *m, pb_t *b, double now)
{
    if (!b->watch.f) return;
    for (int k = 0; k < b->nvars; k++) b->watch.vars[k] = b->var[k];
    for (int k = 0; k < b->ntimers; k++)
        b->watch.timers[k] = !b->t_end[k] ? -1 : b->t_end[k] > now ? (int)((b->t_end[k] - now) * 1000.0) : 0;
    blk_rt_say(&b->watch, m->on, m->on && m->clock ? (m->t_end > now ? (long)(m->t_end - now + 0.999) : 0) : -1, PB.up,
               (long long)(now * 1000.0));
}

static void pb_stmt(pb_x *x, int ex)
{
    int i = x->i;
    pm_mode_t *m = &PM.m[i];
    pb_t *b = x->b;
    double now = now_s();
    long long w = pb_tok(x);
    char t[128];
    switch (w) {
    case PBW_AT: {                                                /* PAD-2392 */
        int id = (int)pb_tok(x);
        if (ex && !x->bad && blk_rt_at(&b->watch, id)) {
            pb_watch_say(m, b, now);
            blk_rt_hold(&b->watch, id);
        }
        return;
    }
    case PBW_STARTM: {
        int up = pb_up();
        if (ex && !m->on && !b->ending && PB.live && up >= 1 && up <= 4 && pm_eligible(i) && pm_may(m, up))
            pm_earned(i, up, b->pc ? "its code" : "its blocks", 0);
        return;
    }
    case PBW_ENDM: if (ex && m->on) pm_end(i, 1, b->pc ? "its code" : "its blocks"); return;
    case PBW_STARTN: case PBW_ENDN: {                             /* PAD-2240: another of your modes, by file name */
        const char *s = pb_str(b, pb_tok(x));
        if (!ex) return;
        int j = -1;
        for (int k = 0; k < PM.n; k++) if (PM.m[k].slug[0] && !strcmp(PM.m[k].slug, s)) { j = k; break; }
        if (j < 0) { say("modes: %s asks for the mode %s: no such mode", m->title, s); return; }
        pm_mode_t *o = &PM.m[j];
        if (w == PBW_ENDN) {
            if (o->on) { say("modes: %s ends the mode %s", m->title, o->title); pm_end(j, 1, "another mode"); }
            return;
        }
        int up = pb_up();
        if (o->on) return;
        if (!PB.live || up < 1 || up > 4 || !pb_eligible_beside(j, i) || !pm_may(o, up)) {
            say("modes: %s asks the mode %s to start: it cannot start now", m->title, o->title);
            return;
        }
        say("modes: %s starts the mode %s", m->title, o->title);
        pm_earned(j, up, "another mode", 0);
        return;
    }
    case PBW_PASS: if (ex) PB.pass = 1; return;                   /* PAD-2038: let the game's mode run */
    case PBW_ADDT: { long long v = pb_val(x); if (ex && m->on && m->clock) { m->t_end += (double)v; if (v > 0) memset(b->left_done, 0, sizeof b->left_done); pm_panel(pm_newest()); } return; }
    case PBW_SETT: case PBW_SETL: {
        long long v = pb_val(x);
        if (ex && m->on && (w == PBW_SETT || !m->clock || m->t_end - now < (double)v)) {
            m->t_end = now + (double)v; m->clock = 1; memset(b->left_done, 0, sizeof b->left_done); pm_panel(pm_newest());
        }
        return;
    }
    case PBW_MB: {
        int balls = (int)pb_tok(x), save = (int)pb_tok(x);
        if (!ex) return;
        if (!PM.ball_set || !PM.live_balls) { say("modes: no multiball (the cfg has no place for the game's balls)"); return; }
        int live = *PM.live_balls;
        if (live < balls) PM.ball_set((unsigned)balls);
        if (save > 0) { if (m->on) pm_save_add(m, save); else if (PM.save_add) PM.save_add((unsigned)save); }
        say("modes: %s: multiball, %d balls asked for (%d in play), ball save %d s", m->title, balls, live, save);
        return;
    }
    case PBW_SAVE: {
        int s = (int)pb_tok(x);
        if (!ex || s <= 0) return;
        if (m->on) pm_save_add(m, s); else if (PM.save_add) PM.save_add((unsigned)s);
        say("modes: %s: ball save %d s", m->title, s);
        return;
    }
    case PBW_SAVER: {                                             /* PAD-2743 */
        int a[6], l[BV_LAMPS], n = 0;
        for (int k = 0; k < 6; k++) a[k] = (int)pb_tok(x);
        for (int k = (int)pb_tok(x); k > 0 && !x->bad; k--) { int v = (int)pb_tok(x); if (n < BV_LAMPS && v >= 0 && v < PB_LAMPS_MAX) l[n++] = v; }
        if (ex) bv_start(m, a, l, n);
        return;
    }
    case PBW_SAVEOFF: if (ex) bv_stop(m); return;
    case PBW_SCORE: {
        long long v = pb_val(x);
        if (!ex || v <= 0) return;
        v = cd_pts((long)v);                                      /* PAD-2496 */
        if (m->on) m->total += (long)v;
        pm_pay((long)v);
        if (pm_newest() >= 0) pm_panel(pm_newest());
        return;
    }
    case PBW_SET: case PBW_CHG: {
        long long k = pb_tok(x), v = pb_val(x);
        if (ex && k >= 0 && k < b->nvars) b->var[k] = w == PBW_SET ? v : b->var[k] + v;
        return;
    }
    case PBW_IF: { int c = pb_cond(x); pb_body(x, ex && c); pb_body(x, ex && !c); return; }
    case PBW_GSND: { long long s = pb_tok(x); if (ex && s >= 0) { pm_game_sound((int)s); say("modes: %s: sound %lld", m->title, s); } return; }
    case PBW_LAMP: {
        long long l = pb_tok(x), rgb = pb_tok(x), mode = pb_tok(x);
        pb_held_t *h = ex ? pb_take(b, (int)l, PB_OWN_LAMP, m->on) : NULL;
        if (h) { h->rgb = (uint32_t)rgb; h->mode = (uint32_t)mode; pb_paint(h->l, h->mode, h->rgb); }
        return;
    }
    case PBW_LAMPOFF: { long long l = pb_tok(x); if (ex) pb_give(b, -1, 0, (int)l); return; }
    case PBW_TITLE: {
        const char *s = pb_str(b, pb_tok(x));
        int has = (int)pb_tok(x);
        long long v = pb_val(x);
        if (!ex) return;
        pb_num(t, sizeof t, s, has, v);
        snprintf(m->title, sizeof m->title, "%s", t);
        if (m->on) pm_panel(pm_newest());
        return;
    }
    case PBW_COIL: { long long c = pb_tok(x), ms = pb_tok(x); if (ex && c >= 0) pb_coil(i, (int)c, (int)ms); return; }
    case PBW_HOLD: { int on = (int)pb_tok(x); if (ex) px_hold(i, on); return; }                               /* PAD-2367 */
    case PBW_HEAR: { int all = (int)pb_tok(x); if (ex) { m->heard = all ? 7 : 0; px_apply(); } return; }
    case PBW_DUCK: { int keep = (int)pb_tok(x); if (ex) { m->duck = keep; px_apply(); } return; }
    case PBW_ONADD: {                                             /* PAD-2369: onadd <count> <by> */
        const char *s = pb_str(b, pb_tok(x));
        long long v = pb_val(x);
        if (ex && v > 0 && feed_online_add(s, (long)v))
            say("online co-op: %s adds %lld to %s (%lld this game)", m->title, v, s, feed_online_count(s));
        return;
    }
    case PBW_FLIP: {                                              /* PAD-2369: flip 0 off, 1 on again */
        int on = (int)pb_tok(x);
        if (ex) { b->flip_off = !on && !b->ending; pb_flips(); }
        return;
    }
    case PBW_DROP: {                                              /* PAD-2691: drop <up> <coils> (<coil> <down is> <n> <sw>..).. */
        int up = (int)pb_tok(x), units = (int)pb_tok(x);
        for (int u = 0; u < units && !x->bad; u++) {
            int c = (int)pb_tok(x), is = (int)pb_tok(x), n = (int)pb_tok(x), sw[PB_DROP_SW], k = 0;
            for (int a = 0; a < n && !x->bad; a++) { int v = (int)pb_tok(x); if (k < PB_DROP_SW) sw[k++] = v; }
            if (ex && !x->bad && c >= 0) pb_drop_ask(i, up, c, is, k, sw);
        }
        return;
    }
    case PBW_LOGN: {
        const char *s = pb_str(b, pb_tok(x));
        long long v = pb_val(x);
        if (ex) say("modes: %s says: %s = %lld", m->title, s, v);
        return;
    }
    case PBW_LOG: { const char *s = pb_str(b, pb_tok(x)); if (ex) say("modes: %s says: %s", m->title, s); return; }
    case PBW_LIGHT: {
        long long sw = pb_tok(x), l = pb_tok(x), rgb = pb_tok(x), mode = pb_tok(x);
        if (!ex) return;
        if (b->lit && b->lit_lamp != l) pb_give(b, PB_OWN_LIT, 0, -1);
        b->lit = 1; b->lit_sw = (int)sw; b->lit_lamp = (int)l; b->lit_rgb = (uint32_t)rgb; b->lit_mode = (int)mode;
        if (!m->on) {
            pb_held_t *h = pb_take(b, (int)l, PB_OWN_LIT, 0);
            if (h) { h->rgb = (uint32_t)rgb; h->mode = (uint32_t)mode; pb_paint(h->l, h->mode, h->rgb); }
        }
        say("modes: %s lit to start at switch %lld (lamp %lld)", m->title, sw, l);
        return;
    }
    case PBW_UNLIGHT: if (ex && b->lit) { b->lit = 0; pb_give(b, PB_OWN_LIT, 0, -1); say("modes: %s no longer lit", m->title); } return;
    case PBW_ALLOFF:
        if (!ex) return;
        for (int s = 0; s < PB_SHOWS; s++) b->show[s].on = 0;
        b->fx.on = 0;
        for (int k = b->nheld - 1; k >= 0; k--) if (b->held[k].owner != PB_OWN_LIT) pb_give_at(b, k);
        say("modes: %s: lights off", m->title);
        return;
    case PBW_FADE: {
        long long l = pb_tok(x), rgb = pb_tok(x), ms = pb_tok(x);
        pb_held_t *h = ex ? pb_take(b, (int)l, PB_OWN_LAMP, m->on) : NULL;
        if (!h) return;
        h->f_from = h->mode ? h->rgb : 0;
        h->f_to = (uint32_t)rgb;
        h->f0 = now;
        h->f1 = now + (ms > 0 ? ms : 1) / 1000.0;
        h->mode = 1;
        return;
    }
    case PBW_SHOW: {
        int s = (int)pb_tok(x), fx = (int)pb_tok(x);
        uint32_t c1 = (uint32_t)pb_tok(x), c2 = (uint32_t)pb_tok(x);
        int ms = (int)pb_tok(x), size = (int)pb_tok(x), n = (int)pb_tok(x), ids[PB_SLAMPS], got = 0;
        for (int k = 0; k < n; k++) { int l = (int)pb_tok(x); if (got < PB_SLAMPS) ids[got++] = l; }
        if (!ex || s < 0 || s >= PB_SHOWS) return;
        pb_give(b, PB_OWN_SHOW + s, 0, -1);
        pb_show_t *sw = &b->show[s];
        sw->on = 1; sw->run = m->on; sw->fx = fx; sw->c1 = c1; sw->c2 = c2; sw->ms = ms > 50 ? ms : 50;
        sw->size = size > 0 ? size : 1; sw->t0 = now; sw->n = 0;
        for (int k = 0; k < got; k++) if (pb_take(b, ids[k], PB_OWN_SHOW + s, m->on)) sw->ids[sw->n++] = ids[k];
        say("modes: %s: light show %d, effect %d on %d lamps", m->title, s + 1, fx, sw->n);
        return;
    }
    case PBW_SHOWOFF: {
        int s = (int)pb_tok(x);
        if (ex && s >= 0 && s < PB_SHOWS) { b->show[s].on = 0; pb_give(b, PB_OWN_SHOW + s, 0, -1); }
        return;
    }
    case PBW_FX: { int t = (int)pb_tok(x); if (ex) pb_fx_start(m, b, t, now); return; }
    case PBW_GSHOW: {
        long long id = pb_tok(x);
        if (!ex || !PM.leff_start) return;
        PM.leff_start((unsigned)id);
        if (m->on && b->nleff < PB_LEFFS) b->leff[b->nleff++] = (int)id;
        say("modes: %s: the game's light show %lld", m->title, id);
        return;
    }
    case PBW_GAUGE: {
        long long n = pb_tok(x), rgb = pb_tok(x), v = pb_val(x);
        if (!ex || !PM.sh) return;
        PM.sh->gauge_count = (int32_t)(n < 1 ? 1 : n > 12 ? 12 : n);
        PM.sh->gauge_level = v < 0 ? 0 : v;
        PM.sh->gauge_rgb = (uint32_t)rgb;
        PM.sh->gauge_mode = i + 1;
        PM.sh->seq++;
        say("modes: %s: gauge %lld of %d", m->title, v, PM.sh->gauge_count);
        return;
    }
    case PBW_PROG: {
        long long v = pb_val(x);
        if (!ex) return;
        m->prog = v;
        m->has_prog = 1;
        if (PM.sh && PM.sh->mode == i) pm_panel(i);
        say("modes: %s: the panel shows %lld", m->title, v);
        return;
    }
    case PBW_MOPEN: { long long k = pb_tok(x); if (ex) pb_menu_open(i, (int)k, now); return; }
    case PBW_MCLOSE: { long long k = pb_tok(x); if (ex && PB.menu_i == i && PB.menu_k == k) pb_menu_close(0); return; }
    case PBW_SETHITS: { long long sw = pb_tok(x), v = pb_val(x); if (ex && sw >= 0 && sw < 256) b->hits[sw] = (int)v; return; }
    case PBW_TSTART: {
        long long k = pb_tok(x), ms = pb_val(x);
        if (ex && k >= 0 && k < b->ntimers) b->t_end[k] = now + (ms > 0 ? ms : 1) / 1000.0;
        return;
    }
    case PBW_TSTOP: { long long k = pb_tok(x); if (ex && k >= 0 && k < b->ntimers) b->t_end[k] = 0; return; }
    case PBW_WORDS: case PBW_HUD: {
        const char *s = pb_str(b, pb_tok(x));
        int has = (int)pb_tok(x);
        long long v = pb_val(x), rgb = w == PBW_WORDS ? pb_tok(x) : 0xffffff;
        if (!ex) return;
        pb_num(t, sizeof t, s, has, v);
        pb_line(w == PBW_WORDS ? 0 : 1, i, t, (uint32_t)rgb);
        say("modes: %s: %s \"%s\"", m->title, w == PBW_WORDS ? "words" : "screen text", t);
        return;
    }
    case PBW_CTR: {
        long long k = pb_tok(x);
        const char *s = pb_str(b, pb_tok(x));
        long long v = pb_val(x);
        if (!ex || k < 1 || k > 3) return;
        pb_num(t, sizeof t, s, 1, v);
        pb_line(1 + (int)k, i, t, 0xffffff);
        return;
    }
    case PBW_AWARD: {
        const char *s = pb_str(b, pb_tok(x));
        int has = (int)pb_tok(x);
        long long v = pb_val(x);
        const char *sub = pb_str(b, pb_tok(x));
        long long ms = pb_tok(x);
        if (!ex) return;
        pb_num(t, sizeof t, s, has, v);
        pb_line(5, i, t, 0xffd000);
        pb_line(6, i, sub, 0xffffff);
        b->award_until = now + ms / 1000.0;
        say("modes: %s: award \"%s\" \"%s\" for %lld ms", m->title, t, sub, ms);
        return;
    }
    case PBW_PANEL: {
        long long on = pb_tok(x);
        if (!ex) return;
        m->panel = on ? b->panel0 : 3;
        if (pm_newest() >= 0) pm_panel(pm_newest());
        say("modes: %s: the panel %s", m->title, on ? "shown" : "hidden");
        return;
    }
    case PBW_SND: { long long f = pb_tok(x); if (ex) pb_sound(i, (int)f); return; }
    case PBW_MUSIC: {
        long long f = pb_tok(x);
        if (!ex || !m->on) return;
        snprintf(m->music, sizeof m->music, "%s", f >= 0 && f < b->nfiles ? b->file[f] : b->music0);
        m->music_blk = f >= 0 && f < b->nfiles;                   /* PAD-2492 */
        if (pm_music_file(m)[0]) pm_music_play(i);
        else if (PM.music_of == i) pm_music_next();
        return;
    }
    case PBW_CLIP: { long long f = pb_tok(x), loop = pb_tok(x); if (ex) pb_clip(i, (int)f, (int)loop); return; }
    }
    x->bad = 1;
}

static void pb_body(pb_x *x, int ex)
{
    long long n = pb_tok(x);
    if (n < 0 || n > PB_CODE) { x->bad = 1; return; }
    for (long long k = 0; k < n && !x->bad; k++) pb_stmt(x, ex);
}

/* script s of mode i: its body */
static void pb_run(int i, int s)
{
    pb_t *b = PM.m[i].b;
    if (PB.depth > 8) { say("modes: %s: blocks run inside each other too deep: left", PM.m[i].title); return; }
    PB.depth++;
    pb_x x = {i, b, b->s[s].body, b->s[s].end, 0};
    pb_body(&x, 1);
    PB.depth--;
}

/* PAD-2369: the variables' values as they are now: the changes the vchg scripts see are from here */
static void pb_vsync(pb_t *b)
{
    memcpy(b->vlast, b->var, sizeof b->vlast);
    b->vknown = 1;
}

/* the variables that changed since the last tick, all looked at before any script runs */
static void pb_vchg(int i, int g)
{
    pm_mode_t *m = &PM.m[i];
    pb_t *b = m->b;
    unsigned char run[PB_SCRIPTS];
    if (!g || !b->vknown) { pb_vsync(b); return; }
    for (int s = 0; s < b->ns; s++) {
        pb_script_t *h = &b->s[s];
        run[s] = h->hat == PBW_VCHG && b->var[h->a0] != b->vlast[h->a0] && (!h->a1 || b->var[h->a0] == h->a2)
                 && (h->a3 == 2 || (h->a3 == 0) == !!m->on);
    }
    pb_vsync(b);
    for (int s = 0; s < b->ns; s++) if (run[s]) pb_run(i, s);
}

static void pb_hat(int i, int hat)
{
    pb_t *b = PM.m[i].b;
    if (!b) return;
    for (int s = 0; s < b->ns; s++) if (b->s[s].hat == hat) pb_run(i, s);
    pc_hat(i, hat);
}

/* ------------------------------------------------------------------------------------------ the game's moments */
/* pm_start, before its start scripts: what was the mode's last run starts again */
static void pb_reset_run(int i)
{
    pm_mode_t *m = &PM.m[i];
    pb_t *b = m->b;
    if (!b) return;
    double now = now_s();
    for (int k = 0; k < b->nvars; k++) if (!b->kept[k]) b->var[k] = b->start[k];
    memset(b->hits, 0, sizeof b->hits);
    memset(b->left_done, 0, sizeof b->left_done);
    for (int s = 0; s < b->ns; s++) b->every_next[s] = b->s[s].hat == PBW_EVERY ? now + b->s[s].a0 / 1000.0 : 0;
    memset(b->picked, 0, sizeof b->picked);
    pb_vsync(b);
    m->vid_out = -1; m->vid_score = m->vid_paid = 0;
    b->nleff = 0;
    m->has_prog = 0;
    snprintf(m->title, sizeof m->title, "%s", b->title0);
    snprintf(m->music, sizeof m->music, "%s", b->music0);
    m->music_blk = 0;                                             /* PAD-2492 */
    m->panel = b->panel0;
    if (b->lit) { b->lit = 0; pb_give(b, PB_OWN_LIT, 0, -1); }    /* started: no longer lit */
}

static void pb_started(int i)
{
    if (PM.m[i].b) pb_hat(i, PBW_START);
}

/* pm_end, the mode no longer on: its end scripts, then what it took while it ran goes back */
static void pb_ended(int i)
{
    pm_mode_t *m = &PM.m[i];
    pb_t *b = m->b;
    if (!b) return;
    b->ending = 1;
    if (b->vid_over) { b->vid_over = 0; if (m->vid_out >= 0) pb_hat(i, PBW_VDONE); }    /* PAD-2369 */
    pb_hat(i, PBW_END);
    b->ending = 0;
    if (b->flip_off) { b->flip_off = 0; pb_flips(); }
    for (int s = 0; s < PB_SHOWS; s++) if (b->show[s].on && b->show[s].run) { b->show[s].on = 0; pb_give(b, PB_OWN_SHOW + s, 0, -1); }
    pb_give(b, -1, 1, -1);
    if (b->fx.on && b->fx.forever) { b->fx.forever = 0; b->fx.left = 1; }    /* it finishes the pass it is in */
    for (int k = 0; k < b->nleff; k++) if (PM.leff_stop) PM.leff_stop((unsigned)b->leff[k]);
    if (b->nleff) say("modes: %s: %d of the game's light shows stopped", m->title, b->nleff);
    b->nleff = 0;
    if (PB.menu_i == i) pb_menu_close(0);
    if (PM.sh && PM.sh->gauge_mode == i + 1) { PM.sh->gauge_mode = 0; PM.sh->seq++; }
    m->has_prog = 0;
    if (b->hold_coil >= 0 && now_s() < b->hold_end && PM.sol_stop) { PM.sol_stop((unsigned)b->hold_coil); say("modes: coil %d let go", b->hold_coil); }
    b->hold_coil = -1;
    if (PM.sh) {
        for (int k = 0; k < 8; k++) if (PM.sh->line[k].mode == i + 1) pb_line(k, i, "", 0);
        if (PB.clip_of == i) pb_clip(i, -1, 0);
    }
    b->award_until = 0;
    snprintf(m->music, sizeof m->music, "%s", b->music0);
    m->music_blk = 0;                                             /* PAD-2492 */
    m->panel = b->panel0;
}

/* pm_shot: one of its scoring shots, its points paid */
static void pb_anyshot(int i)
{
    if (PM.m[i].b && PM.m[i].on) pb_hat(i, PBW_ANYSHOT);
}

static int pb_when(int when, int ran)
{
    return when == 2 || (when == 0 && ran) || (when == 1 && !ran);
}

/* PAD-2789: a drop target of this When has just gone down, by a ball: not by a mode's own knock-down on its way */
static int pb_drop_hit(const pb_t *b, const pb_script_t *h, int sw)
{
    int mine = 0;
    for (int k = 0; k < h->a1; k++) if (b->code[h->a2 + 2 * k] == sw && b->code[h->a2 + 2 * k + 1]) mine = 1;
    for (int k = 0; mine && k < PB_DROPS; k++) {
        const pb_drop_t *d = &pb_dq[k];
        if (!d->on || d->up || !d->tries) continue;
        for (int c = 0; c < d->n; c++) if (d->sw[c] == sw) mine = 0;
    }
    return mine;
}

/* pm_switch: a switch made while the ball is in play (ran: who ran before it) */
static void pb_saved(int p);                                      /* PAD-2133, below */

static void pb_switch(int sw, int up, const int *ran)
{
    pb_saved(up);                                                  /* PAD-2133: the player up's saved values */
    for (int i = 0; i < PM.n; i++) {
        pm_mode_t *m = &PM.m[i];
        pb_t *b = m->b;
        if (!b) continue;
        if (b->pc) { if (!ran[i]) pc_idle(i, sw); continue; }      /* PAD-2495: pc_shot counted it */
        if (ran[i] && sw >= 0 && sw < 256) b->hits[sw]++;
        double now = now_s();
        for (int s = 0; s < b->ns; s++) {
            pb_script_t *h = &b->s[s];
            if (h->hat == PBW_SHOT && h->a0 == sw && pb_when(h->a1, ran[i])) pb_run(i, s);
            else if (h->hat == PBW_SWITCH && pb_when(h->a0, ran[i])) pb_run(i, s);
            else if (h->hat == PBW_DHIT && pb_when(h->a0, ran[i]) && pb_drop_hit(b, h, sw)) pb_run(i, s);
            else if (h->hat == PBW_COMBO) {
                int c = h->a0;
                pb_combo_t *k = &b->cb[c];
                if (!pb_when(k->when, ran[i])) continue;
                int p = b->cstep[c], hit = 0, first = 0;
                for (int j = 0; p < k->nsteps && j < k->nalts[p]; j++) if (k->alts[p][j] == sw) hit = 1;
                for (int j = 0; j < k->nalts[0]; j++) if (k->alts[0][j] == sw) first = 1;
                if (hit) p++;
                else if (first) p = 1;
                else continue;
                b->cat[c] = now;
                if (p >= k->nsteps) {
                    b->cstep[c] = 0;
                    b->chain++;
                    say("modes: %s: combo %d made (chain %d)", m->title, c + 1, b->chain);
                    pb_run(i, s);
                } else b->cstep[c] = p;
            }
        }
        if (b->lit && !m->on && sw == b->lit_sw && PB.live && up >= 1 && up <= 4 && pm_eligible(i) && pm_may(m, up)) {
            say("modes: %s: its lit switch %d: start", m->title, sw);
            pm_earned(i, up, "its lit switch", 0);
        }
    }
}

/* PAD-2038: the game starts its own mode g: the scripts in its place run; -> -1 there are none, 1 they take its
   place (with Let the game's mode run in a script that started its mode: the game's starts when that one ends), 0
   one of them let the game's mode run now */
static int pb_place(int g)
{
    int ran = 0, started = -1;
    PB.pass = 0;
    for (int i = 0; i < PM.n; i++) {
        pb_t *b = PM.m[i].b;
        if (!b) continue;
        for (int s = 0; s < b->ns; s++)
            if (b->s[s].hat == PBW_PLACE && b->s[s].a0 == g) {
                int was = PM.m[i].on;
                pb_run(i, s);
                ran = 1;
                if (!was && PM.m[i].on) started = i;
            }
        int was = PM.m[i].on;                                      /* PAD-2495 */
        if (pc_place(i, g)) { ran = 1; if (!was && PM.m[i].on) started = i; }
    }
    if (!ran) return -1;
    if (!PB.pass) return 1;
    if (started >= 0) { PM.m[started].pass_g = g + 1; return 1; }  /* the game's mode starts when ours ends */
    return 0;
}

/* the game's own mode g started (on 1) or ended */
static void pb_gm(int g, int on, int up)
{
    if (on && up >= 1 && up <= 4 && g < PM_GM) PB.played[up - 1][g] = 1;
    for (int i = 0; i < PM.n; i++) {
        pb_t *b = PM.m[i].b;
        if (!b) continue;
        for (int s = 0; s < b->ns; s++)
            if (b->s[s].hat == PBW_PLAYED && b->s[s].a0 == g && b->s[s].a1 == !on) pb_run(i, s);
        pc_game_mode(i, g, on);
    }
}

/* PAD-2133: the saved variables of every Blocks mode, for player p (the ball's; 0: no game). A change since they were
 * read or put goes to the store (padsaved.h) as p's (saved) or everyone's (saved_all); then, when p is not the player
 * they hold, the store was cleared or a game was cleared, p's are read in its place. */
/* ------------------------------------------------------------------------ PAD-2746: a changed mode, while the game runs */
/* In a run Try it watches, blkwatch_core.py puts a mode's changed program in the watch files' folder as
   live_<key>.swap: a number on the first line, then the mode's blocks lines of padmodes.cfg. It is taken when the mode
   is not running, and live_<key>.done says what became of it: "<number> ok", "<number> wait" (after its run) or
   "<number> no <why>". */
static void pb_saved(int p);
static struct { char had[24], said[32]; } pb_lv[PM_MAX];

/* m's program for the lines of text -> NULL, or why it keeps the one it has. Its variables start again; saved stay */
static const char *pb_live_take(int i, char *text)
{
    pm_mode_t *m = &PM.m[i];
    pb_t *old = m->b, *b;
    int claimed[PM_GM], saved = PM.want_saved, files = PM.files, ngm = PM.ngm, lines = 0;
    const char *why = NULL;
    char *at = NULL;
    for (int g = 0; g < PM_GM; g++) claimed[g] = PM.gm[g].claimed;
    m->b = NULL;
    for (char *l = strtok_r(text, "\r\n", &at); l && !why; l = strtok_r(NULL, "\r\n", &at)) {
        char *v = strchr(l, ' ');
        if (v) *v++ = 0; else v = l + strlen(l);
        if (!strcmp(l, "bs")) lines++;
        if (!strcmp(l, "bcode")) why = "it has code of its own now";
        else if (!pb_cfg(m, l, v)) why = "its blocks can not be read";
    }
    b = m->b;
    m->b = old;
    if (!why && (!b || b->nwatch < 1 || strcmp(b->wkey, old->wkey))) why = "it is another mode's";
    if (!why && b->ns < lines && b->ns < PB_SCRIPTS) why = "its blocks can not be read";
    for (int g = 0; g < PM.ngm; g++)
        if (!why && PM.gm[g].claimed && (g >= ngm || !claimed[g])) why = "it takes the place of one of the game's own modes now";
    if (!why && PM.want_saved && !saved) why = "it asks about saved balls now";
    if (!why && b->nfiles && !files) why = "it plays a file of its own now";
    if (!why && b->nsaved && !PB.keeps) why = "it saves a variable between games now";
    if (why) {
        for (int g = 0; g < PM.ngm; g++) PM.gm[g].claimed = g < ngm ? claimed[g] : 0;
        PM.want_saved = saved;
        PM.files = files;
        free(b);
        return why;
    }
    pb_saved(old->sv_p == -9 ? 0 : old->sv_p);                    /* what it kept is put away first */
    if (old->flip_off) { old->flip_off = 0; pb_flips(); }
    for (int s = 0; s < PB_SHOWS; s++) old->show[s].on = 0;
    old->fx.on = 0;
    pb_give(old, -1, 0, -1);
    if (PM.sh) {
        for (int k = 0; k < 8; k++) if (PM.sh->line[k].mode == i + 1) pb_line(k, i, "", 0);
        if (PB.clip_of == i) pb_clip(i, -1, 0);
    }
    snprintf(b->title0, sizeof b->title0, "%s", old->title0);
    snprintf(b->music0, sizeof b->music0, "%s", old->music0);
    b->panel0 = old->panel0;
    for (int f = 0; f < b->nfiles; f++)                           /* a sound already loaded is not loaded again */
        for (int k = 0; k < old->nfiles; k++) if (!strcmp(b->file[f], old->file[k])) b->chunk[f] = old->chunk[k];
    snprintf(m->title, sizeof m->title, "%s", b->title0);
    snprintf(m->music, sizeof m->music, "%s", b->music0);
    m->music_blk = 0;
    m->panel = b->panel0;
    if (blk_rt_open(&b->watch, b->wkey, b->nwatch, b->nvars, b->ntimers)) {
        b->watch.f[14] = old->watch.f[14];                        /* the time the game stood still: its clock's */
        if (now_frozen == old->watch.f + 14) now_frozen = b->watch.f + 14;
    }
    m->b = b;                                                     /* old stays allocated: a caller may still read it */
    pb_vsync(b);
    pb_flips();
    return NULL;
}

static void pb_live_look(double now)
{
    static double at;
    const char *dir = blk_bot_dir();
    if (!dir || (now >= at && now - at < 0.4)) return;
    at = now;
    for (int i = 0; i < PM.n; i++) {
        pm_mode_t *m = &PM.m[i];
        pb_t *b = m->b;
        char p[700], n[24] = "", said[160];
        FILE *f;
        if (!b || !b->watch.f) continue;
        snprintf(p, sizeof p, "%s/live_%s.swap", dir, b->wkey);
        if (!(f = fopen(p, "r"))) continue;
        if (fscanf(f, "%23s", n) != 1 || !strcmp(n, pb_lv[i].had)) { fclose(f); continue; }
        if (m->on || m->carried || b->ending || PB.menu_i == i) snprintf(said, sizeof said, "%s wait", n);
        else {
            long from = ftell(f), len;
            char *text = NULL;
            const char *why = "its blocks can not be read";
            fseek(f, 0, SEEK_END);
            len = ftell(f) - from;
            fseek(f, from, SEEK_SET);
            if (len > 0 && len < (1 << 20) && (text = calloc(1, (size_t)len + 1)) && fread(text, 1, (size_t)len, f) == (size_t)len)
                why = pb_live_take(i, text);
            free(text);
            snprintf(pb_lv[i].had, sizeof pb_lv[i].had, "%s", n);
            if (why) snprintf(said, sizeof said, "%s no %s", n, why);
            else snprintf(said, sizeof said, "%s ok", n);
            say("modes: %s: its changed rules %s%s", m->title, why ? "not taken: " : "are in", why ? why : "");
        }
        fclose(f);
        if (!strncmp(said, pb_lv[i].said, sizeof pb_lv[i].said - 1)) continue;
        snprintf(pb_lv[i].said, sizeof pb_lv[i].said, "%s", said);
        snprintf(p, sizeof p, "%s/live_%s.done", dir, b->wkey);
        if ((f = fopen(p, "w"))) { fprintf(f, "%s\n", said); fclose(f); }
    }
}

static void pb_saved(int p)
{
    long now = (long)(now_s() * 1000.0);
    for (int i = 0; i < PM.n; i++) {
        pb_t *b = PM.m[i].b;
        if (!b || !b->nsaved) continue;
        if (b->sv_p != -9 && b->sv_stamp == ps_stamp())
            for (int k = 0; k < b->nvars; k++) {
                if (b->kept[k] < 2 || !b->skey[k][0] || b->var[k] == b->sv_last[k]) continue;
                if (b->kept[k] == 2 && b->sv_p <= 0) continue;
                ps_put(b->skey[k], b->kept[k] == 3 ? 0 : b->sv_p, b->var[k], now);
                b->sv_last[k] = b->var[k];
            }
        if (b->sv_p == p && b->sv_stamp == ps_stamp()) continue;
        for (int k = 0; k < b->nvars; k++) {
            if (b->kept[k] < 2 || !b->skey[k][0]) continue;
            if (b->kept[k] == 3 || p > 0) b->var[k] = ps_get(b->skey[k], b->kept[k] == 3 ? 0 : p, b->start[k]);
            else b->var[k] = b->start[k];
            b->sv_last[k] = b->vlast[k] = b->var[k];
        }
        if (p > 0 && (b->sv_p != p || b->sv_stamp != ps_stamp()))
            say("modes: %s: saved progress of player %d read", PM.m[i].title, p);
        b->sv_p = p; b->sv_stamp = ps_stamp();
    }
    ps_tick(now);
}

/* a new game, or the game over: nothing carried over */
static void pb_clear_game(void)
{
    memset(PB.played, 0, sizeof PB.played);
    pb_menu_close(0);
    if (PM.sh && PM.sh->gauge_mode) { PM.sh->gauge_mode = 0; PM.sh->seq++; }
    for (int i = 0; i < PM.n; i++) {
        pb_t *b = PM.m[i].b;
        if (!b) continue;
        for (int k = 0; k < PB_VARS; k++) b->var[k] = b->start[k];
        pb_vsync(b);
        if (b->flip_off) { b->flip_off = 0; pb_flips(); }
        b->sv_p = -9;                                              /* PAD-2133: its saved values read again */
        memset(b->t_end, 0, sizeof b->t_end);
        memset(b->cstep, 0, sizeof b->cstep);
        b->chain = 0;
        b->lit = 0;
        for (int s = 0; s < PB_SHOWS; s++) b->show[s].on = 0;
        b->fx.on = 0;
        pb_give(b, -1, 0, -1);
        b->award_until = 0;
    }
    if (PM.sh) {
        for (int k = 0; k < 8; k++) if (PM.sh->line[k].mode) pb_line(k, PM.sh->line[k].mode - 1, "", 0);
        if (PB.clip_of >= 0) pb_clip(PB.clip_of, -1, 0);
    }
}

/* pm_tick, every time: timers, the running modes' every and seconds-left, the ball's end, a drain, lamps */
static void pb_tick(int g, int live, int up, int new_game, int ball_over, int new_ball)
{
    int any = 0;
    for (int i = 0; i < PM.n; i++) if (PM.m[i].b) any = 1;
    if (!any) { pb_menu_tick(now_s()); return; }                   /* PAD-2493: the list needs no Blocks mode */
    PB.live = live;
    PB.up = up;
    pb_drop_tick(live);                                            /* PAD-2691 */
    if (new_game) { bv_over("a new game", 1); pb_clear_game(); PB.ball_done = 0; }
    double now = now_s();
    pb_live_look(now);                                             /* PAD-2746 */
    /* PAD-2133: a ball that ended is its player's, though the next player may be up already */
    int own = ball_over && !PB.ball_done && PM.last_up >= 1 && PM.last_up <= 4 ? PM.last_up : g ? up : 0;
    pb_saved(own);
    if (BV.seen != PM.saved_n) { BV.seen = PM.saved_n; if (g) bv_saved(now); }      /* PAD-2743 */
    if ((ball_over && !PB.ball_done) || !g) bv_over("the ball ended", 1);
    bv_tick(now);
    if (ball_over && !PB.ball_done) {
        PB.ball_done = 1;
        for (int i = 0; i < PM.n; i++) {
            pb_t *b = PM.m[i].b;
            if (!b) continue;
            memset(b->cstep, 0, sizeof b->cstep);
            b->chain = 0;
            pb_hat(i, PBW_BALLEND);
        }
    }
    pb_saved(own);                                                 /* PAD-2133: its ball end's changes, its player's */
    if (new_ball) PB.ball_done = 0;
    for (int i = 0; i < PM.n && g; i++) {                          /* PAD-2495 */
        if (new_game) pc_ball(i, "game");
        if (new_ball) pc_ball(i, "start");
    }
    int lb = PM.live_balls ? *PM.live_balls : 0;
    if (g && PM.live_balls && lb < PB.last_live)
        for (int i = 0; i < PM.n; i++) if (PM.m[i].b) pb_hat(i, PBW_DRAIN);
    PB.last_live = lb;
    if (!g && PM.last_in_game) { pb_saved(own); pb_clear_game(); }
    pb_saved(g ? up : 0);                                          /* PAD-2133: the player up's from here */
    for (int i = 0; i < PM.n; i++) {
        pm_mode_t *m = &PM.m[i];
        pb_t *b = m->b;
        if (!b) continue;
        pb_vchg(i, g);
        pc_tick(i, now, live);
        for (int k = 0; k < b->ntimers; k++)
            if (b->t_end[k] && now >= b->t_end[k]) {
                b->t_end[k] = 0;
                say("modes: %s: timer %d ran out", m->title, k + 1);
                for (int s = 0; s < b->ns; s++) if (b->s[s].hat == PBW_TIMER && b->s[s].a0 == k) pb_run(i, s);
            }
        for (int c = 0; c < b->ncb; c++)
            if (b->cstep[c] && (now - b->cat[c]) * 1000.0 > b->cb[c].ms) { b->cstep[c] = 0; b->chain = 0; }
        if (m->on && !m->carried) {
            for (int s = 0; s < b->ns && m->on; s++) {
                pb_script_t *h = &b->s[s];
                if (h->hat == PBW_EVERY && h->a0 > 0 && now >= b->every_next[s]) {
                    b->every_next[s] += h->a0 / 1000.0;
                    if (b->every_next[s] < now) b->every_next[s] = now + h->a0 / 1000.0;
                    pb_run(i, s);
                } else if (h->hat == PBW_LEFT && m->clock && !b->left_done[s] && m->t_end - now <= h->a0) {
                    b->left_done[s] = 1;
                    pb_run(i, s);
                }
            }
        }
        if (b->award_until && now >= b->award_until && PM.sh) {
            b->award_until = 0;
            if (PM.sh->line[5].mode == i + 1) pb_line(5, i, "", 0);
            if (PM.sh->line[6].mode == i + 1) pb_line(6, i, "", 0);
        }
        if (b->lit && !m->on && g) {                              /* lit: its lamp, after a ball's end too */
            pb_held_t *h = pb_take(b, b->lit_lamp, PB_OWN_LIT, 0);
            if (h) { h->rgb = b->lit_rgb; h->mode = (uint32_t)b->lit_mode; }
        }
        for (int s = 0; s < PB_SHOWS; s++) if (b->show[s].on) pb_show_paint(b, s, now);
        for (int k = 0; k < b->nheld; k++) {
            pb_held_t *h = &b->held[k];
            if (h->owner == PB_OWN_FX) continue;                  /* the drawn show paints its own below */
            if (h->f1 > 0) {
                h->rgb = pb_mix(h->f_from, h->f_to, h->f1 > h->f0 ? (now - h->f0) / (h->f1 - h->f0) : 1);
                if (now >= h->f1) { h->f1 = 0; h->rgb = h->f_to; }
            }
            pb_paint(h->l, h->mode, h->rgb);
        }
        pb_fx_tick(m, b, now);
        pb_watch_say(m, b, now);
    }
    pb_menu_tick(now);
}
