/* pb_photos.h - PAD-2466: a photo beside a high score, on a Pinball Brothers game.  Included by pbmodes.h; jjp_emu's
 * pad_photos.h asks the app and says when (pb_feed.h includes it), here is how these games show one and whose high score
 * is new.
 *
 * Two programs, as for all we draw: pinprog (the rules) talks with the app and says how much of the picture is up; vidprog
 * (the screen) loads it and draws it full screen, black behind it.  The picture goes over as a file in memory, gone once
 * it is loaded.
 *
 * The high scores: high_score_data, the game's own list of five, 8 bytes a place: the score, 5 bytes BCD, then three
 * initials.  At the end of a game a player's place is put in with his number (0 to 3) and two spaces for initials; three
 * spaces while he picks his letters, and the letters when he is done.  The list is found by the code that puts those two
 * spaces in ("movb $' ',list+6(,%reg,8); movb $' ',list+7(,%reg,8)", once in every program not built to be moved) or by
 * its name in the program's symbols (Predator); neither, or two answers: the phone asks for the initials instead. */
#define PBP_ROWS 5
#define PBP_OVER_MS   8000L         /* the game-over screens after a game, and after the last initials */
#define PBP_ENTER_MS  120000L       /* initials nobody finishes: no longer waited for this long after the last switch */

static uintptr_t pbp_at;                                          /* high_score_data, 0 not found */
static struct {
    uint8_t before[PBP_ROWS * 8];                                 /* the list as the game began */
    int have, was_g, told[5];
    long over_ms, enter_ms, mark_ms, press_ms;
    unsigned press, serial, acked;
    char file[64];
} pbp;

static long long pbp_score(const uint8_t *row)                    /* -1: no BCD */
{
    long long v = 0;
    for (int i = 0; i < 5; i++) {
        if ((row[i] >> 4) > 9 || (row[i] & 15) > 9) return -1;
        v = v * 100 + (row[i] >> 4) * 10 + (row[i] & 15);
    }
    return v;
}

/* what stands in a place's initials: 0 the player's number, 1 spaces (he is at it, or left them so), 2 his initials */
static int pbp_state(const uint8_t *row)
{
    if (row[5] <= 4) return 0;
    if (row[5] == ' ' && row[6] == ' ' && row[7] == ' ') return 1;
    return 2;
}

/* The place in *now* the k-th player (from 0) with this score has just got: one more place has the score than before the
 * game.  -1: none. */
static int pbp_new(const uint8_t *before, const uint8_t *now, long long score, int k)
{
    int had = 0;
    if (score <= 0) return -1;
    for (int i = 0; i < PBP_ROWS; i++) had += pbp_score(before + i * 8) == score;
    for (int i = 0; i < PBP_ROWS; i++)                            /* a new one goes above an old one with the same score or below it: */
        if (pbp_score(now + i * 8) == score) {                    /* the one with other initials than before */
            int old = 0;
            for (int j = 0; j < PBP_ROWS && had; j++) old |= !memcmp(before + j * 8, now + i * 8, 8);
            if (!old && k-- == 0) return i;
        }
    return -1;
}

