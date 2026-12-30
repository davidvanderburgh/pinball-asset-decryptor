/* padblocks.c - modes made of blocks on Spooky's pinHeck games (PAD-2039; docs/plans/spooky_modes.md).
 *
 * #included by padheck.c (one file: build.sh compiles padheck.c alone).  A blocks mode's program is its .blk
 * text (tools/spooky_emu/modes/spkblocks.py), which pinheck.py puts after struct pad_data in the build's flash
 * (struct phb), with the game's numbers for the names it uses appended (bswn, blampn, bcoiln).  At power-up
 * the text is read once into compact code in RAM the game never writes (BLK_RAM: varints, a body's byte
 * length before it, a text as its place in the flash text) and played at the game's moments: the same words,
 * the same behaviour and the same log lines as the P-ROC interpreter (proc/padblocks_proc.py), over
 * padheck.c's own modes, coils, balls, lamps and DMD text.
 *
 * What pinHeck cannot do (spkblocks.ENGINE_HAS["pinheck"]): snd and music, a file of the mode's own - the
 * games play only the sounds on their own card, by their three-letter names (gsnd plays those).
 *
 * No C library, no initialised variables: every variable is in struct bglob at BLK_RAM.
 */

#define BLK_RAM 0xA0012000u             /* 40 KB the games never write (a whole game watched, PAD-2039) */
#define BLK_END 0xA001C000u             /* the stack (from the RAM's top) stays above this */
#define BLK_GUARD 256                   /* the arena's last bytes: a pattern checked every second */
#define BLK_MAGIC 0x314B4250u           /* "PBK1": the arena holds read programs */
#define PHB_MAGIC 0x31424850u           /* "PHB1": the build's blocks section */
#define B_VARS 32
#define B_SCRIPTS 64
#define B_NAMES 128
#define B_TIMERS 16
#define B_COMBOS 64
#define B_SHOWS 8
#define B_LINE 40                       /* a screen line's text as kept (the DMD shows up to TEXT_MAX) */
#define B_NEST 24                       /* values and conditions inside each other */

/* the build's section after struct pad_data (pinheck.py pack_blocks) */
struct phb {
    u32 magic;
    u32 off[MAX_MODES];                 /* the mode's .blk text (NUL-ended), from the section's start; 0 none */
    char file[MAX_MODES][24];           /* its .mode file, for the log */
};

/* the words */
enum { H_START = 1, H_END, H_ANYSHOT, H_BALLEND, H_DRAIN, H_SWITCH, H_EVERY, H_LEFT, H_TIMER, H_SHOT, H_PLAYED,
       H_COMBO, H_VCHG,                     /* PAD-2369: last, a variable changed */
       H_SAVED };                           /* PAD-2743: a ball save gave a ball back */
enum { V_N = 1, V_V, V_H, V_TL, V_CS, V_PK, V_SC, V_TOT, V_SL, V_B, V_P, V_CC, V_O };
enum { C_CMP = 1, C_AND, C_OR, C_NOT, C_RUN, C_CAN, C_LIT, C_STOCK, C_F, C_PL,
       C_SAVEON };                          /* PAD-2743 */
enum { S_STARTM = 1, S_ENDM, S_UNLIGHT, S_ALLOFF, S_PASS, S_ADDT, S_SETT, S_SETL, S_SCORE, S_PROG, S_MB, S_COIL,
       S_TSTOP, S_SHOWOFF, S_SAVE, S_GSND, S_LAMPOFF, S_PANEL, S_SET, S_CHG, S_SETHITS, S_TSTART, S_IF, S_LAMP,
       S_LIGHT, S_FADE, S_TITLE, S_HUD, S_WORDS, S_LOG, S_CTR, S_AWARD, S_SHOW,
       S_STARTN, S_ENDN,                   /* PAD-2240: last, so the others keep their numbers */
       S_LOGN,                             /* PAD-2413 */
       S_AT,                               /* PAD-2392: Try it: this block runs now */
       S_HEAR,                             /* PAD-2367: the game's sounds on (1) or off (0) */
       S_GAUGE,                            /* PAD-2369: a gauge, drawn as a line of characters */
       S_SAVER, S_SAVEOFF };               /* PAD-2743: the full ball save and its stop */
#define WHEN_RUNNING 0
#define WHEN_IDLE 1
#define WHEN_ANY 2
#define OWN_LAMP 1
#define OWN_LIT 2
#define OWN_SHOW 3                      /* + the show's number */
#define SAVER_LAMPS 8                   /* PAD-2743 */
#define LINE_WORDS 0
#define LINE_HUD 1
#define LINE_AWARD 5
#define LINE_AWARD_SUB 6
#define LINE_GAUGE 7                    /* PAD-2369 */
#define PIPS_MAX 12                     /* one character each: AMH's lines hold 13 */

struct bscript {
    u8 hat, when, test, pad;            /* test: H_VCHG 0 any change, 1 became b */
    int a, b;                           /* switch / ms / s / timer / combo and its ms / variable and value */
    u32 steps, body;                    /* places in the code */
};

struct bheld {                          /* a lamp the mode holds (owner 0: not held) */
    u8 owner, run, blink, painted, lvl, fading, pad[2];
    u32 rgb, painted_rgb, f_from, f_to, f_t0, f_t1;
};

struct bshow {
    u8 on, run, pad[2];
    int fx;
    u32 c1, c2, ms, size, t0, ids;      /* ids: the place of its lamps (n, then each) in the code */
};

struct bmode {
    const char *text;                   /* the .blk in flash */
    u8 *code;
    struct bscript *sc;
    u8 nsc, nvars, ntimers, ncombos, nfiles, nsw, nlamp, ncoil, nsnd, ngm, pad[2];
    u32 kept;                           /* bvars: kept from run to run */
    int start[B_VARS];                  /* bstart: where each variable starts (PAD-2266) */
    const char **sw_name, **lamp_name, **coil_name, **snd_name;     /* their text words in flash */
    short *sw_id, *lamp_id, *coil_id;   /* the game's numbers (-1: not the game's) */
    int *var, *hits, *last;             /* last: the variables at the last look (PAD-2369) */
    u32 *t_end, *cat, *every_next;
    u8 *cstep;
    int chain;
    u32 left_done[2];
    struct bheld *held;
    struct bshow show[B_SHOWS];
    u8 lit, panel_on, ending, depth, has_prog, has_title, lines_on, pad2;
    int lit_sw, lit_lamp;
    u32 lit_rgb, lit_blink, award_until;
    int prog;
    char title[B_LINE + 1];
    char lines[8][B_LINE + 1];
};

/* PAD-2743: a mode's ball save: one at a time, as the game has one */
struct bsaver {
    u8 on, state, most, n, nl, i, pad[2];   /* state: 1 lit, 2 blinks, 3 out (the grace) */
    u32 end, grace, flash, game_end;        /* game_end: when the game's own would have ended */
    short lamp[SAVER_LAMPS];
};

struct pc_glob;
struct bglob {
    struct pc_glob *pc;                 /* PAD-2495: padcode.c's, or 0 */
    u32 magic, top, guard_at, checked_at, painted_at;
    struct bmode *bm[MAX_MODES];
    const char *lp, *le, *base;         /* reading: the next word, the line's end, the text */
    int line_no, nest, last_balls, run_depth;
    u8 err, any, ball_done, was_in_game, xmask, pad[3];
    const char *names_at[8];            /* bsw blamp bcoil bsnd bgm bswn blampn bcoiln: their last line */
    char msg[120];
    char lb[240], *lo;
    const struct phb *phb;              /* PAD-2240: the section, for startn / endn's file names */
    struct bscript tmp[B_SCRIPTS];
    struct bsaver sv;                   /* PAD-2743 */
};

#define BK (*(struct bglob *)BLK_RAM)
#define BM(i) (BK.bm[i])

typedef char bglob_fits[sizeof(struct bglob) < 4096 ? 1 : -1];

/* ------------------------------------------------------------------ the log */
static void lb_c(char c)
{
    if (BK.lo < BK.lb + sizeof BK.lb - 3)
        *BK.lo++ = c;
}

static void lb_s(const char *s)
{
    while (*s)
        lb_c(*s++);
}

static void lb_n(int v)
{
    char t[12];
    u32 u = v < 0 ? (u32)0 - (u32)v : (u32)v;
    if (v < 0)
        lb_c('-');
    put_num(t, u);
    lb_s(t);
}

/* PAD-2240: the mode's name, as lb_begin writes it */
static void lb_name_of(int i)
{
    int k;
    for (k = 0; k < 20 && D.names[i][k]; k++)
        lb_c(D.names[i][k]);
}

static void lb_begin(int i)
{
    BK.lo = BK.lb;
    lb_s("[pad] ");
    if (i >= 0) {
        int k;
        for (k = 0; k < 20 && D.names[i][k]; k++)
            lb_c(D.names[i][k]);
    }
}

/* "[pad] <mode>: " */
static void lb_mode(int i)
{
    lb_begin(i);
    lb_s(": ");
}

static void lb_end(void)
{
    *BK.lo++ = '\r';
    *BK.lo++ = '\n';
    *BK.lo = 0;
    say(BK.lb);
}

/* a text word (after its '): its characters, %XX one byte */
static int hexv(char c)
{
    return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
}

static int is_space(char c)
{
    return c == ' ' || c == '\t' || c == '\r' || c == '\v' || c == '\f';
}

static int untext(const char *s, char *out, int max)
{
    int n = 0;
    while (*s && *s != '\n' && !is_space(*s)) {
        char c = *s;
        if (c == '%' && hexv(s[1]) >= 0 && hexv(s[2]) >= 0) {
            c = (char)(hexv(s[1]) * 16 + hexv(s[2]));
            s += 3;
        } else {
            s++;
        }
        if (n < max)
            out[n++] = c;
    }
    out[n] = 0;
    return n;
}

static void lb_text(const char *tok)
{
    char t[B_LINE + 24];
    untext(tok, t, sizeof t - 1);
    lb_s(t);
}

/* a name of the program's (bsw ...) or "None", as Python prints a missing one */
static void lb_name(const char **names, int n, int k)
{
    if (k >= 0 && k < n)
        lb_text(names[k]);
    else
        lb_s("None");
}

/* ------------------------------------------------------------------ reading: memory */
static void fail(const char *a, const char *w, int wn, const char *b)
{
    char *p = BK.msg, *e = BK.msg + sizeof BK.msg - 4;
    if (BK.err)
        return;
    BK.err = 1;
    p = put_str(p, "line ", 5);
    p = put_num(p, (u32)BK.line_no);
    p = put_str(p, ": ", 2);
    while (*a && p < e)
        *p++ = *a++;
    if (w) {
        *p++ = '\'';
        while (wn-- > 0 && p < e)
            *p++ = *w++;
        *p++ = '\'';
    }
    while (b && *b && p < e)
        *p++ = *b++;
    *p = 0;
}

