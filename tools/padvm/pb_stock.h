/* pb_stock.h - PAD-2368: what the game's own modes score, and which shots reach them (.stock files).  Part of pbmodes.h.
 *
 * mkpbmodes.py's stock_lines writes these to padmodes.cfg, only when the folder has .stock files; every address is a
 * call (or tail jump) in the game program that tools/pb_modes/pbstock.py found:
 *   own <idx> <points|-1> <x, thousandths|0> <mode>    a mode a .stock file changes
 *   own_award <last score> <call>...    the scoring functions' calls to score_award; the amount is in <last score>
 *   own_call <idx> <call>...            the mode's calls to a scoring function
 *   own_set <switch> <call>...          a switch's calls that hand a shot round
 *   own_gate <idx> <switch|-1> <call>...  calls of the mode's handlers: for that switch, or for the shot in hand
 *   own_off <idx> <switch> <name>       the switch goes by that mode
 *
 * Each call goes through a small stub near the program.  A mode's scoring call notes the mode, so the amount can be
 * changed on its way to score_award, after the game's own multipliers; the last score the game shows changes with it.
 * The stubs keep every register: the newest programs know which ones score_award leaves alone. */
#define OWN_MAX 32
#define OWN_SITES 768
#define OWN_STUB 80
#define OWN_ROOM (1L << 16)

static struct {
    int n, nsite, nlog, bad;
    struct { char name[64]; long points; long x; int logged, noff; short off[96]; } m[OWN_MAX];
    struct { uintptr_t at; char kind; short idx, sw; } s[OWN_SITES];
    struct { char kind; short idx, sw; long now, was; } log[32];
    unsigned long buf;
    char sw_name[256][40];
    volatile int *cur;                                            /* [0] the mode scoring, + 1  [1] the switch, + 1 */
} OWN;

static int own_wanted(void) { return OWN.n > 0; }

/* one line of padmodes.cfg; 0: not ours */
static int own_cfg(const char *k, const char *v)
{
    int i, sw, off = 0;
    long p, x;
    unsigned long at;
    if (strncmp(k, "own", 3) || (k[3] && k[3] != '_')) return 0;
    if (!k[3]) {
        if (sscanf(v, "%d %ld %ld %n", &i, &p, &x, &off) == 3 && i == OWN.n && i < OWN_MAX) {
            OWN.m[i].points = p;
            OWN.m[i].x = x;
            snprintf(OWN.m[i].name, sizeof OWN.m[i].name, "%s", v + off);
            OWN.n++;
        }
        return 1;
    }
    if (!strcmp(k, "own_off")) {
        if (sscanf(v, "%d %d %n", &i, &sw, &off) == 2 && i >= 0 && i < OWN.n && sw >= 0 && sw < 256 && OWN.m[i].noff < 96) {
            OWN.m[i].off[OWN.m[i].noff++] = (short)sw;
            snprintf(OWN.sw_name[sw], sizeof OWN.sw_name[sw], "%s", v + off);
        }
        return 1;
    }
    char kind = k[4];                                             /* a(ward) c(all) s(et) g(ate) */
    i = sw = -1;
    if (kind == 'a' ? sscanf(v, "%lx%n", &OWN.buf, &off) != 1 : kind == 's' ? sscanf(v, "%d%n", &sw, &off) != 1
        : kind == 'c' ? sscanf(v, "%d%n", &i, &off) != 1 : sscanf(v, "%d %d%n", &i, &sw, &off) != 2) return 1;
    for (v += off; sscanf(v, "%lx%n", &at, &off) == 1; v += off) {
        if (OWN.nsite >= OWN_SITES) { OWN.bad = 1; break; }
        OWN.s[OWN.nsite].at = at;
        OWN.s[OWN.nsite].kind = kind;
        OWN.s[OWN.nsite].idx = (short)i;
        OWN.s[OWN.nsite++].sw = (short)sw;
    }
    return 1;
}

/* The two hooks run on the small stack of the game's own task: no printing here, pm_tick writes the lines. */
#define OWN_HOOK __attribute__((noinline, target("general-regs-only")))

static void own_note(char kind, int idx, int sw, long now, long was)
{
    if (OWN.nlog >= 32 || OWN.m[idx].logged >= 200) return;
    OWN.m[idx].logged++;
    OWN.log[OWN.nlog].kind = kind;
    OWN.log[OWN.nlog].idx = (short)idx;
    OWN.log[OWN.nlog].sw = (short)sw;
    OWN.log[OWN.nlog].now = now;
    OWN.log[OWN.nlog++].was = was;
}

