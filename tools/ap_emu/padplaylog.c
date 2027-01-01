/* padplaylog.c - what a game program plays, for the app's Sound and video log (PAD-2754).
 *
 * LD_PRELOADed into the rig's copy of a game, only when PAD_PLAYLOG_FILE is set. Each sound, song and clip the program
 * starts is one JSON line there; what a line holds: pinball_decryptor/core/play_log.py. Used by
 *
 *   American Pinball    apiav, the player of the newer titles (it mixes by itself: PAD_PLAYLOG_OPENS below)
 *   Pinball Brothers    pinprog (SDL2_mixer) and vidprog (GStreamer)
 *   Dutch Pinball       Alice's program (SDL2_mixer)
 *
 *   SDL2_mixer   a sound is loaded from a path once and played by its address later, so the path is kept at the load
 *                and written at the play. Nothing is written for a play the mixer refused.
 *   GStreamer    a filesrc's location is kept with the pipeline it goes into, and written when that starts playing
 *   PAD_PLAYLOG_OPENS=1   the program opens a sound's file each time it plays it: the opening is the play
 *
 * Nothing here may stop a game: every real function is called first, with what it was given, and its answer returned.
 * No header of SDL or GStreamer is needed; their types are only addresses here.
 *
 *   gcc -shared -fPIC -O2 -s -o padplaylog.so padplaylog.c -ldl      (build_prebuilt.sh)
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>
#include <unistd.h>

#define CAP (8L << 20)
#define REAL(ret, name, ...)                                                                                            \
    static ret (*real)(__VA_ARGS__);                                                                                    \
    if (!real) real = (ret(*)(__VA_ARGS__))dlsym(RTLD_NEXT, #name);

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static int out_fd = -1, opens = 0;
static long written = 0;

__attribute__((constructor)) static void begin(void) {
    const char *p = getenv("PAD_PLAYLOG_FILE"), *o = getenv("PAD_PLAYLOG_OPENS");
    if (p && *p) out_fd = open(p, O_WRONLY | O_APPEND | O_CLOEXEC);
    opens = o && *o == '1';
}

static void note(const char *kind, const char *path, int loop, int ch) {
    char b[1400], cwd[400];
    struct timespec t;
    int n, i;
    if (out_fd < 0 || written > CAP) return;
    clock_gettime(CLOCK_REALTIME, &t);
    n = snprintf(b, sizeof b, "{\"s\": %ld.%03ld, \"k\": \"%s\"", (long)t.tv_sec, t.tv_nsec / 1000000, kind);
    if (ch >= 0) n += snprintf(b + n, sizeof b - n, ", \"ch\": %d", ch);
    if (loop) n += snprintf(b + n, sizeof b - n, ", \"loop\": 1");
    if (path) {
        n += snprintf(b + n, sizeof b - n, ", \"f\": \"");
        for (i = 0; i < 2; i++) {
            const char *s = i ? path : path[0] == '/' || !getcwd(cwd, sizeof cwd) ? "" : strcat(cwd, "/");
            for (; *s && n < (int)sizeof b - 12; s++) {
                unsigned char c = (unsigned char)*s;
                if (c < 32) continue;
                if (c == '"' || c == '\\') b[n++] = '\\';
                b[n++] = (char)c;
            }
        }
        b[n++] = '"';
    }
    b[n++] = '}';
    b[n++] = '\n';
    written += n;
    if (write(out_fd, b, (size_t)n) < 0) written = CAP + 1;
}

/* ------------------------------------------------------------------ an address -> the path it was made from */
#define SLOTS 16384                     /* a game loads a few thousand sounds; a full table drops the newest */
static struct { const void *at; char *path; } tab[SLOTS];

static void keep(const void *at, const char *path) {
    size_t i, h = ((size_t)at >> 4) * 2654435761u % SLOTS;
    if (!at || !path || out_fd < 0) return;
    pthread_mutex_lock(&lock);
    for (i = 0; i < SLOTS; i++, h = (h + 1) % SLOTS)
        if (!tab[h].at || tab[h].at == at) {
            if (!tab[h].path || strcmp(tab[h].path, path)) { free(tab[h].path); tab[h].path = strdup(path); }
            tab[h].at = at;
            break;
        }
    pthread_mutex_unlock(&lock);
}

