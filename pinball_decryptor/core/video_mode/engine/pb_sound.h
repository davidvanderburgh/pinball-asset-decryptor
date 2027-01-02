/* pb_sound.h - the sounds of the boot menu, for the machines whose menu runs inside the game's own program (Spike 1,
 * Chicago Gaming: PAD-2794). Beside pb_menu.h, and like it C only: no allocation, no files, no time of its own, and
 * integers only. It behaves as tools/spike2_emu/codeselect does on the other makers: a soundtrack that goes on where
 * it was, the shown version's own music in its place, a move sound that never plays over itself, and a confirm sound
 * that plays out before the version starts.
 *
 *     pbs_t s;
 *     pbs_load(&s, &menu, conf, length);      the sounds images.conf names: s.clip[0..s.n).name
 *     pbs_wav(&s.clip[i], bytes, size);       each file, mapped by the caller; a file that is no good stays silent
 *     s.gain = ...;                           65536 = as the file is; s.vol is the list's own volume, 0-100
 *   the thread that draws, once a picture:
 *     pbs_show(&s, sel, moves, pick);         the version shown, the presses so far, 1 once one is chosen
 *     pbs_done(&s, now);                      the confirm sound has been heard (or there is no sound at all)
 *   the thread that feeds the speakers:
 *     pbs_mix(&s, out, frames, rate);         the next 16-bit stereo frames, over whatever is in `out`
 *
 * The two threads share no lock: each word below is written by one of them only. The files are the card's, mapped and
 * read as they play, so pbs_show touches what is played next: the speakers' thread never waits for the card.
 */
#ifndef PB_SOUND_H
#define PB_SOUND_H

#if defined(__ARM_ARCH) && __ARM_ARCH < 7                   /* the Spike 1: one core, and no instruction for it */
#define PBS_BARRIER() __asm__ volatile("" : : : "memory")
#else
#define PBS_BARRIER() __sync_synchronize()
#endif

#define PBS_NAME 64
#define PBS_CLIPS (3 + 2 * PB_MAX)
#define PBS_FADE_MS 20               /* a stopped sound ramps out instead of clicking */
#define PBS_TAIL_MS 150              /* silence after the confirm sound: what the speakers still hold is heard */
#define PBS_MOST_MS 8000             /* the longest a confirm sound holds the start up */
#define PBS_DEAD_MS 500              /* nobody has asked for sound this long: there are no speakers */
#define PBS_AHEAD_S 2
#define PBS_WARM (256 * 1024)        /* read ahead of a sound that has not started, and at most this a picture */

typedef struct {
    char name[PBS_NAME];
    const uint8_t *pcm;              /* 0: silent */
    uint32_t frames, rate;
    int ch;
    uint32_t warm;                   /* bytes read ahead so far */
} pbs_clip;

typedef struct { int clip; uint32_t pos, frac; int on, fade; } pbs_voice;   /* fade: output frames left, 0 = steady */

enum { PBS_TRACK = 0, PBS_OWN, PBS_OWN2, PBS_MOVE, PBS_CONFIRM, PBS_VOICES };

typedef struct {
    int n, vol;
    int32_t gain;
    pbs_clip clip[PBS_CLIPS];
    int track, move, confirm, own[PB_MAX], own_confirm[PB_MAX];             /* into clip[], -1 = none */
    /* the drawing thread's */
    volatile int want;               /* the music that should be heard, -1 none */
    volatile unsigned moves;
    volatile int pick;               /* 0, or the confirm sound + 2 (1 = chosen, no sound) */
    unsigned seen;
    int64_t seen_at, pick_at;
    uint32_t sum;                    /* what the touching reads, so the compiler keeps it */
    /* the speakers' thread's */
    pbs_voice v[PBS_VOICES];
    int now, slot;                   /* the music playing, and the voice it is in */
    unsigned moved;
    int picked;
    uint32_t tail;
    volatile unsigned beat;
    volatile int over;
} pbs_t;

static int pbs_file(pbs_t *s, const char *t, int a, int b)                  /* the clip of that name, a new one if need be */
{
    char name[PBS_NAME];
    int i, k;
    if (b - a >= PBS_NAME) return -1;
    pb_put(name, PBS_NAME, t, a, b);
    if (!pb_name_ok(name) || pb_eq(name, "none")) return -1;
    for (i = 0; i < s->n; i++) if (pb_eq(s->clip[i].name, name)) return i;
    if (s->n >= PBS_CLIPS) return -1;
    for (k = 0; k < PBS_NAME; k++) s->clip[s->n].name[k] = name[k];
    return s->n++;
}

/* images.conf: `soundtrack=`, `sound_move=`, `sound_confirm=`, `volume=`, and the music and the confirm sound of a
 * version in the sixth and seventh part of its `image=` line */
