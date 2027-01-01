/* jjpplaylog.c - what a Jersey Jack game plays, for the app's Sound and video log (PAD-2754).
 *
 * LD_PRELOADed into ./game after everything else of PAD's (run_game.sh), only when the app asks for the log: so it is
 * told what really goes to the speakers, a custom mode's own music and a theme's clip too. It changes nothing.
 *
 *   Allegro   a sound is a sample, or a stream for a long one. Each is made from a path, from a file opened by path, or
 *             from a file the game read and decrypted itself. The name is kept at the loading, and written when a voice
 *             starts from the beginning.
 *   FFmpeg    a clip plays from its first packet: after its opening, and after each going back to its start. The copy
 *             protection binds FFmpeg's functions past a preload, so their places in the game's own table are changed.
 *             The opening itself is left alone: it is the custom modes' (jjpmodes.c, gs_take).
 *
 * A file the game holds in memory has no path. It is written as "/mem:<size>:<hash of its first 4096 bytes>", and the app
 * finds the project's file with those bytes (pinball_decryptor/plugins/jjp/play_names.py).
 *
 * build_prebuilt.sh builds it against an old C library: the images' own is 2.34 at the newest.
 */
#define PAD_CORE
#include "../ap_emu/padplaylog.c"
#include <stdbool.h>
#include <sys/mman.h>

#define HEAD 4096
#define ONCE 0x100                      /* ALLEGRO_PLAYMODE_ONCE */

static unsigned long long sum(const unsigned char *p, size_t n) {
    unsigned long long h = 14695981039346656037ull;
    size_t i;
    for (i = 0; i < n; i++) h = (h ^ p[i]) * 1099511628211ull;
    return h;
}

static void bytes_name(char *b, size_t n, const void *head, long long size) {
    snprintf(b, n, "/mem:%lld:%016llx", size, sum(head, size < HEAD ? (size_t)size : HEAD));
}

/* ------------------------------------------------------------------ FFmpeg, by the game's own table */
static struct clip { void *ctx; int fresh; double read; char name[200]; } clips[256];
static int (*real_read)(void *, void *);
static int (*real_seek)(void *, int, int64_t, int);
static void (*real_close)(void **);

static double secs(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec + t.tv_nsec / 1e9;
}

static struct clip *clip_of(const void *ctx) {              /* with the lock held */
    int i;
    for (i = 0; i < 256; i++) if (clips[i].ctx == ctx) return clips + i;
    return NULL;
}

/* The file behind an opened clip: its path, or its bytes when the game reads it from memory. In AVFormatContext the
 * input is at 32, and at 56 the path itself up to libavformat 58, a pointer to it after that. */
static void clip_name(void *ctx, char *b, size_t n) {
    static unsigned (*version)(void);
    static int64_t (*size)(void *), (*seek)(void *, int64_t, int);
    static int (*rd)(void *, unsigned char *, int);
    unsigned char head[HEAD];
    const char *p;
    void *pb = *(void **)((char *)ctx + 32);
    *b = 0;
    if (!version) version = (unsigned (*)(void))dlsym(RTLD_DEFAULT, "avformat_version");
    if (!version) return;
    p = version() >> 16 >= 59 ? *(const char **)((char *)ctx + 56) : (const char *)ctx + 56;
    if (p && *p) { snprintf(b, n, "%s", p); if (strchr(b, '/')) return; }
    if (!size) size = (int64_t (*)(void *))dlsym(RTLD_DEFAULT, "avio_size");
    if (!seek) seek = (int64_t (*)(void *, int64_t, int))dlsym(RTLD_DEFAULT, "avio_seek");
    if (!rd) rd = (int (*)(void *, unsigned char *, int))dlsym(RTLD_DEFAULT, "avio_read");
    if (pb && size && seek && rd) {
        int64_t all = size(pb), at = seek(pb, 0, SEEK_CUR);
        if (all > 0 && at >= 0 && seek(pb, 0, SEEK_SET) >= 0) {
            int want = all < HEAD ? (int)all : HEAD;
            if (rd(pb, head, want) == want) bytes_name(b, n, head, all);
            seek(pb, at, SEEK_SET);
        }
    }
}

