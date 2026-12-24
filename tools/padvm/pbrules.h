/* PAD-2366: the newer mode rules (Spike 2's, PAD-1508) on a Pinball Brothers game: what each means, away from the game.
 * Included by pbmodes.h, which asks these and does the scoring, sounds and lamps; tests/pb_rules_harness.c runs them
 * alone.  Needs elf.h, string.h, stdio.h, stdlib.h and ints() (a list of whole numbers) before it.
 *
 * The rules' words are tools/jjp_emu/MODES.md "Spike 2's rules"; the runtime they follow is the P-ROC one
 * (tools/spooky_emu/modes/proc/padmodes_proc.py).  Everything a player builds up (starts, start_also hits, the
 * cooldown) is kept per side: the player's, or the team's in co-op and team games.
 *
 * padmodes.cfg lines, as mkpbmodes.py writes them:
 *   shot_points <points> <switch>...   | ladder rising     | end_shots <switch>...
 *   start_max <n> | cooldown <s>       | also <hits> <switch>...
 *   needs <mode number> ball|game      | shot_every <n>
 *   sound_at <s> <sound id>            | sound_at_file <s> <file>
 *   lamp_pattern solid|blink|pulse|chase <rate a second>
 */
#define PMR_SW 16
#define PMR_SHOTS 8
#define PMR_ALSO 3
#define PMR_AT 8
#define PMR_PATH 160
enum { PMR_NONE, PMR_SOLID, PMR_BLINK, PMR_PULSE, PMR_CHASE };

typedef struct {
    struct { int sw[PMR_SW], n; long pts; } sp[PMR_SHOTS];
    int nsp, rising;
    int ends[PMR_SW], nends;
    int max, cooldown;
    struct { int sw[PMR_SW], n, hits; } also[PMR_ALSO];
    int nalso;
    int has_needs, needs, needs_ball;
    struct { int secs, snd, done; char file[PMR_PATH]; void *chunk; } at[PMR_AT];
    int nat, every;
    int pat, rate;
    /* the state, per side (0-3) */
    int runs[4], got[PMR_ALSO][4];
    double ended[4];                                              /* 0: has not ended this game */
} pmr_t;

static int pmr_in(const int *l, int n, int sw)
{
    for (int i = 0; i < n; i++) if (l[i] == sw) return 1;
    return 0;
}

/* one line of the cfg: 1 when it was one of these */
static int pmr_cfg(pmr_t *r, const char *k, const char *v)
{
    int w[PMR_SW + 1], n, off = 0;
    if (!strcmp(k, "shot_points")) {
        long pts = 0;
        if (r->nsp < PMR_SHOTS && sscanf(v, "%ld%n", &pts, &off) == 1 && (n = ints(v + off, w, PMR_SW)) > 0) {
            r->sp[r->nsp].pts = pts; r->sp[r->nsp].n = n;
            memcpy(r->sp[r->nsp++].sw, w, sizeof(int) * (size_t)n);
        }
    } else if (!strcmp(k, "ladder")) r->rising = !strcmp(v, "rising");
    else if (!strcmp(k, "end_shots")) r->nends = ints(v, r->ends, PMR_SW);
    else if (!strcmp(k, "start_max")) r->max = atoi(v);
    else if (!strcmp(k, "cooldown")) r->cooldown = atoi(v);
    else if (!strcmp(k, "also")) {
        if (r->nalso < PMR_ALSO && (n = ints(v, w, PMR_SW + 1)) >= 2) {
            r->also[r->nalso].hits = w[0] > 0 ? w[0] : 1; r->also[r->nalso].n = n - 1;
            memcpy(r->also[r->nalso++].sw, w + 1, sizeof(int) * (size_t)(n - 1));
        }
    } else if (!strcmp(k, "needs")) {
        char s[8] = "";
        if (sscanf(v, "%d %7s", &r->needs, s) >= 1) { r->has_needs = 1; r->needs_ball = !strcmp(s, "ball"); }
    } else if (!strcmp(k, "sound_at") || !strcmp(k, "sound_at_file")) {
        int secs = 0;
        if (r->nat < PMR_AT && sscanf(v, "%d %n", &secs, &off) >= 1 && secs > 0 && off && v[off]) {
            r->at[r->nat].secs = secs; r->at[r->nat].snd = -1;
            if (k[8]) snprintf(r->at[r->nat].file, PMR_PATH, "%s", v + off);
            else r->at[r->nat].snd = atoi(v + off);
            r->nat++;
        }
    } else if (!strcmp(k, "shot_every")) r->every = atoi(v);
    else if (!strcmp(k, "lamp_pattern")) {
        char p[8] = "";
        int rate = 0;
        sscanf(v, "%7s %d", p, &rate);
        r->pat = !strcmp(p, "solid") ? PMR_SOLID : !strcmp(p, "blink") ? PMR_BLINK : !strcmp(p, "pulse") ? PMR_PULSE
            : !strcmp(p, "chase") ? PMR_CHASE : PMR_NONE;
        r->rate = rate > 0 ? rate : 4;
    } else return 0;
    return 1;
}