static void pbs_load(pbs_t *s, const pb_t *m, const char *t, int len)
{
    static const char *const keys[] = {"image", "soundtrack", "sound_move", "sound_confirm", "volume"};
    unsigned char *z = (unsigned char *)s;
    for (unsigned i = 0; i < sizeof *s; i++) z[i] = 0;
    s->track = s->move = s->confirm = s->want = s->now = -1;
    for (int i = 0; i < PB_MAX; i++) s->own[i] = s->own_confirm[i] = -1;
    s->vol = 50;
    for (int at = 0; at < len; ) {
        int end = at, eq, k = 0;
        char key[16];
        while (end < len && t[end] != '\n') end++;
        for (eq = at; eq < end && t[eq] != '='; eq++) ;
        if (eq < end && t[at] != '#') {
            pb_put(key, sizeof key, t, at, eq);
            while (k < 5 && !pb_eq(key, keys[k])) k++;
            if (k == 0) {
                char slug[PB_SLUG];
                int col = 0, f = eq + 1, i = -1;
                for (int p = f; p <= end; p++)
                    if (p == end || t[p] == '|') {
                        if (col == 0) { pb_put(slug, PB_SLUG, t, f, p); i = pb_find(m, slug); }
                        if (col == 5 && i >= 0) s->own[i] = pbs_file(s, t, f, p);
                        if (col == 6 && i >= 0) s->own_confirm[i] = pbs_file(s, t, f, p);
                        col++;
                        f = p + 1;
                    }
            } else if (k == 1) s->track = pbs_file(s, t, eq + 1, end);
            else if (k == 2) s->move = pbs_file(s, t, eq + 1, end);
            else if (k == 3) s->confirm = pbs_file(s, t, eq + 1, end);
            else if (k == 4) s->vol = pb_int(t, eq + 1, end, 50);
        }
        at = end + 1;
    }
    if (s->vol > 100) s->vol = 100;
}

static uint32_t pbs_le(const uint8_t *p, int n) { uint32_t v = 0; while (n--) v = v << 8 | p[n]; return v; }

/* a WAV file's bytes: 16-bit PCM, one or two channels; 0 when it is anything else */
static int pbs_wav(pbs_clip *c, const uint8_t *b, uint32_t size)
{
    uint32_t at = 12, fmt = 0;
    c->pcm = 0;
    if (size < 44 || pbs_le(b, 4) != 0x46464952u || pbs_le(b + 8, 4) != 0x45564157u) return 0;
    while (at <= size - 8) {
        uint32_t id = pbs_le(b + at, 4), len = pbs_le(b + at + 4, 4);
        at += 8;
        if (id == 0x20746d66u && len >= 16 && size - at >= 16) fmt = at;
        else if (id == 0x61746164u) {
            uint32_t tag;
            if (!fmt || (at & 1)) return 0;
            if (len > size - at) len = size - at;
            tag = pbs_le(b + fmt, 2);
            c->ch = (int)pbs_le(b + fmt + 2, 2);
            c->rate = pbs_le(b + fmt + 4, 4);
            if ((tag != 1 && tag != 0xfffe) || pbs_le(b + fmt + 14, 2) != 16 || (c->ch != 1 && c->ch != 2) ||
                c->rate < 8000 || c->rate > 96000) return 0;
            c->frames = len / (2u * (unsigned)c->ch);
            if (c->frames < 2) return 0;
            c->pcm = b + at;
            return 1;
        }
        if (len > size - at) return 0;
        at += len + (len & 1);
        if (at > size - 8) return 0;
    }
    return 0;
}

/* ---- the drawing thread ---- */
static const pbs_clip *pbs_ok(const pbs_t *s, int i) { return i >= 0 && s->clip[i].pcm ? &s->clip[i] : 0; }

static void pbs_touch(pbs_t *s, const pbs_clip *c, uint32_t from, uint32_t n)       /* frames, round the end */
{
    uint32_t sz = 2u * (unsigned)c->ch;
    if (n > c->frames) n = c->frames;
    for (uint32_t k = 0; k < n; k += 4096u / sz) s->sum += *(const volatile uint8_t *)(c->pcm + (from + k) % c->frames * sz);
}

static void pbs_show(pbs_t *s, int sel, unsigned moves, int pick)
{
    int w = sel >= 0 && pbs_ok(s, s->own[sel]) ? s->own[sel] : pbs_ok(s, s->track) ? s->track : -1;
    int c = sel >= 0 && pbs_ok(s, s->own_confirm[sel]) ? s->own_confirm[sel] : pbs_ok(s, s->confirm) ? s->confirm : -1;
    uint32_t left = PBS_WARM;
    for (int i = 0; i < s->n && left; i++) {                                /* the short sounds, before they are asked for */
        pbs_clip *k = &s->clip[i];
        uint32_t all, n;
        if (!k->pcm || k->warm >= PBS_WARM) continue;
        all = k->frames * 2u * (unsigned)k->ch;
        n = all - k->warm < left ? all - k->warm : left;
        if (n > PBS_WARM - k->warm) n = PBS_WARM - k->warm;
        for (uint32_t b = 0; b < n; b += 4096) s->sum += *(const volatile uint8_t *)(k->pcm + k->warm + b);
        k->warm += n;
        if (k->warm >= all) k->warm = PBS_WARM;
        left -= n;
    }
    for (int i = 0; i < PBS_VOICES; i++) {                                  /* what plays, two seconds on */
        int k = s->v[i].clip;
        uint32_t pos = s->v[i].pos;
        if (s->v[i].on && k >= 0 && k < s->n && s->clip[k].pcm)
            pbs_touch(s, &s->clip[k], pos % s->clip[k].frames, s->clip[k].rate * PBS_AHEAD_S);
    }
    if (pick) w = -1;
    if (w != s->want && w >= 0)
        pbs_touch(s, &s->clip[w], w == s->track ? s->v[PBS_TRACK].pos % s->clip[w].frames : 0, s->clip[w].rate * PBS_AHEAD_S);
    PBS_BARRIER();
    s->want = w;
    s->moves = moves;
    if (pick && !s->pick) s->pick = c + 2;
}

