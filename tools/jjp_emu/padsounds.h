/* padsounds.h - PAD-2134: MUSIC MODES and the other sound options on Jersey Jack games.
 *
 * The Audio tab's picks (pinball_decryptor/plugins/mode_sounds.py) reach the machine as sounds.cfg and sounds/ in
 * the title's mode folder, one line each, TAB-separated (the grammar is in tools/jjp_emu/MODES.md):
 *
 *     modes <n> <name|name|..>     set <m> <key> <file>        turn <key> <file>..     random <key>
 *     mturn <m> <key> <file>..     mrandom <m> <key>           shot <switch> <file> [<mode>]
 *     attract <file>               agap <s>                    jpool songs <key>..     jsong songs <weight> <file>
 *
 * This is the part with no game in it: the cfg read once (ps_load), a game sound's path matched to its key
 * (ps_key_of_path: the path ENDS in "/" + the key, case ignored, as clips.cfg's are; nothing under system/, the
 * machine's own), and what one play of a key plays in a music mode (ps_pick).  jjpmodes.c does the swapping.
 *
 * What a play picks, in music mode m:
 *   - the mode's own turn (mturn m): the mode's sound (its set file, else the game's own), then each file, in turn
 *     or at random (mrandom; never the same twice in a row);
 *   - else, when the mode sets the key: its file (with the global turn, that file then the turn's);
 *   - else, a key marked as a song: a song from the jukebox - weight 3 Common, 2 Normal, 1 Rare, none of the last
 *     five again (fewer songs: none of the last n-1), the history cleared when a game starts (ps_game_start);
 *   - else the global turn (turn / random), starting with the game's own;
 *   - else the game's own.
 * A pick is a file index (ps_files[]) or -1, the game's own.
 *
 * The host defines PS_LOG(fmt, ...) before including it.  Every function is static.  ps_load() reads the file
 * once; nothing here opens a file after that, so the pick is safe inside Allegro's hooks.
 */
#ifndef PADSOUNDS_H
#define PADSOUNDS_H
#include <ctype.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>
#include <unistd.h>

#define PS_CFG "sounds.cfg"
#define PS_DIR "sounds"
#define PS_MODES 8                 /* stern/sound_modes.MAX_MODES: modes 1..8 */
#define PS_KEYS 512
#define PS_PICKS 16
#define PS_FILES 1024
#define PS_SONGS 64                /* mode_sounds.MUSIC_MAX */
#define PS_SHOTS 128
#define PS_ATTRACT 32
#define PS_GSMP 8                  /* the game's samples of one key at once (a sound loaded again on demand) */
#define PS_NAME 24
#define PS_HIST 5                  /* the jukebox: none of the last five again */
#define PS_STICKY_MS 1500          /* a stream opened twice for one play reads one file */
#define PS_TOGETHER_MS 25          /* voices of one key started together (one play on two channels) take one pick */

struct ps_file { char *name, *path; void *smp; int bad; };
struct ps_key {
    char *key;                     /* "music/foo.ogg", lower case, '/' */
    size_t nkey;
    int set[PS_MODES + 1];         /* [m]: the file mode m plays, -1 none */
    int turn[PS_PICKS], nturn, random;
    int mturn[PS_MODES + 1][PS_PICKS], nmturn[PS_MODES + 1];
    unsigned char mrandom[PS_MODES + 1];
    int song;                      /* in the jukebox's pool */
    int pos[PS_MODES + 1], last[PS_MODES + 1];
    void *gsmp[PS_GSMP];           /* the game's samples of it, as Allegro loaded them */
    void *gdat[PS_GSMP];           /* and each one's data: a voice's al_get_sample is its own copy, the data is shared */
    int ngsmp;
    int sticky; long long sticky_ms;
};
struct ps_shot { char sw[96]; int file; char mode[96]; int widx; void *se; };

