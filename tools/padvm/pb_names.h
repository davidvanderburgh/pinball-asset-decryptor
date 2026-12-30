/* pb_names.h - PAD-2467: the players' names in a Pinball Brothers game.  pbmodes.h includes it after pb_feed.h.
 *
 * jjp_emu/pad_names.h (in the score feed) says when a name is due; here is how these games show and speak it.  The game
 * program has the feed and the sound: a voice plays on the modes' own mixer channel, as loud as the game's speech.  The
 * screen program draws the box, from what the game program puts in their shared memory. */

/* 1 when *dir*'s score feed posts live: only then do names come (the screen program is one of ours for them too) */
static int pbn_wanted(const char *dir)
{
    char p[700], line[400];
    int live = 0;
    snprintf(p, sizeof p, "%s/" FEED_CFG, dir);
    FILE *f = fopen(p, "r");
    if (!f) return 0;
    while (!live && fgets(line, sizeof line, f)) live = !strncmp(line, "live", 4) && strchr("\r\n", line[4]) != NULL;
    fclose(f);
    return live;
}

static struct { unsigned rev; void *chunk; } pbn_v[4];
static pthread_mutex_t pbn_mu = PTHREAD_MUTEX_INITIALIZER;
static int (*pbn_playing)(int);

/* the feed's thread: a voice came */
static int pbn_voice(int player, unsigned rev, const unsigned char *wav, unsigned len)
{
    void *(*mem)(const void *, int), (*drop)(void *);
    unsigned at;
    void *chunk;
    if (!nm_wave(wav, len, &at) || !pm_mix()) return 0;
    *(void **)&mem = dlsym(RTLD_DEFAULT, "SDL_RWFromConstMem");
    *(void **)&drop = dlsym(RTLD_DEFAULT, "Mix_FreeChunk");
    void *rw = mem ? mem(wav, (int)len) : NULL;
    chunk = rw ? mx.LoadWAV_RW(rw, 1) : NULL;                     /* its own copy, at the mixer's rate */
    if (!chunk) { say("names: player %d's voice did not load (%s) - not spoken", player, mx.GetError()); return 0; }
    pthread_mutex_lock(&pbn_mu);
    void *old = pbn_v[player - 1].chunk;
    pbn_v[player - 1].chunk = chunk; pbn_v[player - 1].rev = rev;
    if (old && drop) drop(old);
    pthread_mutex_unlock(&pbn_mu);
    return 1;
}

/* before pb_feed_arm */
static void pbn_arm(const char *dir)
{
    if (!pbn_wanted(dir)) return;
    *(void **)&pbn_playing = dlsym(RTLD_DEFAULT, "Mix_Playing");
    names_voice_here = pbn_voice;
    names_on("plain", PM.sh != NULL, 1);                          /* ASCII: not every game's font has the accented letters */
    names_take_levels(PL.hc_on);                                  /* PAD-2690 */
}

/* each pm_tick, after the feed's */
static void pbn_tick(void)
{
    struct names_do d;
    if (!names.ask) return;
    int ch = PM.our_ch;
    names_step(AC.i < AC.n || (ch >= 0 && pbn_playing && pbn_playing(ch)), &d);
    if (d.speak && (ch = pm_channel()) >= 0) {
        pthread_mutex_lock(&pbn_mu);
        if (pbn_v[d.speak - 1].chunk && pbn_v[d.speak - 1].rev == d.rev) {
            mx.Volume(ch, mx.Volume(1, -1));
            if (mx.PlayChannelTimed(ch, pbn_v[d.speak - 1].chunk, 0, -1) < 0)
                say("names: the mixer refused player %d's voice (%s)", d.speak, mx.GetError());
        }
        pthread_mutex_unlock(&pbn_mu);
    }
    if (!PM.sh) return;
    int a = d.player ? (int)(d.a * 255) : 0;
    if (d.player && PM.sh->nm_player != d.player) snprintf(PM.sh->nm_name, sizeof PM.sh->nm_name, "%s", d.name);
    if (PM.sh->nm_player != d.player || PM.sh->nm_a != a) {
        PM.sh->nm_a = a; PM.sh->nm_player = d.player;
        PM.sh->seq++;
    }
}

/* the screen program: the box, at the top (under co-op's when that is up) */
static void pbn_draw(SDL_Renderer *r, int W, int H)
{
    int p = PM.sh->nm_player, a = PM.sh->nm_a;
    if (!p || a <= 0) return;
    int row = H / 14, bw = W / 2, bx = (W - bw) / 2, by = H / 30 + (PM.sh->co_on ? row * 7 / 2 : 0), bh = row * 5 / 2;
    char who[16], name[sizeof PM.sh->nm_name];
    rect_t box = {bx, by, bw, bh}, edge = {bx - 3, by - 3, bw + 6, bh + 6};
    rect_t l1 = {bx + bw / 20, by + row / 6, bw * 9 / 10, row * 2 / 3}, l2 = {bx + bw / 20, by + row * 9 / 10, bw * 9 / 10, row * 3 / 2};
    snprintf(who, sizeof who, "PLAYER %d", p);
    snprintf(name, sizeof name, "%s", PM.sh->nm_name);
    pt.SetDrawBlend(r, SDL_BLENDMODE_BLEND);
    pt.SetDrawColor(r, 255, 176, 0, (uint8_t)a);
    pt.FillRect(r, &edge);
    pt.SetDrawColor(r, 0, 0, 0, (uint8_t)a);
    pt.FillRect(r, &box);
    pm_line_at(r, "", who, pm_col(0xffb00000u | (uint32_t)a, 0), &l1, 0);
    pm_line_at(r, "", name, pm_col(0xffffff00u | (uint32_t)a, 0), &l2, 0);
}
