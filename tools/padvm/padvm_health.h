/* padvm_health.h - PAD-1796: health counts and crash records for a runtime that sits on a FAST board's serial link
 * (Barrels of Fun: padvm_fast.c).  Included after padvm_play.h; the runtime calls ph_in() with every chunk the
 * board sent, ph_out() with every chunk the game wrote to it (each with its fd), and ph_init() once its folder is known.
 *
 * What it counts, from the FAST lines themselves (the same reading as tools/bof_emu/bofvpx.py's driver model):
 *   switches   -L:<n> active, /L:<n> inactive: an edge is a change of level.  The level before a switch's first
 *              line is the SA: reply's (physical bits, turned over where the game's SL:<n>,2 reverses it).  Only
 *              the Neuron's own port counts (the one that answered SA:): a BICS board's -L:0 is its own index.
 *   drivers    TL:<d>,1 a pulse; TL:<d>,3 held on (counted when it was not on); TL:<d>,0 back to its rule (auto),
 *              TL:<d>,2 off.  DL:<d>,<trigger>,<switch>,... arms a rule on <switch> (auto, unless trigger has 0x80);
 *              the board fires a rule itself when its switch goes active: counted as a rule fire.
 * Pinball Brothers' own I/O board (padvm_pbio.c: Alien, ABBA, Queen) speaks binary frames instead
 * (tools/pbio_emu/pbioboard.py has the protocol); ph_any_in()/ph_any_out() tell the two apart by the game's first
 * write (0xA0..0xBF: a frame) and read the frames the way pbioboard.py's board does:
 *   switches   0x54 0x31 <sw> <1|0> a change; 0x53 0x33 <1|0> answers the game's read-switch request (0x53 <sw>), in
 *              order: the switch's level before its first change.
 *   coils      0x4E <coil> .. <mode>: mode 7 held on, any other but 0 a pulse; 0x4A <coil> held on (each request
 *              counts, as the board counts it); 0x57 <sw> <coil> <coil> a rule (0xFF none): the board fires the rule's
 *              coils itself when <sw> is made, counted as rule fires.
 * Spooky's boards (tools/spooky_emu/modes/unity/padunity.c, the Unity titles) go through ph_spk_out()/ph_spk_in(),
 * read the way the rig's boards (tools/spooky_emu/spkwarden.py, spkpinotaur.py) count:
 *   Warden (Scooby-Doo, Beetlejuice, Texas Chainsaw, Evil Dead): game -> board 0x3E <op> <args>, a fixed arg count
 *     per op (ph_warden_args); board -> game 0x3C <op> ..: 0x01 <sw> made, 0x00 <sw> open, 0x98 <sw> <0|1> the
 *     answer to get_switch_state (the level before a switch's first change).  Coils: pulses 132 133 148 149 166;
 *     held on 129 186 187, 191 (for <ms>) and 131 with a power when not held already (131 with 0 and 130 let go).
 *     Rules: 146 <sw> <coil> <delay> fires <coil> when <sw> is made (147 clears them); 144 <button> <high> .. fires
 *     <high> when the button is pressed (142 clears them).
 *   Pinotaur (Halloween, Ultraman): game -> board 0x3C <op> <0x81 + 2n> <n args>; board -> game 0x3E <op> and a
 *     fixed size per op: 0x59 <0x80 | sw> made, <sw> open (0x7F nothing), 0x58 <sw> <0|1> the answer to 88.
 *     Coils: 23 a pulse; 18 <coil> <on> held on when not already (on 0 and 22 let go).  Rules: 91 <sw> <coil> ..
 *     (92 clears it); 30 <button> <coils> fires its first coil.
 * Files, in the runtime's folder: pad_health.log (rewritten every 60 s: [health], [sw], [coil] lines) and
 * pad_crash.log ([start] each run, [crash] each fatal signal: who sent it, where, the last switch edges).
 * The game (Godot) sets its own crash handler as it starts: every 2 s ours is put back in front, and chains to it.
 * Mono (the Unity titles) turns a fault in managed code into an exception and its handler returns: with
 * ph_handled_ok set, a fault the game's handler returns from is no crash and its record is taken back out. */
#include <execinfo.h>
#include <signal.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <ucontext.h>

#define PH_NSW 256
#define PH_NDRV 256
#define PH_EVERY_S 60
#define PH_CRASH_ROT (256L * 1024)

