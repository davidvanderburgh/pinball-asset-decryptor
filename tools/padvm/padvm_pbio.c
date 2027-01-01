/* padvm_pbio.c - a video mode inside a Pinball Brothers game on PB's own I/O boards: Alien, ABBA, Queen (PAD-1677,
 * epic PAD-1654; the rig is tools/pbio_emu).
 *
 * The machine is a PC running two programs: pinprog, the rules (FreeWPC-derived C), talking to the four I/O boards
 * over one USB serial link; and vidprog, the screens (SDL2), pinprog's TCP client. This one object is preloaded into
 * both and plays a different part in each, the two sharing the play through a small file mapped into both
 * ($PADVM_DIR/padvm.shared):
 *
 *   IN PINPROG: THE BUTTONS, THE COILS, START AND END. The board sends a frame 0x50|len <type> <data>; a switch
 *   change is 0x54 0x31 <sw> <1|0> (pbioboard.py has the protocol). read() is wrapped: every switch frame moves our
 *   level of it, and while a play runs a frame of a button the play owns is rewritten in place to "open" (the same
 *   bytes), so the rules never see a press. The play turns every coil off with the board's own command (0x14 0, what
 *   the game sends outside a game) and gives the game's own last value back at the end; any 0x14 the game sends
 *   while a play runs is turned to 0. Each of our frames is answered by one ACK (0x52 0x00), taken out of the stream,
 *   so the game's count of frames in flight never moves. The ball waits in the shooter lane: the launch button is the
 *   play's, and no coil fires. A play starts on both flipper buttons held `start` ms with the ball in the lane and
 *   the game's coils on (a ball in play), or on <slug>.start; it ends when the engine ends (the screen says so), on a
 *   tilt or the coin door's ESCAPE (`ends`), or when the ball leaves the lane.
 *   IN VIDPROG: THE ENGINE AND THE SCREEN. Each SDL_RenderPresent the engine steps as wall time passes, the buttons
 *   read from the shared levels, and its newest frame (drawn on vm_host's own thread) is copied over the game's
 *   picture on its main screen (the largest renderer: Alien's 1366x768 LCD, not the Airlock), the game's scale,
 *   viewport and clip put back after.
 *   SCORE. When the engine ends a play itself (won or lost) in a game, pinprog pays it into the player's score
 *   through the game's own score_long_unmultiplied (pay(), below); an end from outside pays nothing.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "padvm_play.h"

#define NSW 128
#define MAXFD 1024
#define SHARED_MAGIC 0x50564d31u          /* "PVM1" */
#define NCUES 32

/* ------------------------------------------------------------------------------------------------ the shared play */
typedef struct {
    uint32_t magic;
    volatile uint32_t start_seq;           /* pinprog: a play was asked for (`why`) */
    volatile uint32_t stop_seq;            /* pinprog: ended from outside (`stop_why`) */
    volatile uint32_t done_seq;            /* vidprog: the engine ended (`outcome`, `score`) */
    volatile int32_t outcome, score;
    volatile uint8_t lv[NSW];              /* each switch's level as the board last said */
    volatile uint32_t presses[NSW];        /* how many times each went made */
    char why[96], stop_why[96];
    volatile int32_t over;                 /* vidprog: won or lost, its total up (`outcome`, `score` set): PAD-1849 */
    char slug[100];                        /* pinprog: the video mode asked for (PAD-2037: one of several) */
    volatile uint32_t alive;               /* vidprog: counts its frames (PAD-2492: is anything there to play it?) */
    volatile uint32_t cue_seq;             /* vidprog: sound cues given so far; the rules' program plays them */
    volatile int32_t cues[NCUES];          /* the last ones, cue n at n % NCUES: sound << 8 | op */
} shared_t;
static shared_t *S;