static void pmr_new_game(pmr_t *r)
{
    memset(r->runs, 0, sizeof r->runs); memset(r->got, 0, sizeof r->got); memset(r->ended, 0, sizeof r->ended);
}

/* the start_also hits of side s start again (the mode started, or a new ball with start_count_reset = ball) */
static void pmr_clear_also(pmr_t *r, int s)
{
    for (int i = 0; i < r->nalso; i++) r->got[i][s] = 0;
}

static void pmr_started(pmr_t *r, int s)
{
    r->runs[s]++;
    pmr_clear_also(r, s);
    for (int i = 0; i < r->nat; i++) r->at[i].done = 0;
}

/* why the mode may not start now for side s, NULL when it may.  ran: the mode start_needs names has run (this ball or
 * this game, as asked), -1 when there is no such mode */
static const char *pmr_blocked(const pmr_t *r, int s, double now, int ran, char *buf, size_t cap)
{
    if (r->max > 0 && r->runs[s] >= r->max) {
        snprintf(buf, cap, "started %d time%s this game, its start_max", r->runs[s], r->runs[s] == 1 ? "" : "s");
        return buf;
    }
    if (r->cooldown > 0 && r->ended[s] > 0 && now - r->ended[s] < r->cooldown) {
        snprintf(buf, cap, "cooling down, %d s left", (int)(r->cooldown - (now - r->ended[s]) + 0.999));
        return buf;
    }
    if (r->has_needs && ran <= 0) {
        snprintf(buf, cap, ran < 0 ? "start_needs names no mode of ours" : "its start_needs mode has not run this %s",
                 r->needs_ball ? "ball" : "game");
        return buf;
    }
    return NULL;
}

/* a switch, while the mode does not run: counted on the start_also lines that hold it -> 1 when one took it */
static int pmr_also_hit(pmr_t *r, int s, int sw)
{
    int hit = 0;
    for (int i = 0; i < r->nalso; i++)
        if (r->got[i][s] < r->also[i].hits && pmr_in(r->also[i].sw, r->also[i].n, sw)) { r->got[i][s]++; hit = 1; }
    return hit;
}

/* would a line still take this switch */
static int pmr_also_wants(const pmr_t *r, int s, int sw)
{
    for (int i = 0; i < r->nalso; i++)
        if (r->got[i][s] < r->also[i].hits && pmr_in(r->also[i].sw, r->also[i].n, sw)) return 1;
    return 0;
}

static int pmr_waiting(const pmr_t *r, int s)
{
    int n = 0;
    for (int i = 0; i < r->nalso; i++) n += r->got[i][s] < r->also[i].hits;
    return n;
}

/* what a hit pays: the first shot_points line with the switch, else points when it is one of the shots; made: the
 * mode's hits so far, this one with them (a rising ladder pays 1x, 2x, 3x ...).  -> 0 when the switch does not score */
static int pmr_value(const pmr_t *r, int sw, int is_shot, long points, int made, long *pts)
{
    int got = 0;
    for (int i = 0; i < r->nsp && !got; i++)
        if (pmr_in(r->sp[i].sw, r->sp[i].n, sw)) { *pts = r->sp[i].pts; got = 1; }
    if (!got) {
        if (!is_shot) return 0;
        *pts = points;
    }
    if (r->rising) *pts *= made;
    return 1;
}

static int pmr_shot_sound(const pmr_t *r, int made)
{
    return r->every <= 1 || made % r->every == 0;
}

/* the next sound_at mark the time left has reached (once a run), -1 none; a mark at or over the mode's whole time never
 * plays */
static int pmr_sound_due(pmr_t *r, int seconds, double left)
{
    for (int i = 0; i < r->nat; i++)
        if (!r->at[i].done && r->at[i].secs < seconds && left <= r->at[i].secs) { r->at[i].done = 1; return i; }
    return -1;
}

/* lamp k of n, t seconds into the run: the game's lamp mode (0 off, 1 on) and, for a pulse, its colour (0-15 a
 * channel).  -> 0 when the pattern is one the game's own lamp mode does (solid, blink, none) */