static void fail_n(const char *a, int n, const char *b)
{
    char t[12];
    char *p = t, *q;
    if (BK.err)
        return;
    if (n < 0) {
        *p++ = '-';
        n = -n;
    }
    put_num(p, (u32)n);
    fail(a, 0, 0, 0);                   /* "line N: a", then the number and b */
    for (q = BK.msg; *q; q++)
        ;
    q = put_str(q, t, 11);
    if (b)
        put_str(q, b, 40);
}

static void *alloc(u32 n)
{
    u32 a = (BK.top + 3) & ~3u, k;
    if (a + n > BLK_END - BLK_GUARD) {
        if (!BK.err) {
            BK.err = 2;
            put_str(BK.msg, "the blocks need more memory than the game has free", 80);
        }
        return 0;
    }
    for (k = 0; k < n; k++)
        ((u8 *)a)[k] = 0;
    BK.top = a + n;
    return (void *)a;
}

static void emit(u32 c)
{
    if (BK.top >= BLK_END - BLK_GUARD) {
        alloc(BLK_END);                 /* says why */
        return;
    }
    *(u8 *)BK.top = (u8)c;
    BK.top++;
}

static void emit_v(int v)
{
    u32 z = ((u32)v << 1) ^ (u32)(v >> 31);
    while (z >= 0x80) {
        emit(z | 0x80);
        z >>= 7;
    }
    emit(z);
}

static int rd(const u8 **pp)
{
    const u8 *p = *pp;
    u32 z = 0, c;
    int sh = 0;
    do {
        c = *p++;
        z |= (c & 0x7F) << sh;
        sh += 7;
    } while ((c & 0x80) && sh < 35);
    *pp = p;
    return (int)((z >> 1) ^ (0u - (z & 1)));
}

/* ------------------------------------------------------------------ reading: words */
static int word(const char **w)
{
    const char *p = BK.lp;
    while (p < BK.le && is_space(*p))
        p++;
    *w = p;
    while (p < BK.le && !is_space(*p))
        p++;
    BK.lp = p;
    if (p == *w)
        fail("the line ends too soon", 0, 0, 0);
    return (int)(p - *w);
}

static int is(const char *w, int n, const char *s)
{
    int k;
    for (k = 0; k < n; k++)
        if (w[k] != s[k])
            return 0;
    return s[n] == 0;
}

/* <file> is <slug>.mode (PAD-2240) */
static int file_is(const char *f, const char *s)
{
    int k = 0;
    while (k < 24 && f[k] && s[k] && f[k] == s[k])
        k++;
    return !s[k] && k + 5 <= 24 && is(f + k, 5, ".mode");
}

static int p_int(void)
{
    const char *w;
    int n = word(&w), k = 0, neg = 0;
    u32 v = 0;
    if (BK.err)
        return 0;
    if (w[0] == '-' || w[0] == '+') {
        neg = w[0] == '-';
        k = 1;
    }
    if (k == n) {
        fail("not a number: ", w, n, 0);
        return 0;
    }
    for (; k < n; k++) {
        if (w[k] < '0' || w[k] > '9') {
            fail("not a number: ", w, n, 0);
            return 0;
        }
        v = v * 10 + (u32)(w[k] - '0');
    }
    return neg ? (int)(0u - v) : (int)v;
}

static void p_int_out(void)
{
    emit_v(p_int());
}

static void p_text(void)
{
    const char *w;
    int n = word(&w);
    if (BK.err)
        return;
    if (w[0] != '\'') {
        fail("not a text: ", w, n, 0);
        return;
    }
    emit_v((int)(w + 1 - BK.base));
}

static void p_val(void)
{
    const char *w;
    int n = word(&w);
    if (BK.err)
        return;
    if (++BK.nest > B_NEST) {
        fail("values inside each other too deep", 0, 0, 0);
        return;
    }
    if (is(w, n, "n")) {
        emit(V_N);
        p_int_out();
    } else if (is(w, n, "v") || is(w, n, "h") || is(w, n, "tl") || is(w, n, "cs") || is(w, n, "pk")) {
        emit(is(w, n, "v") ? V_V : is(w, n, "h") ? V_H : is(w, n, "tl") ? V_TL : is(w, n, "cs") ? V_CS : V_PK);
        p_int_out();
    } else if (is(w, n, "sc") || is(w, n, "tot") || is(w, n, "sl") || is(w, n, "b") || is(w, n, "p") || is(w, n, "cc")) {
        emit(is(w, n, "sc") ? V_SC : is(w, n, "tot") ? V_TOT : is(w, n, "sl") ? V_SL : is(w, n, "b") ? V_B :
             is(w, n, "p") ? V_P : V_CC);
    } else if (is(w, n, "o")) {
        emit(V_O);
        p_int_out();
        p_val();
        p_val();
    } else {
        fail("not a value: ", w, n, 0);
    }
    BK.nest--;
}

static void p_cond(void)
{
    const char *w;
    int n = word(&w);
    if (BK.err)
        return;
    if (++BK.nest > B_NEST) {
        fail("conditions inside each other too deep", 0, 0, 0);
        return;
    }
    if (is(w, n, "cmp")) {
        emit(C_CMP);
        p_int_out();
        p_val();
        p_val();
    } else if (is(w, n, "and") || is(w, n, "or")) {
        emit(is(w, n, "and") ? C_AND : C_OR);
        p_cond();
        p_cond();
    } else if (is(w, n, "not")) {
        emit(C_NOT);
        p_cond();
    } else if (is(w, n, "run") || is(w, n, "can") || is(w, n, "lit") || is(w, n, "stock") || is(w, n, "f")) {
        emit(is(w, n, "run") ? C_RUN : is(w, n, "can") ? C_CAN : is(w, n, "lit") ? C_LIT : is(w, n, "stock") ? C_STOCK : C_F);
    } else if (is(w, n, "saveon")) {                        /* PAD-2743 */
        emit(C_SAVEON);
    } else if (is(w, n, "pl")) {
        emit(C_PL);
        p_int_out();
    } else {
        fail("not a condition: ", w, n, 0);
    }
    BK.nest--;
}

static void p_body(void);

static void p_has(void)
{
    p_int_out();
    p_val();
}

static void p_stmt(void)
{
    const char *w;
    int n = word(&w), k;
    if (BK.err)
        return;
    if (is(w, n, "startm") || is(w, n, "endm") || is(w, n, "unlight") || is(w, n, "alloff") || is(w, n, "pass")) {
        emit(is(w, n, "startm") ? S_STARTM : is(w, n, "endm") ? S_ENDM : is(w, n, "unlight") ? S_UNLIGHT :
             is(w, n, "alloff") ? S_ALLOFF : S_PASS);
    } else if (is(w, n, "addt") || is(w, n, "sett") || is(w, n, "setl") || is(w, n, "score") || is(w, n, "prog")) {
        emit(is(w, n, "addt") ? S_ADDT : is(w, n, "sett") ? S_SETT : is(w, n, "setl") ? S_SETL :
             is(w, n, "score") ? S_SCORE : S_PROG);
        p_val();
    } else if (is(w, n, "mb") || is(w, n, "coil")) {
        emit(is(w, n, "mb") ? S_MB : S_COIL);
        p_int_out();
        p_int_out();
    } else if (is(w, n, "saver")) {                         /* PAD-2743: s, flash, grace ms, by hand, keep, most, its lamps */
        emit(S_SAVER);
        for (k = 0; k < 6; k++)
            p_int_out();
        k = p_int();
        if (k < 0 || k > SAVER_LAMPS) {
            fail_n("a ball save of ", k, " lamps");
            return;
        }
        emit_v(k);
        while (k-- > 0 && !BK.err)
            p_int_out();
    } else if (is(w, n, "saveoff")) {
        emit(S_SAVEOFF);
    } else if (is(w, n, "tstop") || is(w, n, "showoff") || is(w, n, "save") || is(w, n, "gsnd") ||
               is(w, n, "lampoff") || is(w, n, "panel")) {
        emit(is(w, n, "tstop") ? S_TSTOP : is(w, n, "showoff") ? S_SHOWOFF : is(w, n, "save") ? S_SAVE :
             is(w, n, "gsnd") ? S_GSND : is(w, n, "lampoff") ? S_LAMPOFF : S_PANEL);
        p_int_out();
    } else if (is(w, n, "set") || is(w, n, "chg") || is(w, n, "sethits") || is(w, n, "tstart")) {
        emit(is(w, n, "set") ? S_SET : is(w, n, "chg") ? S_CHG : is(w, n, "sethits") ? S_SETHITS : S_TSTART);
        p_int_out();
        p_val();
    } else if (is(w, n, "if")) {
        if (++BK.nest > B_NEST) {
            fail("blocks inside each other too deep", 0, 0, 0);
            return;
        }
        emit(S_IF);
        p_cond();
        p_body();
        p_body();
        BK.nest--;
    } else if (is(w, n, "lamp") || is(w, n, "fade")) {
        emit(is(w, n, "lamp") ? S_LAMP : S_FADE);
        p_int_out();
        p_int_out();
        p_int_out();
    } else if (is(w, n, "light")) {
        emit(S_LIGHT);
        for (k = 0; k < 4; k++)
            p_int_out();
    } else if (is(w, n, "title") || is(w, n, "hud")) {
        emit(is(w, n, "title") ? S_TITLE : S_HUD);
        p_text();
        p_has();
    } else if (is(w, n, "words")) {
        emit(S_WORDS);
        p_text();
        p_has();
        p_int_out();
    } else if (is(w, n, "log")) {
        emit(S_LOG);
        p_text();
    } else if (is(w, n, "logn")) {                          /* PAD-2413: a number, by its name */
        emit(S_LOGN);
        p_text();
        p_val();
    } else if (is(w, n, "startn") || is(w, n, "endn")) {    /* PAD-2240: another of your modes, by file name */
        emit(is(w, n, "startn") ? S_STARTN : S_ENDN);
        p_text();
    } else if (is(w, n, "at")) {                            /* PAD-2392: only a watched Try it has these */
        emit(S_AT);
        p_int_out();
    } else if (is(w, n, "hear")) {                          /* PAD-2367 */
        emit(S_HEAR);
        p_int_out();
    } else if (is(w, n, "gauge")) {                         /* PAD-2369: pips, its colour, how many are lit */
        emit(S_GAUGE);
        p_int_out();
        p_int_out();
        p_val();
    } else if (is(w, n, "ctr")) {
        emit(S_CTR);
        p_int_out();
        p_text();
        p_val();
    } else if (is(w, n, "award")) {
        emit(S_AWARD);
        p_text();
        p_has();
        p_text();
        p_int_out();
    } else if (is(w, n, "show")) {
        int c = 0;
        emit(S_SHOW);
        for (k = 0; k < 6; k++)
            p_int_out();
        c = p_int();
        if (!BK.err && (c < 0 || c > 4096))
            fail_n("a light show of ", c, " lamps");
        emit_v(c);
        for (k = 0; k < c && !BK.err; k++)
            p_int_out();
    } else {
        fail("a block this runtime does not play: ", w, n, 0);  /* snd and music among them */
    }
}

