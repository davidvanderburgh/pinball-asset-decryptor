/* Stands in for the Raspberry Pi and the playfield, so that Pedretti's Tales of the Arabian Nights program (`pp`, a
 * 64-bit ARM program for a Raspberry Pi 5) runs under qemu-aarch64 with neither (PAD-2510).
 *
 * It is one library with four names: run_game.sh links libSDL2, libdrm, libqrencode and libscorbit_sdk to it, so the
 * program finds the 62 functions it takes from them here.
 *
 *  - display: libdrm's calls, with a plain file ($PED_FB) as the card.  The game draws its own picture into it.  The
 *    file starts with the header the Chicago Gaming rig's file has, so cgcview.py and cgcshot.py read it as it is;
 *  - sound: the game's own mixer is called at the pace a sound card would, into $PED_AUDIO (a pipe or a file), or
 *    nowhere;
 *  - the machine: switches go into the bytes the playfield board's reports land in, coils and lamps are read out of the
 *    game's own tables, and four balls move as the coils fire;
 *  - the player: $PED_CTL, a pipe, one request a line (cgcboard.py writes them):
 *        sw <11..88> 0|1        a playfield switch open / closed
 *        sys 0 <0..7> 0|1       the coin door's eight buttons         sys 1 <0..7> 0|1   F1..F8, the flippers'
 *        plunge | drain | balls reset
 *    $PED_STATE is what is up now, written 20 times a second; $PED_EVENTS a line for every coil that fires.
 *
 * Everything in the game is found by name (its symbols are exported); the few offsets are of version 0.992, the only
 * one prepare.sh lets through. */
#define _GNU_SOURCE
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

#define W 1920
#define H 1080
#define SEEN_H 448                        /* the dots end there: the rest of the screen stays black */
#define HEAD 0x10000                      /* the header's room: whole pages of any size */
#define APART 0x400000                    /* a frame's place after it */
#define BALLS 4
#define TROUGH_KICK 9
#define TROUGH 32
#define LANE 18
#define DOOR_CLOSED 22
#define ALWAYS_CLOSED 24

static uint64_t ms_now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000ull + t.tv_nsec / 1000000;
}

static void say(const char *f, ...)
{
    static int fd = -2;
    char b[300];
    va_list a;
    int n;
    if (fd == -2) fd = getenv("PED_LOG") ? open(getenv("PED_LOG"), O_WRONLY | O_CREAT | O_APPEND, 0644) : -1;
    if (fd < 0) return;
    va_start(a, f);
    n = vsnprintf(b, sizeof b - 1, f, a);
    va_end(a);
    if (n > (int)sizeof b - 2) n = sizeof b - 2;
    b[n++] = '\n';
    if (write(fd, b, n) < 0) return;
}

/* ---------------------------------------------------------------- the display card */
struct head { char magic[4]; uint32_t w, h, pitch, bpp, front, frames, nbuf, size, offset[8]; };
static struct head *head;

typedef struct { uint32_t clock; uint16_t h[5], v[5]; uint32_t vrefresh, flags, type; char name[32]; } Mode;
typedef struct { int nfb; uint32_t *fb; int ncrtc; uint32_t *crtc; int nconn; uint32_t *conn; int nenc; uint32_t *enc;
                 uint32_t minw, maxw, minh, maxh; } Res;
typedef struct { uint32_t id, enc, type, type_id; int state; uint32_t mmw, mmh; int subpixel; int nmodes; Mode *modes;
                 int nprops; uint32_t *props; uint64_t *vals; int nenc; uint32_t *encs; } Conn;
