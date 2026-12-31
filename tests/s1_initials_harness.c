/* PAD-2645: drives tools/padvm/s1/s1_initials.h and s1_scorefeed.h on Linux, with the game's calls, its buttons and the
 * clock in our hands and a pseudo terminal for the adapter. INI_FILE (the operator menu's row) is in the current folder.
 *
 * Usage: harness word word ...
 *   s=1,2,3    the players' scores      hs=2:ABC   player 2 types ABC at the game's own high scores
 *   k=llrs-    the buttons from the asking on: l left, r right, s start, R right held 1 s, - a second of nothing, b a right that bounces
 *   over       the game's end, to the end of its high scores             read      what came out of the adapter
 *   early      Start is down already when the asking comes up            die       the game stops the asking after 1 s
 *   pictures   every picture of the page as it is sent from here on, a byte a dot, into pictures.bin
 *   lights     what the lamps did, at the end (built with -DSHOW=effect, -DRATE=speed)      nolayer   the game has no layer to spare
 *   menu       the operator menu opened on the feature adjustments       set=0     its new row set
 */
#define _GNU_SOURCE
#include <poll.h>
#include <fcntl.h>
#include <pty.h>
#include <setjmp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <termios.h>
#include <unistd.h>
#include "vm_dots.h"
#include "vm_total.h"

#define S1_SLUG "test"
#define S1_SCORE32 0
#define S1_FEED_GAME "Test Game LE 1.00"
#define S1_FEED_PORT "test_le 1.00"
#define S1_FEED_INITIALS 1
#define S1_FEED_ROW_TYPE 9
#define INI_FILE "row.cfg"
#define INI_FIND find
#ifdef SOUNDS                                             /* PAD-2695: as spike1_initials_sounds.defines() writes them */
#define S1_INI_TUNE 45
#define S1_INI_TUNE_AT 2
#define S1_INI_SAY 412
#define S1_INI_SAY_AT 0
#define S1_INI_MOVE (SOUNDS < 2)
#define S1_INI_ENTER (SOUNDS < 2)
#define S1_INI_SWAPS 1
static const unsigned long long S1_INI_SWAP[1][2] = {{0x100, 0x900}};
#if SOUNDS == 1                                          /* a newer program, with its list of recordings */
#define S1_INI_HEADS "test_head"
#endif
#endif
#ifdef SHOW                                               /* PAD-2700: as spike1_initials_lights.defines() writes them */
#define S1_INI_SHOW SHOW
#define S1_INI_SHOW_RGB 0x2080FF
#define S1_INI_SHOW_SPEED RATE
#ifndef LAMPS
#define LAMPS 3,5,6,8,11,12,13,200
#endif
#define S1_INI_SHOW_LAMPS {LAMPS}
#endif
static char tty_path[64] = "/dev/no-adapter-here";
#define S1_FEED_TTY tty_path
#define g_open open
#define g_read read
#define g_write write
#define g_close close
#define g_snprintf snprintf
static char line[256];           /* the runtime's own name: a local that hides it writes through a wild pointer (PAD-2669) */
#define SAY(...) do { snprintf(line, sizeof line, __VA_ARGS__); puts(line); } while (0)
static int64_t fake_now = 1000;
static int64_t now_ms(void) { return fake_now; }
typedef struct { int node, idx; } sw_t;
static unsigned char nodes[16][8], nodes_seen[16];
static int closed(sw_t s) { return s.node >= 0 && nodes_seen[s.node] && !(nodes[s.node][s.idx >> 3] & (1u << (s.idx & 7))); }
static void find(void);
static volatile int practising;  /* as padvm_s1.c has it (PAD-2745) */
#define PRACTISING practising
#include "s1_scorefeed.h"
#include "s1_initials.h"

#ifdef S1_INI_HEADS
char g_ini_heads[4];
static uint32_t flash[0x1000 / 4], heads[0x1000 / 4][2];
const unsigned char *g_ini_flash = (const unsigned char *)flash;
uint32_t *g_ini_head(void *list, const uint64_t *at) { return list == g_ini_heads ? heads[*at / 4] : 0; }
/* the length the game would find for 0x100's script: where the script said, and where the recording starts */
static void head_line(uint64_t plays) { printf("HEAD %u %u\n", heads[0x100 / 4][0], heads[plays / 4][0]); }
#endif