static pthread_mutex_t ph_mx = PTHREAD_MUTEX_INITIALIZER;
static char ph_path[700], ph_crash_path[700], ph_prog[64] = "?";
static double ph_t0 = -1, ph_last_write;
static unsigned char ph_lv[PH_NSW], ph_seen[PH_NSW], ph_sa[PH_NSW], ph_rev[PH_NSW];
static int ph_net_fd = -1, ph_in_fd = -1, ph_out_fd = -1;
static uint32_t ph_on[PH_NSW], ph_off[PH_NSW];
static double ph_sw_t[PH_NSW];
static int ph_rule_sw[PH_NDRV];                  /* the switch of the driver's rule, -1 none */
static unsigned char ph_ctl[PH_NDRV];            /* 0 off, 1 auto (its rule), 2 held on */
static uint32_t ph_pulses[PH_NDRV], ph_holds[PH_NDRV], ph_rules[PH_NDRV];
static double ph_drv_t[PH_NDRV];
static unsigned long ph_sw_total, ph_fire_total;
static int ph_starts, ph_old_crashes, ph_crashes;
static struct { double t; short sw; char on; } ph_last[16];
static char ph_in_carry[64], ph_out_carry[160];
static size_t ph_in_n, ph_out_n;
static int ph_kind;                              /* 0 not known yet, 1 FAST lines, 2 Pinball Brothers frames */
static unsigned char ph_pb_rule[PH_NSW][2];      /* a switch's rule coils, 0xFF none */
static unsigned char ph_pb_q[128];               /* read-switch requests not answered yet */
static unsigned ph_pb_qh, ph_pb_qt;
static struct { int fd, lng; size_t need, pos; unsigned char f[16]; } ph_pb_rx[2] = { { -1 }, { -1 } };
static int ph_handled_ok;                       /* Mono: a fault its handler returns from is no crash */

static int ph_hex(const char *s, size_t n, int *ok)
{
    int v = 0, any = 0;
    for (size_t i = 0; i < n; i++) {
        char c = s[i];
        if (c == ' ') continue;
        int d = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
        if (d < 0) { *ok = 0; return 0; }
        v = v * 16 + d; any = 1;
    }
    *ok = any;
    return v;
}

static double ph_up(void) { return ph_t0 >= 0 ? now_s() - ph_t0 : 0; }

static void (*ph_edge_also)(int sw, int on);     /* PAD-2376: each edge, for the input trace (pbtrace.h) */
/* a switch's level: its last line's, else as the board reported it before any */
__attribute__((unused)) static int ph_level(int sw)
{
    return sw < 0 || sw >= PH_NSW ? 0 : ph_seen[sw] ? ph_lv[sw] : ph_sa[sw] ^ ph_rev[sw];
}

static void ph_switch(int sw, int on)
{
    if (sw < 0 || sw >= PH_NSW) return;
    if (!ph_seen[sw]) { ph_seen[sw] = 1; ph_lv[sw] = ph_sa[sw] ^ ph_rev[sw]; }
    if (ph_lv[sw] == on) return;
    double t = ph_up();
    ph_lv[sw] = (unsigned char)on;
    if (ph_edge_also) ph_edge_also(sw, on);
    if (on) ph_on[sw]++; else ph_off[sw]++;
    ph_sw_t[sw] = t;
    ph_last[ph_sw_total % 16].t = t; ph_last[ph_sw_total % 16].sw = (short)sw; ph_last[ph_sw_total % 16].on = (char)on;
    ph_sw_total++;
    if (on)
        for (int d = 0; d < PH_NDRV; d++)
            if (ph_ctl[d] == 1 && ph_rule_sw[d] == sw) { ph_rules[d]++; ph_drv_t[d] = t; ph_fire_total++; }
    if (on)
        for (int k = 0; k < 2; k++) {
            int c = ph_pb_rule[sw][k];
            if (c != 0xFF) { ph_rules[c]++; ph_drv_t[c] = t; ph_fire_total++; }
        }
}

