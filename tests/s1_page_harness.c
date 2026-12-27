/* PAD-2450: drives tools/padvm/s1/padrules_s1.h with its settings page (s1_page.h) on Linux: the machine's own code,
 * with stand-ins for the game program's calls and the clock in our hands. padrules_data.h is the one the build writes.
 *
 * Usage: harness word word ...   (S1P_FILE, the settings file, is set by the compile)
 *   t<ms>      time passes, a frame sent every 16 ms and none drawn (a still attract scene)
 *   draw       the game draws a new picture
 *                    L+ L- R+ R-  a flipper button's switch
 *   game end   a game starts, ends                     p<n>         player n up
 *   show       the page: OPEN row value | closed       lv           the values the modes play with, and co-op
 *   access     the idle pause, the insert colors and how often the game's timers were asked to wait
 *   led=<rgb>  an RGB insert the game lights in this color: what the node bus is told
 *   clock=22:00 year=<n>  the machine's own clock   vol=<n> center=<n>  the game sets its volume (0 to 63)
 *   bang       the game fires its knocker and shaker   amp          what the amplifiers and the two were told
 *   say=<hex>  the recording at this place starts    over         it goes quiet
 *   words      a callout's words on the picture: the rows of dots they take, or none
 *   sees       what the game sees of the two buttons   dump=<file>  the display's shades, a byte a dot
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "vm_engine.h"
#include "vm_dots.h"
#include "vm_total.h"

#define S1_RULES 1
#define S1_LED4 0
#define S1_SCORE32 0
#define S1_BALL_SAVE 1
#define S1_PAUSE 1
#define S1_COLOUR 1
#define S1_QUIET 1
#define S1_SHAKER 2
extern long g_time(long *t) __asm__("fake_time");
extern void *g_localtime_r(const long *t, void *tm) __asm__("fake_localtime");
#define S1_SLUG "test"
extern int g_open(const char *p, int fl, ...) __asm__("open");
extern int g_read(int fd, void *b, unsigned long n) __asm__("read");
extern int g_write(int fd, const void *b, unsigned long n) __asm__("write");
extern int g_close(int fd) __asm__("close");
extern int g_snprintf(char *s, unsigned long n, const char *f, ...) __asm__("snprintf");
#define O_RDONLY 0
#define O_WRONLY 1
#define O_CREAT 0100
#define O_TRUNC 01000
static int64_t fake_now = 1000;
static int64_t now_ms(void) { return fake_now; }
static char line[256];
#define SAY(...) do { g_snprintf(line, sizeof line, __VA_ARGS__); fprintf(stderr, "%s\n", line); } while (0)
static volatile int in_game;
static int playing;
extern unsigned char g_ball(void);
extern void g_score(unsigned long long pts);
#include "../tools/padvm/s1/padrules_s1.h"

static int up = 1;
unsigned char g_ball(void) { return 1; }
void g_score(unsigned long long p) { (void)p; }
struct led_layer_s *g_layer_alloc(unsigned short s, unsigned char p, unsigned x, void *cb, unsigned y)
{ (void)s; (void)p; (void)x; (void)cb; (void)y; return 0; }
void g_leda(unsigned short l, struct led_layer_s *y, unsigned char a, unsigned char b, unsigned char c)
{ (void)l; (void)y; (void)a; (void)b; (void)c; }
void g_alpha(unsigned short l, struct led_layer_s *y, unsigned char a) { (void)l; (void)y; (void)a; }
/* light 7 is an RGB insert on LEDs 30 (green), 31 (red), 32 (blue); light 8 a white one on LED 33 */
static const uint16_t rgb_leds[3] = {31, 30, 32}, white_led[1] = {33};
static const struct light_entry rgb_light = {rgb_leds, 2}, white_light = {white_led, 0};
const struct light_entry *g_light(unsigned char n) { return n == 7 ? &rgb_light : n == 8 ? &white_light : 0; }
static unsigned char led_now[64][48];
const unsigned char *g_led_data(unsigned short led) { return led_now[led]; }
static int timer_calls;
void g_pause_timers(unsigned ticks) { timer_calls += ticks == 40; }
unsigned g_fire(unsigned char c, unsigned short ms, void *a, void *b, void *d, int e)
{ (void)c; (void)ms; (void)a; (void)b; (void)d; (void)e; return 0; }
void g_coil_on(unsigned char c) { (void)c; }
void g_coil_off(unsigned char c) { (void)c; }
void g_sound(unsigned short n) { (void)n; }
unsigned char g_player_up(void) { return (unsigned char)up; }
unsigned char g_players(void) { return 4; }
unsigned char g_balls_per_game(void) { return 3; }
unsigned char g_balls_in_play(void) { return 1; }
unsigned long long g_score_get(void) { return 0; }
int g_ball_save(unsigned short a, unsigned short b, unsigned c, unsigned d) { (void)a; (void)b; (void)c; (void)d; return 1; }
void g_ball_start(void) {}
void g_endball(void) {}
void g_tilt(void) {}
/* quiet hours: the time of day in our hands, and what the amplifiers, the knocker and the shaker were told */
static int clock_min = 12 * 60, clock_year = 2026, amp_main = -1, amp_center = -1, knocks, shakes;
long g_time(long *t) { (void)t; return 1; }
void *g_localtime_r(const long *t, void *tm)
{
    int *p = tm;
    (void)t;
    p[5] = clock_year - 1900; p[2] = clock_min / 60; p[1] = clock_min % 60;
    return tm;
}
void g_vol_main(unsigned char v) { amp_main = v; }
void g_vol_center(unsigned char v) { amp_center = v; }
void g_vol_master(unsigned char v) { amp_main = amp_center = v; }
int g_knocker(int what, unsigned char a, unsigned b) { (void)what; (void)a; (void)b; return ++knocks; }
int g_shaker(int least, unsigned a) { (void)least; (void)a; return ++shakes; }

