/* padrules_fh2.c - custom modes (PAD-2516) inside Pedretti's Funhouse 2.0 (update/pinball/pinterface).
 *
 * The game is a 32-bit ARM C++ program that exports its names, on a board with a FAST pinball controller on a serial
 * port.  This library is opened inside it by fh2_stub.c.  The rules are the shared core (tools/padvm/padrules.h);
 * the project's modes come as data after this library, inside the program's own file.
 *
 * Everything between the game and the machine is a line of text sent with one write() call each: the switch poll ("SA:",
 * once a pass of the game's loop), each light ("L1:<lamp>,<0|1>") and each coil ("TL:<coil>,01", one pulse of the length
 * the board was set to at the start), numbers in hex.  So the program's own import of write() is the only thing taken:
 * the poll is the rules' tick, on the game's own thread, and a light a mode owns is changed in the text on its way out.
 * (Its routine serial::Write is no use for that: 1.0.10 has it folded into the routines that send.)  A program without
 * the names used here keeps its stock game.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <elf.h>
#include <fcntl.h>
#include <link.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "fh2_title.h"                   /* FH2_SOUNDS: the game's sound files by number */

#define FH_LOG "/tmp/pad_vm/rules.log"
#define FH_GAP 250                       /* ms without a tick that is a pause, not a slow loop */
#define FH_NSW 104
#define FH_NLAMP 256

/* the game's state (state::getState) */
#define FH_ST_PLUNGE 3                   /* the ball waits in the lane */
#define FH_ST_INGAME 4
#define FH_ST_BONUS 5
#define FH_ST_TILT 10
#define FH_ST_WIZARD 8
#define FH_IN_GAME(s) ((s) == FH_ST_INGAME || (s) == FH_ST_TILT || (s) == FH_ST_BONUS || (s) == FH_ST_WIZARD || \
                       (s) == FH_ST_PLUNGE)            /* 9 is the match and 6 game over */
#define FH_BALL_BASE 0

struct str { char *p; uint32_t len; union { char buf[16]; uint32_t cap; } u; };         /* std::string */
struct vec { uint8_t **at, **end, **cap; };       /* std::vector<std::shared_ptr<T>>: object, count, object, ... */
struct players { struct vec list; int32_t up, count; uint32_t a[2]; int32_t ball; uint32_t b; };

static struct players *(*fh_players)(void);
static void (*fh_add)(uint32_t);
static uint32_t (*fh_score)(void);
static void (*fh_save)(int, int);
static void (*fh_voice)(const struct str *, int);
static void (*fh_effect)(const struct str *, int, int), (*fh_jingle)(const struct str *, int, int);
static void (*fh_popup)(const struct str *, const struct str *), (*fh_popup_off)(void);
static struct vec *fh_switches;
static uint8_t *fh_states;

static void fh_log(const char *line)
{
    FILE *f;
    mkdir("/tmp/pad_vm", 0755);
    if (!(f = fopen(FH_LOG, "a"))) return;
    fprintf(f, "%s\n", line);
    fclose(f);
}

static uint32_t fh_mono(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint32_t)(ts.tv_sec * 1000u + ts.tv_nsec / 1000000);
}

static uint32_t fh_now;                  /* the rules' clock: stands still while the game's loop does */
static int fh_board = -1;                /* the serial port the game polls */

static int fh_state(void) { return *(volatile int32_t *)(fh_states + 8); }
static struct players *fh_game(void) { return fh_players(); }
static int fh_count(void) { int n = fh_game()->count; return n >= 1 && n <= 4 ? n : 1; }
static int fh_up(void) { int n = fh_game()->up; return n >= 1 && n <= fh_count() ? n - 1 : 0; }   /* the game counts from 1 */

