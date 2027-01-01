/* padvm_s1.c - a video mode inside a Stern Spike 1 game, as dots on its 128 x 32 DMD (PAD-1677, epic PAD-1654).
 *
 * A Spike 1 game program is a static ARMv5TE program: no preload loads into it. tools/padvm/s1grow.py links this
 * file (with the engine, vm_engine.c, and the dots renderer, vm_dots.c: PAD-1676's, the same C as the app's dots
 * preview) at a fixed address, its every outside need resolved to the game program's own symbols (its libc, the
 * division helpers, its own functions by their C++ names), appends it to the program as a segment of its own, and
 * turns two of the game's calls into calls of ours:
 *
 *   display_pack_buffer_4_planes(src, dst) the display thread packing a frame (a byte a dot, 16 shades) into the
 *                                          4 bit-planes /dev/spi0 takes: every frame the panel shows, the game's
 *                                          animations too. A play's engine steps here as wall time passes, and the
 *                                          packer is handed the play's dots instead of the game's frame.
 *   sys_node_board_device_switch_update_inputs(node, bytes)
 *                                          each node board's 8 switch bytes (active low: a closed switch clears its
 *                                          bit). Every switch the play reads is read here; while a play runs the
 *                                          play's buttons are handed on open, so the game never sees them pressed.
 *
 * Everything else is the game's own: sys_flippers_off_pdi / on_pdi for the flippers, the ball's number
 * (sys_player_get_ball_in_play) for "in a game", sys_score_add_player_up_score to pay, __clock_gettime, and open /
 * read / write for the proofs' files and the log, in the game's own folder (its working directory):
 *
 *   padvm/<slug>.start     a token not started on yet starts a play (Try it, the proofs)
 *   padvm/<slug>.replay    `seed N level N offset N`, with .inputs (a byte a step), .holds (steps to hold at, each
 *                          let go by .go naming it): a recording instead of the buttons
 *   padvm/padvm.log        the log; a play's last lines are vmrun's END line, and a DOTS line at each held step
 *
 * The video mode itself (its pack, its pictures at 1/8 for the dots, its bands, the title's switches) is compiled in
 * from s1_data.h, which plugins/stern/spike1_video_modes.py writes.
 *
 * It also keeps the machine's health counts and crash record (PAD-1796, s1_health.h): padvm/pad_health.log and
 * padvm/pad_crash.log, with NODEBUS_TransferMessage turned into a call of ours (pad_transfer) to count the coils.
 */
#include <stdint.h>
#include "vm_engine.h"
#include "vm_dots.h"
#include "vm_total.h"         /* PAD-1849: the total at the end */
#include "s1_data.h"
#ifndef S1_VIDEO         /* PAD-2162: 0 when the card carries custom modes and no video mode */
#define S1_VIDEO 1
#endif
#ifndef S1_RULES         /* PAD-2162: 1 when it carries custom modes (padrules_s1.h) */
#define S1_RULES 0
#endif
#ifndef S1_SCOREFEED     /* PAD-2575: 1 when each game's scores go out of a USB serial adapter (s1_scorefeed.h) */
#define S1_SCOREFEED 0
#endif
#ifndef S1_REC           /* PAD-2689: 1 when the program has what the card recorder needs (s1_rec.h) */
#define S1_REC 0
#endif
#ifndef S1_FEED_INITIALS /* PAD-2645: 1 when the players are asked for their initials first (s1_initials.h) */
#define S1_FEED_INITIALS 0
#endif
#ifndef S1_FEED_LIVE     /* PAD-2669: 1 when the score feed also tells of the game being played (s1_scorefeed.h) */
#define S1_FEED_LIVE 0
#endif
#ifndef S1_NAMES         /* PAD-2736: 1 when the live score feed also takes the players' names and handicaps (s1_names.h) */
#define S1_NAMES 0
#endif

