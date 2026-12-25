/* PAD-2367: tools/padvm/pbgate.h played alone: no video mode is installed, so nothing but the gate knows the switches. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static double T = 100;
static double now_s(void) { return T; }
#include "pbgate.h"
#define OK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)

int main(void)
{
    PG.can[22] = PG.can[7] = 1;
    PG.launch = 7; PG.button = 24; PG.lane = 23;
    OK(!pg_take(22));                               /* nothing held: the game's kick goes through */
    PG.on = 1;
    pg_edge(42, 1);
    OK(PG.lv[42] == 1);
    T += 10;
    OK(pg_take(22) && pg_take(22) && PG.nkept == 1 && PG.kept[0] == 22);
    OK(pg_take(7) && PG.nkept == 1);                /* the launch is not played back */
    OK(!pg_take(3));                                /* a sling is no eject */
    PG.pass[22] = T + 1;
    OK(!pg_take(22));                               /* our own kick */
    PG.on = 0; PG.by_hand = 1;
    OK(pg_take(7));                                 /* the ball waits for the button */
    pg_edge(24, 1);
    T += 5;
    OK(!pg_take(7));                                /* still pressed */
    pg_edge(24, 0);
    OK(PG.lv[24] == 0 && pg_take(7));
    puts("ok");
    return 0;
}