static int our_read(void *ctx, void *pkt) {
    char b[200];
    struct clip *c;
    int tell = 0, r;
    *b = 0;
    pthread_mutex_lock(&lock);
    c = clip_of(ctx);
    pthread_mutex_unlock(&lock);
    if (!c && ctx) {
        clip_name(ctx, b, sizeof b);                        /* before its first packet is taken */
        pthread_mutex_lock(&lock);
        if ((c = clip_of(NULL))) { c->ctx = ctx; c->fresh = 1; snprintf(c->name, sizeof c->name, "%s", b); }
        pthread_mutex_unlock(&lock);
    }
    r = real_read(ctx, pkt);
    pthread_mutex_lock(&lock);
    if ((c = clip_of(ctx))) {
        if (c->fresh && r >= 0) { tell = 1; snprintf(b, sizeof b, "%s", c->name); c->fresh = 0; }
        c->read = secs();
    }
    pthread_mutex_unlock(&lock);
    if (tell && *b && !again(b)) note("video", b, 0, -1);
    return r;
}

static int our_seek(void *ctx, int stream, int64_t to, int flags) {
    int r = real_seek(ctx, stream, to, flags);
    struct clip *c;
    if (r >= 0 && to <= 0) {
        pthread_mutex_lock(&lock);
        if ((c = clip_of(ctx)) && secs() - c->read > 0.5) c->fresh = 1;
        pthread_mutex_unlock(&lock);
    }
    return r;
}

static void our_close(void **ctx) {
    struct clip *c;
    if (ctx && *ctx) {
        pthread_mutex_lock(&lock);
        if ((c = clip_of(*ctx))) memset(c, 0, sizeof *c);
        pthread_mutex_unlock(&lock);
    }
    real_close(ctx);
}

/* strtoul, which a newer compiler's headers turn into a function the images don't have */
static unsigned long hex(char *s, char **end) {
    unsigned long v = 0;
    for (; (*s >= '0' && *s <= '9') || (*s >= 'a' && *s <= 'f'); s++) v = v * 16 + (unsigned long)(*s <= '9' ? *s - '0' : *s - 'a' + 10);
    *end = s;
    return v;
}

/* Every pointer to the library's function in the game's own data is made ours (jjpmodes.c, gs_take: the same). */
static int take(void *real, void *ours) {
    char exe[300], line[600];
    FILE *f;
    int n = 0;
    ssize_t k = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (!real || k <= 0 || !(f = fopen("/proc/self/maps", "r"))) return 0;
    exe[k] = 0;
    while (fgets(line, sizeof line, f)) {
        char *path = strchr(line, '/'), *e;
        unsigned long a, z;
        void **p;
        if (!path) continue;
        path[strcspn(path, "\n")] = 0;
        if (strcmp(path, exe)) continue;
        a = hex(line, &e);
        z = hex(e + 1, &e);
        if (e[1] != 'r' || (e[2] != 'w' && e[3] == 'x')) continue;
        for (p = (void **)a; p < (void **)z; p++) {
            void *page = (void *)((size_t)p & ~4095ul);
            if (*p != real || (e[2] != 'w' && mprotect(page, 4096, PROT_READ | PROT_WRITE))) continue;
            *p = ours;
            n++;
            if (e[2] != 'w') mprotect(page, 4096, PROT_READ);
        }
    }
    fclose(f);
    return n;
}