static void map_shared(void)
{
    char p[700];
    snprintf(p, sizeof p, "%s/padvm.shared", C.dir);
    int fd = open(p, O_RDWR | O_CREAT, 0666);
    if (fd < 0) { say("%s: no shared file %s (%s): no video mode", C.slug, p, strerror(errno)); C.ok = 0; return; }
    fchmod(fd, 0666);
    if (ftruncate(fd, sizeof(shared_t)) == 0)
        S = (shared_t *)mmap(NULL, sizeof(shared_t), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (S == MAP_FAILED || !S) { S = NULL; C.ok = 0; say("%s: the shared file did not map", C.slug); return; }
    if (S->magic != SHARED_MAGIC) { memset(S, 0, sizeof *S); S->magic = SHARED_MAGIC; }
}

static int role;                           /* 1 pinprog, 2 vidprog */

/* ================================================================================================ pinprog */
static ssize_t (*real_read)(int, void *, size_t);
static ssize_t (*real_write)(int, const void *, size_t);
static int (*real_open)(const char *, int, ...);
static int (*real_open64)(const char *, int, ...);
static int (*real_close)(int);
static volatile unsigned char is_port[MAXFD];
static volatile int board_fd = -1;         /* the one the game writes its commands to */
static volatile int game_coils = -1;       /* the game's last 0x14 */
static volatile int acks_owed;             /* ACKs to our own frames, still to take out */
static volatile int playing;
static volatile int end_why, end_sw;
static int play_kick = -1;                 /* PAD-2037: the coil (FAST driver) that kicks the held ball out, -1 none */
static int play_hold = -1;                 /* the switch the ball is held on through the play, -1 none */
static int play_mode = -1;                 /* PAD-2037: the custom mode that started it, -1 the game itself */
static volatile int vm_done_mode = -1, vm_done_result;   /* a custom mode's play over: its mode to end (pm_tick) */
static volatile long vm_done_pts, vm_done_score;
static volatile int vm_done_out;           /* PAD-2369: 1 won, 0 lost, -1 not played to its end */
static uint32_t seen_done, seen_start;
static volatile int n_held_back, n_game_coils;
static double both_since;
static pthread_mutex_t wr_mx = PTHREAD_MUTEX_INITIALIZER;
static struct { int need, pos; uint8_t f[8]; } rx[MAXFD];   /* a board frame split over reads */
static int pm_menu_hides(int sw);                    /* PAD-2036: a menu's buttons, hidden from the game */
#include "pbio_fast.h"
#include "padvm_health.h"
#define PCL_LOG say
#include "../jjp_emu/padclips.h"        /* PAD-2135: random clips, the screen program's opens */
#define PTH_LOG say
#include "../jjp_emu/padthemes.h"       /* PAD-2497: themes, the same opens */
/* PAD-2032: custom rule modes (pbmodes.h, included with the screen's half below) */
static void pm_edge(int sw, int on);
static void pm_fast_line(const char *s);
static void pm_tick(void);
static int pm_io(void), pm_gated(void), pm_fast(void);              /* pbmodes.h */

static void our_frame(const uint8_t *f, size_t n)
{
    int fd = board_fd;
    if (fd < 0 || !real_write) return;
    pthread_mutex_lock(&wr_mx);
    acks_owed++;
    if (real_write(fd, f, n) != (ssize_t)n) acks_owed--;
    pthread_mutex_unlock(&wr_mx);
}

static void coils(int on)
{
    if (C.fast) { fast_drivers(!on); return; }          /* a FAST Neuron: the flippers and the launcher, by TL: */
    uint8_t f[3] = {0xA3, 0x14, (uint8_t)(on ? (game_coils < 0 ? 1 : game_coils) : 0)};
    our_frame(f, 3);
    say("%s: the coils %s (0x14 %d)", C.slug, on ? "back as the game had them" : "off for the play", f[2]);
}

/* a play of the video mode `slug` (NULL: the one loaded), the ball held on `hold`, for custom mode `mode` (-1 none):
 * 0, or -1 when it did not start */
static int rules_begin_as(const char *why, const char *slug, int hold, int mode)
{
    if (playing || !S) return -1;
    if (slug && load_slug(slug, 0)) return -1;
    play_hold = hold;
    play_mode = mode;
    end_why = 0;
    n_held_back = n_game_coils = 0;
    playing = 1;
    coils(0);
    snprintf(S->why, sizeof S->why, "%s", why);
    snprintf(S->slug, sizeof S->slug, "%s", C.slug);
    seen_done = S->done_seq;
    S->over = 0;
    S->start_seq++;
    say("%s: asked the screen to play it (%s)%s", C.slug, why, hold >= 0 ? "" : ", no ball held");
    return 0;
}

static void rules_begin(const char *why)
{
    rules_begin_as(why, NULL, C.hold, -1);
}

/* ---- paying into the game's score: its own FreeWPC call, found in its own symbol table ----
 * pinprog keeps its symbols (not stripped). score_long_unmultiplied(const score_t) adds a BCD score (most significant
 * byte first, BYTES_PER_SCORE bytes: the size of `scores`, four players' worth) to the player up, without the game's
 * multipliers, with the game's own award effects. The rules run on GNU Pth (libpthsem): one OS thread, cooperative,
 * so a call from inside the game's own read is made between two of its tasks, as any of theirs is. */
static void (*g_score)(const uint8_t *);
static volatile uint8_t *g_in_game, *g_player_up, *g_scores;
static int g_bps;                                  /* BYTES_PER_SCORE; 0 when the game's score cannot be reached */

#include <elf.h>
#include <sys/auxv.h>

static void find_score(void)
{
    uint8_t *f = NULL;
    uint32_t n = 0;
    if (read_file("/proc/self/exe", &f, &n) || n < sizeof(Elf64_Ehdr)) { free(f); return; }
    Elf64_Ehdr *eh = (Elf64_Ehdr *)f;
    uintptr_t bias = 0;
    if (eh->e_type == ET_DYN) {                          /* position-independent: where it was loaded */
        Elf64_Phdr *ph = (Elf64_Phdr *)(f + eh->e_phoff);
        for (int i = 0; i < eh->e_phnum; i++)
            if (ph[i].p_type == PT_PHDR) bias = getauxval(AT_PHDR) - ph[i].p_vaddr;
    }
    Elf64_Shdr *sh = (Elf64_Shdr *)(f + eh->e_shoff);
    uintptr_t a_score = 0, a_in = 0, a_up = 0, a_scores = 0;
    size_t sz_scores = 0;
    for (int i = 0; eh->e_shoff && i < eh->e_shnum; i++) {
        if (sh[i].sh_type != SHT_SYMTAB || sh[i].sh_link >= eh->e_shnum) continue;
        Elf64_Sym *sym = (Elf64_Sym *)(f + sh[i].sh_offset);
        const char *str = (const char *)(f + sh[sh[i].sh_link].sh_offset);
        for (size_t k = 0; k < sh[i].sh_size / sizeof(Elf64_Sym); k++) {
            const char *nm = str + sym[k].st_name;
            if (!strcmp(nm, "score_long_unmultiplied")) a_score = sym[k].st_value;
            else if (!strcmp(nm, "in_game")) a_in = sym[k].st_value;
            else if (!strcmp(nm, "player_up")) a_up = sym[k].st_value;
            else if (!strcmp(nm, "scores")) { a_scores = sym[k].st_value; sz_scores = sym[k].st_size; }
        }
    }
    if (!a_score && C.scoreat[0] && C.scoreat_size == n) {  /* stripped: the app found them (score_sigs.py) */
        unsigned long long h = 14695981039346656037ULL;     /* FNV-1a 64 of the whole program */
        for (uint32_t i = 0; i < n; i++) { h ^= f[i]; h *= 1099511628211ULL; }
        if (h == C.scoreat_hash) {
            a_score = C.scoreat[0]; a_in = C.scoreat[1]; a_up = C.scoreat[2]; a_scores = C.scoreat[3];
            sz_scores = (size_t)C.scoreat_bps * 4;
            say("%s: the game's score call from the mode's file (a stripped program, the one it was made for)", C.slug);
        } else
            say("%s: this game program is not the one the mode's score places were found in", C.slug);
    }
    free(f);
    if (!a_score || !a_in || !a_up || !a_scores || sz_scores % 4 || sz_scores / 4 < 4 || sz_scores / 4 > 8) {
        say("%s: the game's score call is not in its symbols: a play does not pay into it", C.slug);
        return;
    }
    g_score = (void (*)(const uint8_t *))(a_score + bias);
    g_in_game = (volatile uint8_t *)(a_in + bias);
    g_player_up = (volatile uint8_t *)(a_up + bias);
    g_scores = (volatile uint8_t *)(a_scores + bias);
    g_bps = (int)(sz_scores / 4);
}

static void score_text(char *out, int up)
{
    int k = 0;
    for (int i = 0; i < g_bps; i++) {
        uint8_t b = g_scores[(up - 1) * g_bps + i];
        out[k++] = (char)('0' + (b >> 4)); out[k++] = (char)('0' + (b & 15));
    }
    out[k] = 0;
    char *p = out;
    while (*p == '0' && p[1]) p++;
    memmove(out, p, strlen(p) + 1);
}

/* PAD-2746: the game's own score routine stops the whole program ("Fatal error 54", Alien) when the last digit is not a 0 */
static long pb_tens(long pts)
{
    return pts < 10 ? 10 : (pts + 5) / 10 * 10;
}

static void pay(long pts)
{
    if (!g_bps || pts <= 0) return;
    if (!*g_in_game) { say("%s: not paid (%ld): the game is over", C.slug, pts); return; }
    pts = pb_tens(pts);
    uint8_t bcd[8] = {0};
    long v = pts;
    for (int i = g_bps - 1; i >= 0 && v; i--) { bcd[i] = (uint8_t)((v % 10) | ((v / 10 % 10) << 4)); v /= 100; }
    int up = *g_player_up;
    char before[24] = "?", after[24] = "?";
    if (up >= 1 && up <= 4) score_text(before, up);
    g_score(bcd);
    if (up >= 1 && up <= 4) score_text(after, up);
    say("%s: paid %ld into the game's score: player %d %s -> %s", C.slug, pts, up, before, after);
}

static volatile long pay_owed;                     /* a FAST game's play, to pay from inside a game task */

static void rules_finish(const char *why, int from_outside)
{
    if (!playing) return;
    playing = 0;
    coils(1);
    if (from_outside && S) {
        snprintf(S->stop_why, sizeof S->stop_why, "%s", why);
        S->stop_seq++;
    }
    long pts = 0;
    if (S && (!from_outside || S->over) && S->outcome >= 0) {   /* the engine's own end, won or lost (or its total up) */
        pts = (long)S->score * C.pay_scale;
        if (pts < C.pay_floor) pts = C.pay_floor;
        if (play_mode < 0) {                            /* a custom mode's play: the mode pays it as its own (pm_tick) */
            if (C.fast) pay_owed = pts;                 /* the board's own OS thread: paid in a game task (pth_nap) */
            else pay(pts);
        }
    }
    say("%s: the play is over for the rules (%s); %d presses of its buttons kept from the game, %d of the game's "
        "coil commands turned off", C.slug, why, n_held_back, C.fast ? n_game_tl : n_game_coils);
    if (play_mode >= 0) {                               /* PAD-2037: its custom mode ends with it, won or lost */
        vm_done_pts = pts;
        vm_done_result = S && S->outcome == 1 && (!from_outside || S->over) ? 1 : 2;
        vm_done_score = S ? (long)S->score : 0;
        vm_done_out = S && (!from_outside || S->over) ? S->outcome == 1 : -1;
        vm_done_mode = play_mode;
        play_mode = -1;
    }
    if (strcmp(C.slug, C_default)) load_slug(C_default, 0);    /* the game's own start is the default's again */
}

/* the rules' side of a play: start, the screen's end, the ends from outside */
static void rules_tick(void)
{
    if (!S) return;
    if (!playing) {
        if (S->start_seq != seen_start) seen_start = S->start_seq;
        if (start_token()) { rules_begin("asked for"); return; }
        if (C.start_ms > 0) {
            int ready = S->lv[C.sw_left] && S->lv[C.sw_right] && (C.hold < 0 || S->lv[C.hold]) && (C.fast ? fast_flippers_on() : game_coils == 1);
            double now = now_s();
            if (!ready) both_since = 0;
            else if (!both_since) both_since = now;
            else if ((now - both_since) * 1000.0 >= C.start_ms) {
                both_since = 0;
                rules_begin("both flippers held, the ball in the shooter lane");
            }
        }
        return;
    }
    if (S->done_seq != seen_done) { seen_done = S->done_seq; rules_finish(S->outcome == 1 ? "won" : "lost", 0); return; }
    if (end_why == 1) { char w[64]; snprintf(w, sizeof w, "switch %d (an end switch) went active", end_sw); rules_finish(w, 1); }
    else if (end_why == 2) {
        char w[64];
        if (play_hold == C.hold) snprintf(w, sizeof w, "the ball left the shooter lane");
        else snprintf(w, sizeof w, "the ball left switch %d", play_hold);
        rules_finish(w, 1);
    }
}

#include "pb_buttons.h"                                            /* PAD-2373: remote buttons */

/* a whole board frame at f (n bytes): 1 when it is to be taken out of the stream */
static int board_frame(uint8_t *f, int n)
{
    if (n == 4 && f[0] == 0x54 && f[1] == 0x31 && f[2] < NSW) {
        int sw = f[2], on = f[3] ? 1 : 0;
        if (!(playing && owned(sw))) pm_edge(sw, on);       /* PAD-2032: the modes see what the rules see */
        if (S) {
            if (on && !S->lv[sw]) S->presses[sw]++;
            S->lv[sw] = (uint8_t)on;
        }
        if (playing) {
            if (on && is_end(sw)) { end_why = 1; end_sw = sw; }
            if (sw == play_hold && !on) end_why = 2;
            if (owned(sw)) { if (on) n_held_back++; f[3] = 0; }       /* the rules see it as it was: open */
        }
        if (pm_menu_hides(sw)) f[3] = 0;
        return 0;
    }
    if (n == 2 && f[0] == 0x52 && f[1] <= 0x01 && acks_owed > 0) { acks_owed--; return 1; }
    return 0;
}

/* the board's bytes into the game: frames walked across reads; whole ones of ours taken out */
static size_t board_in(int fd, uint8_t *b, size_t n)
{
    size_t out = 0, i = 0;
    while (i < n) {
        if (rx[fd].need == 0) {                           /* a frame begins: 0x50|len */
            int len = b[i] & 0x0F;
            if ((b[i] & 0xF0) != 0x50 || len < 2) { b[out++] = b[i++]; continue; }
            if (i + (size_t)len <= n) {                  /* the whole frame is here */
                btn_frame(fd, b + i, len);
                if (!board_frame(b + i, len)) { memmove(b + out, b + i, (size_t)len); out += (size_t)len; }
                i += (size_t)len;
                continue;
            }
            rx[fd].need = len; rx[fd].pos = 0;           /* split over reads: passed on as it comes */
        }
        uint8_t c = b[i++];
        if (rx[fd].pos < 8) rx[fd].f[rx[fd].pos] = c;
        rx[fd].pos++;
        /* a switch frame's state byte, the frame's last, can still be rewritten as it passes */
        if (rx[fd].pos == rx[fd].need && rx[fd].need < 8) btn_frame(fd, rx[fd].f, rx[fd].need);
        if (rx[fd].pos == rx[fd].need && rx[fd].need == 4) {
            uint8_t f[4];
            memcpy(f, rx[fd].f, 4);
            board_frame(f, 4);
            c = f[3];
        }
        b[out++] = c;
        if (rx[fd].pos >= rx[fd].need) rx[fd].need = 0;
    }
    return out;
}

/* the game has read whole frames so far on this port, so one of ours can go in */
static int btn_ready(int fd)
{
    return BT.on && role == 1 && fd >= 0 && fd < MAXFD && is_port[fd] && rx[fd].need == 0;
}

HOOK ssize_t read(int fd, void *buf, size_t n)
{
    if (!real_read) real_read = (ssize_t (*)(int, void *, size_t))dlsym(RTLD_NEXT, "read");
    for (;;) {
        size_t ours = btn_ready(fd) ? btn_wait(fd, buf, n, now_s) : 0;   /* PAD-2373 */
        if (ours) return (ssize_t)ours;
        ssize_t r = real_read(fd, buf, n);
        if (role != 1 || r <= 0 || fd < 0 || fd >= MAXFD || !is_port[fd]) return r;
        ph_any_in(fd, buf, r);                           /* PAD-1796: the health counts, video mode or not */
        if (!C.ok && !pm_io() && !pm_fast() && !BT.on) return r;
        size_t k = (C.ok ? C.fast : pm_fast()) ? fast_in(fd, (char *)buf, (size_t)r, n) : board_in(fd, (uint8_t *)buf, (size_t)r);
        rules_tick();
        if (k > 0) return (ssize_t)k;
        /* all of it was ours (an ACK): read on, as if it had never come (a non-blocking port says so) */
    }
}

/* a FAST game that reads its board through the C library's FILE (Predator's fast_read: fgets on an fdopen'd port,
 * in an OS thread of its own): each line handled whole, our own replies read past, the play ticked */
HOOK char *fgets(char *s, int n, FILE *f)
{
    static char *(*next)(char *, int, FILE *);
    if (!next) next = (char *(*)(char *, int, FILE *))dlsym(RTLD_NEXT, "fgets");
    for (;;) {
        char *r = next(s, n, f);
        if (!r || role != 1) return r;
        int fd = fileno(f);
        if (fd < 0 || fd >= MAXFD || !is_port[fd]) return r;
        ph_any_in(fd, s, (long)strlen(s));
        pm_fast_line(s);                                 /* PAD-2032: the modes see every switch line */
        if (C.ok ? !C.fast : !pm_fast()) return r;       /* PAD-2369: the modes' own lines, no video mode installed too */
        int keep = fast_fgets_line(fd, s);
        if (C.ok) rules_tick();
        if (keep) return r;
    }
}

/* every FreeWPC task sleeps through task_sleep -> pth_nap, on the main thread inside a game task: where a FAST
 * game's play is paid, as an I/O-board game's is from inside its own read */
typedef struct { long sec, usec; } pad_pth_time_t;
HOOK int pth_nap(pad_pth_time_t t)
{
    static int (*next)(pad_pth_time_t);
    if (!next) next = (int (*)(pad_pth_time_t))dlsym(RTLD_NEXT, "pth_nap");
    if (role == 1 && pay_owed > 0) {
        long p = pay_owed;
        pay_owed = 0;
        pay(p);
    }
    /* a FAST board pushes a line only when a switch changes (a ball resting in the shooter lane: none), so its
     * play is ticked here too, as the game's own tasks run */
    if (role == 1 && C.ok && C.fast) rules_tick();
    pm_tick();                                           /* PAD-2032: the custom modes, between two game tasks */
    return next(t);
}

/* the same for a game whose serial reads come through _FORTIFY_SOURCE's __read_chk */
HOOK ssize_t __read_chk(int fd, void *buf, size_t n, size_t buflen)
{
    static ssize_t (*next)(int, void *, size_t, size_t);
    if (!next) next = (ssize_t (*)(int, void *, size_t, size_t))dlsym(RTLD_NEXT, "__read_chk");
    for (;;) {
        size_t ours = btn_ready(fd) ? btn_wait(fd, buf, n < buflen ? n : buflen, now_s) : 0;   /* PAD-2373 */
        if (ours) return (ssize_t)ours;
        ssize_t r = next(fd, buf, n, buflen);
        if (role != 1 || r <= 0 || fd < 0 || fd >= MAXFD || !is_port[fd]) return r;
        ph_any_in(fd, buf, r);                           /* PAD-1796: the health counts, video mode or not */
        if (!C.ok && !pm_io() && !pm_fast() && !BT.on) return r;
        size_t k = (C.ok ? C.fast : pm_fast()) ? fast_in(fd, (char *)buf, (size_t)r, n) : board_in(fd, (uint8_t *)buf, (size_t)r);
        rules_tick();
        if (k > 0) return (ssize_t)k;
    }
}

/* the game's frames to the board: its coils' master switch */
#include "pbquiet.h"                                               /* PAD-2488: quiet hours */
#include "pbgate.h"                                                /* PAD-2367: hold_ball, auto_launch */
static void game_out(uint8_t *b, size_t n)
{
    size_t i = 0;
    while (i < n) {
        uint8_t h = b[i];
        size_t len;
        if ((h & 0xE0) != 0xA0) { i++; continue; }
        if (h == 0xA0) { if (i + 2 >= n) break; len = b[i + 2]; }
        else len = h & 0x1F;
        if (len < 2 || i + len > n) break;
        uint8_t op = b[i + 1];
        int quiet = h != 0xA0 && ((op == 0x4E && len >= 9 && b[i + 8]) || (op == 0x4A && len >= 3)) && pq_take(b[i + 2]);
        if (quiet) { if (op == 0x4E) b[i + 8] = 0; else b[i + 1] = 0x4B; }       /* PAD-2488: no pulse, or a stop */
        else if (op == 0x14 && h != 0xA0 && len >= 3) {
            game_coils = b[i + 2];
            if (playing) { b[i + 2] = 0; n_game_coils++; }
        }
        else if (playing && play_mode >= 0 && play_hold >= 0 && h != 0xA0) {
            /* PAD-2037: a custom mode's play holds the ball in a hole whose kick the game fires at once (on the
             * board a pulse may not wait for the master): its pulses kept to a setting, its starts made stops,
             * until the play ends; the game kicks again then, or the mode does */
            if (op == 0x4E && len >= 9 && b[i + 8]) { b[i + 8] = 0; n_game_coils++; }
            else if (op == 0x4A && len >= 3) { b[i + 1] = 0x4B; n_game_coils++; }
        }
        else if (h != 0xA0 && op == 0x4E && len >= 9 && b[i + 8]) { if (pg_take(b[i + 2])) b[i + 8] = 0; }   /* PAD-2367 */
        else if (h != 0xA0 && op == 0x4A && len >= 3 && PG.on && PG.can[b[i + 2]] && now_s() >= PG.pass[b[i + 2]]) b[i + 1] = 0x4B;
        i += len;
    }
}

HOOK ssize_t write(int fd, const void *buf, size_t n)
{
    if (!real_write) real_write = (ssize_t (*)(int, const void *, size_t))dlsym(RTLD_NEXT, "write");
    if (role == 1 && fd >= 0 && fd < MAXFD && is_port[fd]) {
        ph_any_out(fd, buf, n);                          /* PAD-1796 */
        if (BT.on) btn_asks(buf, n);                     /* PAD-2373 */
    }
    /* PAD-2367: the custom modes hold a ball or its launch: the coils pass our gate with no video mode installed too */
    int gate = role == 1 && pm_gated();
    if (role != 1 || (!C.ok && !gate) || fd < 0 || fd >= MAXFD || !is_port[fd] || n == 0) return real_write(fd, buf, n);
    uint8_t stack[512], *b = n <= sizeof stack ? stack : malloc(n);
    if (!b) return real_write(fd, buf, n);
    memcpy(b, buf, n);
    if (C.ok && !C.fast) board_fd = fd;
    pthread_mutex_lock(&wr_mx);
    if (C.ok ? C.fast : pm_fast()) fast_out((char *)b, n);
    else game_out(b, n);
    ssize_t r = real_write(fd, b, n);
    pthread_mutex_unlock(&wr_mx);
    if (b != stack) free(b);
    return r;
}

static void mark(int fd, const char *p)
{
    if (fd >= 0 && fd < MAXFD) {
        is_port[fd] = (unsigned char)(p && (strstr(p, "ttyACM") || strstr(p, "ttyUSB")));
        rx[fd].need = 0;
        if (is_port[fd] && role == 1 && C.ok) say("the game opened its board's port %s (fd %d)", p, fd);
    }
}

/* PAD-2497: SDL opens a picture with fopen, which does not come through open() */
HOOK FILE *fopen(const char *p, const char *m)
{
    static FILE *(*real)(const char *, const char *);
    if (!real) real = (FILE *(*)(const char *, const char *))dlsym(RTLD_NEXT, "fopen");
    const char *alt = m && *m == 'r' ? pth_map(p) : NULL;
    return real(alt ? alt : p, m);
}

HOOK FILE *fopen64(const char *p, const char *m)
{
    static FILE *(*real)(const char *, const char *);
    if (!real) real = (FILE *(*)(const char *, const char *))dlsym(RTLD_NEXT, "fopen64");
    const char *alt = m && *m == 'r' ? pth_map(p) : NULL;
    return real(alt ? alt : p, m);
}

HOOK int open(const char *p, int fl, ...)
{
    va_list ap;
    va_start(ap, fl);
    int mode = (fl & O_CREAT) ? va_arg(ap, int) : 0;
    va_end(ap);
    if (!real_open) real_open = (int (*)(const char *, int, ...))dlsym(RTLD_NEXT, "open");
    const char *alt = pth_map(p);                      /* PAD-2497: the theme's own */
    if (!alt) alt = pcl_map(p);                        /* PAD-2135: a random clip in its place */
    if (alt) p = alt;
    int fd = real_open(p, fl, mode);
    mark(fd, p);
    return fd;
}

HOOK int open64(const char *p, int fl, ...)
{
    va_list ap;
    va_start(ap, fl);
    int mode = (fl & O_CREAT) ? va_arg(ap, int) : 0;
    va_end(ap);
    if (!real_open64) real_open64 = (int (*)(const char *, int, ...))dlsym(RTLD_NEXT, "open64");
    const char *alt = pth_map(p);                      /* PAD-2497: the theme's own */
    if (!alt) alt = pcl_map(p);                        /* PAD-2135: a random clip in its place */
    if (alt) p = alt;
    int fd = real_open64(p, fl, mode);
    mark(fd, p);
    return fd;
}

HOOK int openat(int dfd, const char *p, int fl, ...)
{
    static int (*next)(int, const char *, int, ...);
    va_list ap;
    va_start(ap, fl);
    int mode = (fl & O_CREAT) ? va_arg(ap, int) : 0;
    va_end(ap);
    if (!next) next = (int (*)(int, const char *, int, ...))dlsym(RTLD_NEXT, "openat");
    const char *alt = pth_map(p);                      /* PAD-2497: the theme's own */
    if (!alt) alt = pcl_map(p);                        /* PAD-2135: a random clip in its place */
    if (alt) p = alt;
    int fd = next(dfd, p, fl, mode);
    mark(fd, p);
    return fd;
}

HOOK int openat64(int dfd, const char *p, int fl, ...)
{
    static int (*next)(int, const char *, int, ...);
    va_list ap;
    va_start(ap, fl);
    int mode = (fl & O_CREAT) ? va_arg(ap, int) : 0;
    va_end(ap);
    if (!next) next = (int (*)(int, const char *, int, ...))dlsym(RTLD_NEXT, "openat64");
    const char *alt = pth_map(p);                      /* PAD-2497: the theme's own */
    if (!alt) alt = pcl_map(p);                        /* PAD-2135: a random clip in its place */
    if (alt) p = alt;
    int fd = next(dfd, p, fl, mode);
    mark(fd, p);
    return fd;
}

HOOK int close(int fd)
{
    if (!real_close) real_close = (int (*)(int))dlsym(RTLD_NEXT, "close");
    if (fd >= 0 && fd < MAXFD) is_port[fd] = 0;
    return real_close(fd);
}

/* ================================================================================================ vidprog */
typedef struct SDL_Renderer SDL_Renderer;
typedef struct SDL_Texture SDL_Texture;
typedef struct { int x, y, w, h; } rect_t;
#define SDL_PIXELFORMAT_ABGR8888 0x16762004u   /* R, G, B, A bytes in memory on a little-endian machine */
#define SDL_TEXTUREACCESS_STREAMING 1
#define SDL_BLENDMODE_BLEND 1
static struct {
    int (*GetRendererOutputSize)(SDL_Renderer *, int *, int *);
    SDL_Texture *(*GetRenderTarget)(SDL_Renderer *);
    int (*QueryTexture)(SDL_Texture *, uint32_t *, int *, int *, int *);
    SDL_Texture *(*CreateTexture)(SDL_Renderer *, uint32_t, int, int, int);
    void (*DestroyTexture)(SDL_Texture *);
    int (*UpdateTexture)(SDL_Texture *, const rect_t *, const void *, int);
    int (*SetTextureBlendMode)(SDL_Texture *, int);
    int (*RenderCopy)(SDL_Renderer *, SDL_Texture *, const rect_t *, const rect_t *);
    void (*RenderGetViewport)(SDL_Renderer *, rect_t *);
    int (*RenderSetViewport)(SDL_Renderer *, const rect_t *);
    void (*RenderGetClipRect)(SDL_Renderer *, rect_t *);
    int (*RenderSetClipRect)(SDL_Renderer *, const rect_t *);
    int (*RenderIsClipEnabled)(SDL_Renderer *);
    void (*RenderGetScale)(SDL_Renderer *, float *, float *);
    int (*RenderSetScale)(SDL_Renderer *, float, float);
    void (*RenderPresent)(SDL_Renderer *);
} sdl;
static int sdl_ok;
#include "pbmodes.h"
static SDL_Renderer *main_r;               /* the main screen's renderer: the largest */
static int main_area;
static SDL_Texture *tex;
static SDL_Renderer *tex_r;
static int tex_w, tex_h, have_frame;
static uint32_t seen_start_v, seen_stop_v;

static int sdl_bind(void)
{
#define B(f) if (!(*(void **)&sdl.f = dlsym(RTLD_DEFAULT, "SDL_" #f))) { say("the overlay is off: no SDL_" #f); return -1; }
    B(GetRendererOutputSize) B(GetRenderTarget) B(QueryTexture) B(CreateTexture) B(DestroyTexture) B(UpdateTexture)
    B(SetTextureBlendMode) B(RenderCopy) B(RenderGetViewport) B(RenderSetViewport) B(RenderGetClipRect)
    B(RenderSetClipRect) B(RenderGetScale) B(RenderSetScale)
#undef B
    *(void **)&sdl.RenderIsClipEnabled = dlsym(RTLD_DEFAULT, "SDL_RenderIsClipEnabled");
    return 1;
}

static uint32_t last_presses[3];          /* the presses counted at the last step (reset as a play begins) */

static uint32_t shared_buttons(void)
{
    uint32_t *last = last_presses;
    uint32_t in = 0;
    int sw[3] = {C.sw_left, C.sw_right, C.sw_action};
    for (int k = 0; k < 3; k++) {
        uint32_t pr = S->presses[sw[k]];
        if (S->lv[sw[k]] || pr != last[k]) in |= 1u << k;           /* held, or tapped since the last step */
        last[k] = pr;
    }
    return in;
}

static void shared_cue(int snd, int op)
{
    S->cues[S->cue_seq % NCUES] = (int32_t)((uint32_t)snd << 8 | (uint32_t)(op & 255));
    __sync_synchronize();
    S->cue_seq++;
}

static void screen_tick(void)
{
    if (!S) return;
    play_cue = shared_cue;
    S->alive++;
    if (S->start_seq != seen_start_v) {
        seen_start_v = S->start_seq;
        seen_stop_v = S->stop_seq;
        if (P.on) play_end("a new play was asked for", NULL);
        if (S->slug[0] && load_slug(S->slug, 1)) {           /* PAD-2037: the one its custom mode named */
            S->outcome = -1; S->done_seq++;
            return;
        }
        last_presses[0] = S->presses[C.sw_left]; last_presses[1] = S->presses[C.sw_right];
        last_presses[2] = S->presses[C.sw_action];          /* presses before the play are not its taps */
        if (play_begin(S->why)) { S->outcome = -1; S->done_seq++; }
        have_frame = 0;
        return;
    }
    if (!P.on) return;
    if (S->stop_seq != seen_stop_v) { seen_stop_v = S->stop_seq; play_end(S->stop_why, NULL); return; }
    if (P.tot_at > 0) {                                  /* the total up: the game has its screen back after it */
        if (play_total_over()) { play_end(S->outcome == 1 ? "won" : "lost", NULL); S->done_seq++; }
        return;
    }
    int r = play_step(shared_buttons);
    if (r <= 0) {
        S->outcome = r < 0 ? -1 : pvm_outcome();
        S->score = pvm_score();
        if (r == 0) { S->over = 1; play_total(play_pay()); return; }
        play_end("out of replayed buttons", NULL);
        S->done_seq++;
    }
}

static void draw_over(SDL_Renderer *r)
{
    int W = 0, H = 0;
    SDL_Texture *t = sdl.GetRenderTarget(r);
    if (t) sdl.QueryTexture(t, NULL, NULL, &W, &H);
    else sdl.GetRendererOutputSize(r, &W, &H);
    if (W <= 0 || H <= 0) return;
    int X = 0, Y = 0, w = W, h = H;
    if (C.scr_of[0] > 0 && C.scr_of[1] > 0) {
        X = C.scr[0] * W / C.scr_of[0]; w = C.scr[2] * W / C.scr_of[0];
        Y = C.scr[1] * H / C.scr_of[1]; h = C.scr[3] * H / C.scr_of[1];
    }
    uint32_t st;
    uint8_t *px = play_frame(w, h, 2u /* PVM_STRAIGHT: SDL blends straight alpha */, &st);
    if (px) {
        if (!tex || tex_r != r || tex_w != w || tex_h != h) {
            if (tex) sdl.DestroyTexture(tex);
            tex = sdl.CreateTexture(r, SDL_PIXELFORMAT_ABGR8888, SDL_TEXTUREACCESS_STREAMING, w, h);
            tex_r = r; tex_w = w; tex_h = h;
            if (tex) sdl.SetTextureBlendMode(tex, SDL_BLENDMODE_BLEND);
        }
        if (tex && sdl.UpdateTexture(tex, NULL, px, w * 4) == 0) have_frame = 1;
    }
    if (!tex || !have_frame) return;
    rect_t vp, clip, dst = {X, Y, w, h};
    float sx = 1, sy = 1;
    int clipped = sdl.RenderIsClipEnabled ? sdl.RenderIsClipEnabled(r) : 0;
    sdl.RenderGetViewport(r, &vp);
    sdl.RenderGetClipRect(r, &clip);
    sdl.RenderGetScale(r, &sx, &sy);
    sdl.RenderSetScale(r, 1.0f, 1.0f);
    sdl.RenderSetViewport(r, NULL);
    sdl.RenderSetClipRect(r, NULL);
    sdl.RenderCopy(r, tex, NULL, &dst);
    sdl.RenderSetScale(r, sx, sy);
    sdl.RenderSetViewport(r, &vp);
    sdl.RenderSetClipRect(r, clipped ? &clip : NULL);
}

#include "pb_repaint.h"

HOOK int SDL_PollEvent(void *e)                                   /* PAD-2367: a panel of ours on a still screen */
{
    static int (*real)(void *);
    if (!real) real = (int (*)(void *))dlsym(RTLD_NEXT, "SDL_PollEvent");
    if (role == 2 && PM.on) rp_tick(now_s());
    return real ? real(e) : 0;
}

HOOK void SDL_RenderPresent(SDL_Renderer *r)
{
    if (!sdl.RenderPresent) sdl.RenderPresent = (void (*)(SDL_Renderer *))dlsym(RTLD_NEXT, "SDL_RenderPresent");
    if (role == 2 && ((C.ok && S) || PM.on)) {
        int W = 0, H = 0;
        if (!sdl_ok) sdl_ok = sdl_bind();
        if (sdl_ok > 0) {
            sdl.GetRendererOutputSize(r, &W, &H);
            if (W * H > main_area || !main_r) { main_r = r; main_area = W * H; }
            if (r == main_r && C.ok && S) {
                screen_tick();
                if (P.on) draw_over(r);
                else have_frame = 0;
            }
            if (r == main_r && PM.on) rp_shown = now_s();
            if (r == main_r && PM.on) pm_draw(r);        /* PAD-2032: the running custom mode's panel */
        }
    }
    sdl.RenderPresent(r);
}

__attribute__((constructor)) static void padvm_init(void)
{
    char exe[512] = "";
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n > 0) exe[n] = 0;
    const char *base = strrchr(exe, '/');
    base = base ? base + 1 : exe;
    /* the game's own name, or a PAD update's copy of it behind a starting script (Predator: <prog>.pad) */
    if (!strcmp(base, "pinprog") || !strcmp(base, "pinprog.pad")) role = 1;
    else if (!strcmp(base, "vidprog") || !strcmp(base, "vidprog.pad")) role = 2;
    /* American Pinball's A/V program: it draws every screen of Barry-O's BBQ, Hot Wheels and Galactic Tank Force;
     * the game's Python holds the rules (padvm_proc.py, `draw native`) */
    else if (!strcmp(base, "apiav") || !strcmp(base, "apiav.pad")) role = 2;
    else return;                                         /* a launcher's shell, a tool: nothing */
    log_who = role == 1 ? "[pinprog]" : "[vidprog]";
    load_cfg(role == 2);
    if (role == 1) ph_init(getenv("PADVM_DIR"));         /* PAD-1796: pad_health.log, pad_crash.log */
    if (role == 1) btn_init(getenv("PADVM_DIR"));        /* PAD-2373: remote buttons */
    if (C.ok) map_shared();
    if (C.ok && role == 2) { seen_start_v = S->start_seq; seen_stop_v = S->stop_seq; }
    if (C.ok && role == 1) { seen_done = S->done_seq; seen_start = S->start_seq; find_score(); }
    if (strcmp(base, "apiav") && strcmp(base, "apiav.pad")) pm_init();   /* PAD-2032: padmodes.cfg */
    /* PAD-2135: random clips - the screen program opens a clip each time it plays it (GStreamer's filesrc) */
    if (role == 2 && strcmp(base, "apiav") && strcmp(base, "apiav.pad")) {
        const char *d = getenv("PADVM_DIR");
        char st[600];
        pcl_load(d);
        snprintf(st, sizeof st, "%s/pad_theme", d ? d : "");      /* PAD-2497: pbmodes.h's row writes it */
        if (pth_load(d, st)) say("themes: %d file(s)", pth_n);
    }
}
