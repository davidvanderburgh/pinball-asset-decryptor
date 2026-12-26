/* pb_hold.h - PAD-2487: the game's own modes and multiballs do not start while one of ours runs (game_modes = hold).
 *
 * Included by pbmodes.h; runs in pinprog. The game asks one small function whether a mode may start, or starts it with
 * one: the cfg's "door" lines say where each is (tools/pb_modes/pbdoors.py finds them). The first bytes of each are a
 * jump to a stub of ours in a page near the game's code; the bytes it covers run from there. The stub keeps every
 * register but rax, as gcc lets a caller in the same file count on what the function it calls leaves alone.
 *
 *   holdname <0|1 a multiball> <name>         in order: name 0, 1, ...
 *   door <a|m|s|r|b|n> <name nr> <address> <bytes moved> <where a relative value is in them, -1> <the bytes, hex>
 *       a: says the mode is earned and may start; m: only that it may; s: starts it; r: a multiball's second chance;
 *       b, n: one call in the game, which answers 1 (b) or 0 (n) while the name is held
 *   holdrun <name nr> <address> <its argument, 0 none>     the game's function that says it runs
 *   holdops <name nr> <address>                            the multiball's structure, what a restart is asked for
 *   holdlamps <address>                                    the game's "look at every lamp again"
 *   and in a mode: holds <mask>  the names it keeps from starting while it runs
 *                  minds <mask>  the names it does not start beside      yields 1  one of those starting ends it */
#define PH_NAMES 32
#define PH_DOORS 48
#define PH_STUB 128                                              /* bytes of our page a door has */

static struct {
    char name[PH_NAMES][32];
    int multi[PH_NAMES], n;
    struct { int kind, name, len, fix; uintptr_t at; uint8_t was[24]; } d[PH_DOORS];
    int nd;
    struct { int name; uintptr_t fn, arg; } r[PH_NAMES];
    int nr;
    struct { int name; uintptr_t ops; } o[PH_NAMES];
    int no;
    uintptr_t lamps;
    int armed, mbend;                                             /* mbend: a start for a multiball's end is on its way */
    volatile uint32_t held, hit;                                  /* names held now; asked for since the last tick */
    int watch;                                                    /* holdwatch 1: say each start and end of the game's */
    uint32_t seen;
    uint32_t told;                                                /* ... and said in this run */
} PH;

static int pbh_hexbytes(const char *s, uint8_t *b, int n)
{
    int k = 0;
    unsigned x;
    while (k < n && sscanf(s + 2 * k, "%2x", &x) == 1) b[k++] = (uint8_t)x;
    return k;
}

static int pbh_cfg(const char *k, const char *v)
{
    unsigned long a, b;
    int i, l, f;
    char c, hex[64];
    if (!strcmp(k, "holdname")) {
        if (PH.n < PH_NAMES && sscanf(v, "%d %31[^\n]", &PH.multi[PH.n], PH.name[PH.n]) == 2) PH.n++;
    } else if (!strcmp(k, "door")) {
        if (PH.nd < PH_DOORS && sscanf(v, "%c %d %lx %d %d %63s", &c, &i, &a, &l, &f, hex) == 6
            && l >= 5 && l <= 24 && f + 4 <= l && i < PH_NAMES && pbh_hexbytes(hex, PH.d[PH.nd].was, l) == l) {
            PH.d[PH.nd].kind = c; PH.d[PH.nd].name = i; PH.d[PH.nd].at = a; PH.d[PH.nd].len = l; PH.d[PH.nd].fix = f;
            PH.nd++;
        }
    } else if (!strcmp(k, "holdrun")) {
        if (PH.nr < PH_NAMES && sscanf(v, "%d %lx %lx", &i, &a, &b) == 3 && i >= 0 && i < PH_NAMES) {
            PH.r[PH.nr].name = i; PH.r[PH.nr].fn = a; PH.r[PH.nr].arg = b; PH.nr++;
        }
    } else if (!strcmp(k, "holdops")) {
        if (PH.no < PH_NAMES && sscanf(v, "%d %lx", &i, &a) == 2 && i >= 0 && i < PH_NAMES) {
            PH.o[PH.no].name = i; PH.o[PH.no].ops = a; PH.no++;
        }
    } else if (!strcmp(k, "holdwatch")) PH.watch = atoi(v);
    else if (!strcmp(k, "holdlamps")) PH.lamps = strtoul(v, NULL, 16);
    else return 0;
    return 1;
}

/* a door is asked, on the small stack of one of the game's own tasks: v what the game answers (1 for a start), ops its
 * first argument. -> v, or 0: not now */