static void ph_driver_line(char kind, const char *a, size_t n)
{
    const char *c1 = memchr(a, ',', n);
    if (!c1) return;
    int ok, d = ph_hex(a, (size_t)(c1 - a), &ok);
    if (!ok || d < 0 || d >= PH_NDRV) return;
    const char *e = a + n, *c2 = memchr(c1 + 1, ',', (size_t)(e - c1 - 1));
    if (kind == 'D') {                          /* DL:<d>,<trigger>,<switch>,... */
        int ok1, trig = ph_hex(c1 + 1, (size_t)((c2 ? c2 : e) - c1 - 1), &ok1), ok2 = 0, sw = -1;
        if (c2) {
            const char *c3 = memchr(c2 + 1, ',', (size_t)(e - c2 - 1));
            sw = ph_hex(c2 + 1, (size_t)((c3 ? c3 : e) - c2 - 1), &ok2);
        }
        if (!ok1) return;
        ph_rule_sw[d] = ok2 ? sw : -1;
        if (ph_ctl[d] != 2) ph_ctl[d] = trig & 0x80 ? 0 : 1;
        return;
    }
    int okc, c = ph_hex(c1 + 1, (size_t)((c2 ? c2 : e) - c1 - 1), &okc);
    if (!okc) return;
    double t = ph_up();
    if (c == 0) ph_ctl[d] = 1;
    else if (c == 1) { ph_pulses[d]++; ph_drv_t[d] = t; ph_fire_total++; }
    else if (c == 2) ph_ctl[d] = 0;
    else if (c == 3) { if (ph_ctl[d] != 2) { ph_holds[d]++; ph_drv_t[d] = t; ph_fire_total++; } ph_ctl[d] = 2; }
}

/* one '\r'-ended line; a line split over two reads is put together first */
static void ph_line(int in, int fd, const char *s, size_t L)
{
    if (in && L > 3 && !memcmp(s, "SA:", 3)) {          /* SA:<count>,<bytes>: every switch's physical level */
        const char *c = memchr(s, ',', L);
        if (!c) return;
        ph_net_fd = fd;
        size_t k = (size_t)(c + 1 - s);
        for (int b = 0; k + 1 < L && b * 8 < PH_NSW; b++, k += 2) {
            int ok, v = ph_hex(s + k, 2, &ok);
            if (!ok) break;
            for (int bit = 0; bit < 8; bit++) ph_sa[b * 8 + bit] = (unsigned char)((v >> bit) & 1);
        }
        return;
    }
    if (in && fd != ph_net_fd) return;
    if (!in && L > 3 && !memcmp(s, "SL:", 3)) {          /* SL:<n>,<mode>: mode 2 reverses the switch */
        const char *c = memchr(s, ',', L);
        int ok, sw = c ? ph_hex(s + 3, (size_t)(c - s - 3), &ok) : -1;
        if (c && ok && sw >= 0 && sw < PH_NSW) {
            const char *c2 = memchr(c + 1, ',', (size_t)(s + L - c - 1));
            int ok2, m = ph_hex(c + 1, (size_t)((c2 ? c2 : s + L) - c - 1), &ok2);
            if (ok2) ph_rev[sw] = m == 2;
        }
        return;
    }
    if (in) {
        if (L >= 4 && (s[0] == '-' || s[0] == '/') && s[1] == 'L' && s[2] == ':') {
            int ok, sw = ph_hex(s + 3, L - 3, &ok);
            if (ok) ph_switch(sw, s[0] == '-');
        }
    } else if (L > 3 && s[1] == 'L' && s[2] == ':' && (s[0] == 'D' || s[0] == 'T'))
        ph_driver_line(s[0], s + 3, L - 3);
}

static void ph_scan(int in, int fd, const char *b, size_t n)
{
    char *carry = in ? ph_in_carry : ph_out_carry;
    size_t cap = in ? sizeof ph_in_carry : sizeof ph_out_carry, *cn = in ? &ph_in_n : &ph_out_n;
    int *cfd = in ? &ph_in_fd : &ph_out_fd;
    pthread_mutex_lock(&ph_mx);
    if (*cfd != fd) { *cn = 0; *cfd = fd; }           /* a part line is only ever carried on its own port */
    size_t i = 0;
    while (i < n) {
        size_t j = i;
        while (j < n && b[j] != '\r' && b[j] != '\n') j++;   /* \n too: Predator's lines come through fgets */
        if (j >= n) {                                   /* not ended here: kept for the next chunk */
            size_t k = n - i;
            if (*cn + k <= cap) { memcpy(carry + *cn, b + i, k); *cn += k; } else *cn = 0;
            break;
        }
        if (*cn) {
            size_t k = j - i;
            if (*cn + k <= cap) { memcpy(carry + *cn, b + i, k); ph_line(in, fd, carry, *cn + k); }
            *cn = 0;
        } else ph_line(in, fd, b + i, j - i);
        i = j + 1;
    }
    pthread_mutex_unlock(&ph_mx);
}