/* a body: its count, its length in bytes (2), its blocks */
static void p_body(void)
{
    int n = p_int(), k;
    u32 at;
    if (BK.err)
        return;
    if (n < 0 || n > 4096) {
        fail_n("a body of ", n, " blocks");
        return;
    }
    emit_v(n);
    at = BK.top;
    emit(0);
    emit(0);
    for (k = 0; k < n && !BK.err; k++)
        p_stmt();
    if (!BK.err) {
        u32 len = BK.top - at - 2;
        if (len > 0xFFFF) {
            fail("a body too long for the runtime", 0, 0, 0);
            return;
        }
        ((u8 *)at)[0] = (u8)len;
        ((u8 *)at)[1] = (u8)(len >> 8);
    }
}

static void p_hat(struct bscript *s, const u8 *code)
{
    const char *w;
    int n = word(&w), k, j;
    if (BK.err)
        return;
    if (is(w, n, "start") || is(w, n, "end") || is(w, n, "anyshot") || is(w, n, "ballend") || is(w, n, "drain")) {
        s->hat = is(w, n, "start") ? H_START : is(w, n, "end") ? H_END : is(w, n, "anyshot") ? H_ANYSHOT :
                 is(w, n, "ballend") ? H_BALLEND : H_DRAIN;
    } else if (is(w, n, "switch") || is(w, n, "every") || is(w, n, "left") || is(w, n, "timer")) {
        s->hat = is(w, n, "switch") ? H_SWITCH : is(w, n, "every") ? H_EVERY : is(w, n, "left") ? H_LEFT : H_TIMER;
        s->a = p_int();
        if (s->hat == H_SWITCH)
            s->when = (u8)s->a;
    } else if (is(w, n, "shot") || is(w, n, "played")) {
        s->hat = is(w, n, "shot") ? H_SHOT : H_PLAYED;
        s->a = p_int();
        s->b = p_int();
        if (s->hat == H_SHOT)
            s->when = (u8)s->b;
    } else if (is(w, n, "combo")) {
        int c = p_int(), ms = p_int(), when = p_int(), steps = p_int();
        if (BK.err)
            return;
        if (c < 0 || c >= B_COMBOS) {
            fail_n("a combo numbered ", c, 0);
            return;
        }
        if (steps < 0 || steps > 64) {
            fail_n("a combo of ", steps, " steps");
            return;
        }
        s->hat = H_COMBO;
        s->a = c;
        s->b = ms;
        s->when = (u8)when;
        s->steps = BK.top - (u32)code;
        emit_v(steps);
        for (k = 0; k < steps && !BK.err; k++) {
            int m = p_int();
            if (m < 0 || m > 128) {
                fail_n("a combo step of ", m, " shots");
                return;
            }
            emit_v(m);
            for (j = 0; j < m && !BK.err; j++)
                p_int_out();
        }
    } else if (is(w, n, "saved")) {                         /* PAD-2743: when */
        s->hat = H_SAVED;
        s->when = (u8)p_int();
    } else if (is(w, n, "vchg")) {                          /* PAD-2369: variable, test, value, when */
        s->hat = H_VCHG;
        s->a = p_int();
        s->test = (u8)p_int();
        s->b = p_int();
        s->when = (u8)p_int();
    } else {
        fail("a When block this runtime does not play: ", w, n, 0);
    }
}

static int count_words(const char *p)
{
    int n = 0;
    while (*p && *p != '\n') {
        while (is_space(*p))
            p++;
        if (!*p || *p == '\n')
            break;
        n++;
        while (*p && *p != '\n' && !is_space(*p))
            p++;
    }
    return n;
}

/* a name line's words: text words (bsw ...) or numbers (bswn ...) */
static void names_of(const char *line, const char **names, short *ids, int n)
{
    int k;
    BK.lp = line;
    BK.le = line;
    while (*BK.le && *BK.le != '\n')
        BK.le++;
    for (k = 0; k < n && !BK.err; k++) {
        if (names) {
            const char *w;
            int wn = word(&w);
            if (!BK.err && w[0] != '\'')
                fail("not a text: ", w, wn, 0);
            names[k] = w + 1;
        } else {
            ids[k] = (short)p_int();
        }
    }
}

static const char *const NAME_WORD[8] = {"bsw", "blamp", "bcoil", "bsnd", "bgm", "bswn", "blampn", "bcoiln"};

/* the .blk text -> its program in the arena, or 0 with BK.msg */
static struct bmode *parse(const char *text)
{
    struct bmode *b = (struct bmode *)alloc(sizeof(struct bmode));
    const char *p = text;
    int k, nsc = 0, ncombos = 0, cnt[8];
    if (!b)
        return 0;
    b->text = text;
    b->code = (u8 *)BK.top;
    BK.base = text;
    BK.line_no = 0;
    for (k = 0; k < 8; k++)
        BK.names_at[k] = 0;
    while (*p && !BK.err) {
        const char *w;
        int n;
        BK.line_no++;
        BK.lp = p;
        BK.le = p;
        while (*BK.le && *BK.le != '\n')
            BK.le++;
        p = *BK.le ? BK.le + 1 : BK.le;
        BK.nest = 0;
        while (BK.lp < BK.le && is_space(*BK.lp))
            BK.lp++;
        if (BK.lp == BK.le || *BK.lp == '#')
            continue;
        n = word(&w);
        if (is(w, n, "bvars")) {
            int v = 0;
            b->kept = 0;
            while (BK.lp < BK.le) {
                const char *x;
                int xn;
                while (BK.lp < BK.le && is_space(*BK.lp))
                    BK.lp++;
                if (BK.lp == BK.le)
                    break;
                xn = word(&x);
                if (v >= B_VARS) {
                    fail_n("more than ", B_VARS, " variables");
                    break;
                }
                if (is(x, xn, "1"))
                    b->kept |= 1u << v;
                v++;
            }
            b->nvars = (u8)v;
        } else if (is(w, n, "bstart")) {
            int v = 0;
            while (!BK.err) {
                while (BK.lp < BK.le && is_space(*BK.lp))
                    BK.lp++;
                if (BK.lp == BK.le || v == B_VARS)
                    break;
                b->start[v++] = p_int();
            }
        } else if (is(w, n, "btimers")) {
            int t = p_int();
            if (!BK.err && (t < 0 || t > B_TIMERS))
                fail_n("more than ", B_TIMERS, " timers");
            b->ntimers = (u8)t;
        } else if (is(w, n, "bfile")) {
            const char *x;
            int xn = word(&x);
            if (!BK.err && x[0] != '\'')
                fail("not a text: ", x, xn, 0);
            b->nfiles++;
        } else if (is(w, n, "bstock")) {
            while (BK.lp < BK.le && !BK.err) {
                while (BK.lp < BK.le && is_space(*BK.lp))
                    BK.lp++;
                if (BK.lp == BK.le)
                    break;
                p_int();                    /* the game's own modes: none on pinHeck */
            }
        } else if (is(w, n, "bs")) {
            struct bscript *s = &BK.tmp[nsc];
            if (nsc >= B_SCRIPTS) {
                fail_n("more than ", B_SCRIPTS, " scripts");
                break;
            }
            s->hat = 0;
            s->when = WHEN_ANY;
            s->test = 0;
            s->a = s->b = 0;
            s->steps = 0;
            p_hat(s, b->code);
            s->body = BK.top - (u32)b->code;
            p_body();
            if (BK.err)
                break;
            {
                int left = 0;
                while (BK.lp < BK.le) {
                    while (BK.lp < BK.le && is_space(*BK.lp))
                        BK.lp++;
                    if (BK.lp < BK.le) {
                        const char *x;
                        word(&x);
                        left++;
                    }
                }
                if (left) {
                    fail_n("", left, " words left over");
                    break;
                }
            }
            if (s->hat == H_COMBO && s->a + 1 > ncombos)
                ncombos = s->a + 1;
            nsc++;
        } else {
            for (k = 0; k < 8; k++)
                if (is(w, n, NAME_WORD[k])) {
                    BK.names_at[k] = BK.lp;
                    while (k < 5 && !BK.err) {      /* text words: each starts with ' */
                        const char *x;
                        int xn;
                        while (BK.lp < BK.le && is_space(*BK.lp))
                            BK.lp++;
                        if (BK.lp == BK.le)
                            break;
                        xn = word(&x);
                        if (x[0] != '\'')
                            fail("not a text: ", x, xn, 0);
                    }
                    break;
                }
            if (k == 8)
                fail("an unknown line ", w, n, 0);
        }
    }
    if (BK.err)
        return 0;
    BK.line_no = 0;
    b->nsc = (u8)nsc;
    b->ncombos = (u8)ncombos;
    b->sc = (struct bscript *)alloc(sizeof(struct bscript) * (u32)(nsc ? nsc : 1));
    if (!b->sc)
        return 0;
    for (k = 0; k < nsc; k++) {
        b->sc[k].hat = BK.tmp[k].hat;
        b->sc[k].when = BK.tmp[k].when;
        b->sc[k].test = BK.tmp[k].test;
        b->sc[k].a = BK.tmp[k].a;
        b->sc[k].b = BK.tmp[k].b;
        b->sc[k].steps = BK.tmp[k].steps;
        b->sc[k].body = BK.tmp[k].body;
    }
    for (k = 0; k < 8; k++) {
        cnt[k] = BK.names_at[k] ? count_words(BK.names_at[k]) : 0;
        if (cnt[k] > B_NAMES) {
            fail_n("more than ", B_NAMES, " names of one kind");
            return 0;
        }
    }
    b->nsw = (u8)cnt[0];
    b->nlamp = (u8)cnt[1];
    b->ncoil = (u8)cnt[2];
    b->nsnd = (u8)cnt[3];
    b->ngm = (u8)cnt[4];
    b->sw_name = (const char **)alloc(4 * (u32)cnt[0] + 4);
    b->lamp_name = (const char **)alloc(4 * (u32)cnt[1] + 4);
    b->coil_name = (const char **)alloc(4 * (u32)cnt[2] + 4);
    b->snd_name = (const char **)alloc(4 * (u32)cnt[3] + 4);
    b->sw_id = (short *)alloc(2 * (u32)cnt[0] + 4);
    b->lamp_id = (short *)alloc(2 * (u32)cnt[1] + 4);
    b->coil_id = (short *)alloc(2 * (u32)cnt[2] + 4);
    b->var = (int *)alloc(4 * (u32)b->nvars + 4);
    b->last = (int *)alloc(4 * (u32)b->nvars + 4);
    b->hits = (int *)alloc(4 * (u32)cnt[0] + 4);
    b->t_end = (u32 *)alloc(4 * (u32)b->ntimers + 4);
    b->cat = (u32 *)alloc(4 * (u32)ncombos + 4);
    b->cstep = (u8 *)alloc((u32)ncombos + 4);
    b->every_next = (u32 *)alloc(4 * (u32)nsc + 4);
    b->held = (struct bheld *)alloc(sizeof(struct bheld) * (u32)cnt[1] + 4);
    if (BK.err)
        return 0;
    for (k = 0; k < cnt[0]; k++)
        b->sw_id[k] = -1;
    for (k = 0; k < cnt[1]; k++)
        b->lamp_id[k] = -1;
    for (k = 0; k < cnt[2]; k++)
        b->coil_id[k] = -1;
    if (cnt[0])
        names_of(BK.names_at[0], b->sw_name, 0, cnt[0]);
    if (cnt[1])
        names_of(BK.names_at[1], b->lamp_name, 0, cnt[1]);
    if (cnt[2])
        names_of(BK.names_at[2], b->coil_name, 0, cnt[2]);
    if (cnt[3])
        names_of(BK.names_at[3], b->snd_name, 0, cnt[3]);
    if (cnt[5])
        names_of(BK.names_at[5], 0, b->sw_id, cnt[5] < cnt[0] ? cnt[5] : cnt[0]);
    if (cnt[6])
        names_of(BK.names_at[6], 0, b->lamp_id, cnt[6] < cnt[1] ? cnt[6] : cnt[1]);
    if (cnt[7])
        names_of(BK.names_at[7], 0, b->coil_id, cnt[7] < cnt[2] ? cnt[7] : cnt[2]);
    if (BK.err)
        return 0;
    b->panel_on = 1;
    return b;
}

