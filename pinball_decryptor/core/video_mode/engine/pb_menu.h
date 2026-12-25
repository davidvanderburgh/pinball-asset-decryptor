/* pb_menu.h - the boot menu of a multi-boot card, for the machines whose menu runs inside the game's own program
 * (Spike 1, Chicago Gaming: PAD-2514). C only: no allocation, no files, no time of its own.
 *
 * The caller hands over images.conf (the list every multi-boot of the app writes), the buttons as they close, and the
 * time; it gets the picture (128 x 32 dots, a byte a dot, shades 0-15) and, once, the version to start.
 *
 *     pb_t m;
 *     pb_load(&m, text, length);          the list; m.n < 2: nothing to choose, start the first
 *     pb_open(&m, last, now);             last = the version started last time ("" for none)
 *     pb_press(&m, PB_LEFT, now);
 *     int i = pb_step(&m, now);           -1 until one is chosen
 *     pb_draw(&m, shades, now);
 *
 * Include vm_dots.h, vm_total.h and vm_words.h first.
 */
#ifndef PB_MENU_H
#define PB_MENU_H

#define PB_MAX 7                     /* versions on one card */
#define PB_SLUG 44                   /* a version's folder name */
#define PB_TEXT 48                   /* a title or a line under it */
#define PB_SLIDE_MS 180              /* the next title slides in over this */
#define PB_PICK_MS 700               /* the chosen title flashes this long, then it starts */
#define PB_SECS 15                   /* the countdown, when the list gives none */

enum { PB_LEFT = 0, PB_RIGHT, PB_START };

typedef struct {
    int n, sel, def, secs;           /* secs 0: no countdown */
    char slug[PB_MAX][PB_SLUG], title[PB_MAX][PB_TEXT], sub[PB_MAX][PB_TEXT];
    char head[PB_TEXT];
    int64_t t_open, t_move, t_pick;  /* t_pick < 0: nothing chosen */
    int dir, from;                   /* the last move, for the slide */
    int wait;                        /* the buttons are not read yet: no arrows, no countdown (the caller's) */
} pb_t;

static int pb_eq(const char *a, const char *b)
{
    while (*a && *a == *b) a++, b++;
    return *a == *b;
}

/* s[a..b) without the blanks at its ends, cut to the room there is */
static void pb_put(char *out, int cap, const char *s, int a, int b)
{
    int n = 0;
    while (a < b && (s[a] == ' ' || s[a] == '\t')) a++;
    while (b > a && (s[b - 1] == ' ' || s[b - 1] == '\t' || s[b - 1] == '\r')) b--;
    while (a < b && n < cap - 1) out[n++] = s[a++];
    out[n] = 0;
}

static int pb_int(const char *s, int a, int b, int otherwise)
{
    int v = 0, any = 0;
    while (a < b && s[a] == ' ') a++;
    for (; a < b && s[a] >= '0' && s[a] <= '9'; a++, any = 1) if (v < 100000) v = v * 10 + s[a] - '0';
    return any ? v : otherwise;
}

/* a folder name the menu may start: letters, digits, . _ - and no leading dot */
static int pb_name_ok(const char *s)
{
    if (!*s || *s == '.') return 0;
    for (; *s; s++)
        if (!((*s >= 'a' && *s <= 'z') || (*s >= 'A' && *s <= 'Z') || (*s >= '0' && *s <= '9') ||
              *s == '.' || *s == '_' || *s == '-')) return 0;
    return 1;
}

/* images.conf: `image=<version>|<title>|<line under it>[|...]`, `default=N`, `timeout=S`, `heading=WORDS` */
static void pb_load(pb_t *m, const char *s, int len)
{
    static const char *const keys[] = {"image", "default", "timeout", "heading"};
    unsigned char *z = (unsigned char *)m;
    for (unsigned i = 0; i < sizeof *m; i++) z[i] = 0;
    m->secs = PB_SECS;
    m->t_pick = -1;
    pb_put(m->head, PB_TEXT, "PICK A GAME", 0, 11);
    for (int at = 0; at < len; ) {
        int end = at, eq;
        while (end < len && s[end] != '\n') end++;
        for (eq = at; eq < end && s[eq] != '='; eq++) ;
        if (eq < end && s[at] != '#') {
            char key[12];
            int k = 0;
            pb_put(key, sizeof key, s, at, eq);
            while (k < 4 && !pb_eq(key, keys[k])) k++;
            if (k == 0 && m->n < PB_MAX) {
                int f = eq + 1, col = 0, i = m->n;
                for (int p = f; p <= end; p++)
                    if (p == end || s[p] == '|') {
                        if (col == 0) pb_put(m->slug[i], PB_SLUG, s, f, p);
                        if (col == 1) pb_put(m->title[i], PB_TEXT, s, f, p);
                        if (col == 2) pb_put(m->sub[i], PB_TEXT, s, f, p);
                        col++;
                        f = p + 1;
                    }
                if (pb_name_ok(m->slug[i])) {
                    if (!m->title[i][0]) pb_put(m->title[i], PB_TEXT, m->slug[i], 0, PB_SLUG - 1);
                    m->n++;
                }
            } else if (k == 1) m->def = pb_int(s, eq + 1, end, 0);
            else if (k == 2) m->secs = pb_int(s, eq + 1, end, PB_SECS);
            else if (k == 3 && eq + 1 < end) pb_put(m->head, PB_TEXT, s, eq + 1, end);
        }
        at = end + 1;
    }
    if (m->def < 0 || m->def >= m->n) m->def = 0;
}

