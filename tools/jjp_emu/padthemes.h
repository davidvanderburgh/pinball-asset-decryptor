/* padthemes.h - PAD-2497: themes, for the runtimes that change a file as the game opens it.
 *
 * <mode folder>/themes.cfg (plugins/mode_themes.py writes it), TAB-separated:
 *     names   <n> <a|b|c>              the themes, theme 1 the game as it was written
 *     picture <theme> <key> <file>     in that theme the game's picture <key> is themes/<file>
 *     clip    <theme> <key> <file>     ... and its clip
 *     music   <theme> <mode>           the music mode that goes with it (the settings page's business, not this file's)
 *     dates   <theme> <mmdd> <mmdd>    the days it is worn by itself (padcalendar.h, PAD-2577)
 * A key is the end of the file's path in the game.  pth_map(path) is the file to open in the place of *path*, or NULL.
 * The operator's theme is in a one-line file the settings page writes (pth_state), with the dates it was picked over
 * ("1 2:20261201"): read again at each swap, so a change on the machine is there at the next open.  The dates are
 * worked out here as well as on the page: this program may open pictures before the page's has started.  Goes before padclips.h's random pick: a theme's clip is always itself. */
#ifndef PADTHEMES_H
#define PADTHEMES_H
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "padcalendar.h"

#define PTH_CFG "themes.cfg"
#define PTH_DIR "themes"
#define PTH_HASH 4096
#ifndef PTH_LOG
#define PTH_LOG(...) do { } while (0)
#endif

struct pth_file {
    struct pth_file *next;
    int theme;
    size_t ntail;
    char *tail, *file;             /* "/" + the end of the game's path; the file in its place */
};
static struct pth_file *pth_by[PTH_HASH];
static int pth_n;
static volatile int pth_on;
static char pth_state[600];
static struct cal pth_cal;

/* no atoi: a new glibc's headers make it __isoc23_strtol, which a Jersey Jack game's older one lacks */
static int pth_int(const char *s) { int n = 0; while (*s >= '0' && *s <= '9' && n < 1000) n = n * 10 + *s++ - '0'; return n; }
static unsigned pth_hash(const char *s) { unsigned h = 5381; while (*s) h = h * 33 ^ (unsigned char)*s++; return h % PTH_HASH; }

/* The files of <dir>/themes.cfg; <state> is the one-number file.  Returns how many files there are. */
static int pth_load(const char *dir, const char *state)
{
    char path[1024], line[4096];
    if (!dir || !*dir || pth_on) return pth_n;
    snprintf(pth_state, sizeof pth_state, "%s", state ? state : "");
    snprintf(path, sizeof path, "%s/%s", dir, PTH_CFG);
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    while (fgets(line, sizeof line, f)) {
        char *a[4], *p = line; int n = 0;
        line[strcspn(line, "\r\n")] = 0;
        if (cal_line(&pth_cal, line)) continue;
        while (n < 4 && p) { a[n++] = p; if ((p = strchr(p, '\t'))) *p++ = 0; }
        if (n < 4 || (strcmp(a[0], "picture") && strcmp(a[0], "clip")) || !*a[2] || strchr(a[3], '/')) continue;
        struct pth_file *e = calloc(1, sizeof *e);
        while (*a[2] == '/') a[2]++;
        if (!e || asprintf(&e->tail, "/%s", a[2]) < 0 || asprintf(&e->file, "%s/%s/%s", dir, PTH_DIR, a[3]) < 0) break;
        if (access(e->file, R_OK)) { PTH_LOG("themes: %s is missing; left out", e->file); free(e->tail); free(e->file); free(e); continue; }
        e->theme = pth_int(a[1]); e->ntail = strlen(e->tail);
        unsigned h = pth_hash(strrchr(e->tail, '/') + 1);
        e->next = pth_by[h]; pth_by[h] = e; pth_n++;
    }
    fclose(f);
    cal_clock(&pth_cal);
    if (pth_n) pth_on = 1;
    return pth_n;
}

#ifdef PTH_NOW
static int pth_now(void) { return PTH_NOW(); }      /* the runtime has the setting itself */
#else
static int pth_now(void)
{
    int t = 1, on;
    char over[128] = "";
    struct cal c = pth_cal;                     /* its own: two threads may be opening files */
    FILE *f = *pth_state ? fopen(pth_state, "r") : NULL;
    if (f) {
        char ln[160] = "";
        const char *q = fgets(ln, sizeof ln, f) ? cal_num(ln, &t) : NULL;
        fclose(f);
        if (!q) t = 1; else cal_word(q, over, sizeof over);
    }
    if (!c.n) return t;
    cal_skips(&c, over, c.skip);
    on = cal_worn(&c);
    return on ? on : t;
}
#endif

static const char *pth_map(const char *path)
{
    if (!pth_on || !path) return NULL;
    const char *b = strrchr(path, '/');
    size_t n = strlen(path);
    int t = 0;
    for (struct pth_file *e = pth_by[pth_hash(b ? b + 1 : path)]; e; e = e->next) {
        int whole = n + 1 == e->ntail && !strcmp(path, e->tail + 1);       /* a path from the game's folder */
        if (!whole && (n < e->ntail || strcmp(path + n - e->ntail, e->tail))) continue;
        if (!t) t = pth_now();
        if (e->theme == t) return e->file;
    }
    return NULL;
}
#endif