__attribute__((target("general-regs-only"), noinline)) static int pbh_door(int v, int i, uintptr_t ops)
{
    uint32_t held = PH.held;
    int n = PH.d[i].name, kind = PH.d[i].kind;
    if (!held || !(v & 0xff)) return v;
    if (kind == 'r') {
        n = -1;
        for (int k = 0; k < PH.no; k++) if (PH.o[k].ops == ops) n = PH.o[k].name;
    }
    if (n < 0 || !(held >> n & 1)) return v;
    if (kind == 'a' || kind == 's' || kind == 'r') PH.hit |= 1u << n;   /* the others the lamps ask all the time */
    return 0;
}

static uint32_t pbh_all(void) { return PH.n >= 32 ? 0xffffffffu : (1u << PH.n) - 1; }

/* one of ours started or ended: what is held from now */
static void pbh_update(void)
{
    uint32_t held = 0, was = PH.held;
    if (!PH.armed) return;
    for (int i = 0; i < PM.n; i++) if (PM.m[i].on) held |= PM.m[i].holds & pbh_all();
    if (held == was) return;
    if (!held) PH.told = PH.hit = 0;
    PH.held = held;
    if (PH.lamps) ((void (*)(void))PH.lamps)();                   /* its start lights follow what may start */
}

/* the name of a game mode that runs and m minds, NULL when there is none */
static const char *pbh_busy(const pm_mode_t *m)
{
    if (!m->minds) return NULL;
    for (int k = 0; k < PH.nr; k++) {
        int n = PH.r[k].name;
        if (!(m->minds >> n & 1) || (PH.mbend && PH.multi[n])) continue;
        if ((((int (*)(void *))PH.r[k].fn)((void *)PH.r[k].arg)) & 0xff) return PH.name[n];
    }
    return NULL;
}

/* each tick: say what was held off, and end a mode that yields to the game's */
static void pbh_tick(void)
{
    uint32_t hit = PH.hit & ~PH.told;
    const char *who = "";
    if (PH.watch) {                                               /* a proof's look at the game itself */
        uint32_t now = 0;
        for (int k = 0; k < PH.nr; k++)
            if ((((int (*)(void *))PH.r[k].fn)((void *)PH.r[k].arg)) & 0xff) now |= 1u << PH.r[k].name;
        for (int n = 0; n < PH.n; n++)
            if ((now ^ PH.seen) >> n & 1) say("modes: WATCH the game's %s %s", PH.name[n], now >> n & 1 ? "runs" : "is over");
        PH.seen = now;
    }
    for (int i = 0; i < PM.n; i++) if (PM.m[i].on && PM.m[i].holds) who = PM.m[i].title;
    for (int n = 0; hit && n < PH.n; n++)
        if (hit >> n & 1) say("modes: %s: the game's %s held off", who, PH.name[n]);
    PH.told |= hit;
    for (int i = 0; i < PM.n; i++) {
        const char *g = PM.m[i].on && PM.m[i].yields ? pbh_busy(&PM.m[i]) : NULL;
        char why[80];
        if (!g) continue;
        snprintf(why, sizeof why, "the game's %s runs", g);
        pm_end(i, 3, why);
    }
}

static uint8_t *pbh_put(uint8_t *j, const char *hex) { return j + pbh_hexbytes(hex, j, PH_STUB); }
static uint8_t *pbh_rel(uint8_t *j, uintptr_t to)
{
    int32_t rel = (int32_t)((intptr_t)to - (intptr_t)(j + 4));
    memcpy(j, &rel, 4);
    return j + 4;
}

/* the call to pbh_door(v, i, ops): rdi and v are as the stub left them; -> its answer in eax */
static uint8_t *pbh_ask(uint8_t *j, int i)
{
    uint64_t a = (uint64_t)(uintptr_t)pbh_door;
    int32_t n = i;
    j = pbh_put(j, "4889fa" "89c7" "be");                          /* mov rdx, rdi; mov edi, eax; mov esi, i */
    memcpy(j, &n, 4); j += 4;
    j = pbh_put(j, "49bb"); memcpy(j, &a, 8); j += 8;              /* movabs r11, pbh_door */
    return pbh_put(j, "41ffd3");                                   /* call r11 */
}

static const char PH_PUSH[] = "51" "52" "56" "57" "4150" "4151" "4152" "4153";     /* rcx rdx rsi rdi r8 r9 r10 r11 */
static const char PH_POP[] = "415b" "415a" "4159" "4158" "5f" "5e" "5a" "59";

