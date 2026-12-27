/* cap_words.h - PAD-2578: captions word by word, the part the C runtimes with a font of the game's own share (Jersey Jack,
 * Pinball Brothers, Alice's Adventures in Wonderland).  Stern's Spike 2 and 3 runtime has the same rules
 * (pad_mode_runtime.c cap_times, cap_step).
 *
 * captions.cfg's second field is "<ms>[,<when each word is said, ms>...]" (core/captions.py): one time for each of the
 * line's words, none before the one in front of it.  Anything else is no times: the line shows whole, its pages shared
 * out by their letters.  A line is broken over the screen whole, so no word moves as others come. */
#ifndef PAD_CAP_WORDS_H
#define PAD_CAP_WORDS_H
#define CW_MAX 200                          /* words of a line with times; a longer one shows whole */

static int cw_words(const char *s)
{
    int n = 1;
    if (!*s) return 0;
    for (; *s; s++) n += *s == ' ';
    return n;
}

/* the field's times into due; how many, 0 for none */
static int cw_times(const char *field, const char *words, unsigned *due)
{
    int n = 0;
    const char *p = field;
    while (*p >= '0' && *p <= '9') p++;
    if (p == field) return 0;
    while (*p == ',') {
        unsigned v = 0;                                    /* by hand: strtoul of a new glibc is not in the games' own */
        if (*++p < '0' || *p > '9' || n >= CW_MAX) return 0;
        for (; *p >= '0' && *p <= '9'; p++) {
            if (v > 0x7ffffff) return 0;
            v = v * 10 + (unsigned)(*p - '0');
        }
        if (n && v < due[n - 1]) return 0;
        due[n++] = v;
    }
    return !*p && n == cw_words(words) ? n : 0;
}

/* the first of the two lines that show `at` ms in, and in *said how many of their words are said by then: the lines turn
 * as the first word of the next two is said */
static int cw_page(char *const *line, int lines, const unsigned *due, int timed, double at, int *said)
{
    int first = 0, n = 0;
    while (n < timed && due[n] <= at) n++;
    while (first + 2 < lines) {
        int w = cw_words(line[first]) + cw_words(line[first + 1]);
        if (n <= w) break;
        n -= w;
        first += 2;
    }
    *said = n;
    return first;
}

/* the bytes of a line its first `words` words are */
static int cw_cut(const char *s, int words)
{
    const char *p = s;
    if (words <= 0) return 0;
    for (; *p; p++) if (*p == ' ' && !--words) break;
    return (int)(p - s);
}
#endif
