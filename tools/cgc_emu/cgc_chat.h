/* cgc_chat.h - PAD-2580: the vote in a streamer's Twitch chat, on a Chicago Gaming remake.  cgc_feed.c includes it after
 * cgc_names.h.
 *
 * jjp_emu/pad_chat.h (in the score feed) asks for the vote and says when what won is due; here is how these programs
 * show it, and who does it.  The panel goes on the frame as the players' names do (cgc_names.h).  What wins is done by
 * the custom modes' library, on the game's own thread, through the struct in padrules_votes.h: without that library on
 * the card there is nothing to vote for, and no vote opens. */
#include "../../pinball_decryptor/plugins/cgc/padrules_votes.h"

#define CV_WAIT_MS 250                    /* the game's thread sees to a wish in a few ms */

static struct pad_votes *cv_modes(void)
{
    static struct pad_votes *v;
    if (!v) *(void **)&v = dlsym(RTLD_DEFAULT, "pad_votes");
    return v && v->magic == PV_MAGIC ? v : NULL;
}

static void cv_can(void)
{
    struct pad_votes *v = cv_modes();
    char act[24];
    if (!v) { lg("chat: this card has no custom modes, so there is nothing to vote for"); return; }
    chat_can("award points", "");
    if (v->save) chat_can("award save", "");
    chat_can("handicap points", "");
    chat_can("handicap lights", "");
    for (int i = 0; i < v->n && i < PV_MODES; i++) {
        snprintf(act, sizeof act, "mode %d", i);
        chat_can(act, v->name[i]);
    }
}

static int cv_wish(int what, long long arg, const char **why)
{
    struct pad_votes *v = cv_modes();
    uint32_t id;
    *why = "the machine did not know it";
    if (!v) return -1;
    *why = "the game was busy";
    if (v->got != v->ask) return 0;                          /* the last one, given up on, is still there */
    v->what = what;
    v->arg = arg;
    __sync_synchronize();
    id = v->ask = v->ask + 1;
    for (int i = 0; i < CV_WAIT_MS && v->got != id; i++) usleep(1000);
    if (v->got != id) { v->what = PV_NONE; return 0; }       /* the game stands still: not done later, unseen */
    __sync_synchronize();
    if (v->rc <= 0) *why = v->why;
    return v->rc;
}

static int cv_act(const char *act, const char **why)
{
    int up = cf_player_up(), n = chat_arg(act, "mode ");
    long long score = cf_score(up);
    if (n >= 0) return cv_wish(PV_MODE, n, why);
    if (ct_eq(act, "award points")) return cv_wish(PV_PAY, chat_points(score, 1), why);
    if (ct_eq(act, "award save")) return cv_wish(PV_BALL_SAVE, CT_LAST_MS / 1000, why);
    if (ct_eq(act, "handicap points")) {
        int r = cv_wish(PV_UNPAY, chat_points(score, 0), why);
        if (r > 0) {
            struct seen g;
            for (int i = 0; i < 20 && !steady(&g); i++) usleep(1000);
            cur_set(&g);
            lg("chat: player %d's score %lld -> %lld", up, score, cf_score(up));
            chat_took(up);
        }
        return r;
    }
    *why = "the machine did not know it";
    return -1;
}

static int cv_dark(int out)
{
    struct pad_votes *v = cv_modes();
    if (!v) return -1;
    v->dark = out;
    return 1;
}

/* ---- the panel: under the display, the choices two by two, in the names' dots */
#define CV_565(rgb) CN_565((rgb) >> 16 & 255, (rgb) >> 8 & 255, (rgb) & 255)
#define CV_DARK   CV_565(0x0b0714)
#define CV_SLOT   CV_565(0x2a2140)
#define CV_BAR    CV_565(0x7a48d0)
#define CV_EDGE   CV_565(0x9a5cff)
#define CV_GOLD   CV_565(0xffd040)
#define CV_SOFT   CV_565(0xc9b8f0)
#define CV_WHITE  0xffff
#define CV_Y(y)   ((y) * CV_H / 264)     /* the heights below are those of the Chicago Gaming box */

static void cv_fill(int x, int y, int w, int h, uint16_t col)
{
    for (int j = y; j < y + h && j < CV_H; j++) for (int i = x; i < x + w && i < CV_W; i++) cv_box[j * CV_W + i] = col;
}