static void ph_in(int fd, const void *b, long n) { if (ph_t0 >= 0 && n > 0) ph_scan(1, fd, (const char *)b, (size_t)n); }
static void ph_out(int fd, const void *b, size_t n) { if (ph_t0 >= 0 && n > 0) ph_scan(0, fd, (const char *)b, n); }

/* a whole Pinball Brothers board frame (f: its first bytes, up to 16; n: its length) */
static void ph_pb_frame(int in, const unsigned char *f, size_t n)
{
    size_t got = n < sizeof ph_pb_rx[0].f ? n : sizeof ph_pb_rx[0].f;
    if (in) {
        if (n == 4 && f[1] == 0x31) ph_switch(f[2], f[3] ? 1 : 0);
        else if (n == 3 && f[0] == 0x53 && f[1] == 0x33 && ph_pb_qh != ph_pb_qt) {
            int sw = ph_pb_q[ph_pb_qt++ % sizeof ph_pb_q];
            ph_seen[sw] = 1; ph_lv[sw] = f[2] ? 1 : 0;     /* the level as it is now: no edge */
        }
        return;
    }
    size_t s = (f[0] & 0x1F) == 0 ? 3 : 2;                   /* the long form: 0xA0 <op> <len> <args> */
    if (got <= s) return;
    const unsigned char *a = f + s;
    size_t na = got - s;
    unsigned char op = f[1];
    double t = ph_up();
    if (op == 0x53) {
        if (ph_pb_qh - ph_pb_qt < sizeof ph_pb_q) ph_pb_q[ph_pb_qh++ % sizeof ph_pb_q] = a[0];
    } else if (op == 0x4E || op == 0x4A) {
        int mode = op == 0x4A ? 7 : na > 6 ? a[6] : 0;
        if (mode == 7) ph_holds[a[0]]++;
        else if (mode) ph_pulses[a[0]]++;
        else return;
        ph_drv_t[a[0]] = t; ph_fire_total++;
    } else if (op == 0x57) {
        for (int k = 0; k < 2; k++) {
            int c = (size_t)(1 + k) < na ? a[1 + k] : 0xFF;
            ph_pb_rule[a[0]][k] = (unsigned char)c;
            if (c != 0xFF) ph_rule_sw[c] = a[0];
        }
    }
}

/* Pinball Brothers frames walked across chunks: board -> game 0x50|len, game -> board 0xA0|len (len 0: in byte 2) */
static void ph_pb_scan(int in, int fd, const unsigned char *b, size_t n)
{
    pthread_mutex_lock(&ph_mx);
    __typeof__(ph_pb_rx[0]) *r = &ph_pb_rx[in];
    if (r->fd != fd) { r->fd = fd; r->need = 0; }
    for (size_t i = 0; i < n; i++) {
        unsigned char c = b[i];
        if (!r->need) {
            if (in ? (c & 0xF0) != 0x50 : (c & 0xE0) != 0xA0) continue;
            r->need = in ? (c & 0x0F) : (c & 0x1F);
            r->lng = !in && r->need == 0;
            if (r->lng) r->need = 3;
            else if (r->need < 2) { r->need = 0; continue; }
            r->pos = 0;
        }
        if (r->pos < sizeof r->f) r->f[r->pos] = c;
        r->pos++;
        if (r->lng && r->pos == 3) {
            r->lng = 0;
            if (c < 3) { r->need = 0; continue; }
            r->need = c;
        }
        if (r->pos >= r->need) { ph_pb_frame(in, r->f, r->pos); r->need = 0; }
    }
    pthread_mutex_unlock(&ph_mx);
}

/* a runtime that may sit on either board (padvm_pbio.c): the game's first write says which */
__attribute__((unused)) static void ph_any_out(int fd, const void *b, size_t n)
{
    if (ph_t0 < 0 || n == 0) return;
    if (!ph_kind) ph_kind = (((const unsigned char *)b)[0] & 0xE0) == 0xA0 ? 2 : 1;
    if (ph_kind == 2) ph_pb_scan(0, fd, (const unsigned char *)b, n); else ph_out(fd, b, n);
}

__attribute__((unused)) static void ph_any_in(int fd, const void *b, long n)
{
    if (ph_t0 < 0 || n <= 0 || !ph_kind) return;
    if (ph_kind == 2) ph_pb_scan(1, fd, (const unsigned char *)b, (size_t)n); else ph_in(fd, b, n);
}

