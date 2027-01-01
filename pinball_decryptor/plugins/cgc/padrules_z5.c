/* padrules_z5.c - custom modes (PAD-2384) inside CGC's own "z5" game program: Cactus Canyon's pin.
 *
 * The sibling of padrules_cgc.c, for the remake that is not a WPC emulator: pin is the game itself, a C program with
 * the Williams game's rules rewritten in it.  The CGC Write builds this into pad_mods/pad_rules.so and service.sh
 * preloads it.  The rules are the same core (tools/padvm/padrules.h); padrules_data.h is the project's modes, compiled;
 * cgr_title.h is the title's program and names.
 *
 * Everything is called or read by name in pin:
 *   z5_sw_get(z5_sw_wms_to_cgc_map[lin])   a switch, 1 = closed as a person means it (optos already turned round);
 *                            lin is the WPC number counted straight through: 11..88 -> 9..72
 *   z5_lamp_override(i, on)  lamp i for the next pass to the lamp board, then the game's again: asked for every tick
 *   z5_wmsio_sol_assert(n, on)  Williams coil n in the output image the game's own IRQ has just written.  The board
 *                            gets it at the coil's own power (its PWM row and the operator's setting).
 *                            (z5_sol_fire is no use in a game: the image overrides it on every pass.)
 *   sys_sound_req(n)         one of the game's own sounds
 *   NVP_get_scores()         the scores: a 64-bit number per player, 16 bytes apart
 *   sys                      the game's state: see Z5_* below
 *
 * The rules tick on the game's own thread, about once a millisecond: z5_gameloop calls the game through three
 * pointers it keeps side by side (game_gameloop, game_gameloop_post_flip, game_gameloop_post_sleep).  The third is
 * wrapped: the game's IRQ and tasks run first, then the rules, then z5 sends the outputs to the boards.  The pointers
 * are filled at power-up, after a library's constructor, so they are taken at the first frame put on the screen.
 * A video mode (vm_cgc_runtime.h) wraps the first and third the same way.  Either may go first, each calls what it
 * found.  While a video mode plays, the rules stand still with the rest of the game.
 *
 * Pedretti's Tales of the Arabian Nights (pp) is the same engine built for a 64-bit Raspberry Pi, and is the other half
 * of each #ifdef __aarch64__ here.  What differs there:
 *   - names come from dlsym: pp exports its own;
 *   - its lamps are colour LEDs, several to some lamps: a mode's lamp shows its LEDs' bottom layer only and writes
 *     its colour into that layer; the game's own setting goes back when the mode lets go;
 *   - its light-beam switches read 1 while the beam is clear: CGR_OPTOS lists them and they are turned round here;
 *   - the library is loaded by a stub at the end of pp (tools/pedretti_emu/modes/totan_stub.c), after the program is
 *     linked, so the frame call is taken in pp's own jump table instead of by name;
 *   - the app builds it once: the project's modes are data at the end of pp (core/padrules.py data_blob);
 *   - the video mode player (vm_cgc_runtime.h) is in the same library, and the project's video mode in the same data
 *     (PAD-2510): this file starts it and calls it once a frame;
 *   - so is the score feed, which the Chicago Gaming games preload as a library of its own (PAD-2736), with its settings
 *     in the same data: it gets each picture and the sound from here.
 *
 * The operator's settings page (PAD-2519) is padrules_page.h: worked from the same tick, painted as a frame is shown.
 */
#include <dlfcn.h>
#include <elf.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#ifdef __aarch64__
#include <sys/auxv.h>
#endif
#include <time.h>
#include <unistd.h>

#include "cgr_title.h"

#ifdef __aarch64__
int vmc_ped_start(const uint8_t *block, size_t len);
void vmc_ped_frame(uint32_t fb, const uint32_t *conns);
extern volatile int pad_vm_playing;
/* the score feed, the players' names and the chat's vote (tools/cgc_emu/cgc_feed.c, PAD-2736) */
void ped_feed_load(const char *text, size_t len);
void ped_feed_frame(uint32_t fb, uint8_t *p, uint32_t pitch, uint32_t w, uint32_t h);
const void *ped_feed_sound(const void *want, void *mine);
#endif

#define CGR_LOG "/tmp/pad_vm/rules.log"
#define CGR_NLIN 73                      /* the matrix 11..88 counted straight through: 9..72 */
#define CGR_NSOL 16                      /* the solenoids proper; motors, gates and flashers have other drivers */
#define CGR_GAP 250                      /* ms without a tick that is a pause (a video mode), not a slow loop */

/* "sys", the game's state */
#ifdef __aarch64__
#define Z5_FLIPPERS 0x6a
#define Z5_TILT 0x16c
#else
#define Z5_FLIPPERS 0x4e                 /* 0x80 while the flippers are on */
#define Z5_TILT 0x11c
#endif
#define Z5_GAME_OVER (Z5_TILT + 1)
#define Z5_ENDING (Z5_TILT + 2)          /* 1 from the last ball draining until its bonus is under way */
#define Z5_PLAYER_UP (Z5_TILT + 3)       /* 1..4 */
#define Z5_BALL (Z5_TILT + 4)
#define Z5_NV_PLAYERS 0x44               /* nvram_read: the players in this game */
#define Z5_ADJ_BALLS 0x81                /* the operator's balls a game */