/* ------------------------------------------------------------------ the game, as the blocks see it */
static int b_playing(void)
{
    return R.live && !GAME_tilt;
}

static int b_can_start(int i)
{
    return b_playing() && !blocked(i, GAME_millis);
}

static int b_balls(void)
{
    return R.live ? R.inplay : 0;
}

static int b_player(void)
{
    return GAME_player & 3 ? GAME_player : 1;
}

static int b_timed(int i)
{
    return R.m[i].running && R.m[i].ends_at;
}

static u32 b_left_ms(int i, u32 now)
{
    return R.m[i].ends_at > now ? R.m[i].ends_at - now : 0;
}

static void b_ends(int i, u32 at)
{
    R.m[i].ends_at = at ? at : 1;
}

static void b_start(int i, const char *why)
{
    lb_mode(i);
    lb_s("started by ");
    lb_s(why);
    lb_end();
    earned(i, GAME_millis);                         /* PAD-2367: with start_at it waits for a ball there */
}

/* a lamp's brightness in the game's lamp table (0..lamp_max): its brightest channel */
static u8 b_level(u32 rgb)
{
    u32 c = rgb & 255, mx = D.lamp_max ? D.lamp_max : 8;
    if (((rgb >> 8) & 255) > c)
        c = (rgb >> 8) & 255;
    if (((rgb >> 16) & 255) > c)
        c = (rgb >> 16) & 255;
    if (!c)
        return 0;
    c = (c * mx * 2 + 255) / 510;
    return (u8)(c ? c : 1);
}

/* num / den as 0..4096 */
static u32 frac12(u32 num, u32 den)
{
    while (den > 0x7FFFF) {
        den >>= 1;
        num >>= 1;
    }
    if (!den)
        return 4096;
    if (num > den)
        num = den;
    return num * 4096 / den;
}

static u32 mix(u32 a, u32 b, u32 f)
{
    u32 out = 0;
    int sh;
    for (sh = 16; sh >= 0; sh -= 8) {
        int ca = (int)((a >> sh) & 255), cb = (int)((b >> sh) & 255);
        out |= ((u32)(ca + (cb - ca) * (int)f / 4096) & 255) << sh;
    }
    return out;
}

/* ------------------------------------------------------------------ lamps */
static void paint_one(struct bmode *b, int k, u32 now)
{
    struct bheld *h = &b->held[k];
    u32 rgb = h->rgb;
    if (h->fading) {
        if (now >= h->f_t1) {
            h->fading = 0;
            h->rgb = rgb = h->f_to;
        } else {
            rgb = mix(h->f_from, h->f_to, h->f_t1 > h->f_t0 ? frac12(now - h->f_t0, h->f_t1 - h->f_t0) : 4096);
        }
    }
    if (h->blink && ((now % 1000) * h->blink * 2 / 1000) % 2)
        rgb = 0;
    if (!h->painted || h->painted_rgb != rgb) {
        h->painted = 1;
        h->painted_rgb = rgb;
        h->lvl = b_level(rgb);
    }
}

/* owner of the lamp from now; rgb < 0: keep its colour; run < 0: the mode runs */
static struct bheld *take(int i, int k, int owner, int has_rgb, u32 rgb, u32 blink, int run)
{
    struct bmode *b = BM(i);
    struct bheld *h;
    if (k < 0 || k >= b->nlamp)
        return 0;
    h = &b->held[k];
    if (!h->owner) {
        h->rgb = 0;
        h->blink = 0;
    }
    h->owner = (u8)owner;
    h->run = (u8)(run < 0 ? R.m[i].running : run);
    h->fading = 0;
    if (has_rgb) {
        h->rgb = rgb;
        h->blink = (u8)(blink > 255 ? 255 : blink);
    }
    paint_one(b, k, GAME_millis);
    return h;
}

/* hand lamps back to the game: lamp k (-1 any), of owner (0 any), only those taken while it ran */
static void give(int i, int lamp, int owner, int run_only)
{
    struct bmode *b = BM(i);
    int k;
    for (k = 0; k < b->nlamp; k++) {
        struct bheld *h = &b->held[k];
        if (!h->owner || (lamp >= 0 && k != lamp) || (owner && h->owner != owner) || (run_only && !h->run))
            continue;
        h->owner = 0;
        h->painted = 0;
        h->fading = 0;
    }
}

/* tri(x) of x = num / den as 0..4096 */
static u32 tri12(u32 num, u32 den)
{
    u32 two = 2 * num, d = two > den ? two - den : den - two;
    return frac12(den - (d > den ? den : d), den);
}

static void paint_shows(int i, u32 now)
{
    struct bmode *b = BM(i);
    int s;
    for (s = 0; s < B_SHOWS; s++) {
        struct bshow *w = &b->show[s];
        const u8 *p;
        u32 tq, n = 0, k, cnt, head;
        int all, j;
        if (!w->on)
            continue;
        tq = (now - w->t0) % w->ms;
        p = b->code + w->ids;
        all = rd(&p);
        {
            const u8 *q = p;
            for (j = 0; j < all; j++) {
                int id = rd(&q);
                if (id >= 0 && id < b->nlamp)
                    n++;
            }
        }
        if (!n)
            continue;
        cnt = tq * (n + 1) / w->ms;
        head = tq * n / w->ms;
        k = 0;
        for (j = 0; j < all; j++) {
            int lamp = rd(&p);
            u32 c = w->c2;
            struct bheld *h;
            if (lamp < 0 || lamp >= b->nlamp)
                continue;
            if (w->fx == 0)
                c = 0;
            else if (w->fx == 1)
                c = w->c1;
            else if (w->fx == 2) {
                if ((head + n - k % n) % n < w->size)
                    c = w->c1;
            } else if (w->fx == 3) {
                u32 den = w->ms * n, x = (tq * n + den - (k * w->ms) % den) % den;
                c = mix(w->c2, w->c1, tri12(x, den));
            } else if (w->fx == 4)
                c = k < cnt ? w->c1 : w->c2;
            else if (w->fx == 5)
                c = (int)k < (int)n - (int)cnt ? w->c1 : w->c2;
            else if (w->fx == 6)
                c = mix(w->c2, w->c1, tri12(tq, w->ms));
            h = &b->held[lamp];
            if (h->owner == OWN_SHOW + s) {
                h->rgb = c;
                h->blink = 0;
            }
            k++;
        }
    }
}

/* the held lamps over the game's, every ms (after houseKeeping filled the table) */
static void blk_lamps(void)
{
    int i, k;
    if (!BK.any)
        return;
    for (i = 0; i < D.count; i++) {
        struct bmode *b = BM(i);
        if (!b)
            continue;
        for (k = 0; k < b->nlamp; k++) {
            int n = b->lamp_id[k];
            if (b->held[k].owner && b->held[k].painted && n >= 0 && n < 64)
                GAME_lamp_ram[n] = b->held[k].lvl;
        }
    }
    if (BK.sv.on)                                   /* PAD-2743: the ball save's light, over both */
        for (k = 0; k < BK.sv.nl; k++)
            GAME_lamp_ram[BK.sv.lamp[k]] = BK.sv.state == 1 || (BK.sv.state == 2 && (GAME_millis >> 6) % 2 == 0) ? b_level(0xffffff) : 0;
}

/* ------------------------------------------------------------------ PAD-2743: the ball save
   The game's own ball save does the saving: its timer is kept at what ours has left, light and grace together, and a
   longer one of the game's own goes on when ours is over.  The game cuts its timer with the ball it gives back. */
static int sv_lit(void)
{
    return BK.sv.on && GAME_millis < BK.sv.end;
}

static void sv_ask(u32 now)
{
    u32 to = BK.sv.end + BK.sv.grace;
    if (BK.sv.game_end > to)
        to = BK.sv.game_end;
    GAME_save_timer = to > now ? to - now : 1;
}

static void sv_over(const char *why, int ball_ended)
{
    struct bsaver *s = &BK.sv;
    u32 now = GAME_millis;
    if (!s->on)
        return;
    s->on = 0;
    if (!ball_ended && GAME_save_timer)
        GAME_save_timer = s->game_end > now ? s->game_end - now : 1;        /* 1 ms: the game's own countdown ends it */
    lb_begin(-1);
    lb_s("ball save of ");
    lb_name_of(s->i);
    lb_s(" over (");
    lb_s(why);
    lb_s("): ");
    lb_n(s->n);
    lb_s(" saved");
    lb_end();
}

static void sv_tick(void)
{
    static const char *const says[3] = {"ball save: the light is on", "ball save: the light blinks",
                                        "ball save: the light is out"};
    struct bsaver *s = &BK.sv;
    u32 now = GAME_millis;
    u8 st;
    if (!s->on)
        return;
    if (!b_playing()) {
        sv_over("the ball ended", 1);
        return;
    }
    if (now >= s->end + s->grace) {
        sv_over("its time is up", 0);
        return;
    }
    if (now < s->end && GAME_save_timer + 1000 < s->end - now)
        sv_ask(now);
    st = now >= s->end ? 3 : s->end - now <= s->flash ? 2 : 1;
    if (st != s->state) {
        s->state = st;
        lb_begin(-1);
        lb_s(says[st - 1]);
        lb_end();
    }
}

