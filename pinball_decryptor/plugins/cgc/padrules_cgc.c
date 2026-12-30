/* padrules_cgc.c - custom modes (PAD-2162) inside a Chicago Gaming remake's own program.
 *
 * The CGC Write builds this into pad_mods/pad_rules.so (the PAD-877 mod build, against the card's own glibc) and the
 * game's start script preloads it beside any video mode.  The rules themselves are tools/padvm/padrules.h, the same
 * core as Spike 1's; padrules_data.h is the project's modes, compiled; cgr_title.h is the title's addresses.
 *
 * The 6809 remakes (Medieval Madness, Attack From Mars, Monster Bash) run emumm, a WPC emulator running the Williams
 * ROM.  Everything the rules need is found by name in that program:
 *   emu_getPF_Sw(11..88)   a playfield switch by its WPC number, as the ROM reads it (an opto reads 1 while its beam is clear)
 *   emuio                  the outputs on their way to CGC's boards: lamp n at emuio[n / 10] bit n % 10 - 1, coil n
 *                          at emuio[9 + (n - 1) / 8] bit (n - 1) % 8
 *   audio_play_sound(n)    one of the game's own sounds, by its number
 *   CPU1Memory             the 6809's RAM: the score (BCD), the players, the player up
 *   emu_getSys_Sw(b, i)    the cabinet's buttons: bank 1 holds the flipper buttons
 *   sam_menu_active(), sam_spi_need_show_errors()   CGC's own menu or its error page is up
 * The rules run in emumm's own exec thread: its sam_us clock is the one caller of gettimeofday there, so the rules
 * tick from inside that call (one thread, the one that also writes emuio and plays the sounds).
 *
 * The operator's settings page (PAD-2519) is padrules_page.h: worked from that tick, painted as a frame is shown.
 */
#include <dlfcn.h>
#include <elf.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#include "cgr_title.h"

#define CGR_LOG "/tmp/pad_vm/rules.log"
#define CGR_NSW 89                       /* the WPC matrix 11..88, as emu_getPF_Sw numbers it */
#define CGR_NSOL 32

typedef int (*cgr_pf_fn)(int);
typedef void (*cgr_snd_fn)(uint16_t);
static cgr_pf_fn cgr_pf;
static cgr_snd_fn cgr_snd;
static int (*cgr_sys_sw)(int, int), (*cgr_menu)(void), (*cgr_errors)(void);
static volatile uint8_t *cgr_io, *cgr_ram;
static int cgr_ready, cgr_tid;
static unsigned cgr_ticks;

static void cgr_log(const char *line)
{
    FILE *f;
    mkdir("/tmp/pad_vm", 0777);
    f = fopen(CGR_LOG, "a");
    if (!f) return;
    fprintf(f, "[pad] %s\n", line);
    fclose(f);
}

static uint32_t cgr_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint32_t)((unsigned long)t.tv_sec * 1000ul + (unsigned long)(t.tv_nsec / 1000000));
}

