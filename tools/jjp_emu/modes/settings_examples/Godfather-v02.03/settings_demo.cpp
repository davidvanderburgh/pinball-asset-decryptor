// PAD-2019: a mode that reads its own rows under CUSTOM CODE (jjp_mode.h API 12).
// Two rows come from its .mode file (setting = ...), one from here (.settings).
#include "jjp_mode.h"

static const char *const rows[] = {
    "secs | Mode Time | 10-40 by 5 | 20 | Seconds the mode runs. 20 by default.",
    0
};
static long long shots_needed, bonus;

static void start()
{
    shots_needed = jm_setting("shots");                 // a number row: the number (3-8)
    static const long long bonuses[] = { 0, 2000000, 10000000 };
    long long b = jm_setting("bonus");                  // a name row: its place (0 Off, 1 Small, 2 Big)
    bonus = b >= 0 && b <= 2 ? bonuses[b] : 0;
    jm_set_seconds((int)jm_setting("secs"));
    jm_log("settings: shots %lld, bonus %lld (row %lld), seconds %lld", shots_needed, bonus, b, jm_setting("secs"));
}

static void scored(const char *sw)
{
    (void)sw;
    if (jm_hits() < shots_needed) return;
    if (bonus) jm_score(bonus);
    jm_end();
}

JM_REGISTER({ .api = JM_API, .start = start, .scored = scored, .settings = rows });