static int no_buttons;
static void find(void)
{
    if (no_buttons) return;
    ini_sw[0] = (sw_t){8, 2}; ini_sw[1] = (sw_t){8, 3}; ini_sw[2] = (sw_t){1, 11};
}
static unsigned long long scores[8];
static unsigned players = 1;
unsigned char g_feed_players(void) { return (unsigned char)players; }
unsigned long long g_feed_score(unsigned char p) { return p >= 1 && p <= players ? scores[p - 1] : 999999999ull; }

unsigned short g_snd_left = 1, g_snd_right = 2, g_snd_enter = 3;
static int snd_log, snd_on[512];
int g_ini_sound(unsigned short n) { if (snd_log) printf("SOUND %u\n", n); return 0; }
int g_ini_sound_at(unsigned short n, unsigned entry) { snd_on[n] = 1; if (snd_log) printf("SOUND %u.%u\n", n, entry); return 0; }
int g_ini_sound_there(unsigned short n) { return snd_on[n]; }
void g_ini_sound_kill(unsigned short n)
{
    if (!n) { printf("KILLED EVERY SOUND\n"); exit(5); }
    if (snd_log && snd_on[n]) printf("QUIET %u\n", n);
    snd_on[n] = 0;
}
const unsigned g_adj_count = 100;
struct ini_table { int x; };
const struct ini_table g_adj_table = {0};
static int stock[128];
int g_adj_get(unsigned short n) { return stock[n]; }
int g_adj_default(unsigned short n) { return n; }
int g_adj_set(unsigned short n, int v) { if (n >= 100) { printf("GAME ASKED FOR ROW %u\n", n); exit(4); } return stock[n] = v; }
const void *g_table_entry(const struct ini_table *t, unsigned n) { (void)t; return (const char *)stock + n; }
void g_adj_menu(const unsigned short *list, unsigned short first, unsigned short last, unsigned short first2,
                unsigned short last2, unsigned short title)
{
    const unsigned short *type = &((const __typeof__(INI_ROW) *)pad_adj_entry(&g_adj_table, first2))->type;
    (void)list;
    printf("MENU %u-%u and %u-%u title %u value %d default %d type %d stock 5 %d\n", first, last, first2, last2, title,
           pad_adj_get(first2), pad_adj_default(first2), *type,
           pad_adj_entry(&g_adj_table, 5) == (const void *)((const char *)stock + 5));
}

/* ---- the lamps: light n has LEDs 3n and on, RGB when n is odd; 200 has none ---- */
static struct { int alpha, level, asks, changes, low, high; } led[1024];
static int lights_log, no_layer, layers, lamp_calls, lamp_busiest, lamp_jump;
#ifdef SHOW
static int lamp_rate;
static int64_t lamp_second;
static uint16_t led_ids[256][3];
static struct light_entry table[256];
const struct light_entry *g_light(unsigned char n)
{
    for (int k = 0; k < 3; k++) led_ids[n][k] = (uint16_t)(3 * n + k);
    table[n] = (struct light_entry){n == 200 ? 0 : led_ids[n], n & 1 ? 2 : n == 8 ? 3 : 1};
    return &table[n];
}
struct led_layer_s *g_layer_alloc(unsigned short s, unsigned char prio, unsigned x, void *cb, unsigned y)
{
    (void)s; (void)x; (void)cb; (void)y;
    layers++;
    printf("LAYER %d\n", prio);
    return no_layer ? 0 : (struct led_layer_s *)table;
}
void g_leda(unsigned short n, struct led_layer_s *l, unsigned char level, unsigned char alpha, unsigned char x)
{
    if (l != (struct led_layer_s *)table || !ini_up || x) printf("BAD LAMP CALL %u\n", n);
    lamp_calls++;
    if (now_ms() / 1000 != lamp_second) { lamp_second = now_ms() / 1000; lamp_rate = 0; }
    if (++lamp_rate > lamp_busiest) lamp_busiest = lamp_rate;
    if (!led[n].asks++) led[n].low = led[n].high = level;
    if (led[n].alpha != alpha || led[n].level != level) led[n].changes++; else printf("SAID TWICE %u\n", n);
    if (led[n].alpha == alpha && abs(led[n].level - level) > lamp_jump) lamp_jump = abs(led[n].level - level);
    led[n].alpha = alpha; led[n].level = level;
    if (level < led[n].low) led[n].low = level;
    if (level > led[n].high) led[n].high = level;
}
void g_alpha(unsigned short n, struct led_layer_s *l, unsigned char alpha)
{
    if (l != (struct led_layer_s *)table || ini_up || alpha || !led[n].alpha) printf("BAD HAND-BACK %u\n", n);
    led[n].alpha = 0;
}
#endif
static void lights_line(void)
{
    int held = 0;
    for (int i = 0; i < 1024; i++) held += led[i].alpha != 0;
    printf("LIGHTS layers %d calls %d held %d\nBUSIEST %d\nJUMP %d\n", layers, lamp_calls, held, lamp_busiest, lamp_jump);
    for (int i = 0; i < 1024; i++) if (led[i].asks) printf("LED %d changes %d from %d to %d\n", i, led[i].changes, led[i].low, led[i].high);
}

