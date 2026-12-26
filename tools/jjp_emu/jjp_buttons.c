/* jjp_buttons.c - PAD-2373: remote buttons on a Jersey Jack game (#included by jjpmodes.c).
 *
 * Works with or without modes, and hooks nothing.  The game's realtime thread (Switch::realtime) reads the switch
 * board's frame every millisecond and counts how long each switch has been the other way; once a switch has been open
 * for its own open count (+0x1c) it is released.  A press here is what that thread writes when it closes a switch, with
 * the open count out of reach so the real, open contact does not take it back at once.  Letting go puts the count
 * back, and the game itself releases the switch within a few milliseconds, as for a finger.  The real button works
 * all the while.  Proven on GNR 3.03 (menu buttons, Start, flippers).
 *
 * The fields are used only when Switch::realtime has the very instructions that write them. */
#include "pad_buttons.h"

enum { SWB_FN = 0x10, SWB_OPENS = 0x1c, SWB_LIVE = 0x3e, SWB_NOPEN = 0x44, SWB_PEND = 0x48, SWB_CLOSED = 0x61 };
static const char *const btn_syms[PADB_N][2] = {
    { "dswitch_cancel", NULL }, { "dswitch_minus", NULL }, { "dswitch_plus", NULL }, { "dswitch_enter", NULL },
    { "dswitch_start", NULL }, { "dswitch_l_flipper_lo", "dswitch_l_flipper" }, { "dswitch_r_flipper_lo", "dswitch_r_flipper" } };

/* movb $1,0x3e(r) / movb $1,0x61(r) / lock addl $1,0x48(r) / cmp 0x1c(r),r: r is any base register */
static int btn_layout(const unsigned char *f)
{
    int live = 0, closed = 0, pend = 0, opens = 0;
    if (!f) return 0;
    for (int i = 0; i < 0x400; i++) {
        const unsigned char *p = f + i;
        if (p[0] == 0xc6 && (p[1] & 0xf8) == 0x40 && p[3] == 1) { live |= p[2] == SWB_LIVE; closed |= p[2] == SWB_CLOSED; }
        if (p[0] == 0xf0 && p[1] == 0x83 && (p[2] & 0xf8) == 0x40 && p[3] == SWB_PEND && p[4] == 1) pend = 1;
        if (p[0] == 0x3b && (p[1] & 0xc0) == 0x40 && p[2] == SWB_OPENS) opens = 1;
    }
    return live && closed && pend && opens;
}

static void *btn_thread(void *arg)
{
    (void)arg;
    char *sw[PADB_N] = { 0 };
    int kept[PADB_N] = { 0 };
    unsigned have = 0, down = 0;
    char *door = sym("dswitch_coin_door_open");
    if (!door) door = sym("dswitch_coin_door");
    if (!btn_layout(sym("_ZN6Switch8realtimeEPKh"))) { lg("remote buttons: this game's switch code is not one PAD knows - off"); return NULL; }
    for (int i = 0; i < PADB_N; i++) for (int k = 0; k < 2 && !sw[i]; k++) sw[i] = sym(btn_syms[i][k]);
    /* the game fills its switches in while it starts */
    for (int t = 0; t < 600 && !(sw[PADB_ENTER] && *(void **)(sw[PADB_ENTER] + SWB_FN)); t++) usleep(100000);
    usleep(3000000);
    for (int i = 0; i < PADB_N; i++) if (sw[i]) {
        int n = *(int *)(sw[i] + SWB_OPENS);
        if (*(void **)(sw[i] + SWB_FN) && n > 0 && n < 100000) have |= 1u << i;
    }
    lg("remote buttons: on, %d buttons, %s", __builtin_popcount(have), door ? "only while the coin door is open" : "no door switch");
    for (;; usleep(10000)) {
        int d = !door ? PADB_DOOR_NONE : *(volatile char *)(door + SWB_LIVE) ? PADB_DOOR_SHUT : PADB_DOOR_OPEN;
        unsigned want = padb_want(d) & have;
        for (int i = 0; i < PADB_N; i++) {
            unsigned b = 1u << i;
            if ((want & b) && !(down & b)) {
                down |= b;
                kept[i] = *(int *)(sw[i] + SWB_OPENS);
                __atomic_store_n((int *)(sw[i] + SWB_OPENS), 0x7fffffff, __ATOMIC_SEQ_CST);
                __atomic_store_n((int *)(sw[i] + SWB_NOPEN), 0, __ATOMIC_SEQ_CST);
                if (!__atomic_exchange_n(sw[i] + SWB_LIVE, 1, __ATOMIC_SEQ_CST)) {   /* 1 already: a finger is on it */
                    __atomic_fetch_add((int *)(sw[i] + SWB_PEND), 1, __ATOMIC_SEQ_CST);
                    __atomic_store_n(sw[i] + SWB_CLOSED, 1, __ATOMIC_SEQ_CST);
                }
                lg("remote buttons: %s pressed", padb_name[i]);
            } else if (!(want & b) && (down & b)) {
                down &= ~b;
                __atomic_store_n((int *)(sw[i] + SWB_OPENS), kept[i], __ATOMIC_SEQ_CST);
            }
        }
        padb_say(d, have);
    }
    return NULL;
}

/* from the constructor, once moddir is known */
static void btn_start(void)
{
    pthread_t t;
    if (padb_on(moddir) && pthread_create(&t, NULL, btn_thread, NULL) == 0) pthread_detach(t);
}