static struct ps_file ps_files[PS_FILES];
static int ps_nfiles;
static struct ps_key ps_keys[PS_KEYS];
static int ps_nkeys;
static char ps_names[PS_MODES][PS_NAME];
static int ps_nmodes = 1;
static int ps_songs[PS_SONGS], ps_weights[PS_SONGS], ps_nsongs;
static int ps_hist[PS_HIST], ps_nhist;
static struct ps_shot ps_shots[PS_SHOTS];
static int ps_nshots;
static int ps_attract[PS_ATTRACT], ps_nattract, ps_agap, ps_attract_at;
static volatile int ps_on;          /* the cfg is read and asks something */
static pthread_mutex_t ps_mx = PTHREAD_MUTEX_INITIALIZER;
static unsigned long long ps_rng;

static long long ps_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}
static unsigned ps_rand(void)
{
    if (!ps_rng) ps_rng = ((unsigned long long)time(NULL) << 20) ^ (unsigned long long)getpid() ^ (unsigned long long)ps_ms();
    ps_rng ^= ps_rng << 13; ps_rng ^= ps_rng >> 7; ps_rng ^= ps_rng << 17;
    return (unsigned)(ps_rng >> 16);
}

/* "Music\\Foo.OGG" -> "music/foo.ogg", no leading '/' */
static void ps_norm(char *s)
{
    for (char *p = s; *p; p++) *p = *p == '\\' ? '/' : (char)tolower((unsigned char)*p);
    size_t i = 0;
    while (s[i] == '/') i++;
    if (i) memmove(s, s + i, strlen(s + i) + 1);
}

static int ps_key_index(const char *key, int add)
{
    char k[512];
    snprintf(k, sizeof k, "%s", key);
    ps_norm(k);
    if (!*k) return -1;
    if (!strncmp(k, "system/", 7) || strstr(k, "/system/")) {
        PS_LOG("sounds: %s is the machine's own sound (system/); it keeps playing as it is", key);
        return -1;
    }
    for (int i = 0; i < ps_nkeys; i++) if (!strcmp(ps_keys[i].key, k)) return i;
    if (!add) return -1;
    if (ps_nkeys >= PS_KEYS) { PS_LOG("sounds: more than %d game sounds; %s left as it is", PS_KEYS, key); return -1; }
    struct ps_key *e = &ps_keys[ps_nkeys];
    memset(e, 0, sizeof *e);
    e->key = strdup(k); e->nkey = strlen(k);
    for (int m = 0; m <= PS_MODES; m++) { e->set[m] = -1; e->last[m] = -2; }
    return ps_nkeys++;
}

/* sounds/<name> -> its index, or -1 when it is not there */
static int ps_file_index(const char *dir, const char *name)
{
    for (int i = 0; i < ps_nfiles; i++) if (!strcmp(ps_files[i].name, name)) return ps_files[i].bad ? -1 : i;
    if (ps_nfiles >= PS_FILES || strchr(name, '/') || !*name) return -1;
    struct ps_file *f = &ps_files[ps_nfiles];
    char p[1024];
    snprintf(p, sizeof p, "%s/%s/%s", dir, PS_DIR, name);
    f->name = strdup(name); f->path = strdup(p); f->smp = NULL;
    f->bad = access(p, R_OK) != 0;
    if (f->bad) PS_LOG("sounds: %s is missing; that line is left out", p);
    ps_nfiles++;
    return f->bad ? -1 : ps_nfiles - 1;
}

/* A whole number, and where it stops. Not strtol or atoi: glibc 2.38+ headers send those to
 * __isoc23_strtol, which the game image's glibc lacks. */
static long ps_int(const char *s, const char **end)
{
    long x = 0; int neg = 0, any = 0;
    if (*s == '-' || *s == '+') neg = *s++ == '-';
    for (; *s >= '0' && *s <= '9' && x < 100000000; s++, any = 1) x = x * 10 + (*s - '0');
    if (end) *end = any ? s : NULL;
    return neg ? -x : x;
}
#define ps_atoi(s) ((int)ps_int((s), NULL))