static OWN_HOOK void own_award(void)
{
    int i = OWN.cur[0] - 1;
    if (i < 0 || i >= OWN.n || (OWN.m[i].points < 0 && !OWN.m[i].x)) return;
    uint8_t *b = (uint8_t *)OWN.buf;
    long was = 0, top = 1, now;
    for (int k = 0; k < PM.bps; k++) { was = was * 100 + (b[k] >> 4) * 10 + (b[k] & 15); top *= 100; }
    if (!was) return;
    now = OWN.m[i].points >= 0 ? OWN.m[i].points : (long)((__int128)was * OWN.m[i].x / 1000);
    now = (now + 5) / 10 * 10;                                    /* the game stops on a score that ends in 1 to 9 */
    if (now < 10) now = 10;
    if (now >= top) now = top - 10;
    long v = now;
    for (int k = PM.bps - 1; k >= 0; k--) { b[k] = (uint8_t)((v % 10) | ((v / 10 % 10) << 4)); v /= 100; }
    own_note('a', i, 0, now, was);
}

/* 1: this shot goes by the mode */
static OWN_HOOK int own_gate(int i, int sw)
{
    if (sw < 0) sw = OWN.cur[1] - 1;
    if (sw < 0) return 0;
    for (int k = 0; k < OWN.m[i].noff; k++)
        if (OWN.m[i].off[k] == sw) { own_note('g', i, sw, 0, 0); return 1; }
    return 0;
}

static void own_tick(void)
{
    for (int k = 0; k < OWN.nlog; k++) {
        const char *m = OWN.m[OWN.log[k].idx].name;
        if (OWN.log[k].kind == 'a') say("STOCK %s: award %ld (the game's %ld)", m, OWN.log[k].now, OWN.log[k].was);
        else say("STOCK %s: %s goes by it", m, OWN.sw_name[OWN.log[k].sw]);
    }
    OWN.nlog = 0;
}

typedef struct { uint8_t *p; } own_code_t;
static void own_put(own_code_t *c, const char *bytes, int n) { memcpy(c->p, bytes, (size_t)n); c->p += n; }
static void own_i32(own_code_t *c, int32_t v) { memcpy(c->p, &v, 4); c->p += 4; }
static void own_rel(own_code_t *c, uintptr_t to) { own_i32(c, (int32_t)((intptr_t)to - (intptr_t)(c->p + 4))); }
static void own_save(own_code_t *c) { own_put(c, "\x50\x51\x52\x56\x57\x41\x50\x41\x51\x41\x52\x41\x53", 13); }
static void own_back(own_code_t *c) { own_put(c, "\x41\x5b\x41\x5a\x41\x59\x41\x58\x5f\x5e\x5a\x59\x58", 13); }
static void own_far(own_code_t *c, void (*fn)(void))              /* movabs r11, fn; call r11 */
{
    uint64_t a = (uint64_t)(uintptr_t)fn;
    own_put(c, "\x49\xbb", 2);
    memcpy(c->p, &a, 8);
    c->p += 8;
    own_put(c, "\x41\xff\xd3", 3);
}
static void own_mark(own_code_t *c, uintptr_t var, int v)         /* mov dword [rip + var], v */
{
    own_put(c, "\xc7\x05", 2);
    own_i32(c, (int32_t)((intptr_t)var - (intptr_t)(c->p + 8)));
    own_i32(c, v);
}

static void own_stub(own_code_t *c, int k, uintptr_t to, uintptr_t vars)
{
    char kind = OWN.s[k].kind;
    if (kind == 'c' || kind == 's') {
        uintptr_t var = vars + (kind == 's' ? 4 : 0);
        own_put(c, "\x48\x83\xec\x08", 4);                        /* sub rsp, 8 */
        own_mark(c, var, (kind == 's' ? OWN.s[k].sw : OWN.s[k].idx) + 1);
        own_put(c, "\xe8", 1); own_rel(c, to);
        own_mark(c, var, 0);
        own_put(c, "\x48\x83\xc4\x08\xc3", 5);                    /* add rsp, 8; ret */
        return;
    }
    own_save(c);
    if (kind == 'g') {
        own_put(c, "\xbf", 1); own_i32(c, OWN.s[k].idx);          /* mov edi, mode; mov esi, switch */
        own_put(c, "\xbe", 1); own_i32(c, OWN.s[k].sw);
        own_far(c, (void (*)(void))own_gate);
        own_put(c, "\x85\xc0", 2);                                /* test eax, eax: the pops leave the flags alone */
    } else own_far(c, own_award);
    own_back(c);
    if (kind == 'g') own_put(c, "\x74\x01\xc3", 3);               /* je over; ret */
    own_put(c, "\xe9", 1); own_rel(c, to);
}

