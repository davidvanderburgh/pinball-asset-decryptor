/* padcode.c - PAD-2495: a mode's own code in C on the pinHeck games (padheck.c includes it before padblocks.c's end).
 *
 * The build (pinheck.py pack_code) links each mode's compiled <name>.o into the flash after the sounds section, and its
 * variables into CODE_RAM. What it may have and call: tools/pb_modes/sdk/pad_mode.h, the same header as Pinball Brothers'.
 * The mode carries an empty blocks program with every name of the game: each call runs the blocks' own statement of the
 * same meaning, so a code mode does what a block mode does, and what it took is given back the same way.
 *
 * There is no operating system under it to catch a mistake, so the compiler puts a check of ours at every step of a
 * mode's code (codemodes.py: -fsanitize-coverage=trace-pc, -fsanitize=null,...): a call that divides by 0, uses a NULL,
 * runs past an array, runs out of stack or does not return in PC_STALL_MS is left where it is. The fifth, or one that
 * does not return, switches that mode's code off until the next power-up; the mode goes on by its form. What the checks
 * cannot see (a wild pointer) resets the game: the mark left in RAM then switches that code off as well. */
#define CODE_RAM 0xA0010800u            /* up to BLK_RAM: never written by the games (a whole game watched) */
#define CODE_MAGIC 0x31434850u          /* "PHC1" */
#define CODE_MARK 0x4B52414Du           /* "MARK" */
#define PC_STALL_MS 500
#define PC_MAX_FAULTS 5
#define PC_RING 6
#define PC_TEXT 100
#define PC_SAVED 32
#define PC_SHOW_LAMPS 64

typedef __builtin_va_list va_list;
#define PAD_MODE_RUNTIME
#define pad_mode pad_api                /* padheck.c's struct pad_mode is a mode's form */
#include "../../../pb_modes/sdk/pad_mode.h"
#undef pad_mode
typedef const pad_api *api_p;

struct pc_ent {                         /* one mode's code, as the build linked it (all 0: none) */
    void (*start)(api_p);
    int (*shot)(api_p, const char *);
    void (*scored)(api_p, const char *), (*tick)(api_p), (*end)(api_p, const char *), (*idle)(api_p, const char *);
    void (*always)(api_p), (*ball)(api_p, const char *), (*game_mode)(api_p, const char *, int);
    const u8 *src;                      /* its variables' first values, and where they live */
    u8 *at;
    u32 ndata, nbss;
    char file[24];
};
struct pc_sec { u32 magic, size; struct pc_ent e[MAX_MODES]; };

struct pc_frame {                       /* one call into a mode's code; a call of ours in it may start another's (prev) */
    u32 jb[12];
    struct pc_frame *prev;
    int i;
    u32 t0;
};

struct pc_saved { u32 key; int player; long long v; };
struct pc_glob {
    struct pc_frame *fr;
    u32 next, said[16];
    u8 off[MAX_MODES], faults[MAX_MODES];
    u8 nsaid, ring_at, gm_was, any;
    u8 *shows[MAX_MODES];               /* the lamps of its 8 light shows, as the blocks read them */
    struct pc_saved *saved;
    char *ring;
};

struct pc_mark { u32 magic; u8 in, pad[3]; u32 off, pad2; };       /* outlives a reset: whose code was running */
#define MARK (*(volatile struct pc_mark *)CODE_RAM)

#define PG BK.pc

/* ------------------------------------------------------------------ leaving a call */
int pc_setjmp(u32 *jb) __attribute__((returns_twice));
void pc_longjmp(u32 *jb, int v) __attribute__((noreturn));
__asm__(".text\n.set push\n.set noreorder\n"
        ".globl pc_setjmp\n.ent pc_setjmp\npc_setjmp:\n"
        "sw $16,0($4)\nsw $17,4($4)\nsw $18,8($4)\nsw $19,12($4)\nsw $20,16($4)\nsw $21,20($4)\nsw $22,24($4)\n"
        "sw $23,28($4)\nsw $30,32($4)\nsw $29,36($4)\nsw $31,40($4)\nsw $28,44($4)\njr $31\nmove $2,$0\n.end pc_setjmp\n"
        ".globl pc_longjmp\n.ent pc_longjmp\npc_longjmp:\n"
        "lw $16,0($4)\nlw $17,4($4)\nlw $18,8($4)\nlw $19,12($4)\nlw $20,16($4)\nlw $21,20($4)\nlw $22,24($4)\n"
        "lw $23,28($4)\nlw $30,32($4)\nlw $29,36($4)\nlw $31,40($4)\nlw $28,44($4)\njr $31\nmove $2,$5\n.end pc_longjmp\n"
        ".set pop\n");