static void sv_start(int i, const u8 **pp)
{
    struct bsaver *s = &BK.sv;
    u32 now = GAME_millis;
    int a[6], k, n, lamp;
    for (k = 0; k < 6; k++)
        a[k] = rd(pp);
    n = rd(pp);
    lb_mode(i);
    if (a[4] && sv_lit()) {
        while (n-- > 0)
            rd(pp);
        lb_s("ball save: one is running with ");
        lb_n((int)(s->end - now));
        lb_s(" ms left, kept as it is");
        lb_end();
        return;
    }
    if (a[0] < 1 || !b_playing()) {
        while (n-- > 0)
            rd(pp);
        lb_s("ball save refused: no ball is in play");
        lb_end();
        return;
    }
    if (!s->on)
        s->game_end = now + GAME_save_timer;
    s->i = (u8)i;
    s->nl = 0;
    for (k = 0; k < n; k++) {
        lamp = rd(pp);
        lamp = lamp >= 0 && lamp < BM(i)->nlamp ? BM(i)->lamp_id[lamp] : -1;
        if (lamp >= 0 && lamp < 64)
            s->lamp[s->nl++] = (short)lamp;
    }
    s->flash = (u32)a[1];
    s->grace = (u32)a[2];
    s->most = (u8)a[5];
    s->n = 0;
    s->state = 0;
    s->end = now + 1000u * (u32)a[0];
    s->on = 1;
    sv_ask(now);
    lb_s("ball save ");
    lb_n(a[0]);
    lb_s(" s, flashing its last ");
    lb_n(a[1]);
    lb_s(" ms, grace ");
    lb_n(a[2]);
    lb_s(" ms, light ");
    for (k = 0; k < s->nl; k++) {
        lb_s(k ? ", lamp " : "lamp ");
        lb_n(s->lamp[k]);
    }
    lb_s(s->nl ? "" : "none");
    if (s->most) {
        lb_s(", at most ");
        lb_n(s->most);
        lb_s(" saved");
    }
    lb_end();
    sv_tick();
}

static void sv_stop(int i)
{
    struct bsaver *s = &BK.sv;
    u32 now = GAME_millis;
    if (!s->on)
        return;
    if (s->end > now + s->flash) {
        s->end = now + s->flash;
        sv_ask(now);
    }
    lb_mode(i);
    lb_s("ball save stopped: ");
    lb_n(s->end > now ? (int)(s->end - now) : 0);
    lb_s(" ms of its light left, then ");
    lb_n((int)s->grace);
    lb_s(" ms of grace");
    lb_end();
    sv_tick();
}

/* ------------------------------------------------------------------ values and conditions */
static int val(int i, const u8 **pp)
{
    struct bmode *b = BM(i);
    int w = *(*pp)++, k;
    u32 now = GAME_millis;
    switch (w) {
    case V_N:
        return rd(pp);
    case V_V:
        k = rd(pp);
        return k >= 0 && k < b->nvars ? b->var[k] : 0;
    case V_H:
        k = rd(pp);
        return k >= 0 && k < b->nsw ? b->hits[k] : 0;
    case V_TL:
        k = rd(pp);
        if (k < 0 || k >= b->ntimers || !b->t_end[k])
            return 0;
        return b->t_end[k] > now ? (int)(b->t_end[k] - now) : 0;
    case V_CS:
        k = rd(pp);
        return k >= 0 && k < b->ncombos ? b->cstep[k] : 0;
    case V_PK:
        rd(pp);
        return 0;
    case V_SC:
        return R.m[i].made;
    case V_TOT:
        return (int)R.m[i].total;
    case V_SL:
        return b_timed(i) ? (int)((b_left_ms(i, now) + 999) / 1000) : 0;
    case V_B:
        k = b_balls();
        return k > 1 ? k : 1;
    case V_P:
        return b_player();
    case V_CC:
        return b->chain;
    case V_O: {
        int op = rd(pp), a = val(i, pp), c = val(i, pp);
        if (op == 0)
            return a + c;
        if (op == 1)
            return a - c;
        if (op == 2)
            return a * c;
        if (op == 3)
            return !c ? 0 : (c == -1 ? (int)(0u - (u32)a) : a / c);
        if (op == 4)                                    /* PAD-2267: bits (32 of them here) */
            return a & c;
        if (op == 5)
            return a | c;
        if (op == 6)
            return a ^ c;
        if (op == 7)
            return a & ~c;
        if (op == 8)
            return c < 0 || c > 31 ? 0 : (int)((u32)a << c);
        if (op == 9)
            return c < 0 || c > 31 ? 0 : a >> c;
        return 0;
    }
    }
    return 0;
}

static int cond(int i, const u8 **pp)
{
    struct bmode *b = BM(i);
    int w = *(*pp)++;
    switch (w) {
    case C_CMP: {
        int op = rd(pp), a = val(i, pp), d = val(i, pp);
        return op == 0 ? a < d : op == 1 ? a <= d : op == 2 ? a == d : op == 3 ? a != d : op == 4 ? a >= d :
               op == 5 ? a > d : 0;
    }
    case C_AND: {
        int x = cond(i, pp), y = cond(i, pp);
        return x && y;
    }
    case C_OR: {
        int x = cond(i, pp), y = cond(i, pp);
        return x || y;
    }
    case C_NOT:
        return !cond(i, pp);
    case C_RUN:
        return R.m[i].running;
    case C_CAN:
        return !R.m[i].running && b_can_start(i);
    case C_LIT:
        return b->lit;
    case C_STOCK:
        return 0;                       /* the game keeps no modes of its own a mode can see */
    case C_F:
        return 0;
    case C_SAVEON:
        return sv_lit();
    case C_PL:
        rd(pp);
        return 0;
    }
    return 0;
}

/* ------------------------------------------------------------------ the screen's lines */
static void put_commas(char **pp, char *e, int v)
{
    char t[16];
    int n = 0, k = 0;
    u32 u = v < 0 ? (u32)0 - (u32)v : (u32)v;
    do {
        if (k && k % 3 == 0)
            t[n++] = ',';
        t[n++] = (char)('0' + u % 10);
        u /= 10;
        k++;
    } while (u);
    if (v < 0)
        t[n++] = '-';
    while (n && *pp < e)
        *(*pp)++ = t[--n];
}

/* PB's pb_num: the text, and the value after it when the block has one */
static void with_number(char *out, const char *tok, int has, int v)
{
    char *p = out, *e = out + B_LINE;
    p += untext(tok, out, B_LINE);
    if (has) {
        if (p != out && p < e)
            *p++ = ' ';
        put_commas(&p, e, v);
    }
    *p = 0;
}

static void set_line(struct bmode *b, int k, const char *s)
{
    int n;
    for (n = 0; n < B_LINE && s[n]; n++)
        b->lines[k][n] = s[n];
    b->lines[k][n] = 0;
    if (n)
        b->lines_on |= (u8)(1 << k);
    else
        b->lines_on &= (u8)~(1 << k);
}

/* ------------------------------------------------------------------ the blocks the game does */
static void b_multiball(int i, int balls, int save)
{
    u32 now = GAME_millis;
    int have = b_balls() > 1 ? b_balls() : 1;
    if (balls > have && R.m[i].running) {
        int want = D.balls && balls > D.balls ? D.balls : balls;
        if (want > have) {
            R.m[i].mb = 3;                          /* the blocks' balls: served, the mode goes on */
            R.m[i].want = (u8)want;
            R.m[i].mb_until = now + 2000u + 3000u * (u32)(want - have);
            R.m[i].came = 0;
            R.m[i].one_since = 0;
        }
    }
    lb_mode(i);
    lb_s("multiball, ");
    lb_n(balls);
    lb_s(" balls asked for (");
    lb_n(have);
    lb_s(" in play), ball save ");
    lb_n(save);
    lb_s(" s");
    lb_end();
    if (save > 0) {
        R.m[i].save_until = now + 1000u * (u32)save;
        R.m[i].game_save_until = now + GAME_save_timer;
        save_at_least(1000u * (u32)save);
        log3(i, "ball save s ", 1, (u32)save, 0);
    }
}

static void b_save(int i, int secs)
{
    u32 now = GAME_millis;
    R.m[i].save_until = now + 1000u * (u32)secs;
    R.m[i].game_save_until = now + GAME_save_timer;
    save_at_least(1000u * (u32)secs);
    log3(i, "ball save s ", 1, (u32)secs, 0);
}

static void b_coil_says(int i, struct bmode *b, int k, const char *what, int has, int n, const char *tail)
{
    lb_mode(i);
    lb_s("coil ");
    lb_name(b->coil_name, b->ncoil, k);
    lb_s(what);
    if (has)
        lb_n(n);
    if (tail)
        lb_s(tail);
    lb_end();
}

/* a coil pulsed (ms 0) or held: padheck's rules (never while the game drives it, never too often) */
static void b_coil(int i, int k, int ms)
{
    struct bmode *b = BM(i);
    u32 now = GAME_millis;
    int c = k >= 0 && k < b->ncoil ? b->coil_id[k] : -1;
    if (c < 0 || c >= 24 || !D.coil_ok[c]) {
        b_coil_says(i, b, k, " is not one of this game's coils", 0, 0, 0);
        return;
    }
    minute(now);
    if (ms > 0) {
        int p = 8, t;
        ms = ms < 100 ? 100 : ms > 5000 ? 5000 : ms;
        if (!(D.coil_ok[c] & 2)) {
            b_coil_says(i, b, k, " not held: the game lets a mode only pulse it", 0, 0, 0);
            return;
        }
        if (!coil_may(c, 2)) {
            b_coil_says(i, b, k, " not held: no ball in play", 0, 0, 0);
            return;
        }
        if (R.hold_coil != NO_COIL) {
            b_coil_says(i, b, k, " not held: a hold is on", 0, 0, 0);
            return;
        }
        if ((R.hold_ended[c] && now - R.hold_ended[c] < 3000) || R.holds_this_minute >= 6) {
            b_coil_says(i, b, k, " not held: too soon", 0, 0, 0);
            return;
        }
        t = D.scale > 1 ? 1 : p;
        R.hold_coil = (u8)c;
        R.hold_owner = (u8)i;
        R.hold_t = (u8)t;
        R.hold_period = (u32)t * D.scale * 32 / (u32)p;
        R.hold_until = now + (u32)ms;
        R.hold_next = now;
        R.holds_this_minute++;
        b_coil_says(i, b, k, " held ", 1, ms, " ms");
        return;
    }
    if (!coil_may(c, 1)) {
        b_coil_says(i, b, k, " not fired: no ball in play", 0, 0, 0);
        return;
    }
    if (GAME_coil_busy[c]) {
        b_coil_says(i, b, k, " not fired: the game is driving it", 0, 0, 0);
        return;
    }
    if ((R.coil_last[c] && now - R.coil_last[c] < 250) || R.coil_count[c] >= 20) {
        b_coil_says(i, b, k, " not fired: too soon", 0, 0, 0);
        return;
    }
    GAME_coil_fire(GAME_this, c, D.coil_own[c]);
    R.coil_last[c] = now ? now : 1;
    R.coil_count[c]++;
    b_coil_says(i, b, k, " pulsed", 0, 0, 0);
}

