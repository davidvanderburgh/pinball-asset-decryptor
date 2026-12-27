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
#include "padpage.h"

#endif