static int ps_mode_of(const char *s)
{
    const char *e;
    long m = ps_int(s, &e);
    return !e || *e || m < 1 || m > PS_MODES ? 0 : (int)m;
}

/* <dir>/sounds.cfg -> the lines it has used (0: none, or no file) */
static int ps_load(const char *dir)
{
    char p[1024];
    snprintf(p, sizeof p, "%s/%s", dir, PS_CFG);
    FILE *f = fopen(p, "r");
    if (!f) return 0;
    char line[8192];
    int used = 0, ln = 0;
    while (fgets(line, sizeof line, f)) {
        ln++;
        line[strcspn(line, "\r\n")] = 0;
        if (!*line || *line == '#') continue;
        char *w[PS_PICKS + 4]; int nw = 0;
        for (char *s = line; nw < (int)(sizeof w / sizeof *w); ) {
            w[nw++] = s;
            char *t = strchr(s, '\t');
            if (!t) break;
            *t = 0; s = t + 1;
        }
        int ok = 0;
        if (!strcmp(w[0], "modes") && nw >= 3) {
            int n = ps_atoi(w[1]);
            if (n > PS_MODES) n = PS_MODES;
            int k = 0;
            for (char *s = w[2]; s && k < n; k++) {
                char *bar = strchr(s, '|');
                if (bar) *bar = 0;
                snprintf(ps_names[k], PS_NAME, "%s", s);
                for (char *c = ps_names[k]; *c; c++) if (*c == ',') *c = ' ';   /* a row value is a comma list */
                s = bar ? bar + 1 : NULL;
            }
            for (; k < n; k++) snprintf(ps_names[k], PS_NAME, k ? "Mode %d" : "Original", k + 1);
            ps_nmodes = n < 1 ? 1 : n;
            ok = 1;
        } else if (!strcmp(w[0], "set") && nw >= 4) {
            int m = ps_mode_of(w[1]), k = m ? ps_key_index(w[2], 1) : -1, fi = k >= 0 ? ps_file_index(dir, w[3]) : -1;
            if (fi >= 0) { ps_keys[k].set[m] = fi; ok = 1; }
        } else if ((!strcmp(w[0], "turn") && nw >= 3) || (!strcmp(w[0], "mturn") && nw >= 4)) {
            int mt = w[0][0] == 'm', m = mt ? ps_mode_of(w[1]) : 0;
            int k = !mt || m ? ps_key_index(w[1 + mt], 1) : -1;
            if (k >= 0) {
                int *dst = mt ? ps_keys[k].mturn[m] : ps_keys[k].turn, n = 0;
                for (int i = 2 + mt; i < nw && n < PS_PICKS - 1; i++) {
                    int fi = ps_file_index(dir, w[i]);
                    if (fi >= 0) dst[n++] = fi;
                }
                if (mt) ps_keys[k].nmturn[m] = n; else ps_keys[k].nturn = n;
                ok = n > 0;
            }
        } else if (!strcmp(w[0], "random") && nw >= 2) {
            int k = ps_key_index(w[1], 1);
            if (k >= 0) ps_keys[k].random = ok = 1;
        } else if (!strcmp(w[0], "mrandom") && nw >= 3) {
            int m = ps_mode_of(w[1]), k = m ? ps_key_index(w[2], 1) : -1;
            if (k >= 0) ps_keys[k].mrandom[m] = 1, ok = 1;
        } else if (!strcmp(w[0], "shot") && nw >= 3) {
            int fi = ps_file_index(dir, w[2]);
            if (fi >= 0 && ps_nshots < PS_SHOTS) {
                struct ps_shot *s = &ps_shots[ps_nshots++];
                memset(s, 0, sizeof *s);
                snprintf(s->sw, sizeof s->sw, "%s", w[1]);
                snprintf(s->mode, sizeof s->mode, "%s", nw > 3 ? w[3] : "");
                s->file = fi; s->widx = -1;
                ok = 1;
            }
        } else if (!strcmp(w[0], "attract") && nw >= 2) {
            int fi = ps_file_index(dir, w[1]);
            if (fi >= 0 && ps_nattract < PS_ATTRACT) ps_attract[ps_nattract++] = fi, ok = 1;
        } else if (!strcmp(w[0], "agap") && nw >= 2) {
            ps_agap = ps_atoi(w[1]) < 0 ? 0 : ps_atoi(w[1]);
            ok = 1;
        } else if (!strcmp(w[0], "jpool") && nw >= 3) {
            for (int i = 2; i < nw; i++) {
                int k = ps_key_index(w[i], 1);
                if (k >= 0) ps_keys[k].song = ok = 1;
            }
        } else if (!strcmp(w[0], "jsong") && nw >= 4) {
            int fi = ps_file_index(dir, w[3]), wt = ps_atoi(w[2]);
            if (fi >= 0 && ps_nsongs < PS_SONGS) {
                ps_songs[ps_nsongs] = fi; ps_weights[ps_nsongs++] = wt < 1 ? 1 : wt > 3 ? 3 : wt;
                ok = 1;
            }
        }
        if (ok) used++;
        else PS_LOG("sounds: %s line %d (%s) not used", PS_CFG, ln, w[0]);
    }
    fclose(f);
    for (int m = 0; m < ps_nmodes; m++) if (!*ps_names[m]) snprintf(ps_names[m], PS_NAME, m ? "Mode %d" : "Original", m + 1);
    ps_on = used > 0;
    PS_LOG("sounds: %s read - %d music mode(s), %d game sound(s), %d file(s), %d shot(s), %d attract sound(s), %d song(s)",
           PS_CFG, ps_nmodes, ps_nkeys, ps_nfiles, ps_nshots, ps_nattract, ps_nsongs);
    return used;
}

