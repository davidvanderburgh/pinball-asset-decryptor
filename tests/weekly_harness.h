/* PAD-2629: the challenge of the week's steps, shared by jjp_feed_harness.c and pb_feed_harness.c.  Include it before the
 * feed (the clock the runtime reads is ours) and call wkh_step on each line of the script:
 *   shift <seconds>    the machine's clock, off the computer's | unset   a clock that was never set
 *   menu <0|1>         a start menu is open | hold <mode>   prints whether it may start | cards   prints the attract cards */
#include <time.h>
static volatile long wkh_off;
static time_t wkh_time(time_t *t)
{
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    ts.tv_sec += wkh_off;
    if (t) *t = ts.tv_sec;
    return ts.tv_sec;
}
#define time(t) wkh_time(t)
#define WK_LOOK_MS 200
#define WK_RETRY_MS 1000
static volatile int wkh_menu;
static int wkh_menu_open(void) { return wkh_menu; }
static const char *wk_hold(const char *name);
static int wk_card(int k, char (*line)[64]);

static int wkh_step(const char *ln)
{
    long v;
    char line[4][64], name[64] = "";
    if (sscanf(ln, "shift %ld", &v) == 1) wkh_off = v;
    else if (!strncmp(ln, "unset", 5)) { wkh_off = 0; wkh_off = 86400 - (long)wkh_time(NULL); }
    else if (sscanf(ln, "menu %ld", &v) == 1) wkh_menu = (int)v;
    else if (sscanf(ln, "hold %63[^\n]", name) == 1) {
        const char *why = wk_hold(name);
        printf("HOLD %s: %s\n", name, why ? why : "may start");
    } else if (!strncmp(ln, "cards", 5)) {
        int n;
        for (int k = 0; (n = wk_card(k, line)) > 0; k++) {
            printf("CARD");
            for (int i = 0; i < n; i++) printf("|%s", line[i]);
            printf("\n");
        }
        printf("CARDS END\n");
    } else return 0;
    fflush(stdout);
    return 1;
}