/* A line to the board, past the game's own queue of what changed. */
static void fh_send(const char *what, int id, const char *v)
{
    char line[24];
    int n = snprintf(line, sizeof line, "%s:%x,%s\r", what, (unsigned)id, v);
    if (fh_board >= 0 && write(fh_board, line, (size_t)n) != n) fh_log("FH2: the board did not take a line");
}

/* ------------------------------------------------------------------ outputs the rules own -- */

static int8_t fh_lamp_own[FH_NLAMP];     /* -1 the game's, 0 off, 1 on */
static int8_t fh_lamp_was[FH_NLAMP];     /* what the board was last told for a mode, -1 the game's */
static uint8_t fh_lamp_game[FH_NLAMP];   /* the game's latest wish */

static void fh_lamps(void)
{
    int n;
    for (n = 0; n < FH_NLAMP; n++)
        if (fh_lamp_own[n] != fh_lamp_was[n]) {
            fh_lamp_was[n] = fh_lamp_own[n];
            fh_send("L1", n, (fh_lamp_own[n] < 0 ? fh_lamp_game[n] : fh_lamp_own[n]) ? "1" : "0");
        }
}

/* ------------------------------------------------------------------ the rules' host -- */

static int fh_in_game, fh_live;          /* live: a ball in play */

static uint32_t prh_ms(void) { return fh_now; }
static int prh_player(void) { return fh_up(); }
static int prh_players(void) { return fh_count(); }
static int prh_ball(void) { return fh_live ? fh_game()->ball + FH_BALL_BASE : 0; }
static int prh_balls(void) { return 0; }
static uint64_t prh_score(void) { return fh_score(); }
static void prh_award(uint32_t p) { fh_add(p); }
static void prh_lamp(int id, int on, uint32_t rgb)
{
    (void)rgb;                           /* its lamps are single colour */
    if (id >= 0 && id < FH_NLAMP) fh_lamp_own[id] = (int8_t)(on < 0 ? -1 : on ? 1 : 0);
}
static void prh_coil(int id, int ms)
{
    if (id >= 0 && ms > 0) fh_send("TL", id, "01");
}
static void prh_hold(int id, int on) { (void)id; (void)on; }          /* the port offers no coil to hold */
/* A text the game only reads. */
static struct str fh_text(const char *t)
{
    struct str s;
    s.p = (char *)(uintptr_t)t;
    s.len = s.u.cap = (uint32_t)strlen(t);
    return s;
}
static const char *const fh_sounds[] = { FH2_SOUNDS };
static void prh_sound(int id)
{
    struct str s;
    if (id < 0 || id >= (int)(sizeof fh_sounds / sizeof fh_sounds[0])) return;
    s = fh_text(fh_sounds[id]);
    if (strstr(s.p, "/voice/")) fh_voice(&s, 2);             /* the ranks the game itself plays them at */
    else if (strstr(s.p, "/jingle/")) fh_jingle(&s, 30, 0);
    else fh_effect(&s, 50, 0);
}
static int prh_ball_save(int s)
{
    if (!fh_live || s <= 0) return 0;
    fh_save(s, 1);
    return 1;
}
static int prh_busy(void) { return 0; }
static void prh_say(const char *l)
{
    char line[300];
    if (!strncmp(l, "[pad] ", 6)) l += 6;                    /* the core's own mark: one is enough */
    snprintf(line, sizeof line, "FH2: %s", l);
    fh_log(line);
}

/* ------------------------------------------------------------------ quiet hours (PAD-2545) -- */

#define PR_HOST_QUIET
static int prh_clock(int *hh, int *mm)
{
    time_t now = time(0);
    struct tm t;
    if (!localtime_r(&now, &t)) return 0;
    *hh = t.tm_hour; *mm = t.tm_min;
    return t.tm_year + 1900;
}
/* The sound is on the PinSound board, which is told a volume (0 to 100) in a line over the network. The game keeps what
 * the machine is set to: only the line is changed on its way out, and sent again when the hours start or end. */
