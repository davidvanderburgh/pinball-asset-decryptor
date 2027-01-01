/* padplaylog.c - what a game program plays, for the app's Sound and video log (PAD-2754).
 *
 * LD_PRELOADed into the rig's copy of a game, only when PAD_PLAYLOG_FILE is set. Each sound, song and clip the program
 * starts is one JSON line there; what a line holds: pinball_decryptor/core/play_log.py. Used by
 *
 *   American Pinball    apiav, the player of the newer titles (it mixes by itself: PAD_PLAYLOG_OPENS below)
 *   Pinball Brothers    pinprog (SDL2_mixer) and vidprog (GStreamer)
 *   Dutch Pinball       Alice's program (SDL2_mixer, and FFmpeg for its clips)
 *   Spooky              the Unity titles, by padplaylog_unity.so: this file built with -DPAD_UNITY
 *   Jersey Jack         ../jjp_emu/jjpplaylog.c takes the writing of the lines from here
 *   Chicago Gaming      inside ../cgc_emu/cgc_playlog.c, which adds the titles that mix by themselves
 *
 *   SDL2_mixer   a sound is loaded from a path once and played by its address later, so the path is kept at the load
 *                and written at the play. Nothing is written for a play the mixer refused.
 *   GStreamer    a filesrc's location is kept with the pipeline it goes into, and written when that starts playing
 *   FFmpeg       a clip is opened from a path, and plays from its first packet: after the opening, and after each going
 *                back to its start. A clip that goes round without a stop is one play.
 *   .bnk         Pulp Fiction's sounds are read out of a bank: the place in the file is kept as the path's end
 *   PAD_PLAYLOG_OPENS=1   the program opens a sound's file each time it plays it: the opening is the play
 *
 * Nothing here may stop a game: every real function is called first, with what it was given, and its answer returned.
 * No header of SDL or GStreamer is needed; their types are only addresses here.
 *
 *   gcc -shared -fPIC -O2 -s -o padplaylog.so padplaylog.c -ldl      (build_prebuilt.sh)
 */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <dlfcn.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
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
static char out_path[400];

__attribute__((constructor)) static void begin(void) {
    const char *p = getenv("PAD_PLAYLOG_FILE"), *o = getenv("PAD_PLAYLOG_OPENS");
    if (p && *p) out_fd = open(p, O_WRONLY | O_APPEND | O_CLOEXEC);
    if (out_fd >= 0) snprintf(out_path, sizeof out_path, "%s", p);
#ifdef PAD_REOPEN                       /* nothing stays open: the game can be frozen and go on with another run's list */
    if (out_fd >= 0) close(out_fd);
#endif
    opens = o && *o == '1';
}

