/* padcalendar.h - PAD-2577: a theme with dates is worn on those days, every year, and the usual look comes back after.
 *
 * core/theme_dates.py is the reference; padmodes_proc.py, pad_modes.gd, PadCalendar.cs and avtheme.sh do the same.
 * themes.cfg has a line a theme with dates, the one to wear first when two fit a day before the other:
 *     dates   <theme> <mmdd> <mmdd>
 * Which theme it is is settled once, as the program starts, by the machine's clock.  The operator's own pick ("kept")
 * is what the settings file goes on saying while a dated theme is worn.  The Theme row left on another theme is a pick
 * and holds until the dates that run today are over: a skip, "<theme>:<the day its run began>", comma-separated. */
#ifndef PADCALENDAR_H
#define PADCALENDAR_H
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define CAL_THEMES 8
#define CAL_FN static __attribute__((unused))
struct cal {
    int n, year, on, kept, music, mauto, mkept;     /* on: the theme worn by date, 0 none; music: its music mode */
    unsigned today;                                 /* yyyymmdd as the program started, 0: a clock nobody set */
    struct { int t; unsigned from, to; } d[CAL_THEMES];
    unsigned skip[CAL_THEMES + 1], mskip[CAL_THEMES + 1];
};

/* the next number, or word, of a line -> what follows it, NULL when there is none.  No scanf: newer headers bind it to
 * __isoc23_sscanf, which a machine's older C library lacks */
CAL_FN const char *cal_num(const char *s, int *v)
{
    int neg = 0, n = 0;
    if (!s) return NULL;
    s += strspn(s, " \t\r\n");
    if (*s == '-') neg = 1, s++;
    if (*s < '0' || *s > '9') return NULL;
    while (*s >= '0' && *s <= '9' && n < 100000000) n = n * 10 + *s++ - '0';
    *v = neg ? -n : n;
    return s;
}
CAL_FN const char *cal_word(const char *s, char *out, size_t size)
{
    size_t n;
    if (!s) return NULL;
    s += strspn(s, " \t\r\n");
    if (!(n = strcspn(s, " \t\r\n"))) return NULL;
    snprintf(out, size, "%.*s", (int)n, s);
    return s + n;
}

/* a line of themes.cfg -> 1 it was a dates line */
CAL_FN int cal_line(struct cal *c, const char *ln)
{
    int t, a, b;
    if (strncmp(ln, "dates\t", 6)) return 0;
    if (c->n < CAL_THEMES && cal_num(cal_num(cal_num(ln + 6, &t), &a), &b) && t >= 2 && t <= CAL_THEMES) {
        c->d[c->n].t = t; c->d[c->n].from = (unsigned)a; c->d[c->n].to = (unsigned)b; c->n++;
    }
    return 1;
}

CAL_FN unsigned cal_in_year(unsigned md, unsigned y) { return md == 229 && (y % 4 || (y % 100 == 0 && y % 400)) ? 228 : md; }

/* the day the run of the dates a..b that <today> falls in began, 0 outside them */
CAL_FN unsigned cal_began(unsigned today, unsigned a, unsigned b)
{
    unsigned y = today / 10000, md = today % 10000, f = cal_in_year(a, y), t = cal_in_year(b, y), in;
    if (!today) return 0;
    if (f <= t) in = md >= f && md <= t ? y : 0;
    else in = md >= f ? y : md <= t ? y - 1 : 0;
    return in ? in * 10000 + cal_in_year(a, in) : 0;
}

/* the machine's day; a year before 2024 is a clock nobody set */
CAL_FN void cal_clock(struct cal *c)
{
    time_t now = time(NULL); struct tm tm;
    memset(&tm, 0, sizeof tm);
    localtime_r(&now, &tm);
    c->year = tm.tm_year + 1900;
    c->today = c->year >= 2024 ? (unsigned)(c->year * 10000 + (tm.tm_mon + 1) * 100 + tm.tm_mday) : 0;
}

/* "2:20261201,3:20261224" -> skip[]; those of dates that are over are let go */
CAL_FN void cal_skips(const struct cal *c, const char *s, unsigned *skip)
{
    memset(skip, 0, (CAL_THEMES + 1) * sizeof *skip);
    while (s && *s) {
        int t, day; const char *q = cal_num(s, &t);
        if (q && *q == ':' && cal_num(q + 1, &day) && t >= 1 && t <= CAL_THEMES) {
            int live = !c->today;
            for (int i = 0; i < c->n; i++) if (c->d[i].t == t && cal_began(c->today, c->d[i].from, c->d[i].to) == (unsigned)day) live = 1;
            if (live) skip[t] = (unsigned)day;
        }
        if ((s = strchr(s, ','))) s++;
    }
}

/* the theme to wear today, 0 the operator's own */
CAL_FN int cal_worn(const struct cal *c)
{
    for (int i = 0; i < c->n; i++) {
        unsigned day = cal_began(c->today, c->d[i].from, c->d[i].to);
        if (day && c->skip[c->d[i].t] != day) return c->d[i].t;
    }
    return 0;
}

/* " = 2:20261201" as a settings line's value; "" with none */
CAL_FN const char *cal_text(const unsigned *skip, char *b, size_t n)
{
    size_t at = 0;
    *b = 0;
    for (int t = 1; t <= CAL_THEMES && at < n; t++)
        if (skip[t]) at += (size_t)snprintf(b + at, n - at, "%s%d:%u", at ? "," : "", t, skip[t]);
    return b;
}

CAL_FN void cal_over(const struct cal *c, unsigned *skip)        /* every run that holds today is picked over */
{
    for (int i = 0; i < c->n; i++) {
        unsigned day = cal_began(c->today, c->d[i].from, c->d[i].to);
        if (day) skip[c->d[i].t] = day;
    }
}

/* what the settings file says for the Theme row at <at>: the theme, and its skips in <skip> */
CAL_FN int cal_keep(const struct cal *c, int at, unsigned *skip)
{
    memcpy(skip, c->skip, sizeof c->skip);
    if (!c->on) return at;
    if (at == c->on) return c->kept;
    cal_over(c, skip);
    return at;
}

/* ... and for the Music Mode row at <mode> */
CAL_FN int cal_keep_music(const struct cal *c, int at, int mode, unsigned *skip)
{
    memcpy(skip, c->mskip, sizeof c->mskip);
    if (!c->on || !c->music || at != c->on) return mode;
    if (mode == c->music) return c->mkept;
    cal_over(c, skip);
    return mode;
}

/* as the page's program starts, its settings read (<at> and <mode> the saved ones): the theme to wear.  Its music mode,
 * <m> of <modes>, is put in *mode. */
CAL_FN int cal_start(struct cal *c, int at, int *mode, const int *music, int modes)
{
    c->kept = at; c->mkept = *mode;
    c->on = cal_worn(c);
    if (!c->on) return at;
    if (music[c->on] >= 1 && music[c->on] <= modes && !c->mskip[c->on]) *mode = c->music = c->mauto = music[c->on];
    return c->on;
}

/* the row moved to <at>: the music mode that goes with it */
CAL_FN int cal_music(struct cal *c, int at, int mode, const int *music, int modes)
{
    if (at >= 1 && at <= CAL_THEMES && music[at] >= 1 && music[at] <= modes) return c->mauto = music[at];
    return c->on && mode == c->mauto ? c->mkept : mode;           /* the dated theme's music goes with it */
}
#endif