static void (*fh_set_volume)(unsigned int);
static volatile int fh_volume = -1;                           /* what the game asked for last */
static void prh_quiet_edge(int on)
{
    (void)on;
    if (fh_set_volume && fh_volume >= 0) fh_set_volume((unsigned int)fh_volume);
}

#include "padrules.h"

/* ------------------------------------------------------------------ the modes' data -- */

/* what mkfh2modes.py puts at the end of the program */
struct fh_tail { uint64_t stock, lib_at, lib_len, data_at, data_len; char mark[8]; };

struct fh_blob { char mark[4]; uint32_t size_data, size_mode, size_page, page, relocs, at, len; uint32_t reloc[]; };
static const struct pr_data *fh_data;

static int fh_load_data(void)
{
    struct fh_tail t;
    struct fh_blob b;
    uint8_t *m = 0, *d;
    uint32_t i, v;
    off_t size;
    int ok = 0, fd = open("/proc/self/exe", O_RDONLY | O_CLOEXEC);
    if (fd < 0) return 0;
    size = lseek(fd, 0, SEEK_END);
    if (size > (off_t)sizeof t && pread(fd, &t, sizeof t, size - (off_t)sizeof t) == (ssize_t)sizeof t &&
        !memcmp(t.mark, "PADRULES", 8) && t.data_len > sizeof b && t.data_len <= (uint64_t)size &&
        t.data_at <= (uint64_t)size - t.data_len && (m = malloc((size_t)t.data_len)) &&
        pread(fd, m, (size_t)t.data_len, (off_t)t.data_at) == (ssize_t)t.data_len) {
        memcpy(&b, m, sizeof b);
        ok = !memcmp(b.mark, "PRB2", 4) && b.size_data == sizeof(struct pr_data) &&
             b.size_mode == sizeof(struct pr_mode) && b.len >= sizeof(struct pr_data) && b.len <= t.data_len &&
             b.at <= t.data_len - b.len && b.at >= sizeof b && b.relocs <= (b.at - sizeof b) / 4;
    }
    close(fd);
    d = ok ? malloc(b.len) : 0;
    if (d) {
        memcpy(d, m + b.at, b.len);
        for (i = 0; ok && i < b.relocs; i++) {               /* "so far into the data": now addresses */
            uint32_t at = ((const struct fh_blob *)(const void *)m)->reloc[i];
            ok = at <= b.len - 4;
            if (!ok) break;
            memcpy(&v, d + at, 4);
            ok = v < b.len;
            v += (uint32_t)(uintptr_t)d;
            memcpy(d + at, &v, 4);
        }
        if (ok) fh_data = (const struct pr_data *)(const void *)d;
        else free(d);
    }
    free(m);
    return fh_data != 0;
}

/* ------------------------------------------------------------------ the screen -- */

/* The game's own two-line pop-up: the mode's title and time as it starts, its title and total as it ends. */
#define FH_POPUP 2500                    /* ms it stays */
static void fh_screen(void)
{
    static char title[80], line[40];
    static uint32_t until;
    static int showing;                  /* a mode's panel was there on the last tick */
    const char *t;
    uint32_t now_total;
    struct str a, b;
    int secs, on = pr_panel(&t, &now_total, &secs);
    if (on && (!showing || strncmp(title, t, sizeof title - 1))) {
        snprintf(title, sizeof title, "%s", t);
        if (secs > 0) snprintf(line, sizeof line, "%d SECONDS", secs);
        else line[0] = 0;
    } else if (!on && showing) {
        unsigned k = PR.total;           /* the last shot's points in it */
        if (k >= 1000000) snprintf(line, sizeof line, "TOTAL %u,%03u,%03u", k / 1000000, k / 1000 % 1000, k % 1000);
        else if (k >= 1000) snprintf(line, sizeof line, "TOTAL %u,%03u", k / 1000, k % 1000);
        else snprintf(line, sizeof line, "TOTAL %u", k);
    } else {
        if (until && (int32_t)(fh_now - until) >= 0) { until = 0; fh_popup_off(); }
        return;
    }
    showing = on != 0;
    if (!fh_in_game) return;
    a = fh_text(title);
    b = fh_text(line);
    fh_popup(&a, &b);
    until = (fh_now + FH_POPUP) | 1;
}

