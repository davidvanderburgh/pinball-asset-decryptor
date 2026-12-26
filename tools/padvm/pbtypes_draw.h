/* PAD-2367: the game type menu, the score tables and the initials (pbtypes.h) as the screen program draws them. */

static rect_t gt_in(const rect_t *b, double x, double y, double w, double h)   /* percent of b */
{
    rect_t r = {b->x + (int)(b->w * x / 100), b->y + (int)(b->h * y / 100), (int)(b->w * w / 100), (int)(b->h * h / 100)};
    return r;
}

static rect_t gt_box(const rect_t *b, const int *at, double x, double y, double w, double h)   /* at, or its own place */
{
    return at[2] > 0 && at[3] > 0 ? gt_in(b, at[0], at[1], at[2], at[3]) : gt_in(b, x, y, w, h);
}

static void gt_fill(SDL_Renderer *r, uint32_t rgba, const rect_t *b)
{
    if (!(rgba & 0xff)) return;
    pt.SetDrawBlend(r, SDL_BLENDMODE_BLEND);
    pt.SetDrawColor(r, (uint8_t)(rgba >> 24), (uint8_t)(rgba >> 16), (uint8_t)(rgba >> 8), (uint8_t)rgba);
    pt.FillRect(r, b);
}

static pm_color_t gt_col(uint32_t c)
{
    pm_color_t o = {(uint8_t)(c >> 24), (uint8_t)(c >> 16), (uint8_t)(c >> 8), (uint8_t)c};
    return o;
}

/* a picture of ours, fitted into its box */
static void gt_picture(SDL_Renderer *r, const char *f, const int *at, int W, int H)
{
    int w = 0, h = 0;
    SDL_Texture *t = *f ? pw_picture(r, f, &w, &h) : NULL;
    if (!t) return;
    rect_t d = pm_fit(at, W, H, w, h);
    sdl.RenderCopy(r, t, NULL, &d);
}

/* the flipper menu, when the modes have game types: every line, the pick on its bar */
static void gt_menu(SDL_Renderer *r, int W, int H)
{
    int n = PM.sh->menu.n > 12 ? 12 : PM.sh->menu.n, edge = H / 270 > 1 ? H / 270 : 2;
    double u = 100.0 / (n + 2.6);                                 /* a line's height, in percent of the panel */
    rect_t all = {0, 0, W, H}, box = {0, 0, W * 56 / 100, (int)(H / 16 * (n + 2.6))};
    char s[40];
    box.x = (W - box.w) / 2; box.y = (H - box.h) / 2;
    if (GT.at[2] > 0 && GT.at[3] > 0) box = gt_in(&all, GT.at[0], GT.at[1], GT.at[2], GT.at[3]);
    gt_picture(r, GT.pic, GT.pic_at, W, H);
    gt_fill(r, GT.rgb[0], &box);
    rect_t top = {box.x, box.y, box.w, edge}, end = {box.x, box.y + box.h - edge, box.w, edge};
    gt_fill(r, GT.rgb[1], &top);
    gt_fill(r, GT.rgb[1], &end);
    rect_t t = gt_box(&box, GT.title_at, 3, u * 0.2, 94, u);
    rect_t li = gt_box(&box, GT.lines_at, 3, u * 1.4, 94, u * n);
    rect_t hi = gt_box(&box, GT.hint_at, 3, u * (n + 1.6), 94, u * 0.7);
    snprintf(s, sizeof s, "%s", PM.sh->menu.title);
    pm_line_in(r, GT.font[0], s, gt_col(GT.rgb[2]), &t);
    for (int k = 0; k < n; k++) {
        rect_t row = {li.x, li.y + li.h * k / n, li.w, li.h * (k + 1) / n - li.h * k / n};
        rect_t in = gt_in(&row, 2, 8, 96, 84);
        if (k == PM.sh->menu.sel) gt_fill(r, GT.rgb[5], &row);
        snprintf(s, sizeof s, "%s", PM.sh->menu.item[k]);
        pm_line_in(r, GT.font[1], s, gt_col(GT.rgb[k == PM.sh->menu.sel ? 4 : 3]), &in);
    }
    if (GT.hint[0]) pm_line_in(r, GT.font[2], GT.hint, gt_col(GT.rgb[6]), &hi);
}

/* a score table: its heading in the top fifth of its box, a row a place under it */
static void gt_sheet(SDL_Renderer *r, int W, int H)
{
    int k = PM.sh->gt_table - 1, n = PM.sh->gt_nrow, lit = PM.sh->gt_lit;
    if (k < 0 || k >= GT_ALL || GT.t[k].places < 1) return;
    const struct gt_type *t = &GT.t[k];
    rect_t all = {0, 0, W, H}, box = gt_in(&all, t->at[0], t->at[1], t->at[2], t->at[3]), hd = gt_in(&box, 4, 3, 92, 14);
    gt_picture(r, t->pic, t->pic_at, W, H);
    gt_fill(r, t->rgb[0], &box);
    pm_line_in(r, t->font[0], t->title, gt_col(t->rgb[1]), &hd);
    double each = 76.0 / t->places, px = box.h * each / 100 * 0.68;
    if (px > box.h * 0.12) px = box.h * 0.12;
    if (px > box.w * 0.055) px = box.w * 0.055;
    for (int i = 0; i < n && i < t->places; i++) {
        uint32_t c = i != lit ? t->rgb[2] : (t->rgb[2] >> 8) == 0xffffffu ? 0xffdc00ffu : 0xffffffffu;
        char s[3][32];
        static const int col[3][3] = {{5, 12, -1}, {18, 22, -1}, {41, 54, 1}};                 /* x, width, side */
        snprintf(s[0], sizeof s[0], "%d.", i + 1);
        snprintf(s[1], sizeof s[1], "%.3s", PM.sh->gt_row[i].who);
        pm_commas(s[2], sizeof s[2], (long)PM.sh->gt_row[i].v);
        for (int j = 0; j < 3; j++) {
            rect_t b = gt_in(&box, col[j][0], 20 + each * i, col[j][1], each);
            int h = (int)(px * 6 / 5);
            b.y += (b.h - h) / 2; b.h = h;
            pm_line_at(r, t->font[1], s[j], gt_col(c), &b, col[j][2]);
        }
    }
}

/* a player's initials, in the mode's own colours and fonts */
static void gt_initials(SDL_Renderer *r, int W, int H)
{
    int k = PM.sh->gt_ask - 1;
    if (k < 0 || k >= GT_ALL) return;
    const pm_mode_t *m = &PM.m[GT.t[k].pm];
    rect_t box = {W * 20 / 100, H * 35 / 100, W * 60 / 100, H * 30 / 100};
    rect_t a = gt_in(&box, 2, 6, 96, 25), b = gt_in(&box, 2, 33, 96, 40), c = gt_in(&box, 2, 78, 96, 16);
    char s[48];
    gt_fill(r, m->col[3] ? m->col[3] : 0x000000c0u, &box);
    snprintf(s, sizeof s, "%s", PM.sh->gt_whose);
    pm_line_in(r, m->font[0], s, pm_col(m->col[0], 0xffd040ffu), &a);
    snprintf(s, sizeof s, "%s", PM.sh->gt_who);
    pm_line_in(r, m->font[1], s, pm_col(m->col[1], 0xffffffffu), &b);
    pm_line_in(r, m->font[2], "FLIPPERS: CHOOSE   BOTH: TAKE IT", pm_col(m->col[2], 0x80e0ffffu), &c);
}