/* the key the game's file at `path` is, or -1 */
static int ps_key_of_path(const char *path)
{
    if (!path || !ps_nkeys) return -1;
    char p[1024];
    snprintf(p, sizeof p, "%s", path);
    for (char *c = p; *c; c++) *c = *c == '\\' ? '/' : (char)tolower((unsigned char)*c);
    if (!strncmp(p, "system/", 7) || strstr(p, "/system/")) return -1;
    size_t n = strlen(p);
    for (int i = 0; i < ps_nkeys; i++) {
        const struct ps_key *e = &ps_keys[i];
        if (n == e->nkey ? !strcmp(p, e->key) : n > e->nkey && p[n - e->nkey - 1] == '/' && !strcmp(p + n - e->nkey, e->key))
            return i;
    }
    return -1;
}

/* the key's file name without its folders and extension ("music/Foo.ogg" -> "foo") */
static void ps_stem(int k, char *out, size_t cap)
{
    const char *b = strrchr(ps_keys[k].key, '/');
    snprintf(out, cap, "%s", b ? b + 1 : ps_keys[k].key);
    char *dot = strrchr(out, '.');
    if (dot) *dot = 0;
}

/* ps_mx held: a song, by weight, none of the last five (of the last n-1 when there are fewer) */
static int ps_song(void)
{
    if (!ps_nsongs) return -1;
    int h = ps_nhist < ps_nsongs - 1 ? ps_nhist : ps_nsongs - 1, tot = 0, ok[PS_SONGS];
    for (int i = 0; i < ps_nsongs; i++) {
        ok[i] = 1;
        for (int j = 0; j < h; j++) if (ps_hist[j] == i) ok[i] = 0;
        if (ok[i]) tot += ps_weights[i];
    }
    int r = tot ? (int)(ps_rand() % (unsigned)tot) : 0, pick = 0;
    for (int i = 0; i < ps_nsongs; i++) if (ok[i]) { if (r < ps_weights[i]) { pick = i; break; } r -= ps_weights[i]; }
    memmove(ps_hist + 1, ps_hist, (PS_HIST - 1) * sizeof *ps_hist);
    ps_hist[0] = pick;
    if (ps_nhist < PS_HIST) ps_nhist++;
    return ps_songs[pick];
}