/* ---- the game's own, by their C++ (or C library) names ---- */
#if S1_PDI_PACK          /* WWE LE: no 4-plane packer of its own; show_buffers_pdi packs into g_display_packed */
extern void g_show_pdi(unsigned a, unsigned b) __asm__("_Z28sys_display_show_buffers_pdijj");
extern unsigned char g_packed[2048] __asm__("_ZL16g_display_packed");
#else
extern void g_pack4(unsigned char *src, unsigned char *dst) __asm__("_ZL28display_pack_buffer_4_planesPhS_");
#endif
extern void g_inputs(unsigned char node, const unsigned char *b) __asm__("_Z42sys_node_board_device_switch_update_inputshPKh");
extern void g_flippers_off(void) __asm__("_Z20sys_flippers_off_pdiv");
extern void g_flippers_on(void) __asm__("_Z19sys_flippers_on_pdiv");
extern unsigned char g_ball(void) __asm__("_Z27sys_player_get_ball_in_playv");
extern void g_game_start(void) __asm__("_Z33sys_game_do_game_start_processingv");
#if !S1_NO_PLUNGER       /* the titles with an auto-plunger event handler (not Whoa Nellie's or can crusher's frame) */
extern void g_auto_plunger(unsigned char a, unsigned char b, unsigned char c) __asm__("_Z26auto_plunger_event_handlerhhh");
#endif
extern void g_game_end(void) __asm__("_Z30sys_game_do_endgame_processingv");
#if S1_SCORE32           /* the older frameworks' scores are 32 bits (unsigned long): Whoa Nellie, can crusher, WWE LE */
extern void g_score32(unsigned long pts) __asm__("_Z29sys_score_add_player_up_scorem");
#define g_score(p) g_score32((unsigned long)((p) > 0xFFFFFFFFull ? 0xFFFFFFFFull : (p)))
#else
extern void g_score(unsigned long long pts) __asm__("_Z29sys_score_add_player_up_scorey");
#endif
struct ts { long s, ns; };
extern int g_clock(int clk, struct ts *t) __asm__("__clock_gettime");
extern int g_open(const char *p, int fl, ...) __asm__("open");
extern int g_read(int fd, void *b, unsigned n) __asm__("read");
extern int g_write(int fd, const void *b, unsigned n) __asm__("write");
extern int g_close(int fd) __asm__("close");
extern int g_snprintf(char *s, unsigned n, const char *f, ...) __asm__("snprintf");
extern void *memcpy(void *d, const void *s, unsigned n);
extern void *memset(void *d, int c, unsigned n);

/* ARM's EABI copy helpers the compiler may call; the game's libc has memcpy, not these */
void __aeabi_memcpy4(void *d, const void *s, unsigned n) { memcpy(d, s, n); }
void __aeabi_memcpy8(void *d, const void *s, unsigned n) { memcpy(d, s, n); }
void __aeabi_memcpy(void *d, const void *s, unsigned n) { memcpy(d, s, n); }
void __aeabi_memclr(void *d, unsigned n) { memset(d, 0, n); }
void __aeabi_memclr4(void *d, unsigned n) { memset(d, 0, n); }
void __aeabi_memclr8(void *d, unsigned n) { memset(d, 0, n); }

#define O_RDONLY 0
#define O_WRONLY 1
#define O_CREAT 0100
#define O_TRUNC 01000
#define O_APPEND 02000
#define DIR "padvm/"

/* ---- the log ---- */
#include "s1_rec.h"              /* PAD-2689: where it goes on a real card */
static void say(const char *s)
{
#if S1_REC
    if (s1_where() > 0) { rec_say(s); if (!rec_watching) rec_flush(1); return; }
#endif
    int fd = g_open(DIR "padvm.log", O_WRONLY | O_CREAT | O_APPEND, 0666), n = 0;
    while (s[n]) n++;
    if (fd >= 0) { g_write(fd, s, (unsigned)n); g_write(fd, "\n", 1); g_close(fd); }
    g_write(2, "padvm: ", 7); g_write(2, s, (unsigned)n); g_write(2, "\n", 1);
}
static char line[256];
#define SAY(...) do { g_snprintf(line, sizeof line, __VA_ARGS__); say(line); } while (0)

/* a small file read whole into buf (cap), its length or -1 */
static int slurp(const char *name, char *buf, int cap)
{
    char p[160];
    g_snprintf(p, sizeof p, DIR "%s", name);
    int fd = g_open(p, O_RDONLY), n = 0, r;
    if (fd < 0) return -1;
    while (n < cap && (r = g_read(fd, buf + n, (unsigned)(cap - n))) > 0) n += r;
    g_close(fd);
    return n;
}

