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

static void pm_start(int i, const char *why);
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
    "cmp", "and", "or", "not", "run", "can", "lit", "stock", "pl", "f", "place", "pass", NULL};
enum {
    PBW_START, PBW_END, PBW_SHOT, PBW_ANYSHOT, PBW_SWITCH, PBW_EVERY, PBW_LEFT, PBW_PLAYED, PBW_BALLEND, PBW_DRAIN,
    PBW_TIMER, PBW_COMBO,
    PBW_STARTM, PBW_ENDM, PBW_ADDT, PBW_SETT, PBW_SETL, PBW_MB, PBW_SAVE, PBW_SCORE, PBW_SET, PBW_CHG, PBW_IF,
    PBW_GSND, PBW_LAMP, PBW_LAMPOFF, PBW_TITLE, PBW_COIL, PBW_LOG, PBW_LIGHT, PBW_UNLIGHT, PBW_ALLOFF, PBW_FADE,
    PBW_SHOW, PBW_SHOWOFF, PBW_SETHITS, PBW_TSTART, PBW_TSTOP, PBW_WORDS, PBW_HUD, PBW_CTR, PBW_AWARD, PBW_PANEL,
    PBW_SND, PBW_MUSIC, PBW_CLIP,
    PBW_N, PBW_V, PBW_H, PBW_SC, PBW_TOT, PBW_SL, PBW_B, PBW_P, PBW_TL, PBW_CC, PBW_CS, PBW_O,
    PBW_CMP, PBW_AND, PBW_OR, PBW_NOT, PBW_RUN, PBW_CAN, PBW_LIT, PBW_STOCK, PBW_PL, PBW_F,
    PBW_PLACE, PBW_PASS,                                          /* PAD-2038: last, so the others keep their numbers */
    PBW_COUNT};

enum { PB_OWN_LAMP, PB_OWN_LIT, PB_OWN_SHOW };                    /* a held lamp's: a lamp block, the lit mode, show s */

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
    int hat, a0, a1, body, end;                                   /* the When word, its numbers, where the body is */
} pb_script_t;

typedef struct {
    int ms, when, nsteps, nalts[PB_STEPS], alts[PB_STEPS][PB_ALTS];
} pb_combo_t;

typedef struct pb_prog {
    long long code[PB_CODE];
    int ncode;
    char str[PB_STRS];
    int nstr;
    pb_script_t s[PB_SCRIPTS];
    int ns;
    pb_combo_t cb[PB_COMBOS];
    int ncb;
    int nvars, kept[PB_VARS], ntimers, nfiles, stock[PM_GM], nstock;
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
} pb_t;

static struct {
    int live, up, depth, last_live, ball_done, clip_of;
    int pass;                                                     /* PAD-2038: a place script let the game's mode run */
    unsigned char played[4][PM_GM];
} PB = {.clip_of = -1};

/* ------------------------------------------------------------------------------------------ load */
/* the player up, 0 before the game's places are known: a script's dry walk runs while the cfg is read */
static int pb_up(void)
{
    return PM.player_up ? *PM.player_up : 0;
}

static int pb_gm_ref(const char *t)
{
    if (t[1] != ':') return -1;
    return pm_gm_add(t[0], strtoul(t + 2, NULL, 16));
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

/* a mode's line of the cfg: 1 if it was one of the blocks' */
static int pb_cfg(pm_mode_t *m, const char *k, const char *v)
{
    if (strcmp(k, "bvars") && strcmp(k, "btimers") && strcmp(k, "bfile") && strcmp(k, "bstock") && strcmp(k, "bs")) return 0;
    if (role != 1) return 1;                                     /* vidprog draws what pinprog shares: no program */
    if (!m->b) {
        m->b = calloc(1, sizeof(pb_t));
        if (!m->b) return 1;
        m->b->hold_coil = -1;
    }
    pb_t *b = m->b;
    if (!strcmp(k, "bvars")) {
        int w[PB_VARS];
        b->nvars = pm_list(v, w, PB_VARS);
        for (int i = 0; i < b->nvars; i++) b->kept[i] = w[i];
    } else if (!strcmp(k, "btimers")) {
        b->ntimers = atoi(v) < 0 ? 0 : atoi(v) > PB_TIMERS ? PB_TIMERS : atoi(v);
    } else if (!strcmp(k, "bfile")) {
        if (b->nfiles < PB_FILES) pm_file(b->file[b->nfiles++], v);
        PM.files = 1;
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
            }
            b->code[b->ncode++] = tok;
        }
        pb_script_t *s = &b->s[b->ns];
        pb_x x = {(int)(m - PM.m), b, start, b->ncode, bad};
        s->hat = (int)pb_tok(&x);
        s->a0 = s->a1 = 0;
        switch (s->hat) {
        case PBW_SHOT: case PBW_PLAYED: s->a0 = (int)pb_tok(&x); s->a1 = (int)pb_tok(&x); break;
        case PBW_SWITCH: case PBW_EVERY: case PBW_LEFT: case PBW_TIMER: s->a0 = (int)pb_tok(&x); break;
        case PBW_PLACE:                                           /* PAD-2038: place t:<hex> */
            s->a0 = (int)pb_tok(&x);
            if (s->a0 >= 0 && s->a0 < PM.ngm) PM.gm[s->a0].claimed = 1; else x.bad = 1;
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
        case PBW_START: case PBW_END: case PBW_ANYSHOT: case PBW_BALLEND: case PBW_DRAIN: break;
        default: x.bad = 1;
        }
        s->body = x.pc;
        s->end = b->ncode;
        pb_body(&x, 0);                                           /* walked once, doing nothing: it reads to its end */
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
    say("modes: %s: blocks, %d script%s, %d variable%s, %d timer%s, %d file%s of its own", m->title, b->ns,
        b->ns == 1 ? "" : "s", b->nvars, b->nvars == 1 ? "" : "s", b->ntimers, b->ntimers == 1 ? "" : "s",
        b->nfiles, b->nfiles == 1 ? "" : "s");
}