/* ------------------------------------------------------------------ playing */
static void run(int i, const u8 *p);

/* PAD-2392: the Modes tab watches a Try it's blocks run. The emulator hooks this call (tools/pinheck_emu/blockwatch.py):
 * mode *i* is about to run its block *n*. */
void __attribute__((noinline)) pad_blk_at(int i, int n)
{
    __asm__ volatile("" : : "r"(i), "r"(n));
}

/* and reads the variables and timers where this says they are */
const u32 pad_blk_layout[10] = {
    BLK_RAM + __builtin_offsetof(struct bglob, magic), BLK_RAM + __builtin_offsetof(struct bglob, bm),
    __builtin_offsetof(struct bmode, var), __builtin_offsetof(struct bmode, t_end),
    __builtin_offsetof(struct bmode, nvars), __builtin_offsetof(struct bmode, ntimers),
    (u32)&R.m[0].running, (u32)&R.m[0].ends_at, sizeof R.m[0], (u32)&GAME_player,
};

/* skip a body: past its count and length */
static const u8 *body_end(const u8 *p)
{
    rd(&p);
    return p + 2 + (p[0] | (p[1] << 8));
}

static const u8 *stmt(int i, const u8 *p)
{
    struct bmode *b = BM(i);
    u32 now = GAME_millis;
    int w = *p++, v, k, a, c;
    char t[B_LINE + 1];
    switch (w) {
    case S_STARTM:
        if (!R.m[i].running && !b->ending && b_playing() && b_can_start(i))
            b_start(i, "its blocks");
        break;
    case S_ENDM:
        if (R.m[i].running) {
            stop(i, "its blocks)");
            draw(now);
        }
        break;
    case S_UNLIGHT:
        if (b->lit) {
            b->lit = 0;
            give(i, -1, OWN_LIT, 0);
            lb_begin(i);
            lb_s(" no longer lit");
            lb_end();
        }
        break;
    case S_ALLOFF:
        for (k = 0; k < B_SHOWS; k++)
            b->show[k].on = 0;
        for (k = 0; k < b->nlamp; k++)
            if (b->held[k].owner && b->held[k].owner != OWN_LIT)
                give(i, k, 0, 0);
        lb_mode(i);
        lb_s("lights off");
        lb_end();
        break;
    case S_PASS:
        break;
    case S_ADDT:
        v = val(i, &p);
        if (b_timed(i)) {
            int left = (int)b_left_ms(i, now) + v * 1000;
            if (left < 0)
                left = 0;
            b_ends(i, now + (u32)left);
            if (v > 0)
                b->left_done[0] = b->left_done[1] = 0;
            lb_mode(i);
            lb_c(v < 0 ? '-' : '+');
            lb_n(v < 0 ? -v : v);
            lb_s(" s, ");
            lb_n(left / 1000);
            lb_s(" left");
            lb_end();
        }
        break;
    case S_SETT:
    case S_SETL:
        v = val(i, &p);
        if (R.m[i].running && (w == S_SETT || !R.m[i].ends_at || (int)b_left_ms(i, now) < v * 1000)) {
            b_ends(i, now + 1000u * (u32)(v > 0 ? v : 0));
            b->left_done[0] = b->left_done[1] = 0;
            lb_mode(i);
            lb_n(v);
            lb_s(" s left");
            lb_end();
        }
        break;
    case S_SCORE:
        v = val(i, &p);
        if (v > 0) {
            u32 got = award((u32)v);
            if (R.m[i].running)
                R.m[i].total += got;
            lb_mode(i);
            lb_s("its blocks scored ");
            lb_n((int)got);
            lb_end();
        }
        break;
    case S_PROG:
        b->prog = val(i, &p);
        b->has_prog = 1;
        lb_mode(i);
        lb_s("the panel shows ");
        lb_n(b->prog);
        lb_end();
        break;
    case S_MB:
        a = rd(&p);
        c = rd(&p);
        b_multiball(i, a, c);
        break;
    case S_COIL:
        a = rd(&p);
        c = rd(&p);
        if (a >= 0 && a < b->ncoil)
            b_coil(i, a, c);
        break;
    case S_TSTOP:
        k = rd(&p);
        if (k >= 0 && k < b->ntimers)
            b->t_end[k] = 0;
        break;
    case S_SHOWOFF:
        k = rd(&p);
        if (k >= 0 && k < B_SHOWS && b->show[k].on) {
            b->show[k].on = 0;
            give(i, -1, OWN_SHOW + k, 0);
        }
        break;
    case S_SAVE:
        k = rd(&p);
        if (k > 0)
            b_save(i, k);
        break;
    case S_SAVER:                       /* PAD-2743 */
        sv_start(i, &p);
        break;
    case S_SAVEOFF:
        sv_stop(i);
        break;
    case S_GSND:
        k = rd(&p);
        if (k >= 0 && k < b->nsnd) {
            untext(b->snd_name[k], t, 3);
            sound_named(i, "blocks ", t);
        }
        break;
    case S_LAMPOFF:
        k = rd(&p);
        give(i, k, 0, 0);
        break;
    case S_PANEL:
        k = rd(&p);
        b->panel_on = k != 0;
        lb_mode(i);
        lb_s(k ? "the panel shown" : "the panel hidden");
        lb_end();
        break;
    case S_SET:
    case S_CHG:
        k = rd(&p);
        v = val(i, &p);
        if (k >= 0 && k < b->nvars)
            b->var[k] = w == S_SET ? v : b->var[k] + v;
        break;
    case S_SETHITS:
        k = rd(&p);
        v = val(i, &p);
        if (k >= 0 && k < b->nsw)
            b->hits[k] = v;
        break;
    case S_TSTART:
        k = rd(&p);
        v = val(i, &p);
        if (k >= 0 && k < b->ntimers) {
            b->t_end[k] = now + (u32)(v > 1 ? v : 1);
            if (!b->t_end[k])
                b->t_end[k] = 1;
        }
        break;
    case S_IF: {
        const u8 *then, *els;
        int yes = cond(i, &p);
        then = p;
        els = body_end(then);
        p = body_end(els);
        run(i, yes ? then : els);
        break;
    }
    case S_LAMP: {
        int lamp = rd(&p), rgb = rd(&p), blink = rd(&p);
        take(i, lamp, OWN_LAMP, 1, (u32)rgb, (u32)(blink > 0 ? blink : 0), -1);
        break;
    }
    case S_FADE: {
        int lamp = rd(&p), to = rd(&p), ms = rd(&p);
        struct bheld *h = take(i, lamp, OWN_LAMP, 0, 0, 0, -1);
        if (h) {
            if (ms < 1)
                ms = 1;
            if (ms > 3600000)
                ms = 3600000;
            h->f_from = h->rgb;
            h->f_to = (u32)to;
            h->f_t0 = now;
            h->f_t1 = now + (u32)ms;
            h->fading = 1;
            h->blink = 0;
        }
        break;
    }
    case S_LIGHT: {
        int sw = rd(&p), lamp = rd(&p), rgb = rd(&p), blink = rd(&p);
        if (b->lit && b->lit_lamp != lamp)
            give(i, -1, OWN_LIT, 0);
        b->lit = 1;
        b->lit_sw = sw;
        b->lit_lamp = lamp;
        b->lit_rgb = (u32)rgb;
        b->lit_blink = (u32)(blink > 0 ? blink : 0);
        if (!R.m[i].running)
            take(i, lamp, OWN_LIT, 1, (u32)rgb, b->lit_blink, 0);
        lb_begin(i);
        lb_s(" lit to start at ");
        lb_name(b->sw_name, b->nsw, sw);
        lb_s(" (lamp ");
        lb_name(b->lamp_name, b->nlamp, lamp);
        lb_s(")");
        lb_end();
        break;
    }
    case S_TITLE:
    case S_HUD:
    case S_WORDS: {
        const char *tok = b->text + rd(&p);
        int has = rd(&p);
        v = val(i, &p);
        if (w == S_WORDS)
            rd(&p);                         /* its colour: the DMD has one */
        with_number(t, tok, has, v);
        if (w == S_TITLE) {
            for (k = 0; k <= B_LINE && t[k]; k++)
                b->title[k] = t[k];
            b->title[k] = 0;
            b->has_title = 1;
            break;
        }
        set_line(b, w == S_WORDS ? LINE_WORDS : LINE_HUD, t);
        lb_mode(i);
        lb_s(w == S_WORDS ? "words \"" : "screen text \"");
        lb_s(t);
        lb_s("\"");
        lb_end();
        break;
    }
    case S_GAUGE: {                             /* PAD-2369: "****----"; its colour: the DMD has one */
        int pips = rd(&p);
        rd(&p);
        v = val(i, &p);
        if (b->ending)
            break;
        pips = pips < 1 ? 1 : pips > PIPS_MAX ? PIPS_MAX : pips;
        v = v < 0 ? 0 : v > pips ? pips : v;
        for (k = 0; k < pips; k++)
            t[k] = k < v ? '*' : '-';
        t[k] = 0;
        set_line(b, LINE_GAUGE, t);
        lb_mode(i);
        lb_s("the gauge shows ");
        lb_n(v);
        lb_s(" of ");
        lb_n(pips);
        lb_end();
        break;
    }
    case S_HEAR:
        k = rd(&p);
        quiet_set(i, !k);
        log3(i, !k ? "blocks: the game's sounds off" : "blocks: the game's sounds on", 0, 0, 0);
        break;
    case S_AT:
        pad_blk_at(i, rd(&p));
        break;
    case S_STARTN:
    case S_ENDN: {                                          /* PAD-2240: another of your modes */
        int j;
        k = rd(&p);
        untext(b->text + k, t, sizeof t - 1);
        for (j = 0; j < D.count; j++)
            if (BK.phb && file_is(BK.phb->file[j], t))
                break;
        lb_begin(i);
        if (j >= D.count) {
            lb_s(" asks for the mode ");
            lb_s(t);
            lb_s(": no such mode");
            lb_end();
            break;
        }
        if (w == S_ENDN) {
            if (R.m[j].running) {
                lb_s(" ends the mode ");
                lb_name_of(j);
                lb_end();
                stop(j, "another mode)");
                draw(now);
            }
            break;
        }
        if (R.m[j].running)
            break;
        if (b_playing() && b_can_start(j)) {
            lb_s(" starts the mode ");
            lb_name_of(j);
            lb_end();
            b_start(j, "another mode");
        } else {
            lb_s(" asks the mode ");
            lb_name_of(j);
            lb_s(" to start: it cannot start now");
            lb_end();
        }
        break;
    }
    case S_LOG:
        k = rd(&p);
        lb_begin(i);
        lb_s(" says: ");
        lb_text(b->text + k);
        lb_end();
        break;
    case S_LOGN:
        k = rd(&p);
        v = val(i, &p);
        lb_begin(i);
        lb_s(" says: ");
        lb_text(b->text + k);
        lb_s(" = ");
        lb_n(v);
        lb_end();
        break;
    case S_CTR: {
        int n = rd(&p);
        const char *tok = b->text + rd(&p);
        v = val(i, &p);
        if (n >= 1 && n <= 3) {
            with_number(t, tok, 1, v);
            set_line(b, 1 + n, t);
        }
        break;
    }
    case S_AWARD: {
        const char *tok = b->text + rd(&p), *sub;
        int has = rd(&p), ms;
        v = val(i, &p);
        sub = b->text + rd(&p);
        ms = rd(&p);
        with_number(t, tok, has, v);
        set_line(b, LINE_AWARD, t);
        lb_mode(i);
        lb_s("award \"");
        lb_s(t);
        lb_s("\" \"");
        untext(sub, t, B_LINE);
        set_line(b, LINE_AWARD_SUB, t);
        lb_s(t);
        lb_s("\" for ");
        lb_n(ms);
        lb_s(" ms");
        lb_end();
        b->award_until = now + (u32)(ms > 0 ? ms : 0);
        if (!b->award_until)
            b->award_until = 1;
        break;
    }
    case S_SHOW: {
        int s = rd(&p), fx = rd(&p), c1 = rd(&p), c2 = rd(&p), ms = rd(&p), size = rd(&p), n;
        u32 ids = (u32)(p - b->code);
        int got = 0;
        n = rd(&p);
        if (s >= 0 && s < B_SHOWS) {
            struct bshow *sh = &b->show[s];
            give(i, -1, OWN_SHOW + s, 0);
            for (k = 0; k < n; k++)
                if (take(i, rd(&p), OWN_SHOW + s, 1, 0, 0, -1))
                    got++;
            sh->on = 1;
            sh->fx = fx;
            sh->c1 = (u32)c1;
            sh->c2 = (u32)c2;
            sh->ms = (u32)(ms < 50 ? 50 : ms > 60000 ? 60000 : ms);
            sh->size = (u32)(size < 1 ? 1 : size);
            sh->ids = ids;
            sh->t0 = now;
            sh->run = R.m[i].running;
            lb_mode(i);
            lb_s("light show ");
            lb_n(s + 1);
            lb_s(", effect ");
            lb_n(fx);
            lb_s(" on ");
            lb_n(got);
            lb_s(" lamps");
            lb_end();
        } else {
            for (k = 0; k < n; k++)
                rd(&p);
        }
        break;
    }
    }
    return p;
}