static int64_t now_ms(void)
{
    struct ts t;
    g_clock(1 /* CLOCK_MONOTONIC */, &t);
    return (int64_t)t.s * 1000 + t.ns / 1000000;
}

#include "s1_health.h"           /* PAD-1796: health counts and crash records */
#if S1_SCOREFEED
#include "s1_scorefeed.h"
#endif

/* ---- the switches the play reads: (node, index), active low ---- */
typedef struct { int node, idx; } sw_t;
static const sw_t SW_BTN[3] = {S1_LEFT, S1_RIGHT, S1_ACTION};
static const sw_t SW_HIDE[] = S1_HIDE;
static const sw_t SW_ENDS[] = S1_ENDS;
static const sw_t SW_HOLD = S1_HOLD;
static unsigned char nodes[16][8];
static int nodes_seen[16];
static uint32_t presses[3];

static int closed(sw_t s)
{
    if (s.node < 0 || s.node > 15 || !nodes_seen[s.node]) return 0;
    return !(nodes[s.node][s.idx >> 3] & (1u << (s.idx & 7)));
}
static int owned(int node, int idx)
{
    unsigned k;
    for (k = 0; k < 3; k++) if (SW_BTN[k].node == node && SW_BTN[k].idx == idx) return 1;
    for (k = 0; k < sizeof SW_HIDE / sizeof SW_HIDE[0]; k++) if (SW_HIDE[k].node == node && SW_HIDE[k].idx == idx) return 1;
    return 0;
}

/* ---- a play ---- */
static vm_engine E;
static vm_dots_pic pics[VMD_MAX_PICS];
static vm_dots_cfg dcfg;
/* PAD-1849: won or lost, the play's last dots stay VMT_MS with the points it pays over them (when; 0 not) */
static int64_t tot_at;
static long long tot_pts;
static const char *tot_word;
static uint8_t dots[VMD_W * VMD_H * 3];
static const uint8_t PACK[] = S1_PACK;
static const uint8_t SET[] = S1_SET;
static volatile int in_game;                         /* between the game's own start and end processing */
static volatile int start_req;                       /* both flippers down as the ball came to rest in the lane */
static volatile int plunger_kept;                    /* the auto-plunger's event, kept back while a play runs */
static unsigned char plunger_args[3];
static int playing, end_why, kept, have_dots, clip = -1, held, nholds, rec_len, nchg, in_game_at_start, lane_at_start;
static uint32_t steps, last_in, clip_step, last_presses[3], frames;
static int64_t t0, both_since, last_token_check;
static long holds[32], held_at;
static uint8_t rec[16384];
static char token[64];

static void load_set(void)
{
    const uint8_t *db = SET;
    unsigned n = db[6] | db[7] << 8, k;
    for (k = 0; k < n; k++) {
        const uint8_t *r = db + 8 + 12 * k;
        unsigned atlas = r[0] | r[1] << 8, w = r[2] | r[3] << 8, h = r[4] | r[5] << 8;
        unsigned off = r[8] | r[9] << 8 | (unsigned)r[10] << 16 | (unsigned)r[11] << 24;
        if (atlas < VMD_MAX_PICS) { pics[atlas].px = db + 8 + 12 * n + off; pics[atlas].w = (int32_t)w; pics[atlas].h = (int32_t)h; }
    }
    static const int16_t bands[][2] = S1_BANDS;
    vm_dots_cfg_init(&dcfg, S1_BAND_TOP, VMD_MONO, S1_MONO_RGB);
    for (k = 0; k < sizeof bands / sizeof bands[0]; k++)
        if (bands[k][0] >= 0 && bands[k][0] < VM_MAX_PHASES) dcfg.band_phase[bands[k][0]] = bands[k][1];
}

static void read_replay(void)
{
    char b[512];
    int n;
    unsigned seed = 1;
    rec_len = 0; nholds = 0;
    if (slurp(S1_SLUG ".replay", b, sizeof b - 1) <= 0) return;
    n = slurp(S1_SLUG ".inputs", (char *)rec, sizeof rec);
    if (n <= 0) return;
    rec_len = n;
    n = slurp(S1_SLUG ".holds", b, sizeof b - 1);
    if (n > 0) {
        long v = -1;
        b[n] = 0;
        for (char *p = b; ; p++) {
            if (*p >= '0' && *p <= '9') v = (v < 0 ? 0 : v * 10) + (*p - '0');
            else { if (v >= 0 && nholds < 32) holds[nholds++] = v; v = -1; if (!*p) break; }
        }
    }
    (void)seed;
    SAY("%s: replay of %d steps, %d hold(s)", S1_SLUG, rec_len, nholds);
}