static void pbh_stub(uint8_t *s, int i)
{
    uint8_t *t = s + 80, *j;                                      /* t: the bytes the jump covers, then on into the rest */
    int l = PH.d[i].len, f = PH.d[i].fix;
    uintptr_t at = PH.d[i].at;
    memcpy(t, PH.d[i].was, (size_t)l);
    if (f >= 0) {
        int32_t rel;
        memcpy(&rel, t + f, 4);
        rel += (int32_t)((intptr_t)at - (intptr_t)t);
        memcpy(t + f, &rel, 4);
    }
    t[l] = 0xe9;
    pbh_rel(t + l + 1, at + (uintptr_t)l);
    if (PH.d[i].kind == 'a' || PH.d[i].kind == 'm') {             /* the game's answer first, then ours over it */
        j = pbh_put(s, "4883ec08" "e8");
        j = pbh_rel(j, (uintptr_t)t);
        j = pbh_put(j, PH_PUSH);
        j = pbh_ask(j, i);
        j = pbh_put(j, PH_POP);
        pbh_put(j, "4883c408" "c3");
    } else if (PH.d[i].kind == 'b' || PH.d[i].kind == 'n') {      /* the call goes where it went, or is answered here */
        int32_t rel;
        memcpy(&rel, PH.d[i].was + 1, 4);
        j = pbh_put(s, "50");
        j = pbh_put(j, PH_PUSH);
        j = pbh_put(j, "b801000000");
        j = pbh_ask(j, i);
        j = pbh_put(j, "85c0");
        j = pbh_put(j, PH_POP);
        j = pbh_put(j, "58" "0f85");
        j = pbh_rel(j, at + 5 + (uintptr_t)(intptr_t)rel);
        pbh_put(j, PH.d[i].kind == 'b' ? "b801000000" "c3" : "b800000000" "c3");
    } else {                                                      /* the start is skipped, or goes ahead */
        j = pbh_put(s, "50");
        j = pbh_put(j, PH_PUSH);
        j = pbh_put(j, "b801000000");
        j = pbh_ask(j, i);
        j = pbh_put(j, "85c0");                                    /* test eax, eax: the pops leave the flags */
        j = pbh_put(j, PH_POP);
        j = pbh_put(j, "58" "0f85");                               /* pop rax; jnz the function */
        j = pbh_rel(j, (uintptr_t)t);
        pbh_put(j, "c3");
    }
}

static void pbh_arm(uintptr_t bias)
{
    int want = 0;
    for (int i = 0; i < PM.n; i++) want |= PM.m[i].holds || PM.m[i].minds;
    for (int k = 0; k < PH.nr; k++) { PH.r[k].fn += bias; if (PH.r[k].arg) PH.r[k].arg += bias; }
    for (int k = 0; k < PH.no; k++) PH.o[k].ops += bias;
    if (PH.lamps) PH.lamps += bias;
    if (!want || !PH.nd || PH.armed) return;
    uintptr_t lo = PH.d[0].at + bias, hi = lo;
    for (int i = 0; i < PH.nd; i++) {
        PH.d[i].at += bias;
        if (PH.d[i].at < lo) lo = PH.d[i].at;
        if (PH.d[i].at > hi) hi = PH.d[i].at;
        if (memcmp((const void *)PH.d[i].at, PH.d[i].was, (size_t)PH.d[i].len)) {
            say("modes: the game's code at %lx is not what the file says: its own modes are not held off",
                (unsigned long)PH.d[i].at);
            return;
        }
    }
    long pg = sysconf(_SC_PAGESIZE);
    size_t room = ((size_t)PH.nd * PH_STUB + (size_t)pg - 1) & ~(size_t)(pg - 1);
    uint8_t *t = pm_near_page(lo, hi, (long)room);
    if (t == MAP_FAILED) { say("modes: no room near the game's code: its own modes are not held off"); return; }
    for (int i = 0; i < PH.nd; i++) pbh_stub(t + i * PH_STUB, i);
    uintptr_t p0 = lo & ~(uintptr_t)(pg - 1), p1 = (hi + 24 + (uintptr_t)pg - 1) & ~(uintptr_t)(pg - 1);
    if (mprotect(t, room, PROT_READ | PROT_EXEC) || mprotect((void *)p0, p1 - p0, PROT_READ | PROT_WRITE | PROT_EXEC)) {
        say("modes: the game's code cannot be changed (%s): its own modes are not held off", strerror(errno));
        return;
    }
    for (int i = 0; i < PH.nd; i++) {
        uint8_t *p = (uint8_t *)PH.d[i].at;
        pbh_rel(p + 1, (uintptr_t)(t + i * PH_STUB));
        p[0] = PH.d[i].kind == 'b' || PH.d[i].kind == 'n' ? 0xe8 : 0xe9;
    }
    mprotect((void *)p0, p1 - p0, PROT_READ | PROT_EXEC);
    __builtin___clear_cache((char *)p0, (char *)p1);
    PH.armed = 1;
    say("modes: %d of the game's own modes and multiballs can be held off", PH.n);
}