/* ------------------------------------------------------------------ one tick on the game's thread -- */

static uint8_t fh_sw_was[FH_NSW];

/* A switch: +0 its number, +4 its name, +0x1c how it reads at rest, +0x24 how it reads now. */
static int fh_nsw(void)
{
    long n = (fh_switches->end - fh_switches->at) / 2;
    return n < 0 ? 0 : n > FH_NSW ? FH_NSW : (int)n;
}
static int fh_closed(int n)
{
    const uint8_t *sw = fh_switches->at[2 * n];
    return *(const volatile uint32_t *)(sw + 0x24) != *(const volatile uint32_t *)(sw + 0x1c);
}
static void fh_seed(void) { int n; for (n = 0; n < fh_nsw(); n++) fh_sw_was[n] = (uint8_t)fh_closed(n); }

static void fh_ball_over(void) { if (fh_live) { pr_ball_end(); fh_live = 0; } }

#ifdef FH_TRACE
static void fh_dump(void)
{
    static const char *const names[] = {"Switches", "Coils", "Bulbs", "LightShowBulbs", "Flashers", "GIs"};
    char line[200];
    unsigned k;
    for (k = 0; k < sizeof names / sizeof names[0]; k++) {
        struct vec *v = dlsym(RTLD_DEFAULT, names[k]);
        uint8_t **p;
        for (p = v ? v->at : 0; v && p < v->end; p += 2) {
            const struct str *s = (const struct str *)(const void *)(p[0] + (k ? 0 : 4));
            const uint32_t *w = (const uint32_t *)(const void *)p[0];
            snprintf(line, sizeof line, "%s %d id %u name %.60s w %x %x %x %x", names[k], (int)(p - v->at) / 2,
                     k ? w[6] : w[0], s->p, w[7], w[8], w[9], k ? 0 : w[10]);
            fh_log(line);
        }
    }
}
#endif

static void fh_tick(void)
{
    static uint32_t last;
    static int begun, ball_was, up_was;
    uint32_t t = fh_mono(), gap = t - last;
    int n, st = fh_state(), in_play = st == FH_ST_INGAME || st == FH_ST_WIZARD;

    if (!begun) {
        begun = 1; gap = 0;
        memset(fh_lamp_own, -1, sizeof fh_lamp_own);
        memset(fh_lamp_was, -1, sizeof fh_lamp_was);
        fh_seed();
        pr_init(fh_data);
        PR_SAY("%d custom modes ready in the game program (Pedretti)", fh_data->count);
#ifdef FH_TRACE
        fh_dump();
#endif
    }
    last = t;
    if (gap > FH_GAP) { fh_seed(); gap = 1; }
    fh_now += gap;
#ifdef FH_TRACE
    {
        static int st_was = -1;
        if (st != st_was) PR_SAY("state %d up %d count %d ball %d score %u", st_was = st, fh_game()->up,
                                 fh_game()->count, fh_game()->ball, st ? (unsigned)prh_score() : 0);
        {   /* the game's own count of the balls in the trough */
            static uint32_t was[3];
            const uint32_t *w = dlsym(RTLD_DEFAULT, "Trough");
            uint32_t is[3] = {w[1], w[4], w[6]};
            if (memcmp(is, was, sizeof is)) PR_SAY("trough %u in play %u locked %u", is[0], is[1], is[2]);
            memcpy(was, is, sizeof is);
        }
    }
#endif
    if (FH_IN_GAME(st) && !fh_in_game) {
        fh_in_game = 1; fh_live = 0;
        pr_game_start();
    } else if (!FH_IN_GAME(st) && fh_in_game) {
        fh_ball_over();
        fh_in_game = 0;
        pr_game_end();
    }
    if (fh_in_game) {
        if (st == FH_ST_TILT && fh_live) { pr_tilt(); fh_live = 0; }
        if (!in_play || (fh_live && (fh_game()->ball != ball_was || fh_up() != up_was))) fh_ball_over();
        if (in_play && !fh_live) {
            fh_live = 1; ball_was = fh_game()->ball; up_was = fh_up();
            pr_ball_start();
        }
    }
    for (n = 0; n < fh_nsw(); n++) {
        int c = fh_closed(n);
#ifdef FH_TRACE
        if (c != fh_sw_was[n]) PR_SAY("switch %d %s", n, c ? "closed" : "open");
#endif
        if (c && !fh_sw_was[n] && fh_live) pr_switch(n);
        fh_sw_was[n] = (uint8_t)c;
    }
    pq_tick();
    pr_tick();
    fh_screen();
    fh_lamps();
}