typedef struct { uint32_t id, type, crtc, crtcs, clones; } Enc;
typedef struct { uint32_t id, buffer, x, y, w, h; int valid; Mode mode; int gamma; } Crtc;
static uint32_t id_crtc = 30, id_conn = 31, id_enc = 32;
static Mode mode = {148500, {1920, 2008, 2052, 2200, 0}, {1080, 1084, 1089, 1125, 0}, 60, 0, 0, "1920x1080"};
static Res res = {0, 0, 1, &id_crtc, 1, &id_conn, 1, &id_enc, 1, 4096, 1, 4096};
static Conn conn = {31, 32, 11, 1, 1, 500, 280, 1, 1, &mode, 0, 0, 0, 1, &id_enc};
static Enc enc = {32, 2, 30, 1, 0};
static Crtc crtc;
static int handles;
static volatile int shown;

int drmGetCap(int fd, uint64_t cap, uint64_t *v) { (void)fd; (void)cap; *v = 1; return 0; }
void *drmModeGetResources(int fd) { (void)fd; return &res; }
void drmModeFreeResources(void *p) { (void)p; }
void *drmModeGetConnector(int fd, uint32_t i) { (void)fd; (void)i; return &conn; }
void drmModeFreeConnector(void *p) { (void)p; }
void *drmModeGetEncoder(int fd, uint32_t i) { (void)fd; (void)i; return &enc; }
void drmModeFreeEncoder(void *p) { (void)p; }
void *drmModeGetCrtc(int fd, uint32_t i)
{
    (void)fd; (void)i;
    crtc.id = 30; crtc.w = W; crtc.h = H; crtc.valid = 1; crtc.mode = mode;
    return &crtc;
}
void drmModeFreeCrtc(void *p) { (void)p; }
int drmModeRmFB(int fd, uint32_t fb) { (void)fd; (void)fb; return 0; }

int drmModeAddFB(int fd, uint32_t w, uint32_t h, uint8_t d, uint8_t bpp, uint32_t pitch, uint32_t handle, uint32_t *id)
{
    (void)fd; (void)w; (void)h; (void)d; (void)bpp; (void)pitch;
    *id = 100 + handle;
    return 0;
}

int drmIoctl(int fd, unsigned long req, void *arg)
{
    uint32_t *a = arg;
    if ((req & 0xff) == 0xb2) {                 /* create: height, width, bpp, flags -> handle, pitch, size */
        a[4] = (uint32_t)++handles;
        a[5] = a[1] * a[2] / 8;
        *(uint64_t *)(a + 6) = (uint64_t)a[5] * a[0];
        if (ftruncate(fd, HEAD + (off_t)APART * handles)) return -1;
        if (!head) {
            head = mmap(0, HEAD, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
            if (head == MAP_FAILED) { head = 0; return -1; }
        }
    } else if ((req & 0xff) == 0xb3) {          /* map: handle -> the offset to mmap() */
        *(uint64_t *)(a + 2) = HEAD + (uint64_t)APART * (a[0] - 1);
    }
    return 0;
}

static void board_start(void);
/* Every frame ends here.  Custom modes and video modes take this same call (padrules_z5.c), and go on to this one. */
int drmModeSetCrtc(int fd, uint32_t c, uint32_t fb, uint32_t x, uint32_t y, uint32_t *cs, int n, void *m)
{
    (void)fd; (void)c; (void)x; (void)y; (void)cs; (void)n; (void)m;
    if (head && fb > 100) {
        head->w = W; head->h = SEEN_H; head->pitch = W * 2; head->bpp = 16; head->nbuf = 1; head->size = W * 2 * H;
        head->offset[0] = HEAD + APART * (fb - 101);
        head->front = 0;
        head->frames++;
        __sync_synchronize();
        memcpy(head->magic, "CGCF", 4);
        shown++;
    }
    board_start();
    return 0;
}

/* ---------------------------------------------------------------- sound */
typedef struct { int freq; uint16_t format; uint8_t channels, silence; uint16_t samples, pad; uint32_t size;
                 void (*cb)(void *, uint8_t *, int); void *ud; } Spec;
static Spec spec;
static volatile int hushed = 1;
static uint64_t t0;

uint32_t SDL_GetTicks(void) { return (uint32_t)(ms_now() - t0); }
int SDL_Init(uint32_t f) { (void)f; t0 = ms_now(); return 0; }
void SDL_Quit(void) {}
const char *SDL_GetError(void) { return ""; }
int SDL_GetNumAudioDrivers(void) { return 1; }
const char *SDL_GetAudioDriver(int i) { (void)i; return "pad"; }
const char *SDL_GetCurrentAudioDriver(void) { return "pad"; }
const char *SDL_GetAudioDeviceName(int i, int c) { (void)i; (void)c; return "pad"; }

static void *mixer(void *unused)
{
    static uint8_t b[1 << 16];
    struct timespec t, n;
    const char *to = getenv("PED_AUDIO");
    int out = to && *to ? open(to, O_WRONLY | O_CREAT | O_NONBLOCK, 0644) : -1;
    (void)unused;
    if (to && *to) say("sound: %d Hz, %d channels, %d at a time, to %s%s", spec.freq, spec.channels, spec.samples, to,
                       out < 0 ? " (cannot open it)" : "");
    clock_gettime(CLOCK_MONOTONIC, &t);
    for (;;) {
        t.tv_nsec += 1000000000ll * spec.samples / spec.freq;
        while (t.tv_nsec >= 1000000000) { t.tv_nsec -= 1000000000; t.tv_sec++; }
        clock_gettime(CLOCK_MONOTONIC, &n);
        /* the whole program was stopped for a while (the switch window's Pause): go on from here, no burst */
        if ((n.tv_sec - t.tv_sec) * 1000 + (n.tv_nsec - t.tv_nsec) / 1000000 > 200) t = n;
        clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &t, 0);
        if (hushed) memset(b, 0, spec.size);
        else spec.cb(spec.ud, b, (int)spec.size);
        /* a pipe nobody empties loses sound, never the game's time */
        if (out >= 0 && write(out, b, spec.size) < 0 && errno != EAGAIN) { close(out); out = -1; }
    }
    return 0;
}

