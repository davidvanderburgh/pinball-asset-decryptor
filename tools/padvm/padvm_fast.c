/* padvm_fast.c - a video mode inside a game that talks to a FAST board over USB serial and draws with OpenGL
 * (PAD-1677, epic PAD-1654). Today: Barrels of Fun (a native x86-64 Godot export; tools/bof_emu).
 *
 * The maker has no mode runtime of its own, so this object IS the runtime. It is preloaded into the game
 * (LD_PRELOAD: the multi-boot launcher on the machine, run_game.sh in the emulator) and links the engine and its
 * software drawing backend in (core/video_mode/engine/vm_engine.c + vm_host.c, the same code as libpadvm).
 *
 *   THE BUTTONS. The game and its FAST Neuron talk ASCII lines ended by '\r' on /dev/ttyACM*; the board pushes
 *   "-L:<hex>" when a switch goes active and "/L:<hex>" when it goes inactive. read() is wrapped: every such line
 *   moves our level of that switch. While a play runs, each line of a switch the play owns (the two flipper buttons,
 *   Action, any other flipper button) is rewritten in place to the level it had before ("/L:"): the same bytes, so a
 *   read is never empty (the game's serial library throws on an empty read), and the game never sees a press.
 *   THE FLIPPERS. The board fires the flippers itself, by the rules the game set with DL: (driver, trigger, switch,
 *   ...) and turns on and off with TL:<driver>,<control> (02 = off: what the game itself sends in attract). write()
 *   is wrapped: it learns which drivers' rules watch a button the play owns and the game's last control of each.
 *   A play sends TL:<driver>,02 for each, rewrites any TL the game sends for them while it runs, and sends the
 *   game's own last control back at the end. The board answers each of our lines "TL:P"; one such reply is taken
 *   out of the stream for each line we sent, so the game sees exactly the replies to its own lines.
 *   THE BALL is held in the shooter lane: the launch button is the play's Action, so nothing launches it, and any
 *   TL the game sends to the launch driver (`block`) is turned off while the play runs.
 *   THE SCREEN. Godot finds glXSwapBuffers (or eglSwapBuffers) through dlopen + dlsym, so dlsym is wrapped and hands
 *   back ours for those two; RTLD_NEXT lookups by anyone else are answered as glibc would (the next object after
 *   the caller). Each frame: the engine steps as wall time passes (60 a second, at most 4 a frame), the newest
 *   list goes to the drawing thread, and the newest finished frame (window size, premultiplied) is drawn over the
 *   game's with a program of our own, every piece of GL state touched saved first and put back after.
 *   START. A play starts when the ball is in the shooter lane, the game has the flippers on (a ball in play) and
 *   both flipper buttons are held `start` ms; or when <slug>.start names a token it has not started on yet (Try it
 *   and the proofs).
 *   END. The engine's own end (won or lost); a tilt, slam or the coin door's EXIT (`ends`); the ball leaving the
 *   shooter lane. Every end gives everything back: the flippers' controls, the switches, the overlay.
 *   SCORE. The play's score is shown by the play and is its END line's; a BoF game's score lives inside its Godot
 *   program, which has no door for it (see docs/plans/video_mode_other_makers.md, "Barrels of Fun").
 *
 * Files, in $PADVM_DIR (the rig sets it; on the machine the launcher does), written by the app
 * (plugins/bof/video_modes.py): <slug>.vmcfg, <slug>.vmpack, <slug>.a<N>.rgba. Proofs: <slug>.replay
 * (`seed N level N offset N`), <slug>.inputs (one byte a step), <slug>.holds (steps to hold at), <slug>.go (the held
 * step to go on from) - as the Spooky runtime reads them. The log is stderr and $PADVM_DIR/padvm.log; its last
 * line for a play is vmrun's END line.
 */
#define _GNU_SOURCE
#include <features.h>
/* no glibc 2.38 __isoc23_* redirects for strtol and the scanf family: the object must load on 2.33 */
#undef __GLIBC_USE_C2X_STRTOL
#define __GLIBC_USE_C2X_STRTOL 0
#undef __GLIBC_USE_ISOC2X
#define __GLIBC_USE_ISOC2X 0
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <link.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <dirent.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

/* libpadvm, linked in (vm_host.c) */
int pvm_load(const uint8_t *pack, uint32_t len);
void pvm_start(uint32_t seed, int32_t level);
void pvm_set_audio_offset(int32_t ms);
int pvm_step(uint32_t input);
int pvm_events(int32_t *out, int cap);
uint32_t pvm_step_no(void);
uint64_t pvm_hash(void);
int32_t pvm_score(void);
int32_t pvm_outcome(void);
int pvm_atlas_file(int n, const char *path, int w, int h, int nearest);
int pvm_submit(int W, int H, uint32_t flags);
uint8_t *pvm_take(uint32_t *step);
double pvm_draw_ms(void);
void pvm_free(void);

#define IN_LEFT 1u
#define IN_RIGHT 2u
#define IN_ACTION 4u
#define IN_CLIP_DONE 8u
#define EV_CLIP_START 1
#define EV_CLIP_STOP 2
#define EV_PHASE_START 3
#define EV_PHASE_WON 4
#define EV_PHASE_LOST 5
#define HOOK __attribute__((visibility("default")))
#define NSW 256
#define NDRV 256
#define MAXFD 1024

/* ------------------------------------------------------------------------------------------------ the log */
static FILE *logf_;
static pthread_mutex_t log_mx = PTHREAD_MUTEX_INITIALIZER;

static void say(const char *fmt, ...)
{
    char line[600];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
    pthread_mutex_lock(&log_mx);
    fprintf(stderr, "padvm: %s\n", line);
    if (logf_) { fprintf(logf_, "%s\n", line); fflush(logf_); }
    pthread_mutex_unlock(&log_mx);
}