enum { PC_NULL = 1, PC_DIV, PC_BOUNDS, PC_STACK, PC_STALL };
#define PC_API __attribute__((used, noinline))

static void pc_throw(int why)
{
    if (PG && PG->fr)
        pc_longjmp(PG->fr->jb, why);
}

/* the compiler's calls in a mode's code */
PC_API void __sanitizer_cov_trace_pc(void)
{
    if (!PG || !PG->fr)
        return;
    if ((u32)__builtin_frame_address(0) < BLK_END + 1024)
        pc_throw(PC_STACK);
    if (GAME_millis - PG->fr->t0 >= PC_STALL_MS)
        pc_throw(PC_STALL);
}
PC_API void __ubsan_handle_type_mismatch_v1_abort(void *d, u32 p) { pc_throw(PC_NULL); }
PC_API void __ubsan_handle_divrem_overflow_abort(void *d, u32 a, u32 b) { pc_throw(PC_DIV); }
PC_API void __ubsan_handle_out_of_bounds_abort(void *d, u32 k) { pc_throw(PC_BOUNDS); }

/* what the compiler leaves to a library: 64-bit numbers, and blocks of memory */
typedef unsigned long long u64;
typedef long long s64;
static u64 divmod(u64 a, u64 b, u64 *rest)
{
    u64 q = 0, r = 0;
    int k;
    if (!(a >> 32) && !(b >> 32) && (u32)b) {
        *rest = (u32)a % (u32)b;
        return (u32)a / (u32)b;
    }
    for (k = 63; k >= 0; k--) {
        r = (r << 1) | (u32)((u32)(k > 31 ? (u32)(a >> 32) >> (k - 32) : (u32)a >> k) & 1);
        q <<= 1;
        if (b && r >= b) {
            r -= b;
            q |= 1;
        }
    }
    *rest = r;
    return q;
}
static u64 mag(s64 v) { return v < 0 ? 0 - (u64)v : (u64)v; }
PC_API u64 __udivdi3(u64 a, u64 b) { u64 r; return divmod(a, b, &r); }
PC_API u64 __umoddi3(u64 a, u64 b) { u64 r; divmod(a, b, &r); return r; }
PC_API s64 __divdi3(s64 a, s64 b) { u64 r, q = divmod(mag(a), mag(b), &r); return (a < 0) != (b < 0) ? (s64)(0 - q) : (s64)q; }
PC_API s64 __moddi3(s64 a, s64 b) { u64 r; divmod(mag(a), mag(b), &r); return a < 0 ? (s64)(0 - r) : (s64)r; }
PC_API u64 __ashldi3(u64 a, int n)
{
    u32 h = (u32)(a >> 32), l = (u32)a;
    n &= 63;
    if (n > 31)
        return (u64)(l << (n - 32)) << 32;
    return n ? (u64)(h << n | l >> (32 - n)) << 32 | (l << n) : a;
}
PC_API u64 __lshrdi3(u64 a, int n)
{
    u32 h = (u32)(a >> 32), l = (u32)a;
    n &= 63;
    if (n > 31)
        return h >> (n - 32);
    return n ? (u64)(h >> n) << 32 | (l >> n | h << (32 - n)) : a;
}
PC_API s64 __ashrdi3(s64 a, int n)
{
    int h = (int)(a >> 32);
    u32 l = (u32)a;
    n &= 63;
    if (n > 31)
        return h >> (n - 32);
    return n ? (s64)((u64)(u32)(h >> n) << 32 | (l >> n | (u32)h << (32 - n))) : a;
}
PC_API void *memset(void *d, int c, u32 n) { u8 *p = d; while (n--) *p++ = (u8)c; return d; }
PC_API void *memcpy(void *d, const void *s, u32 n) { u8 *p = d; const u8 *q = s; while (n--) *p++ = *q++; return d; }
PC_API void *memmove(void *d, const void *s, u32 n)
{
    u8 *p = d;
    const u8 *q = s;
    if (p <= q)
        return memcpy(d, s, n);
    while (n--)
        p[n] = q[n];
    return d;
}
PC_API int memcmp(const void *a, const void *b, u32 n)
{
    const u8 *p = a, *q = b;
    for (; n; n--, p++, q++)
        if (*p != *q)
            return *p - *q;
    return 0;
}
PC_API u32 strlen(const char *s) { u32 n = 0; while (s[n]) n++; return n; }
PC_API int strcmp(const char *a, const char *b)
{
    while (*a && *a == *b)
        a++, b++;
    return (u8)*a - (u8)*b;
}