static void begin(const char *why)
{
    int err;
    read_replay();
    err = vm_load(&E, PACK, sizeof PACK);
    if (err) { SAY("%s: not started: the engine refused its pack (%d)", S1_SLUG, err); return; }
    vm_start(&E, 1, 0);
    steps = 0; last_in = 0; clip = -1; held = 0; nchg = 0; frames = 0; end_why = 0; kept = 0; have_dots = 0;
    memcpy(last_presses, presses, sizeof presses);            /* presses before the play are not its taps */
    in_game_at_start = g_ball() > 0;
    lane_at_start = closed(SW_HOLD);                    /* the ball held there: it leaving ends the play */
    playing = 1;
    g_flippers_off();
    t0 = now_ms();
    SAY("%s: begins (%s) - %s, the flippers off, %s (ball %d, in a game %d)", S1_SLUG, why, S1_TITLE,
        rec_len ? "buttons from the replay" : "the cabinet's buttons", (int)g_ball(), in_game);
}

static void finish(const char *why, int pays)
{
    if (!playing) return;
    playing = 0;
    tot_at = 0;
    g_flippers_on();
#if !S1_NO_PLUNGER
    if (plunger_kept) {                                  /* the ball goes on as the game meant it to: launched */
        plunger_kept = 0;
        g_auto_plunger(plunger_args[0], plunger_args[1], plunger_args[2]);
        SAY("%s: the game's auto-plunger event handed back", S1_SLUG);
    }
#endif
    SAY("%s: ends - %s; %u steps, %u frames; %d switch updates with its buttons pressed kept from the game; the flippers back",
        S1_SLUG, why, steps, frames, kept);
    SAY("%s: END steps=%u hash=%08x%08x outcome=%d score=%d", S1_SLUG, steps, (unsigned)(E.hash >> 32),
        (unsigned)E.hash, (int)E.outcome, (int)E.score);
    if (pays && E.outcome >= 0) {
        long long pts = (long long)E.score * S1_PAY_SCALE;
        if (pts < S1_PAY_FLOOR) pts = S1_PAY_FLOOR;
        if (in_game) { g_score((unsigned long long)pts); SAY("%s: paid %d into the game's score", S1_SLUG, (int)pts); }
        else SAY("%s: not paid (%d): no game", S1_SLUG, (int)pts);
    }
}

static uint32_t dots_hash(void)
{
    uint32_t h = 2166136261u, k;
    for (k = 0; k < sizeof dots; k++) { h ^= dots[k]; h *= 16777619u; }
    return h;
}

static int holding(void)
{
    char b[32];
    int n;
    if (held) {
        n = slurp(S1_SLUG ".go", b, sizeof b - 1);
        long v = 0;
        if (n > 0) { b[n] = 0; for (char *p = b; *p >= '0' && *p <= '9'; p++) v = v * 10 + (*p - '0'); }
        if (n <= 0 || v != held_at) return 1;
        held = 0;
        t0 = now_ms() - (int64_t)steps * 1000 / 60;
        SAY("%s: goes on from step %u", S1_SLUG, E.step_no);
        return 0;
    }
    for (int i = 0; i < nholds; i++)
        if (holds[i] == (long)E.step_no) {
            holds[i] = holds[--nholds];
            held = 1; held_at = (long)E.step_no;
            vm_dots_render(&E, pics, VMD_MAX_PICS, &dcfg, dots);
            SAY("%s: held at step %ld", S1_SLUG, held_at);
            SAY("DOTS %ld %08x", held_at, dots_hash());
            return 1;
        }
    return 0;
}

