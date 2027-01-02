/* PAD-2820: the real mode runtime (jjpmodes.c) over a fake game's high score list with tables of every size a title has:
 * 13 functions (most), 18 (Hobbit's ArkChamp: its title and initials are the last two) and 25 (SingleChampFastestTime).
 *
 *   harness <folder> attract   both of the runtime's copies are made (the score feed's and a challenge's), then
 *                              attract shows every table: each of its functions is called
 *   harness <folder> bad       a jump to a bad address, as a short copy gave: what the crash log says */
#include "../tools/jjp_emu/jjpmodes.c"

#define F(n) static long f##n(void *o) { (void)o; return n; }
F(0) F(1) F(2) F(3) F(4) F(7) F(8) F(9) F(10) F(12) F(13) F(14) F(15) F(16) F(17) F(18) F(19) F(20) F(21) F(22) F(23) F(24)
#define NAMED(fn, sym, n) long fn(void *) __asm__(sym); long fn(void *o) { (void)o; return n; }
NAMED(winner, "_ZN8ArkChamp16get_winner_entryEj", 5)
NAMED(store, "_ZN8ArkChamp12store_winnerEjPKc", 6)
NAMED(score, "_ZN8ArkChamp9get_scoreEi", 11)
#define SLOTS13 0, 0, f0, f1, f2, f3, f4, winner, store, f7, f8, f9, f10, score, f12
const void *const vt13[] __asm__("_ZTV9SmallerCh") = { SLOTS13 };
const void *const vt18[] __asm__("_ZTV8ArkChamp") = { SLOTS13, f13, f14, f15, f16, f17 };
const void *const vt25[] __asm__("_ZTV22SingleChampFastestTime") = { SLOTS13, f13, f14, f15, f16, f17, f18, f19, f20, f21, f22, f23, f24 };
static const void *const vt_unknown[] = { SLOTS13 };    /* no symbol says its size */
static struct { const void *const *vt; } o13 = { vt13 + 2 }, o18 = { vt18 + 2 }, o25 = { vt25 + 2 }, ou = { vt_unknown + 2 };
static hs_node nu = { 4, &ou, "UNKNOWN", 0 }, n25 = { 3, &o25, "FASTEST", &nu }, n18 = { 2, &o18, "ARKENSTONE", &n25 }, n13 = { 1, &o13, "SMALL", &n18 };
hs_node *h_list __asm__("_ZN15HighScoreToDate9hstd_listE") = &n13;
int h_game_end(void) __asm__("_ZN15HighScoreToDate8game_endEv");
int h_game_end(void) { return 0; }

__attribute__((noinline)) void h_attract_page(long (*fn)(void *), void *o) { long r = fn(o); lg("back %ld", r); }

int main(int argc, char **argv)
{
    if (argc < 3) return 2;
    setenv("JJP_MODS_LOG", "/dev/stdout", 1);
    snprintf(hl_crash_path, sizeof hl_crash_path, "%s/pad_crash.log", argv[1]);
    hook_crashes(1);
    if (!strcmp(argv[2], "bad")) { h_attract_page((long (*)(void *))0xa1, &o18); return 0; }
    phj_tables();                                          /* the score feed's, then a challenge's over it */
    hs_install();
    void *fill[200];                                       /* the game goes on using its memory */
    for (int i = 0; i < 200; i++) memset(fill[i] = malloc(144), 0x5a, 144);
    static const struct { hs_node *n; int slots; } t[] = { { &n13, 13 }, { &n18, 18 }, { &n25, 25 }, { &nu, 13 } };
    for (int i = 0; i < 4; i++) {
        void **vt = *(void ***)t[i].n->obj;
        lg("%s: store %s, enabled %s", t[i].n->name, vt[6] == (void *)phj_store ? "ours" : "the game's", vt[3] == (void *)hs_game_enabled ? "ours" : "the game's");
        for (int k = 0; k < t[i].slots; k++) {
            if (k == 6) continue;
            long r = ((long (*)(void *))vt[k])(t[i].n->obj);
            if ((k == 3 ? (r & 0xff) : r) != k) { lg("WRONG %s function %d answers %ld", t[i].n->name, k, r); return 4; }
        }
        lg("PAGE %s", t[i].n->name);
    }
    return 0;
}