static const char *keys = "", *hs = "";
static int bounce, leaks, early, die, was_up;
static int64_t key_until, next_key, died;
static unsigned char want_down[3];
static uint8_t sh[VMD_W * VMD_H];
static jmp_buf dead;

static FILE *pictures;
static int panel(void)                                   /* the display's turn: 1 when the page went out */
{
    int up = ini_page(sh);
    ini_lights();
    if (!ini_up) for (int i = 0; i < 1024; i++) if (led[i].alpha) { printf("LAMP %d KEPT\n", i); break; }
    if (up && pictures) fwrite(sh, 1, sizeof sh, pictures);
    return up;
}

/* one update of every node board, as pad_update_inputs takes it, then the display's own turn */
static void boards(void)
{
    static const int at[3][2] = {{8, 2}, {8, 3}, {1, 11}};
    unsigned char b[2][8], copy[8];
    memset(b, 255, sizeof b);
    for (int k = 0; k < 3; k++) if (want_down[k]) b[at[k][0] == 1][at[k][1] >> 3] &= (unsigned char)~(1 << (at[k][1] & 7));
    for (int i = 0; i < 2; i++) {
        int node = i ? 1 : 8, kept = ini_keeps(node, nodes[node], b[i], nodes_seen[node], copy);
        const unsigned char *game = kept ? copy : b[i];
        memcpy(nodes[node], b[i], 8);
        nodes_seen[node] = 1;
        for (int j = 0; j < 8; j++) if (ini_up && game[j] != 255) leaks++;
        if (!ini_up && was_up && i && !(game[1] & 8)) printf("THE GAME SEES START\n");
    }
    if (ini_up) was_up = 1;
}
int g_sleep(unsigned ticks)
{
    fake_now += 16 * ticks;
    if (die && ini_up && !died) died = fake_now + 1000;
    if (died && fake_now >= died) longjmp(dead, 1);
    if (ini_up && fake_now >= key_until) {
        memset(want_down, 0, sizeof want_down);
        if (!key_until) next_key = fake_now + 300;
        key_until = fake_now;
        if (fake_now >= next_key && *keys) {
            int c = *keys++, hold = 90;
            if (c == 'l') want_down[0] = 1;
            if (c == 'r') want_down[1] = 1;
            if (c == 'R') { want_down[1] = 1; hold = 1000; }
            if (c == 's') want_down[2] = 1;
            if (c == '-') hold = 1000;
            if (c == 'b') { bounce = 6; hold = 120; }
            key_until = fake_now + hold;
            next_key = key_until + 90;
        }
    }
    if (bounce) want_down[1] = bounce-- & 1 ? 0 : 1;
    boards();
    if (!panel() && ini_up) printf("NO PAGE\n");
    feed_tick();
    return 0;
}
int g_hstd(void)
{
    if (*hs) pad_hstd_insert(0, 0, 0, (unsigned char)(*hs - '0'), hs + 2);
    hs = "";
    return 0;
}
int g_hstd_insert(const void *tab, unsigned idx, const void *entry, unsigned char player, const char *initials)
{
    (void)tab; (void)idx; (void)entry;
    printf("HIGH SCORE player %u %.3s\n", player, initials);
    return 0;
}