static void events(void)
{
    for (int k = 0; k < E.nevents; k++) {
        int t = E.events[k].type, a = E.events[k].a, b = E.events[k].b, c = E.events[k].c;
        if (t == 1) { clip = a; clip_step = E.step_no; SAY("%s: step %u clip %d (no clips on dots: its card stands 120 steps)", S1_SLUG, E.step_no, a); }
        else if (t == 2) clip = -1;
        else if (t == 3) SAY("%s: step %u phase %d starts (try %d)", S1_SLUG, E.step_no, a, b + 1);
        else if (t == 4) SAY("%s: step %u phase %d WON, health %d", S1_SLUG, E.step_no, a, c);
        else if (t == 5) SAY("%s: step %u phase %d LOST, %d tries left", S1_SLUG, E.step_no, a, b);
    }
}

static uint32_t buttons(void)
{
    uint32_t in = 0;
    for (int k = 0; k < 3; k++) {
        if (closed(SW_BTN[k]) || presses[k] != last_presses[k]) in |= 1u << k;
        last_presses[k] = presses[k];
    }
    return in;
}

static int token_new(void)
{
    char b[64];
    int64_t now = now_ms();
    if (now - last_token_check < 500) return 0;
    last_token_check = now;
    int n = slurp(S1_SLUG ".start", b, sizeof b - 1);
    if (n <= 0) return 0;
    while (n > 0 && (b[n - 1] == '\n' || b[n - 1] == '\r' || b[n - 1] == ' ')) n--;
    b[n] = 0;
    if (!n) return 0;
    for (int i = 0; ; i++) { if (b[i] != token[i]) break; if (!b[i]) return 0; }
    memcpy(token, b, (unsigned)n + 1);
    return 1;
}

static void tick(void)
{
    if (!S1_VIDEO) return;
    int64_t now = now_ms();
    if (!playing) {
        if (token_new()) { begin("asked for"); return; }
        if (start_req) { start_req = 0; begin("both flippers held as the ball came to the shooter lane"); return; }
        int ready = closed(SW_BTN[0]) && closed(SW_BTN[1]) && closed(SW_HOLD) && in_game;
        if (S1_START_MS <= 0 || !ready) both_since = 0;
        else if (!both_since) both_since = now;
        else if (now - both_since >= S1_START_MS) { both_since = 0; begin("both flippers held, the ball in the shooter lane"); }
        return;
    }
    /* an end from outside while the total is up: the play was over, so it pays what the total showed */
    if (end_why == 1) { finish("an end switch (tilt or slam) went active", tot_at != 0); return; }
    if (end_why == 2) { finish("the ball left the shooter lane", tot_at != 0); return; }
    if (end_why == 3) { finish("the game ended", tot_at != 0); return; }
    if (tot_at) {                                       /* PAD-1849: its total on its last dots, then it pays and ends */
        if (now - tot_at >= (int64_t)VMT_MS) { finish(tot_word, 1); return; }
        vm_dots_render(&E, pics, VMD_MAX_PICS, &dcfg, dots);
        vmt_dots(dots, tot_pts, vmt_alpha256((unsigned long)(now - tot_at)), 1, S1_MONO_RGB);
        have_dots = 1;
        return;
    }
    long due = (long)((now - t0) * 60 / 1000);
    int more = 1;
    for (int k = 0; k < 4 && (long)steps < due && more; k++) {
        if (rec_len && holding()) break;
        uint32_t in;
        if (rec_len) {
            if ((int)steps >= rec_len) { finish("out of replayed buttons", 0); return; }
            in = rec[steps];
        } else {
            in = buttons();
            if (clip >= 0 && E.step_no - clip_step >= 120) in |= 8u;
            if ((in & 7u) != last_in && nchg++ < 64)
                SAY("%s: step %u buttons %c%c%c", S1_SLUG, E.step_no, in & 1 ? 'L' : '-', in & 2 ? 'R' : '-', in & 4 ? 'A' : '-');
            last_in = in & 7u;
        }
        more = vm_step(&E, in);
        steps++;
        events();
    }
    if (!held && (long)steps + 4 < due) t0 = now - (int64_t)steps * 1000 / 60;      /* a stall: not owed */
    if (more && (steps & 1) == 0) { vm_dots_render(&E, pics, VMD_MAX_PICS, &dcfg, dots); have_dots = 1; }
    if (!more) {
        const char *word = E.outcome == 1 ? "won" : "lost";
        long long pts = (long long)E.score * S1_PAY_SCALE;
        if (pts < S1_PAY_FLOOR) pts = S1_PAY_FLOOR;
        if (E.outcome < 0 || !in_game) { finish(word, 1); return; }
        tot_pts = pts; tot_word = word; tot_at = now ? now : 1;     /* PAD-1849 */
        vm_dots_render(&E, pics, VMD_MAX_PICS, &dcfg, dots);
        vmt_dots(dots, tot_pts, 0, 1, S1_MONO_RGB);
        have_dots = 1;
        SAY("%s: the play is over (%s): its total, %d points, stays on its last dots for %u ms", S1_SLUG, word, (int)pts,
            VMT_MS);
    }
}