uint32_t SDL_OpenAudioDevice(const char *dev, int capture, const Spec *want, Spec *have, int changes)
{
    pthread_t t;
    (void)dev; (void)capture; (void)changes;
    spec = *want;
    spec.size = spec.samples * spec.channels * 2u;
    if (spec.size > 1 << 16) return 0;
    if (have) *have = spec;
    if (spec.cb) pthread_create(&t, 0, mixer, 0);
    return 2;
}
void SDL_CloseAudioDevice(uint32_t i) { (void)i; hushed = 1; }
void SDL_PauseAudioDevice(uint32_t i, int p) { (void)i; hushed = p; }
/* These three must do NOTHING: the real ones only work on the old-style sound device, which the game never opens.  With
 * a lock that really locks, the game stands still for good a moment after its loop starts. */
void SDL_PauseAudio(int p) { (void)p; }
void SDL_LockAudio(void) {}
void SDL_UnlockAudio(void) {}

/* ---------------------------------------------------------------- QR codes, Scorbit: not here */
void *QRcode_encodeData(int n, const uint8_t *d, int v, int l) { (void)n; (void)d; (void)v; (void)l; return 0; }
void QRcode_free(void *q) { (void)q; }
#define NONE(f) long f(void) { return 0; }
NONE(sb_add_game_event) NONE(sb_add_logger_callback) NONE(sb_add_mode) NONE(sb_commit) NONE(sb_config_create)
NONE(sb_config_destroy) NONE(sb_config_set_auto_download_player_pics) NONE(sb_config_set_encrypted_key)
NONE(sb_config_set_event_callback) NONE(sb_config_set_game_code_version) NONE(sb_config_set_load_key_callback)
NONE(sb_config_set_machine_id) NONE(sb_config_set_provider) NONE(sb_config_set_save_key_callback)
NONE(sb_create_game_state) NONE(sb_destroy_game_state) NONE(sb_event_config_received)
NONE(sb_event_credits_add_requested) NONE(sb_event_pricing_payments_enabled) NONE(sb_event_type)
NONE(sb_get_pair_deeplink) NONE(sb_get_status) NONE(sb_remove_mode) NONE(sb_request_pair_code)
NONE(sb_request_unpair) NONE(sb_set_active_player) NONE(sb_set_capabilities) NONE(sb_set_credits_dropped)
NONE(sb_set_credits_status) NONE(sb_set_current_ball) NONE(sb_set_game_finished) NONE(sb_set_game_started)
NONE(sb_set_score)