/* ------------------------------------------------------------------ the section and the names */
static const struct pc_sec *pc_sec(void)
{
    u32 at = pc_section();
    return D.magic == DATA_MAGIC && *(const u32 *)at == CODE_MAGIC ? (const struct pc_sec *)at : 0;
}

static const struct pc_ent *pc_of(int i)
{
    return PG && PG->any && BK.any && BM(i) && !PG->off[i] && PG->shows[i] ? &pc_sec()->e[i] : 0;
}

static int pc_is(int i)
{
    return PG && PG->any && PG->shows[i];
}

static char pc_low(char c)
{
    return c >= 'A' && c <= 'Z' ? (char)(c + 32) : c == ' ' ? '_' : c;
}

static int pc_same(const char *tok, const char *s)     /* a name's text word and a name: capitals and _ do not matter */
{
    char t[B_LINE + 1];
    int k;
    untext(tok, t, B_LINE);
    for (k = 0; t[k] || s[k]; k++)
        if (pc_low(t[k]) != pc_low(s[k]))
            return 0;
    return 1;
}

static u32 pc_hash(const char *s, u32 h)
{
    for (h ^= 0x811C9DC5u; s && *s; s++)
        h = (h ^ (u8)pc_low(*s)) * 16777619u;
    return h;
}

static char *pc_ring(void)
{
    PG->ring_at = (u8)((PG->ring_at + 1) % PC_RING);
    return PG->ring + PG->ring_at * PC_TEXT;
}

static const char *pc_name(const char **names, int n, int k)
{
    char *t = pc_ring();
    t[0] = 0;
    if (k >= 0 && k < n)
        untext(names[k], t, B_LINE);
    return t;
}

static void pc_lb(int i)                /* "[pad] <mode>: <file>.c: " */
{
    lb_mode(i);
    lb_s(pc_sec()->e[i].file);
    lb_s(".c: ");
}

/* something this game does not have: said once */
static void pc_no(int i, const char *what, const char *name)
{
    u32 h = pc_hash(name, pc_hash(what, 0) + (u32)i);
    int k;
    for (k = 0; k < PG->nsaid; k++)
        if (PG->said[k] == h)
            return;
    if (PG->nsaid < 16)
        PG->said[PG->nsaid++] = h;
    pc_lb(i);
    lb_s("no ");
    lb_s(what);
    lb_c(' ');
    for (k = 0; name && name[k] && k < 40; k++)
        lb_c(name[k]);
    lb_s(" on this game");
    lb_end();
}

static int pc_need(int i, const char *what, const char **names, int n, const char *name)
{
    int k;
    for (k = 0; name && k < n; k++)
        if (pc_same(names[k], name))
            return k;
    pc_no(i, what, name);
    return -1;
}

/* ------------------------------------------------------------------ the calls */
#define PC_IN(none) \
    int i; \
    struct bmode *b; \
    if (!PG->fr) \
        return none; \
    i = PG->fr->i; \
    b = BM(i); \
    (void)b
#define PC_LAMP(n) pc_need(i, "lamp", b->lamp_name, b->nlamp, n)

static int clamp(s64 v) { return v > 0x7FFFFFFF ? 0x7FFFFFFF : v < -0x7FFFFFFF ? -0x7FFFFFFF : (int)v; }

static u8 *w_num(u8 *q, int v)          /* a number, as rd reads it */
{
    u32 z = ((u32)v << 1) ^ (u32)(v >> 31);
    for (; z >= 0x80; z >>= 7)
        *q++ = (u8)(z | 0x80);
    *q++ = (u8)z;
    return q;
}

static u8 *w_val(u8 *q, int v)          /* a value: that number */
{
    *q++ = V_N;
    return w_num(q, v);
}

/* a text as a text word in *t* (3 * PC_TEXT + 1), then its place as the blocks keep it */
static u8 *w_text(u8 *q, struct bmode *b, char *t, const char *s)
{
    static const char hx[] = "0123456789ABCDEF";
    char *p = t;
    int n;
    for (n = 0; s && s[n] && n < PC_TEXT; n++) {
        u8 c = (u8)s[n];
        if (c <= 32 || c > 126 || c == '%') {
            *p++ = '%';
            *p++ = hx[c >> 4];
            *p++ = hx[c & 15];
        } else {
            *p++ = (char)c;
        }
    }
    *p = 0;
    return w_num(q, (int)((u32)t - (u32)b->text));
}