/* in letters of `cell` px a dot, or smaller until it is no wider than `most`; its middle at y */
static void cv_text(const char *s, int x, int y, int cell, int most, int align, uint16_t col)
{
    int n = (int)strlen(s) * 6 - 1;
    if (n < 1) return;
    while (cell > 1 && n * cell > most) cell--;
    cn_dots(cv_box, CV_W, CV_H, s, align == CT_LEFT ? x : align == CT_RIGHT ? x - n * cell : x - n * cell / 2,
            y - 7 * cell / 2, cell, col);
}

static void cv_draw(void)
{
    const struct ct_set *s = &cg.w.s;
    char t[64];
    cv_fill(0, 0, CV_W, CV_H, CV_DARK);
    if (ct_eq(s->state, "open")) {
        long gone = (now_ms() - cg.w.left_ms) / 1000;
        cv_fill(0, 0, CV_W, 5, CV_EDGE);
        cv_text("CHAT VOTE", 20, CV_Y(34), 5, 360, CT_LEFT, CV_WHITE);
        cv_text("TYPE THE NUMBER IN CHAT", CV_W / 2 + 60, CV_Y(34), 3, 560, CT_CENTER, CV_SOFT);
        snprintf(t, sizeof t, "%ld", (long)s->left > gone ? (long)s->left - gone : 0);
        cv_text(t, CV_W - 20, CV_Y(34), 5, 120, CT_RIGHT, CV_GOLD);
        for (unsigned k = 0; k < s->n && k < 4; k++) {
            int w = (CV_W - 48) / 2, h = s->n > 2 ? CV_Y(90) : CV_Y(120), x = 16 + (int)(k & 1) * (w + 16), y = CV_Y(64) + (int)(k >> 1) * (h + CV_Y(10));
            cv_fill(x, y, w, h, CV_SLOT);
            cv_fill(x, y, (int)((float)w * cg.bar[k]), h, CV_BAR);
            snprintf(t, sizeof t, "%u", k + 1);
            cv_text(t, x + 18, y + h / 2, 6, 60, CT_LEFT, CV_GOLD);
            cv_text(s->opt[k], x + 72, y + h / 2, 5, w - 72 - 90, CT_LEFT, CV_WHITE);
            snprintf(t, sizeof t, "%u", s->v[k]);
            cv_text(t, x + w - 18, y + h / 2, 6, 80, CT_RIGHT, CV_WHITE);
        }
        return;
    }
    int won = ct_eq(s->state, "won") && s->win && s->win <= 4, bad = won && cg.w.bad;
    cv_fill(0, 0, CV_W, 5, bad ? CV_565(0x808080) : won ? CV_GOLD : CV_EDGE);
    cv_text(won ? "CHAT CHOSE" : "CHAT VOTE", CV_W / 2, CV_Y(44), 5, CV_W - 40, CT_CENTER, CV_SOFT);
    if (won) {
        snprintf(t, sizeof t, s->votes == 1 ? "%u OF %u VOTE" : "%u OF %u VOTES", s->v[s->win - 1], s->votes);
        cv_text(s->opt[s->win - 1], CV_W / 2, CV_Y(130), 10, CV_W - 60, CT_CENTER, CV_WHITE);
        cv_text(bad ? "NOT THIS TIME" : t, CV_W / 2, CV_Y(218), 5, CV_W - 40, CT_CENTER, bad ? CN_ORANGE : CV_SOFT);
    } else cv_text("NOBODY VOTED", CV_W / 2, CV_Y(140), 9, CV_W - 60, CT_CENTER, CV_WHITE);
}

static int cv_frame(void)
{
    struct chat_view w;
    if (!chat_wanted()) return 0;
    chat_look(&w);
    if (!chat_moves(&w)) return 0;
    cv_draw();
    return (int)(cg.a * 256);
}

/* from the feed's watch, each steady look at the game */
static void cv_step(const struct seen *g, int live)
{
    struct pad_votes *v = cv_modes();
    int on = live && g->in_game && g->up >= 1 && g->up <= FEED_PLAYERS;
    chat_step(on, on ? (unsigned)g->up : 0, on ? (unsigned)g->ball : 0, on ? g->score[g->up] : 0, v && v->busy);
}

static void cv_on(void)
{
    chat_host.can = cv_can;
    chat_host.act = cv_act;
    chat_host.dark = cv_dark;
    (void)chat_panel;                     /* the others' panel: this one is drawn above */
    if (chat_on()) lg("chat: votes can be asked for");
}