typedef void (*z5_loop_fn)(int);
static int (*z5_sw_get)(int);
static int (*z5_sol_assert)(int, int);
static uint32_t (*z5_nvram_read)(int, int);
#ifndef CGR_FIXED
static int (*z5_get_adj_b)(int, uint8_t *);
#endif
static uint8_t *(*z5_scores)(void);
static volatile uint8_t *z5_sys;
static int (*z5_menu)(void);             /* z5_need_override: the maker's own menu is up */
#ifdef __aarch64__
struct z5_lamp_led { uint8_t col, mask, pad[2]; int32_t x, led; float rgb[3]; uint8_t more[32]; };      /* 56 bytes */
#define Z5_LAMP_LEDS 73
#define Z5_LEDS 781
#define Z5_POINTERS (0x60000 + 28848)    /* in "z5": the three loop pointers */
#define Z5_SOUND_LIMIT 0x19f
static int (*z5_swmap)(int);
static int (*z5_active)(int);            /* a flipper button by its Williams number: the game's own test of it */
static uint8_t *(*z5_buffer)(int);       /* drm_get_buffer(0..2): the memory of a screen picture */
static void (*z5_sound)(uint16_t, uint16_t);
static struct z5_lamp_led *z5_lamp_leds;
static uint8_t *z5_leds;
static uint8_t *z5_self;
static uintptr_t z5_flip_at, z5_sleep_at;
#else
static void (*z5_lamp_override)(int, int);
static int (*z5_sound_req)(int);
static int32_t *z5_swmap, *z5_lpmap;
static int (*z5_errors)(void);           /* the maker's page of board errors is up */
static uint32_t z5_flip_at, z5_sleep_at, z5_loop_at;
#endif
static z5_loop_fn cgr_real;
#ifdef CGR_FIXED
/* a build with no names (Cactus Canyon 1.1.7): the title's own list of addresses, each routine with the instruction it
 * starts with, and ARM code where the named build is Thumb.  It has no sys_get_adj_b: z5_adj_get returns the value. */
#define CGR_THUMB 0
static const struct { const char *name; uint32_t at, first; } cgr_fixed[] = CGR_FIXED;
static int (*z5_adj_get)(int);
#else
#define CGR_THUMB 1
#endif
static int cgr_ready;                    /* the names are all there: the hook can be taken */

static void cgr_log(const char *line)
{
    FILE *f;
    mkdir("/tmp/pad_vm", 0777);
    f = fopen(CGR_LOG, "a");
    if (!f) return;
    fprintf(f, "[pad] %s\n", line);
    fclose(f);
}

static uint32_t cgr_mono(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint32_t)((unsigned long)t.tv_sec * 1000ul + (unsigned long)(t.tv_nsec / 1000000));
}

