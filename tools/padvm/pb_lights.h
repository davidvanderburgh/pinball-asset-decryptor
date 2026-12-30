/* ---- light shows (PAD-2139) -------------------------------------------------
 * The Expression Lights tab's shows on a Pinball Brothers game's cabinet lights: $PADVM_DIR/lights.show (written by
 * pinball_decryptor/plugins/maker_lights.py; ../jjp_emu/lightshow.h reads it and holds the patterns, Stern's own
 * arithmetic) and padmodes.cfg's "lampid <n> <name>" lines (mkpbmodes.py: each show light's lamp number). A show
 * plays while the game plays its song: pinprog loads each song with Mix_LoadMUS (the file's stem is the song's
 * name, MW_ALL_BG_LOOP_MU for audio/.../MW_ALL_BG_LOOP_MU.ogg) and starts it with Mix_PlayMusic, both wrapped here.
 * Each tick of a show its lights take the show's colour (lamp_colors, lamp_set as a mode's lamps do); a light whose
 * lane has no steps, or whose steps ran out, gets the game's own mode and colour back, and every light does when
 * the song stops or the show is over. Included from pbmodes.h, pinprog (role 1) only. */
#include "../jjp_emu/lightshow.h"

#define PBL_ON 4                                  /* the lamp mode a mode's lamps use: lit, steady */
static ls_t *pbl;
static struct { int n; char name[LS_NAME]; } pbl_ids[LS_LIGHTS];
static int pbl_nids;
static int pbl_lamp[LS_LIGHTS];                   /* each light's lamp number, -1: not on this machine */
static unsigned char pbl_ours[LS_LIGHTS];
static uint32_t pbl_sm[LS_LIGHTS], pbl_sc[LS_LIGHTS];
static int pbl_cur = -1, pbl_said;
static long pbl_t0, pbl_last, pbl_quiet;
static volatile int pbl_new;                      /* the music wrap saw a song start (pbl_song) */
static char pbl_song[LS_NAME];
static const char *volatile pbl_file;             /* the added file it plays (its name in sounds/), NULL the game's own */
static int pbl_mode;                              /* and the music mode it was picked in */
static const char *pbl_with;                      /* the file the show on now started with */
static int pbl_heard;
#define PBL_MUS 512
static struct { void *m; char key[LS_NAME]; } pbl_mus[PBL_MUS];
static int pbl_nmus;
static int (*pbl_playing)(void);

static int pbl_wanted(const char *dir)
{
    char p[700];
    snprintf(p, sizeof p, "%s/lights.show", dir);
    return access(p, R_OK) == 0;
}

static void pbl_id(const char *v)                 /* "lampid <n> <name>" */
{
    char *e;
    long n = strtol(v, &e, 10);
    while (*e == ' ' || *e == '\t') e++;
    if (e == v || !*e || pbl_nids >= LS_LIGHTS) return;
    pbl_ids[pbl_nids].n = (int)n;
    snprintf(pbl_ids[pbl_nids].name, LS_NAME, "%s", e);
    pbl_nids++;
}

static void pbl_load(void)
{
    if (role != 1 || !pbl_wanted(PM.dir)) return;
    if (!PM.lamp_colors) { say("light shows: this game's lamps take no colour (the cfg has no place for it)"); return; }
    char p[700];
    snprintf(p, sizeof p, "%s/lights.show", PM.dir);
    ls_t *l = calloc(1, sizeof *l);
    if (!l) return;
    int n = ls_load(l, p);
    if (n <= 0) { free(l); if (!n) say("light shows: %s has no shows", p); return; }
    int got = 0;
    for (int k = 0; k < l->nl; k++) {
        pbl_lamp[k] = -1;
        for (int i = 0; i < pbl_nids; i++) if (!strcmp(pbl_ids[i].name, l->L[k].name)) { pbl_lamp[k] = pbl_ids[i].n; break; }
        if (pbl_lamp[k] >= 0) got++;
    }
    say("light shows: %d from %s, %d lights", n, p, l->nl);
    for (int i = 0; i < n; i++)
        say("light show %d \"%s\": song %s, %s, %d blade steps, %d speaker steps", i, l->S[i].name,
            l->S[i].song[0] ? l->S[i].song : "(none)", l->S[i].loop ? "loops" : "once", l->S[i].n[0], l->S[i].n[1]);
    for (int i = 0; i < l->nr; i++)
        if (l->R[i].px) say("light pattern %d \"%s\": %u frames of %u lights", i, l->R[i].file, l->R[i].frames, l->R[i].lights);
        else say("light pattern %d \"%s\": not loaded, its steps are dark", i, l->R[i].file);
    say("light shows: %d of %d lights on this machine", got, l->nl);
    *(void **)&pbl_playing = dlsym(RTLD_DEFAULT, "Mix_PlayingMusic");
    pbl = l;
}