/* Spooky's Warden: the arg count of each op the game sends (the rig's spkwarden.py ARGS); padgate.c frames with it */
static const signed char ph_warden_args[256] = {
    [128] = 2, [129] = 1, [130] = 1, [131] = 2, [132] = 2, [133] = 1, [136] = 1, [137] = 0, [138] = 0,
    [139] = 0, [140] = 0, [142] = 0, [143] = 5, [144] = 4, [145] = 0, [146] = 3, [147] = 0, [148] = 2,
    [149] = 3, [150] = 0, [151] = 0, [152] = 1, [153] = 2, [154] = 2, [155] = 1, [156] = 1, [157] = 3,
    [159] = 2, [160] = 3, [161] = 2, [163] = 2, [164] = 2, [165] = 2, [166] = 3, [167] = 3, [168] = 1,
    [169] = 1, [170] = 1, [171] = 4, [172] = 1, [173] = 4, [174] = 1, [175] = 3, [176] = 2, [177] = 3,
    [178] = 2, [179] = 2, [180] = 3, [181] = 2, [182] = 4, [183] = 4, [184] = 3, [185] = 3, [186] = 1,
    [187] = 1, [188] = 1, [189] = 2, [190] = 1, [191] = 3, [192] = 3, [193] = 3, [194] = 4, [195] = 4,
    [196] = 3, [197] = 3, [198] = 5, [199] = 5, [200] = 1, [201] = 0, [205] = 1, [206] = 1, [207] = 1,
    [208] = 4, [209] = 4, [210] = 4, [211] = 0, [212] = 0, [213] = 0, [214] = 0, [215] = 0, [216] = 0,
    [217] = 0, [218] = 5, [219] = 5, [224] = 6,
};
static int ph_warden_known(unsigned op)
{
    return op >= 128 && op < 256 && (ph_warden_args[op] > 0 || op == 137 || op == 138 || op == 139 || op == 140 ||
           op == 142 || op == 145 || op == 147 || op == 150 || op == 151 || op == 201 || (op >= 211 && op <= 217));
}

static double ph_spk_until[PH_NDRV];             /* a coil held on: until when (s up); 0 not held */
static struct { int fd, z; size_t need, pos; unsigned char f[40]; } ph_spk_rx[2] = { { -1, 0 }, { -1, 0 } };

static int ph_spk_held(int c, double t) { return ph_spk_until[c] > t; }
static void ph_spk_hold(int c, double t, double until)
{
    ph_holds[c]++; ph_drv_t[c] = t; ph_fire_total++;
    ph_spk_until[c] = until;
}

/* one whole message: kind 3 Warden, 4 Pinotaur */
static void ph_spk_msg(int in, const unsigned char *f, size_t n)
{
    unsigned op = f[1];
    if (in) {
        if (ph_kind == 3 && op <= 1 && n >= 3) ph_switch(f[2], (int)op);
        else if (ph_kind == 4 && op == 0x59 && n >= 3 && f[2] != 0x7F) ph_switch(f[2] & 0x7F, f[2] >> 7);
        else if (((ph_kind == 3 && op == 0x98) || (ph_kind == 4 && op == 0x58)) && n >= 4) {
            ph_seen[f[2]] = 1; ph_lv[f[2]] = f[3] ? 1 : 0;           /* the level as it is now: no edge */
        }
        return;
    }
    const unsigned char *a = f + (ph_kind == 3 ? 2 : 3);
    size_t na = n - (ph_kind == 3 ? 2 : 3);
    double t = ph_up(), forever = 1e18;
    if (!na) {
        if (ph_kind == 3 && op == 147) for (int s = 0; s < PH_NSW; s++) ph_pb_rule[s][0] = 0xFF;
        if (ph_kind == 3 && op == 142) for (int s = 0; s < PH_NSW; s++) ph_pb_rule[s][1] = 0xFF;
        return;
    }
    int c = a[0];
    if (ph_kind == 3) {
        if (op == 132 || op == 133 || op == 148 || op == 149 || op == 166) { ph_pulses[c]++; ph_drv_t[c] = t; ph_fire_total++; }
        else if (op == 129 || op == 186 || op == 187) ph_spk_hold(c, t, forever);
        else if (op == 191 && na >= 3) ph_spk_hold(c, t, t + (a[1] << 8 | a[2]) / 1000.0);
        else if (op == 130) ph_spk_until[c] = 0;
        else if (op == 131 && na >= 2) {
            if (!a[1]) ph_spk_until[c] = 0;
            else if (!ph_spk_held(c, t)) ph_spk_hold(c, t, forever);
        } else if (op == 146 && na >= 2) { ph_pb_rule[c][0] = a[1]; ph_rule_sw[a[1]] = c; }
        else if (op == 144 && na >= 2) { ph_pb_rule[c][1] = a[1]; ph_rule_sw[a[1]] = c; }
    } else {
        if (op == 23) { ph_pulses[c]++; ph_drv_t[c] = t; ph_fire_total++; }
        else if (op == 18 && na >= 2) {
            if (!a[1]) ph_spk_until[c] = 0;
            else if (!ph_spk_held(c, t)) ph_spk_hold(c, t, forever);
        } else if (op == 22) ph_spk_until[c] = 0;
        else if (op == 91 && na >= 2) { ph_pb_rule[c][0] = a[1]; ph_rule_sw[a[1]] = c; }
        else if (op == 92) ph_pb_rule[c][0] = 0xFF;
        else if (op == 30) {
            int h = 0xFF;
            for (size_t k = 1; k < 5 && k < na; k++) if (a[k] != 0xFF) { h = a[k]; break; }
            ph_pb_rule[c][1] = (unsigned char)h;
            if (h != 0xFF) ph_rule_sw[h] = c;
        }
    }
}