/* the list's address in the program file *b* (n bytes), as it is loaded; 0 not found */
static uintptr_t pbp_find_in(const uint8_t *b, uint32_t n, uintptr_t bias)
{
    const Elf64_Ehdr *eh = (const Elf64_Ehdr *)b;
    uint64_t code = 0, name = 0, at;
    int hits = 0, named = 0, ok = 0;
    if (n < sizeof *eh || eh->e_phoff + (uint64_t)eh->e_phnum * sizeof(Elf64_Phdr) > n) return 0;
    const Elf64_Phdr *seg = (const Elf64_Phdr *)(b + eh->e_phoff);
    for (int s = 0; s < eh->e_phnum; s++) {
        if (seg[s].p_type != PT_LOAD || !(seg[s].p_flags & PF_X) || seg[s].p_offset + seg[s].p_filesz > n) continue;
        for (uint64_t o = seg[s].p_offset; o + 16 <= seg[s].p_offset + seg[s].p_filesz; o++) {
            if (b[o] != 0xc6 || b[o + 1] != 0x04 || (b[o + 2] & 0xc7) != 0xc5 || b[o + 7] != ' ' || b[o + 8] != 0xc6
                || b[o + 9] != 0x04 || b[o + 10] != b[o + 2] || b[o + 15] != ' ') continue;
            uint32_t a1, a2;
            memcpy(&a1, b + o + 3, 4);
            memcpy(&a2, b + o + 11, 4);
            if (a2 != a1 + 1) continue;
            code = a1 - 6;
            hits++;
        }
    }
    if (eh->e_shoff && eh->e_shoff + (uint64_t)eh->e_shnum * sizeof(Elf64_Shdr) <= n) {
        const Elf64_Shdr *sh = (const Elf64_Shdr *)(b + eh->e_shoff);
        for (int i = 0; i < eh->e_shnum; i++) {
            if (sh[i].sh_type != SHT_SYMTAB || sh[i].sh_link >= eh->e_shnum || sh[i].sh_offset + sh[i].sh_size > n) continue;
            const Elf64_Sym *y = (const Elf64_Sym *)(b + sh[i].sh_offset);
            const Elf64_Shdr *st = &sh[sh[i].sh_link];
            if (st->sh_offset + st->sh_size > n) continue;
            for (size_t k = 0; k < sh[i].sh_size / sizeof *y; k++)
                if (y[k].st_size == PBP_ROWS * 8 + 2 && y[k].st_name + sizeof "high_score_data" <= st->sh_size
                    && !memcmp(b + st->sh_offset + y[k].st_name, "high_score_data", sizeof "high_score_data")) {
                    name = y[k].st_value;
                    named++;
                }
        }
    }
    if (hits > 1 || named > 1 || (hits && named && code != name)) return 0;
    at = hits ? code : name;
    for (int s = 0; at && s < eh->e_phnum; s++)
        if (seg[s].p_type == PT_LOAD && (seg[s].p_flags & PF_W) && at >= seg[s].p_vaddr
            && at + PBP_ROWS * 8 <= seg[s].p_vaddr + seg[s].p_memsz) ok = 1;
    return ok ? (uintptr_t)at + bias : 0;
}

static void pbp_find(const uint8_t *b, uint32_t n, uintptr_t bias) { pbp_at = pbp_find_in(b, n, bias); }

/* 1 when *dir* has a score feed to the app's own address: the screen program is needed though there are no modes */
static int pbp_wanted(const char *dir)
{
    char p[700], ln[600];
    int yes = 0;
    snprintf(p, sizeof p, "%s/" FEED_CFG, dir);
    FILE *f = fopen(p, "r");
    if (!f) return 0;
    while (fgets(ln, sizeof ln, f)) {
        size_t k = strcspn(ln, "\r\n");
        while (k && ln[k - 1] == ' ') k--;
        if (ln[0] != '#' && k > 7 && !memcmp(ln + k - 7, "/scores", 7)) yes = 1;
    }
    fclose(f);
    return yes;
}

static void pbp_arm(void)
{
    if (ph_arm(pbp_at != 0) && pbp_at) say("photos: the game's high score list is at %lx", (unsigned long)pbp_at);
}