static void pc_op(int i, int op)
{
    u8 w[1];
    w[0] = (u8)op;
    stmt(i, w);
}
static void pc_opv(int i, int op, int v)            /* a statement with one value */
{
    u8 w[8];
    w[0] = (u8)op;
    w_val(w + 1, v);
    stmt(i, w);
}
static void pc_opn(int i, int op, int a, int b, int c, int d)   /* one with plain numbers; what it does not read is left */
{
    u8 w[24];
    w[0] = (u8)op;
    w_num(w_num(w_num(w_num(w + 1, a), b), c), d);
    stmt(i, w);
}
static void pc_line(int i, int op, const char *s)   /* title, hud, words */
{
    char t[3 * PC_TEXT + 1];
    u8 w[24];
    w[0] = (u8)op;
    w_num(w_val(w_num(w_text(w + 1, BM(i), t, s), 0), 0), 0);
    stmt(i, w);
}
static void pc_word(int i, int op, const char *s)   /* log, start another, end another */
{
    char t[3 * PC_TEXT + 1];
    u8 w[8];
    w[0] = (u8)op;
    w_text(w + 1, BM(i), t, s);
    stmt(i, w);
}

static void api_score(s64 n) { PC_IN(); if (n > 0) pc_opv(i, S_SCORE, clamp(n)); }
static s64 api_total(void) { PC_IN(0); return R.m[i].total; }
static int api_hits(const char *sw)
{
    int k;
    PC_IN(0);
    if (!sw)
        return R.m[i].made;
    k = pc_need(i, "switch", b->sw_name, b->nsw, sw);
    return k >= 0 ? b->hits[k] : 0;
}
static int api_seconds_left(void) { PC_IN(0); return b_timed(i) ? (int)((b_left_ms(i, GAME_millis) + 999) / 1000) : 0; }
static void api_set_seconds(int s) { PC_IN(); pc_opv(i, S_SETT, s > 1 ? s : 1); }
static void api_add_seconds(int s)
{
    PC_IN();
    if (s < 0) {
        int left = api_seconds_left();
        if (s < 1 - left)
            s = 1 - left;
        if (s > 0)
            s = 0;
    }
    if (s)
        pc_opv(i, S_ADDT, s);
}
static s64 api_ms(void) { return GAME_millis; }
static double api_now(void)             /* ms / 1000, made by hand: the chip has no floating point */
{
    union { u64 u; double d; } x;
    u64 r, q = divmod((u64)GAME_millis << 31, 1000, &r);
    int e = 1023 + 21;
    if (!q)
        return x.u = 0, x.d;
    for (; q < 1ull << 52; e--)
        q <<= 1;
    for (; q >= 1ull << 53; e++)
        q >>= 1;
    x.u = (u64)e << 52 | (q & ((1ull << 52) - 1));
    return x.d;
}
static s64 api_div(s64 a, s64 b) { return b ? __divdi3(a, b) : 0; }
static s64 api_mod(s64 a, s64 b) { return b ? __moddi3(a, b) : 0; }
static void api_start(void) { PC_IN(); pc_op(i, S_STARTM); }
static void api_end(void) { PC_IN(); pc_op(i, S_ENDM); }
static int api_running(void) { PC_IN(0); return R.m[i].running; }
static int api_can_start(void) { PC_IN(0); return !R.m[i].running && b_can_start(i); }
static void api_start_mode(const char *n) { PC_IN(); pc_word(i, S_STARTN, n); }
static void api_end_mode(const char *n) { PC_IN(); pc_word(i, S_ENDN, n); }
static void api_title(const char *t) { PC_IN(); pc_line(i, S_TITLE, t); }
static void api_words(const char *t, int rgb) { PC_IN(); pc_line(i, S_WORDS, t); }
static void api_hud(const char *t) { PC_IN(); pc_line(i, S_HUD, t); }
static void api_award(const char *text, const char *sub, int ms)
{
    char t[3 * PC_TEXT + 1], s[3 * PC_TEXT + 1];
    u8 w[32];
    PC_IN();
    w[0] = S_AWARD;
    w_num(w_text(w_val(w_num(w_text(w + 1, b, t, text), 0), 0), b, s, sub), ms > 0 ? ms : 2000);
    stmt(i, w);
}
static void api_progress(s64 v) { PC_IN(); pc_opv(i, S_PROG, clamp(v)); }
static void api_sound(const char *n)
{
    char t[4];
    int k;
    PC_IN();
    for (k = 0; k < 3 && n && n[k]; k++)
        t[k] = n[k] >= 'a' && n[k] <= 'z' ? (char)(n[k] - 32) : n[k];
    t[k] = 0;
    if (k < 3 || n[3])
        pc_no(i, "sound", n);
    else
        sound_named(i, "code ", t);
}
static void api_game_sounds(int on) { PC_IN(); pc_opn(i, S_HEAR, on != 0, 0, 0, 0); }
static int api_lamp(const char *n, int rgb, int flashes)
{
    int l;
    PC_IN(0);
    l = PC_LAMP(n);
    if (l >= 0)
        pc_opn(i, S_LAMP, l, rgb & 0xFFFFFF, flashes > 0 ? flashes : 0, 0);
    return l >= 0;
}
static void api_lamp_fade(const char *n, int rgb, int ms)
{
    int l;
    PC_IN();
    l = PC_LAMP(n);
    if (l >= 0)
        pc_opn(i, S_FADE, l, rgb & 0xFFFFFF, ms, 0);
}
static void api_lamp_off(const char *n) { int l; PC_IN(); l = PC_LAMP(n); if (l >= 0) pc_opn(i, S_LAMPOFF, l, 0, 0, 0); }
static void api_lights(int show, const char *const *names, const char *effect, int rgb, int rgb2, int ms, int size)
{
    static const char *const fx[7] = {"dark", "fill", "chase", "wave", "rise", "drain", "breathe"};
    int id[PC_SHOW_LAMPS], n = 0, k, e = -1;
    u8 *w, *q;
    PC_IN();
    if (show < 0 || show >= B_SHOWS)
        return;
    for (k = 0; names && names[k] && n < PC_SHOW_LAMPS; k++)
        if ((id[n] = PC_LAMP(names[k])) >= 0)
            n++;
    for (k = 0; k < 7; k++)
        if (!strcmp(fx[k], effect ? effect : "chase"))
            e = k;
    if (!n) {
        pc_opn(i, S_SHOWOFF, show, 0, 0, 0);
        return;
    }
    if (e < 0) {
        pc_no(i, "light effect", effect);
        return;
    }
    /* the running show reads its lamps from here until the next one */
    w = PG->shows[i] + show * (PC_SHOW_LAMPS + 32);
    w[0] = S_SHOW;
    q = w_num(w_num(w_num(w_num(w + 1, show), e), rgb & 0xFFFFFF), rgb2 & 0xFFFFFF);
    q = w_num(w_num(w_num(q, clamp(ms)), size), n);
    for (k = 0; k < n; k++)
        q = w_num(q, id[k]);
    stmt(i, w);
}
static void api_coil(const char *n, int ms)
{
    int c;
    PC_IN();
    c = pc_need(i, "coil", b->coil_name, b->ncoil, n);
    if (c >= 0)
        pc_opn(i, S_COIL, c, ms, 0, 0);
}
static void api_multiball(int balls, int save) { PC_IN(); pc_opn(i, S_MB, balls, save, 0, 0); }
static void api_ball_save(int s) { PC_IN(); pc_opn(i, S_SAVE, s, 0, 0, 0); }
static int api_balls(void) { return b_balls(); }
static int api_player(void) { return b_player(); }

