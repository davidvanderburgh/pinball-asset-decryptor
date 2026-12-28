/* pb_chat.h - PAD-2580: the vote in a streamer's Twitch chat on a Pinball Brothers game.  pbmodes.h includes it after
 * pb_names.h.
 *
 * jjp_emu/pad_chat.h (in the score feed) asks the app and says what to do; here is what these games can do, in the game
 * program, and the panel, which the screen program draws from what the game program puts in their shared memory. */

static int pbc_in;
static struct { int n, on; uint32_t mode[PB_LAMPS_MAX], leff[PB_LAMPS_MAX]; } pbc_dark;      /* n: "votelamps", the game's lamps */

static int pbc_live(void)
{
    return *PM.in_game && !*PM.in_tilt && !*PM.in_bonus && *PM.player_up >= 1 && *PM.player_up <= 4 && *PM.valid_playfield;
}

/* one of ours that may start in any game: not a game type's own */
static int pbc_offers(int i)
{
    for (int k = 0; k < GT.n; k++) if (GT.t[k].pm == i) return 0;
    return 1;
}

static int pbc_claimed(int g)                                     /* a mode of ours starts in its place */
{
    for (int x = 0; x < PM.ngm; x++) if (PM.gm[x].ops == PR.g[g].ops && PM.gm[x].claimed) return 1;
    return 0;
}

static void pbc_can(void)
{
    char act[40];
    chat_can("award points", "");
    if (PM.save_add) chat_can("award save", "");
    if (PM.ball_set && PM.live_balls) chat_can("award ball", "");
    if (pr_extra_balls) chat_can("award extra", "");
    chat_can("handicap points", "");
    if (pbc_dark.n && PM.lamp_modes && PM.lamp_set) chat_can("handicap lights", "");
    for (int i = 0; i < PM.n; i++) {
        if (!pbc_offers(i)) continue;
        snprintf(act, sizeof act, "mode %d", i);
        chat_can(act, PM.m[i].title);
    }
    for (int g = 0; g < PR.ng; g++) {                             /* the ones practice starts */
        if (!(PR.g[g].kind == 't' ? PM.tm_begin : PM.mb_start) || pbc_claimed(g)) continue;
        snprintf(act, sizeof act, "stock gmode %d", g);
        chat_can(act, PR.g[g].name);
    }
}

static int pbc_act(const char *act, const char **why)
{
    int up = *PM.player_up, n;
    *why = "the game was between balls";                          /* or tilted */
    if (!pbc_live()) return 0;
    if ((n = chat_arg(act, "mode ")) >= 0) {
        *why = "the machine did not know it";
        if (n >= PM.n || !pbc_offers(n)) return -1;
        *why = "another mode was still running";
        if (pm_any()) return 0;
        *why = pm_blocked(&PM.m[n], up);
        if (*why) return -1;
        *why = "it only starts inside another mode";
        if (!pm_eligible(n)) return -1;
        pm_start(n, "the chat's vote");
        *why = "the mode did not start";
        return PM.m[n].on ? 1 : -1;
    }
    if ((n = chat_arg(act, "stock gmode ")) >= 0) {
        *why = "the machine did not know it";
        void (*real)(void *) = n < PR.ng ? PR.g[n].kind == 't' ? PM.tm_begin : PM.mb_start : NULL;
        if (!real) return -1;
        *why = "another mode was still running";
        if (pm_any()) return 0;
        for (int g = 0; g < PR.ng; g++) if (pr_g_running(g)) return 0;
        real((void *)PR.g[n].ops);
        *why = "the game did not start it";
        return pr_g_running(n) ? 1 : -1;
    }
    if (!strcmp(act, "award points")) { pm_pay((long)chat_points(pm_player_score(up), 1)); return 1; }
    if (!strcmp(act, "handicap points")) {
        long was = pm_player_score(up), v = was - (long)chat_points(was, 0);
        *why = "there was no score to take from";
        if (v >= was) return -1;
        for (int i = PM.bps - 1; i >= 0; i--, v /= 100)
            PM.scores[(up - 1) * PM.bps + i] = (uint8_t)((v % 10) | ((v / 10 % 10) << 4));
        say("chat: player %d's score %ld -> %ld", up, was, pm_player_score(up));
        chat_took(up);
        return 1;
    }
    if (!strcmp(act, "award save") && PM.save_add) { PM.save_add(CT_LAST_MS / 1000); return 1; }
    if (!strcmp(act, "award ball") && PM.ball_set && PM.live_balls) {
        PM.ball_set((unsigned)*PM.live_balls + 1);
        if (PM.save_add) PM.save_add(10);                         /* saved for 10 s, as on Stern */
        return 1;
    }
    if (!strcmp(act, "award extra") && pr_extra_balls) { ++*pr_extra_balls; return 1; }
    *why = "the machine did not know it";
    return -1;
}