/* the program's own file, for its names and its memory's bounds */
static uint8_t *cgr_exe(size_t *size)
{
    int fd = open("/proc/self/exe", O_RDONLY);
    off_t n;
    uint8_t *m;
    if (fd < 0) return 0;
    n = lseek(fd, 0, SEEK_END);
    m = mmap(NULL, (size_t)n, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    *size = (size_t)n;
    return m == MAP_FAILED ? 0 : m;
}

#ifndef __aarch64__
/* the part of pin's file loaded where address *a* is, or 0 */
static const Elf32_Phdr *cgr_part(const uint8_t *m, uint32_t a)
{
    const Elf32_Phdr *ph = (const Elf32_Phdr *)(m + ((const Elf32_Ehdr *)m)->e_phoff);
    int i;
    for (i = 0; i < ((const Elf32_Ehdr *)m)->e_phnum; i++)
        if (ph[i].p_type == PT_LOAD && a >= ph[i].p_vaddr && a - ph[i].p_vaddr < ph[i].p_memsz) return &ph[i];
    return 0;
}

/* a name's address (pin is not position independent: the value is the address; bit 0 is Thumb's own) */
#ifdef CGR_FIXED
static uint32_t cgr_sym(const uint8_t *m, const char *want)
{
    size_t i;
    for (i = 0; i < sizeof cgr_fixed / sizeof *cgr_fixed; i++) {
        uint32_t a = cgr_fixed[i].at;
        const Elf32_Phdr *p;
        if (strcmp(cgr_fixed[i].name, want)) continue;
        if (!(p = cgr_part(m, a))) return 0;
        if (cgr_fixed[i].first && (a - p->p_vaddr + 4 > p->p_filesz ||
                                   *(const uint32_t *)(m + p->p_offset + (a - p->p_vaddr)) != cgr_fixed[i].first)) return 0;
        return a;
    }
    return 0;
}
#else
static uint32_t cgr_sym(const uint8_t *m, const char *want)
{
    const Elf32_Ehdr *eh = (const Elf32_Ehdr *)m;
    const Elf32_Shdr *sh = (const Elf32_Shdr *)(m + eh->e_shoff);
    int i;
    for (i = 0; i < eh->e_shnum; i++) {
        const Elf32_Sym *s;
        const char *str;
        unsigned k;
        if (sh[i].sh_type != SHT_SYMTAB) continue;
        s = (const Elf32_Sym *)(m + sh[i].sh_offset);
        str = (const char *)(m + sh[sh[i].sh_link].sh_offset);
        for (k = 0; k < sh[i].sh_size / sizeof(Elf32_Sym); k++)
            if (s[k].st_value && !strcmp(str + s[k].st_name, want)) return s[k].st_value;
    }
    return 0;
}
#endif
#endif

/* ------------------------------------------------------------------ the rules' clock -- */

static uint32_t cgr_now = 1;             /* game time: it stands still while a video mode has the game paused */

/* ------------------------------------------------------------------ the game, read and paid -- */

static int cgr_players_raw(void)
{
    int n = (int)(z5_nvram_read(Z5_NV_PLAYERS, 1) & 0xff);
    return n >= 1 && n <= 4 ? n : 0;
}
static int cgr_up_raw(void) { int up = z5_sys[Z5_PLAYER_UP], n = cgr_players_raw(); return up >= 1 && up <= n ? up : 1; }

static int64_t cgr_score_of(int player)
{
    const uint8_t *s = z5_scores();
    int64_t v = 0;
    if (s) memcpy(&v, s + 16 * player, 8);
    return v;
}

/* ------------------------------------------------------------------ outputs the rules own -- */

#include "padrules_votes.h"               /* PAD-2580: what the chat's vote can have done */
__attribute__((visibility("default"))) struct pad_votes pad_votes;

static int8_t cgr_lamp_own[90];          /* by WPC number: -1 the game's, 0 off, 1 on */
static uint32_t cgr_lamp_rgb[90];         /* the mode's own colour, 0 the lamp's (colour lamps only) */
static uint32_t cgr_coil_until[CGR_NSOL + 1];
static uint8_t cgr_coil_held[CGR_NSOL + 1], cgr_coil_was[CGR_NSOL + 1];

static int cgr_lin(int wpc) { return (wpc / 10 - 1) * 8 + wpc % 10; }      /* 11 -> 1 .. 88 -> 64 */

#ifdef __aarch64__
/* A lamp is a full colour LED here, drawn from six layers. The slot at +0xf8 (the game's own
 * z5_led_mod: passes left, then red, green, blue) fills the bottom one, and a layer above it
 * still wins: so an owned lamp is also set to show its bottom layer alone, and gets its own
 * setting back when the mode lets go. z5_led_mod itself is no use here, it scales the colour by
 * the level the game holds the lamp at: 0 for a lamp that is off. */
static uint8_t cgr_lamp_was[Z5_LAMP_LEDS];      /* 1 + the setting the game had */

static void cgr_lamps(int ours)
{
    int i, k;
    for (i = 0; i < Z5_LAMP_LEDS; i++) {
        const struct z5_lamp_led *e = &z5_lamp_leds[i];
        float rgb[3] = {0, 0, 0};
        uint8_t *led;
        int n, dark = pad_votes.dark, bit = 0;
        while (bit < 8 && !((e->mask >> bit) & 1)) bit++;
        if (bit > 7 || e->col > 7 || e->led < 0 || e->led >= Z5_LEDS) continue;
        n = (e->col + 1) * 10 + bit + 1;
        led = z5_leds + e->led * 304;
        if (!ours || (cgr_lamp_own[n] < 0 && !dark)) {
            if (cgr_lamp_was[i]) {
                *(int32_t *)(led + 4) = cgr_lamp_was[i] - 1;
                *(int32_t *)(led + 0xf8) = 0;
                cgr_lamp_was[i] = 0;
            }
            continue;
        }
        if (!cgr_lamp_was[i]) cgr_lamp_was[i] = (uint8_t)(1 + (*(int32_t *)(led + 4) & 3));
        for (k = 0; cgr_lamp_own[n] && !dark && k < 3; k++)
            rgb[k] = cgr_lamp_rgb[n] ? (float)((cgr_lamp_rgb[n] >> (16 - 8 * k)) & 0xff) / 255.0f : e->rgb[k];
        memcpy(led + 0xfc, rgb, sizeof rgb);
        *(int32_t *)(led + 0xf8) = 20;
        *(int32_t *)(led + 4) = 2;
    }
}
#else
static void cgr_lamps(int ours)
{
    int n;
    if (!ours) return;
    for (n = 11; n <= 88; n++)
        if ((cgr_lamp_own[n] >= 0 || pad_votes.dark) && n % 10 >= 1 && n % 10 <= 8) {
            int i = z5_lpmap[cgr_lin(n)];
            if (i >= 0) z5_lamp_override(i, !pad_votes.dark && cgr_lamp_own[n]);
        }
}
#endif

static void cgr_outputs(int ours)
{
    int n;
    cgr_lamps(ours);
    for (n = 1; n <= CGR_NSOL; n++) {
        int on = ours && (cgr_coil_held[n] || (int32_t)(cgr_coil_until[n] - cgr_now) > 0);
        if (on) z5_sol_assert(n, 1);
        else if (cgr_coil_was[n]) z5_sol_assert(n, 0);      /* once: then the game's again */
        cgr_coil_was[n] = (uint8_t)on;
    }
}

/* ------------------------------------------------------------------ the rules' host -- */

static int cgr_in_game, cgr_live;        /* live: a ball in play (served, not tilted, not ending) */

static uint32_t prh_ms(void) { return cgr_now; }
static int prh_player(void) { return cgr_up_raw() - 1; }
static int prh_players(void) { int n = cgr_players_raw(); return n ? n : 1; }
static int prh_ball(void) { return cgr_live ? (z5_sys[Z5_BALL] ? z5_sys[Z5_BALL] : 1) : 0; }
static int prh_balls(void)
{
#ifdef CGR_FIXED
    int n = z5_adj_get(Z5_ADJ_BALLS);
#else
    uint8_t n = 0;
    z5_get_adj_b(Z5_ADJ_BALLS, &n);
#endif
    return n >= 1 && n <= 10 ? n : 0;
}
static uint64_t prh_score(void) { return (uint64_t)cgr_score_of(cgr_up_raw() - 1); }
static void prh_award(uint32_t p)
{
    uint8_t *s = z5_scores();
    int64_t v;
    if (!s) return;
    s += 16 * (cgr_up_raw() - 1);
    memcpy(&v, s, 8);
    v += (int64_t)p;                     /* as the game's own sys_add_points does */
    memcpy(s, &v, 8);
}
static void prh_lamp(int id, int on, uint32_t rgb)
{
    if (id < 11 || id > 88) return;
    cgr_lamp_own[id] = (int8_t)(on < 0 ? -1 : on ? 1 : 0);
    cgr_lamp_rgb[id] = rgb;              /* Cactus Canyon's lamps are single colour: not used there */
}
static void prh_coil(int id, int ms) { if (id >= 1 && id <= CGR_NSOL) cgr_coil_until[id] = cgr_now + (uint32_t)ms; }
static void prh_hold(int id, int on) { if (id >= 1 && id <= CGR_NSOL) cgr_coil_held[id] = (uint8_t)(on != 0); }
#ifdef __aarch64__
static void prh_sound(int id) { if (id > 0 && id < Z5_SOUND_LIMIT) z5_sound((uint16_t)id, (uint16_t)id); }
#else
static void prh_sound(int id) { if (id > 0) z5_sound_req(id); }
#endif
static int prh_ball_save(int s) { (void)s; return 0; }       /* the game keeps its ball save to itself */
static int prh_busy(void) { return 0; }
static void prh_say(const char *l)
{
    char line[300];
    if (!strncmp(l, "[pad] ", 6)) l += 6;                    /* the core's own mark: one is enough */
    snprintf(line, sizeof line, "%s: %s", CGR_SLUG, l);
    cgr_log(line);
}

#define PR_HOST_LEVELS                   /* the settings page's values (padpage.h) */
struct pr_lrow;
static const struct pr_lrow *prh_levels(int i);
static int prh_coop(void);
static int prh_idle(void);
static int prh_cvd(void);

/* ------------------------------------------------------------------ quiet hours (PAD-2545) */
/* The sound is turned down where the program hands it over: SDL's own callback fills the buffer, and pq_s16 scales it
 * after (padquiet_sdl.h). The shaker is a count of milliseconds left that the program's 1 ms interrupt runs down, so holding it is
 * setting that to 0. Cactus Canyon has no knocker coil (its knocker is a sound); Arabian Nights reads its knocker's coil
 * number from "hook" each time, where 0 is a machine without one. */
#define PR_HOST_QUIET
#define Z5_SHAKER_LEFT 3                 /* in "g_shaker", whole numbers: tick, running, level, ms left, strength */
#ifdef __aarch64__
#define Z5_SHAKER_ASKED 540              /* the shaker on the serial board: a request is waiting; its strength */
#define Z5_SHAKER_STRENGTH 544
#define Z5_HOOK_KNOCKER 12               /* in "hook": the knocker's coil */
static volatile uint8_t *z5_hook;
#endif
static volatile int32_t *z5_shaker;
static int (*z5_rtc_diff)(void);         /* seconds the operator's clock is ahead of the board's */

static int prh_clock(int *hh, int *mm)
{
    time_t t = time(0) + (z5_rtc_diff ? z5_rtc_diff() : 0);
    struct tm tm;
    if (!localtime_r(&t, &tm)) return 0;
    *hh = tm.tm_hour; *mm = tm.tm_min;
    return tm.tm_year + 1900;
}
static void prh_quiet_edge(int on) { (void)on; }              /* cgr_quiet and cgr_fill read PQ.on themselves */
static int prh_quiet(void);

#include "padrules.h"

/* every tick, video mode or not */
static void cgr_quiet(void)
{
    pq_tick();
#ifdef __aarch64__
    {
        static uint8_t coil;             /* the knocker's, while it is taken away */
        if (PQ.on && z5_hook[Z5_HOOK_KNOCKER]) { coil = z5_hook[Z5_HOOK_KNOCKER]; z5_hook[Z5_HOOK_KNOCKER] = 0; }
        else if (!PQ.on && coil) { z5_hook[Z5_HOOK_KNOCKER] = coil; coil = 0; }
    }
#endif
    if (!PQ.on) return;
    if (z5_shaker[Z5_SHAKER_LEFT] > 0 && pq_hold(PQ_SHAKER)) z5_shaker[Z5_SHAKER_LEFT] = 0;
#ifdef __aarch64__
    {
        volatile uint8_t *s = (volatile uint8_t *)z5_shaker;
        if (s[Z5_SHAKER_ASKED] && *(volatile uint16_t *)(s + Z5_SHAKER_STRENGTH) && pq_hold(PQ_SHAKER))
            s[Z5_SHAKER_ASKED] = 0;          /* a request of no strength is "stop": that one goes out */
    }
#endif
}

#include "padquiet_sdl.h"
#ifdef __aarch64__
/* the modes' data, at the end of the program's file: core/padrules.py data_blob() and tools/pedretti_emu/modes write it */
struct cgr_tail { uint64_t stock, lib_at, lib_len, data_at, data_len; char mark[8]; };
struct cgr_blob { char mark[4]; uint32_t size_data, size_mode, size_page, page, relocs, at, len; uint32_t reloc[]; };
static const struct pr_data *cgr_data;
static struct pr_page cgr_page;
#define CGR_DATA (*cgr_data)
#define CGR_PAGE cgr_page
#define PR_PAGE cgr_page                 /* padrules_votes.h's names for it */
#define PR_NAMED (cgr_page.rows & 1)     /* the page has the Handicap rows: title.cfg has the option on (PAD-2736) */

/* with a video mode or the score feed the data is this, the modes' data from +16 (none: 0 long), then the video mode's
 * from the next multiple of 16 and the feed's settings from the one after it; without them it is the modes' data alone */
struct cgr_both { char mark[4]; uint32_t rules, video, feed; };
static uint8_t *cgr_video;
static size_t cgr_video_len;
static char *cgr_feed;                   /* scorefeed.cfg, as plugins/pedretti/score_feed.py writes it */
static size_t cgr_feed_len;

static int cgr_load_data(void)
{
    size_t size = 0;
    uint8_t *m = cgr_exe(&size), *d = 0;
    struct cgr_tail t;
    const struct cgr_blob *b;
    uint32_t i;
    if (!m) return 0;
    if (size <= sizeof t) goto out;
    memcpy(&t, m + size - sizeof t, sizeof t);
    if (memcmp(t.mark, "PADRULES", 8) || t.data_at > size || t.data_len > size - t.data_at || t.data_len < sizeof(struct cgr_both)) goto out;
    if (!memcmp(m + t.data_at, "PRV1", 4)) {
        struct cgr_both v;
        size_t at;
        memcpy(&v, m + t.data_at, sizeof v);
        at = sizeof v + (((size_t)v.rules + 15) & ~(size_t)15);
        if (at > t.data_len || v.video > t.data_len - at) goto out;
        if (v.video && (cgr_video = malloc(v.video))) {
            memcpy(cgr_video, m + t.data_at + at, v.video);
            cgr_video_len = v.video;
        }
        at += ((size_t)v.video + 15) & ~(size_t)15;
        if (v.feed && at <= t.data_len && v.feed <= t.data_len - at && (cgr_feed = malloc(v.feed))) {
            memcpy(cgr_feed, m + t.data_at + at, v.feed);
            cgr_feed_len = v.feed;
        }
        t.data_at += sizeof v;
        t.data_len = v.rules;
    }
    if (t.data_len < sizeof *b) goto out;
    b = (const struct cgr_blob *)(m + t.data_at);
    if (memcmp(b->mark, "PRB2", 4) || b->size_data != sizeof(struct pr_data) || b->size_mode != sizeof(struct pr_mode) ||
        b->size_page != sizeof cgr_page || b->page > b->len || b->len - b->page < sizeof cgr_page ||
        b->at > t.data_len || b->len > t.data_len - b->at || b->relocs > (b->at - sizeof *b) / 4 || b->len < sizeof(struct pr_data)) goto out;
    if (!(d = malloc(b->len))) goto out;
    memcpy(d, (const uint8_t *)b + b->at, b->len);
    for (i = 0; i < b->relocs; i++) {    /* places that hold "so far into the data": now addresses */
        uint64_t v;
        if (b->reloc[i] > b->len - 8) goto bad;
        memcpy(&v, d + b->reloc[i], 8);
        if (v >= b->len) goto bad;
        v += (uint64_t)(uintptr_t)d;
        memcpy(d + b->reloc[i], &v, 8);
    }
    memcpy(&cgr_page, d + b->page, sizeof cgr_page);
    cgr_data = (const struct pr_data *)d;
    goto out;
bad:
    free(d);
out:
    munmap(m, size);
    return cgr_data != 0 || cgr_video != 0 || cgr_feed != 0;
}
#else
#include "padrules_data.h"
#define CGR_DATA PR_DATA
#define CGR_PAGE PR_PAGE
#endif

/* ------------------------------------------------------------------ one tick on the game's thread -- */

static uint8_t cgr_sw_was[CGR_NLIN];
#ifdef __aarch64__
static int cgr_closed(int lin)
{
    static const uint8_t optos[] = CGR_OPTOS;        /* counted straight through, as lin */
    int i = z5_swmap(lin), on;
    unsigned k;
    if (i < 0 || i > 0x50) return 0;
    on = z5_sw_get(i) == 1;
    for (k = 0; k < sizeof optos; k++) if (optos[k] == lin) return !on;
    return on;
}
#else
static int cgr_closed(int lin) { int i = z5_swmap[lin]; return i >= 0 && i <= 0x60 && z5_sw_get(i) == 1; }
#endif

/* ------------------------------------------------------------------ the settings page -- */

static volatile int *cgr_vm_playing;     /* a video mode has the game paused */
#ifdef __aarch64__
static int cgr_flipper(int id) { return z5_active(id) != 0; }
static int cgr_menu_up(void) { return (cgr_vm_playing && *cgr_vm_playing) || z5_menu() != 0; }
#else
static int cgr_flipper(int id) { return cgr_closed(id); }
static int cgr_menu_up(void) { return (cgr_vm_playing && *cgr_vm_playing) || z5_menu() || z5_errors(); }
#endif
#ifdef PR_NAMED
#define PG_NAMED                         /* PAD-2690: a player's name may bring their handicap (padrules_votes.h) */
#endif
#include "padrules_page.h"

#ifdef __aarch64__
/* Insert colours for colour blind players (PAD-2513). The library draws each lamp as its level times the colour in this
 * table (z5_led_map_wms, every pass), and cgr_lamps lights a mode's lamp from it too: moving the table's colours
 * recolours both. The operator can change the choice on the settings page, so the game's own colours are kept and every
 * change is worked out from them. The table is in the program's writable data. A light show that sets an LED itself,
 * without the table, keeps its own colours, and so does a mode's lamp with a lamp_color of its own (cgr_lamps). */
static void cgr_recolour(void)
{
    static float stock[Z5_LAMP_LEDS][3];
    static int now;                      /* what the table shows: PR_CVD_* or 3, the game's own colours at first */
    int i, k, want = PG.cvd ? PG.cvd : lc_on ? 3 : 0;            /* 3: the project's own colours (PAD-2635) */
    for (i = 11; want == 3 && i <= 88; i++)
        if (cgr_lamp_own[i] > 0) pr_lamp_kept(i, cgr_lamp_rgb[i]);
    if (want == now) return;
    for (i = 0; !now && i < Z5_LAMP_LEDS; i++) memcpy(stock[i], z5_lamp_leds[i].rgb, sizeof stock[i]);
    now = want;
    for (i = 0; i < Z5_LAMP_LEDS; i++) {
        float *c = z5_lamp_leds[i].rgb, top = 0;
        uint32_t rgb = 0;
        memcpy(c, stock[i], sizeof stock[i]);
        for (k = 0; k < 3; k++)
            if (c[k] > top) top = c[k];
        if (!want || !(top > 0)) continue;
        for (k = 0; k < 3; k++)
            rgb = rgb << 8 | (uint32_t)(c[k] > 0 ? c[k] / top * 255.0f + 0.5f : 0);
        for (k = 0; k < 7 && !(z5_lamp_leds[i].mask >> k & 1); k++) ;
        rgb = want == 3 ? pr_lamp_map((z5_lamp_leds[i].col + 1) * 10 + k + 1, rgb) : pr_cvd(rgb, want);
        for (k = 0; k < 3; k++)
            c[k] = (float)(rgb >> (16 - 8 * k) & 0xff) / 255.0f * top;
    }
}
#endif

static int cgr_wpc(int lin) { return ((lin - 9) / 8 + 1) * 10 + (lin - 9) % 8 + 1; }      /* 9 -> 11 .. 72 -> 88 */
static void cgr_seed(void) { int l; for (l = 9; l < CGR_NLIN; l++) cgr_sw_was[l] = (uint8_t)cgr_closed(l); }

static void cgr_ball_over(void)
{
    if (cgr_live) { pr_ball_end(); cgr_live = 0; }
}

static void pv_unpay(uint64_t points)
{
    uint8_t *s = z5_scores();
    int64_t v = cgr_score_of(cgr_up_raw() - 1);
    if (!s) return;
    v = v > (int64_t)points ? v - (int64_t)points : 0;
    memcpy(s + 16 * (cgr_up_raw() - 1), &v, 8);
}
#define PV_HOST
#include "padrules_votes.h"

static void cgr_tick(void)
{
    static uint32_t last;
    static int begun, frozen, up_was, tilt_was;
    uint32_t t = cgr_mono(), gap = t - last;
    int lin, players;

    if (!begun) {
        begun = 1; gap = 0;
#ifdef __aarch64__
        cgr_vm_playing = &pad_vm_playing;
#else
        cgr_vm_playing = (volatile int *)dlsym(RTLD_DEFAULT, "pad_vm_playing");
#endif
        memset(cgr_lamp_own, -1, sizeof cgr_lamp_own);
        cgr_seed();
        pg_init();
        pr_init(&CGR_DATA);
        pv_init();
        PR_SAY("%d custom modes ready in the game program (" CGR_MAKER ")", CGR_DATA.count);
    }
    last = t;
    cgp_tick(cgr_in_game);
    cgr_quiet();
#ifdef __aarch64__
    cgr_recolour();
#endif
    if (cgr_vm_playing && *cgr_vm_playing) {     /* a video mode has the game paused: let go of everything and wait */
        if (!frozen) cgr_outputs(0);
        frozen = 1;
        return;
    }
    if (frozen || gap > CGR_GAP) { cgr_seed(); frozen = 0; gap = 1; }
    cgr_now += gap;

    /* the game: its own flags say when it starts and ends, and each ball with it */
    players = z5_sys[Z5_GAME_OVER] ? 0 : cgr_players_raw();
    if (players && !cgr_in_game) {
        cgr_in_game = 1; cgr_live = 0;
        pg_game_start();
        pr_game_start();
    } else if (!players && cgr_in_game) {
        cgr_ball_over();
        cgr_in_game = 0;
        pr_game_end();
    }
    if (cgr_in_game) {
        int tilt = z5_sys[Z5_TILT] != 0;
        if (tilt && !tilt_was && cgr_live) { pr_tilt(); cgr_live = 0; }
        if (z5_sys[Z5_ENDING] || (cgr_live && cgr_up_raw() != up_was)) cgr_ball_over();
        tilt_was = tilt;
        if (!cgr_live && !tilt && !z5_sys[Z5_ENDING] && (z5_sys[Z5_FLIPPERS] & 0x80)) {
            cgr_live = 1;                /* the game turns the flippers off as a ball ends and on as the next starts */
            up_was = cgr_up_raw();
            pr_ball_start();
        }
    }
    for (lin = 9; lin < CGR_NLIN; lin++) {
        int c = cgr_closed(lin);
        if (c && !cgr_sw_was[lin] && cgr_live) pr_switch(cgr_wpc(lin));
        cgr_sw_was[lin] = (uint8_t)c;
    }
    pr_tick();
    pv_tick();
    cgr_outputs(1);
}

static void cgr_post_sleep(int a)
{
    cgr_real(a);                         /* the game's 1 ms IRQ and its tasks (or a video mode's hold on them) */
    cgr_tick();
}

/* ------------------------------------------------------------------ the hook -- */

#ifdef __aarch64__
/* the three pointers are at a fixed place in "z5"; the middle one tells that they are filled in, and that this is
 * the program the place was read from */
static void cgr_take_hook(void)
{
    uintptr_t *at = (uintptr_t *)(void *)(z5_self + Z5_POINTERS);
    if (cgr_real || !cgr_ready || at[1] != z5_flip_at || !at[2]) return;
    cgr_real = (z5_loop_fn)at[2];
    at[2] = (uintptr_t)cgr_post_sleep;
}

typedef int (*cgr_crtc_fn)(int, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t *, int, void *);
static cgr_crtc_fn cgr_crtc_real;

/* the picture's memory: z5_video_flip hands over a pointer into its own screen record (the screen's outputs, at +0xcc),
 * whose three pictures, 40 bytes each from +0x10, hold their memory at +0x18 and their id at +0x20 */
static uint8_t *cgr_picture(uint32_t fb, const uint32_t *conns)
{
    const uint8_t *dev = (const uint8_t *)conns - 0xcc;
    int i;
    for (i = 0; conns && i < 3; i++) {
        const uint8_t *b = dev + 0x10 + 40 * i;
        uint8_t *p = z5_buffer(i);
        if (p && *(const uint32_t *)(b + 0x20) == fb && *(uint8_t *const *)(b + 0x18) == p) return p;
    }
    return 0;
}

static uint32_t cgp_shown(int fd, uint32_t fb, const uint32_t *conns)
{
    uint8_t *p = PG.open ? cgr_picture(fb, conns) : 0;
    return p ? cgp_show(fd, fb, p, 1920 * 2, 1920, 1080) : cgp_show(fd, fb, 0, 0, 0, 0);
}

static int cgr_crtc(int fd, uint32_t crtc, uint32_t fb, uint32_t x, uint32_t y, uint32_t *conns, int n, void *mode)
{
    vmc_ped_frame(fb, conns);            /* first: it takes its hooks before the modes take theirs */
    cgr_take_hook();
    if (cgr_feed) ped_feed_frame(fb, cgr_picture(fb, conns), 1920 * 2, 1920, 1080);
    fb = cgp_shown(fd, fb, conns);
    return cgr_crtc_real(fd, crtc, fb, x, y, conns, n, mode);
}

/* the program opening its sound */
typedef uint32_t (*cgr_open_fn)(const char *, int, const struct pq_spec *, struct pq_spec *, int);
static cgr_open_fn cgr_open_real;
static uint32_t cgr_open(const char *dev, int capture, const struct pq_spec *want, struct pq_spec *got, int allowed)
{
    struct pq_spec mine, voiced;
    if (!capture && cgr_feed) {          /* the voices first, so quiet hours turns them down too */
        const struct pq_spec *w = ped_feed_sound(want, &voiced);
        if (w != want) { want = w; allowed = 0; }       /* what is mixed into is the sound asked for */
    }
    return cgr_open_real(dev, capture, capture || !cgr_ready ? want : pq_sdl_ours(want, &mine), got, allowed);
}

/* the program's jump table entries for the call that shows a frame, and the one that opens the sound */
static int cgr_take_frames(void)
{
    const Elf64_Phdr *ph = (const Elf64_Phdr *)getauxval(AT_PHDR);
    size_t i, n = getauxval(AT_PHNUM), size = 0;
    const Elf64_Dyn *d = 0;
    const Elf64_Rela *rel = 0;
    const Elf64_Sym *sym = 0;
    const char *str = 0;
    uintptr_t base = 0;
    int found = 0;
    if (!ph) return 0;
    for (i = 0; i < n; i++) if (ph[i].p_type == PT_PHDR) base = (uintptr_t)ph - ph[i].p_vaddr;
    for (i = 0; i < n; i++) if (ph[i].p_type == PT_DYNAMIC) d = (const Elf64_Dyn *)(base + ph[i].p_vaddr);
    if (!base || !d) return 0;
#define CGR_AT(v) ((v) < base ? base + (v) : (v))       /* the loader has made some of these addresses, not all */
    for (; d->d_tag != DT_NULL; d++) {
        if (d->d_tag == DT_JMPREL) rel = (const Elf64_Rela *)CGR_AT(d->d_un.d_ptr);
        else if (d->d_tag == DT_PLTRELSZ) size = d->d_un.d_val / sizeof *rel;
        else if (d->d_tag == DT_SYMTAB) sym = (const Elf64_Sym *)CGR_AT(d->d_un.d_ptr);
        else if (d->d_tag == DT_STRTAB) str = (const char *)CGR_AT(d->d_un.d_ptr);
    }
    cgr_crtc_real = (cgr_crtc_fn)dlsym(RTLD_DEFAULT, "drmModeSetCrtc");
    if (!rel || !sym || !str || !cgr_crtc_real) return 0;
    cgr_open_real = (cgr_open_fn)dlsym(RTLD_DEFAULT, "SDL_OpenAudioDevice");
    for (i = 0; i < size; i++) {
        const char *name = str + sym[ELF64_R_SYM(rel[i].r_info)].st_name;
        uintptr_t *slot = (uintptr_t *)(base + rel[i].r_offset);
        if (cgr_open_real && !strcmp(name, "SDL_OpenAudioDevice")) *slot = (uintptr_t)cgr_open;
        if (!strcmp(name, "drmModeSetCrtc")) { *slot = (uintptr_t)cgr_crtc; found = 1; }
    }
    return found;
}
#else
/* the three pointers side by side in pin's memory: the middle one is always the game's own, the outer two may be
 * a video mode's, which lie outside pin */
static int cgr_slot(const uint8_t *m, uint32_t v, uint32_t own)
{
    return (v | CGR_THUMB) == own || (v > 0xffff && !cgr_part(m, v));
}

static void cgr_take_hook(void)
{
    static int tries;
    const Elf32_Phdr *ph;
    uint32_t *found = 0;
    size_t size = 0;
    uint8_t *m;
    int i;
    if (cgr_real || !cgr_ready) return;
    if (++tries > 600) {
        cgr_log(CGR_SLUG ": the game's loop was not found: the custom modes stay off");
        cgr_ready = 0;
        return;
    }
    if (!(m = cgr_exe(&size))) return;
    ph = (const Elf32_Phdr *)(m + ((const Elf32_Ehdr *)m)->e_phoff);
    for (i = 0; i < ((const Elf32_Ehdr *)m)->e_phnum && !found; i++) {
        uint32_t *w, *end;
        if (ph[i].p_type != PT_LOAD || !(ph[i].p_flags & PF_W)) continue;
        w = (uint32_t *)(uintptr_t)((ph[i].p_vaddr + 3) & ~3u);
        end = (uint32_t *)(uintptr_t)(ph[i].p_vaddr + ph[i].p_memsz - 8);
        for (; w < end && !found; w++)
            if ((w[1] | CGR_THUMB) == z5_flip_at && cgr_slot(m, w[0], z5_loop_at) && cgr_slot(m, w[2], z5_sleep_at)) found = w;
    }
    munmap(m, size);
    if (!found) return;
    cgr_real = (z5_loop_fn)(uintptr_t)found[2];
    found[2] = (uint32_t)(uintptr_t)cgr_post_sleep;
}

int drmModeSetCrtc(int fd, uint32_t crtc, uint32_t fb, uint32_t x, uint32_t y, uint32_t *conns, int n, void *mode)
{
    static int (*real)(int, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t *, int, void *);
    if (!real)
        real = (int (*)(int, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t *, int, void *))dlsym(RTLD_NEXT, "drmModeSetCrtc");
    cgr_take_hook();
    fb = cgp_frame(fd, fb);
    return real ? real(fd, crtc, fb, x, y, conns, n, mode) : -1;
}

int SDL_OpenAudio(const struct pq_spec *want, struct pq_spec *got)
{
    static int (*real)(const struct pq_spec *, struct pq_spec *);
    struct pq_spec mine;
    if (!real) real = (int (*)(const struct pq_spec *, struct pq_spec *))dlsym(RTLD_NEXT, "SDL_OpenAudio");
    return real ? real(cgr_ready ? pq_sdl_ours(want, &mine) : want, got) : -1;
}
#endif

#ifdef __aarch64__
#define CGR_TAKE(var, type, name) ((var = (type)(uintptr_t)dlsym(RTLD_DEFAULT, name)) != 0)
#else
#define CGR_TAKE(var, type, name) ((var = (type)(uintptr_t)cgr_sym(m, name)) != 0)
#endif

__attribute__((constructor)) static void cgr_init(void)
{
    char exe[256];
    const char *base;
    size_t size = 0;
    uint8_t *m;
    int ok;
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n <= 0) return;
    exe[n] = 0;
    base = strrchr(exe, '/');
    if (strcmp(base ? base + 1 : exe, CGR_PROGRAM)) return;  /* the start script's nice, and anything else */
#ifdef __aarch64__
    (void)size; (void)m;
    ok = CGR_TAKE(z5_sw_get, int (*)(int), "z5_sw_get") &&
         CGR_TAKE(z5_sol_assert, int (*)(int, int), "z5_wmsio_sol_assert") &&
         CGR_TAKE(z5_sound, void (*)(uint16_t, uint16_t), "ssr_continue") &&
         CGR_TAKE(z5_nvram_read, uint32_t (*)(int, int), "z5_nvram_read") &&
         CGR_TAKE(z5_get_adj_b, int (*)(int, uint8_t *), "sys_get_adj_b") &&
         CGR_TAKE(z5_scores, uint8_t *(*)(void), "NVP_get_scores") &&
         CGR_TAKE(z5_sys, volatile uint8_t *, "sys") &&
         CGR_TAKE(z5_self, uint8_t *, "z5") &&
         CGR_TAKE(z5_swmap, int (*)(int), "z5_io_map_input_wms_to_z5") &&
         CGR_TAKE(z5_leds, uint8_t *, "g_z5_led") &&
         CGR_TAKE(z5_lamp_leds, struct z5_lamp_led *, "an_lamp_to_led_map") &&
         CGR_TAKE(z5_flip_at, uintptr_t, "game_gameloop_post_flip") &&
         CGR_TAKE(z5_sleep_at, uintptr_t, "game_gameloop_post_sleep") &&
         CGR_TAKE(z5_menu, int (*)(void), "z5_need_override") &&
         CGR_TAKE(z5_active, int (*)(int), "sys_switch_active_test") &&
         CGR_TAKE(z5_buffer, uint8_t *(*)(int), "drm_get_buffer") &&
         CGR_TAKE(z5_hook, volatile uint8_t *, "hook") &&
         CGR_TAKE(z5_shaker, volatile int32_t *, "g_shaker") &&
         CGR_TAKE(z5_rtc_diff, int (*)(void), "z5_fram_get_RTC_diff") &&
         cgr_load_data() && cgr_take_frames();
#else
    if (!(m = cgr_exe(&size))) return;
    ok = CGR_TAKE(z5_sw_get, int (*)(int), "z5_sw_get") &&
         CGR_TAKE(z5_lamp_override, void (*)(int, int), "z5_lamp_override") &&
         CGR_TAKE(z5_sol_assert, int (*)(int, int), "z5_wmsio_sol_assert") &&
         CGR_TAKE(z5_sound_req, int (*)(int), "sys_sound_req") &&
         CGR_TAKE(z5_nvram_read, uint32_t (*)(int, int), "nvram_read") &&
#ifdef CGR_FIXED
         CGR_TAKE(z5_adj_get, int (*)(int), "z5_adj_get") &&
#else
         CGR_TAKE(z5_get_adj_b, int (*)(int, uint8_t *), "sys_get_adj_b") &&
#endif
         CGR_TAKE(z5_scores, uint8_t *(*)(void), "NVP_get_scores") &&
         CGR_TAKE(z5_sys, volatile uint8_t *, "sys") &&
         CGR_TAKE(z5_swmap, int32_t *, "z5_sw_wms_to_cgc_map") &&
         CGR_TAKE(z5_lpmap, int32_t *, "z5_lp_wms_to_cgc_map") &&
         CGR_TAKE(z5_menu, int (*)(void), "z5_need_override") &&
         CGR_TAKE(z5_errors, int (*)(void), "z5_spi_need_show_errors") &&
         CGR_TAKE(z5_shaker, volatile int32_t *, "g_shaker") &&
         CGR_TAKE(z5_rtc_diff, int (*)(void), "z5_fram_get_RTC_diff") &&
         CGR_TAKE(z5_loop_at, uint32_t, "game_gameloop") &&
         CGR_TAKE(z5_flip_at, uint32_t, "game_gameloop_post_flip") &&
         CGR_TAKE(z5_sleep_at, uint32_t, "game_gameloop_post_sleep");
    munmap(m, size);
#endif
    if (!ok) {
        cgr_log(CGR_SLUG ": this program is not the remake the modes were built for: they stay off");
        return;
    }
#ifndef __aarch64__
    z5_loop_at |= CGR_THUMB; z5_flip_at |= CGR_THUMB; z5_sleep_at |= CGR_THUMB;
#endif
#ifdef __aarch64__
    if (cgr_video) vmc_ped_start(cgr_video, cgr_video_len);
    if (cgr_feed) ped_feed_load(cgr_feed, cgr_feed_len);
    if (!cgr_data) return;               /* a video mode or the score feed and no custom modes */
#endif
    cgr_ready = 1;
}