/* the music wraps: which song each loaded music is, and which show its start asks for */
HOOK void *Mix_LoadMUS(const char *file)
{
    static void *(*real)(const char *);
    if (!real) *(void **)&real = dlsym(RTLD_NEXT, "Mix_LoadMUS");
    void *m = real ? real(file) : NULL;
    if (m && file && role == 1) {                                 /* from boot: the game loads its songs early */
        int i = 0;
        while (i < pbl_nmus && pbl_mus[i].m != m) i++;
        if (i == pbl_nmus && pbl_nmus < PBL_MUS) pbl_nmus++;
        if (i < PBL_MUS) { pbl_mus[i].m = m; ls_key(pbl_mus[i].key, file); }
        pbs_mus_loaded(m, file);                                  /* PAD-2134: which sounds.cfg key it is */
    }
    return m;
}

HOOK int Mix_PlayMusic(void *m, int loops)
{
    static int (*real)(void *, int);
    if (!real) *(void **)&real = dlsym(RTLD_NEXT, "Mix_PlayMusic");
    void *use = role == 1 ? pbs_mus_play(m) : m;                  /* PAD-2134: a music mode's song in its place */
    int rc = real ? real(use, loops) : -1;
    if (rc == 0 && role == 1) {
        const char *k = "";
        for (int i = 0; i < pbl_nmus; i++) if (pbl_mus[i].m == m) { k = pbl_mus[i].key; break; }
        snprintf(pbl_song, sizeof pbl_song, "%s", k);
        pbl_file = pbs_mus_file(&pbl_mode);                       /* PAD-2639: the file in its place */
        pbl_new = 1;
    }
    return rc;
}

static void pbl_give(int k)
{
    int l = pbl_lamp[k];
    if (!pbl_ours[k] || l < 0) return;
    ac_put(0, l, pbl_sc[k]);
    PM.lamp_set((unsigned)l, (unsigned)pbl_sm[k]);
    pbl_ours[k] = 0;
}

static void pbl_stop(const char *why)
{
    int n = 0;
    for (int k = 0; k < pbl->nl; k++) if (pbl_ours[k]) { pbl_give(k); n++; }
    say("light show \"%s\" over (%s) after %.1f s: %d lights back to the game", pbl->S[pbl_cur].name, why,
        (now_ms() - pbl_t0) / 1000.0, n);
    pbl_cur = -1;
}

static void pbl_tick(void)
{
    if (!pbl) return;
    long now = now_ms();
    if (pbl_new) {
        pbl_new = 0;
        const char *file = pbl_file;
        int w = ls_find(pbl, pbl_song, pbl_mode, file);
        if (pbl_heard < 12 && w < 0) { pbl_heard++; say("light shows: the game plays %s, a song no show has", pbl_song[0] ? pbl_song : "(a song not loaded by name)"); }
        if (pbl_cur >= 0 && (w != pbl_cur || file != pbl_with))
            pbl_stop(w != pbl_cur ? "another song began" : "its song plays as another file");
        if (w >= 0 && w != pbl_cur) {
            pbl_with = file;
            pbl_cur = w; pbl_t0 = now; pbl_said = 0; pbl_quiet = 0; pbl_last = 0;
            say("light show \"%s\" on: its song started (%s%s%s)", pbl->S[w].name, pbl_song, file ? " as " : "", file ? file : "");
        }
    }
    if (pbl_cur < 0) return;
    if (pbl_playing && !pbl_playing()) {                          /* halted, faded out or over */
        if (!pbl_quiet) pbl_quiet = now;
        else if (now - pbl_quiet > 500) { pbl_stop("its song ended"); return; }
    } else pbl_quiet = 0;
    unsigned long el = (unsigned long)(now - pbl_t0);
    if (ls_done(pbl, pbl_cur, el)) { pbl_stop("its steps ran out"); return; }
    if (now - pbl_last < 20) return;                               /* 50 a second, as the other makers' players */
    pbl_last = now;
    int lit = 0, k0 = -1;
    for (int k = 0; k < pbl->nl; k++) {
        int l = pbl_lamp[k];
        if (l < 0) continue;
        unsigned c = ls_colour(pbl, pbl_cur, k, el);
        if (c == LS_GAME) { pbl_give(k); continue; }
        if (!pbl_ours[k]) { pbl_sm[k] = PM.lamp_modes[l]; pbl_sc[k] = ac_orig(0, l); pbl_ours[k] = 1; }
        ac_set(0, l, c, 1);
        if (PM.lamp_modes[l] != PBL_ON) PM.lamp_set((unsigned)l, PBL_ON);
        if (c) lit++;
        if (k0 < 0) k0 = k;
    }
    if (pbl_said < 3 && el >= 1000ul * (pbl_said + 1)) {
        pbl_said++;
        say("light show \"%s\" %lu ms in: %d lights lit, %s #%06x", pbl->S[pbl_cur].name, el, lit,
            k0 >= 0 ? pbl->L[k0].name : "-", k0 >= 0 ? PM.lamp_colors[pbl_lamp[k0]] : 0u);
    }
}