/* the display thread packing a frame (one byte a dot, its shade 0-15) into the 4 bit-planes /dev/spi0 takes: every
 * frame the panel shows comes through here, the game's animations too. While a play runs the packer gets our frame
 * of shades instead of the game's; the game's own buffers are never touched. */
static uint8_t shades[VMD_W * VMD_H];

static volatile int practising;                          /* PAD-2745: the game that runs is a practice game */
#define PRACTISING practising
#if S1_FEED_INITIALS
extern int memcmp(const void *a, const void *b, unsigned n);
#include "s1_initials.h"
#define ASKING ini_up
#else
#define ASKING 0
#endif

#include "padrules_s1.h"          /* PAD-2162: custom modes */
#if S1_NAMES
#include "vm_words.h"
#include "s1_names_banner.h"
#endif

#if S1_FEED_INITIALS && S1_INI_SWAPS && !(defined S1_CAPTIONS && S1_CAPTIONS)
/* PAD-2695: a sound script starting a recording, as s1_captions.h's when there are captions */
extern uint32_t g_decode_pdi(uint64_t off, uint8_t *dev, uint64_t *out) __asm__("_Z36sys_flash_memory_decode_location_pdiyRhRy");
uint32_t pad_decode_pdi(uint64_t off, uint8_t *dev, uint64_t *out) { return g_decode_pdi(ini_swap(off), dev, out); }
#endif

/* the DMD's 4 bit-planes of 128 x 32 (plane p: 512 bytes, a dot's bit 7 - x % 8 of byte x / 8 of its row), as the
 * display thread writes g_display_packed to /dev/dmd and tools/spike1_emu/s1dmd.py reads it back */
__attribute__((unused)) static void own_pack4(const uint8_t *sh, uint8_t *dst)
{
    memset(dst, 0, 2048);
    for (int i = 0; i < VMD_W * VMD_H; i++)
        for (int p = 0; p < 4; p++)
            if (sh[i] >> p & 1) dst[p * 512 + (i >> 3)] |= (uint8_t)(0x80 >> (i & 7));
}

#if S1_PDI_PACK
void pad_show_pdi(unsigned a, unsigned b)
{
    static int ready;
    if (!ready) { ready = 1; if (S1_VIDEO) { load_set(); SAY("%s: %s ready in the game program (Spike 1)", S1_SLUG, S1_TITLE); } }
    s1h_tick();
#if S1_SCOREFEED && !S1_FEED_INITIALS                     /* else the panel's thread sends: never two at it */
    feed_tick();
#endif
    tick();
    s1r_frame();
#if S1_SCOREFEED && S1_FEED_LIVE && S1_RULES
    if (feed_l_on) feed_l_mode = PR.active >= 0 ? PRD[PR.active].name : 0;
#endif
    g_show_pdi(a, b);                                    /* the game packs its own frame first */
    if (playing && have_dots) {
        frames++;
        for (int i = 0; i < VMD_W * VMD_H; i++) shades[i] = (uint8_t)(dots[i * 3] / 17);
        own_pack4(shades, g_packed);
    } else if (S1_RULES) {                               /* a custom mode's panel over the game's packed frame */
        for (int i = 0; i < VMD_W * VMD_H; i++) {
            uint8_t v = 0;
            for (int p = 0; p < 4; p++) if (g_packed[p * 512 + (i >> 3)] & (0x80 >> (i & 7))) v |= (uint8_t)(1 << p);
            shades[i] = v;
        }
        if (s1r_panel(shades)) own_pack4(shades, g_packed);
    }
}
#else
void pad_pack4(unsigned char *src, unsigned char *dst)
{
    static int ready;
    if (!ready) { ready = 1; if (S1_VIDEO) { load_set(); SAY("%s: %s ready in the game program (Spike 1)", S1_SLUG, S1_TITLE); } }
    s1h_tick();
#if S1_SCOREFEED && !S1_FEED_INITIALS                     /* else the panel's thread sends: never two at it */
    feed_tick();
#endif
    tick();
    s1r_frame();
#if S1_SCOREFEED && S1_FEED_LIVE && S1_RULES
    if (feed_l_on) feed_l_mode = PR.active >= 0 ? PRD[PR.active].name : 0;
#endif
    if (playing && have_dots) {
        frames++;
        for (int i = 0; i < VMD_W * VMD_H; i++) shades[i] = (uint8_t)(dots[i * 3] / 17);
        g_pack4(shades, dst);
        return;
    }
    if (S1_RULES) {                                      /* a custom mode's panel over the game's frame */
        memcpy(shades, src, sizeof shades);
        if (s1r_panel(shades)) { g_pack4(shades, dst); return; }
    }
    g_pack4(src, dst);
}
#endif