/* kept until the machine is switched off */
static struct pc_saved *pc_saved(const char *key, int player, int make)
{
    u32 h = pc_hash(key, 0) | 1;
    int k;
    for (k = 0; k < PC_SAVED; k++) {
        struct pc_saved *s = &PG->saved[k];
        if (s->key == h && s->player == player)
            return s;
        if (!s->key) {
            if (!make)
                return 0;
            s->key = h;
            s->player = player;
            return s;
        }
    }
    return 0;
}
static s64 api_saved_get(const char *key, int player, s64 none)
{
    struct pc_saved *s = pc_saved(key, player, 0);
    return s ? s->v : none;
}
static void api_saved_put(const char *key, s64 v, int player)
{
    struct pc_saved *s;
    PC_IN();
    s = pc_saved(key, player, 1);
    if (s)
        s->v = v;
    else
        pc_no(i, "room for the saved value", key);
}
static void api_log(const char *t) { PC_IN(); pc_word(i, S_LOG, t); }

/* what this game cannot do (Check says it too: codemodes.NOT_HERE) */
static void pc_cannot(const char *what) { PC_IN(); pc_no(i, what, ""); }
static void api_place_pass(void) { pc_cannot("place_pass()"); }
static int api_setting(const char *key) { pc_cannot("setting()"); return 0; }
static void api_file_sound(const char *f) { pc_cannot("file_sound()"); }
static void api_music(const char *f) { pc_cannot("music()"); }
static void api_music_duck(int k) { pc_cannot("music_duck()"); }
static void api_game_show(const char *n) { pc_cannot("game_show()"); }
static void api_hold_ball(int on) { pc_cannot("hold_ball()"); }
static void api_flippers(int on) { pc_cannot("flippers()"); }
static int api_played(const char *n) { pc_cannot("played()"); return 0; }