static void own_arm(uintptr_t bias)
{
    if (!OWN.n) return;
    const char *no = "STOCK: the game's own modes stay as they are";
    if (!OWN.nsite || OWN.bad) { say("%s: %s", no, OWN.bad ? "too many places" : "the file has no places"); return; }
    uintptr_t lo = ~(uintptr_t)0, hi = 0;
    OWN.buf = OWN.buf ? OWN.buf + bias : 0;
    for (int k = 0; k < OWN.nsite; k++) {
        uintptr_t at = OWN.s[k].at += bias;
        if (at < lo) lo = at;
        if (at > hi) hi = at;
    }
    for (int k = 0; k < OWN.nsite; k++) {
        uint8_t op = *(const uint8_t *)OWN.s[k].at;
        if (op != 0xe8 && op != 0xe9) { say("%s: %lx is not a call", no, (unsigned long)OWN.s[k].at); return; }
    }
    long pg = sysconf(_SC_PAGESIZE);
    uint8_t *t = pm_near_page(lo, hi + (uintptr_t)OWN_ROOM, OWN_ROOM);
    if (t == MAP_FAILED || pg > OWN_ROOM / 16) { say("%s: no room near the game's code", no); return; }
    uintptr_t vars = (uintptr_t)t + OWN_ROOM - (uintptr_t)pg;     /* the last page stays writable */
    uintptr_t p0 = lo & ~(uintptr_t)(pg - 1), p1 = (hi + 5 + (uintptr_t)pg - 1) & ~(uintptr_t)(pg - 1);
    if (mprotect((void *)p0, p1 - p0, PROT_READ | PROT_WRITE | PROT_EXEC)) {
        say("%s: the game's code cannot be changed (%s)", no, strerror(errno));
        return;
    }
    OWN.cur = (volatile int *)vars;
    uintptr_t *was = calloc((size_t)OWN.nsite, sizeof *was);
    int fit = was && (OWN.nsite + 1L) * OWN_STUB < OWN_ROOM - pg;
    for (int k = 0; fit && k < OWN.nsite; k++) {
        int32_t rel;
        memcpy(&rel, (void *)(OWN.s[k].at + 1), 4);
        was[k] = OWN.s[k].at + 5 + (uintptr_t)(intptr_t)rel;
    }
    for (int k = 0; fit && k < OWN.nsite; k++) {
        uintptr_t to = was[k];
        own_code_t c = {t + k * OWN_STUB};
        for (int j = k - 1; j >= 0; j--)                          /* two .stock files share a call: one after the other */
            if (OWN.s[j].at == OWN.s[k].at) { to = (uintptr_t)t + (uintptr_t)j * OWN_STUB; break; }
        own_stub(&c, k, to, vars);
        int32_t rel = (int32_t)((intptr_t)(t + k * OWN_STUB) - (intptr_t)(OWN.s[k].at + 5));
        memcpy((void *)(OWN.s[k].at + 1), &rel, 4);
    }
    free(was);
    int bad = mprotect(t, (size_t)(OWN_ROOM - pg), PROT_READ | PROT_EXEC);
    mprotect((void *)p0, p1 - p0, PROT_READ | PROT_EXEC);
    __builtin___clear_cache((char *)p0, (char *)p1);
    if (!fit || bad) { say("%s: %s", no, fit ? strerror(errno) : "too many places"); return; }
    for (int i = 0; i < OWN.n; i++) {
        char what[96];
        if (OWN.m[i].points >= 0) snprintf(what, sizeof what, ", every award is %ld", OWN.m[i].points);
        else if (OWN.m[i].x) snprintf(what, sizeof what, ", every award x%ld.%03ld", OWN.m[i].x / 1000, OWN.m[i].x % 1000);
        else what[0] = 0;
        say("STOCK %s: changed%s, %d switch%s taken away", OWN.m[i].name, what, OWN.m[i].noff, OWN.m[i].noff == 1 ? "" : "es");
    }
}