/* the program's own symbol (emumm is not position independent: the value is the address) */
static uint32_t cgr_sym(const char *want)
{
    int fd = open("/proc/self/exe", O_RDONLY);
    uint32_t got = 0;
    off_t size;
    uint8_t *m;
    Elf32_Ehdr *eh;
    Elf32_Shdr *sh;
    int i;
    if (fd < 0) return 0;
    size = lseek(fd, 0, SEEK_END);
    m = mmap(NULL, (size_t)size, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    if (m == MAP_FAILED) return 0;
    eh = (Elf32_Ehdr *)m;
    sh = (Elf32_Shdr *)(m + eh->e_shoff);
    for (i = 0; i < eh->e_shnum && !got; i++) {
        Elf32_Sym *s;
        const char *str;
        unsigned k;
        if (sh[i].sh_type != SHT_SYMTAB) continue;
        s = (Elf32_Sym *)(m + sh[i].sh_offset);
        str = (const char *)(m + sh[sh[i].sh_link].sh_offset);
        for (k = 0; k < sh[i].sh_size / sizeof(Elf32_Sym); k++)
            if (s[k].st_value && !strcmp(str + s[k].st_name, want)) { got = s[k].st_value; break; }
    }
    munmap(m, (size_t)size);
    return got;
}

/* ------------------------------------------------------------------ the game, read -- */

static int cgr_players_raw(void) { int n = cgr_ram[CGR_RAM_PLAYERS]; return n >= 1 && n <= 4 ? n : 0; }
static int cgr_up_raw(void) { int up = cgr_ram[CGR_RAM_UP], n = cgr_players_raw(); return up >= 1 && up <= n ? up : 1; }

static uint64_t cgr_score_of(int player)
{
    const volatile uint8_t *s = cgr_ram + CGR_RAM_SCORE + player * CGR_SCORE_STRIDE;
    uint64_t v = 0;
    int i;
    for (i = 0; i < CGR_SCORE_BYTES; i++) v = v * 100 + (uint64_t)((s[i] >> 4) * 10 + (s[i] & 15));
    return v;
}

/* add to the ROM's own BCD score, most significant byte first (a carry past the top byte is dropped) */
static void cgr_pay(uint64_t points, int player)
{
    volatile uint8_t *s = cgr_ram + CGR_RAM_SCORE + player * CGR_SCORE_STRIDE;
    int i, carry = 0;
    for (i = CGR_SCORE_BYTES - 1; i >= 0; i--) {
        int lo = (s[i] & 0x0f) + (int)(points % 10) + carry, hi;
        points /= 10;
        carry = lo / 10; lo %= 10;
        hi = (s[i] >> 4) + (int)(points % 10) + carry;
        points /= 10;
        carry = hi / 10; hi %= 10;
        s[i] = (uint8_t)(hi << 4 | lo);
    }
}

/* ------------------------------------------------------------------ outputs the rules own -- */

#include "padrules_votes.h"               /* PAD-2580: what the chat's vote can have done */
__attribute__((visibility("default"))) struct pad_votes pad_votes;
static int8_t cgr_lamp_own[90];          /* -1 the ROM's, 0 off, 1 on */
static uint32_t cgr_coil_until[CGR_NSOL + 1];
static uint8_t cgr_coil_held[CGR_NSOL + 1], cgr_coil_was[CGR_NSOL + 1];

static void cgr_bit(int byte, int bit, int on)
{
    if (on) cgr_io[byte] |= (uint8_t)(1u << bit);
    else cgr_io[byte] &= (uint8_t)~(1u << bit);
}

static void cgr_outputs(uint32_t now)
{
    int n;
    for (n = 11; n <= 88; n++)
        if ((cgr_lamp_own[n] >= 0 || pad_votes.dark) && n % 10 >= 1 && n % 10 <= 8)
            cgr_bit(n / 10, n % 10 - 1, !pad_votes.dark && cgr_lamp_own[n]);
    for (n = 1; n <= CGR_NSOL; n++) {
        int on = cgr_coil_held[n] || (int32_t)(cgr_coil_until[n] - now) > 0;
        if (on) cgr_bit(9 + ((n - 1) >> 3), (n - 1) & 7, 1);
        else if (cgr_coil_was[n]) cgr_bit(9 + ((n - 1) >> 3), (n - 1) & 7, 0);   /* once: then the ROM's again */
        cgr_coil_was[n] = (uint8_t)on;
    }
}

/* ------------------------------------------------------------------ the rules' host -- */

static uint32_t prh_ms(void) { return cgr_ms(); }
static int prh_player(void) { return cgr_up_raw() - 1; }
static int prh_players(void) { int n = cgr_players_raw(); return n ? n : 1; }
static int cgr_in_game;
static int prh_ball(void) { return cgr_in_game ? 1 : 0; }     /* the ball in play is not mapped: first_ball and
                                                                  last_ball are not offered here (padrules.py) */
static int prh_balls(void) { return 0; }
static uint64_t prh_score(void) { return cgr_score_of(cgr_up_raw() - 1); }
static void prh_award(uint32_t p) { cgr_pay(p, cgr_up_raw() - 1); }
static void prh_lamp(int id, int on, uint32_t rgb)
{
    (void)rgb;                           /* WPC lamps are single colour */
    if (id >= 11 && id <= 88) cgr_lamp_own[id] = (int8_t)(on < 0 ? -1 : on ? 1 : 0);
}
static void prh_coil(int id, int ms) { if (id >= 1 && id <= CGR_NSOL) cgr_coil_until[id] = cgr_ms() + (uint32_t)ms; }
static void prh_hold(int id, int on) { if (id >= 1 && id <= CGR_NSOL) cgr_coil_held[id] = (uint8_t)(on != 0); }
static void prh_sound(int id) { if (id > 0 && cgr_snd) cgr_snd((uint16_t)id); }
static int prh_ball_save(int s) { (void)s; return 0; }       /* the ROM owns its ball save */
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
/* The program gives the operator's time of day itself. The knocker is coil 7 on all three games: its bit is taken out of
 * the board's coil bytes before they are sent. The newer Medieval Madness board has a knocker and a shaker of its own in
 * the backbox, and two routines that say each is to run; the shaker of the others is a count set by one routine. Those
 * routines are turned to ours, which ask pq_hold first. */
#define PR_HOST_QUIET
#define CGR_KNOCKER 7
static int (*cgr_time)(void *);          /* year, then a byte each: month, day, weekday, hour, minute */
static int prh_clock(int *hh, int *mm)
{
    uint8_t t[16] = {0};
    if (!cgr_time) return 0;
    cgr_time(t);
    *hh = t[5]; *mm = t[6];
    return t[0] | t[1] << 8;
}
static void prh_quiet_edge(int on) { (void)on; }              /* cgr_hush and the sound read PQ.on themselves */
static int prh_quiet(void);

#include "padrules.h"
#include "padquiet_sdl.h"

static int (*cgr_box_knock_was)(void), (*cgr_box_shake_was)(void);
static void (*cgr_shake_was)(int);
static int cgr_box_knock(void) { int on = cgr_box_knock_was(); return on && pq_hold(PQ_KNOCKER) ? 0 : on; }
static int cgr_box_shake(void) { int on = cgr_box_shake_was(); return on && pq_hold(PQ_SHAKER) ? 0 : on; }
static void cgr_shake(int ms) { cgr_shake_was(ms > 0 && pq_hold(PQ_SHAKER) ? 0 : ms); }

/* Turn the routine *name* to *ours*; the copy of it that still works, or 0. It is Thumb code of *len* bytes, its numbers
 * included, that reaches nothing outside itself by distance: a copy on the same 4 byte step runs just as well. */
static void *cgr_turn(const char *name, const void *ours, size_t len)
{
    static uint8_t *room;
    static size_t used;
    uint32_t at = cgr_sym(name) & ~1u, page = 4096;
    uint8_t *copy;
    uint32_t jump[2] = {0xf000f8df, (uint32_t)(uintptr_t)ours};      /* ldr.w pc, [pc, #0] */
    if (!at || at & 3) return 0;
    if (!room) {
        room = mmap(0, page, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (room == MAP_FAILED) { room = 0; return 0; }
    }
    if (used + len > page ||
        mprotect((void *)(uintptr_t)(at & ~(page - 1)), page * 2, PROT_READ | PROT_WRITE | PROT_EXEC)) return 0;
    copy = room + used;
    used += (len + 7) & ~(size_t)7;
    memcpy(copy, (const void *)(uintptr_t)at, len);
    memcpy((void *)(uintptr_t)at, jump, sizeof jump);
    __builtin___clear_cache((char *)copy, (char *)copy + len);
    __builtin___clear_cache((char *)(uintptr_t)at, (char *)(uintptr_t)at + sizeof jump);
    return copy + 1;
}

/* before the coils are sent, every pass */
static void cgr_hush(void)
{
    static int was;
    if (!PQ.on) { was = 0; return; }
    if (cgr_io[9 + ((CGR_KNOCKER - 1) >> 3)] & 1u << ((CGR_KNOCKER - 1) & 7)) {
        pq_hold(PQ_KNOCKER);
        cgr_bit(9 + ((CGR_KNOCKER - 1) >> 3), (CGR_KNOCKER - 1) & 7, 0);
    }
    if (!was && cgr_shake_was) cgr_shake_was(0);              /* one that was already shaking */
    was = 1;
}

int SDL_OpenAudio(const struct pq_spec *want, struct pq_spec *got)
{
    static int (*real)(const struct pq_spec *, struct pq_spec *);
    struct pq_spec mine;
    if (!real) real = (int (*)(const struct pq_spec *, struct pq_spec *))dlsym(RTLD_NEXT, "SDL_OpenAudio");
    return real ? real(cgr_ready ? pq_sdl_ours(want, &mine) : want, got) : -1;
}
int Mix_OpenAudio(int freq, uint16_t format, int ch, int chunk)
{
    static int (*real)(int, uint16_t, int, int);
    int r;
    if (!real) real = (int (*)(int, uint16_t, int, int))dlsym(RTLD_NEXT, "Mix_OpenAudio");
    r = real ? real(freq, format, ch, chunk) : -1;
    if (!r && cgr_ready) pq_mix_opened();
    return r;
}
#include "padrules_data.h"

/* taken off the ROM's own BCD score */
static void pv_unpay(uint64_t points)
{
    int player = cgr_up_raw() - 1, i;
    volatile uint8_t *s = cgr_ram + CGR_RAM_SCORE + player * CGR_SCORE_STRIDE;
    uint64_t v = cgr_score_of(player);
    v = v > points ? v - points : 0;
    for (i = CGR_SCORE_BYTES - 1; i >= 0; i--, v /= 100) s[i] = (uint8_t)((v / 10 % 10) << 4 | v % 10);
}
#define PV_HOST
#include "padrules_votes.h"

/* ------------------------------------------------------------------ the settings page -- */

static int cgr_flipper(int id) { return cgr_sys_sw && cgr_sys_sw(id >> 3, id & 7) != 0; }
/* The Williams program's own test menu is the ROM's: nothing in emumm tells that it is up. It is worked with the four
 * buttons inside the coin door (Escape, Down, Up, Enter), so one of them pressed in the last half minute counts as it. */
static int cgr_door_menu(void)
{
    static time_t until;
    struct timespec t;
    int i;
    clock_gettime(CLOCK_MONOTONIC, &t);
    for (i = 4; i < 8; i++)
        if (cgr_flipper(i)) until = t.tv_sec + 30;
    return t.tv_sec < until;
}
static int cgr_menu_up(void)
{
    static volatile int *vm;
    static int asked;
    if (!asked) { asked = 1; vm = (volatile int *)dlsym(RTLD_DEFAULT, "pad_vm_playing"); }
    return cgr_door_menu() || (vm && *vm) || !cgr_menu || cgr_menu() || (cgr_errors && cgr_errors());
}
#define CGR_PAGE PR_PAGE
#define CGR_DATA PR_DATA
#ifdef PR_NAMED
#define PG_NAMED                         /* PAD-2690: a player's name may bring their handicap (padrules_votes.h) */
#endif
#include "padrules_page.h"

/* ------------------------------------------------------------------ one tick in the exec thread -- */

static uint8_t cgr_sw_was[CGR_NSW];
static const uint8_t cgr_optos[] = CGR_OPTOS;
static uint8_t cgr_is_opto[CGR_NSW];
static int cgr_up_was;

/* a switch's "closed" as a person means it: a ball on it, or in an opto's beam */
static int cgr_sw_ok(int n) { return n % 10 >= 1 && n % 10 <= 8; }
static int cgr_closed(int lin) { int v = cgr_pf(lin) != 0; return cgr_is_opto[lin] ? !v : v; }

static void cgr_tick(void)
{
    uint32_t now = cgr_ms();
    static int started;
    int lin, players;
    if (!cgr_ticks++) {
        unsigned k;
        for (k = 0; k < sizeof cgr_optos; k++) if (cgr_optos[k] < CGR_NSW) cgr_is_opto[cgr_optos[k]] = 1;
        for (lin = 11; lin < CGR_NSW; lin++) if (cgr_sw_ok(lin)) cgr_sw_was[lin] = (uint8_t)cgr_closed(lin);
        memset(cgr_lamp_own, -1, sizeof cgr_lamp_own);
        if (PG_PAGE.rows && (!cgr_sys_sw || !cgr_menu))
            cgr_log(CGR_SLUG ": settings page: off, this version of the game is not one PAD knows the buttons of");
        pg_init();
        pr_init(&PR_DATA);
        pv_init();
        PR_SAY("%d custom modes ready in the game program (Chicago Gaming)", PR_DATA.count);
    }
    /* The ROM's RAM is kept by a battery: a machine switched off in the middle of a game still has that game's players in
     * it, in attract mode, until the next one. No game starts before Start (13) is pressed: until then they are put
     * back to the 0 a finished game leaves. */
    started |= cgr_closed(13);
    if (!started && cgr_players_raw()) cgr_ram[CGR_RAM_PLAYERS] = 0;
    players = cgr_players_raw();
    /* the game, from the ROM's RAM: players 0 -> n a game starts, the player up changing a ball ends */
    if (players && !cgr_in_game) {
        cgr_in_game = 1;
        cgr_up_was = cgr_up_raw();
        pg_game_start();
        pr_game_start();
        pr_ball_start();
    } else if (!players && cgr_in_game) {
        cgr_in_game = 0;
        pr_ball_end();
        pr_game_end();
    } else if (cgr_in_game && cgr_up_raw() != cgr_up_was) {
        pr_ball_end();
        cgr_up_was = cgr_up_raw();
        pr_ball_start();
    }
    for (lin = 11; lin < CGR_NSW; lin++) {
        int c;
        if (!cgr_sw_ok(lin)) continue;
        c = cgr_closed(lin);
        if (c && !cgr_sw_was[lin] && cgr_in_game) pr_switch(lin);
        cgr_sw_was[lin] = (uint8_t)c;
    }
    cgp_tick(cgr_in_game);
    pq_tick();
    pr_tick();
    pv_tick();
    cgr_outputs(now);
}

int gettimeofday(struct timeval *tv, void *tz)
{
    static int (*real)(struct timeval *, void *);
    static volatile int busy;
    static uint32_t last;
    int r;
    if (!real) real = (int (*)(struct timeval *, void *))dlsym(RTLD_NEXT, "gettimeofday");
    r = real(tv, tz);
    if (cgr_ready && !busy) {
        int tid = (int)syscall(SYS_gettid);
        if (!cgr_tid) cgr_tid = tid;
        if (tid == cgr_tid && cgr_ms() != last && !__sync_lock_test_and_set(&busy, 1)) {
            last = cgr_ms();
            cgr_tick();
            __sync_lock_release(&busy);
        }
        if (tid == cgr_tid) cgr_hush();
    }
    return r;
}

int drmModeSetCrtc(int fd, uint32_t crtc, uint32_t fb, uint32_t x, uint32_t y, uint32_t *conns, int n, void *mode)
{
    static int (*real)(int, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t *, int, void *);
    if (!real)
        real = (int (*)(int, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t *, int, void *))dlsym(RTLD_NEXT, "drmModeSetCrtc");
    fb = cgp_frame(fd, fb);
    return real ? real(fd, crtc, fb, x, y, conns, n, mode) : -1;
}

__attribute__((constructor)) static void cgr_init(void)
{
    char exe[256], line[200];
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n <= 0) return;
    exe[n] = 0;
    if (!strstr(exe, CGR_PROGRAM)) return;                  /* the start script's nice, and anything else */
    cgr_pf = (cgr_pf_fn)(uintptr_t)cgr_sym("emu_getPF_Sw");
    cgr_snd = (cgr_snd_fn)(uintptr_t)cgr_sym("audio_play_sound");
    cgr_io = (volatile uint8_t *)(uintptr_t)cgr_sym("emuio");
    cgr_ram = (volatile uint8_t *)(uintptr_t)cgr_sym("CPU1Memory");
    cgr_sys_sw = (int (*)(int, int))(uintptr_t)cgr_sym("emu_getSys_Sw");
    cgr_menu = (int (*)(void))(uintptr_t)cgr_sym("sam_menu_active");
    cgr_errors = (int (*)(void))(uintptr_t)cgr_sym("sam_spi_need_show_errors");
    if (!cgr_pf || !cgr_io || !cgr_ram) {
        snprintf(line, sizeof line, "%s: this program is not the remake the modes were built for: they stay off", CGR_SLUG);
        cgr_log(line);
        return;
    }
    cgr_time = (int (*)(void *))(uintptr_t)cgr_sym("emu_get_host_current_time");
    if (PR_DATA.quiet) {
        *(void **)&cgr_shake_was = cgr_turn("samio_shaker_set", (const void *)cgr_shake, 36);
        *(void **)&cgr_box_knock_was = cgr_turn("sam_backbox_knocker_check", (const void *)cgr_box_knock, 16);
        *(void **)&cgr_box_shake_was = cgr_turn("sam_backbox_shaker_check", (const void *)cgr_box_shake, 16);
    }
    cgr_ready = 1;
}