/* The high scores after a game -> 1 while somebody enters his initials. */
static int pbp_scores(int g, long now)
{
    if (!pbp_at) return 0;
    const uint8_t *t = (const uint8_t *)pbp_at;
    if (g && !pbp.was_g) {
        memcpy(pbp.before, t, sizeof pbp.before);
        memset(pbp.told, 0, sizeof pbp.told);
        pbp.have = 1; pbp.mark_ms = 0;
        for (int i = 0; i < PBP_ROWS; i++) if (pbp_score(t + i * 8) < 0) pbp.have = 0;
    }
    if (g || !pbp.have || PR.game) return 0;                      /* a practice game keeps no scores */
    int entering = 0;
    for (int p = 1; p <= 4; p++) {
        int k = 0;
        for (int q = 1; q < p; q++) k += feed.scores[q] == feed.scores[p];
        int i = pbp.told[p] ? -1 : pbp_new(pbp.before, t, feed.scores[p], k);
        if (i < 0) continue;
        int st = pbp_state(t + i * 8);
        if (st == 2) {
            char who[4] = {(char)t[i * 8 + 5], (char)t[i * 8 + 6], (char)t[i * 8 + 7], 0};
            pbp.told[p] = 1;
            ph_high(p, who, feed.scores[p], feed.games);
            continue;
        }
        if (!st && i == PBP_ROWS - 1) {                           /* Predator's fifth place never gets its initials */
            if (!pbp.mark_ms) pbp.mark_ms = now;
            if (now - pbp.mark_ms > 3000 && now - pbp.over_ms > PBP_OVER_MS) continue;
        }
        entering = 1;
    }
    return entering && now - (pbp.press_ms > pbp.over_ms ? pbp.press_ms : pbp.over_ms) < PBP_ENTER_MS;
}

/* the picture just fetched, to vidprog */
static void pbp_give(void)
{
    static const char *const dirs[] = {"/dev/shm", "/run", "/tmp"};
    unsigned char *b;
    unsigned len, s;
    int png;
    if (PM.sh->ch_got == pbp.serial && pbp.serial && pbp.acked != pbp.serial) {
        pbp.acked = pbp.serial;
        unlink(pbp.file);
        ph_loaded(pbp.serial, PM.sh->ch_ok);
    }
    if (pbp.serial && ph_held() != pbp.serial) {                  /* let go of */
        if (pbp.acked != pbp.serial) unlink(pbp.file);
        PM.sh->ch_serial = 0;
        pbp.serial = 0;
    }
    if (!(s = ph_take(&b, &len, &png))) return;
    int ok = 0;
    for (size_t i = 0; i < sizeof dirs / sizeof *dirs && !ok; i++) {
        snprintf(pbp.file, sizeof pbp.file, "%s/pad_photo_%u.%s", dirs[i], s, png ? "png" : "jpg");
        unlink(pbp.file);
        FILE *f = fopen(pbp.file, "wb");
        if (!f) continue;
        fchmod(fileno(f), 0644);
        ok = fwrite(b, 1, len, f) == len;
        if (fclose(f)) ok = 0;
        if (!ok) unlink(pbp.file);
    }
    free(b);
    if (!ok) { ph_loaded(s, 0); return; }
    snprintf((char *)PM.sh->ch_file, sizeof PM.sh->ch_file, "%s", pbp.file);
    pbp.serial = s;
    __sync_synchronize();
    PM.sh->ch_serial = s;
    PM.sh->seq++;
}

/* each pm_tick, after the feed's (pinprog) */
static void pbp_tick(int g)
{
    if (!ph.on || !PM.sh) return;
    long now = now_ms();
    if (pbp.press != pbp_press) { pbp.press = pbp_press; pbp.press_ms = now; }
    if (!g && pbp.was_g) pbp.over_ms = now;
    int entering = pbp_scores(g, now);
    if (entering) pbp.enter_ms = now;
    pbp.was_g = g;
    if (PM.sh->ch_w) ph_size(PM.sh->ch_w, PM.sh->ch_h);
    /* in_test, the service menu's own flag, stands 6 bytes before in_game in every one of these programs with symbols */
    int attract = !g && !entering && !((const volatile uint8_t *)PM.in_game)[-6] && !PL.open && !PR.open && PB.menu_i < 0
                  && !gt_up() && (!pbp.over_ms || now - pbp.over_ms >= PBP_OVER_MS)
                  && (!pbp.enter_ms || now - pbp.enter_ms >= PBP_OVER_MS / 2);
    int busy = PM.sh->att_up || PM.sh->on || PM.sh->co_on || PM.sh->menu.on || PM.sh->vend_mode || PM.sh->gt_ask;
    float a = ph_tick(attract, busy, pbp.press);
    pbp_give();
    int a8 = a < 0 || !pbp.serial ? 0 : a >= 1 ? 255 : 1 + (int)(a * 254);
    if (a8 != PM.sh->ch_a) { PM.sh->ch_a = a8; PM.sh->seq++; }
}