/* the size of a board -> game message from its op (0 not known); -1: up to its 0 byte */
static int ph_spk_in_len(unsigned op)
{
    if (ph_kind == 3) return op <= 1 ? 3 : op == 0x98 ? 4 : op == 0xA8 ? 7 : op == 0xD4 ? 3 : op == 0x96 || op == 0x97 ? -1 : 0;
    switch (op) {
    case 0x00: return 11; case 0x01: case 0x02: case 0x20: return 7; case 0x58: return 4; case 0x59: return 3;
    case 0x28: return 34; case 0x6F: case 0x0F: return 5; case 0x25: case 0x2B: return 2;
    }
    return 0;
}

/* messages walked across chunks */
static void ph_spk_scan(int in, int fd, const unsigned char *b, size_t n)
{
    pthread_mutex_lock(&ph_mx);
    __typeof__(ph_spk_rx[0]) *r = &ph_spk_rx[in];
    if (r->fd != fd) { r->fd = fd; r->need = 0; }
    unsigned char start = (ph_kind == 3) == !in ? 0x3E : 0x3C;   /* Warden: game 0x3E, board 0x3C; Pinotaur the other way */
    for (size_t i = 0; i < n; i++) {
        unsigned char c = b[i];
        if (!r->need) {
            if (c != start) continue;
            r->need = 2; r->pos = 0; r->z = 0;
        }
        if (r->pos < sizeof r->f) r->f[r->pos] = c;
        r->pos++;
        if (r->z) {
            if (!c) { ph_spk_msg(in, r->f, r->pos < sizeof r->f ? r->pos : sizeof r->f); r->need = 0; }
            continue;
        }
        if (r->pos == 2) {
            int L;
            if (in) L = ph_spk_in_len(c);
            else if (ph_kind == 3) L = ph_warden_known(c) ? 2 + ph_warden_args[c] : 0;
            else L = 3;                                            /* Pinotaur: the length byte comes next */
            if (!L) { r->need = 0; continue; }
            if (L < 0) { r->z = 1; continue; }
            r->need = (size_t)L;
        } else if (r->pos == 3 && !in && ph_kind == 4) {
            if (c < 0x81 || !(c & 1)) { r->need = 0; continue; }
            r->need = 3 + (size_t)(c - 0x81) / 2;
        }
        if (r->pos >= r->need) { ph_spk_msg(in, r->f, r->pos < sizeof r->f ? r->pos : sizeof r->f); r->need = 0; }
    }
    pthread_mutex_unlock(&ph_mx);
}

/* the game's bytes to its Spooky board: the first one says which board (0x3E Warden, 0x3C Pinotaur) */
__attribute__((unused)) static void ph_spk_out(int fd, const void *b, size_t n)
{
    if (ph_t0 < 0 || n == 0) return;
    unsigned char c = *(const unsigned char *)b;
    if (!ph_kind) { if (c == 0x3E) ph_kind = 3; else if (c == 0x3C) ph_kind = 4; else return; }
    if (ph_kind >= 3) ph_spk_scan(0, fd, (const unsigned char *)b, n);
}

__attribute__((unused)) static void ph_spk_in(int fd, const void *b, long n)
{
    if (ph_t0 < 0 || n <= 0 || ph_kind < 3) return;
    ph_spk_scan(1, fd, (const unsigned char *)b, (size_t)n);
}