/* %d %i %u %x %X %c %s %f %%, with l, ll, a width, 0, - and .n */
static const char *api_text(const char *fmt, ...)
{
    char *t = pc_ring(), *p = t, *e = t + PC_TEXT - 1;
    va_list ap;
    __builtin_va_start(ap, fmt);
    for (; fmt && *fmt && p < e; fmt++) {
        char d[32], sign = 0, pad = ' ';
        const char *s = d;
        int left = 0, width = 0, prec = -1, l = 0, n = 0, k;
        u64 v = 0, r;
        if (*fmt != '%') {
            *p++ = *fmt;
            continue;
        }
        for (fmt++; *fmt == '-' || *fmt == '0' || *fmt == ' ' || *fmt == '+'; fmt++) {
            if (*fmt == '-')
                left = 1;
            else if (*fmt == '0')
                pad = '0';
            else
                sign = *fmt;
        }
        for (; *fmt >= '0' && *fmt <= '9'; fmt++)
            width = width * 10 + *fmt - '0';
        if (*fmt == '.')
            for (prec = 0, fmt++; *fmt >= '0' && *fmt <= '9'; fmt++)
                prec = prec * 10 + *fmt - '0';
        for (; *fmt == 'l' || *fmt == 'h' || *fmt == 'z'; fmt++)
            l += *fmt == 'l';
        if (!*fmt)
            break;
        if (*fmt == 'd' || *fmt == 'i') {
            s64 x = l > 1 ? __builtin_va_arg(ap, s64) : __builtin_va_arg(ap, int);
            sign = x < 0 ? '-' : sign;
            v = mag(x);
        } else if (*fmt == 'u' || *fmt == 'x' || *fmt == 'X') {
            v = l > 1 ? __builtin_va_arg(ap, u64) : __builtin_va_arg(ap, u32);
            sign = 0;
        } else if (*fmt == 'f') {
            union { double f; u64 u; } x;
            u32 frac = 0, ten = 1;
            int ex, sh;
            u64 m;
            x.f = __builtin_va_arg(ap, double);
            sign = x.u >> 63 ? '-' : sign;
            ex = (int)(x.u >> 52 & 2047) - 1023;
            m = (x.u & ((1ull << 52) - 1)) | 1ull << 52;
            prec = prec < 0 ? 6 : prec > 6 ? 6 : prec;
            for (k = 0; k < prec; k++)
                ten *= 10;
            sh = 52 - ex;                           /* bits after the point */
            if (sh <= 0) {
                v = sh < -10 ? 0 : m << -sh;
            } else {
                v = sh > 52 ? 0 : m >> sh;
                m = sh > 63 ? 0 : m & ((1ull << sh) - 1);
                frac = (u32)(sh >= 32 ? sh > 63 ? 0 : m >> (sh - 32) : m << (32 - sh));
            }
            m = (u64)frac * ten + 0x80000000u;
            frac = (u32)(m >> 32);
            if (frac >= ten) {
                frac -= ten;
                v++;
            }
            for (k = 0; k < prec; k++) {
                d[31 - n++] = (char)('0' + frac % 10);
                frac /= 10;
            }
            if (prec)
                d[31 - n++] = '.';
        }
        if (*fmt == 's' || *fmt == 'c' || *fmt == '%') {
            sign = 0;
            pad = ' ';
            if (*fmt == 's') {
                s = __builtin_va_arg(ap, const char *);
                s = s ? s : "(null)";
                while (s[n] && (prec < 0 || n < prec))
                    n++;
            } else {
                d[0] = *fmt == 'c' ? (char)__builtin_va_arg(ap, int) : '%';
                n = 1;
            }
        } else if (*fmt == 'd' || *fmt == 'i' || *fmt == 'u' || *fmt == 'x' || *fmt == 'X' || *fmt == 'f') {
            u32 base = *fmt == 'x' || *fmt == 'X' ? 16 : 10;
            do {
                v = divmod(v, base, &r);
                d[31 - n++] = (char)(r < 10 ? '0' + r : (*fmt == 'X' ? 'A' : 'a') + r - 10);
            } while (v && n < 32);
            s = d + 32 - n;
        } else {
            continue;
        }
        k = width - n - (sign != 0);
        if (sign && pad == '0' && p < e)
            *p++ = sign;
        for (; !left && k > 0 && p < e; k--)
            *p++ = pad;
        if (sign && pad != '0' && p < e)
            *p++ = sign;
        for (; n > 0 && p < e; n--)
            *p++ = *s++;
        for (; left && k > 0 && p < e; k--)
            *p++ = ' ';
    }
    __builtin_va_end(ap);
    *p = 0;
    return t;
}