static void note_at(const char *kind, const char *path, int loop, int ch, const char *at, long where) {
    char b[1400], cwd[400];
    struct timespec t;
    int n, i;
    if (out_fd < 0 || written > CAP) return;
    clock_gettime(CLOCK_REALTIME, &t);
    n = snprintf(b, sizeof b, "{\"s\": %ld.%03ld, \"k\": \"%s\"", (long)t.tv_sec, t.tv_nsec / 1000000, kind);
    if (ch >= 0) n += snprintf(b + n, sizeof b - n, ", \"ch\": %d", ch);
    if (loop) n += snprintf(b + n, sizeof b - n, ", \"loop\": 1");
    if (at) n += snprintf(b + n, sizeof b - n, ", \"%s\": %ld", at, where);
    if (path) {
        n += snprintf(b + n, sizeof b - n, ", \"f\": \"");
        for (i = 0; i < 2; i++) {
            const char *s = i ? path : path[0] == '/' || at || !getcwd(cwd, sizeof cwd) ? "" : strcat(cwd, "/");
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
#ifdef PAD_REOPEN
    i = open(out_path, O_WRONLY | O_APPEND | O_CLOEXEC);
    if (i < 0) return;
    if (write(i, b, (size_t)n) < 0) written = CAP + 1;
    close(i);
#else
    if (write(out_fd, b, (size_t)n) < 0) written = CAP + 1;
#endif
}

static void note(const char *kind, const char *path, int loop, int ch) {
    const char *bank = path ? strstr(path, ".bnk@") : NULL;
    char p[1024];
    long at = 0;
    if (!bank) { note_at(kind, path, loop, ch, NULL, 0); return; }
    snprintf(p, sizeof p, "%.*s", (int)(bank + 4 - path), path);
    for (bank += 5; *bank >= '0' && *bank <= '9'; bank++) at = at * 10 + *bank - '0';
    note_at(kind, p, loop, ch, "at", at);
}

/* One start of a file can be two openings (an .ogg is looked at, then played) or two state changes (a pipeline and the
 * element in it), or one clip put on two screens: told once. */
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

#ifdef PAD_UNITY
/* ------------------------------------------------------------------ Unity (padplaylog_unity.so)
 * The engine gives Mono one native function for each call of its own ("internal calls"). It finds the function that
 * takes them with dlsym, so that is where ours go in: the engine's play calls are kept, and wrapped by these. An
 * object's name is read with the engine's own calls. A source that is set to play by itself when its scene opens makes
 * no call, so the sources are looked over a few times a second too, on the game's own thread. */
static struct {
    void (*play)(void *, unsigned long);
    void (*shot)(void *, void *, float);
    void (*vplay)(void *);
    void *(*clip)(void *), *(*vclip)(void *), *(*url)(void *), *(*name)(void *);
    unsigned char (*loop)(void *), (*playing)(void *), (*vplaying)(void *);
    void *(*all)(void *, unsigned char);
    float (*frame)(void);
} u;
static void *mono;
static void *(*real_dlsym)(void *, const char *);
#define M(ret, name, ...) ((ret(*)(__VA_ARGS__))real_dlsym(mono, #name))

/* The engine's side of a managed object: its first field, after Mono's two words. NULL once it is destroyed, and then
 * the engine must not be asked about it. */
static void *native(void *o) { return o ? ((void **)o)[2] : NULL; }

static void text(void *str, char *b, size_t n) {
    char *s = str ? M(char *, mono_string_to_utf8, void *)(str) : NULL;
    snprintf(b, n, "%s", s ? s : "");
    if (s) M(void, mono_free, void *)(s);
}

/* "audio/<clip>": the folder and name the project has it under. 0 = there is no clip to name */
static int clip_path(const char *dir, void *clip, char *b, size_t n) {
    char s[400];
    if (!native(clip) || !u.name) return 0;
    text(u.name(clip), s, sizeof s);
    if (!*s) return 0;
    if (*s == '/') snprintf(b, n, "%s", s);                 /* loaded from a file, and named by it */
    else snprintf(b, n, "/%s/%s", dir, s);
    return 1;
}

static int source_path(void *src, char *b, size_t n) { return native(src) && u.clip && clip_path("audio", u.clip(src), b, n); }

static int video_path(void *v, char *b, size_t n) {
    char s[900];
    *s = 0;
    if (!native(v)) return 0;
    if (u.url) text(u.url(v), s, sizeof s);
    if (!*s) return u.vclip && clip_path("video", u.vclip(v), b, n);
    snprintf(b, n, "%s", !strncmp(s, "file://", 7) ? s + 7 : s);
    return 1;
}

/* What was playing at the last look, by the engine's side of the object: a play already told is not told again. */
#define SEEN 1024
static struct { void *id; unsigned look; char what[80]; } seen[SEEN];
static unsigned look = 1;

static int fresh(void *obj, const char *what) {
    void *id = native(obj);
    int i, spare = -1;
    const char *tail = strlen(what) > 79 ? what + strlen(what) - 79 : what;
    for (i = 0; i < SEEN; i++) {
        if (seen[i].id == id && seen[i].look + 1 >= look) {
            int same = !strcmp(seen[i].what, tail);
            seen[i].look = look;
            snprintf(seen[i].what, sizeof seen[i].what, "%s", tail);
            return !same;
        }
        if (spare < 0 && seen[i].look + 1 < look) spare = i;
    }
    if (spare >= 0) {
        seen[spare].id = id;
        seen[spare].look = look;
        snprintf(seen[spare].what, sizeof seen[spare].what, "%s", tail);
    }
    return spare >= 0;
}

static void w_play(void *src, unsigned long delay) {
    char b[1024];
    int loop;
    u.play(src, delay);
    if (!source_path(src, b, sizeof b)) return;
    loop = u.loop && u.loop(src);
    fresh(src, b);
    note(loop ? "music" : "sound", b, loop, -1);
}

static void w_shot(void *src, void *clip, float vol) {
    char b[1024];
    u.shot(src, clip, vol);
    if (source_path(src, b, sizeof b)) fresh(src, b);       /* the source now counts as playing; its own clip is not */
    if (clip_path("audio", clip, b, sizeof b)) note("sound", b, 0, -1);
}

static void w_vplay(void *v) {
    char b[1024];
    u.vplay(v);
    if (video_path(v, b, sizeof b)) { fresh(v, b); if (!again(b)) note("video", b, 0, -1); }
}

static void *type_of(const char *image, const char *space, const char *name) {
    void *img = M(void *, mono_image_loaded, const char *)(image);
    void *c = img ? M(void *, mono_class_from_name, void *, const char *, const char *)(img, space, name) : NULL;
    if (!c) return NULL;
    return M(void *, mono_type_get_object, void *, void *)(M(void *, mono_domain_get, void)(),
                                                           M(void *, mono_class_get_type, void *)(c));
}

static void look_over(void) {
    void *t, *all;
    char b[1024];
    unsigned long i, n;
    int v, loop;
    look++;
    for (v = 0; v < 2; v++) {
        unsigned char (*on)(void *) = v ? u.vplaying : u.playing;
        if (!on) continue;
        t = v ? type_of("UnityEngine.VideoModule", "UnityEngine.Video", "VideoPlayer")
              : type_of("UnityEngine.AudioModule", "UnityEngine", "AudioSource");
        if (!t || !(all = u.all(t, 0))) continue;
        n = M(unsigned long, mono_array_length, void *)(all);
        for (i = 0; i < n; i++) {
            void *o = *(void **)M(char *, mono_array_addr_with_size, void *, int, unsigned long)(all, sizeof(void *), i);
            if (!native(o) || !on(o) || !(v ? video_path(o, b, sizeof b) : source_path(o, b, sizeof b)) || !fresh(o, b)) continue;
            loop = !v && u.loop && u.loop(o);
            note(v ? "video" : loop ? "music" : "sound", b, loop, -1);
        }
    }
}

static float w_frame(void) {
    static double at;
    static __thread int in;
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    if (!in && u.all && t.tv_sec + t.tv_nsec / 1e9 - at > 0.25) {
        at = t.tv_sec + t.tv_nsec / 1e9;
        in = 1; look_over(); in = 0;
    }
    return u.frame();
}

static void (*real_add)(const char *, const void *);

static void add(const char *name, const void *f) {
#define GET(what, to) if (!strcmp(name, "UnityEngine." what)) *(const void **)&u.to = f;
#define WRAP(what, to, by) if (!strcmp(name, "UnityEngine." what)) { *(const void **)&u.to = f; f = (const void *)by; }
    if (name && out_fd >= 0) {
        GET("AudioSource::get_clip", clip) GET("AudioSource::get_loop", loop) GET("AudioSource::get_isPlaying", playing)
        GET("Video.VideoPlayer::get_clip", vclip) GET("Video.VideoPlayer::get_url", url)
        GET("Video.VideoPlayer::get_isPlaying", vplaying) GET("Object::GetName", name)
        GET("Object::FindObjectsOfType", all)
        WRAP("AudioSource::PlayHelper", play, w_play) WRAP("AudioSource::PlayOneShotHelper", shot, w_shot)
        WRAP("Video.VideoPlayer::Play", vplay, w_vplay) WRAP("Time::get_deltaTime", frame, w_frame)
    }
    real_add(name, f);
}

/* The last call must stay a tail call: RTLD_NEXT is about who called dlsym, and that is read from the return address. */
void *dlsym(void *restrict handle, const char *restrict name) {
    if (!real_dlsym) real_dlsym = (void *(*)(void *, const char *))dlvsym(RTLD_NEXT, "dlsym", "GLIBC_2.2.5");
    if (out_fd >= 0 && !strcmp(name, "mono_add_internal_call") && handle != RTLD_NEXT) {
        void *r = real_dlsym(handle, name);
        if (!r) return r;
        real_add = (void (*)(const char *, const void *))r;
        mono = handle;
        return (void *)add;
    }
    return real_dlsym(handle, name);
}
#else
/* ------------------------------------------------------------------ an address -> the path it was made from */
#define SLOTS 16384                     /* a game loads a few thousand sounds; a full table drops the newest */
static struct { const void *at; char *path; } tab[SLOTS];

static void keep(const void *at, const char *path) {
    size_t i, h = ((size_t)at >> 4) * 2654435761u % SLOTS, put = SLOTS;
    if (!at || !path || out_fd < 0) return;
    pthread_mutex_lock(&lock);
    for (i = 0; i < SLOTS; i++, h = (h + 1) % SLOTS) {      /* its own place, or the first that was forgotten or is free */
        if (!tab[h].at || tab[h].at == at) { if (tab[h].at || put == SLOTS) put = h; break; }
        if (put == SLOTS && (!tab[h].path || !*tab[h].path)) put = h;
    }
    if (put < SLOTS) {
        if (!tab[put].path || strcmp(tab[put].path, path)) { free(tab[put].path); tab[put].path = strdup(path); }
        tab[put].at = at;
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

static void forget(const void *at) {
    char p[1024];
    if (at && out_fd >= 0 && kept(at, p, sizeof p) && *p) keep(at, "");
}

static int ends(const char *s, const char *with) {
    size_t a = strlen(s), b = strlen(with);
    return a >= b && !strcasecmp(s + a - b, with);
}

#ifndef PAD_CORE                         /* ../jjp_emu/jjpplaylog.c takes what is above, and has its own hooks */
/* ------------------------------------------------------------------ SDL2_mixer */
void *SDL_RWFromFile(const char *file, const char *mode) {
    REAL(void *, SDL_RWFromFile, const char *, const char *)
    void *r = real ? real(file, mode) : NULL;
    keep(r, file);
    return r;
}

static FILE *bank;                      /* the sound bank being read */

static void keep_at(const void *what, FILE *f, long at) {
    char p[1000], q[1024];
    if (!what || !f || at < 0 || !kept(f, p, sizeof p) || !ends(p, ".bnk")) return;
    snprintf(q, sizeof q, "%s@%ld", p, at);
    keep(what, q);
}

void *SDL_RWFromFP(FILE *fp, int autoclose) {
    REAL(void *, SDL_RWFromFP, FILE *, int)
    void *r = real ? real(fp, autoclose) : NULL;
    forget(r);
    if (r) keep_at(r, fp, ftell(fp));
    return r;
}

void *Mix_QuickLoad_WAV(unsigned char *mem) {                   /* unpacked in memory: the bank has just been read past it */
    REAL(void *, Mix_QuickLoad_WAV, unsigned char *)
    void *r = real ? real(mem) : NULL;
    forget(r);
    if (r && bank) keep_at(r, bank, ftell(bank) - 1);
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
static void opened(const char *path, const char *mode, FILE *f) {
    int song;
    if (path && ends(path, ".bnk")) keep(bank = f, path);
    else if (bank) { forget(f); if (f == bank) bank = NULL; }
    if (!opens || !path || !mode || mode[0] != 'r' || !(ends(path, ".wav") || ends(path, ".ogg") || ends(path, ".mp3")))
        return;
    song = strstr(path, "/music/") != NULL;
    if (!again(path)) note(song ? "music" : "sound", path, song, -1);
}

FILE *fopen(const char *path, const char *mode) {
    REAL(FILE *, fopen, const char *, const char *)
    FILE *f = real(path, mode);
    if (f) opened(path, mode, f);
    return f;
}

FILE *fopen64(const char *path, const char *mode) {
    REAL(FILE *, fopen64, const char *, const char *)
    FILE *f = real(path, mode);
    if (f) opened(path, mode, f);
    return f;
}

/* ------------------------------------------------------------------ GStreamer */
/* A file is named by the element that reads it; the pipeline that element is in, at any depth, plays it. The name may
 * be set before the element goes into the pipeline or after. */
static void keep_up(void *el, const char *path) {
    void *(*parent)(void *) = (void *(*)(void *))dlsym(RTLD_DEFAULT, "gst_object_get_parent");
    void (*unref)(void *) = (void (*)(void *))dlsym(RTLD_DEFAULT, "gst_object_unref");
    int i;
    for (i = 0; el && i < 4; i++) {
        void *up = parent && unref ? parent(el) : NULL;
        keep(el, path);
        if (up) unref(up);                                      /* the pipeline itself still holds it */
        el = up;
    }
}

/* A new element can get the address of one that is gone, and must not get its file with it. */
void *gst_element_factory_make(const char *kind, const char *name) {
    REAL(void *, gst_element_factory_make, const char *, const char *)
    void *r = real ? real(kind, name) : NULL;
    forget(r);
    return r;
}

void *gst_pipeline_new(const char *name) {
    REAL(void *, gst_pipeline_new, const char *)
    void *r = real ? real(name) : NULL;
    forget(r);
    return r;
}

void *gst_bin_new(const char *name) {
    REAL(void *, gst_bin_new, const char *)
    void *r = real ? real(name) : NULL;
    forget(r);
    return r;
}

void g_object_set(void *obj, const char *name, ...) {
    static void (*real)(void *, const char *, va_list);
    va_list a, b;
    if (!real) real = (void (*)(void *, const char *, va_list))dlsym(RTLD_DEFAULT, "g_object_set_valist");
    va_start(a, name);
    va_copy(b, a);
    if (name && (!strcmp(name, "location") || !strcmp(name, "uri"))) {
        const char *p = va_arg(b, const char *);
        if (p && out_fd >= 0) keep_up(obj, !strncmp(p, "file://", 7) ? p + 7 : p);
    }
    va_end(b);
    if (real) real(obj, name, a);
    va_end(a);
}

int gst_bin_add(void *bin, void *el) {
    REAL(int, gst_bin_add, void *, void *)
    char p[1024];
    const char *from = kept(el, p, sizeof p) && *p ? p : NULL;
    int r = real ? real(bin, el) : 0;
    if (from) keep_up(bin, from);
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
    if (state == 4 && kept(el, p, sizeof p) && *p && !again(p)) note("video", p, 0, -1);      /* 4: GST_STATE_PLAYING */
    return r;
}
/* --------------------------------------------------------------------------------------------- FFmpeg (libavformat) */
#include <link.h>

static int av_lib(struct dl_phdr_info *i, size_t n, void *out) {
    (void)n;
    if (!i->dlpi_name || !strstr(i->dlpi_name, "libavformat")) return 0;
    *(void **)out = dlopen(i->dlpi_name, RTLD_LAZY | RTLD_NOLOAD);
    return *(void **)out != NULL;
}

/* The library's own function, also when a plug-in brought the library in for itself and RTLD_NEXT can't see it. */
static void *av_real(const char *name) {
    void *lib = NULL, *f = dlsym(RTLD_NEXT, name);
    if (!f) dl_iterate_phdr(av_lib, &lib);
    return f || !lib ? f : dlsym(lib, name);
}
#define AV(ret, name, ...)                                                                                              \
    static ret (*real)(__VA_ARGS__);                                                                                    \
    if (!real) real = (ret(*)(__VA_ARGS__))av_real(#name);

static struct film { void *ctx; char *path; int fresh; double read; } films[512];

static double secs(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec + t.tv_nsec / 1e9;
}

static struct film *film(void *ctx) {                       /* with the lock held */
    int i;
    for (i = 0; i < 512; i++) if (films[i].ctx == ctx) return films + i;
    return NULL;
}

int avformat_open_input(void **ctx, const char *url, void *fmt, void *opt) {
    AV(int, avformat_open_input, void **, const char *, void *, void *)
    int r = real ? real(ctx, url, fmt, opt) : -1;
    if (r >= 0 && url && *url && ctx && *ctx && out_fd >= 0) {
        struct film *f;
        pthread_mutex_lock(&lock);
        if ((f = film(*ctx)) || (f = film(NULL))) {
            free(f->path);
            f->ctx = *ctx; f->path = strdup(url); f->fresh = 1; f->read = 0;
        }
        pthread_mutex_unlock(&lock);
    }
    return r;
}

void avformat_close_input(void **ctx) {
    AV(void, avformat_close_input, void **)
    if (ctx && *ctx) {
        struct film *f;
        pthread_mutex_lock(&lock);
        if ((f = film(*ctx))) { free(f->path); memset(f, 0, sizeof *f); }
        pthread_mutex_unlock(&lock);
    }
    if (real) real(ctx);
}

int av_seek_frame(void *ctx, int stream, int64_t to, int flags) {
    AV(int, av_seek_frame, void *, int, int64_t, int)
    int r = real ? real(ctx, stream, to, flags) : -1;
    if (r >= 0 && to <= 0) {
        struct film *f;
        pthread_mutex_lock(&lock);
        if ((f = film(ctx)) && secs() - f->read > 0.5) f->fresh = 1;
        pthread_mutex_unlock(&lock);
    }
    return r;
}

int av_read_frame(void *ctx, void *pkt) {
    AV(int, av_read_frame, void *, void *)
    int r = real ? real(ctx, pkt) : -1;
    char p[1024];
    struct film *f;
    *p = 0;
    pthread_mutex_lock(&lock);
    if ((f = film(ctx))) {
        if (f->fresh && r >= 0 && f->path) snprintf(p, sizeof p, "%s", f->path);
        f->fresh = 0;
        f->read = secs();
    }
    pthread_mutex_unlock(&lock);
    if (*p && !again(p)) note("video", p, 0, -1);
    return r;
}

#endif
#endif