/* ps_mx held: the next of `own` then list[0..n), in turn or at random (never the same twice in a row) */
static int ps_rotate(struct ps_key *e, int m, int own, const int *list, int n, int rnd)
{
    int total = n + 1, i;
    if (rnd) {
        i = (int)(ps_rand() % (unsigned)total);
        if (total > 1 && i == e->last[m]) i = (i + 1 + (int)(ps_rand() % (unsigned)(total - 1))) % total;
    } else {
        i = e->pos[m] % total;
        e->pos[m] = (i + 1) % total;
    }
    e->last[m] = i;
    return i ? list[i - 1] : own;
}

/* ps_mx held: one play of key k in music mode m: a file index, or -1 for the game's own */
static int ps_pick_l(int k, int m)
{
    if (m < 1 || m > ps_nmodes) m = 1;
    struct ps_key *e = &ps_keys[k];
    int own = e->set[m];
    if (e->nmturn[m]) return ps_rotate(e, m, own, e->mturn[m], e->nmturn[m], e->mrandom[m]);
    if (own >= 0 && !e->nturn) return own;
    if (e->song && ps_nsongs && own < 0) return ps_song();
    if (e->nturn) return ps_rotate(e, m, own, e->turn, e->nturn, e->random);
    return own;
}
/* one play of key k in music mode m: a file index, or -1 for the game's own */
static int ps_pick(int k, int m)
{
    if (k < 0 || k >= ps_nkeys) return -1;
    pthread_mutex_lock(&ps_mx);
    int got = ps_pick_l(k, m);
    pthread_mutex_unlock(&ps_mx);
    return got;
}

/* one play's pick: the same answer for the same key within `ms` of the last (one play may open a stream twice,
 * or start one sound on two channels at once) */
static int ps_pick_within(int k, int m, long long ms)
{
    if (k < 0 || k >= ps_nkeys) return -1;
    long long t = ps_ms();
    pthread_mutex_lock(&ps_mx);             /* one lock for the look and the pick: two threads starting it at once get one */
    struct ps_key *e = &ps_keys[k];
    if (!(e->sticky_ms && t - e->sticky_ms < ms)) { e->sticky = ps_pick_l(k, m); e->sticky_ms = t; }
    int got = e->sticky;
    pthread_mutex_unlock(&ps_mx);
    return got;
}
/* PAD-2639: which of our files each voice or stream plays, and in which music mode it was picked: what the light shows
 * go by (a voice not here, or with file -1, plays the game's own) */
#define PS_PLAYS 128
static struct { void *v; int file, m; } ps_plays[PS_PLAYS];
static int ps_nplays;
static void ps_played(void *v, int file, int m)
{
    pthread_mutex_lock(&ps_mx);
    int i = 0;
    while (i < ps_nplays && ps_plays[i].v != v) i++;
    if (i == ps_nplays && file >= 0) {
        if (ps_nplays == PS_PLAYS) { memmove(ps_plays, ps_plays + 1, (PS_PLAYS - 1) * sizeof *ps_plays); i = --ps_nplays; }
        ps_nplays++;
    }
    if (i < ps_nplays) {
        if (file < 0) ps_plays[i] = ps_plays[--ps_nplays];
        else { ps_plays[i].v = v; ps_plays[i].file = file; ps_plays[i].m = m; }
    }
    pthread_mutex_unlock(&ps_mx);
}
/* the file (its name in sounds/) voice or stream v plays, *m its music mode; NULL: the game's own */
static const char *ps_playing(void *v, int *m)
{
    const char *got = NULL;
    pthread_mutex_lock(&ps_mx);
    for (int i = 0; i < ps_nplays; i++) if (ps_plays[i].v == v) { got = ps_files[ps_plays[i].file].name; *m = ps_plays[i].m; }
    pthread_mutex_unlock(&ps_mx);
    return got;
}
/* a stream's pick: the same within PS_STICKY_MS */
static int ps_pick_sticky(int k, int m) { return ps_pick_within(k, m, PS_STICKY_MS); }