/* every lamp off; one the game lights meanwhile is kept as it wants it, for when the lights are its own again */
static void pbc_paint(int first)
{
    for (int l = 0; l < pbc_dark.n; l++) {
        if (first || PM.lamp_modes[l]) {
            pbc_dark.mode[l] = PM.lamp_modes[l];
            if (PM.lamp_modes[l]) PM.lamp_set((unsigned)l, 0);
        }
        if (PM.leff_modes && (first || PM.leff_modes[l])) { pbc_dark.leff[l] = PM.leff_modes[l]; PM.leff_modes[l] = 0; }
    }
}

static int pbc_lights(int out)
{
    if (out) {
        if (pm_any()) return 0;
        pbc_dark.on = 1;
        pbc_paint(1);
        return 1;
    }
    pbc_dark.on = 0;
    for (int l = 0; l < pbc_dark.n; l++) {
        if (!PM.lamp_modes[l] && pbc_dark.mode[l]) PM.lamp_set((unsigned)l, pbc_dark.mode[l]);
        if (PM.leff_modes && !PM.leff_modes[l]) PM.leff_modes[l] = pbc_dark.leff[l];
    }
    return 1;
}

/* after pb_feed_arm */
static void pbc_arm(void)
{
    if (role != 1 || !PM.sh) return;
    pbc_dark.n = pb_vote_lamps < 0 ? 0 : pb_vote_lamps > PB_LAMPS_MAX ? PB_LAMPS_MAX : pb_vote_lamps;
    chat_host.can = pbc_can; chat_host.act = pbc_act; chat_host.dark = pbc_lights;
    pbc_in = chat_on();
    if (pbc_in) say("chat: ready, once the app has votes on");
}

/* each pm_tick, after the feed's */
static void pbc_tick(int g, int up, int bu)
{
    _Static_assert(sizeof(struct chat_view) <= sizeof PM.sh->vote[0], "the panel's place in the shared memory");
    if (!pbc_in) return;
    int in = g && !PR.game && up >= 1 && up <= 4;
    chat_step(in, (unsigned)up, (unsigned)bu, in ? pm_player_score(up) : 0, pm_any() || playing || PL.open);
    if (pbc_dark.on) pbc_paint(0);
    static struct chat_view last;
    struct chat_view w;
    memset(&w, 0, sizeof w);
    chat_look(&w);
    if (!memcmp(&w, &last, sizeof w)) return;
    last = w;
    int at = !PM.sh->vote_at;                                     /* the one the screen program does not read */
    memcpy((void *)PM.sh->vote[at], &w, sizeof w);
    __sync_synchronize();
    PM.sh->vote_at = at;
    PM.sh->vote_up = w.up;
    PM.sh->seq++;
}

/* the screen program */
static int pbc_up(void) { return PM.sh->vote_up || cg.a > 0; }

static struct { SDL_Renderer *r; float sx, sy; } pbc_g;
static void pbc_box(float x, float y, float w, float h, unsigned rgb, float a)
{
    rect_t b = {(int)(x * pbc_g.sx), (int)(y * pbc_g.sy), (int)(w * pbc_g.sx), (int)(h * pbc_g.sy + 0.5f)};
    pt.SetDrawColor(pbc_g.r, (uint8_t)(rgb >> 16), (uint8_t)(rgb >> 8), (uint8_t)rgb, (uint8_t)(a * 255));
    pt.FillRect(pbc_g.r, &b);
}
static void pbc_text(const char *s, float x, float y, float size, float most, int align, unsigned rgb, float a)
{
    float left = align == CT_LEFT ? x : align == CT_CENTER ? x - most / 2 : x - most;
    rect_t b = {(int)(left * pbc_g.sx), (int)(y * pbc_g.sy), (int)(most * pbc_g.sx), (int)(size * 1.2f * pbc_g.sy)};
    pm_line_at(pbc_g.r, "", s, pm_col(rgb << 8 | (uint32_t)(a * 255), 0), &b, align - CT_CENTER);
}

static void pbc_draw(SDL_Renderer *r, int W, int H)
{
    static const struct chat_pen pen = { pbc_box, pbc_text };
    struct chat_view w;
    if (!pbc_up()) return;
    memcpy(&w, (const void *)PM.sh->vote[PM.sh->vote_at & 1], sizeof w);
    pbc_g.r = r; pbc_g.sx = (float)W / 1360.0f; pbc_g.sy = (float)H / 768.0f;
    pt.SetDrawBlend(r, SDL_BLENDMODE_BLEND);
    chat_panel(&w, &pen);
}