/* the display thread sending the packed picture to the panel, 60 times a second (its write alone, with custom modes in):
 * the settings page goes out in the picture's place while it is open, a callout's words over it while they play, and the game's own buffers are never touched */
int pad_panel_write(int fd, const void *buf, unsigned n)
{
    static uint8_t sh[VMD_W * VMD_H], out[4096];
#if S1_REC
    rec_panel(buf, n);
#endif
    if (n < 2048 || n > sizeof out) return g_write(fd, buf, n);
    int page = s1r_page(sh);
#if S1_FEED_INITIALS
    feed_tick();                     /* the game draws no new picture while the players are asked */
    if (ini_page(sh)) page = 1;
    ini_lights();                    /* after it: a game that ended the asking took the page down in there */
#endif
    if (!page) {
        if (s1r_caption(buf, out, n)) buf = out;         /* a callout's words */
#if S1_NAMES
        if (!playing && hear_banner(buf, out, n, s1r_names_top())) buf = out;
#endif
        return g_write(fd, buf, n);
    }
    memcpy(out, buf, n);
    own_pack4(sh, out);              /* not the game's packer: that one writes the game's stored picture whatever dst is */
    return g_write(fd, out, n);
}

/* a node board's switch bytes: the play's levels and presses, its buttons handed on open while it runs */
/* What the game is to see in place of b. It goes into b itself: the caller, nodebus_get_input_state, hands its buffer to
 * node_switch_setdata next, and that one is what starts a game or moves a lane (PAD-2645). */
static void hand_on(unsigned char node, const unsigned char *b, const unsigned char *copy)
{
    memcpy((void *)b, copy, 8);
    g_inputs(node, b);
}

void pad_update_inputs(unsigned char node, const unsigned char *b)
{
    unsigned char copy[8];
#if S1_REC
    rec_reads++;
#endif
    if (node < 16) {
        for (int k = 0; k < 3; k++)
            if (SW_BTN[k].node == node) {
                int was = closed(SW_BTN[k]), now = !(b[SW_BTN[k].idx >> 3] & (1u << (SW_BTN[k].idx & 7)));
                if (now && (!was || !nodes_seen[node])) presses[k]++;
            }
        int lane_was = closed(SW_HOLD);
        s1h_inputs(node, nodes[node], b, nodes_seen[node]);
        s1r_inputs(node, nodes[node], b, nodes_seen[node]);
#if S1_FEED_INITIALS
        int asked = ini_keeps(node, nodes[node], b, nodes_seen[node], copy);
#endif
        memcpy(nodes[node], b, 8);
        nodes_seen[node] = 1;
        if (SW_HOLD.node == node && closed(SW_HOLD) != lane_was) {
            SAY("%s: the ball %s the shooter lane (flipper buttons %c%c, in a game %d)", S1_SLUG,
                lane_was ? "left" : "is in", closed(SW_BTN[0]) ? 'L' : '-', closed(SW_BTN[1]) ? 'R' : '-', in_game);
            /* a title that launches the ball itself (GOT's auto-plunger) never leaves it waiting: the flippers held as
             * it arrives ask for the play, and the plunger's event is kept back (pad_auto_plunger) */
            if (!lane_was && !playing && in_game && S1_START_MS > 0 && closed(SW_BTN[0]) && closed(SW_BTN[1]))
                start_req = 1;
        }
        if (playing) {
            for (unsigned k = 0; k < sizeof SW_ENDS / sizeof SW_ENDS[0]; k++) if (closed(SW_ENDS[k])) end_why = 1;
            if (lane_at_start && SW_HOLD.node == node && !closed(SW_HOLD)) end_why = 2;
            memcpy(copy, b, 8);
            for (int i = 0; i < 64; i++)
                if (owned(node, i) && !(copy[i >> 3] & (1u << (i & 7)))) { copy[i >> 3] |= (unsigned char)(1u << (i & 7)); kept++; }
            hand_on(node, b, copy);
            return;
        }
#if S1_FEED_INITIALS
        if (asked) { hand_on(node, b, copy); return; }
#endif
        if (s1r_keeps(node, b, copy)) { hand_on(node, b, copy); return; }      /* PAD-2450: the settings page is open */
    }
    g_inputs(node, b);
}