/* The table is full once the game loads its own files. Looked at again a few times, should that be too early. */
static void takes(void) {
    static int done, tries;
    static double last;
    static pthread_mutex_t one = PTHREAD_MUTEX_INITIALIZER;
    if (done || out_fd < 0 || tries > 30 || secs() - last < 2 || pthread_mutex_trylock(&one)) return;
    if (!done) {
        last = secs();
        tries++;
        real_read = (int (*)(void *, void *))dlsym(RTLD_DEFAULT, "av_read_frame");
        real_seek = (int (*)(void *, int, int64_t, int))dlsym(RTLD_DEFAULT, "av_seek_frame");
        real_close = (void (*)(void **))dlsym(RTLD_DEFAULT, "avformat_close_input");
        if (real_read && real_seek && real_close && take((void *)real_read, (void *)our_read)) {
            take((void *)real_seek, (void *)our_seek);
            take((void *)real_close, (void *)our_close);
            done = 1;
        }
    }
    pthread_mutex_unlock(&one);
}

/* ------------------------------------------------------------------ Allegro: what a sound was made from */
#define ASK(ret, name, ...)                                                                                             \
    static ret (*name)(__VA_ARGS__);                                                                                    \
    if (!name) name = (ret(*)(__VA_ARGS__))dlsym(RTLD_DEFAULT, "al_" #name);

/* A voice has a copy of the sample it was given, with the same audio in it: a sample is known by where its audio is. */
static __thread int inside;             /* one of Allegro's calls makes another: the outer one is the play */
static void *audio(const void *s) {
    ASK(void *, get_sample_data, const void *)
    return s && get_sample_data ? get_sample_data(s) : NULL;
}

void *al_fopen(const char *path, const char *mode) {
    REAL(void *, al_fopen, const char *, const char *)
    void *f = real(path, mode);
    takes();
    if (f && path) keep(f, path);
    return f;
}

void *al_open_memfile(void *mem, int64_t size, const char *mode) {
    REAL(void *, al_open_memfile, void *, int64_t, const char *)
    void *f = real(mem, size, mode);
    char b[80];
    takes();
    if (f && mem && size > 0 && out_fd >= 0) { bytes_name(b, sizeof b, mem, size); keep(f, b); }
    return f;
}

bool al_fclose(void *f) {
    REAL(bool, al_fclose, void *)
    forget(f);
    return real(f);
}

/* The newer games keep each .wav whole in memory and make the sample from the middle of it: its file is what is around
 * the audio, which begins right after the name and the size of the part it is in. */
static void wav_name(const unsigned char *a, unsigned long long bytes) {
    const unsigned char *p = a - 8;
    char b[80];
    int i;
    if (out_fd < 0 || !a || memcmp(p, "data", 4)) return;
    for (i = 0; i < 65536; i++, p--)
        if (!memcmp(p, "RIFF", 4) && !memcmp(p + 8, "WAVE", 4)) break;
    if (i == 65536) return;
    i = (int)(a - p);
    bytes += (unsigned)i;
    if (*(const unsigned *)(p + 4) + 8ull < bytes) return;
    bytes_name(b, sizeof b, p, *(const unsigned *)(p + 4) + 8ll);
    keep(a, b);
}

void *al_create_sample(void *buf, unsigned samples, unsigned rate, int depth, int conf, bool own) {
    REAL(void *, al_create_sample, void *, unsigned, unsigned, int, int, bool)
    void *s = real(buf, samples, rate, depth, conf, own);
    if (s) wav_name(buf, samples);
    return s;
}

void *al_load_sample(const char *path) {
    REAL(void *, al_load_sample, const char *)
    void *s = real(path);
    if (s) keep(audio(s), path);
    return s;
}

void *al_load_sample_f(void *file, const char *ident) {
    REAL(void *, al_load_sample_f, void *, const char *)
    char b[1024];
    void *s;
    if (!kept(file, b, sizeof b)) *b = 0;
    s = real(file, ident);
    if (s) keep(audio(s), b);
    return s;
}

void *al_load_audio_stream(const char *path, size_t buffers, unsigned samples) {
    REAL(void *, al_load_audio_stream, const char *, size_t, unsigned)
    void *s = real(path, buffers, samples);
    if (s) keep(s, path);
    return s;
}

void *al_load_audio_stream_f(void *file, const char *ident, size_t buffers, unsigned samples) {
    REAL(void *, al_load_audio_stream_f, void *, const char *, size_t, unsigned)
    char b[1024];
    void *s;
    if (!kept(file, b, sizeof b)) *b = 0;                   /* the stream takes the file over, and may close it */
    s = real(file, ident, buffers, samples);
    if (s) keep(s, b);
    return s;
}

void al_destroy_sample(void *s) {
    REAL(void, al_destroy_sample, void *)
    forget(audio(s));
    real(s);
}

void al_destroy_audio_stream(void *s) {
    REAL(void, al_destroy_audio_stream, void *)
    forget(s);
    real(s);
}

/* ------------------------------------------------------------------ and when it plays */
/* Is this voice about to start its sound from the beginning? One that goes on after a pause is no new play. */
static int voice(const void *i, char *b, size_t n, int *loop) {
    ASK(void *, get_sample, const void *)
    ASK(unsigned, get_sample_instance_position, const void *)
    ASK(int, get_sample_instance_playmode, const void *)
    void *s;
    if (out_fd < 0 || !i || !get_sample || !(s = audio(get_sample(i))) || !kept(s, b, n) || !*b) return 0;
    if (get_sample_instance_position && get_sample_instance_position(i)) return 0;
    *loop = get_sample_instance_playmode && get_sample_instance_playmode(i) != ONCE;
    return 1;
}

bool al_play_sample_instance(void *i) {
    REAL(bool, al_play_sample_instance, void *)
    char b[1024];
    int loop = 0, is = !inside && voice(i, b, sizeof b, &loop);
    bool r;
    inside++;
    r = real(i);
    inside--;
    if (is && r) note("sound", b, loop, -1);
    return r;
}

bool al_set_sample_instance_playing(void *i, bool on) {
    REAL(bool, al_set_sample_instance_playing, void *, bool)
    char b[1024];
    int loop = 0, is = on && !inside && voice(i, b, sizeof b, &loop);
    bool r = real(i, on);
    if (is && r) note("sound", b, loop, -1);
    return r;
}

bool al_play_sample(void *s, float gain, float pan, float speed, int mode, void *id) {
    REAL(bool, al_play_sample, void *, float, float, float, int, void *)
    char b[1024];
    bool r;
    inside++;
    r = real(s, gain, pan, speed, mode, id);
    inside--;
    if (r && s && out_fd >= 0 && kept(audio(s), b, sizeof b) && *b) note("sound", b, mode != ONCE, -1);
    return r;
}

/* A stream is made playing, and is heard once it has a mixer. */
static void stream(const void *s, int was) {
    ASK(bool, get_audio_stream_attached, const void *)
    ASK(bool, get_audio_stream_playing, const void *)
    ASK(double, get_audio_stream_position_secs, void *)
    ASK(int, get_audio_stream_playmode, const void *)
    char b[1024];
    if (out_fd < 0 || was || !s || !kept(s, b, sizeof b) || !*b) return;
    if (!get_audio_stream_attached || !get_audio_stream_attached(s)) return;
    if (!get_audio_stream_playing || !get_audio_stream_playing(s)) return;
    if (get_audio_stream_position_secs && get_audio_stream_position_secs((void *)s) > 0.3) return;
    note("music", b, get_audio_stream_playmode && get_audio_stream_playmode(s) != ONCE, -1);
}

static int sounding(const void *s) {
    ASK(bool, get_audio_stream_attached, const void *)
    ASK(bool, get_audio_stream_playing, const void *)
    return s && get_audio_stream_attached && get_audio_stream_playing && get_audio_stream_attached(s)
           && get_audio_stream_playing(s);
}

bool al_attach_audio_stream_to_mixer(void *s, void *mixer) {
    REAL(bool, al_attach_audio_stream_to_mixer, void *, void *)
    int was = sounding(s);
    bool r = real(s, mixer);
    if (r) stream(s, was);
    return r;
}

bool al_set_audio_stream_playing(void *s, bool on) {
    REAL(bool, al_set_audio_stream_playing, void *, bool)
    int was = sounding(s);
    bool r = real(s, on);
    if (r && on) stream(s, was);
    return r;
}