static int pbs_done(pbs_t *s, int64_t now)
{
    if (s->beat != s->seen || !s->seen_at) { s->seen = s->beat; s->seen_at = now; }
    if (!s->pick_at) s->pick_at = now;
    return s->over || now - s->seen_at >= PBS_DEAD_MS || now - s->pick_at >= PBS_MOST_MS;
}

/* ---- the speakers' thread ---- */
static void pbs_start(pbs_t *s, int i, int clip, int afresh)
{
    pbs_voice *v = &s->v[i];
    if (afresh || v->clip != clip) v->pos = v->frac = 0;
    v->clip = clip;
    v->fade = 0;
    v->on = 1;
}

static void pbs_mix(pbs_t *s, int16_t *out, int frames, int rate)
{
    int fade = rate * PBS_FADE_MS / 1000 + 1, ramp = 32768 / fade, want = s->want, pick = s->pick;
    uint32_t step[PBS_VOICES];
    unsigned moves = s->moves;
    PBS_BARRIER();
    if (want != s->now) {
        if (s->now >= 0 && s->v[s->slot].on && !s->v[s->slot].fade) s->v[s->slot].fade = fade;
        if (want >= 0) {                            /* the soundtrack goes on where it was; a version's own starts */
            s->slot = want == s->track ? PBS_TRACK : s->slot == PBS_OWN ? PBS_OWN2 : PBS_OWN;
            pbs_start(s, s->slot, want, want != s->track);
        }
        s->now = want;
    }
    if (moves != s->moved) {
        s->moved = moves;
        if (!pick && pbs_ok(s, s->move) && !s->v[PBS_MOVE].on) pbs_start(s, PBS_MOVE, s->move, 1);
    }
    if (pick && !s->picked) {
        s->picked = 1;
        if (pick > 1) pbs_start(s, PBS_CONFIRM, pick - 2, 1);
    }
    for (int i = 0; i < PBS_VOICES; i++)            /* divided once here: the Spike 1's processor has no divide */
        step[i] = s->v[i].on ? (s->clip[s->v[i].clip].rate << 15) / (unsigned)rate << 1 : 0;
    for (int k = 0; k < frames; k++) {
        int32_t l = 0, r = 0;
        for (int i = 0; i < PBS_VOICES; i++) {
            pbs_voice *v = &s->v[i];
            const pbs_clip *c;
            const int16_t *p, *q;
            int32_t a, b, f;
            uint32_t next;
            if (!v->on) continue;
            c = &s->clip[v->clip];
            next = v->pos + 1 < c->frames ? v->pos + 1 : i < PBS_MOVE ? 0 : v->pos;
            p = (const int16_t *)c->pcm + v->pos * (unsigned)c->ch;
            q = (const int16_t *)c->pcm + next * (unsigned)c->ch;
            f = (int32_t)(v->frac >> 2);                                    /* 14 bits: the product fits */
            a = p[0] + (((q[0] - p[0]) * f) >> 14);
            b = c->ch == 1 ? a : p[1] + (((q[1] - p[1]) * f) >> 14);
            if (v->fade) {
                a = (a * (v->fade * ramp)) >> 15;
                b = (b * (v->fade * ramp)) >> 15;
                if (!--v->fade) v->on = 0;
            }
            l += a;
            r += b;
            v->frac += step[i];
            v->pos += v->frac >> 16;
            v->frac &= 0xffff;
            if (v->pos >= c->frames) {
                if (i < PBS_MOVE) v->pos %= c->frames;
                else v->on = 0;
            }
        }
        l = (int32_t)(((int64_t)l * s->gain + 32768) >> 16);
        r = (int32_t)(((int64_t)r * s->gain + 32768) >> 16);
        out[2 * k] = (int16_t)(l > 32767 ? 32767 : l < -32768 ? -32768 : l);
        out[2 * k + 1] = (int16_t)(r > 32767 ? 32767 : r < -32768 ? -32768 : r);
    }
    if (s->picked) {                                /* the music's fade is shorter than the silence after it */
        if (s->v[PBS_CONFIRM].on) s->tail = 0;
        else if ((s->tail += (uint32_t)frames) >= (uint32_t)rate * PBS_TAIL_MS / 1000) s->over = 1;
    }
    s->beat++;
}

#endif