/* the game's own start and end: "in a game" is between them; the game's end ends a play */
void pad_game_start(void)
{
#if S1_RULES && S1_PRACTICE
    s1p_game_start();                                    /* before in_game: the page closes on that */
#endif
    in_game = 1;
    s1h_starts++;
    NOW("%s: a game starts", S1_SLUG);
    s1r_event(EV_GAME_START);                            /* before the game's own: it starts ball 1 inside */
    g_game_start();
#if S1_SCOREFEED && S1_FEED_LIVE
    if (!PRACTISING) feed_live_start();
#endif
}

void pad_game_end(void)
{
    in_game = 0;
#if S1_REC
    rec_beats(120000);
#endif
    NOW("%s: the game is over", S1_SLUG);
    if (playing) end_why = 3;
    s1r_event(EV_GAME_END);
#if S1_SCOREFEED
#if S1_FEED_LIVE
    feed_live_end();
#endif
    /* after the modes' own points, before the match */
#if S1_FEED_INITIALS
    if (!PRACTISING && !ini_game_end() && feed_keep()) feed_line(0);    /* its row Off: the report goes out as it is */
#else
    if (!PRACTISING) feed_game_end();
#endif
#endif
    NOW("%s: the game's own end of game starts", S1_SLUG);
    g_game_end();
#if S1_RULES && S1_PRACTICE
    s1p_game_over();
#endif
}

#if S1_REC && S1_TEST_MENU
/* the operator's menu opening and closing (PAD-2689): marked, and what the panel shows meanwhile is in the beats. The
 * newer programs hand the opening a menu entry, the older ones nothing: passed on as it came */
#if S1_TEST_MENU == 2
extern unsigned g_test_start(unsigned entry) __asm__("_Z24sys_test_start_test_modet");
#else
extern unsigned g_test_start(unsigned entry) __asm__("_Z24sys_test_start_test_modev");
#endif
extern unsigned g_test_finish(void) __asm__("_Z25sys_test_finish_test_modev");
unsigned pad_test_start(unsigned entry)
{
    unsigned r;
    NOW("the service menu is asked for");
    r = g_test_start(entry);
    rec_beats(60000);
    NOW("the service menu's start is done");
    return r;
}
unsigned pad_test_finish(void) { NOW("the service menu closes"); return g_test_finish(); }
#endif

/* the game's auto-plunger deciding to launch the ball in the lane: kept back while a play is asked for or runs, handed
 * back to the game when it ends */
#if !S1_NO_PLUNGER
void pad_auto_plunger(unsigned char a, unsigned char b, unsigned char c)
{
    if (playing || start_req) {
        plunger_args[0] = a; plunger_args[1] = b; plunger_args[2] = c;
        if (!plunger_kept) SAY("%s: the game's auto-plunger kept back for the play", S1_SLUG);
        plunger_kept = 1;
        return;
    }
    g_auto_plunger(a, b, c);
}
#endif

#if S1_TRANSFER
/* every request to the node boards: its coil fires counted (s1h_tx), then the game's own call */
extern int g_transfer(const unsigned char *tx, unsigned char *rx) __asm__("_Z23NODEBUS_TransferMessagePKhPh");
int pad_transfer(const unsigned char *tx, unsigned char *rx)
{
    s1h_tx(tx);
    return g_transfer(tx, rx);
}
#endif
