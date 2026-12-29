#ifndef LAMP_MAP_H
#define LAMP_MAP_H
/* ---- lamp colours (PAD-2635): the project's own map, title.cfg's lamp_colours = red ff8800, blue 00ff40 ----
 * The maths is core/lamp_colours.py's remap_to and pad_mode_runtime.c's own_remap, bit for bit
 * (tests/test_pad2635_lamp_colours_parity.py). */
static const char *const lc_name[9] = { "red", "orange", "yellow", "green", "cyan", "blue", "purple", "magenta", "white" };
static const unsigned lc_game[9] = { 0xff0000u, 0xff6000u, 0xffd000u, 0x00ff00u, 0x00ffffu, 0x0000ffu, 0x8000ffu,
                                     0xff00ffu, 0xffffffu };
static const int lc_hue[9] = { 0, 225, 489, 1200, 1800, 2400, 2701, 3000, 3600 };
static unsigned lc_to[9] = { 0xff0000u, 0xff6000u, 0xffd000u, 0x00ff00u, 0x00ffffu, 0x0000ffu, 0x8000ffu,
                             0xff00ffu, 0xffffffu };
static int lc_on;                              /* the map is ticked and changes a colour */

/* mkjjpmodes.py parse_lamp_colours: 1 read, 0 not a map (none then); "off, red ff8800" is a map that is off */
static int lc_parse(const char *v)
{
    int k, n, i, on = 1, first = 1, some = 0;
    lc_on = 0;
    for (k = 0; k < 9; k++) lc_to[k] = lc_game[k];
    for (;;) {
        char w[12];
        unsigned c = 0;
        while (*v == ' ' || *v == '\t' || *v == '\r' || *v == '\n') v++;
        for (n = 0; (*v | 32) >= 'a' && (*v | 32) <= 'z'; v++) if (n < 11) w[n++] = (char)(*v | 32);
        w[n] = 0;
        while (*v == ' ' || *v == '\t' || *v == '\r' || *v == '\n') v++;
        if (first && (!*v || *v == ',') && (!n || (w[0] == 'o' && w[1] == 'n' && n == 2) || (w[0] == 'y' && w[1] == 'e' && w[2] == 's' && n == 3)
            || (w[0] == 'o' && w[1] == 'f' && w[2] == 'f' && n == 3) || (w[0] == 'n' && w[1] == 'o' && n == 2)))
            on = n && w[1] != 'f' && w[0] != 'n';
        else {
            for (k = 0; k < 9; k++) {
                for (i = 0; w[i] && w[i] == lc_name[k][i]; i++) ;
                if (n && !w[i] && !lc_name[k][i]) break;
            }
            for (i = 0; i < 6; i++, v++) {
                int d = *v >= '0' && *v <= '9' ? *v - '0' : (*v | 32) >= 'a' && (*v | 32) <= 'f' ? (*v | 32) - 'a' + 10 : -1;
                if (d < 0) break;
                c = c << 4 | (unsigned)d;
            }
            while (*v == ' ' || *v == '\t' || *v == '\r' || *v == '\n') v++;
            if (k > 8 || i < 6 || (*v && *v != ',')) {
                for (k = 0; k < 9; k++) lc_to[k] = lc_game[k];
                return 0;
            }
            lc_to[k] = c;
        }
        first = 0;
        if (!*v) break;
        v++;
    }
    for (k = 0; k < 9; k++) some |= lc_to[k] != lc_game[k];
    lc_on = on && some;
    return 1;
}

static int lc_delta(int k, int sh) { return (int)(lc_to[k] >> sh & 255u) - (int)(lc_game[k] >> sh & 255u); }

static unsigned lc_remap(unsigned rgb)
{
    int r = (int)(rgb >> 16 & 255u), g = (int)(rgb >> 8 & 255u), b = (int)(rgb & 255u), mx, mn, d, h = 0, i = 0, j, sh;
    unsigned out = 0;
    mx = r > g ? (r > b ? r : b) : (g > b ? g : b);
    mn = r < g ? (r < b ? r : b) : (g < b ? g : b);
    d = mx - mn;
    if (d) {
        if (mx == r) h = 600 * (g - b) / d;
        else if (mx == g) h = 600 * (b - r) / d + 1200;
        else h = 600 * (r - g) / d + 2400;
        h = (h % 3600 + 3600) % 3600;
    }
    while (i < 7 && h >= lc_hue[i + 1]) i++;
    j = (i + 1) % 8;
    for (sh = 16; sh >= 0; sh -= 8) {
        int a = lc_delta(i, sh), v = (int)(rgb >> sh & 255u);
        int dh = a + (lc_delta(j, sh) - a) * (h - lc_hue[i]) / (lc_hue[i + 1] - lc_hue[i]);
        v += (d * dh + mn * lc_delta(8, sh)) / 255;
        out |= (unsigned)(v < 0 ? 0 : v > 255 ? 255 : v) << sh;
    }
    return out;
}
/* ---- end of lamp colours ---- */
#endif