static const pad_api pc_api = {
    .score = api_score, .total = api_total, .hits = api_hits, .seconds_left = api_seconds_left, .set_seconds = api_set_seconds,
    .add_seconds = api_add_seconds, .ms = api_ms, .now = api_now, .div = api_div, .mod = api_mod, .start = api_start,
    .end = api_end, .running = api_running, .can_start = api_can_start, .start_mode = api_start_mode, .end_mode = api_end_mode,
    .place_pass = api_place_pass, .setting = api_setting, .title = api_title, .words = api_words, .hud = api_hud,
    .award = api_award, .progress = api_progress, .text = api_text, .sound = api_sound, .file_sound = api_file_sound,
    .music = api_music, .game_sounds = api_game_sounds, .music_duck = api_music_duck, .lamp = api_lamp,
    .lamp_fade = api_lamp_fade, .lamp_off = api_lamp_off, .lights = api_lights, .game_show = api_game_show, .coil = api_coil,
    .multiball = api_multiball, .ball_save = api_ball_save, .hold_ball = api_hold_ball, .flippers = api_flippers,
    .balls = api_balls, .player = api_player, .played = api_played, .saved_get = api_saved_get, .saved_put = api_saved_put,
    .log = api_log};

/* ------------------------------------------------------------------ into a mode's code */
static void pc_off(int i, const char *why)
{
    PG->off[i] = 1;
    lb_mode(i);
    lb_s("its code ");
    lb_s(pc_sec()->e[i].file);
    lb_s(".c is switched off until the next power-up: ");
    lb_s(why);
    lb_s(". The mode goes on by its form");
    lb_end();
}

static void pc_bad(int i, const char *fn, int why)
{
    static const char *const say_[] = {"", "it used a NULL or a bad address", "it divided by 0", "it went past the end of an array",
                                       "it ran out of stack (a function that calls itself?)"};
    if (why == PC_STALL) {
        pc_lb(i);
        lb_s(fn);
        lb_s("() did not return");
        lb_end();
        pc_off(i, "a function did not return after half a second");
        return;
    }
    PG->faults[i]++;
    pc_lb(i);
    lb_s(fn);
    lb_s("() failed: ");
    lb_s(say_[why]);
    lb_end();
    if (PG->faults[i] >= PC_MAX_FAULTS)
        pc_off(i, "it failed 5 times");
}

static void pc_enter(struct pc_frame *f, int i)
{
    f->prev = PG->fr;
    f->i = i;
    f->t0 = GAME_millis;
    PG->fr = f;
    MARK.in = (u8)(i + 1);
}

static void pc_leave(struct pc_frame *f)
{
    PG->fr = f->prev;
    MARK.in = (u8)(f->prev ? f->prev->i + 1 : 0);
}

#define PC_CALL(i_, fn_, CALL) do { \
    struct pc_frame f_; \
    int why_; \
    pc_enter(&f_, i_); \
    why_ = pc_setjmp(f_.jb); \
    if (!why_) { \
        CALL; \
    } \
    pc_leave(&f_); \
    if (why_) \
        pc_bad(i_, fn_, why_); \
} while (0)

static void __attribute__((noinline)) pc_start(int i)
{
    const struct pc_ent *c = pc_of(i);
    if (c && c->start)
        PC_CALL(i, "start", c->start(&pc_api));
}

static void __attribute__((noinline)) pc_end(int i, const char *why)
{
    const struct pc_ent *c = pc_of(i);
    char *t;
    int k;
    if (!c || !c->end)
        return;
    t = pc_ring();
    why = why ? why : "completed";
    for (k = 0; why[k] && why[k] != ')' && k < PC_TEXT - 1; k++)
        t[k] = why[k];
    t[k] = 0;
    PC_CALL(i, "end", c->end(&pc_api, t));
}