static void run(int i, const u8 *p)
{
    struct bmode *b = BM(i);
    int n;
    if (b->depth > 8 || BK.run_depth > 16) {
        lb_mode(i);
        lb_s("blocks run inside each other too deep: left");
        lb_end();
        return;
    }
    b->depth++;
    BK.run_depth++;
    n = rd(&p);
    p += 2;
    while (n-- > 0 && BK.any)
        p = stmt(i, p);
    b->depth--;
    BK.run_depth--;
}

#include "padcode.c"

static void hat(int i, int kind)
{
    struct bmode *b = BM(i);
    int k;
    for (k = 0; k < b->nsc; k++)
        if (b->sc[k].hat == kind)
            run(i, b->code + b->sc[k].body);
}

static int when_ok(int when, int ran)
{
    return when == WHEN_ANY || (when == WHEN_RUNNING && ran) || (when == WHEN_IDLE && !ran);
}

/* ------------------------------------------------------------------ the runtime's moments */
static void clear_game(struct bmode *b)
{
    int k;
    for (k = 0; k < b->nvars; k++)
        b->last[k] = b->var[k] = b->start[k];
    for (k = 0; k < b->ntimers; k++)
        b->t_end[k] = 0;
    for (k = 0; k < b->ncombos; k++) {
        b->cstep[k] = 0;
        b->cat[k] = 0;
    }
    b->chain = 0;
    b->lit = 0;
    for (k = 0; k < B_SHOWS; k++)
        b->show[k].on = 0;
    for (k = 0; k < b->nlamp; k++) {
        b->held[k].owner = 0;
        b->held[k].painted = 0;
        b->held[k].fading = 0;
    }
    for (k = 0; k < b->nsw; k++)
        b->hits[k] = 0;
    for (k = 0; k < b->nsc; k++)
        b->every_next[k] = 0;
    b->left_done[0] = b->left_done[1] = 0;
    b->lines_on = 0;
    b->award_until = 0;
    b->has_prog = 0;
    b->has_title = 0;
    b->panel_on = 1;
    b->ending = 0;
    b->depth = 0;
}

/* the mode starts: what its last run left starts again, then its start scripts */
static void blk_started(int i)
{
    struct bmode *b = BK.any ? BM(i) : 0;
    u32 now = GAME_millis;
    int k;
    if (!b)
        return;
    for (k = 0; k < b->nvars; k++)
        if (!(b->kept & (1u << k)))
            b->last[k] = b->var[k] = b->start[k];       /* starting again is no change */
    for (k = 0; k < b->nsw; k++)
        b->hits[k] = 0;
    b->left_done[0] = b->left_done[1] = 0;
    for (k = 0; k < b->nsc; k++)
        if (b->sc[k].hat == H_EVERY)
            b->every_next[k] = now + (u32)b->sc[k].a;
    b->has_prog = 0;
    b->panel_on = 1;
    b->has_title = 0;                       /* a run starts with its own title */
    if (b->lit) {
        b->lit = 0;
        give(i, -1, OWN_LIT, 0);
    }
    hat(i, H_START);
    pc_start(i);
}

/* the mode ends: its end scripts, then what it took while it ran goes back */
static void blk_ended(int i, const char *why)
{
    struct bmode *b = BK.any ? BM(i) : 0;
    int k;
    if (!b)
        return;
    b->ending = 1;
    hat(i, H_END);
    pc_end(i, why);
    b->ending = 0;
    for (k = 0; k < B_SHOWS; k++)
        if (b->show[k].on && b->show[k].run)
            b->show[k].on = 0;
    give(i, -1, 0, 1);
    b->lines_on = 0;
    b->award_until = 0;
    b->has_prog = 0;
    b->panel_on = 1;
}

static void blk_any_shot(int i, int sw)
{
    if (BK.any && BM(i) && R.m[i].running)
        hat(i, H_ANYSHOT);
    pc_scored(i, sw);
}

static int in_list(const u8 **pp, int sw)
{
    int n = rd(pp), k, hit = 0;
    for (k = 0; k < n; k++)
        if (rd(pp) == sw)
            hit = 1;
    return hit;
}

/* a switch made while a ball is in play; ran: bit i, mode i ran before the switch */
static void blk_switch(int sw, u32 ran, u32 now)
{
    int i, k;
    if (!BK.any)
        return;
    for (i = 0; i < D.count; i++) {
        struct bmode *b = BM(i);
        int was = (ran >> i) & 1, j = -1;
        if (!b)
            continue;
        for (k = 0; k < b->nsw; k++)
            if (b->sw_id[k] == sw) {
                j = k;
                break;
            }
        if (was && j >= 0 && !pc_is(i))             /* its code's: pc_shot counted it */
            b->hits[j]++;
        for (k = 0; k < b->nsc; k++) {
            struct bscript *s = &b->sc[k];
            if (s->hat == H_SHOT && s->a == j && j >= 0 && when_ok(s->when, was)) {
                run(i, b->code + s->body);
            } else if (s->hat == H_SWITCH && when_ok(s->when, was)) {
                run(i, b->code + s->body);
            } else if (s->hat == H_COMBO && when_ok(s->when, was) && j >= 0) {
                const u8 *q = b->code + s->steps;
                int nsteps = rd(&q), p = b->cstep[s->a], m, hit_p = 0, hit_0 = 0;
                if (nsteps <= 0)
                    continue;
                for (m = 0; m < nsteps; m++) {
                    int h = in_list(&q, j);
                    if (m == p)
                        hit_p = h;
                    if (m == 0)
                        hit_0 = h;
                }
                if (p < nsteps && hit_p)
                    p++;
                else if (hit_0)
                    p = 1;
                else
                    continue;
                b->cat[s->a] = now;
                if (p >= nsteps) {
                    b->cstep[s->a] = 0;
                    b->chain++;
                    lb_mode(i);
                    lb_s("combo ");
                    lb_n(s->a + 1);
                    lb_s(" made (chain ");
                    lb_n(b->chain);
                    lb_s(")");
                    lb_end();
                    run(i, b->code + s->body);
                } else {
                    b->cstep[s->a] = (u8)p;
                }
            }
        }
        if (b->lit && !R.m[i].running && j >= 0 && j == b->lit_sw && b_playing() && b_can_start(i)) {
            lb_mode(i);
            lb_s("its lit switch ");
            lb_name(b->sw_name, b->nsw, j);
            lb_s(": start");
            lb_end();
            b_start(i, "its lit switch");
        }
    }
}

static void blk_ball_end(void)
{
    int i, k;
    if (!BK.any || BK.ball_done)
        return;
    BK.ball_done = 1;
    sv_over("the ball ended", 1);
    for (i = 0; i < D.count; i++) {
        struct bmode *b = BM(i);
        if (!b)
            continue;
        for (k = 0; k < b->ncombos; k++)
            b->cstep[k] = 0;
        b->chain = 0;
        hat(i, H_BALLEND);
        pc_ball(i, "end");
    }
}

/* PAD-2743: the game gave a drained ball back */
static void blk_saved(void)
{
    int i, k;
    if (!BK.any)
        return;
    if (BK.sv.on) {
        BK.sv.n++;
        lb_begin(-1);
        lb_s("ball save of ");
        lb_name_of(BK.sv.i);
        lb_s(": ball ");
        lb_n(BK.sv.n);
        lb_s(" saved");
        lb_end();
        if (BK.sv.most && BK.sv.n >= BK.sv.most)
            sv_over("its limit is reached", 0);
        else
            sv_ask(GAME_millis);
    }
    for (i = 0; i < D.count; i++) {
        struct bmode *b = BM(i);
        int ran = R.m[i].running;
        for (k = 0; b && k < b->nsc; k++)
            if (b->sc[k].hat == H_SAVED && when_ok(b->sc[k].when, ran))
                run(i, b->code + b->sc[k].body);
    }
}