/* a new game: the jukebox's history starts again */
static void ps_game_start(void)
{
    pthread_mutex_lock(&ps_mx);
    ps_nhist = 0;
    pthread_mutex_unlock(&ps_mx);
}

/* the game loaded (or dropped) sample `smp` of key k; `dat` is its data (al_get_sample_data) */
static void ps_note_sample(int k, void *smp, void *dat)
{
    if (k < 0 || k >= ps_nkeys || !smp) return;
    if (!dat) dat = smp;
    pthread_mutex_lock(&ps_mx);
    struct ps_key *e = &ps_keys[k];
    int have = 0;
    for (int i = 0; i < e->ngsmp; i++) if (e->gsmp[i] == smp) { e->gdat[i] = dat; have = 1; }
    if (!have) {
        if (e->ngsmp == PS_GSMP) {
            memmove(e->gsmp, e->gsmp + 1, (PS_GSMP - 1) * sizeof *e->gsmp);
            memmove(e->gdat, e->gdat + 1, (PS_GSMP - 1) * sizeof *e->gdat);
            e->ngsmp--;
        }
        e->gsmp[e->ngsmp] = smp; e->gdat[e->ngsmp++] = dat;
    }
    pthread_mutex_unlock(&ps_mx);
}
static void ps_drop_sample(void *smp)
{
    if (!smp) return;
    pthread_mutex_lock(&ps_mx);
    for (int k = 0; k < ps_nkeys; k++) {
        struct ps_key *e = &ps_keys[k];
        for (int i = 0; i < e->ngsmp; i++)
            if (e->gsmp[i] == smp) {
                size_t n = (size_t)(e->ngsmp - i - 1);
                memmove(e->gsmp + i, e->gsmp + i + 1, n * sizeof *e->gsmp);
                memmove(e->gdat + i, e->gdat + i + 1, n * sizeof *e->gdat);
                e->ngsmp--; i--;
            }
    }
    pthread_mutex_unlock(&ps_mx);
}
/* the key whose game sample has data `dat` (or is `dat` itself), -1 none; *smp: that sample as the game loaded it */
static int ps_key_of_data(void *dat, void **smp)
{
    if (smp) *smp = NULL;
    if (!dat) return -1;
    int got = -1;
    pthread_mutex_lock(&ps_mx);
    for (int k = 0; k < ps_nkeys && got < 0; k++)
        for (int i = 0; i < ps_keys[k].ngsmp; i++)
            if (ps_keys[k].gdat[i] == dat || ps_keys[k].gsmp[i] == dat) { got = k; if (smp) *smp = ps_keys[k].gsmp[i]; break; }
    pthread_mutex_unlock(&ps_mx);
    return got;
}

/* the next attract flipper sound, or -1 while the gap since the last one runs (agap seconds) */
static long long ps_attract_last;
static int ps_attract_next(long long now)
{
    if (!ps_nattract) return -1;
    pthread_mutex_lock(&ps_mx);
    int got = -1;
    if (!ps_attract_last || now - ps_attract_last >= (long long)ps_agap * 1000) {
        got = ps_attract[ps_attract_at % ps_nattract];
        ps_attract_at = (ps_attract_at + 1) % ps_nattract;
        ps_attract_last = now;
    }
    pthread_mutex_unlock(&ps_mx);
    return got;
}

/* a LOUDNESS row's dB as a gain: 10^(dB/20), from a table (the runtime links no libm) */
static float ps_db_gain(int db)
{
    static const float g[25] = { 0.2512f, 0.2818f, 0.3162f, 0.3548f, 0.3981f, 0.4467f, 0.5012f, 0.5623f, 0.6310f,
                                 0.7079f, 0.7943f, 0.8913f, 1.0f, 1.1220f, 1.2589f, 1.4125f, 1.5849f, 1.7783f, 1.9953f,
                                 2.2387f, 2.5119f, 2.8184f, 3.1623f, 3.5481f, 3.9811f };
    return g[(db < -12 ? -12 : db > 12 ? 12 : db) + 12];
}
#endif