static void ph_stamp(char *b, size_t n)
{
    time_t t = time(NULL); struct tm tm;
    if (localtime_r(&t, &tm)) strftime(b, n, "%Y-%m-%d %H:%M:%S", &tm); else snprintf(b, n, "?");
}

static void ph_write(void)
{
    if (!ph_path[0]) return;
    char tmp[720]; snprintf(tmp, sizeof tmp, "%s.new", ph_path);
    FILE *f = fopen(tmp, "w");
    if (!f) return;
    struct rusage ru; double cpu = 0; long rss = 0;
    if (getrusage(RUSAGE_SELF, &ru) == 0) {
        cpu = ru.ru_utime.tv_sec + ru.ru_stime.tv_sec + (ru.ru_utime.tv_usec + ru.ru_stime.tv_usec) / 1e6;
        rss = ru.ru_maxrss;
    }
    char st[32]; ph_stamp(st, sizeof st);
    fprintf(f, "[health] %s %s pid %d, up %.0f s, switch edges %lu, coil fires %lu, starts %d, crashes %d (this run %d), "
               "cpu %.1f s, max rss %ld kB\n", st, ph_prog, (int)getpid(), ph_up(), ph_sw_total, ph_fire_total, ph_starts,
            ph_old_crashes + ph_crashes, ph_crashes, cpu, rss);
    for (int i = 0; i < PH_NSW; i++)
        if (ph_on[i] || ph_off[i])
            fprintf(f, "[sw] %d on %u off %u last %.0f ms\n", i, ph_on[i], ph_off[i], ph_sw_t[i] * 1000);
    for (int d = 0; d < PH_NDRV; d++)
        if (ph_pulses[d] || ph_holds[d] || ph_rules[d])
            fprintf(f, "[coil] %X pulses %u holds %u rule fires %u (switch %d) last %.0f ms\n", d, ph_pulses[d],
                    ph_holds[d], ph_rules[d], ph_rule_sw[d], ph_drv_t[d] * 1000);
    fclose(f);
    rename(tmp, ph_path);
    ph_last_write = now_s();
}

static const char *ph_signame(int sig)
{
    switch (sig) {
    case SIGSEGV: return "SIGSEGV"; case SIGBUS: return "SIGBUS"; case SIGILL: return "SIGILL";
    case SIGFPE: return "SIGFPE"; case SIGABRT: return "SIGABRT";
    }
    return "a signal";
}

static struct sigaction ph_game_sa[32];
static const int ph_sigs[] = { SIGSEGV, SIGBUS, SIGILL, SIGFPE, SIGABRT };

static void ph_crash_rec(int sig, const siginfo_t *si, const void *pc)
{
    ph_crashes++;
    FILE *f = ph_crash_path[0] ? fopen(ph_crash_path, "a") : NULL;
    if (!f) return;
    char st[32]; ph_stamp(st, sizeof st);
    fprintf(f, "[crash] %s %s pid %d: %s, up %.0f s\n", st, ph_prog, (int)getpid(), ph_signame(sig), ph_up());
    int sent = si && si->si_code <= 0, self = sent && si->si_pid == getpid();
    Dl_info di;
    if (self) fprintf(f, "  the game stopped itself on purpose (abort or a failed check)\n");
    else if (sent) fprintf(f, "  sent by another program, pid %d\n", (int)si->si_pid);
    else if (pc && dladdr(pc, &di) && di.dli_fname)
        fprintf(f, "  a fault in the game: address %p, at %p (%s, %s+%#lx)\n", si ? si->si_addr : NULL, pc,
                strrchr(di.dli_fname, '/') ? strrchr(di.dli_fname, '/') + 1 : di.dli_fname, di.dli_sname ? di.dli_sname : "?",
                (unsigned long)((const char *)pc - (const char *)(di.dli_saddr ? di.dli_saddr : di.dli_fbase)));
    else fprintf(f, "  a fault in the game: address %p, at %p\n", si ? si->si_addr : NULL, pc);
    fprintf(f, "  last switch edges:");
    unsigned long k = ph_sw_total > 16 ? ph_sw_total - 16 : 0;
    for (; k < ph_sw_total; k++)
        fprintf(f, " %.0f %c%d", ph_last[k % 16].t * 1000, ph_last[k % 16].on ? '+' : '-', ph_last[k % 16].sw);
    fprintf(f, "\n");
    fclose(f);
    ph_write();
}