/* ---------------------------------------------------------------- the machine */
static uint8_t *z5, *sys, *z5io, *banks, *led;
static int (*input_of)(int), (*sol_get)(int), (*players)(uint8_t *);
static uint8_t *(*scores)(void);
static struct lampmap { uint8_t byte, mask, pad[2]; int x, led; float c[3]; uint8_t more[32]; } *ledmap;
#define LAMPS 73

static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static uint8_t want[90];                  /* closed switches, by the game's own row: 1-8 the door, 9.. the matrix */
static uint8_t flips;                     /* F1..F8 held */
static int home = BALLS, lane, play;
static uint64_t lane_at;

static int row(int w) { return w < 11 ? w : (w / 10 - 1) * 8 + w % 10 + 8; }
static int real(int w) { return w >= 11 && w <= 88 && w % 10 >= 1 && w % 10 <= 8; }
static void set(int w, int v) { want[row(w)] = v != 0; }
static void trough(void) { int i; for (i = 0; i < BALLS; i++) set(TROUGH + i, i < home); }

static void all_home(void)
{
    static const uint8_t cups[] = {25, 38, 66, 67, 68, 36, 37, 12};
    unsigned i;
    for (i = 0; i < sizeof cups; i++) set(cups[i], 0);
    home = BALLS; lane = play = 0; lane_at = 0;
    set(LANE, 0);
    trough();
}

/* what the playfield board would have sent: one bit an input, in the bytes its serial reports land in */
static void put(int z, int v)
{
    if (v) __sync_fetch_and_or(&banks[z >> 3], 1 << (z & 7));
    else __sync_fetch_and_and(&banks[z >> 3], ~(1 << (z & 7)));
}

static void report(void)
{
    /* F1..F8, which the switch map leaves out (z5_io_map_input_z5_to_wms names them): the two end-of-stroke
     * switches, the buttons (F2 right, F4 left) and the second contacts behind them (F6, F8).  They read the other way up:
     * left at 0 both buttons are HELD, and Start opens the tournament menu instead of a game.  An end-of-stroke switch
     * goes with its button, or the game reports a broken flipper */
    static const int8_t flip[8] = {64, 16, 71, 8, -1, 17, -1, 9};
    unsigned i;
    if (input_of(ALWAYS_CLOSED) == input_of(DOOR_CLOSED)) return;       /* the game has not filled in its map yet */
    for (i = 1; i < 73; i++) {
        int z = input_of((int)i);
        /* the trough, cage and lamp-spin switches are light beams: closed until something blocks them.  The game
         * turns some inputs round itself (0x10 in its flags) */
        int beam = (i >= 25 && i <= 31) || i == 46;
        if (z >= 0 && z < 80) put(z, want[i] ^ beam ^ ((*(int *)(z5io + z * 240 + 12) >> 4) & 1));
    }
    for (i = 0; i < 8; i++) if (flip[i] >= 0) put(flip[i], !((flips | (flips & 10) >> 1) >> i & 1));
}

/* A coil fired: the ball it moves.  The cups are emptied so that a switch held by hand does not stay stuck there. */
static void fired(int coil)
{
    static const struct { uint8_t coil, cup[3]; } eject[] = {
        {5, {25}}, {15, {38}}, {4, {68, 67, 66}}, {1, {36}}, {2, {37}}, {3, {12}}};
    unsigned i, k;
    if (coil == TROUGH_KICK && home && !lane && !lane_at) { home--; trough(); lane_at = ms_now() + 300; }
    for (i = 0; i < sizeof eject / sizeof *eject; i++)
        for (k = 0; eject[i].coil == coil && k < 3 && eject[i].cup[k]; k++)
            if (want[row(eject[i].cup[k])]) { set(eject[i].cup[k], 0); break; }
}