/* ------------------------------------------------------------------ the hook -- */

#define FH_KNOCK "TL:6,01"              /* the knocker is coil 6 (the port's "knocker") */

static ssize_t fh_write(int fd, const void *text, size_t len)
{
    static int inside;                   /* what the rules set off may send lines of its own */
    const char *s = text;
    char line[24];
    if (len == 4 && !memcmp(s, "SA:\r", 4) && !inside) {
        fh_board = fd;
        inside = 1;
        fh_tick();
        inside = 0;
    } else if (len >= 6 && len < sizeof line && !memcmp(s, "L1:", 3)) {
        char *comma;
        int n;
        memcpy(line, s, len);
        line[len] = 0;
        comma = strchr(line, ',');
        n = (int)strtol(line + 3, 0, 16);
        if (comma && n >= 0 && n < FH_NLAMP) {
            fh_lamp_game[n] = comma[1] == '1';
            if (fh_lamp_was[n] >= 0) comma[1] = (char)('0' + fh_lamp_was[n]);
            text = line;
        }
    } else if (len >= 6 && !memcmp(s, FH_KNOCK, sizeof FH_KNOCK - 1) && pq_hold(PQ_KNOCKER)) {
        return (ssize_t)len;             /* the line fires the knocker: the board never sees it */
    }
    return write(fd, text, len);
}

#define FH_VOLUME "#XLVOL"              /* "#XLVOL10": the line that sets the sound board's volume */

static ssize_t fh_net_send(int fd, const void *text, size_t len, int flags)
{
    char line[24];
    if (len > sizeof FH_VOLUME - 1 && len < sizeof line && !memcmp(text, FH_VOLUME, sizeof FH_VOLUME - 1)) {
        int n;
        memcpy(line, text, len);
        line[len] = 0;
        fh_volume = atoi(line + sizeof FH_VOLUME - 1);
        if (PQ.on) {
            n = snprintf(line, sizeof line, FH_VOLUME "%d\n", pq_level(fh_volume));
            return send(fd, line, (size_t)n, flags) == n ? (ssize_t)len : -1;
        }
    }
    return send(fd, text, len, flags);
}