static double now_s(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

/* ------------------------------------------------------------------------------------------------ the video mode */
typedef struct { int n, w, h, nearest; char file[200]; } pic_t;
static struct {
    int ok;
    char dir[600], slug[100], title[64];
    uint32_t seed;
    int sw_left, sw_right, sw_action, hold;
    int hide[8], nhide, ends[8], nends, block[8], nblock;
    int start_ms, pay_scale, pay_floor;
    int scr[4], scr_of[2];            /* the screen the play is on: x y w h of the window's W H (0: all of it) */
    pic_t pics[64];
    int npics;
    uint8_t *pack;
    uint32_t pack_len;
} C;

static void path_of(char *out, size_t cap, const char *ext)
{
    snprintf(out, cap, "%s/%s.%s", C.dir, C.slug, ext);
}

static int ints(const char *s, int *out, int cap)
{
    int n = 0;
    while (*s && n < cap) {
        char *e;
        long v = strtol(s, &e, 10);
        if (e == s) { s++; continue; }
        out[n++] = (int)v;
        s = e;
    }
    return n;
}

static int read_file(const char *p, uint8_t **out, uint32_t *len)
{
    FILE *f = fopen(p, "rb");
    if (!f) return -1;
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *b = n > 0 ? malloc((size_t)n) : NULL;
    if (!b || fread(b, 1, (size_t)n, f) != (size_t)n) { fclose(f); free(b); return -1; }
    fclose(f);
    *out = b;
    *len = (uint32_t)n;
    return 0;
}

/* the first <slug>.vmcfg in the folder (one video mode a game today) */
static void load_cfg(void)
{
    const char *d = getenv("PADVM_DIR");
    if (!d || !*d) return;
    snprintf(C.dir, sizeof C.dir, "%s", d);
    char lp[700];
    snprintf(lp, sizeof lp, "%s/padvm.log", C.dir);
    logf_ = fopen(lp, "a");
    DIR *dd = opendir(C.dir);
    if (!dd) { say("no folder %s: no video mode", C.dir); return; }
    struct dirent *e;
    while ((e = readdir(dd))) {
        size_t l = strlen(e->d_name);
        if (l > 6 && l - 6 < sizeof C.slug && !strcmp(e->d_name + l - 6, ".vmcfg")) {
            memcpy(C.slug, e->d_name, l - 6);
            C.slug[l - 6] = 0;
            break;
        }
    }
    closedir(dd);
    if (!C.slug[0]) { say("no .vmcfg in %s: no video mode", C.dir); return; }
    char p[700], line[400];
    path_of(p, sizeof p, "vmcfg");
    FILE *f = fopen(p, "r");
    if (!f) return;
    C.seed = 1; C.sw_left = C.sw_right = C.sw_action = C.hold = -1; C.start_ms = 1000; C.pay_scale = 1;
    while (fgets(line, sizeof line, f)) {
        line[strcspn(line, "\r\n")] = 0;
        int v[8];
        if (!strncmp(line, "title ", 6)) snprintf(C.title, sizeof C.title, "%s", line + 6);
        else if (!strncmp(line, "seed ", 5)) C.seed = (uint32_t)strtoul(line + 5, NULL, 10);
        else if (!strncmp(line, "buttons ", 8) && ints(line + 8, v, 3) == 3) {
            C.sw_left = v[0]; C.sw_right = v[1]; C.sw_action = v[2];
        } else if (!strncmp(line, "hide ", 5)) C.nhide = ints(line + 5, C.hide, 8);
        else if (!strncmp(line, "ends ", 5)) C.nends = ints(line + 5, C.ends, 8);
        else if (!strncmp(line, "block ", 6)) C.nblock = ints(line + 6, C.block, 8);
        else if (!strncmp(line, "hold ", 5)) C.hold = atoi(line + 5);
        else if (!strncmp(line, "start ", 6)) C.start_ms = atoi(line + 6);
        else if (!strncmp(line, "screen ", 7) && ints(line + 7, v, 6) == 6) {
            memcpy(C.scr, v, sizeof C.scr);
            C.scr_of[0] = v[4]; C.scr_of[1] = v[5];
        }
        else if (!strncmp(line, "pay ", 4) && ints(line + 4, v, 2) == 2) { C.pay_scale = v[0]; C.pay_floor = v[1]; }
        else if (!strncmp(line, "pic ", 4) && C.npics < 64) {
            pic_t *q = &C.pics[C.npics];
            char fn[200] = "", nr[16] = "";
            if (sscanf(line + 4, "%d %199s %d %d %15s", &q->n, fn, &q->w, &q->h, nr) >= 4) {
                snprintf(q->file, sizeof q->file, "%s", fn);
                q->nearest = !strcmp(nr, "nearest");
                C.npics++;
            }
        }
    }
    fclose(f);
    path_of(p, sizeof p, "vmpack");
    if (read_file(p, &C.pack, &C.pack_len)) { say("%s: no pack (%s)", C.slug, p); return; }
    if (C.sw_left < 0 || C.sw_right < 0 || C.sw_action < 0) { say("%s: no buttons in its .vmcfg", C.slug); return; }
    C.ok = 1;
    say("%s: %s ready (%u bytes of pack, %d picture sheets); buttons %d %d %d, ball held on switch %d, starts on both "
        "flippers held %d ms", C.slug, C.title, C.pack_len, C.npics, C.sw_left, C.sw_right, C.sw_action, C.hold,
        C.start_ms);
}

/* ------------------------------------------------------------------------------------------------ the board */
static ssize_t (*real_read)(int, void *, size_t);
static ssize_t (*real_read_chk)(int, void *, size_t, size_t);
static ssize_t (*real_write)(int, const void *, size_t);
static int (*real_open)(const char *, int, ...);
static int (*real_open64)(const char *, int, ...);
static int (*real_openat)(int, const char *, int, ...);
static int (*real_close)(int);
static void *(*real_dlsym_)(void *, const char *);

/* glibc's own dlsym (ours is the game's: below), found on first use - another preload's constructor may come first */
static void *real_dlsym(void *h, const char *name)
{
    if (!real_dlsym_) {
        real_dlsym_ = (void *(*)(void *, const char *))dlvsym(RTLD_NEXT, "dlsym", "GLIBC_2.34");
        if (!real_dlsym_) real_dlsym_ = (void *(*)(void *, const char *))dlvsym(RTLD_NEXT, "dlsym", "GLIBC_2.2.5");
    }
    return real_dlsym_ ? real_dlsym_(h, name) : NULL;
}

static volatile unsigned char is_port[MAXFD];       /* a /dev/ttyACM* or ttyUSB* the game opened */
static volatile int board_fd = -1;                   /* the one the switch lines come on: where our TL: lines go */
static volatile unsigned char lv[NSW];               /* each switch's level as the board last said */
static volatile unsigned char tapped[NSW];           /* went active since the engine's last step */
static volatile int drv_sw[NDRV];                    /* a driver's rule switch (DL:), -1 none */
static volatile int game_ctl[NDRV];                  /* the game's last TL control of a driver, -1 never */
static volatile int ours_pending;                    /* "TL:P" replies owed to our own lines */
static volatile int playing;                         /* a play has the buttons */
static volatile int end_why;                         /* set by the reader: 1 an end switch, 2 the ball left */
static volatile int end_sw;
static pthread_mutex_t wr_mx = PTHREAD_MUTEX_INITIALIZER;
static int dl_logged;
static volatile int n_held_back, n_game_tl;      /* a play's: presses the game never saw, its TLs turned off */

static int owned(int sw)
{
    if (sw < 0) return 0;
    if (sw == C.sw_left || sw == C.sw_right || sw == C.sw_action) return 1;
    for (int i = 0; i < C.nhide; i++) if (C.hide[i] == sw) return 1;
    return 0;
}

static int is_end(int sw)
{
    for (int i = 0; i < C.nends; i++) if (C.ends[i] == sw) return 1;
    return 0;
}

static int blocked(int d)
{
    if (d >= 0 && d < NDRV && owned(drv_sw[d])) return 1;
    for (int i = 0; i < C.nblock; i++) if (C.block[i] == d) return 1;
    return 0;
}

static int hexval(const char *s, int n, int *ok)
{
    int v = 0, any = 0;
    for (int i = 0; i < n; i++) {
        char c = s[i];
        int d = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
        if (d < 0) break;
        v = v * 16 + d;
        any = 1;
    }
    *ok = any;
    return v;
}

/* the board's lines into the game: levels, the play's buttons held at their level, our own replies out */
static size_t board_in(int fd, char *b, size_t n, size_t cap)
{
    size_t out = 0, i = 0;
    while (i < n) {
        size_t j = i;
        while (j < n && b[j] != '\r') j++;
        if (j >= n) {                                     /* a line not ended in this read: passed on as it is */
            memmove(b + out, b + i, n - i);
            out += n - i;
            break;
        }
        size_t L = j - i;
        if (L >= 4 && (b[i] == '-' || b[i] == '/') && b[i + 1] == 'L' && b[i + 2] == ':') {
            int ok, sw = hexval(b + i + 3, (int)L - 3, &ok);
            if (ok && sw >= 0 && sw < NSW) {
                int act = b[i] == '-';
                if (board_fd != fd) board_fd = fd;
                if (act && !lv[sw]) tapped[sw] = 1;
                lv[sw] = (unsigned char)act;
                if (playing) {
                    if (act && is_end(sw)) { end_why = 1; end_sw = sw; }
                    if (sw == C.hold && !act) end_why = 2;
                    if (owned(sw)) {                     /* the game sees it as it was: not pressed */
                        if (act) n_held_back++;
                        b[i] = '/';
                    }
                }
            }
        } else if (L == 4 && !memcmp(b + i, "TL:P", 4) && ours_pending > 0) {
            ours_pending--;
            i = j + 1;
            continue;
        }
        memmove(b + out, b + i, j + 1 - i);
        out += j + 1 - i;
        i = j + 1;
    }
    if (out == 0 && n > 0) {                              /* all of it was ours: one line that changes nothing */
        char t[16];
        int l = snprintf(t, sizeof t, "/L:%02X\r", C.sw_left & 0xff);
        if ((size_t)l <= cap) { memcpy(b, t, (size_t)l); out = (size_t)l; }
        else { b[0] = '\r'; out = 1; }
    }
    return out;
}

static ssize_t filtered(int fd, void *buf, ssize_t r, size_t cap)
{
    if (r <= 0 || fd < 0 || fd >= MAXFD || !is_port[fd] || !C.ok) return r;
    return (ssize_t)board_in(fd, (char *)buf, (size_t)r, cap);
}

HOOK ssize_t read(int fd, void *buf, size_t n)
{
    if (!real_read) real_read = (ssize_t (*)(int, void *, size_t))real_dlsym(RTLD_NEXT, "read");
    return filtered(fd, buf, real_read(fd, buf, n), n);
}

HOOK ssize_t __read_chk(int fd, void *buf, size_t n, size_t buflen)
{
    if (!real_read_chk) real_read_chk = (ssize_t (*)(int, void *, size_t, size_t))real_dlsym(RTLD_NEXT, "__read_chk");
    return filtered(fd, buf, real_read_chk(fd, buf, n, buflen), n);
}

/* the game's lines to the board: which drivers fire on the play's buttons, and the game's own control of each */
static void game_out(char *b, size_t n)
{
    size_t i = 0;
    while (i < n) {
        size_t j = i;
        while (j < n && b[j] != '\r') j++;
        size_t L = j - i;
        if (L > 3 && b[i + 2] == ':' && (b[i] == 'D' || b[i] == 'T') && b[i + 1] == 'L') {
            char *s = b + i + 3, *e = b + j, *c1 = memchr(s, ',', (size_t)(e - s));
            int ok, d = hexval(s, (int)(e - s), &ok);
            if (ok && c1 && d >= 0 && d < NDRV) {
                if (b[i] == 'D') {
                    char *c2 = memchr(c1 + 1, ',', (size_t)(e - c1 - 1));
                    if (c2) {
                        int ok2, sw = hexval(c2 + 1, (int)(e - c2 - 1), &ok2);
                        if (ok2) drv_sw[d] = sw;
                        if (owned(sw) && dl_logged++ < 16)
                            say("the game's rule on driver %X watches switch %d (a button the play owns): %.*s", d, sw,
                                (int)L, b + i);
                    }
                } else {
                    int ok2, ctl = hexval(c1 + 1, (int)(e - c1 - 1), &ok2);
                    if (ok2) {
                        game_ctl[d] = ctl;
                        if (playing && blocked(d) && e - c1 - 1 >= 2) { c1[1] = '0'; c1[2] = '2'; n_game_tl++; }
                    }
                }
            }
        }
        i = j + 1;
    }
}

HOOK ssize_t write(int fd, const void *buf, size_t n)
{
    if (!real_write) real_write = (ssize_t (*)(int, const void *, size_t))real_dlsym(RTLD_NEXT, "write");
    if (fd < 0 || fd >= MAXFD || !is_port[fd] || !C.ok || n == 0) return real_write(fd, buf, n);
    char stack[512], *b = n <= sizeof stack ? stack : malloc(n);
    if (!b) return real_write(fd, buf, n);
    memcpy(b, buf, n);
    pthread_mutex_lock(&wr_mx);
    game_out(b, n);
    ssize_t r = real_write(fd, b, n);
    pthread_mutex_unlock(&wr_mx);
    if (b != stack) free(b);
    return r;
}

/* our own line to the board, between the game's (never inside one) */
static void board_line(const char *s)
{
    int fd = board_fd;
    if (fd < 0 || !real_write) return;
    pthread_mutex_lock(&wr_mx);
    ours_pending++;
    if (real_write(fd, s, strlen(s)) < 0) ours_pending--;
    pthread_mutex_unlock(&wr_mx);
}

static int port_path(const char *p)
{
    return p && (strstr(p, "ttyACM") || strstr(p, "ttyUSB"));
}

static void mark(int fd, const char *p)
{
    if (fd >= 0 && fd < MAXFD) is_port[fd] = (unsigned char)port_path(p);
}

HOOK int open(const char *p, int fl, ...)
{
    va_list ap;
    va_start(ap, fl);
    int mode = (fl & (O_CREAT | O_TMPFILE)) ? va_arg(ap, int) : 0;
    va_end(ap);
    if (!real_open) real_open = (int (*)(const char *, int, ...))real_dlsym(RTLD_NEXT, "open");
    int fd = real_open(p, fl, mode);
    mark(fd, p);
    return fd;
}

HOOK int open64(const char *p, int fl, ...)
{
    va_list ap;
    va_start(ap, fl);
    int mode = (fl & (O_CREAT | O_TMPFILE)) ? va_arg(ap, int) : 0;
    va_end(ap);
    if (!real_open64) real_open64 = (int (*)(const char *, int, ...))real_dlsym(RTLD_NEXT, "open64");
    int fd = real_open64(p, fl, mode);
    mark(fd, p);
    return fd;
}

HOOK int openat(int dfd, const char *p, int fl, ...)
{
    va_list ap;
    va_start(ap, fl);
    int mode = (fl & (O_CREAT | O_TMPFILE)) ? va_arg(ap, int) : 0;
    va_end(ap);
    if (!real_openat) real_openat = (int (*)(int, const char *, int, ...))real_dlsym(RTLD_NEXT, "openat");
    int fd = real_openat(dfd, p, fl, mode);
    mark(fd, p);
    return fd;
}

HOOK int close(int fd)
{
    if (!real_close) real_close = (int (*)(int))real_dlsym(RTLD_NEXT, "close");
    if (fd >= 0 && fd < MAXFD) {
        is_port[fd] = 0;
        if (fd == board_fd) board_fd = -1;
    }
    return real_close(fd);
}

/* ------------------------------------------------------------------------------------------------ a play */
static double t0, last_trig_check, both_since;
static uint32_t steps, last_sub = 0xffffffffu, last_in, clip_step;
static int clip = -1, held, nchg, frames;
static long held_at;
static uint8_t *rec;
static uint32_t rec_len;
static long holds[64];
static int nholds;
static char last_token[64];
static double draw_ms_sum;

static void flippers(int off)
{
    char s[32], said[400] = "";
    size_t k = 0;
    for (int d = 0; d < NDRV; d++) {
        /* a driver the game never sent a control for follows its DL: rule (control 00), and goes back to it */
        if (!blocked(d) || (game_ctl[d] < 0 && drv_sw[d] < 0)) continue;
        int ctl = off ? 2 : (game_ctl[d] < 0 ? 0 : game_ctl[d]);
        snprintf(s, sizeof s, "TL:%X,%02X\r", d, ctl);
        board_line(s);
        if (k < sizeof said - 12) k += (size_t)snprintf(said + k, sizeof said - k, " %X=%02X", d, ctl);
    }
    say("%s: the play's drivers %s:%s", C.slug, off ? "off" : "back as the game had them", said);
}

static void read_replay(void)
{
    char p[700], w[256];
    rec = NULL; rec_len = 0; nholds = 0;
    path_of(p, sizeof p, "replay");
    FILE *f = fopen(p, "r");
    if (!f) return;
    unsigned seed = C.seed;
    int level = 0, off = 0;
    if (!fgets(w, sizeof w, f) || sscanf(w, "seed %u level %d offset %d", &seed, &level, &off) < 1) { fclose(f); return; }
    fclose(f);
    path_of(p, sizeof p, "inputs");
    if (read_file(p, &rec, &rec_len)) { rec = NULL; return; }
    path_of(p, sizeof p, "holds");
    if ((f = fopen(p, "r"))) {
        long v;
        while (nholds < 64 && fscanf(f, " %ld", &v) == 1) holds[nholds++] = v;
        fclose(f);
    }
    C.seed = seed;
    say("%s: replay of %u steps, %d hold(s)", C.slug, rec_len, nholds);
}

static void begin(const char *why)
{
    char p[700];
    read_replay();
    int err = pvm_load(C.pack, C.pack_len);
    if (err) { say("%s: not started: the engine refused its pack (%d)", C.slug, err); return; }
    int okp = 0;
    for (int i = 0; i < C.npics; i++) {
        snprintf(p, sizeof p, "%s/%s", C.dir, C.pics[i].file);
        if (!pvm_atlas_file(C.pics[i].n, p, C.pics[i].w, C.pics[i].h, C.pics[i].nearest)) okp++;
        else say("%s: picture sheet %s did not read", C.slug, C.pics[i].file);
    }
    pvm_start(C.seed, 0);
    steps = 0; last_sub = 0xffffffffu; last_in = 0; clip = -1; held = 0; nchg = 0; frames = 0; draw_ms_sum = 0;
    end_why = 0;
    n_held_back = n_game_tl = 0;
    memset((void *)tapped, 0, sizeof tapped);
    playing = 1;
    flippers(1);
    t0 = now_s();
    say("%s: begins (%s) - %s, seed %u, %d of %d picture sheets, %s", C.slug, why, C.title, C.seed, okp, C.npics,
        rec ? "buttons from the replay" : "the cabinet's buttons");
}

static void finish(const char *why)
{
    if (!playing) return;
    playing = 0;
    flippers(0);
    long pts = (long)pvm_score() * C.pay_scale;
    if (pts < C.pay_floor) pts = C.pay_floor;
    say("%s: ends - %s; %u steps, %d frames, %.2f ms a frame to draw; its score %ld (not paid into the game's: no "
        "door to it on this machine)", C.slug, why, steps, frames, frames ? draw_ms_sum / frames : 0.0, pts);
    say("%s: %d presses of its buttons kept from the game, %d of the game's own commands to its drivers turned off",
        C.slug, n_held_back, n_game_tl);
    say("%s: END steps=%u hash=%016llx outcome=%d score=%d", C.slug, steps, (unsigned long long)pvm_hash(),
        pvm_outcome(), pvm_score());
    pvm_free();
    free(rec);
    rec = NULL;
}

static int holding(void)
{
    char p[700], go[32] = "";
    if (held) {
        path_of(p, sizeof p, "go");
        FILE *f = fopen(p, "r");
        if (f) { if (!fgets(go, sizeof go, f)) go[0] = 0; fclose(f); }
        if (atol(go) != held_at) return 1;
        held = 0;
        t0 = now_s() - steps / 60.0;
        say("%s: goes on from step %u", C.slug, pvm_step_no());
        return 0;
    }
    long sn = (long)pvm_step_no();
    for (int i = 0; i < nholds; i++)
        if (holds[i] == sn) {
            holds[i] = holds[--nholds];
            held = 1;
            held_at = sn;
            say("%s: held at step %ld", C.slug, sn);
            return 1;
        }
    return 0;
}

static void events(void)
{
    int32_t ev[64 * 4];
    int n = pvm_events(ev, 64);
    for (int k = 0; k < n; k++) {
        int t = ev[k * 4], a = ev[k * 4 + 1], b = ev[k * 4 + 2], c = ev[k * 4 + 3];
        uint32_t sn = pvm_step_no();
        if (t == EV_CLIP_START) { clip = a; clip_step = sn; say("%s: step %u clip %d (no file: it stands 120 steps)", C.slug, sn, a); }
        else if (t == EV_CLIP_STOP) clip = -1;
        else if (t == EV_PHASE_START) say("%s: step %u phase %d starts (try %d)", C.slug, sn, a, b + 1);
        else if (t == EV_PHASE_WON) say("%s: step %u phase %d WON, health %d", C.slug, sn, a, c);
        else if (t == EV_PHASE_LOST) say("%s: step %u phase %d LOST, %d tries left", C.slug, sn, a, b);
    }
}

static uint32_t buttons(void)
{
    uint32_t in = 0;
    if (lv[C.sw_left] || tapped[C.sw_left]) in |= IN_LEFT;
    if (lv[C.sw_right] || tapped[C.sw_right]) in |= IN_RIGHT;
    if (lv[C.sw_action] || tapped[C.sw_action]) in |= IN_ACTION;
    tapped[C.sw_left] = tapped[C.sw_right] = tapped[C.sw_action] = 0;
    return in;
}

static int game_has_flippers(void)
{
    for (int d = 0; d < NDRV; d++)
        if (game_ctl[d] == 0 && (drv_sw[d] == C.sw_left || drv_sw[d] == C.sw_right)) return 1;
    return 0;
}

/* once a frame, on the game's drawing thread */
static void tick(void)
{
    double now = now_s();
    if (!playing) {
        if (now - last_trig_check > 0.5) {               /* <slug>.start: a token not started on yet */
            char p[700], tok[64] = "";
            last_trig_check = now;
            path_of(p, sizeof p, "start");
            FILE *f = fopen(p, "r");
            if (f) {
                if (!fgets(tok, sizeof tok, f)) tok[0] = 0;
                fclose(f);
                tok[strcspn(tok, "\r\n")] = 0;
                if (tok[0] && strcmp(tok, last_token)) {
                    snprintf(last_token, sizeof last_token, "%s", tok);
                    begin("asked for");
                }
            }
        }
        if (!playing && C.start_ms > 0) {
            int ready = lv[C.sw_left] && lv[C.sw_right] && (C.hold < 0 || lv[C.hold]) && game_has_flippers();
            if (!ready) both_since = 0;
            else if (!both_since) both_since = now;
            else if ((now - both_since) * 1000.0 >= C.start_ms) { both_since = 0; begin("both flippers held, the ball in the shooter lane"); }
        }
        if (!playing) return;
    }
    if (end_why == 1) { char w[64]; snprintf(w, sizeof w, "switch %d (an end switch) went active", end_sw); finish(w); return; }
    if (end_why == 2) { finish("the ball left the shooter lane"); return; }
    long due = (long)((now - t0) * 60.0);
    int more = 1;
    for (int k = 0; k < 4 && (long)steps < due && more; k++) {
        if (rec && holding()) break;
        uint32_t in;
        if (rec) {
            if (steps >= rec_len) { finish("out of replayed buttons"); return; }
            in = rec[steps];
        } else {
            in = buttons();
            if (clip >= 0 && pvm_step_no() - clip_step >= 120) in |= IN_CLIP_DONE;
            if ((in & 7u) != last_in && nchg++ < 64)
                say("%s: step %u buttons %c%c%c", C.slug, pvm_step_no(), in & IN_LEFT ? 'L' : '-', in & IN_RIGHT ? 'R' : '-',
                    in & IN_ACTION ? 'A' : '-');
            last_in = in & 7u;
        }
        more = pvm_step(in);
        steps++;
        events();
    }
    if (!held && (long)steps + 4 < due) t0 = now - steps / 60.0;     /* a stall: not owed */
    if (!more) finish(pvm_outcome() == 1 ? "won" : "lost");
}

/* ------------------------------------------------------------------------------------------------ the screen */
typedef unsigned int GLenum_;
typedef unsigned int GLuint_;
typedef int GLint_;
static struct {
    void (*GetIntegerv)(GLenum_, GLint_ *);
    unsigned char (*IsEnabled)(GLenum_);
    void (*Enable)(GLenum_), (*Disable)(GLenum_);
    void (*BlendFuncSeparate)(GLenum_, GLenum_, GLenum_, GLenum_);
    void (*BlendEquationSeparate)(GLenum_, GLenum_);
    void (*Viewport)(GLint_, GLint_, GLint_, GLint_);
    void (*UseProgram)(GLuint_);
    void (*BindVertexArray)(GLuint_), (*GenVertexArrays)(GLint_, GLuint_ *);
    void (*BindBuffer)(GLenum_, GLuint_);
    void (*ActiveTexture)(GLenum_);
    void (*BindTexture)(GLenum_, GLuint_), (*GenTextures)(GLint_, GLuint_ *);
    void (*TexImage2D)(GLenum_, GLint_, GLint_, GLint_, GLint_, GLint_, GLenum_, GLenum_, const void *);
    void (*TexSubImage2D)(GLenum_, GLint_, GLint_, GLint_, GLint_, GLint_, GLenum_, GLenum_, const void *);
    void (*TexParameteri)(GLenum_, GLenum_, GLint_);
    void (*PixelStorei)(GLenum_, GLint_);
    GLuint_ (*CreateShader)(GLenum_);
    void (*ShaderSource)(GLuint_, GLint_, const char *const *, const GLint_ *);
    void (*CompileShader)(GLuint_);
    void (*GetShaderiv)(GLuint_, GLenum_, GLint_ *);
    GLuint_ (*CreateProgram)(void);
    void (*AttachShader)(GLuint_, GLuint_), (*LinkProgram)(GLuint_);
    void (*GetProgramiv)(GLuint_, GLenum_, GLint_ *);
    GLint_ (*GetUniformLocation)(GLuint_, const char *);
    void (*Uniform1i)(GLint_, GLint_);
    void (*DrawArrays)(GLenum_, GLint_, GLint_);
    void (*BindFramebuffer)(GLenum_, GLuint_);
    void (*ColorMask)(unsigned char, unsigned char, unsigned char, unsigned char);
    void (*DepthMask)(unsigned char);
    void (*BindSampler)(GLuint_, GLuint_);
    const unsigned char *(*GetString)(GLenum_);
} gl;
static int gl_state;                 /* 0 not tried, 1 ready, -1 off for good */
static GLuint_ prog, vao, tex;
static GLint_ tex_w, tex_h, u_tex;
static void *(*gpa)(const char *);

static void *glfn(const char *n)
{
    void *p = gpa ? gpa(n) : NULL;
    return p ? p : real_dlsym(RTLD_DEFAULT, n);
}

static GLuint_ shader(GLenum_ kind, const char *es_or_core, const char *body)
{
    const char *src[2] = {es_or_core, body};
    GLuint_ s = gl.CreateShader(kind);
    GLint_ ok = 0;
    gl.ShaderSource(s, 2, src, NULL);
    gl.CompileShader(s);
    gl.GetShaderiv(s, 0x8B81, &ok);
    return ok ? s : 0;
}

static int gl_init(void)
{
#define L(f) if (!(*(void **)&gl.f = glfn("gl" #f))) { say("the overlay is off: no gl" #f); return -1; }
    L(GetIntegerv) L(IsEnabled) L(Enable) L(Disable) L(BlendFuncSeparate) L(BlendEquationSeparate) L(Viewport)
    L(UseProgram) L(BindVertexArray) L(GenVertexArrays) L(BindBuffer) L(ActiveTexture) L(BindTexture) L(GenTextures)
    L(TexImage2D) L(TexSubImage2D) L(TexParameteri) L(PixelStorei) L(CreateShader) L(ShaderSource) L(CompileShader)
    L(GetShaderiv) L(CreateProgram) L(AttachShader) L(LinkProgram) L(GetProgramiv) L(GetUniformLocation) L(Uniform1i)
    L(DrawArrays) L(BindFramebuffer) L(ColorMask) L(DepthMask) L(GetString)
#undef L
    *(void **)&gl.BindSampler = glfn("glBindSampler");
    const char *ver = (const char *)gl.GetString(0x1F02);
    int es = ver && strstr(ver, "OpenGL ES");
    const char *head = es ? "#version 300 es\nprecision mediump float;\n" : "#version 330 core\n";
    GLuint_ vs = shader(0x8B31, head,
        /* the four corners of the viewport as a strip; the frame's rows run top down, GL's bottom up */
        "out vec2 uv;\nvoid main(){ vec2 p = vec2(float(gl_VertexID & 1), float(gl_VertexID >> 1));\n"
        " uv = vec2(p.x, 1.0 - p.y); gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0); }\n");
    GLuint_ fs = shader(0x8B30, head,
        "in vec2 uv; uniform sampler2D t; out vec4 o;\nvoid main(){ o = texture(t, uv); }\n");
    if (!vs || !fs) { say("the overlay is off: its program did not compile (%s)", ver ? ver : "?"); return -1; }
    prog = gl.CreateProgram();
    gl.AttachShader(prog, vs);
    gl.AttachShader(prog, fs);
    gl.LinkProgram(prog);
    GLint_ ok = 0;
    gl.GetProgramiv(prog, 0x8B82, &ok);
    if (!ok) { say("the overlay is off: its program did not link"); return -1; }
    u_tex = gl.GetUniformLocation(prog, "t");
    gl.GenVertexArrays(1, &vao);
    gl.GenTextures(1, &tex);
    say("the overlay is ready on %s", ver ? ver : "GL");
    return 1;
}

static void draw_overlay(int WW, int WH)
{
    /* the play's screen inside the game's window (a BoF window holds every display the cabinet has) */
    int X = 0, Y = 0, W = WW, H = WH;
    if (C.scr_of[0] > 0 && C.scr_of[1] > 0) {
        X = C.scr[0] * WW / C.scr_of[0]; W = C.scr[2] * WW / C.scr_of[0];
        Y = C.scr[1] * WH / C.scr_of[1]; H = C.scr[3] * WH / C.scr_of[1];
    }
    uint32_t st;
    uint8_t *px;
    if (pvm_step_no() != last_sub && pvm_submit(W, H, 0)) last_sub = pvm_step_no();
    px = pvm_take(&st);
    if (!px && !tex_w) return;
    GLint_ v[4], pr, va, ab, at, tb, smp = 0, fb, al, rl, pub, bsr, bdr, bsa, bda, ber, bea, cm[4], dm;
    unsigned char blend, sc, dt, stn, cf, srgb;
    gl.GetIntegerv(0x8B8D, &pr); gl.GetIntegerv(0x85B5, &va); gl.GetIntegerv(0x8894, &ab);
    gl.GetIntegerv(0x84E0, &at); gl.GetIntegerv(0x0BA2, v); gl.GetIntegerv(0x8CA6, &fb);
    gl.GetIntegerv(0x0CF5, &al); gl.GetIntegerv(0x0CF2, &rl); gl.GetIntegerv(0x88EF, &pub);
    gl.GetIntegerv(0x80C9, &bsr); gl.GetIntegerv(0x80C8, &bdr); gl.GetIntegerv(0x80CB, &bsa); gl.GetIntegerv(0x80CA, &bda);
    gl.GetIntegerv(0x8009, &ber); gl.GetIntegerv(0x883D, &bea); gl.GetIntegerv(0x0C23, cm); gl.GetIntegerv(0x0B72, &dm);
    blend = gl.IsEnabled(0x0BE2); sc = gl.IsEnabled(0x0C11); dt = gl.IsEnabled(0x0B71); stn = gl.IsEnabled(0x0B90);
    cf = gl.IsEnabled(0x0B44); srgb = gl.IsEnabled(0x8DB9);
    gl.ActiveTexture(0x84C0);
    gl.GetIntegerv(0x8069, &tb);
    if (gl.BindSampler) { gl.GetIntegerv(0x8919, &smp); gl.BindSampler(0, 0); }
    gl.BindFramebuffer(0x8CA9, 0);
    gl.BindTexture(0x0DE1, tex);
    if (px) {
        gl.BindBuffer(0x88EC, 0);
        gl.PixelStorei(0x0CF5, 4);
        gl.PixelStorei(0x0CF2, 0);
        if (tex_w != W || tex_h != H) {
            gl.TexImage2D(0x0DE1, 0, 0x8058, W, H, 0, 0x1908, 0x1401, px);
            gl.TexParameteri(0x0DE1, 0x2801, 0x2600); gl.TexParameteri(0x0DE1, 0x2800, 0x2600);
            gl.TexParameteri(0x0DE1, 0x2802, 0x812F); gl.TexParameteri(0x0DE1, 0x2803, 0x812F);
            tex_w = W; tex_h = H;
        } else gl.TexSubImage2D(0x0DE1, 0, 0, 0, W, H, 0x1908, 0x1401, px);
        frames++;
        draw_ms_sum += pvm_draw_ms();
        if (frames == 1) say("%s: first frame at step %u, drawn in %.2f ms (%dx%d)", C.slug, st, pvm_draw_ms(), W, H);
    }
    gl.Viewport(X, WH - Y - H, W, H);
    gl.Disable(0x0C11); gl.Disable(0x0B71); gl.Disable(0x0B90); gl.Disable(0x0B44); gl.Disable(0x8DB9);
    gl.ColorMask(1, 1, 1, 1); gl.DepthMask(0);
    gl.Enable(0x0BE2);
    gl.BlendFuncSeparate(1, 0x0303, 1, 0x0303);         /* premultiplied: out = src + dst (1 - src.a) */
    gl.BlendEquationSeparate(0x8006, 0x8006);
    gl.UseProgram(prog);
    gl.Uniform1i(u_tex, 0);
    gl.BindVertexArray(vao);
    gl.DrawArrays(5, 0, 4);
    /* everything back as the game had it */
    gl.BindVertexArray((GLuint_)va); gl.UseProgram((GLuint_)pr); gl.BindBuffer(0x8892, (GLuint_)ab);
    gl.BindBuffer(0x88EC, (GLuint_)pub); gl.PixelStorei(0x0CF5, al); gl.PixelStorei(0x0CF2, rl);
    gl.BindTexture(0x0DE1, (GLuint_)tb);
    if (gl.BindSampler) gl.BindSampler(0, (GLuint_)smp);
    gl.ActiveTexture((GLenum_)at);
    gl.BindFramebuffer(0x8CA9, (GLuint_)fb);
    gl.Viewport(v[0], v[1], v[2], v[3]);
    gl.BlendFuncSeparate((GLenum_)bsr, (GLenum_)bdr, (GLenum_)bsa, (GLenum_)bda);
    gl.BlendEquationSeparate((GLenum_)ber, (GLenum_)bea);
    gl.ColorMask((unsigned char)cm[0], (unsigned char)cm[1], (unsigned char)cm[2], (unsigned char)cm[3]);
    gl.DepthMask((unsigned char)dm);
    (blend ? gl.Enable : gl.Disable)(0x0BE2); (sc ? gl.Enable : gl.Disable)(0x0C11); (dt ? gl.Enable : gl.Disable)(0x0B71);
    (stn ? gl.Enable : gl.Disable)(0x0B90); (cf ? gl.Enable : gl.Disable)(0x0B44); (srgb ? gl.Enable : gl.Disable)(0x8DB9);
}

static void frame(int W, int H)
{
    if (!C.ok || W <= 0 || H <= 0) return;
    tick();
    if (!playing) { tex_w = tex_h = 0; return; }
    if (!gl_state) gl_state = gl_init();
    if (gl_state > 0) draw_overlay(W, H);
}

static void (*real_glx_swap)(void *, unsigned long);
static int (*real_glx_query)(void *, unsigned long, int, unsigned int *);
static unsigned (*real_egl_swap)(void *, void *);
static unsigned (*real_egl_query)(void *, void *, int, int *);
static void *(*real_glx_gpa)(const char *);

static void my_glx_swap(void *dpy, unsigned long d)
{
    unsigned int w = 0, h = 0;
    if (!real_glx_query) real_glx_query = (int (*)(void *, unsigned long, int, unsigned int *))glfn("glXQueryDrawable");
    if (!gpa) gpa = real_glx_gpa ? real_glx_gpa : (void *(*)(const char *))real_dlsym(RTLD_DEFAULT, "glXGetProcAddressARB");
    if (real_glx_query) { real_glx_query(dpy, d, 0x801D, &w); real_glx_query(dpy, d, 0x801E, &h); }
    frame((int)w, (int)h);
    real_glx_swap(dpy, d);
}

static unsigned my_egl_swap(void *dpy, void *s)
{
    int w = 0, h = 0;
    if (!gpa) gpa = (void *(*)(const char *))real_dlsym(RTLD_DEFAULT, "eglGetProcAddress");
    if (!real_egl_query) real_egl_query = (unsigned (*)(void *, void *, int, int *))real_dlsym(RTLD_DEFAULT, "eglQuerySurface");
    if (real_egl_query) { real_egl_query(dpy, s, 0x3057, &w); real_egl_query(dpy, s, 0x3056, &h); }
    frame(w, h);
    return real_egl_swap(dpy, s);
}

static void *my_glx_gpa(const char *n)
{
    void *p = real_glx_gpa(n);
    if (p && n && !strcmp(n, "glXSwapBuffers")) { real_glx_swap = (void (*)(void *, unsigned long))p; return (void *)my_glx_swap; }
    return p;
}

/* glXSwapBuffers / eglSwapBuffers as the game gets them (exported too, for a game that links them) */
HOOK void glXSwapBuffers(void *dpy, unsigned long d)
{
    if (!real_glx_swap) real_glx_swap = (void (*)(void *, unsigned long))real_dlsym(RTLD_NEXT, "glXSwapBuffers");
    my_glx_swap(dpy, d);
}

HOOK unsigned eglSwapBuffers(void *dpy, void *s)
{
    if (!real_egl_swap) real_egl_swap = (unsigned (*)(void *, void *))real_dlsym(RTLD_NEXT, "eglSwapBuffers");
    return my_egl_swap(dpy, s);
}

/* RTLD_NEXT as glibc answers it: the first object after the caller's that defines the name */
static void *next_after(const void *caller, const char *name)
{
    Dl_info di;
    struct link_map *me = NULL, *lm;
    if (!dladdr1(caller, &di, (void **)&me, RTLD_DL_LINKMAP) || !me) return NULL;
    for (lm = me->l_next; lm; lm = lm->l_next) {
        /* not the link map itself as the handle: an object loaded at start-up has no search list until it is
         * dlopen'ed (glibc's lookup on it crashes), and dlopen of a loaded one only hands its handle back */
        if (!lm->l_name || !lm->l_name[0]) continue;
        void *h = dlopen(lm->l_name, RTLD_LAZY | RTLD_NOLOAD);
        if (getenv("PADVM_TRACE")) fprintf(stderr, "padvm:   after %s: %s (%p)\n", me->l_name, lm->l_name, h);
        if (!h) continue;
        void *p = real_dlsym(h, name);
        struct link_map *at = NULL;
        Dl_info d2;
        if (p && dladdr1(p, &d2, (void **)&at, RTLD_DL_LINKMAP) && at == lm) return p;
    }
    return NULL;
}

HOOK void *dlsym(void *h, const char *name)
{
    void *p;
    if (h == RTLD_NEXT) {
        p = next_after(__builtin_return_address(0), name);
        if (getenv("PADVM_TRACE")) fprintf(stderr, "padvm: RTLD_NEXT %s from %p -> %p\n", name ? name : "?",
                                           __builtin_return_address(0), p);
    } else p = real_dlsym(h, name);
    if (!p || !name) return p;
    if (!strcmp(name, "glXSwapBuffers")) { real_glx_swap = (void (*)(void *, unsigned long))p; return (void *)my_glx_swap; }
    if (!strcmp(name, "eglSwapBuffers")) { real_egl_swap = (unsigned (*)(void *, void *))p; return (void *)my_egl_swap; }
    if (!strcmp(name, "glXGetProcAddressARB") || !strcmp(name, "glXGetProcAddress")) {
        real_glx_gpa = (void *(*)(const char *))p;
        return (void *)my_glx_gpa;
    }
    return p;
}

__attribute__((constructor)) static void padvm_init(void)
{
    for (int i = 0; i < NDRV; i++) { drv_sw[i] = -1; game_ctl[i] = -1; }
    /* only in the game: a launcher's shell and the tools it runs never load a mode */
    char exe[512] = "";
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n > 0) exe[n] = 0;
    const char *only = getenv("PADVM_ONLY");
    if (only && *only && !strstr(exe, only)) return;
    load_cfg();
}