static void request(char *l)
{
    int a, b, c;
    if (sscanf(l, "sw %d %d", &a, &b) == 2 && real(a)) set(a, b);
    else if (sscanf(l, "sys %d %d %d", &a, &b, &c) == 3 && b >= 0 && b < 8) {
        if (a == 0) want[b + 1] = c != 0;
        else if (c) flips |= 1 << b;
        else flips &= ~(1 << b);
    } else if (!strcmp(l, "plunge")) {
        if (lane) { lane = 0; play++; set(LANE, 0); }
    } else if (!strcmp(l, "drain")) {
        if (play > 0 && home < BALLS) { play--; home++; trough(); }
    } else if (!strcmp(l, "balls reset")) all_home();
    else if (*l) say("not understood: %s", l);
}

static void *requests(void *unused)
{
    static char b[4096];
    const char *p = getenv("PED_CTL");
    int fd = p ? open(p, O_RDWR) : -1, n = 0;               /* RDWR: never at its end between two writers */
    (void)unused;
    while (fd >= 0) {
        char *s = b, *e;
        ssize_t got = read(fd, b + n, sizeof b - 1 - n);
        if (got <= 0) { if (got < 0 && errno == EINTR) continue; break; }
        n += got; b[n] = 0;
        pthread_mutex_lock(&mu);
        while ((e = strchr(s, '\n'))) { *e = 0; request(s); s = e + 1; }
        pthread_mutex_unlock(&mu);
        n = (int)strlen(s);
        memmove(b, s, n + 1);
        if (n == sizeof b - 1) n = 0;
    }
    return 0;
}

static int lamp_led(int w)
{
    int l = row(w) - 9, k;
    for (k = 0; k < LAMPS; k++) if (ledmap[k].byte == l / 8 && ledmap[k].mask == 1 << (l % 8)) return ledmap[k].led;
    return -1;
}

static void write_state(uint64_t sols)
{
    static char tmp[300], b[4096];
    const char *p = getenv("PED_STATE");
    uint8_t up[8] = {0}, lit[8] = {0}, st[8] = {0};
    unsigned door = 0;
    int c, r, n = 0, f, who;
    char rgb[64 * 6 + 1];
    if (!p) return;
    for (c = 0; c < 8; c++) {
        if (want[c + 1]) door |= 1u << c;
        for (r = 0; r < 8; r++) {
            int w = (c + 1) * 10 + r + 1, k = lamp_led(w);
            uint8_t col[4] = {0};
            if (want[row(w)]) up[c] |= 1 << r;
            if (k >= 0) memcpy(col, led + k * 304 + 268, 4);
            if (col[0] | col[1] | col[2]) lit[c] |= 1 << r;
            sprintf(rgb + 6 * (c * 8 + r), "%02x%02x%02x", col[0], col[1], col[2]);
        }
    }
    players(st);                                            /* how many play */
#define ADD(...) n += snprintf(b + n, sizeof b - n, __VA_ARGS__)
    ADD("sw ");
    for (c = 0; c < 8; c++) ADD("%02x", up[c]);
    ADD("\nsys %02x%02x\nlamps ", door, flips);
    for (c = 0; c < 8; c++) ADD("%02x", lit[c]);
    ADD("\nrgb %s\nsols %09llx\nframes %d\nballs trough=%d shooter=%d play=%d\n", rgb, (unsigned long long)sols, shown,
        home, lane, play);
    ADD("game over=%d up=%d ball=%d players=%d tilt=%d flippers=%d\nscores", sys[0x16d], sys[0x16f], sys[0x170], st[0],
        sys[0x16c], sys[0x6a] >> 7);
    for (who = 0; who < 4; who++) { int64_t v; memcpy(&v, scores() + 16 * who, 8); ADD(" %lld", (long long)v); }
    ADD("\n");
    snprintf(tmp, sizeof tmp, "%s.tmp", p);
    if ((f = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0644)) < 0) return;
    if (write(f, b, n) == n) rename(tmp, p);
    close(f);
}

