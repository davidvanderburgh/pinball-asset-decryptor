/* s1_page.h - the settings page (../padpage.h) on a Stern Spike 1 game's display (PAD-2450): the machine's side of it.
 *
 * Included by padrules_s1.h when the program carries custom modes or captions. While the page is open the game does
 * not see the two flipper buttons. The values are kept in /data, where the game keeps its own settings: /games, with the
 * program in it, is mounted read only on the machine.
 */
#ifndef S1_PAGE_H
#define S1_PAGE_H

#ifndef S1P_FILE
#define S1P_FILE "/data/pad_settings.cfg"
#endif

extern int g_rename(const char *a, const char *b) __asm__("rename");

static int pgh_read(char *b, int cap)
{
    int fd = g_open(S1P_FILE, O_RDONLY), n = 0, r;
    if (fd < 0) return -1;
    while (n < cap && (r = g_read(fd, b + n, (unsigned)(cap - n))) > 0) n += r;
    g_close(fd);
    return n;
}

static int pgh_write(const char *b, int n)
{
    int fd = g_open(S1P_FILE ".new", O_WRONLY | O_CREAT | O_TRUNC, 0666);
    int ok = fd >= 0 && g_write(fd, b, (unsigned)n) == n;
    if (fd >= 0) g_close(fd);
    return ok && g_rename(S1P_FILE ".new", S1P_FILE) == 0;
}

#define PG_PAGE PR_PAGE
#define PG_DATA PR_DATA
#define PG_NOW() now_ms()
#define PG_SLUG S1_SLUG
#define PG_LOG SAY
#define PG_SNPRINTF g_snprintf
#if S1_COLOUR
#define PG_RECOLOURS                    /* pad_led_data recolors our lamps along with the game's */
#endif
#if S1_NAMES
#define PG_NAMED                        /* PAD-2736: a player's name may bring a handicap (s1_names.h) */
#endif
#include "padpage.h"

#if S1_NAMES
/* mode i's values when the player up has a handicap with their name, by it and the game's difficulty; 0: they have none, and
 * the operator's hold. As the Chicago Gaming remakes' (plugins/cgc/padrules_votes.h). */
static const struct pr_lrow *prh_named(int i)
{
    static struct pr_lrow row[PR_MAX_MODES];
    const struct pr_mode *m = &PR_DATA.mode[i];
    struct pr_lrow *r = &row[i];
    int h = hear_level(prh_player()), d = prh_difficulty();
    if (!h || !(PR_PAGE.takes >> i & 1)) return 0;
    r->seconds = (uint16_t)pg_scale(m->seconds, h, d, 0, 0xFFFF);
    r->complete = (uint16_t)pg_scale(m->complete, h, d, 1, 0xFFFF);
    r->start_count = m->start_count <= 1 ? m->start_count : (uint16_t)pg_scale(m->start_count, h, d, 1, 0xFFFF);
    r->ball_save = (uint8_t)pg_scale(m->ball_save, h, d, 0, 120);
    return r;
}
#endif

#endif