/* ------------------------------------------------------------------------------------------ lamps */
static void pb_paint(int l, uint32_t mode, uint32_t rgb)
{
    if (PM.lamp_colors) PM.lamp_colors[l] = rgb;
    if (PM.lamp_modes[l] != mode) PM.lamp_set((unsigned)l, (unsigned)mode);
    if (PM.leff_modes && PM.leff_colors) { PM.leff_modes[l] = mode; PM.leff_colors[l] = rgb; }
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
    h->s_rgb = PM.lamp_colors ? PM.lamp_colors[l] : 0;
    if (PM.leff_modes && PM.leff_colors) { h->s_leff = PM.leff_modes[l]; h->s_leff_rgb = PM.leff_colors[l]; }
    h->mode = h->s_mode; h->rgb = h->s_rgb;
    return h;
}

static void pb_give_at(pb_t *b, int k)
{
    pb_held_t *h = &b->held[k];
    if (PM.lamp_colors) PM.lamp_colors[h->l] = h->s_rgb;
    PM.lamp_set((unsigned)h->l, (unsigned)h->s_mode);
    if (PM.leff_modes && PM.leff_colors) { PM.leff_modes[h->l] = h->s_leff; PM.leff_colors[h->l] = h->s_leff_rgb; }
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
static long long pb_val(pb_x *x)
{
    pm_mode_t *m = &PM.m[x->i];
    pb_t *b = x->b;
    long long w = pb_tok(x), k;
    switch (w) {
    case PBW_N: return pb_tok(x);
    case PBW_V: k = pb_tok(x); return k >= 0 && k < b->nvars ? b->var[k] : 0;
    case PBW_H: k = pb_tok(x); return k >= 0 && k < 256 ? b->hits[k] : 0;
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
        return op == 0 ? a + c : op == 1 ? a - c : op == 2 ? a * c : op == 3 ? (c ? a / c : 0) : 0;
    }
    }
    x->bad = 1;
    return 0;
}