#if S1_CAPTIONS
static uint8_t channel[2];
uint32_t g_decode_pdi(uint64_t off, uint8_t *dev, uint64_t *out) { *dev = 0; *out = off; return 7; }
#endif
static unsigned char node[16][8];
static void button(int id, int down)
{
    unsigned char was[8], *b = node[id >> 6];
    memcpy(was, b, 8);
    if (down) b[(id & 63) >> 3] &= (unsigned char)~(1u << (id & 7)); else b[(id & 63) >> 3] |= (unsigned char)(1u << (id & 7));
    s1r_inputs(id >> 6, was, b, 1);
}

int main(int argc, char **argv)
{
    static uint8_t sh[VMD_W * VMD_H];
    memset(node, 0xFF, sizeof node);
    s1r_frame();
    for (int a = 1; a < argc; a++) {
        const char *w = argv[a];
        if (w[0] == 't') {
            for (int ms = atoi(w + 1); ms > 0; ms -= 16) { fake_now += ms < 16 ? ms : 16; s1r_page(sh); }
        } else if ((w[0] == 'L' || w[0] == 'R') && (w[1] == '+' || w[1] == '-')) {
            button(w[0] == 'L' ? PR_PAGE.left : PR_PAGE.right, w[1] == '+');
        } else if (!strcmp(w, "game")) { in_game = 1; s1r_event(EV_GAME_START); s1r_frame(); s1r_page(sh); }
        else if (!strcmp(w, "draw")) s1r_frame();
        else if (!strcmp(w, "end")) { in_game = 0; s1r_event(EV_GAME_END); s1r_frame(); }
        else if (w[0] == 'p') up = atoi(w + 1);
        else if (!strcmp(w, "show")) {
            char h[32], v[32];
            if (!PG.open) { puts("closed"); continue; }
            pg_heading(PG.row, h, sizeof h);
            pg_value(pg_key(PG.row), PG.v[pg_key(PG.row)], v, sizeof v);
            printf("OPEN %s  %d/%d = %s\n", h, PG.row + 1, pg_rows(), v);
        } else if (!strcmp(w, "lv")) {
            for (int i = 0; i < PR_DATA.count; i++) {
                const struct pr_lrow *r = pr_lrow(i);
                if (r) printf("lv %d: %d %d %d %d\n", i, r->seconds, r->complete, r->start_count, r->ball_save);
                else printf("lv %d: as written\n", i);
            }
            printf("coop %d side %d\n", prh_coop(), pr_side_of(1));
        } else if (!strcmp(w, "access")) {
            printf("idle %d cvd %d timers %d\n", prh_idle(), PG.cvd, timer_calls);
        } else if (!strncmp(w, "clock=", 6)) clock_min = atoi(w + 6) * 60 + atoi(w + 9);
        else if (!strncmp(w, "year=", 5)) clock_year = atoi(w + 5);
        else if (!strncmp(w, "vol=", 4)) pad_vol_master((unsigned char)atoi(w + 4));
        else if (!strncmp(w, "center=", 7)) pad_vol_center((unsigned char)atoi(w + 7));
        else if (!strcmp(w, "bang")) { pad_knocker(0, 1, 2); pad_shaker(2, 200); }
        else if (!strcmp(w, "amp")) printf("main %d center %d knocks %d shakes %d\n", amp_main, amp_center, knocks, shakes);
        else if (!strncmp(w, "led=", 4)) {      /* the insert set to a color: what the sender is told, and what stays */
            unsigned rgb = (unsigned)strtoul(w + 4, 0, 16), got = 0;
            led_now[31][10] = (unsigned char)(rgb >> 16); led_now[30][10] = (unsigned char)(rgb >> 8);
            led_now[32][10] = (unsigned char)rgb; led_now[33][10] = 77; led_now[31][16] = 9;
            got = pad_led_data(31)[10]; got = got << 8 | pad_led_data(30)[10]; got = got << 8 | pad_led_data(32)[10];
            printf("led %06X white %d fade %d kept %d\n", got, pad_led_data(33)[10], pad_led_data(31)[16],
                   led_now[31][10] == rgb >> 16 && led_now[30][10] == (rgb >> 8 & 255) && led_now[32][10] == (rgb & 255));
#if S1_CAPTIONS
        } else if (!strncmp(w, "say=", 4)) {
            uint64_t at = 0, off = strtoull(w + 4, 0, 16);
            if (pad_decode_pdi(off, channel, &at) != 7 || at != off) puts("the game got something else");
            channel[1] = 1;
        } else if (!strcmp(w, "over")) { channel[1] = 0;
        } else if (!strcmp(w, "words")) {
            static uint8_t was[2048], out[2048];
            int from = -1, to = -1, kept = 1;
            memset(was, 0xFF, sizeof was);
            if (!s1r_caption(was, out, sizeof was)) { puts("no words"); continue; }
            for (int y = 0; y < VMD_H; y++) {
                if (memcmp(out + y * 16, was + y * 16, 16)) { if (from < 0) from = y; to = y; }
            }
            for (int i = 0; i < 2048; i++) kept &= was[i] == 0xFF;
            printf("words on rows %d-%d%s\n", from, to, kept ? "" : ", the game's picture is spoiled");
#endif
        } else if (!strcmp(w, "sees")) {
            unsigned char c[8];
            int n = PR_PAGE.left >> 6, i = PR_PAGE.left & 63, own = s1r_keeps(n, node[n], c);
            printf("game sees left %s\n", (own ? c : node[n])[i >> 3] >> (i & 7) & 1 ? "open" : "closed");
        } else if (!strncmp(w, "dump=", 5)) {
            memset(sh, 5, sizeof sh);
            printf("drew %d\n", s1r_page(sh));
            FILE *f = fopen(w + 5, "wb");
            fwrite(sh, 1, sizeof sh, f);
            fclose(f);
        } else return 2;
    }
    return 0;
}