int main(int argc, char **argv)
{
    int i, m = -1, s = -1;
    char buf[16384];
    struct termios t;
    if (openpty(&m, &s, tty_path, 0, 0)) return 3;
    tcgetattr(s, &t);
    cfmakeraw(&t);
    tcsetattr(s, TCSANOW, &t);
    fcntl(m, F_SETFL, O_NONBLOCK);
    memset(nodes, 255, sizeof nodes);
    for (i = 1; i < argc; i++) {
        char *a = argv[i];
        if (!strncmp(a, "s=", 2)) {
            char *p = a + 2;
            for (players = 0; *p; p += *p == ',') scores[players++] = strtoull(p, &p, 10);
        } else if (!strncmp(a, "k=", 2)) keys = a + 2;
        else if (!strncmp(a, "hs=", 3)) hs = a + 3;
        else if (!strcmp(a, "pictures")) pictures = fopen("pictures.bin", "wb");
        else if (!strcmp(a, "early")) early = 1;
        else if (!strcmp(a, "practice")) practising = 1;
        else if (!strcmp(a, "die")) die = 1;
        else if (!strcmp(a, "lights")) lights_log = 1;
        else if (!strcmp(a, "nolayer")) no_layer = 1;
        else if (!strcmp(a, "nobuttons")) no_buttons = 1;
        else if (!strcmp(a, "sounds")) snd_log = 1;
#if S1_INI_SWAPS
        else if (!strcmp(a, "swap")) {
            printf("SWAP %d", (int)ini_swap(0x100) == 0x100);
            ini_up = 1;
            printf("%d%d", (int)ini_swap(0x100) == 0x900, (int)ini_swap(0x104) == 0x104);
            ini_up = 0; ini_gone = (uint32_t)now_ms() | 1u;
            printf("%d", (int)ini_swap(0x100) == 0x900);
            fake_now += 300;
            printf("%d\n", (int)ini_swap(0x100) == 0x100);
        }
#endif
#ifdef S1_INI_HEADS
        else if (!strcmp(a, "heads")) {
            flash[0x100 / 4] = 11; flash[0x900 / 4] = 99;
            ini_up = 1; head_line(ini_swap(0x100));
            ini_up = 0; head_line(ini_swap(0x100));
        }
#endif
        else if (!strcmp(a, "menu")) pad_adj_menu(0, 10, 50, 0, 0, 7);
        else if (!strncmp(a, "set=", 4)) printf("SET %d\n", pad_adj_set(100, atoi(a + 4)));
        else if (!strcmp(a, "over")) {
            int64_t from = fake_now;
            was_up = 0;
            if (!PRACTISING && !ini_game_end() && feed_keep()) feed_line(0);
            if (early) { want_down[2] = 1; boards(); key_until = fake_now + 400; next_key = key_until + 200; }
            if (!setjmp(dead)) pad_hstd();
            else { died = die = 0; for (int j = 0; j < 400; j++) { fake_now += 16; boards(); panel(); feed_tick(); } }
            printf("TOOK %d s\n", (int)((fake_now - from) / 1000));
            for (int j = 0; j < 60; j++) { if (j == 30) memset(want_down, 0, 3); fake_now += 16; boards(); panel(); feed_tick(); }
            if (panel()) printf("PAGE STILL UP\n");
            want_down[2] = 1; boards();                 /* the asking is over: Start is the game's again */
            want_down[2] = 0; boards();
            key_until = 0;
        } else if (!strcmp(a, "read")) {
            /* the kernel hands a terminal's bytes on in its own time: read until it has been quiet for 300 ms */
            struct pollfd pf = { m, POLLIN, 0 };
            int n = 0, r;
            while (n < (int)sizeof buf - 1 && poll(&pf, 1, 300) > 0 && (r = (int)read(m, buf + n, sizeof buf - 1 - n)) > 0) n += r;
            printf("OUT ");
            if (n > 0) fwrite(buf, 1, (size_t)n, stdout);
            printf("<\n");
        } else return 2;
    }
    if (lights_log) lights_line();
    printf("LEAKS %d\n", leaks);
    return 0;
}