static void ph_on_crash(int sig, siginfo_t *si, void *uc)
{
    const void *pc = NULL;
#if defined(__x86_64__)
    if (uc) pc = (const void *)((ucontext_t *)uc)->uc_mcontext.gregs[REG_RIP];
#endif
    struct stat before;
    int took_back = ph_handled_ok && !(si && si->si_code <= 0) && stat(ph_crash_path, &before) == 0;
    ph_crash_rec(sig, si, pc);
    struct sigaction *g = sig < 32 ? &ph_game_sa[sig] : NULL;
    int chained = 0;
    if (g && (g->sa_flags & SA_SIGINFO) && g->sa_sigaction) { g->sa_sigaction(sig, si, uc); chained = 1; }
    else if (g && g->sa_handler != SIG_DFL && g->sa_handler != SIG_IGN && g->sa_handler) { g->sa_handler(sig); chained = 1; }
    if (chained && took_back) {                 /* Mono made it an exception in the game's code: no crash */
        if (truncate(ph_crash_path, before.st_size) == 0) ph_crashes--;
        return;
    }
    if (chained) {
        FILE *f = ph_crash_path[0] ? fopen(ph_crash_path, "a") : NULL;
        if (f) { fprintf(f, "  afterwards: the game's own handler returned\n"); fclose(f); }
        return;
    }
    signal(sig, SIG_DFL);
    raise(sig);
}

static void ph_hook(void)
{
    struct sigaction sa; memset(&sa, 0, sizeof sa);
    sa.sa_sigaction = ph_on_crash; sa.sa_flags = SA_SIGINFO | (ph_handled_ok ? SA_ONSTACK : 0);   /* Mono: its stack overflows */
    for (unsigned i = 0; i < sizeof ph_sigs / sizeof *ph_sigs; i++) {
        struct sigaction old;
        sigaction(ph_sigs[i], &sa, &old);
        if (old.sa_sigaction != ph_on_crash) ph_game_sa[ph_sigs[i]] = old;
    }
}

/* every 2 s: our crash handler in front of the game's; the file every 60 s */
static void *ph_thread(void *u)
{
    (void)u;
    for (;;) {
        struct timespec ts = { 2, 0 };
        nanosleep(&ts, NULL);
        struct sigaction cur;
        if (sigaction(SIGSEGV, NULL, &cur) == 0 && cur.sa_sigaction != ph_on_crash) {
            ph_hook();
            say("health: our crash handler is back in front of the game's");
        }
        if (now_s() - ph_last_write >= PH_EVERY_S) {
            pthread_mutex_lock(&ph_mx);
            ph_write();
            pthread_mutex_unlock(&ph_mx);
        }
    }
    return NULL;
}

static void ph_init(const char *dir)
{
    if (!dir || !*dir || ph_t0 >= 0) return;
    for (int d = 0; d < PH_NDRV; d++) ph_rule_sw[d] = -1;
    memset(ph_pb_rule, 0xFF, sizeof ph_pb_rule);
    char exe[512] = "";
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n > 0) { exe[n] = 0; snprintf(ph_prog, sizeof ph_prog, "%s", strrchr(exe, '/') ? strrchr(exe, '/') + 1 : exe); }
    snprintf(ph_path, sizeof ph_path, "%s/pad_health.log", dir);
    snprintf(ph_crash_path, sizeof ph_crash_path, "%s/pad_crash.log", dir);
    FILE *f = fopen(ph_crash_path, "r");
    long size = 0;
    if (f) {
        char line[256];
        while (fgets(line, sizeof line, f)) {
            if (!strncmp(line, "[start]", 7)) ph_starts++;
            else if (!strncmp(line, "[crash]", 7)) ph_old_crashes++;
        }
        size = ftell(f);
        fclose(f);
    }
    if (size > PH_CRASH_ROT) {
        char old[720]; snprintf(old, sizeof old, "%s.1", ph_crash_path);
        rename(ph_crash_path, old);
    }
    ph_starts++;
    if ((f = fopen(ph_crash_path, "a"))) {
        char st[32]; ph_stamp(st, sizeof st);
        fprintf(f, "[start] %s %s pid %d, start %d\n", st, ph_prog, (int)getpid(), ph_starts);
        fclose(f);
    }
    ph_t0 = ph_last_write = now_s();
    ph_hook();
    pthread_t th;
    if (pthread_create(&th, NULL, ph_thread, NULL) == 0) pthread_detach(th);
    say("health: counts to %s, crash records to %s", ph_path, ph_crash_path);
}