static int pb_gm_on(int g)
{
    return g >= 0 && g < PM.ngm && PM.gm[g].was;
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
    case PBW_STOCK: for (int k = 0; k < b->nstock; k++) if (pb_gm_on(b->stock[k])) return 1; return 0;
    case PBW_PL: { long long g = pb_tok(x); int up = pb_up();
                   return g >= 0 && g < PM_GM && up >= 1 && up <= 4 && PB.played[up - 1][g]; }
    case PBW_F: return 0;
    }
    x->bad = 1;
    return 0;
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
    case PBW_STARTM: {
        int up = pb_up();
        if (ex && !m->on && !b->ending && PB.live && up >= 1 && up <= 4 && pm_eligible(i) && pm_may(m, up))
            pm_start(i, "its blocks");
        return;
    }
    case PBW_ENDM: if (ex && m->on) pm_end(i, 1, "its blocks"); return;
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
    case PBW_SCORE: {
        long long v = pb_val(x);
        if (!ex || v <= 0) return;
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
    case PBW_GSND: { long long s = pb_tok(x); if (ex && s >= 0) { PM.sound((unsigned)s); say("modes: %s: sound %lld", m->title, s); } return; }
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
        if (m->music[0]) pm_music_play(i);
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

static void pb_hat(int i, int hat)
{
    pb_t *b = PM.m[i].b;
    if (!b) return;
    for (int s = 0; s < b->ns; s++) if (b->s[s].hat == hat) pb_run(i, s);
}

/* ------------------------------------------------------------------------------------------ the game's moments */
/* pm_start, before its start scripts: what was the mode's last run starts again */
static void pb_reset_run(int i)
{
    pm_mode_t *m = &PM.m[i];
    pb_t *b = m->b;
    if (!b) return;
    double now = now_s();
    for (int k = 0; k < b->nvars; k++) if (!b->kept[k]) b->var[k] = 0;
    memset(b->hits, 0, sizeof b->hits);
    memset(b->left_done, 0, sizeof b->left_done);
    for (int s = 0; s < b->ns; s++) b->every_next[s] = b->s[s].hat == PBW_EVERY ? now + b->s[s].a0 / 1000.0 : 0;
    snprintf(m->title, sizeof m->title, "%s", b->title0);
    snprintf(m->music, sizeof m->music, "%s", b->music0);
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
    pb_hat(i, PBW_END);
    b->ending = 0;
    for (int s = 0; s < PB_SHOWS; s++) if (b->show[s].on && b->show[s].run) { b->show[s].on = 0; pb_give(b, PB_OWN_SHOW + s, 0, -1); }
    pb_give(b, -1, 1, -1);
    if (b->hold_coil >= 0 && now_s() < b->hold_end && PM.sol_stop) { PM.sol_stop((unsigned)b->hold_coil); say("modes: coil %d let go", b->hold_coil); }
    b->hold_coil = -1;
    if (PM.sh) {
        for (int k = 0; k < 8; k++) if (PM.sh->line[k].mode == i + 1) pb_line(k, i, "", 0);
        if (PB.clip_of == i) pb_clip(i, -1, 0);
    }
    b->award_until = 0;
    snprintf(m->music, sizeof m->music, "%s", b->music0);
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

/* pm_switch: a switch made while the ball is in play (ran: who ran before it) */
static void pb_switch(int sw, int up, const int *ran)
{
    (void)up;
    for (int i = 0; i < PM.n; i++) {
        pm_mode_t *m = &PM.m[i];
        pb_t *b = m->b;
        if (!b) continue;
        if (ran[i] && sw >= 0 && sw < 256) b->hits[sw]++;
        double now = now_s();
        for (int s = 0; s < b->ns; s++) {
            pb_script_t *h = &b->s[s];
            if (h->hat == PBW_SHOT && h->a0 == sw && pb_when(h->a1, ran[i])) pb_run(i, s);
            else if (h->hat == PBW_SWITCH && pb_when(h->a0, ran[i])) pb_run(i, s);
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
            pm_start(i, "its lit switch");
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
    }
}

/* a new game, or the game over: nothing carried over */
static void pb_clear_game(void)
{
    memset(PB.played, 0, sizeof PB.played);
    for (int i = 0; i < PM.n; i++) {
        pb_t *b = PM.m[i].b;
        if (!b) continue;
        memset(b->var, 0, sizeof b->var);
        memset(b->t_end, 0, sizeof b->t_end);
        memset(b->cstep, 0, sizeof b->cstep);
        b->chain = 0;
        b->lit = 0;
        for (int s = 0; s < PB_SHOWS; s++) b->show[s].on = 0;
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
    if (!any) return;
    PB.live = live;
    PB.up = up;
    if (new_game) { pb_clear_game(); PB.ball_done = 0; }
    double now = now_s();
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
    if (new_ball) PB.ball_done = 0;
    int lb = PM.live_balls ? *PM.live_balls : 0;
    if (g && PM.live_balls && lb < PB.last_live)
        for (int i = 0; i < PM.n; i++) if (PM.m[i].b) pb_hat(i, PBW_DRAIN);
    PB.last_live = lb;
    if (!g && PM.last_in_game) pb_clear_game();
    for (int i = 0; i < PM.n; i++) {
        pm_mode_t *m = &PM.m[i];
        pb_t *b = m->b;
        if (!b) continue;
        for (int k = 0; k < b->ntimers; k++)
            if (b->t_end[k] && now >= b->t_end[k]) {
                b->t_end[k] = 0;
                say("modes: %s: timer %d ran out", m->title, k + 1);
                for (int s = 0; s < b->ns; s++) if (b->s[s].hat == PBW_TIMER && b->s[s].a0 == k) pb_run(i, s);
            }
        for (int c = 0; c < b->ncb; c++)
            if (b->cstep[c] && (now - b->cat[c]) * 1000.0 > b->cb[c].ms) { b->cstep[c] = 0; b->chain = 0; }
        if (m->on) {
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
            if (h->f1 > 0) {
                h->rgb = pb_mix(h->f_from, h->f_to, h->f1 > h->f0 ? (now - h->f0) / (h->f1 - h->f0) : 1);
                if (now >= h->f1) { h->f1 = 0; h->rgb = h->f_to; }
            }
            pb_paint(h->l, h->mode, h->rgb);
        }
    }
}