/* The machine runs beside the game, not in its loop: a video mode that holds the game still has the buttons too. */
static void *machine(void *unused)
{
    static uint8_t was[37];
    uint64_t start = ms_now(), next = 0;
    int ev = getenv("PED_EVENTS") ? open(getenv("PED_EVENTS"), O_WRONLY | O_CREAT | O_APPEND, 0644) : -1, i;
    (void)unused;
    for (;;) {                              /* 25 and up are the flashers and the flippers, on and off all the time */
        uint64_t now = ms_now(), sols = 0;
        pthread_mutex_lock(&mu);
        for (i = 1; i <= 36; i++) {
            int on = sol_get(i) != 0;
            if (on) sols |= 1ull << (i - 1);
            if (on && !was[i]) {
                fired(i);
                if (ev >= 0 && i <= 24) dprintf(ev, "%llu sol %d\n", (unsigned long long)(now - start), i);
            }
            was[i] = on;
        }
        if (lane_at && now >= lane_at) { lane_at = 0; lane = 1; set(LANE, 1); }
        report();
        if (now >= next) { next = now + 50; write_state(sols); }
        pthread_mutex_unlock(&mu);
        usleep(900);
    }
    return 0;
}

/* Called with every frame until the game's loop is there; before the game's own power-up test of its light beams. */
static void board_start(void)
{
    static int up;
    pthread_t t;
    void *(*io)(void);
    if (up || !(z5 = dlsym(RTLD_DEFAULT, "z5")) || !*(void **)(z5 + 0x60000 + 28864)) return;
    up = 1;
    *(void **)&io = dlsym(RTLD_DEFAULT, "z5_fast_get_switchbanks");
    *(void **)&input_of = dlsym(RTLD_DEFAULT, "z5_io_map_input_wms_to_z5");
    *(void **)&sol_get = dlsym(RTLD_DEFAULT, "z5_wmsio_sol_get");
    *(void **)&players = dlsym(RTLD_DEFAULT, "sys_get_players");
    *(void **)&scores = dlsym(RTLD_DEFAULT, "NVP_get_scores");
    z5io = dlsym(RTLD_DEFAULT, "g_z5io");
    sys = dlsym(RTLD_DEFAULT, "sys");
    led = dlsym(RTLD_DEFAULT, "g_z5_led");
    ledmap = dlsym(RTLD_DEFAULT, "an_lamp_to_led_map");
    if (!io || !input_of || !sol_get || !players || !scores || !z5io || !sys || !led || !ledmap) {
        say("this is not a program the rig knows");
        return;
    }
    banks = (uint8_t *)io - 0x14516c + 0x60b618;
    all_home();
    set(DOOR_CLOSED, 1); set(ALWAYS_CLOSED, 1);
    report();
    pthread_create(&t, 0, machine, 0);
    pthread_create(&t, 0, requests, 0);
    say("the game loop is running");
}

/* ---- the Sound and video log (PAD-2754), only when run_game.sh asks: $PED_PLAYLOG, a list that is there.
 *
 * The game mixes by itself, the way the DCS sound board did. Every sound, song and piece of speech starts in one
 * routine, dcs_subc01_0181 ("start a sample"). Its first four instructions make way for a jump to heard(), and are done
 * again in a copy that goes on after them: a program where they differ is left alone, and the list says so. */
#define DCS_CUR 0x56c                     /* in the board's state: the channel whose program is being run */
#define DCS_CHANNELS 0xf8                 /* and the channels, 176 bytes each */
#define DCS_PROGRAM 8                     /* in a channel: where its program goes on */
#define DCS_RECORD 40                     /* and the sample's record: its file name is 4 bytes in */
static const uint8_t *dcs;
static int (*start_real)(int);