/* Where the program (the first object listed) keeps the address of a function it calls. */
struct fh_slot { const char *name; void **at; };
static int fh_find(struct dl_phdr_info *info, size_t size, void *out)
{
    struct fh_slot *want = out;
    const Elf32_Dyn *d = 0;
    const Elf32_Rel *rel = 0;
    const Elf32_Sym *sym = 0;
    const char *str = 0;
    uint32_t bytes = 0, i;
    (void)size;
    for (i = 0; i < info->dlpi_phnum; i++)
        if (info->dlpi_phdr[i].p_type == PT_DYNAMIC)
            d = (const Elf32_Dyn *)(uintptr_t)(info->dlpi_addr + info->dlpi_phdr[i].p_vaddr);
    for (; d && d->d_tag != DT_NULL; d++) {
        uintptr_t at = d->d_un.d_ptr < info->dlpi_addr ? d->d_un.d_ptr + info->dlpi_addr : d->d_un.d_ptr;
        if (d->d_tag == DT_JMPREL) rel = (const void *)at;
        else if (d->d_tag == DT_SYMTAB) sym = (const void *)at;
        else if (d->d_tag == DT_STRTAB) str = (const void *)at;
        else if (d->d_tag == DT_PLTRELSZ) bytes = d->d_un.d_val;
    }
    for (i = 0; rel && sym && str && i < bytes / sizeof *rel; i++)
        if (!strcmp(str + sym[ELF32_R_SYM(rel[i].r_info)].st_name, want->name))
            want->at = (void **)(uintptr_t)(info->dlpi_addr + rel[i].r_offset);
    return 1;
}

/* 1: the program calls ours in place of its own */
static int fh_take(void **slot, void *ours)
{
    long page = sysconf(_SC_PAGESIZE);
    void *start = (void *)((uintptr_t)slot & ~(uintptr_t)(page - 1));
    if (mprotect(start, (size_t)page, PROT_READ | PROT_WRITE)) return 0;
    *slot = ours;
    mprotect(start, (size_t)page, PROT_READ);        /* as the loader left it */
    return 1;
}

#define FH_STRING "RKNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEEE"
__attribute__((constructor)) static void fh_init(void)
{
    struct fh_slot out = {"write", 0}, net = {"send", 0};
    *(void **)&fh_players = dlsym(RTLD_DEFAULT, "_ZN7players3getEv");
    *(void **)&fh_add = dlsym(RTLD_DEFAULT, "_Z9add_scorej");
    *(void **)&fh_score = dlsym(RTLD_DEFAULT, "_Z9get_scorev");
    *(void **)&fh_save = dlsym(RTLD_DEFAULT, "_Z16enable_ballsaverii");
    *(void **)&fh_voice = dlsym(RTLD_DEFAULT, "_Z11playSoundVO" FH_STRING "i");
    *(void **)&fh_effect = dlsym(RTLD_DEFAULT, "_Z11playSoundFX" FH_STRING "ii");
    *(void **)&fh_jingle = dlsym(RTLD_DEFAULT, "_Z15playSoundJingle" FH_STRING "ii");
    *(void **)&fh_popup = dlsym(RTLD_DEFAULT, "_Z18display_info_popup" FH_STRING "S6_");
    *(void **)&fh_popup_off = dlsym(RTLD_DEFAULT, "_Z9clearInfov");
    fh_switches = dlsym(RTLD_DEFAULT, "Switches");
    fh_states = dlsym(RTLD_DEFAULT, "game_states");
    *(void **)&fh_set_volume = dlsym(RTLD_DEFAULT, "_Z14setSoundVolumej");
    dl_iterate_phdr(fh_find, &out);
    dl_iterate_phdr(fh_find, &net);
    if (!out.at || !fh_players || !fh_add || !fh_score || !fh_save || !fh_voice || !fh_effect || !fh_jingle || !fh_popup || !fh_popup_off ||
        !fh_switches || !fh_states) {
        fh_log("FH2: this program is not a version the modes were built for: they stay off");
        return;
    }
    if (!fh_load_data()) { fh_log("FH2: the modes in this program could not be read: they stay off"); return; }
    if (!fh_take(out.at, (void *)(uintptr_t)fh_write)) {
        fh_log("FH2: the game's board output could not be taken: the custom modes stay off");
        return;
    }
    if (fh_data->quiet && (!net.at || !fh_set_volume || !fh_take(net.at, (void *)(uintptr_t)fh_net_send)))
        fh_log("FH2: quiet hours cannot reach the volume: only the knocker is held");
}