/* the mode's own number of a switch of the game's, or -1 */
static int pc_sw(int i, int sw)
{
    struct bmode *b = BM(i);
    int k;
    for (k = 0; k < b->nsw; k++)
        if (b->sw_id[k] == sw)
            return k;
    return -1;
}

static void __attribute__((noinline)) pc_scored(int i, int sw)
{
    const struct pc_ent *c = pc_of(i);
    if (c && c->scored)
        PC_CALL(i, "scored", c->scored(&pc_api, pc_name(BM(i)->sw_name, BM(i)->nsw, pc_sw(i, sw))));
}

/* a switch while the mode runs, before its form scores it: 1 its code took it */
static int __attribute__((noinline)) pc_shot(int i, int sw)
{
    const struct pc_ent *c = pc_of(i);
    volatile int took = 0;
    int k;
    if (!pc_is(i) || !BM(i) || (k = pc_sw(i, sw)) < 0)
        return 0;
    BM(i)->hits[k]++;
    if (c && c->shot)
        PC_CALL(i, "shot", took = c->shot(&pc_api, pc_name(BM(i)->sw_name, BM(i)->nsw, k)));
    return took != 0;
}

static void __attribute__((noinline)) pc_idle(int i, int sw)
{
    const struct pc_ent *c = pc_of(i);
    int k;
    if (c && c->idle && (k = pc_sw(i, sw)) >= 0)
        PC_CALL(i, "idle", c->idle(&pc_api, pc_name(BM(i)->sw_name, BM(i)->nsw, k)));
}

static void __attribute__((noinline)) pc_ball(int i, const char *what)
{
    const struct pc_ent *c = pc_of(i);
    if (c && c->ball)
        PC_CALL(i, "ball", c->ball(&pc_api, what));
}

/* ten times a second; the game says that a mode of its own runs, not which */
static void __attribute__((noinline)) pc_tick(u32 now, int in_game)
{
    int i, gm;
    if (!PG || !PG->any || (int)(now - PG->next) < 0)
        return;
    PG->next = now + 100;
    gm = in_game && game_mode_on();
    for (i = 0; i < D.count; i++) {
        const struct pc_ent *c = pc_of(i);
        if (!c)
            continue;
        if (gm != PG->gm_was && c->game_mode)
            PC_CALL(i, "game_mode", c->game_mode(&pc_api, "", gm));
        if (in_game && c->always && pc_of(i))
            PC_CALL(i, "always", c->always(&pc_api));
        if (c->tick && R.m[i].running && !R.m[i].carry && pc_of(i))
            PC_CALL(i, "tick", c->tick(&pc_api));
    }
    PG->gm_was = (u8)gm;
}

/* blk_load's end: each mode's variables get their first values */
static void pc_load(void)
{
    const struct pc_sec *x = pc_sec();
    int i, in = MARK.magic == CODE_MARK ? MARK.in : 0;
    u32 off = MARK.magic == CODE_MARK ? MARK.off : 0;
    PG = 0;
    if (!x || !BK.any)
        return;
    BK.err = 0;
    PG = (struct pc_glob *)alloc(sizeof *PG);
    if (PG) {
        PG->saved = (struct pc_saved *)alloc(PC_SAVED * sizeof(struct pc_saved) + 4);
        PG->ring = (char *)alloc(PC_RING * PC_TEXT);
        if (((u32)PG->saved & 7) != 0)
            PG->saved = (struct pc_saved *)((u32)PG->saved + 4);
    }
    MARK.magic = CODE_MARK;
    MARK.in = 0;
    if (in && in <= MAX_MODES)
        off |= 1u << (in - 1);
    MARK.off = off;
    for (i = 0; i < D.count; i++) {
        const struct pc_ent *c = &x->e[i];
        if (!c->file[0] || !BM(i))
            continue;
        if (!PG || BK.err || !(PG->shows[i] = (u8 *)alloc(B_SHOWS * (PC_SHOW_LAMPS + 32)))) {
            lb_mode(i);
            lb_s("FAIL - its code is left out: the modes need more memory than the game has free");
            lb_end();
            continue;
        }
        memcpy(c->at, c->src, c->ndata);
        memset(c->at + c->ndata, 0, c->nbss);
        PG->any = 1;
        if (off >> i & 1) {
            pc_off(i, "it was running when the game stopped");
            continue;
        }
        lb_mode(i);
        lb_s("its code ");
        lb_s(c->file);
        lb_s(".c is loaded");
        lb_end();
    }
}