static void listed(const char *line, int n)
{
    int fd = open(getenv("PED_PLAYLOG"), O_WRONLY | O_APPEND | O_CLOEXEC);     /* each time: a saved game's list is new */
    if (fd < 0) return;
    if (write(fd, line, (size_t)n) < 0) n = 0;
    close(fd);
}

static int heard(int op)
{
    const uint8_t *p = *(const uint8_t **)(dcs + DCS_CHANNELS + *(const int *)(dcs + DCS_CUR) * 176 + DCS_PROGRAM);
    int ch = p[0], id = p[1] << 16 | p[2] << 8 | p[3], loops = p[4], r = start_real(op), i;
    const char *rec = ch < 16 ? *(const char **)(dcs + DCS_CHANNELS + ch * 176 + DCS_RECORD) : 0;
    char name[72], line[240];
    struct timespec t;
    if (!rec) return r;
    for (i = 0, rec += 4; i < 64 && rec[i] > 32 && rec[i] < 127 && rec[i] != '"' && rec[i] != '\\'; i++) name[i] = rec[i];
    name[i] = 0;
    clock_gettime(CLOCK_REALTIME, &t);
    listed(line, snprintf(line, sizeof line, "{\"s\": %ld.%03ld, \"k\": \"%s\", \"f\": \"%s\", \"id\": %d, \"ch\": %d%s}\n",
                          (long)t.tv_sec, t.tv_nsec / 1000000, loops != 1 || !strncmp(name, "TUNE_", 5) ? "music" : "sound", name, id, ch,
                          loops != 1 ? ", \"loop\": 1" : ""));
    return r;
}

__attribute__((constructor)) static void listen_in(void)
{
    static const char why[] = "\"log\": \"off\", \"why\": \"This version of the game starts its sounds in a way the log "
                              "does not know.\"}\n";
    uint32_t *f = dlsym(RTLD_DEFAULT, "dcs_subc01_0181"), *copy, a, b;
    char line[240];
    uintptr_t page;
    if (!getenv("PED_PLAYLOG")) return;
    /* stp x29, x30, [sp, #-0x50]!; mov x29, sp; strb w0, [sp, #0x1f]; adrp x0, <state>; add x0, x0, #<state> */
    if (!f || f[0] != 0xa9bb7bfd || f[1] != 0x910003fd || f[2] != 0x39007fe0 || (f[3] & 0x9f00001f) != 0x90000000 ||
        (f[4] & 0xffc003ff) != 0x91000000 || f[7] != 0xb9456c00) {
        listed(line, snprintf(line, sizeof line, "{\"s\": %ld, %s", (long)time(0), why));
        return;
    }
    a = f[3] >> 29 & 3, b = f[3] >> 5 & 0x7ffff;
    page = ((uintptr_t)&f[3] & ~(uintptr_t)0xfff) + ((int64_t)((uint64_t)(b << 2 | a) << 43) >> 31);
    dcs = (const uint8_t *)page + (f[4] >> 10 & 0xfff);
    copy = mmap(0, 4096, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (copy == MAP_FAILED) return;
    memcpy(copy, f, 12);
    copy[3] = 0x58000060;                 /* ldr x0, copy + 24 */
    copy[4] = 0x58000090;                 /* ldr x16, copy + 32 */
    copy[5] = 0xd61f0200;                 /* br x16 */
    *(uint64_t *)(copy + 6) = page;
    *(uint64_t *)(copy + 8) = (uintptr_t)&f[4];
    __builtin___clear_cache((char *)copy, (char *)(copy + 10));
    *(void **)&start_real = copy;
    page = (uintptr_t)f & ~(uintptr_t)0xfff;
    if (mprotect((void *)page, 0x2000, PROT_READ | PROT_WRITE | PROT_EXEC)) return;
    f[0] = 0x58000050;                    /* ldr x16, f + 8 */
    f[1] = 0xd61f0200;                    /* br x16 */
    *(uint64_t *)(f + 2) = (uintptr_t)heard;
    __builtin___clear_cache((char *)f, (char *)(f + 4));
    mprotect((void *)page, 0x2000, PROT_READ | PROT_EXEC);
}