static const char *kept(const void *at, char *buf, size_t n) {
    size_t i, h = ((size_t)at >> 4) * 2654435761u % SLOTS;
    const char *r = NULL;
    pthread_mutex_lock(&lock);
    for (i = 0; i < SLOTS && tab[h].at; i++, h = (h + 1) % SLOTS)
        if (tab[h].at == at) { snprintf(buf, n, "%s", tab[h].path ? tab[h].path : ""); r = buf; break; }
    pthread_mutex_unlock(&lock);
    return r;
}

/* ------------------------------------------------------------------ SDL2_mixer */
void *SDL_RWFromFile(const char *file, const char *mode) {
    REAL(void *, SDL_RWFromFile, const char *, const char *)
    void *r = real ? real(file, mode) : NULL;
    keep(r, file);
    return r;
}

static void loaded(const void *rw, const void *what) {
    char p[1024];
    if (what && kept(rw, p, sizeof p)) keep(what, p);
}

void *Mix_LoadWAV_RW(void *rw, int freesrc) {
    REAL(void *, Mix_LoadWAV_RW, void *, int)
    char p[1024];
    const char *from = kept(rw, p, sizeof p);                   /* before: the real one frees rw */
    void *r = real ? real(rw, freesrc) : NULL;
    if (r && from) keep(r, from);
    return r;
}

void *Mix_LoadMUS(const char *file) {
    REAL(void *, Mix_LoadMUS, const char *)
    void *r = real ? real(file) : NULL;
    keep(r, file);
    return r;
}

void *Mix_LoadMUS_RW(void *rw, int freesrc) {
    REAL(void *, Mix_LoadMUS_RW, void *, int)
    void *r = real ? real(rw, freesrc) : NULL;
    loaded(rw, r);
    return r;
}

static __thread int deep;               /* one of these may call another: one play */

static void played(const char *kind, const void *what, int loop, int ok, int ch) {
    char p[1024];
    if (!deep && ok) note(kind, kept(what, p, sizeof p), loop, ch);
}

int Mix_PlayChannelTimed(int ch, void *chunk, int loops, int ticks) {
    REAL(int, Mix_PlayChannelTimed, int, void *, int, int)
    int r;
    deep++; r = real ? real(ch, chunk, loops, ticks) : -1; deep--;
    played("sound", chunk, loops != 0, r >= 0, r);
    return r;
}

int Mix_PlayChannel(int ch, void *chunk, int loops) {           /* SDL2_mixer 2.6 and later; a macro before it */
    REAL(int, Mix_PlayChannel, int, void *, int)
    int r;
    if (!real) return Mix_PlayChannelTimed(ch, chunk, loops, -1);
    deep++; r = real(ch, chunk, loops); deep--;
    played("sound", chunk, loops != 0, r >= 0, r);
    return r;
}

int Mix_FadeInChannelTimed(int ch, void *chunk, int loops, int ms, int ticks) {
    REAL(int, Mix_FadeInChannelTimed, int, void *, int, int, int)
    int r;
    deep++; r = real ? real(ch, chunk, loops, ms, ticks) : -1; deep--;
    played("sound", chunk, loops != 0, r >= 0, r);
    return r;
}

int Mix_PlayMusic(void *music, int loops) {
    REAL(int, Mix_PlayMusic, void *, int)
    int r;
    deep++; r = real ? real(music, loops) : -1; deep--;
    played("music", music, loops != 0 && loops != 1, r >= 0, -1);
    return r;
}

int Mix_FadeInMusicPos(void *music, int loops, int ms, double pos) {
    REAL(int, Mix_FadeInMusicPos, void *, int, int, double)
    int r;
    deep++; r = real ? real(music, loops, ms, pos) : -1; deep--;
    played("music", music, loops != 0 && loops != 1, r >= 0, -1);
    return r;
}