static void blk_ball_start(void)
{
    int i;
    BK.ball_done = 0;
    BK.last_balls = -1;
    for (i = 0; i < D.count; i++)
        pc_ball(i, "start");
}

static void blk_game_start(void)
{
    int i;
    if (!BK.any)
        return;
    BK.ball_done = 0;
    for (i = 0; i < D.count; i++)
        if (BM(i)) {
            clear_game(BM(i));
            pc_ball(i, "game");
        }
}

static int b_bit(u32 *bits, int k)
{
    return bits[k >> 5] & (1u << (k & 31));
}

/* every 20 ms: drains, timers, combos' time, every and seconds-left scripts, the award's time, the lamps */
/* When a variable changes: every change since the last look, then the scripts (PAD-2369) */
static void blk_changes(int i, int in_game)
{
    struct bmode *b = BM(i);
    u32 hit[2] = {0, 0}, moved = 0;
    int k, ran = R.m[i].running;
    for (k = 0; k < b->nvars; k++)
        if (b->last[k] != b->var[k]) {
            b->last[k] = b->var[k];
            moved |= 1u << k;
        }
    if (!moved || !in_game)
        return;
    for (k = 0; k < b->nsc; k++) {
        struct bscript *s = &b->sc[k];
        if (s->hat == H_VCHG && s->a >= 0 && s->a < b->nvars && (moved & (1u << s->a)) &&
            (!s->test || b->last[s->a] == s->b) && when_ok(s->when, ran))
            hit[k >> 5] |= 1u << (k & 31);
    }
    for (k = 0; k < b->nsc; k++)
        if (hit[k >> 5] & (1u << (k & 31)))
            run(i, b->code + b->sc[k].body);
}

static void blk_tick(u32 now)
{
    int i, k, in_game, balls;
    if (!BK.any)
        return;
    if (now - BK.checked_at >= 1000) {
        u32 *g = (u32 *)(BLK_END - BLK_GUARD);
        BK.checked_at = now;
        for (k = 0; k < BLK_GUARD / 4; k++)
            if (g[k] != 0x5AA5C33Cu)
                break;
        if (k < BLK_GUARD / 4 || (u32)__builtin_frame_address(0) < BLK_END + 512) {
            BK.any = 0;
            log3(-1, "blocks: FAIL - the game's memory reached the blocks': blocks off", 0, 0, 0);
            return;
        }
    }
    if (now - BK.painted_at < 20)
        return;
    BK.painted_at = now;
    in_game = b_playing();
    balls = b_balls();
    if ((in_game || BK.was_in_game) && balls >= 0 && balls < BK.last_balls)
        for (i = 0; i < D.count; i++)
            if (BM(i)) {
                hat(i, H_DRAIN);
                pc_ball(i, "drain");
            }
    sv_tick();
    BK.last_balls = balls;
    BK.was_in_game = (u8)in_game;
    pc_tick(now, in_game);
    for (i = 0; i < D.count && BK.any; i++) {
        struct bmode *b = BM(i);
        if (!b)
            continue;
        for (k = 0; k < b->ntimers; k++)
            if (b->t_end[k] && now >= b->t_end[k]) {
                int s;
                b->t_end[k] = 0;
                lb_mode(i);
                lb_s("timer ");
                lb_n(k + 1);
                lb_s(" ran out");
                lb_end();
                for (s = 0; s < b->nsc; s++)
                    if (b->sc[s].hat == H_TIMER && b->sc[s].a == k)
                        run(i, b->code + b->sc[s].body);
            }
        for (k = 0; k < b->nsc; k++) {
            struct bscript *s = &b->sc[k];
            if (s->hat == H_COMBO && b->cstep[s->a] && (u32)(now - b->cat[s->a]) > (u32)s->b) {
                b->cstep[s->a] = 0;
                b->chain = 0;
            }
        }
        if (R.m[i].running)
            for (k = 0; k < b->nsc; k++) {
                struct bscript *s = &b->sc[k];
                if (!R.m[i].running)
                    break;
                if (s->hat == H_EVERY && s->a > 0 && now >= b->every_next[k]) {
                    u32 nxt = b->every_next[k] + (u32)s->a;
                    b->every_next[k] = nxt >= now ? nxt : now + (u32)s->a;
                    run(i, b->code + s->body);
                } else if (s->hat == H_LEFT && R.m[i].ends_at && !b_bit(b->left_done, k) &&
                           (int)b_left_ms(i, now) <= s->a * 1000) {
                    b->left_done[k >> 5] |= 1u << (k & 31);
                    run(i, b->code + s->body);
                }
            }
        blk_changes(i, in_game);
        if (b->award_until && now >= b->award_until) {
            b->award_until = 0;
            b->lines_on &= (u8)~((1 << LINE_AWARD) | (1 << LINE_AWARD_SUB));
        }
        if (b->lit && !R.m[i].running && in_game && (b->lit_lamp < 0 || b->lit_lamp >= b->nlamp ||
                                                     !b->held[b->lit_lamp].owner))
            take(i, b->lit_lamp, OWN_LIT, 1, b->lit_rgb, b->lit_blink, 0);
        paint_shows(i, now);
        for (k = 0; k < b->nlamp; k++)
            if (b->held[k].owner)
                paint_one(b, k, now);
    }
}

/* ------------------------------------------------------------------ the panel */
static int blk_panel_on(int i)
{
    return !BK.any || !BM(i) || BM(i)->panel_on;
}

static int blk_prog(int i, int *v)
{
    if (!BK.any || !BM(i) || !BM(i)->has_prog)
        return 0;
    *v = BM(i)->prog;
    return 1;
}

static void blk_title(int i, const char **s, int *n)
{
    if (BK.any && BM(i) && BM(i)->has_title) {
        *s = BM(i)->title;
        *n = len_of(BM(i)->title, B_LINE);
    }
}

/* a line as the DMD's text shows it: capitals, '?' for what it has no letter for */
static int screen_line(char *out, const char *s)
{
    int n;
    for (n = 0; n < TEXT_MAX && s[n]; n++) {
        char c = s[n];
        if (c >= 'a' && c <= 'z')
            c = (char)(c - 32);
        out[n] = c >= 32 && c <= 95 ? c : '?';
    }
    out[n] = 0;
    return n;
}

#ifndef TEXT_ABI_AMH
/* the blocks' own lines to show with the mode (at most 3), in order: the award, its second line, the
   gauge, the words, the line under the title, the counters */
static int blk_extras(int i, const char **s)
{
    static const u8 order[8] = {LINE_AWARD, LINE_AWARD_SUB, LINE_GAUGE, LINE_WORDS, LINE_HUD, 2, 3, 4};
    struct bmode *b;
    int k, n = 0;
    if (!BK.any || !BM(i))
        return 0;
    b = BM(i);
    for (k = 0; k < 8 && n < 3; k++)
        if (b->lines_on & (1 << order[k]))
            s[n++] = b->lines[order[k]];
    return n;
}
#else
/* AMH's two lines: the award while it shows, else the title and total, then the blocks' lines two at a
   time, each for 2 s */
static int blk_page(int i, u32 now, const char **a, const char **b2)
{
    static const u8 order[6] = {LINE_GAUGE, LINE_WORDS, LINE_HUD, 2, 3, 4};
    struct bmode *b;
    const char *got[6];
    int k, n = 0, pages, page;
    if (!BK.any || !BM(i))
        return 0;
    b = BM(i);
    if (b->lines_on & (1 << LINE_AWARD)) {
        *a = b->lines[LINE_AWARD];
        *b2 = (b->lines_on & (1 << LINE_AWARD_SUB)) ? b->lines[LINE_AWARD_SUB] : "";
        return 1;
    }
    for (k = 0; k < 6; k++)
        if (b->lines_on & (1 << order[k]))
            got[n++] = b->lines[order[k]];
    if (!n)
        return 0;
    pages = 1 + (n + 1) / 2;
    page = (int)((now / 2000) % (u32)pages);
    if (!page)
        return 0;
    *a = got[2 * page - 2];
    *b2 = 2 * page - 1 < n ? got[2 * page - 1] : "";
    return 1;
}
#endif

static void blk_unextra(void)
{
#ifndef TEXT_ABI_AMH
    blk_extra_lines(0);
#endif
}

#ifndef TEXT_ABI_AMH
/* the blocks' lines drawn now (mask: the screen lines): those drawn before and not now cleared */
static void blk_extra_lines(u8 mask)
{
    int k;
    if (BK.magic != BLK_MAGIC)
        return;
    for (k = 0; k < 8; k++)
        if ((BK.xmask & (1 << k)) && !(mask & (1 << k)))
            text_line_clear(k);
    BK.xmask = mask;
}
#endif

/* ------------------------------------------------------------------ loading */
static void blk_load(void)
{
    u32 at = blk_section(), k;                      /* past PAD_DATA (and PAD-2130's levels) */
    const struct phb *x;
    int i;
    x = (const struct phb *)at;
    for (k = 0; k < sizeof(struct bglob); k++)
        ((u8 *)BLK_RAM)[k] = 0;
    BK.top = BLK_RAM + sizeof(struct bglob);
    BK.last_balls = -1;
    if (D.magic != DATA_MAGIC || D.off || x->magic != PHB_MAGIC)
        return;
    BK.phb = x;
    for (i = 0; i < D.count; i++) {
        struct bmode *b;
        if (!x->off[i])
            continue;
        BK.err = 0;
        BK.msg[0] = 0;
        b = parse((const char *)x + x->off[i]);
        BK.lo = BK.lb;
        lb_s("[pad] ");
        for (k = 0; k < 24 && x->file[i][k]; k++)
            lb_c(x->file[i][k]);
        if (!b) {
            lb_s(": FAIL - its blocks ");
            for (k = 0; k + 5 < 24 && x->file[i][k] && !is(&x->file[i][k], 5, ".mode"); k++)
                lb_c(x->file[i][k]);
            lb_s(".blk cannot be read: ");
            lb_s(BK.msg);
            lb_end();
            continue;
        }
        BK.bm[i] = b;
        BK.any = 1;
        lb_s(": blocks, ");
        lb_n(b->nsc);
        lb_s(" script(s), ");
        lb_n(b->nvars);
        lb_s(" variable(s), ");
        lb_n(b->ntimers);
        lb_s(" timer(s), ");
        lb_n(b->nfiles);
        lb_s(" file(s)");
        lb_end();
    }
    pc_load();                                      /* PAD-2495: the modes' own code */
    BK.err = 0;
    for (k = BLK_END - BLK_GUARD; k < BLK_END; k += 4)
        *(u32 *)k = 0x5AA5C33Cu;
    BK.magic = BLK_MAGIC;
}