static int pb_find(const pb_t *m, const char *slug)
{
    for (int i = 0; i < m->n; i++) if (pb_eq(m->slug[i], slug)) return i;
    return -1;
}

static void pb_open(pb_t *m, const char *last, int64_t now)
{
    int i = pb_find(m, last);
    m->sel = m->from = i >= 0 ? i : m->def;
    m->t_open = now;
    m->t_move = now - PB_SLIDE_MS;
    m->t_pick = -1;
}

static void pb_press(pb_t *m, int button, int64_t now)
{
    if (m->t_pick >= 0 || !m->n) return;
    m->t_open = now;                             /* any press starts the countdown again */
    if (button == PB_START) { m->t_pick = now; return; }
    if (m->n < 2) return;
    m->from = m->sel;
    m->dir = button == PB_RIGHT ? 1 : -1;
    m->sel = (m->sel + m->dir + m->n) % m->n;
    m->t_move = now;
}

/* the version to start, once the chosen title has flashed; -1 before */
static int pb_step(pb_t *m, int64_t now)
{
    if (!m->n) return 0;
    if (m->t_pick < 0 && m->secs && now - m->t_open >= (int64_t)m->secs * 1000) m->t_pick = now;
    return m->t_pick >= 0 && now - m->t_pick >= PB_PICK_MS ? m->sel : -1;
}

/* one version's title and the line under it, `dx` dots to the side; a title too long for the glass runs along it */
static void pb_card(const pb_t *m, uint8_t *sh, int i, int dx, int64_t now, int shade)
{
    const int side = m->n > 1 ? 8 : 1, room = VMD_W - 2 * side;
    int k = r_width(m->title[i], 2) <= room ? 2 : 1, w = r_width(m->title[i], k), x = (VMD_W - w) / 2;
    if (w > room) {
        int over = w - room, t = (int)((now - m->t_move) / 40) % (2 * over + 60);   /* a rest, along, a rest, back */
        int at = t < 30 ? 0 : t < 30 + over ? t - 30 : t < 60 + over ? over : 2 * over + 60 - t;
        x = side - at;
    }
    r_words(sh, m->title[i], x + dx, k == 2 ? 10 : 13, k, shade);
    if (m->sub[i][0]) r_words(sh, m->sub[i], (VMD_W - r_width(m->sub[i], 1)) / 2 + dx, 25, 1, shade > 6 ? 6 : shade);
}

static void pb_draw(const pb_t *m, uint8_t *sh, int64_t now)
{
    char left[8];
    int n = 0, t = (int)(now - m->t_move);
    r_box(sh, 0, VMD_H, 0);
    if (m->t_pick >= 0) {                                           /* chosen: the title flashes, nothing else */
        pb_card(m, sh, m->sel, 0, m->t_move, (now - m->t_pick) / 100 % 2 ? 5 : 15);
        return;
    }
    if (t < PB_SLIDE_MS && m->from != m->sel) {
        int rest = PB_SLIDE_MS - t, off = VMD_W * rest / PB_SLIDE_MS * rest / PB_SLIDE_MS;   /* fast, then easing in */
        pb_card(m, sh, m->from, m->dir * (off - VMD_W), now, 15);
        pb_card(m, sh, m->sel, m->dir * off, now, 15);
    } else pb_card(m, sh, m->sel, 0, now, 15);
    if (m->n > 1 && !m->wait) {
        for (int y = 0; y < 9; y++) {                               /* the two arrows, over a clear edge */
            int d = y < 4 ? 4 - y : y - 4;
            for (int x = 0; x < 7; x++) {
                sh[(12 + y) * VMD_W + x] = x >= d && x < 5 ? 9 : 0;
                sh[(12 + y) * VMD_W + VMD_W - 1 - x] = x >= d && x < 5 ? 9 : 0;
            }
        }
    }
    r_words(sh, m->wait ? "ONE MOMENT" : m->head, 1, 0, 1, 9);
    if (m->secs && !m->wait) {
        int s = m->secs - (int)((now - m->t_open) / 1000);
        if (s < 0) s = 0;
        if (s >= 100) left[n++] = (char)('0' + s / 100 % 10);
        if (s >= 10) left[n++] = (char)('0' + s / 10 % 10);
        left[n++] = (char)('0' + s % 10);
        left[n] = 0;
        r_words(sh, left, VMD_W - 1 - r_width(left, 1), 0, 1, s <= 5 ? 15 : 9);
    }
}

#endif