int Mix_FadeInMusic(void *music, int loops, int ms) {
    REAL(int, Mix_FadeInMusic, void *, int, int)
    int r;
    deep++; r = real ? real(music, loops, ms) : -1; deep--;
    played("music", music, loops != 0 && loops != 1, r >= 0, -1);
    return r;
}

/* ------------------------------------------------------------------ files opened to be played */
static int ends(const char *s, const char *with) {
    size_t a = strlen(s), b = strlen(with);
    return a >= b && !strcasecmp(s + a - b, with);
}

/* One start of a file can be two openings (an .ogg is looked at, then played) or two state changes (a pipeline and the
 * element in it): told once. */
static int again(const char *path) {
    static struct { unsigned h; double at; } last[32];
    static int next;
    struct timespec t;
    unsigned h = 5381;
    int i, r = 0;
    double now;
    clock_gettime(CLOCK_MONOTONIC, &t);
    now = (double)t.tv_sec + t.tv_nsec / 1e9;
    for (; *path; path++) h = h * 33 + (unsigned char)*path;
    pthread_mutex_lock(&lock);
    for (i = 0; i < 32; i++) if (last[i].h == h && now - last[i].at < 0.08) r = 1;
    if (!r) { last[next].h = h; last[next].at = now; next = (next + 1) % 32; }
    pthread_mutex_unlock(&lock);
    return r;
}

static void opened(const char *path, const char *mode) {
    int song;
    if (!opens || !path || !mode || mode[0] != 'r' || !(ends(path, ".wav") || ends(path, ".ogg") || ends(path, ".mp3")))
        return;
    song = strstr(path, "/music/") != NULL;
    if (!again(path)) note(song ? "music" : "sound", path, song, -1);
}

FILE *fopen(const char *path, const char *mode) {
    REAL(FILE *, fopen, const char *, const char *)
    FILE *f = real(path, mode);
    if (f) opened(path, mode);
    return f;
}

FILE *fopen64(const char *path, const char *mode) {
    REAL(FILE *, fopen64, const char *, const char *)
    FILE *f = real(path, mode);
    if (f) opened(path, mode);
    return f;
}

/* ------------------------------------------------------------------ GStreamer */
void g_object_set(void *obj, const char *name, ...) {
    static void (*real)(void *, const char *, va_list);
    va_list a, b;
    if (!real) real = (void (*)(void *, const char *, va_list))dlsym(RTLD_DEFAULT, "g_object_set_valist");
    va_start(a, name);
    va_copy(b, a);
    if (name && (!strcmp(name, "location") || !strcmp(name, "uri"))) {
        const char *p = va_arg(b, const char *);
        keep(obj, p && !strncmp(p, "file://", 7) ? p + 7 : p);
    }
    va_end(b);
    if (real) real(obj, name, a);
    va_end(a);
}

int gst_bin_add(void *bin, void *el) {
    REAL(int, gst_bin_add, void *, void *)
    char p[1024];
    const char *from = kept(el, p, sizeof p);
    int r = real ? real(bin, el) : 0;
    if (from) keep(bin, from);
    return r;
}

void *gst_parse_launch(const char *line, void *err) {          /* "filesrc location=<path> ! ..." */
    REAL(void *, gst_parse_launch, const char *, void *)
    void *r = real ? real(line, err) : NULL;
    const char *at = line ? strstr(line, "filesrc location=") : NULL;
    if (r && at) {
        char p[1024];
        size_t n = 0;
        int q = 0;
        for (at += 17; *at && n < sizeof p - 1 && (q || *at != ' '); at++)
            if (*at == '"') q = !q; else p[n++] = *at;
        p[n] = 0;
        keep(r, p);
    }
    return r;
}

int gst_element_set_state(void *el, int state) {
    REAL(int, gst_element_set_state, void *, int)
    char p[1024];
    int r = real ? real(el, state) : 0;
    if (state == 4 && kept(el, p, sizeof p) && !again(p)) note("video", p, 0, -1);      /* 4: GST_STATE_PLAYING */
    return r;
}
