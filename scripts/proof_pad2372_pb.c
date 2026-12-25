/* PAD-2372: Pinball Brothers' own runtime (tools/padvm/padvm_pbio.c, whole) reading the padmodes.cfg the Start Menu
 * tab staged, its flipper switches pressed on a made-up clock.  No machine OS is needed, and no game runs: what is
 * proven is the menu the runtime puts in the shared block its screen program draws, not the picture.
 *   gcc -O1 -w -Ipinball_decryptor/core/video_mode/engine -o pb scripts/proof_pad2372_pb.c -ldl -lpthread -lm && PADVM_DIR=<copy of the vm dir> ./pb */
#define _GNU_SOURCE
#include <time.h>
static double T0 = 1000;
static int fake_clock(int id, struct timespec *t) { (void)id; t->tv_sec = (long)T0; t->tv_nsec = (long)((T0 - (long)T0) * 1e9); return 0; }
#define clock_gettime fake_clock
#include "../tools/padvm/padvm_pbio.c"
#undef clock_gettime

static void run(double s) { for (double e = T0 + s; T0 < e; T0 += 0.05) pr_menu_tick(0); }
static void sw(int l, int r, double s) { PL.down[PL.btn[0]] = l; PL.down[PL.btn[1]] = r; run(s); }
static void tap(int l, int r) { sw(l, r, 0.2); sw(0, 0, 0.3); }
static void see(const char *w)
{
    printf("%-9s %d %s |", w, PM.sh->menu.on, PM.sh->menu.title);
    if (PM.sh->menu.on) printf(" %s", PM.sh->menu.item[PM.sh->menu.sel]);
    printf("\n");
}
/* the two let go together, then one after the other */
static void both(int apart) { sw(1, 1, 0.2); if (apart) sw(0, 1, 0.1); sw(0, 0, 0.3); }
int main(void)
{
    role = 2; pm_init(); PR.en = 1;
    if (!PM.sh || !PR.on) { printf("NOT READY: shared %p, practice %d\n", (void *)PM.sh, PR.on); return 1; }
    sw(1, 1, 1.4); see("held1.4s"); sw(1, 1, 0.3); sw(0, 0, 0.2); see("open");
    double t = T0;
    while (PM.sh->menu.on && T0 < t + 200) run(0.05);
    printf("closed after %.0f s\n", T0 - t + 0.2);
    sw(1, 1, 1.7); sw(0, 0, 0.2);
    int n = ml_count() + 1;
    for (int i = 0; i < n; i++) { see("root"); tap(0, 1); }
    see("wrapped"); tap(0, 1); tap(0, 1);
    both(0); see("both");
    while (PR.sel) { tap(0, 1); see("right"); }
    both(1); see("both");
    both(1); if (ml_count() > 1) tap(0, 1); see("pick");
    int p = pr_picked();
    printf("Start plays: %s\n", p ? PR.line[p - 1].name : "NORMAL GAME");
    return 0;
}