/* ---- vidprog ---- */
static struct { SDL_Texture *t; int w, h, seen; uint32_t serial; } pbp_pic;

/* each frame: the picture pinprog has for us, loaded or let go of -> how much of it is up, 0 to 255 */
static int pbp_frame(SDL_Renderer *r)
{
    if (!pbp_on) return 0;
    int W = 0, H = 0;
    SDL_Texture *tg = sdl.GetRenderTarget(r);
    if (tg) sdl.QueryTexture(tg, NULL, NULL, &W, &H);
    else sdl.GetRendererOutputSize(r, &W, &H);
    if (W > 0 && H > 0 && (PM.sh->ch_w != W || PM.sh->ch_h != H)) { PM.sh->ch_h = H; PM.sh->ch_w = W; }
    uint32_t s = PM.sh->ch_serial;
    if (s != pbp_pic.serial) {
        static pm_surface_t *(*img_load)(const char *);
        if (pbp_pic.t) sdl.DestroyTexture(pbp_pic.t);
        pbp_pic.t = NULL;
        pbp_pic.serial = s;
        if (s) {
            double t0 = now_s();
            __sync_synchronize();
            if (!img_load) *(void **)&img_load = dlsym(RTLD_DEFAULT, "IMG_Load");
            if (!pt_ok) pt_ok = pm_text_bind();
            pm_surface_t *su = img_load && pt_ok > 0 ? img_load((const char *)PM.sh->ch_file) : NULL;
            if (su) { pbp_pic.t = pt.FromSurface(r, su); pbp_pic.w = su->w; pbp_pic.h = su->h; pt.FreeSurface(su); }
            if (pbp_pic.seen++ < 4 || !pbp_pic.t)
                say("photos: a picture %s (%dx%d, %d ms)", pbp_pic.t ? "is loaded" : "cannot be loaded", pbp_pic.w, pbp_pic.h,
                    (int)((now_s() - t0) * 1000));
            PM.sh->ch_ok = pbp_pic.t != NULL;
            __sync_synchronize();
            PM.sh->ch_got = s;
        }
    }
    return pbp_pic.t ? PM.sh->ch_a : 0;
}

/* over all the rest, full screen on black */
static void pbp_draw(SDL_Renderer *r, int W, int H, int a)
{
    static const int full[4] = {0, 0, 100, 100};
    static int (*alpha_mod)(SDL_Texture *, uint8_t), (*blend_mode)(SDL_Texture *, int);
    rect_t all = {0, 0, W, H}, d = pm_fit(full, W, H, pbp_pic.w, pbp_pic.h);
    if (!alpha_mod) *(void **)&alpha_mod = dlsym(RTLD_DEFAULT, "SDL_SetTextureAlphaMod");
    if (!blend_mode) *(void **)&blend_mode = dlsym(RTLD_DEFAULT, "SDL_SetTextureBlendMode");
    pt.SetDrawBlend(r, SDL_BLENDMODE_BLEND);
    pt.SetDrawColor(r, 0, 0, 0, (uint8_t)a);
    pt.FillRect(r, &all);
    if (blend_mode) blend_mode(pbp_pic.t, SDL_BLENDMODE_BLEND);
    if (alpha_mod) alpha_mod(pbp_pic.t, (uint8_t)a);
    sdl.RenderCopy(r, pbp_pic.t, NULL, &d);
}