static int pmr_lamp(const pmr_t *r, int k, int n, double t, uint32_t base, int *mode, uint32_t *rgb)
{
    *rgb = base;
    if (t < 0) t = 0;
    if (r->pat == PMR_CHASE) {                                    /* one lamp at a time, in the line's order */
        *mode = n < 2 || (long)(t * r->rate + 1e-6) % n == k;
        return 1;
    }
    if (r->pat != PMR_PULSE) return 0;
    double x = t * r->rate, f = (x - (long)x) * 2;                /* up in the first half, down in the second */
    if (f > 1) f = 2 - f;
    *mode = 1;
    *rgb = 0;
    for (int sh = 0; sh <= 16; sh += 8) *rgb |= (uint32_t)(((base >> sh) & 0xff) * f + 0.5) << sh;
    return 1;
}

/* ---- the game's further events (start_on last_ball, ball_saved, extra_ball, multiball_end) */
enum { PMR_EV_LAST = 8, PMR_EV_SAVED = 16, PMR_EV_EXTRA = 32, PMR_EV_MBEND = 64 };
typedef struct {
    int extra, multi;                                             /* extra balls as last seen; a multiball is on */
    double multi_at;
    unsigned saved;
} pmr_ev_t;

/* one look at the game -> the events that happened.  balls: balls per game; in_play, extra: -1 when this game has no
 * place for them; saved: how many balls the game has said it saved */
static int pmr_events(pmr_ev_t *e, int live, int new_ball, int ball, int balls, int in_play, int extra, unsigned saved,
                      double now)
{
    int ev = 0;
    if (new_ball || !live) { e->multi = 0; e->multi_at = 0; }
    if (live && new_ball && balls > 0 && ball >= balls) ev |= PMR_EV_LAST;
    if (live && !new_ball && extra > e->extra && e->extra >= 0) ev |= PMR_EV_EXTRA;
    e->extra = extra;
    if (live && saved != e->saved) ev |= PMR_EV_SAVED;
    e->saved = saved;
    if (live) {
        if (in_play > 1) {                                        /* two for half a second: not a count passing through */
            if (e->multi_at <= 0) e->multi_at = now;
            if (now - e->multi_at >= 0.5) e->multi = 1;
        } else {
            if (e->multi && in_play >= 0) ev |= PMR_EV_MBEND;
            e->multi = 0; e->multi_at = 0;
        }
    }
    return ev;
}

/* The game has no byte that says a ball was saved, but one place in its code that shows it: ballsave_launch,
 *     cmp byte [live_balls], 0 ; je X ; ...
 *  X: [sub rsp, 8] ; call callset_ball_saved ; [call ..] ; mov edi, <n> ; call .. ; mov edi, <n> ; call ..
 * with X a few bytes on.  -> how many places of the program file have that shape (it must be exactly one), and the
 * address of the first one's call */
static int pmr_saved_find(const uint8_t *b, uint32_t n, uint64_t live, uint64_t *call)
{
    int hits = 0;
    const Elf64_Ehdr *eh = (const Elf64_Ehdr *)b;
    if (n < sizeof *eh || memcmp(b, "\177ELF", 4) || eh->e_phentsize != sizeof(Elf64_Phdr)
        || eh->e_phoff > n || (uint64_t)eh->e_phnum * sizeof(Elf64_Phdr) > n - eh->e_phoff) return 0;
    for (int i = 0; i < eh->e_phnum; i++) {
        Elf64_Phdr ph;
        memcpy(&ph, b + eh->e_phoff + (uint64_t)i * sizeof ph, sizeof ph);
        if (ph.p_type != PT_LOAD || !(ph.p_flags & PF_X) || ph.p_offset > n || ph.p_filesz > n - ph.p_offset
            || ph.p_filesz < 96) continue;
        const uint8_t *p = b + ph.p_offset, *end = p + ph.p_filesz - 80;
        for (const uint8_t *c = p; c < end; c++) {
            uint64_t at = ph.p_vaddr + (uint64_t)(c - p), to;
            int32_t d;
            const uint8_t *q;
            if (c[0] != 0x80) continue;
            if (c[1] == 0x3d && !c[6]) { memcpy(&d, c + 2, 4); to = at + 7 + (uint64_t)(int64_t)d; q = c + 7; }
            else if (c[1] == 0x3c && c[2] == 0x25 && !c[7]) { memcpy(&d, c + 3, 4); to = (uint32_t)d; q = c + 8; }
            else continue;
            if (to != live || q[0] != 0x74 || q[1] >= 0x20) continue;
            q += 2 + q[1];
            if (!memcmp(q, "\x48\x83\xec\x08", 4)) q += 4;
            if (q[0] != 0xe8) continue;
            const uint8_t *x = q;
            q += 5;
            if (q[0] == 0xe8) q += 5;
            if (q[0] != 0xbf || q[5] != 0xe8 || q[10] != 0xbf || q[15] != 0xe8) continue;
            if (!hits++) *call = ph.p_vaddr + (uint64_t)(x - p);
        }
    }
    return hits;
}
