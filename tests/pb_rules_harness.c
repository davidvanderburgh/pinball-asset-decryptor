/* PAD-2366: tools/padvm/pbrules.h on its own (tests/test_pad2366_pb_rules.py builds and runs it). Prints "ok", or the
 * first check that failed. With a file and a live_balls address: where the ball save call is found in it. */
#include <elf.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int ints(const char *v, int *out, int cap)
{
    int n = 0, x, off;
    while (n < cap && sscanf(v, "%d%n", &x, &off) == 1) { out[n++] = x; v += off; }
    return n;
}
#include "pbrules.h"

#define CK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
static char B[100];

int main(int argc, char **argv)
{
    static uint8_t f[8 << 20];
    if (argc == 3) {
        FILE *h = fopen(argv[1], "rb");
        uint32_t n = h ? (uint32_t)fread(f, 1, sizeof f, h) : 0;
        uint64_t at = 0;
        int hits = pmr_saved_find(f, n, strtoull(argv[2], NULL, 16), &at);
        printf("%d %llx\n", hits, (unsigned long long)at);
        return 0;
    }
    pmr_t r = {0};
    long p = 0;
    CK(!pmr_cfg(&r, "points", "5"));

    /* shot_points: the first line with the switch, else points for a shot; rising multiplies either */
    CK(pmr_cfg(&r, "shot_points", "5000 1 2") && pmr_cfg(&r, "shot_points", "9000 2 3") && r.nsp == 2);
    CK(pmr_value(&r, 2, 1, 100, 1, &p) && p == 5000);
    CK(pmr_value(&r, 3, 0, 100, 1, &p) && p == 9000);
    CK(pmr_value(&r, 7, 1, 100, 4, &p) && p == 100);
    CK(!pmr_value(&r, 8, 0, 100, 1, &p));
    CK(pmr_cfg(&r, "ladder", "rising"));
    CK(pmr_value(&r, 1, 1, 100, 3, &p) && p == 15000);
    CK(pmr_value(&r, 7, 1, 100, 4, &p) && p == 400);
    CK(pmr_cfg(&r, "end_shots", "4 5") && pmr_in(r.ends, r.nends, 5) && !pmr_in(r.ends, r.nends, 6));

    /* start_max, cooldown, start_needs; each side its own */
    pmr_cfg(&r, "start_max", "2"); pmr_cfg(&r, "cooldown", "10"); pmr_cfg(&r, "needs", "3 ball");
    CK(r.needs == 3 && r.needs_ball);
    CK(!pmr_blocked(&r, 0, 100, 1, B, sizeof B));
    CK(pmr_blocked(&r, 0, 100, 0, B, sizeof B) && strstr(B, "this ball"));
    CK(pmr_blocked(&r, 0, 100, -1, B, sizeof B));
    pmr_started(&r, 0); r.ended[0] = 100;
    CK(pmr_blocked(&r, 0, 104, 1, B, sizeof B) && strstr(B, "6 s left"));
    CK(!pmr_blocked(&r, 1, 104, 1, B, sizeof B));
    CK(!pmr_blocked(&r, 0, 110, 1, B, sizeof B));
    pmr_started(&r, 0);
    CK(pmr_blocked(&r, 0, 200, 1, B, sizeof B) && strstr(B, "started 2 times"));
    pmr_new_game(&r);
    CK(!pmr_blocked(&r, 0, 101, 1, B, sizeof B));

    /* start_also */
    pmr_cfg(&r, "also", "2 10 11"); pmr_cfg(&r, "also", "1 12");
    CK(r.nalso == 2 && pmr_waiting(&r, 0) == 2);
    CK(!pmr_also_hit(&r, 0, 9) && pmr_also_hit(&r, 0, 10) && pmr_waiting(&r, 0) == 2);
    CK(pmr_also_hit(&r, 0, 11) && pmr_waiting(&r, 0) == 1 && !pmr_also_wants(&r, 0, 10));
    CK(pmr_waiting(&r, 1) == 2);
    CK(pmr_also_hit(&r, 0, 12) && pmr_waiting(&r, 0) == 0);
    pmr_started(&r, 0);
    CK(pmr_waiting(&r, 0) == 2);

    /* sound_at: once a run, never at or over the whole time */
    pmr_cfg(&r, "sound_at", "10 77"); pmr_cfg(&r, "sound_at_file", "5 modes_a b.wav"); pmr_cfg(&r, "sound_at", "30 1");
    CK(r.nat == 3 && r.at[0].snd == 77 && r.at[1].snd == -1 && !strcmp(r.at[1].file, "modes_a b.wav"));
    CK(pmr_sound_due(&r, 30, 29) == -1 && pmr_sound_due(&r, 30, 9.9) == 0 && pmr_sound_due(&r, 30, 9.8) == -1);
    CK(pmr_sound_due(&r, 30, 5) == 1 && pmr_sound_due(&r, 30, 1) == -1);
    pmr_started(&r, 0);
    CK(pmr_sound_due(&r, 30, 9) == 0);

    CK(pmr_shot_sound(&r, 1));
    pmr_cfg(&r, "shot_every", "3");
    CK(!pmr_shot_sound(&r, 1) && !pmr_shot_sound(&r, 2) && pmr_shot_sound(&r, 3) && pmr_shot_sound(&r, 6));

    /* lamp_pattern */
    int mode = 9;
    uint32_t c = 0;
    CK(!pmr_lamp(&r, 0, 3, 1, 0x0f0800, &mode, &c) && mode == 9 && c == 0x0f0800);
    pmr_cfg(&r, "lamp_pattern", "chase 2");
    for (int t = 0; t < 6; t++) for (int k = 0; k < 3; k++)
        CK(pmr_lamp(&r, k, 3, t * 0.5 + 0.01, 0, &mode, &c) && mode == (t % 3 == k));
    pmr_cfg(&r, "lamp_pattern", "pulse 1");
    CK(pmr_lamp(&r, 0, 1, 0, 0x0f0800, &mode, &c) && mode == 1 && c == 0);
    CK(pmr_lamp(&r, 0, 1, 0.5, 0x0f0800, &mode, &c) && c == 0x0f0800);
    CK(pmr_lamp(&r, 0, 1, 0.75, 0x0f0800, &mode, &c) && c == 0x080400);

    /* the events: live, new ball, ball, balls, in play, extra balls, saved, time */
    pmr_ev_t e = {0};
    CK(pmr_events(&e, 0, 0, 0, 3, 0, 0, 0, 0) == 0);
    CK(pmr_events(&e, 1, 1, 1, 3, 1, 0, 0, 1) == 0);
    CK(pmr_events(&e, 1, 0, 1, 3, 1, 0, 1, 2) == PMR_EV_SAVED);
    CK(pmr_events(&e, 1, 0, 1, 3, 1, 1, 1, 3) == PMR_EV_EXTRA);
    CK(pmr_events(&e, 1, 0, 1, 3, 1, 0, 1, 4) == 0);                                  /* it is played: none */
    CK(pmr_events(&e, 1, 0, 1, 3, 2, 0, 1, 5) == 0 && pmr_events(&e, 1, 0, 1, 3, 1, 0, 1, 5.2) == 0);
    CK(pmr_events(&e, 1, 0, 1, 3, 2, 0, 1, 6) == 0 && pmr_events(&e, 1, 0, 1, 3, 3, 0, 1, 7) == 0);
    CK(pmr_events(&e, 1, 0, 1, 3, 2, 0, 1, 8) == 0 && pmr_events(&e, 1, 0, 1, 3, 1, 0, 1, 9) == PMR_EV_MBEND);
    CK(pmr_events(&e, 1, 1, 2, 3, 1, 2, 1, 10) == 0);                                 /* the next player's count */
    CK(pmr_events(&e, 1, 1, 3, 3, 1, 0, 1, 11) == PMR_EV_LAST && pmr_events(&e, 1, 0, 3, 3, 1, 0, 1, 12) == 0);
    CK(pmr_events(&e, 1, 0, 3, 3, -1, -1, 1, 13) == 0);                               /* a game without the places */
    puts("ok");
    return 0;
}
